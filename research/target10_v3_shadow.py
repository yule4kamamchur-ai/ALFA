"""TARGET10 Adaptive V3 FINAL HOTFIX — prospective 5-model Shadow ledger.

Models (each isolated at 100.00 USDT, max_unprotected_slots=2 by config):
  - A_CONTROL                (exact source notional/margin/leverage/risk; never invents 4.5 USDT)
  - B_TARGET10               (per-model configured bounds, min net TP >= 10 USDT, net RR >= 1.93)
  - C_TARGET10_REALIZED_EV   (min net TP >= 10, net RR >= 1.93, empirical baseline EV > 0)
  - E2_CONFIRMED_PULLBACK    (pullback routes, local_move_atr < 2.0)
  - E5_BEST_ASSET_30M_BUCKET (strictly causal same-timestamp batch ranking within 30m bucket; NO look-ahead)

Scope label: NATIVE_ARM_A_COHORT_REPLAY_ACCOUNT_PROXY.
Does NOT modify main, primary PAPER, SL/TP/BE, risk rules, existing Shadow A/B/C, or HELIUM.
Pure Python 3.11+ standard library.
"""
from __future__ import annotations

import copy
import fcntl
import hashlib
import json
import math
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

from .target10_outcome_model import MultiOutcomeModel
from . import target10_proxy_policy as protected

VERSION = "TARGET10_ADAPTIVE_V3_FINAL_HOTFIX"
MODE_LABEL = "NATIVE_ARM_A_COHORT_REPLAY_ACCOUNT_PROXY"
INITIAL_BALANCE_USDT = 100.0
MIN_CLOSED_FOR_GATE = 30
TARGET_CLOSED_FOR_GATE = 50
MIN_DAYS_FOR_GATE = 7
DAY_MS = 86_400_000
BUCKET_30M_MS = 1_800_000

CONFIG_PATH = Path(__file__).with_name("target10_v3_models.config.json")

MODELS = (
    "A_CONTROL",
    "B_TARGET10",
    "C_TARGET10_REALIZED_EV",
    "E2_CONFIRMED_PULLBACK",
    "E5_BEST_ASSET_30M_BUCKET",
)
PULLBACK_ROUTES = {"MEMORY_RETEST", "RETEST_12", "ST_M1_SHORT_PULLBACK", "SMC_ORDER_BLOCK", "SMC_FVG"}

STATE_FILE = "t10v3_state.json"
PREV_STATE_FILE = "t10v3_state.prev.json"
MANIFEST_FILE = "t10v3_manifest.json"
TX_FILE = "t10v3_transaction.json"
LOCK_FILE = ".t10v3.lock"
MODEL_LEDGER_FILES = {m: f"{m.lower()}.ledger.json" for m in MODELS}


class IntegrityError(RuntimeError):
    """Raised on checksum mismatch, tx_id mismatch, rollback, or unrecoverable crash."""


class CheckpointError(RuntimeError):
    """Raised on missing, corrupted, non-monotonic, ahead, or uncheckpointed state."""


def load_model_config(path: str | Path | None = None) -> dict[str, Any]:
    """Load approved per-model constraints and cost policy from JSON config."""
    p = Path(path) if path is not None else CONFIG_PATH
    cfg = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("models"), dict):
        raise ValueError("Invalid TARGET10 V3 model config")
    return cfg


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _is_non_neg_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def _atomic_write_0600(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    dfd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
    return _sha256(data)


class ExternalCheckpoint:
    """Independent filesystem checkpoint witness stored strictly outside state_dir."""

    def __init__(self, path: str | Path, *, forbid_inside: str | Path | None = None) -> None:
        self.path = Path(path).resolve()
        if forbid_inside is not None:
            root = Path(forbid_inside).resolve()
            try:
                self.path.relative_to(root)
            except ValueError:
                pass
            else:
                raise CheckpointError("Checkpoint must NOT reside inside state_dir")

    def read(self) -> dict[str, Any] | None:
        try:
            if not self.path.exists():
                return None
            if self.path.is_dir():
                raise CheckpointError("CHECKPOINT_UNAVAILABLE: path is a directory")
            raw = self.path.read_text(encoding="utf-8")
        except CheckpointError:
            raise
        except OSError as exc:
            raise CheckpointError(f"CHECKPOINT_UNAVAILABLE: {exc}") from exc
        try:
            d = json.loads(raw)
        except Exception as exc:
            raise CheckpointError(f"CHECKPOINT_CORRUPTED: {exc}") from exc
        if (
            not isinstance(d, dict)
            or not isinstance(d.get("tx_id"), str)
            or not isinstance(d.get("manifest_sha256"), str)
            or not _is_non_neg_int(d.get("cycles"))
            or not _is_non_neg_int(d.get("seq"))
            or d["seq"] < 1
        ):
            raise CheckpointError("CHECKPOINT_INVALID_SCHEMA")
        return d

    def write(self, wit: Mapping[str, Any]) -> None:
        prev = self.read()
        if prev is None:
            if wit.get("seq") != 1:
                raise CheckpointError("CHECKPOINT_INVALID_INITIAL_SEQ")
        else:
            if int(wit["seq"]) != int(prev["seq"]) + 1:
                raise CheckpointError("CHECKPOINT_NON_MONOTONIC_SEQ")
            if int(wit["cycles"]) < int(prev["cycles"]):
                raise CheckpointError("CHECKPOINT_ROLLBACK_BLOCKED")
            if int(wit["cycles"]) == int(prev["cycles"]) and (
                wit["tx_id"] != prev["tx_id"] or wit["manifest_sha256"] != prev["manifest_sha256"]
            ):
                raise CheckpointError("CHECKPOINT_CYCLE_MUTATION_BLOCKED")
        _atomic_write_0600(self.path, (json.dumps(dict(wit), indent=2, sort_keys=True) + "\n").encode("utf-8"))


@contextmanager
def ledger_lock(state_dir: str | Path) -> Iterator[None]:
    target = Path(state_dir)
    target.mkdir(parents=True, exist_ok=True)
    os.chmod(target, 0o700)
    lp = target / LOCK_FILE
    fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _new_account(initial_balance: float = INITIAL_BALANCE_USDT) -> dict[str, Any]:
    return {
        "balance_usdt": float(initial_balance),
        "peak_balance_usdt": float(initial_balance),
        "max_dd_usdt": 0.0,
        "open_positions": {},
        "trades": [],
        "cancelled_orders": [],
        "unknown_events": [],
        "seen_buckets": [],
        "rejected": 0,
        "rejection_reasons": {},
    }


def initialize(source_sha: str, cutoff_ts: int, *, model_config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cfg = dict(model_config) if model_config is not None else load_model_config()
    init_bal = float(cfg.get("initial_balance_usdt", INITIAL_BALANCE_USDT))
    return {
        "version": VERSION,
        "mode": MODE_LABEL,
        "integration_policy":cfg.get("integration_policy","PACKAGE_REFERENCE"),
        "cutoff_ts": int(cutoff_ts),
        "cursor": {"source": str(source_sha), "ts": int(cutoff_ts)},
        "cycles": 0,
        "seen_entries": {},
        "seen_events": [],
        "baseline_history": [],  # closed Arm A net_r observations (empirical baseline only)
        "accounts": {m: _new_account(init_bal) for m in MODELS},
        "ml_passive_shadow": {"status": "PASSIVE_DIAGNOSTIC_ONLY", "trained_n": 0},
    }


def _tx_id(state: Mapping[str, Any]) -> str:
    payload = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256(payload)[:24]


def classify_tp_unified(reason: str, net_r: float, net_rr: float | None) -> dict[str, bool]:
    """Unified canonical TP classification (never conflates Profit Lock with exact TP exit)."""
    exact_tp = str(reason or "").upper() == "TAKE_PROFIT"
    near_full_tp = bool(net_rr is not None and net_rr > 0 and net_r >= 0.95 * net_rr)
    return {"exact_take_profit_exit": exact_tp, "near_full_tp_net_rr_proxy": near_full_tp}


def empirical_baseline_ev(baseline_history: Sequence[Mapping[str, Any]], planned_loss_usd: float) -> dict[str, Any]:
    """Simple, non-overfitting empirical baseline estimator (primary forecast method in V3)."""
    vals = [_num(r.get("net_r")) for r in baseline_history]
    vals = [v for v in vals if v is not None]
    n = len(vals)
    if n < 10:
        return {"ev_status": "EV_UNKNOWN", "n": n, "mean_net_r": None, "expected_pnl_usd": None}
    mean_r = sum(vals) / n
    return {
        "ev_status": "EMPIRICAL_BASELINE",
        "n": n,
        "mean_net_r": round(mean_r, 4),
        "expected_pnl_usd": round(mean_r * planned_loss_usd, 4),
    }


def resolve_rt_cost(ep: Mapping[str, Any], arm_a: Mapping[str, Any], cost_policy: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve round-trip trading cost fraction without mislabeling fallback 13 bps as actual cost."""
    for src in (arm_a, ep):
        frac = _num(src.get("round_trip_cost_frac") or src.get("rt_cost_frac"))
        if frac is not None and frac >= 0:
            return {"rt_cost_frac": frac, "cost_source": "OBSERVED_SOURCE_COST", "estimated_cost_used": False}
        bps = _num(src.get("round_trip_cost_bps") or src.get("rt_cost_bps"))
        if bps is not None and bps >= 0:
            return {"rt_cost_frac": bps / 10_000.0, "cost_source": "OBSERVED_SOURCE_COST", "estimated_cost_used": False}
        fee_bps = _num(src.get("fee_bps"))
        slip_bps = _num(src.get("slippage_bps"))
        if fee_bps is not None and fee_bps >= 0:
            total_bps = fee_bps + (slip_bps if (slip_bps is not None and slip_bps >= 0) else 0.0)
            return {"rt_cost_frac": total_bps / 10_000.0, "cost_source": "OBSERVED_SOURCE_COST", "estimated_cost_used": False}
        cost_usd = _num(src.get("cost_usd"))
        notional = _num(src.get("notional_usd") or src.get("notional"))
        if cost_usd is not None and cost_usd >= 0 and notional is not None and notional > 0:
            return {"rt_cost_frac": cost_usd / notional, "cost_source": "OBSERVED_SOURCE_COST", "estimated_cost_used": False}

    fallback_bps = _num(cost_policy.get("fallback_estimate_rt_bps"))
    fallback_frac = (fallback_bps / 10_000.0) if (fallback_bps is not None and fallback_bps >= 0) else 0.0013
    return {
        "rt_cost_frac": fallback_frac,
        "cost_source": "ESTIMATE_UNCONFIRMED",
        "estimated_cost_used": True,
    }


def _geometry(ep: Mapping[str, Any], rt_cost_frac: float) -> dict[str, float] | None:
    e = _num(ep.get("entry"))
    sl = _num(ep.get("initial_stop") or ep.get("stop"))
    tp = _num(ep.get("tp"))
    side = ep.get("side")
    if side not in (-1, 1) or not e or not sl or not tp or e <= 0:
        return None
    d = side * (e - sl)
    t = side * (tp - e)
    if d <= 0 or t <= 0:
        return None
    sl_frac = d / e
    tp_frac = t / e
    denom = sl_frac + rt_cost_frac
    if denom <= 0:
        return None
    return {
        "entry": e,
        "sl_frac": sl_frac,
        "tp_frac": tp_frac,
        "gross_rr": tp_frac / sl_frac,
        "net_rr": (tp_frac - rt_cost_frac) / denom,
        "rt_cost_frac": rt_cost_frac,
    }


def _bump_rej(acct: dict[str, Any], reason: str) -> None:
    acct["rejected"] = int(acct.get("rejected", 0)) + 1
    reasons = acct.setdefault("rejection_reasons", {})
    reasons[reason] = int(reasons.get(reason, 0)) + 1


def _record_unknown(acct: dict[str, Any], eid: str, code: str, event_ts: int, detail: str = "") -> None:
    acct.setdefault("unknown_events", []).append(
        {"identity": eid, "code": code, "event_ts": int(event_ts), "detail": detail}
    )


def _is_cost_adjusted_protected(pos: Mapping[str, Any], update: Mapping[str, Any]) -> tuple[bool, str]:
    """Confirm profitable breakeven AFTER trading costs. Never invent protection."""
    prot_net_r = _num(update.get("protection_net_r"))
    if update.get("protected_profit_lock") is True and prot_net_r is not None and prot_net_r > 0:
        return True, "CONFIRMED_PROFIT_LOCK_NET_POSITIVE"

    new_stop = _num(update.get("stop") or update.get("current_stop") or update.get("protected_stop"))
    entry = _num(pos.get("entry"))
    side = pos.get("side")
    rt_cost_frac = _num(pos.get("rt_cost_frac"))
    cost_confirmed = not bool(pos.get("estimated_cost_used", True))
    if (
        new_stop is not None
        and entry is not None
        and entry > 0
        and side in (-1, 1)
        and rt_cost_frac is not None
        and cost_confirmed
    ):
        # Stop must clear entry + round-trip cost in the profitable direction
        locked_frac = side * (new_stop - entry) / entry
        if locked_frac > rt_cost_frac:
            return True, "CONFIRMED_STOP_BEYOND_COST_BE"
        return False, "STOP_NOT_BEYOND_COST_BE"

    return False, "PROTECTION_DATA_INSUFFICIENT"


def _unprotected_slots_used(acct: Mapping[str, Any]) -> int:
    return sum(1 for p in acct["open_positions"].values() if not p.get("protected", False))


def _size_for_model(
    model: str,
    model_cfg: Mapping[str, Any],
    ep: Mapping[str, Any],
    geom: Mapping[str, float],
    free_cash: float,
) -> tuple[dict[str, float] | None, str | None]:
    if free_cash <= 0:
        return None, "INSUFFICIENT_MARGIN"

    rt_cost = geom["rt_cost_frac"]
    if model_cfg.get("use_source_risk_only") or not model_cfg.get("resize", True):
        # A_CONTROL: exact source notional, margin, leverage, and risk. NEVER fabricate 4.5 USDT!
        risk = _num(ep.get("risk_usd"))
        notional = _num(ep.get("notional_usd"))
        margin = _num(ep.get("margin_usd"))
        lev = _num(ep.get("leverage"))

        if notional is None and margin is not None and lev is not None and margin > 0 and lev > 0:
            notional = margin * lev
        if margin is None and notional is not None and lev is not None and notional > 0 and lev > 0:
            margin = notional / lev
        if lev is None and notional is not None and margin is not None and notional > 0 and margin > 0:
            lev = notional / margin

        if any(v is None or v <= 0 for v in (risk, notional, margin, lev)):
            return None, "UNKNOWN_CONTROL_PARAMS"
        if margin > free_cash + 1e-6:
            return None, "INSUFFICIENT_MARGIN"
        return (
            {
                "notional": float(notional),
                "margin": float(margin),
                "leverage": float(lev),
                "planned_loss": float(risk),
                "planned_net_tp": float(notional) * (geom["tp_frac"] - rt_cost),
            },
            None,
        )

    max_margin = _num(model_cfg.get("max_margin_usd"))
    max_lev = _num(model_cfg.get("max_leverage"))
    min_lev = _num(model_cfg.get("min_leverage"))
    max_risk = _num(model_cfg.get("max_risk_usd"))
    if max_margin is None or max_margin <= 0 or max_lev is None or max_lev <= 0 or max_risk is None or max_risk <= 0:
        return None, "INVALID_MODEL_CONFIG"
    min_lev = min_lev if (min_lev is not None and min_lev > 0) else 1.0
    if min_lev > max_lev:
        return None, "INVALID_MODEL_CONFIG"

    eff_margin = min(max_margin, free_cash)
    notional_cap = eff_margin * max_lev
    risk_notional = max_risk / (geom["sl_frac"] + rt_cost)
    notional = min(risk_notional, notional_cap)
    lev = min(max_lev, max(min_lev, notional / eff_margin))
    margin = notional / lev
    if margin > free_cash + 1e-6:
        return None, "INSUFFICIENT_MARGIN"
    return (
        {
            "notional": notional,
            "margin": margin,
            "leverage": lev,
            "planned_loss": notional * (geom["sl_frac"] + rt_cost),
            "planned_net_tp": notional * (geom["tp_frac"] - rt_cost),
        },
        None,
    )


def _causal_score(ep_norm: Mapping[str, Any], geom: Mapping[str, float] | None) -> tuple[float, float, float]:
    """Deterministic causal ranking key for same-timestamp candidates (no future data)."""
    if geom is None:
        return (-1e9, -1e9, -1e9)
    ctx = ep_norm.get("context") or {}
    q = _num(ctx.get("quality_score"))
    move_atr = _num(ctx.get("local_move_atr"))
    return (
        q if q is not None else 0.0,
        float(geom["net_rr"]),
        -(abs(move_atr) if move_atr is not None else 0.0),
    )


def _admit_entry(
    nxt: dict[str, Any],
    m: str,
    model_cfg: Mapping[str, Any],
    eid: str,
    ep_norm: Mapping[str, Any],
    geom: Mapping[str, float] | None,
    cost_info: Mapping[str, Any],
    *,
    e5_meta: Mapping[str, Any] | None = None,
) -> None:
    acct = nxt["accounts"][m]
    max_unprot = int(model_cfg.get("max_unprotected_slots", 2))
    if _unprotected_slots_used(acct) >= max_unprot:
        _bump_rej(acct, "SLOTS_FULL")
        return
    if geom is None:
        _bump_rej(acct, "INVALID_GEOMETRY")
        return
    used_margin = sum(float(p["margin"]) for p in acct["open_positions"].values())
    free_cash = max(0.0, float(acct["balance_usdt"]) - used_margin)
    strict=model_cfg.get("integration_policy")==protected.POLICY
    sz, sz_err = (protected.size(m,model_cfg,ep_norm,acct) if strict else _size_for_model(m,model_cfg,ep_norm,geom,free_cash))
    if sz is None:
        code = sz_err or "INSUFFICIENT_MARGIN"
        _bump_rej(acct, code)
        if code in ("UNKNOWN_CONTROL_PARAMS","INITIAL_OPEN_FILL_TIME_UNKNOWN","NATIVE_SIZING_UNKNOWN","CONTRACT_BOUNDS_UNKNOWN","PHASE_UNKNOWN"):
            _record_unknown(acct, eid, code, int(ep_norm["placed_ts"]), "decision evidence missing or inconsistent")
        return

    min_tp = float(model_cfg.get("min_net_tp_usd", 0.0))
    min_rr = float(model_cfg.get("min_net_rr", 0.0))
    if min_tp > 0 or min_rr > 0:
        if sz["planned_net_tp"] < min_tp or geom["net_rr"] < min_rr:
            _bump_rej(acct, "TARGET10_OR_RR_GATE")
            return

    if model_cfg.get("require_positive_baseline_ev"):
        ev = empirical_baseline_ev(nxt["baseline_history"], sz["gross_r_basis"] if strict else sz["planned_loss"])
        if ev["ev_status"] != "EMPIRICAL_BASELINE":
            _bump_rej(acct, "EV_UNKNOWN_REJECTED")
            return
        if float(ev["expected_pnl_usd"]) <= 0:
            _bump_rej(acct, "NEGATIVE_BASELINE_EV")
            return

    if model_cfg.get("pullback_routes_only"):
        move_atr = _num((ep_norm.get("context") or {}).get("local_move_atr"))
        max_move_atr = _num(model_cfg.get("max_move_atr")) or 2.0
        if str(ep_norm.get("route") or "") not in PULLBACK_ROUTES or (strict and move_atr is None) or (move_atr is not None and move_atr >= max_move_atr):
            _bump_rej(acct, "NOT_PULLBACK_SETUP")
            return

    pos: dict[str, Any] = {
        "identity": eid,
        "symbol": ep_norm["symbol"],
        "side": ep_norm["side"],
        "placed_ts": int(ep_norm["placed_ts"]),
        "entry": geom["entry"],
        "margin": round(sz["margin"], 4),
        "notional": round(sz["notional"], 4),
        "leverage": round(sz["leverage"], 4),
        "planned_loss": round(sz["planned_loss"], 4),
        "planned_net_tp": round(sz["planned_net_tp"], 4),
        "net_rr": round(geom["net_rr"], 4),
        "rt_cost_frac": geom["rt_cost_frac"],
        "cost_source": cost_info["cost_source"],
        "estimated_cost_used": bool(cost_info["estimated_cost_used"]),
        "protected": False,
        "protection_reason": "UNPROTECTED_INITIAL",
    }
    if strict:
        pos.update(sz)  # use full precision for risk and PnL; display rounding is separate
        pos["native_kind"]="PENDING_RESERVATION" if sz["source_phase"]=="PENDING_LIMIT" else "SOURCE_OPEN_PROXY"
        pos["fill_observed_ts"]=ep_norm.get("source_opened_ts") if sz["source_phase"]=="OPEN" else None
    if e5_meta is not None:
        pos.update(e5_meta)
    acct["open_positions"][eid] = pos


def advance(
    state: Mapping[str, Any],
    source_sha: str,
    ts: int,
    pairs: Mapping[str, Any],
    *,
    ancestry_checker: Callable[[str, str], bool] | None = None,
    model_config: Mapping[str, Any] | None = None,
    native_terminal_provenance: bool = False,
) -> dict[str, Any]:
    """Strictly forward-only, chronologically ordered state transition with zero look-ahead."""
    old_sha = state["cursor"]["source"]
    old_ts = int(state["cursor"]["ts"])
    if source_sha == old_sha and int(ts) == old_ts:
        return copy.deepcopy(dict(state))
    if int(ts) < old_ts:
        raise ValueError(f"Non-monotonic snapshot timestamp: {ts} < {old_ts}")
    if ancestry_checker is not None and not ancestry_checker(old_sha, source_sha):
        raise IntegrityError(f"Git rollback or divergence: {old_sha} -> {source_sha}")

    cfg = dict(model_config) if model_config is not None else load_model_config()
    strict=cfg.get("integration_policy")==protected.POLICY
    cost_policy = cfg.get("cost_policy") or {}
    models_cfg = cfg.get("models") or {}
    if strict != (state.get("integration_policy")==protected.POLICY):raise IntegrityError("Separate prospective proxy genesis required")

    nxt = copy.deepcopy(dict(state))
    cutoff = int(nxt["cutoff_ts"])
    seen_events = set(nxt.get("seen_events") or [])

    # Build unified chronological event queue: (event_ts, priority, eid, kind, payload)
    # priority: 0=OPEN, 1=PROTECT, 2=CANCEL, 3=CLOSE
    events: list[tuple[int, int, str, str, dict[str, Any]]] = []

    active_map = pairs.get("active") or {}
    if strict:
        # No continued risk release from a stale protection observation.
        for acct in nxt["accounts"].values():
            for pos in acct["open_positions"].values():
                pos.update(protected=False,protection_reason="AWAITING_CURRENT_COST_CONFIRMED_STOP")

    for eid, ep in active_map.items():
        if not isinstance(ep, Mapping):
            continue
        arm_a = (ep.get("arms") or {}).get("A") or {}
        phase = str(arm_a.get("phase") or ep.get("phase") or "OPEN").upper()
        placed_ts = int(ep.get("placed_ts") or 0)
        if eid not in nxt["seen_entries"] and placed_ts > cutoff and placed_ts <= int(ts) and (not strict or placed_ts==int(ts)):
            if phase in ("OPEN", "PENDING_LIMIT"):
                events.append((placed_ts, 0, str(eid), "OPEN", {"ep": ep, "arm_a": arm_a}))
        if strict and phase=="OPEN" and eid in nxt["seen_entries"]:
            fill=_num(arm_a.get("opened_ts"))
            if fill is not None and placed_ts<=fill<=int(ts):
                key=f"FILL:{eid}:{fill}"
                if key not in seen_events:
                    events.append((int(ts),1,str(eid),"FILL",{"event_key":key,"fill":fill}))
        # Optional protection update carried on active episode
        prot_ts = int(arm_a.get("protected_ts") or ep.get("protected_ts") or 0)
        has_prot_signal = any(k in arm_a for k in ("protected_profit_lock", "protection_net_r", "current_stop", "protected_stop")) or (
            arm_a.get("protected_profit_lock") is True
        )
        if has_prot_signal and prot_ts > cutoff and prot_ts <= int(ts) and (not strict or prot_ts==int(ts)):
            ek = f"PROTECT:{eid}:{prot_ts}"
            if ek not in seen_events:
                events.append((prot_ts, 1, str(eid), "PROTECT", {"update": arm_a, "event_key": ek}))
        # Optional LIMIT cancel/expiry carried in active map
        if phase in ("CANCELLED", "CANCELED", "EXPIRED"):
            c_ts = int(arm_a.get("end_ts") or arm_a.get("cancelled_ts") or ep.get("cancelled_ts") or ts)
            if c_ts > cutoff and c_ts <= int(ts):
                ek = f"CANCEL:{eid}:{c_ts}"
                if ek not in seen_events:
                    events.append((c_ts, 2, str(eid), "CANCEL", {"reason": phase, "event_key": ek}))

    # Explicit cancels list
    for c in (pairs.get("cancelled") or []):
        if not isinstance(c, Mapping):
            continue
        eid = str(c.get("identity") or "")
        c_ts = int(c.get("end_ts") or c.get("cancelled_ts") or ts)
        if eid and c_ts > cutoff and c_ts <= int(ts):
            ek = f"CANCEL:{eid}:{c_ts}"
            if ek not in seen_events:
                events.append((c_ts, 2, eid, "CANCEL", {"reason": str(c.get("reason") or "CANCELLED"), "event_key": ek}))

    # Explicit protection updates list
    for u in (pairs.get("protection_updates") or []):
        if not isinstance(u, Mapping):
            continue
        eid = str(u.get("identity") or "")
        p_ts = int(u.get("protected_ts") or u.get("ts") or ts)
        if eid and p_ts > cutoff and p_ts <= int(ts):
            ek = f"PROTECT:{eid}:{p_ts}"
            if ek not in seen_events:
                events.append((p_ts, 1, eid, "PROTECT", {"update": u, "event_key": ek}))

    # Results list: closes, cancels, or unconfirmed outcomes
    for r in (pairs.get("results") or []):
        if not isinstance(r, Mapping):
            continue
        eid = str(r.get("identity") or "")
        if not eid:
            continue
        arm = (r.get("arms") or {}).get("A") or {}
        status = str(arm.get("status") or "").lower()
        end_ts = int(arm.get("end_ts") or r.get("end_ts") or 0)
        if end_ts <= cutoff or end_ts > int(ts):
            continue
        if status in ("cancelled", "canceled", "expired"):
            ek = f"CANCEL:{eid}:{end_ts}"
            if ek not in seen_events:
                events.append((end_ts, 2, eid, "CANCEL", {"reason": status.upper(), "event_key": ek}))
        elif strict and status in ("censored","unknown"):
            ek=f"UNKNOWN:{eid}:{end_ts}"
            if ek not in seen_events:
                events.append((int(ts),3,eid,"UNRESOLVED",{"event_key":ek,"reason":arm.get("reason") or status}))
        elif status == "closed":
            ek = f"CLOSE:{eid}:{end_ts}"
            if ek not in seen_events:
                events.append((int(ts) if strict else end_ts, 3, eid, "CLOSE", {"result": r, "arm": arm, "event_key": ek, "native_end_ts":end_ts}))

    events.sort(key=lambda x: (x[0], x[1], x[2]))

    # Group OPEN events by exact placed_ts so E5 ranks ONLY causally available candidates
    i = 0
    while i < len(events):
        ev_ts, prio, eid, kind, payload = events[i]
        if kind == "OPEN":
            batch: list[tuple[str, dict[str, Any], dict[str, float] | None, dict[str, Any]]] = []
            j = i
            while j < len(events) and events[j][0] == ev_ts and events[j][3] == "OPEN":
                b_eid = events[j][2]
                ep = events[j][4]["ep"]
                arm_a = events[j][4]["arm_a"]
                if b_eid not in nxt["seen_entries"]:
                    ep_norm = {
                        "symbol": ep.get("symbol"),
                        "side": ep.get("side"),
                        "route": ep.get("route"),
                        "risk_usd": arm_a.get("risk_usd") if arm_a.get("risk_usd") is not None else ep.get("risk_usd"),
                        "notional_usd": arm_a.get("notional_usd") or arm_a.get("notional") or ep.get("notional_usd") or ep.get("notional"),
                        "margin_usd": arm_a.get("margin_usd") or arm_a.get("margin") or ep.get("margin_usd") or ep.get("margin"),
                        "leverage": arm_a.get("leverage") or ep.get("leverage"),
                        "placed_ts": ev_ts,
                        "entry": arm_a.get("entry") or ep.get("entry"),
                        "initial_stop": arm_a.get("initial_stop") or ep.get("initial_stop") or ep.get("stop"),
                        "tp": arm_a.get("tp") or ep.get("tp"),
                        "context": ep.get("context") or {},
                    }
                    cost_info = resolve_rt_cost(ep, arm_a, cost_policy)
                    if strict:
                        native=protected.evidence(ep,arm_a)
                        ep_norm.update(native_evidence=native,source_phase=arm_a.get('phase'),source_opened_ts=_num(arm_a.get('opened_ts')))
                        cost_info={'rt_cost_frac':native['cost_frac'] if native else 0.0013,
                                   'cost_source':'NATIVE_PLAN_COST_ESTIMATE' if native else 'UNKNOWN',
                                   'estimated_cost_used':True}
                    geom = _geometry(ep_norm, cost_info["rt_cost_frac"])
                    if strict and geom and native:
                        geom['net_rr']=native['target_frac']/native['loss_frac']

                    nxt["seen_entries"][b_eid] = {"placed_ts": ev_ts, "symbol": ep_norm["symbol"], "side": ep_norm["side"]}
                    batch.append((b_eid, ep_norm, geom, cost_info))
                j += 1

            # Non-E5 models evaluate in deterministic (eid) order
            for b_eid, ep_norm, geom, cost_info in batch:
                for m in MODELS:
                    if m == "E5_BEST_ASSET_30M_BUCKET":
                        continue
                    _admit_entry(nxt, m, models_cfg.get(m, {}), b_eid, ep_norm, geom, cost_info)

            # E5: strictly causal ranking ONLY among candidates available at exact same placed_ts
            if batch:
                e5_cfg = models_cfg.get("E5_BEST_ASSET_30M_BUCKET", {})
                bucket_ms = int(e5_cfg.get("bucket_ms", BUCKET_30M_MS))
                bucket = ev_ts // bucket_ms
                e5_acct = nxt["accounts"]["E5_BEST_ASSET_30M_BUCKET"]
                ranked = sorted(batch, key=lambda x: (_causal_score(x[1], x[2]), x[0]), reverse=True)
                sel_mode = "CAUSAL_RANKED_BATCH" if len(ranked) > 1 else "CAUSAL_SINGLE_AVAILABLE"
                for idx, (b_eid, ep_norm, geom, cost_info) in enumerate(ranked):
                    if bucket in e5_acct["seen_buckets"]:
                        reason = "NOT_BEST_IN_CAUSAL_BATCH" if (idx > 0 and len(ranked) > 1) else "BUCKET_ALREADY_SELECTED"
                        _bump_rej(e5_acct, reason)
                        continue
                    e5_meta = {
                        "selection_mode": sel_mode,
                        "batch_size": len(ranked),
                        "causal_rank_score": list(_causal_score(ep_norm, geom)),
                    }
                    before_open = b_eid in e5_acct["open_positions"]
                    _admit_entry(nxt, "E5_BEST_ASSET_30M_BUCKET", e5_cfg, b_eid, ep_norm, geom, cost_info, e5_meta=e5_meta)
                    if not before_open and b_eid in e5_acct["open_positions"]:
                        e5_acct["seen_buckets"].append(bucket)
            i = j
            continue

        ek = payload["event_key"]
        seen_events.add(ek)

        if strict and kind=="FILL":
            from datetime import datetime, timezone
            from zoneinfo import ZoneInfo
            night=datetime.fromtimestamp(payload["fill"]/1000,timezone.utc).astimezone(ZoneInfo("Europe/Kyiv")).hour<7
            for acct in nxt["accounts"].values():
                pos=acct["open_positions"].get(eid)
                if not pos or pos.get("native_kind")!="PENDING_RESERVATION":continue
                if night:
                    _bump_rej(acct,"QUIET_HOURS_LIMIT_FILL")
                    acct["cancelled_orders"].append({"identity":eid,"end_ts":int(ts),"reason":"MODEL_REFUSED_NIGHT_SOURCE_FILL"})
                    del acct["open_positions"][eid]
                else:pos.update(native_kind="SOURCE_LIMIT_FILL_PROXY",fill_observed_ts=payload["fill"])
        elif strict and kind=="UNRESOLVED":
            for acct in nxt["accounts"].values():
                pos=acct["open_positions"].get(eid)
                if pos:
                    pos.update(protected=False,native_kind="UNRESOLVED_SOURCE_TERMINAL")
                    _record_unknown(acct,eid,"UNVERIFIED_TERMINAL_OUTCOME",ev_ts,str(payload["reason"]))
        elif kind == "PROTECT":
            upd = payload["update"]
            for m in MODELS:
                acct = nxt["accounts"][m]
                pos = acct["open_positions"].get(eid)
                if pos is None:
                    continue
                ok, reason = _is_cost_adjusted_protected(pos, upd)
                if strict and not (ev_ts==int(ts) and pos.get("fill_observed_ts") is not None and upd.get("cost_complete") is True and _num(upd.get("opened_ts")) is not None and
                                   pos["placed_ts"]<=upd["opened_ts"]<=ev_ts and upd.get("quality")=="OBSERVED_M1"):
                    ok,reason=False,"PROTECTION_NOT_VERIFIED_WITH_FEES_AND_FILL"
                if ok:
                    pos["protected"] = True
                    pos["protection_reason"] = reason
                else:
                    pos["protected"] = False
                    pos["protection_reason"] = reason
                    _record_unknown(acct, eid, "PROTECTION_UNCONFIRMED", ev_ts, reason)

        elif kind == "CANCEL":
            reason = payload["reason"]
            for m in MODELS:
                acct = nxt["accounts"][m]
                pos = acct["open_positions"].get(eid)
                if pos is None:
                    continue
                if strict and (pos.get("native_kind")!="PENDING_RESERVATION" or pos.get("fill_observed_ts") is not None):
                    # An expired order cannot liquidate a confirmed open or unresolved holding.
                    pos.update(protected=False,native_kind="UNRESOLVED_SOURCE_TERMINAL")
                    _record_unknown(acct,eid,"CANCEL_CONFLICTS_WITH_HELD_STATE",int(ts),reason)
                    continue
                del acct["open_positions"][eid]
                acct.setdefault("cancelled_orders", []).append(
                    {"identity": eid, "symbol": pos["symbol"], "end_ts": ev_ts, "reason": reason}
                )

        elif kind == "CLOSE":
            r = payload["result"]
            arm = payload["arm"]
            quality = str(arm.get("quality") or "")
            net_r = _num(arm.get("net_r"))
            reason = str(arm.get("reason") or "")
            native_open=_num(arm.get("opened_ts")); original=nxt["seen_entries"].get(eid,{})
            ordered=not strict or (native_open is not None and original.get("placed_ts",int(ts)+1)<=native_open<=payload["native_end_ts"]<=int(ts)
                and (native_terminal_provenance or (arm.get("exit_quality")=="OBSERVED_M1" and _num(arm.get("exit_quality_ts"))==payload["native_end_ts"]))
                and any(a["open_positions"].get(eid,{}).get("fill_observed_ts")==native_open for a in nxt["accounts"].values()))
            if quality != "OBSERVED_M1" or net_r is None or not ordered:
                for m in MODELS:
                    acct = nxt["accounts"][m]
                    if eid in acct["open_positions"]:
                        if strict:acct["open_positions"][eid].update(protected=False,native_kind="UNRESOLVED_SOURCE_TERMINAL")
                        _record_unknown(acct, eid, "UNVERIFIED_CLOSE_OUTCOME", ev_ts, f"quality={quality}")
                i += 1
                continue

            if eid not in nxt["seen_entries"]:
                i += 1
                continue
            if not any(eid == h.get("identity") for h in nxt["baseline_history"]):
                nxt["baseline_history"].append(
                    {"identity": eid, "net_r": net_r, "reason": reason, "end_ts": ev_ts, "context": r.get("context") or {}, "side": r.get("side")}
                )
            for m in MODELS:
                acct = nxt["accounts"][m]
                pos = acct["open_positions"].pop(eid, None)
                if pos is None:
                    continue
                # V178 net_r is net of costs in initial price-risk R, not stressed net-loss R.
                pnl = round(net_r * float(pos["gross_r_basis"] if strict else pos["planned_loss"]), 4)
                bal = round(float(acct["balance_usdt"]) + pnl, 4)
                peak = max(float(acct["peak_balance_usdt"]), bal)
                dd = max(float(acct["max_dd_usdt"]), round(peak - bal, 4))
                acct["balance_usdt"] = bal
                acct["peak_balance_usdt"] = peak
                acct["max_dd_usdt"] = dd
                tp_cls = classify_tp_unified(reason, net_r, pos.get("net_rr"))
                acct["trades"].append(
                    {
                        "identity": eid,
                        "symbol": pos["symbol"],
                        "end_ts": payload.get("native_end_ts",ev_ts),
                        "observed_ts": ev_ts,
                        "net_r": round(net_r, 4),
                        "net_usd": pnl,
                        "reason": reason,
                        "peak_r": _num(arm.get("peak_r")),
                        "trough_r": _num(arm.get("trough_r")),
                        "cost_source": pos.get("cost_source", "ESTIMATE_UNCONFIRMED"),
                        "estimated_cost_used": bool(pos.get("estimated_cost_used", True)),
                        **tp_cls,
                    }
                )
                acct["trades"].sort(key=lambda t: (t["end_ts"], t["identity"]))
        i += 1

    # Passive ML diagnostic update (NEVER used for trade admission)
    if len(nxt["baseline_history"]) >= 20:
        ml = MultiOutcomeModel()
        ml.fit(nxt["baseline_history"])
        nxt["ml_passive_shadow"] = {"status": "PASSIVE_DIAGNOSTIC_ONLY", "trained_n": ml.trained_n, "ready": ml.ready}

    nxt["seen_events"] = sorted(seen_events)
    nxt["cursor"] = {"source": str(source_sha), "ts": int(ts)}
    nxt["cycles"] = int(nxt["cycles"]) + 1
    return nxt


def _write_unlocked(
    state: Mapping[str, Any],
    target: Path,
    *,
    simulate_crash_after: str | None = None,
    checkpoint: ExternalCheckpoint | None = None,
    update_checkpoint: bool = True,
) -> None:
    state_path = target / STATE_FILE
    prev_path = target / PREV_STATE_FILE
    manifest_path = target / MANIFEST_FILE
    tx_path = target / TX_FILE

    prev_sha = None
    if state_path.exists():
        prev_bytes = state_path.read_bytes()
        prev_sha = _atomic_write_0600(prev_path, prev_bytes)

    tx_id = _tx_id(state)
    _atomic_write_0600(tx_path, json.dumps({"tx_id": tx_id, "status": "COMMITTING", "prev_state_sha256": prev_sha}, sort_keys=True).encode("utf-8"))

    checksums: dict[str, str] = {}
    state_bytes = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
    checksums[STATE_FILE] = _atomic_write_0600(state_path, state_bytes)
    if simulate_crash_after == STATE_FILE:
        raise RuntimeError("Simulated crash after state write")

    for m, fname in MODEL_LEDGER_FILES.items():
        data = (json.dumps({"version": VERSION, "mode": MODE_LABEL, "model": m, "cycles": state["cycles"], "account": state["accounts"][m]}, indent=2, sort_keys=True) + "\n").encode("utf-8")
        checksums[fname] = _atomic_write_0600(target / fname, data)
        if simulate_crash_after == fname:
            raise RuntimeError(f"Simulated crash after {fname}")

    manifest = {"version": VERSION, "mode": MODE_LABEL, "tx_id": tx_id, "cursor": state["cursor"], "cycles": state["cycles"], "checksums": checksums}
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_0600(manifest_path, manifest_bytes)
    if simulate_crash_after == MANIFEST_FILE:
        raise RuntimeError("Simulated crash after manifest write")

    _atomic_write_0600(tx_path, json.dumps({"tx_id": tx_id, "status": "COMMITTED", "prev_state_sha256": prev_sha}, sort_keys=True).encode("utf-8"))
    if simulate_crash_after == "PRE_CHECKPOINT":
        raise RuntimeError("Simulated crash between local COMMITTED and external checkpoint update")

    if checkpoint is not None and update_checkpoint:
        prev_wit = checkpoint.read()
        prev_seq = int(prev_wit["seq"]) if prev_wit else 0
        checkpoint.write(
            {
                "version": VERSION,
                "tx_id": tx_id,
                "cycles": int(state["cycles"]),
                "manifest_sha256": _sha256(manifest_bytes),
                "seq": prev_seq + 1,
            }
        )


def write_state(state: Mapping[str, Any], state_dir: str | Path, *, simulate_crash_after: str | None = None, checkpoint: ExternalCheckpoint | None = None) -> None:
    raise CheckpointError("HOLD_USE_GUARDED_TARGET10_RUNNER")


def reconcile_checkpoint(state_dir: str | Path, checkpoint: ExternalCheckpoint) -> dict[str, Any]:
    """Public reconciliation requires separately audited recovery authority."""
    raise CheckpointError("HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED")

def _reconcile_checkpoint(state_dir: str | Path, checkpoint: ExternalCheckpoint) -> dict[str, Any]:
    """Internal recovery primitive; not an operational entrypoint."""
    with ledger_lock(state_dir):
        target = Path(state_dir)
        wit = checkpoint.read()
        if wit is None:
            raise CheckpointError("CHECKPOINT_MISSING_FOR_EXISTING_STATE")
        tx = json.loads((target / TX_FILE).read_text(encoding="utf-8"))
        if tx.get("status") != "COMMITTED":
            raise IntegrityError("Cannot reconcile non-COMMITTED transaction")
        manifest_bytes = (target / MANIFEST_FILE).read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        if int(manifest["cycles"]) != int(wit["cycles"]) + 1:
            raise CheckpointError("RECONCILE_BLOCKED: cycle delta != 1")
        prev_path = target / PREV_STATE_FILE
        expected_prev_sha = tx.get("prev_state_sha256")
        if not expected_prev_sha or not prev_path.exists():
            raise CheckpointError("RECONCILE_BLOCKED: missing prev_state")
        prev_raw = prev_path.read_bytes()
        if _sha256(prev_raw) != expected_prev_sha:
            raise CheckpointError("RECONCILE_BLOCKED: prev_state checksum mismatch")
        prev_state = json.loads(prev_raw.decode("utf-8"))
        if int(prev_state["cycles"]) != int(wit["cycles"]) or _tx_id(prev_state) != wit["tx_id"]:
            raise CheckpointError("RECONCILE_BLOCKED: prev_state does not match checkpoint witness")
        state = read_verified_state(target, auto_recover=False, checkpoint=checkpoint, allow_uncheckpointed_ahead=True)
        checkpoint.write(
            {
                "version": VERSION,
                "tx_id": manifest["tx_id"],
                "cycles": int(manifest["cycles"]),
                "manifest_sha256": _sha256(manifest_bytes),
                "seq": int(wit["seq"]) + 1,
            }
        )
        return state


def _recover_if_interrupted(target: Path, *, checkpoint: ExternalCheckpoint | None = None) -> bool:
    tx_path = target / TX_FILE
    if not tx_path.exists():
        return False
    tx = json.loads(tx_path.read_text(encoding="utf-8"))
    if tx.get("status") == "COMMITTED":
        return False
    prev_path = target / PREV_STATE_FILE
    expected_sha = tx.get("prev_state_sha256")
    if not expected_sha or not prev_path.exists():
        raise IntegrityError("UNRECOVERABLE_TRANSACTION: missing state.prev.json")
    raw = prev_path.read_bytes()
    if _sha256(raw) != expected_sha:
        raise IntegrityError("UNRECOVERABLE_TRANSACTION: state.prev.json checksum mismatch")
    prev_state = json.loads(raw.decode("utf-8"))
    if checkpoint is not None:
        wit = checkpoint.read()
        if wit is None:
            raise CheckpointError("CHECKPOINT_MISSING_FOR_EXISTING_STATE")
        if int(prev_state["cycles"]) < int(wit["cycles"]):
            raise CheckpointError("RECOVERY_BLOCKED_CHECKPOINT_AHEAD")
    _write_unlocked(prev_state, target, checkpoint=checkpoint, update_checkpoint=False)
    return True


def read_verified_state(
    state_dir: str | Path,
    *,
    auto_recover: bool = False,
    checkpoint: ExternalCheckpoint | None = None,
    allow_uncheckpointed_ahead: bool = False,
) -> dict[str, Any]:
    target = Path(state_dir)
    if auto_recover:
        raise CheckpointError("HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED")
    tx = json.loads((target / TX_FILE).read_text(encoding="utf-8"))
    if tx.get("status") != "COMMITTED":
        raise IntegrityError("Interrupted transaction detected")
    manifest_bytes = (target / MANIFEST_FILE).read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if tx.get("tx_id") != manifest.get("tx_id"):
        raise IntegrityError("TX_ID_MISMATCH: transaction vs manifest")
    for fname in (STATE_FILE, *MODEL_LEDGER_FILES.values()):
        actual = _sha256((target / fname).read_bytes())
        if actual != (manifest.get("checksums") or {}).get(fname):
            raise IntegrityError(f"Checksum mismatch for {fname}")
    state = json.loads((target / STATE_FILE).read_text(encoding="utf-8"))
    if manifest.get("tx_id") != _tx_id(state):
        raise IntegrityError("TX_ID_MISMATCH: manifest vs state")
    if checkpoint is not None:
        wit = checkpoint.read()
        if wit is None:
            raise CheckpointError("CHECKPOINT_MISSING_FOR_EXISTING_STATE")
        if int(manifest["cycles"]) < int(wit["cycles"]):
            raise CheckpointError("LOCAL_ROLLBACK_DETECTED")
        if int(manifest["cycles"]) > int(wit["cycles"]) and not allow_uncheckpointed_ahead:
            raise CheckpointError("UNCHECKPOINTED_LOCAL_ADVANCEMENT")
        if int(manifest["cycles"]) == int(wit["cycles"]) and (
            manifest["tx_id"] != wit["tx_id"] or _sha256(manifest_bytes) != wit["manifest_sha256"]
        ):
            raise CheckpointError("CHECKPOINT_MISMATCH")
    return state


def safe_status(state: Mapping[str, Any], status: str, *, processed_commits: int = 0, checkpoint_mode: str = "EXTERNAL_CHECKPOINT") -> dict[str, Any]:
    """Privacy-by-default operational status (zero balances, PnL, symbols, or trade logs)."""
    elapsed_days = round(max(0, int(state["cursor"]["ts"]) - int(state["cutoff_ts"])) / DAY_MS, 2)
    min_closed = min(len(state["accounts"][m]["trades"]) for m in MODELS)
    gate_ready = min_closed >= MIN_CLOSED_FOR_GATE and elapsed_days >= MIN_DAYS_FOR_GATE
    return {
        "version": VERSION,
        "mode": MODE_LABEL,
        "status": status,
        "cycles": int(state["cycles"]),
        "processed_commits": processed_commits,
        "elapsed_days": elapsed_days,
        "min_closed_per_model": min_closed,
        "evaluation_gate": "READY_FOR_REVIEW" if gate_ready else "KEEP_OBSERVING",
        "checkpoint_mode": checkpoint_mode,
        "integrity": "OK",
    }


def private_summary(state: Mapping[str, Any]) -> dict[str, Any]:
    models_out = {}
    for m in MODELS:
        a = state["accounts"][m]
        tr = a["trades"]
        n = len(tr)
        wins = [t["net_usd"] for t in tr if t["net_usd"] > 0]
        losses = [t["net_usd"] for t in tr if t["net_usd"] <= 0]
        gw, gl = sum(wins), abs(sum(losses))
        models_out[m] = {
            "balance_usdt": a["balance_usdt"],
            "max_dd_usdt": a["max_dd_usdt"],
            "open_positions_total": len(a["open_positions"]),
            "unprotected_slots_used": _unprotected_slots_used(a),
            "reserved_margin_usdt": round(sum(p["margin"] for p in a["open_positions"].values()), 4),
            "closed": n,
            "cancelled": len(a.get("cancelled_orders") or []),
            "unknown_events": len(a.get("unknown_events") or []),
            "rejected": a["rejected"],
            "wr_pct": round(100.0 * len(wins) / n, 2) if n else None,
            "pf": round(gw / gl, 4) if gl > 0 else (None if gw == 0 else float("inf")),
            "exact_take_profit_pct": round(100.0 * sum(1 for t in tr if t["exact_take_profit_exit"]) / n, 2) if n else None,
            "near_full_tp_net_rr_pct": round(100.0 * sum(1 for t in tr if t["near_full_tp_net_rr_proxy"]) / n, 2) if n else None,
        }
    return {"version": VERSION, "mode": MODE_LABEL, "cycles": state["cycles"], "models": models_out}
