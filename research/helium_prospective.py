"""ALFA HELIUM V3 FINAL — prospective Shadow filter cohort & isolated 100 USDT accounts.

Guarantees:
  - Whole-cycle exclusive OS lock (``fcntl.flock``) across READ -> VALIDATE -> ADVANCE -> COMMIT.
  - Temp files created atomically with ``0600`` mode from creation (``os.open``).
  - Automatic crash recovery from verified ``state.prev.json`` on interrupted transactions;
    fails closed with ``IntegrityError`` if backup is missing or corrupted.
  - Strict ``tx_id`` consistency check across ``transaction.json``, ``manifest.json``, ``state.json``.
  - Optional independent external ``CheckpointStore`` to detect simultaneous full local rollback.
  - Strict privacy by default: CLI prints operational status only (no balances, PnL, or positions)
    unless ``--print-private-summary`` is explicitly passed.
  - Single unified ATR validator (never coerces missing/zero/invalid ATR to 0).
  - Overflow-safe arithmetic & chronological closure-order realized drawdown.
  - Zero runtime hooks into main, primary PAPER, SL/TP/BE, risk sizing, or existing Shadow books.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import math
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

from .helium_checkpoint import (
    CheckpointError,
    CheckpointStore,
    build_witness,
    verify_against_witness,
    verify_witness_transition,
)
from .impulse_band_gate import WEAK_ROUTE_PAPER_V1, evaluate_impulse_band
from .shadow_impulse_rehab import evaluate_shadow_candidate

VERSION = "ALFA_HELIUM_PROSPECTIVE_V3"
MODELS = ("CONTROL", "HELIUM-1", "HELIUM-2")
INITIAL_BALANCE_USDT = 100.0
MODEL_FILE_NAMES = {
    "CONTROL": "control.ledger.json",
    "HELIUM-1": "helium_1.ledger.json",
    "HELIUM-2": "helium_2.ledger.json",
}
STATE_FILE = "state.json"
PREV_STATE_FILE = "state.prev.json"
MANIFEST_FILE = "manifest.json"
TX_FILE = "transaction.json"
LOCK_FILE = ".helium.lock"

ATR_VALID = "VALID"
ATR_MISSING_CONTEXT = "MISSING_CONTEXT"
ATR_MISSING = "MISSING_ATR"
ATR_INVALID_TYPE = "INVALID_TYPE"
ATR_OVERFLOW = "OVERFLOW"
ATR_NON_FINITE = "NON_FINITE"
ATR_NEGATIVE = "NEGATIVE_ATR"
ATR_ZERO_UNVERIFIED = "ZERO_UNVERIFIED_ATR"


class IntegrityError(RuntimeError):
    """Raised when ledger checksums, tx consistency, backups, or ancestry fail."""


def _clock(ts: Any) -> bool:
    return type(ts) is int and ts > 0


def _sha(source: Any) -> bool:
    return isinstance(source, str) and re.fullmatch(r"[0-9a-f]{40}", source) is not None


def _safe_float(val: Any) -> float | None:
    if type(val) not in (int, float):
        return None
    try:
        fv = float(val)
    except OverflowError:
        return None
    return fv if math.isfinite(fv) else None


def _safe_mul(a: float, b: float) -> float | None:
    try:
        res = a * b
    except OverflowError:
        return None
    return res if math.isfinite(res) else None


def _safe_add(a: float, b: float) -> float | None:
    try:
        res = a + b
    except OverflowError:
        return None
    return res if math.isfinite(res) else None


def validate_atr(context: Mapping[str, Any] | None) -> tuple[float | None, float | None, str]:
    if not isinstance(context, Mapping):
        return None, None, ATR_MISSING_CONTEXT
    if "local_move_atr" not in context or context.get("local_move_atr") is None:
        return None, None, ATR_MISSING
    raw = context.get("local_move_atr")
    if type(raw) not in (int, float):
        return None, None, ATR_INVALID_TYPE
    try:
        fv = float(raw)
    except OverflowError:
        return None, None, ATR_OVERFLOW
    if not math.isfinite(fv):
        return None, None, ATR_NON_FINITE
    if fv < 0.0:
        return None, fv, ATR_NEGATIVE
    if fv == 0.0:
        return None, 0.0, ATR_ZERO_UNVERIFIED
    return fv, fv, ATR_VALID


def _extract_cost_profile(arm: Mapping[str, Any]) -> dict[str, float | None]:
    return {
        key: _safe_float(arm.get(key))
        for key in (
            "fee_rate",
            "entry_fee_rate",
            "exit_fee_rate",
            "slippage_rate",
            "entry_slip_rate",
            "exit_slip_rate",
            "spread_cost_rate",
            "funding_rate",
        )
    }


def _extract_risk_and_margin(episode: Mapping[str, Any], arm: Mapping[str, Any]) -> dict[str, float | None]:
    sizing = arm.get("sizing") if isinstance(arm.get("sizing"), Mapping) else {}
    ref_risk = _safe_float(sizing.get("reference_planned_loss_usd"))
    ep_risk = _safe_float(episode.get("risk_usd"))
    approved_risk = ref_risk if (ref_risk is not None and ref_risk > 0.0) else (
        ep_risk if (ep_risk is not None and ep_risk > 0.0) else None
    )
    return {
        "risk_usd": round(approved_risk, 6) if approved_risk is not None else None,
        "risk_source": (
            "reference_planned_loss_usd"
            if (ref_risk is not None and ref_risk > 0.0)
            else ("episode_risk_usd" if (ep_risk is not None and ep_risk > 0.0) else "MISSING")
        ),
        "position_usdt": _safe_float(sizing.get("position_usdt")),
        "margin_usd": _safe_float(sizing.get("v168_margin_usd")),
        "effective_leverage": _safe_float(sizing.get("effective_leverage")),
        "max_leverage": _safe_float(sizing.get("max_leverage")),
    }


def _new_account(initial_balance: float = INITIAL_BALANCE_USDT) -> dict[str, Any]:
    bal = round(float(initial_balance), 6)
    return {
        "initial_balance_usdt": bal,
        "balance_usdt": bal,
        "realized_usdt": 0.0,
        "peak_balance_usdt": bal,
        "max_dd_usdt": 0.0,
        "equity_max_dd_usdt": None,
        "equity_dd_status": "UNAVAILABLE_NO_MARK_STREAM",
        "risk_exceeded_count": 0,
        "margin_exceeded_count": 0,
        "trades": [],
    }


def _tx_id_for(state: Mapping[str, Any]) -> str:
    return f"{state['cursor']['source']}:{state['cursor']['ts']}:{state['cycles']}"


def initialize(
    source: str,
    ts: int,
    *,
    initial_balance_usdt: float = INITIAL_BALANCE_USDT,
) -> dict[str, Any]:
    init_bal = _safe_float(initial_balance_usdt)
    if not _sha(source) or not _clock(ts):
        raise ValueError("invalid genesis")
    if init_bal is None or init_bal <= 0.0:
        raise ValueError("invalid initial balance")
    return {
        "version": VERSION,
        "cutoff_ts": ts,
        "cursor": {"source": source, "ts": ts},
        "processed_commits": [source],
        "skipped_commit_events": 0,
        "entries": {},
        "missed": {},
        "cycles": 0,
        "initial_balance_usdt": round(init_bal, 6),
        "accounts": {name: _new_account(init_bal) for name in MODELS},
    }


def _ensure_accounts(state: dict[str, Any]) -> None:
    init_bal = _safe_float(state.get("initial_balance_usdt")) or INITIAL_BALANCE_USDT
    accounts = state.setdefault("accounts", {})
    for name in MODELS:
        accounts.setdefault(name, _new_account(init_bal))


def decisions(route: str, context: Mapping[str, Any] | None) -> tuple[float | None, str, dict[str, str]]:
    usable, raw_atr, atr_reason = validate_atr(context)
    control = "VETO" if route in WEAK_ROUTE_PAPER_V1 else "ALLOW"
    if usable is None:
        return raw_atr, atr_reason, {
            "CONTROL": control,
            "HELIUM-1": "VETO" if control == "VETO" else "UNKNOWN",
            "HELIUM-2": "VETO" if route == "EARLY_TREND_M1" else "UNKNOWN",
        }
    c = {"local_move_atr": usable}
    return usable, atr_reason, {
        "CONTROL": control,
        "HELIUM-1": "VETO" if control == "VETO" else evaluate_impulse_band(c).decision,
        "HELIUM-2": evaluate_shadow_candidate(route, c).decision,
    }


def _recompute_account_curve(account: dict[str, Any]) -> None:
    init_bal = float(account["initial_balance_usdt"])
    trades = sorted(account["trades"], key=lambda t: (int(t["end_ts"]), str(t["identity"])))
    bal = init_bal
    peak = init_bal
    max_dd = 0.0
    realized = 0.0
    for t in trades:
        pnl = _safe_float(t.get("pnl_usd"))
        if pnl is None:
            continue
        nb = _safe_add(bal, pnl)
        nr = _safe_add(realized, pnl)
        if nb is None or nr is None:
            raise IntegrityError(f"Numeric overflow while recomputing curve at {t.get('identity')}")
        bal = round(nb, 6)
        realized = round(nr, 6)
        if bal > peak:
            peak = bal
        dd = round(peak - bal, 6)
        if dd > max_dd:
            max_dd = dd
        t["balance_after_usdt"] = bal
    account["trades"] = trades
    account["balance_usdt"] = bal
    account["realized_usdt"] = realized
    account["peak_balance_usdt"] = peak
    account["max_dd_usdt"] = max_dd


def _settle_account(
    account: dict[str, Any],
    identity: str,
    rec: Mapping[str, Any],
    net_r: float,
    end_ts: int,
    source: str,
    mfe_r: float | None,
    mae_r: float | None,
) -> bool:
    if any(t.get("identity") == identity for t in account["trades"]):
        return False
    risk_usd = _safe_float(rec.get("risk_usd"))
    if risk_usd is None or risk_usd <= 0.0:
        return False
    pnl_raw = _safe_mul(net_r, risk_usd)
    if pnl_raw is None:
        return False
    pnl_usd = round(pnl_raw, 6)
    pre_bal = float(account["balance_usdt"])
    risk_exceeded = risk_usd > pre_bal
    margin_usd = _safe_float(rec.get("margin_usd"))
    margin_exceeded = margin_usd is not None and margin_usd > pre_bal
    if risk_exceeded:
        account["risk_exceeded_count"] = int(account.get("risk_exceeded_count", 0)) + 1
    if margin_exceeded:
        account["margin_exceeded_count"] = int(account.get("margin_exceeded_count", 0)) + 1
    account["trades"].append(
        {
            "identity": identity,
            "symbol": rec.get("symbol"),
            "side": rec.get("side"),
            "route": rec["route"],
            "placed_ts": rec["placed_ts"],
            "first_seen_ts": rec["first_seen_ts"],
            "end_ts": end_ts,
            "risk_usd": risk_usd,
            "risk_source": rec.get("risk_source"),
            "margin_usd": margin_usd,
            "risk_exceeded_flag": risk_exceeded,
            "margin_exceeded_flag": margin_exceeded,
            "cost_profile": rec.get("cost_profile"),
            "net_r": net_r,
            "mfe_r": mfe_r,
            "mae_r": mae_r,
            "pnl_usd": pnl_usd,
            "balance_after_usdt": pre_bal,
            "source": source,
            "atr": rec.get("atr"),
            "atr_reason": rec.get("atr_reason"),
            "atr_unknown": rec.get("atr_unknown"),
        }
    )
    _recompute_account_curve(account)
    return True


def advance(
    state: Mapping[str, Any],
    source: str,
    ts: int,
    pairs: Mapping[str, Any],
    *,
    ancestry_checker: Callable[[str, str], bool] | None = None,
    skipped_between: int = 0,
) -> dict[str, Any]:
    if state.get("version") != VERSION or not _sha(source) or not _clock(ts):
        raise ValueError("invalid input")
    cursor = state["cursor"]
    if source == cursor["source"] and ts == cursor["ts"]:
        return copy.deepcopy(dict(state))
    if source in state.get("processed_commits", []):
        raise IntegrityError(f"Duplicate or rolled-back commit already processed: {source}")
    if ts <= cursor["ts"] or source == cursor["source"]:
        raise ValueError("non-monotonic source")
    if ancestry_checker is not None and not ancestry_checker(cursor["source"], source):
        raise IntegrityError(f"Git ancestry violation: {cursor['source']} is not an ancestor of {source}")

    nxt = copy.deepcopy(dict(state))
    _ensure_accounts(nxt)
    if skipped_between > 0:
        nxt["skipped_commit_events"] = int(nxt.get("skipped_commit_events", 0)) + int(skipped_between)

    for identity, p in pairs["active"].items():
        placed = p.get("placed_ts")
        route = p.get("route")
        arm = p.get("arms", {}).get("A", {})
        if (
            not isinstance(identity, str)
            or not identity
            or not isinstance(route, str)
            or not route
            or not _clock(placed)
            or placed > ts
        ):
            raise ValueError("malformed active episode")
        if placed <= state["cutoff_ts"] or identity in nxt["entries"] or identity in nxt["missed"]:
            continue
        if arm.get("status") or arm.get("net_r") is not None or arm.get("phase") not in ("OPEN", "PENDING_LIMIT"):
            nxt["missed"][identity] = {
                "placed_ts": placed,
                "reason": "OUTCOME_OR_PHASE_NOT_ELIGIBLE_AT_FIRST_OBSERVATION",
            }
            continue
        atr_val, atr_reason, verdicts = decisions(route, p.get("context"))
        rm = _extract_risk_and_margin(p, arm)
        nxt["entries"][identity] = {
            "route": route,
            "symbol": p.get("symbol"),
            "side": p.get("side"),
            "placed_ts": placed,
            "first_seen_ts": ts,
            "first_source": source,
            "atr": atr_val,
            "atr_reason": atr_reason,
            "atr_unknown": atr_reason != ATR_VALID,
            **rm,
            "cost_profile": _extract_cost_profile(arm),
            "verdicts": verdicts,
            "outcome": None,
        }

    for p in pairs["results"]:
        identity = p.get("identity")
        placed = p.get("placed_ts")
        if not isinstance(identity, str) or not identity or not _clock(placed) or placed <= state["cutoff_ts"]:
            continue
        if identity not in nxt["entries"]:
            nxt["missed"].setdefault(
                identity,
                {"placed_ts": placed, "reason": "NOT_OBSERVED_BEFORE_OUTCOME"},
            )
            continue
        rec = nxt["entries"][identity]
        if rec["outcome"] is not None:
            continue
        arm = p.get("arms", {}).get("A", {})
        end = arm.get("end_ts")
        raw_val = arm.get("net_r")
        if (
            not _clock(end)
            or not rec["first_seen_ts"] < end <= ts
            or placed != rec["placed_ts"]
            or p.get("route") != rec["route"]
        ):
            continue
        if rec.get("symbol") is not None and p.get("symbol") is not None and p.get("symbol") != rec.get("symbol"):
            continue
        if rec.get("side") is not None and p.get("side") is not None and p.get("side") != rec.get("side"):
            continue

        status = arm.get("status")
        quality = arm.get("quality")
        opened = arm.get("opened_ts")
        clean_r = _safe_float(raw_val)
        mfe_r = _safe_float(arm.get("peak_r") if arm.get("peak_r") is not None else arm.get("mfe_r"))
        mae_r = _safe_float(arm.get("trough_r") if arm.get("trough_r") is not None else arm.get("mae_r"))

        verified = (
            status == "closed"
            and quality == "OBSERVED_M1"
            and _clock(opened)
            and placed <= opened <= end
            and clean_r is not None
        )
        expired = (
            status == "expired"
            and opened is None
            and quality == "OBSERVED_M1"
            and clean_r is not None
            and clean_r == 0.0
        )
        if verified:
            outcome_r: float | None = clean_r
            kind = "CLOSED"
        elif expired:
            outcome_r = 0.0
            kind = "EXPIRED"
        else:
            outcome_r = None
            kind = "CENSORED"

        rec["outcome"] = {
            "kind": kind,
            "net_r": outcome_r,
            "mfe_r": mfe_r,
            "mae_r": mae_r,
            "end_ts": end,
            "source": source,
        }
        if verified and outcome_r is not None:
            for name in MODELS:
                if rec["verdicts"][name] == "ALLOW":
                    _settle_account(nxt["accounts"][name], identity, rec, outcome_r, end, source, mfe_r, mae_r)

    nxt["cursor"] = {"source": source, "ts": ts}
    nxt.setdefault("processed_commits", []).append(source)
    nxt["cycles"] = int(nxt.get("cycles", 0)) + 1
    return nxt


def _metrics(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    closed = sorted(
        (r["outcome"] for r in rows if r["outcome"] and r["outcome"]["kind"] == "CLOSED"),
        key=lambda o: o["end_ts"],
    )
    rs = [o["net_r"] for o in closed]
    wins = sum(v > 0 for v in rs)
    gp = sum(v for v in rs if v > 0)
    gl = -sum(v for v in rs if v < 0)
    eq = peak = dd = 0.0
    for v in rs:
        eq += v
        if eq > peak:
            peak = eq
        if peak - eq > dd:
            dd = peak - eq
    return {
        "admitted": len(rows),
        "closed": len(rs),
        "expired": sum(bool(r["outcome"] and r["outcome"]["kind"] == "EXPIRED") for r in rows),
        "censored": sum(bool(r["outcome"] and r["outcome"]["kind"] == "CENSORED") for r in rows),
        "pending": sum(r["outcome"] is None for r in rows),
        "net_r": round(sum(rs), 6),
        "wr_pct": round(100 * wins / len(rs), 2) if rs else None,
        "pf": round(gp / gl, 4) if gl else None,
        "closure_order_mdd_r": round(dd, 6),
    }


def summary(state: Mapping[str, Any]) -> dict[str, Any]:
    entries = list(state["entries"].values())
    accounts = state.get("accounts") or {}
    models: dict[str, Any] = {}
    for name in MODELS:
        selected = [r for r in entries if r["verdicts"][name] == "ALLOW"]
        acct = accounts.get(name) or _new_account(state.get("initial_balance_usdt", INITIAL_BALANCE_USDT))
        models[name] = {
            **_metrics(selected),
            "vetoed": sum(r["verdicts"][name] == "VETO" for r in entries),
            "unknown_abstained": sum(r["verdicts"][name] == "UNKNOWN" for r in entries),
            "known_atr": _metrics([r for r in selected if not r["atr_unknown"]]),
            "unknown_atr": _metrics([r for r in selected if r["atr_unknown"]]),
            "account": {
                "initial_balance_usdt": acct["initial_balance_usdt"],
                "balance_usdt": acct["balance_usdt"],
                "realized_usdt": acct["realized_usdt"],
                "peak_balance_usdt": acct["peak_balance_usdt"],
                "max_dd_usdt": acct["max_dd_usdt"],
                "equity_max_dd_usdt": acct["equity_max_dd_usdt"],
                "equity_dd_status": acct["equity_dd_status"],
                "risk_exceeded_count": acct.get("risk_exceeded_count", 0),
                "margin_exceeded_count": acct.get("margin_exceeded_count", 0),
                "closed_trades": len(acct["trades"]),
            },
        }
    return {
        "scope": "NATIVE_ARM_A_FILTER_COHORT_ACCOUNT_PROXY",
        "version": state.get("version"),
        "cutoff_ts": state["cutoff_ts"],
        "cursor": state["cursor"],
        "cycles": state["cycles"],
        "processed_commits_count": len(state.get("processed_commits", [])),
        "skipped_commit_events": state.get("skipped_commit_events", 0),
        "observed": len(entries),
        "missed_unseen": len(state["missed"]),
        "unknown_atr": sum(r["atr_unknown"] for r in entries),
        "models": models,
    }


def safe_status(state: Mapping[str, Any], status: str = "OK", **extra: Any) -> dict[str, Any]:
    """Non-sensitive operational status payload (zero balances, PnL, symbols, or trades)."""
    out: dict[str, Any] = {
        "status": status,
        "version": state.get("version"),
        "cycles": int(state.get("cycles", 0)),
        "processed_commits_count": len(state.get("processed_commits", [])),
        "integrity": "OK",
    }
    out.update(extra)
    return out


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fsync_dir(path: Path) -> None:
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write_private_bytes(path: Path, data: bytes) -> str:
    """Create temp file with 0600 from byte 0, fsync, and atomically replace."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        view = memoryview(data)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    _fsync_dir(path.parent)
    return _sha256_bytes(data)


@contextmanager
def ledger_lock(ledger_dir: str | Path) -> Iterator[None]:
    """Exclusive OS advisory lock spanning READ -> VALIDATE -> ADVANCE -> COMMIT."""
    target = Path(ledger_dir)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o700)
    lock_path = target / LOCK_FILE
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _write_unlocked(
    state: Mapping[str, Any],
    target: Path,
    *,
    simulate_crash_after: str | None = None,
    checkpoint: CheckpointStore | None = None,
    update_checkpoint: bool = True,
) -> dict[str, str]:
    state_path = target / STATE_FILE
    prev_path = target / PREV_STATE_FILE
    manifest_path = target / MANIFEST_FILE
    tx_path = target / TX_FILE

    prev_sha: str | None = None
    if state_path.exists():
        prev_bytes = state_path.read_bytes()
        prev_sha = _atomic_write_private_bytes(prev_path, prev_bytes)

    tx_id = _tx_id_for(state)
    tx_begin = json.dumps(
        {"tx_id": tx_id, "status": "COMMITTING", "prev_state_sha256": prev_sha},
        sort_keys=True,
    ).encode("utf-8")
    _atomic_write_private_bytes(tx_path, tx_begin)

    checksums: dict[str, str] = {}
    written: dict[str, str] = {}

    state_bytes = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
    checksums[STATE_FILE] = _atomic_write_private_bytes(state_path, state_bytes)
    written["state"] = str(state_path)
    if simulate_crash_after == STATE_FILE:
        raise RuntimeError("Simulated crash after state write")

    accounts = state.get("accounts") or {}
    for name, filename in MODEL_FILE_NAMES.items():
        payload = {
            "version": VERSION,
            "model": name,
            "cutoff_ts": state["cutoff_ts"],
            "cursor": state["cursor"],
            "cycles": state["cycles"],
            "account": accounts.get(name) or _new_account(state.get("initial_balance_usdt", INITIAL_BALANCE_USDT)),
        }
        data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        fp = target / filename
        checksums[filename] = _atomic_write_private_bytes(fp, data)
        written[name] = str(fp)
        if simulate_crash_after == filename:
            raise RuntimeError(f"Simulated crash after {filename}")

    manifest = {
        "version": VERSION,
        "tx_id": tx_id,
        "cursor": state["cursor"],
        "cycles": state["cycles"],
        "checksums": checksums,
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_private_bytes(manifest_path, manifest_bytes)
    if simulate_crash_after == MANIFEST_FILE:
        raise RuntimeError("Simulated crash after manifest write")

    tx_done = json.dumps({"tx_id": tx_id, "status": "COMMITTED", "prev_state_sha256": prev_sha}, sort_keys=True).encode("utf-8")
    _atomic_write_private_bytes(tx_path, tx_done)

    if checkpoint is not None and update_checkpoint:
        prev_wit = checkpoint.read()
        prev_seq = int(prev_wit.get("seq", 0)) if prev_wit else 0
        next_wit = build_witness(manifest, manifest_bytes, prev_seq=prev_seq)
        verify_witness_transition(prev_wit, next_wit)
        checkpoint.write(next_wit)
    return written


def write_private_ledgers(
    state: Mapping[str, Any],
    ledger_dir: str | Path,
    *,
    simulate_crash_after: str | None = None,
    checkpoint: CheckpointStore | None = None,
) -> dict[str, str]:
    target = Path(ledger_dir)
    with ledger_lock(target):
        return _write_unlocked(state, target, simulate_crash_after=simulate_crash_after, checkpoint=checkpoint)


def _recover_if_interrupted(target: Path, *, checkpoint: CheckpointStore | None = None) -> bool:
    """Recover an interrupted COMMITTING transaction from verified state.prev.json."""
    tx_path = target / TX_FILE
    if not tx_path.exists():
        return False
    tx = json.loads(tx_path.read_text(encoding="utf-8"))
    if tx.get("status") == "COMMITTED":
        return False
    prev_path = target / PREV_STATE_FILE
    expected_prev_sha = tx.get("prev_state_sha256")
    if not expected_prev_sha or not prev_path.exists():
        raise IntegrityError("UNRECOVERABLE_TRANSACTION: missing verified state.prev.json backup")
    prev_bytes = prev_path.read_bytes()
    if _sha256_bytes(prev_bytes) != expected_prev_sha:
        raise IntegrityError("UNRECOVERABLE_TRANSACTION: state.prev.json checksum mismatch")
    try:
        prev_state = json.loads(prev_bytes.decode("utf-8"))
    except Exception as exc:
        raise IntegrityError(f"UNRECOVERABLE_TRANSACTION: corrupted state.prev.json ({exc})") from exc
    if checkpoint is not None:
        existing_wit = checkpoint.read()
        if existing_wit is None:
            raise CheckpointError("CHECKPOINT_MISSING_FOR_EXISTING_STATE")
        if int(prev_state.get("cycles", 0)) < int(existing_wit["cycles"]):
            raise CheckpointError(
                f"RECOVERY_BLOCKED_CHECKPOINT_AHEAD: prev_state cycles={prev_state.get('cycles')} "
                f"< checkpoint cycles={existing_wit['cycles']}"
            )
    _write_unlocked(prev_state, target, checkpoint=checkpoint, update_checkpoint=False)
    return True


def verify_ledger_integrity(
    ledger_dir: str | Path,
    *,
    auto_recover: bool = False,
    checkpoint: CheckpointStore | None = None,
) -> dict[str, Any]:
    target = Path(ledger_dir)
    if auto_recover:
        _recover_if_interrupted(target, checkpoint=checkpoint)
    tx_path = target / TX_FILE
    tx: dict[str, Any] = {}
    if tx_path.exists():
        tx = json.loads(tx_path.read_text(encoding="utf-8"))
        if tx.get("status") != "COMMITTED":
            raise IntegrityError(f"Interrupted transaction detected: {tx.get('status')}")
    manifest_path = target / MANIFEST_FILE
    if not manifest_path.exists():
        raise IntegrityError("Missing manifest.json")
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if tx and tx.get("tx_id") != manifest.get("tx_id"):
        raise IntegrityError(
            f"TX_ID_MISMATCH: transaction.json={tx.get('tx_id')} != manifest.json={manifest.get('tx_id')}"
        )
    checksums = manifest.get("checksums") or {}
    for fname in (STATE_FILE, *MODEL_FILE_NAMES.values()):
        fp = target / fname
        if not fp.exists():
            raise IntegrityError(f"Missing private ledger file: {fname}")
        actual = _sha256_bytes(fp.read_bytes())
        expected = checksums.get(fname)
        if actual != expected:
            raise IntegrityError(f"Checksum mismatch for {fname}")
    state = json.loads((target / STATE_FILE).read_text(encoding="utf-8"))
    if manifest.get("tx_id") != _tx_id_for(state):
        raise IntegrityError("TX_ID_MISMATCH: manifest.json != state.json")
    if checkpoint is not None:
        witness = checkpoint.read()
        verify_against_witness(manifest, manifest_bytes, witness, require_present=True)
    return manifest


def read_verified_state(
    ledger_dir: str | Path,
    *,
    auto_recover: bool = True,
    checkpoint: CheckpointStore | None = None,
) -> dict[str, Any]:
    verify_ledger_integrity(ledger_dir, auto_recover=auto_recover, checkpoint=checkpoint)
    return json.loads((Path(ledger_dir) / STATE_FILE).read_text(encoding="utf-8"))


def transactional_advance(
    ledger_dir: str | Path,
    source: str,
    ts: int,
    pairs: Mapping[str, Any],
    *,
    ancestry_checker: Callable[[str, str], bool] | None = None,
    checkpoint: CheckpointStore | None = None,
) -> dict[str, Any]:
    """Execute READ -> VALIDATE -> ADVANCE -> COMMIT under one exclusive OS lock."""
    target = Path(ledger_dir)
    with ledger_lock(target):
        state = read_verified_state(target, auto_recover=True, checkpoint=checkpoint)
        nxt = advance(state, source, ts, pairs, ancestry_checker=ancestry_checker)
        _write_unlocked(nxt, target, checkpoint=checkpoint)
        return nxt


def transactional_init(
    ledger_dir: str | Path,
    source: str,
    ts: int,
    *,
    checkpoint: CheckpointStore | None = None,
) -> dict[str, Any]:
    """Initialize genesis safely under exclusive OS lock (never overwrites)."""
    target = Path(ledger_dir)
    with ledger_lock(target):
        if (target / STATE_FILE).exists() or (target / MANIFEST_FILE).exists():
            raise ValueError(f"Refusing to overwrite existing prospective genesis in {target}")
        if checkpoint is not None and checkpoint.read() is not None:
            raise CheckpointError(
                "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT: external checkpoint exists while local state is missing"
            )
        state = initialize(source, ts)
        _write_unlocked(state, target, checkpoint=checkpoint)
        return state


def _extract_pairs(memory: Mapping[str, Any]) -> Mapping[str, Any]:
    return memory["parallel_v164"]["books"]["V168_PROFIT_5_7"]["v178_pairs"]


def _get_arg(args: Sequence[str], flag: str) -> str | None:
    if flag not in args:
        return None
    idx = args.index(flag)
    if idx + 1 >= len(args):
        raise ValueError(f"Missing value for {flag}")
    return args[idx + 1]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in ("init", "advance", "status", "verify"):
        sys.stderr.write(
            "Usage: python3 -m research.helium_prospective <init|advance|status|verify> --state-dir <dir> ...\n"
        )
        return 2
    cmd = args[0]
    state_dir = _get_arg(args, "--state-dir")
    if not state_dir:
        raise ValueError("--state-dir is required")
    target = Path(state_dir)
    show_private = "--print-private-summary" in args

    if cmd == "init":
        source = _get_arg(args, "--source")
        ts_raw = _get_arg(args, "--ts")
        if not source or not ts_raw:
            raise ValueError("init requires --source <sha40> and --ts <epoch_ms>")
        state = transactional_init(target, source, int(ts_raw))
        out = summary(state) if show_private else safe_status(state, "INITIALIZED")
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    if cmd == "verify":
        manifest = verify_ledger_integrity(target, auto_recover=False)
        json.dump({"status": "OK", "cycles": manifest["cycles"], "integrity": "OK"}, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    if cmd == "advance":
        source = _get_arg(args, "--source")
        snap_path = _get_arg(args, "--snapshot")
        if not source or not snap_path:
            raise ValueError("advance requires --source <sha40> and --snapshot <memory.json>")
        with open(snap_path, "r", encoding="utf-8") as fh:
            memory = json.load(fh)
        ts_raw = _get_arg(args, "--ts")
        ts = int(ts_raw) if ts_raw is not None else int(memory["last_run_ts"])
        nxt = transactional_advance(target, source, ts, _extract_pairs(memory))
        out = summary(nxt) if show_private else safe_status(nxt, "ADVANCED")
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    with ledger_lock(target):
        state = read_verified_state(target, auto_recover=True)
    out = summary(state) if show_private else safe_status(state, "OK")
    json.dump(out, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
