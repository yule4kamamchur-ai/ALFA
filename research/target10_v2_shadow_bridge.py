"""Shadow ledger bridge for TARGET10 Adaptive V2.

Reuses ALFA's existing private-ledger conventions (0700 dir, 0600 files,
fcntl.flock, atomic temp replace, SHA-256 checksum, privacy-by-default output)
WITHOUT modifying HELIUM, main, primary PAPER, or existing Shadow A/B/C books.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

from .target10_outcome_model import MultiOutcomeModel
from .target10_v2_engine import INITIAL_BALANCE_USDT, _geometry_metrics, _size_position

VERSION = "TARGET10_ADAPTIVE_V2_SHADOW"
MODELS = ("A_CONTROL", "B_TARGET10_V2", "C_TARGET10_V2_REALIZED_EV")
LOCK_FILE = ".t10v2.lock"
STATE_FILE = "t10v2_state.json"
MANIFEST_FILE = "t10v2_manifest.json"


@contextmanager
def _lock(state_dir: Path) -> Iterator[None]:
    state_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)
    lp = state_dir / LOCK_FILE
    fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _atomic_write_0600(path: Path, data: bytes) -> str:
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return hashlib.sha256(data).hexdigest()


def init_shadow_state(state_dir: str | Path, cutoff_ts: int) -> dict[str, Any]:
    target = Path(state_dir)
    with _lock(target):
        if (target / STATE_FILE).exists():
            raise ValueError("Refusing to overwrite existing TARGET10 V2 shadow state")
        state = {
            "version": VERSION,
            "cutoff_ts": int(cutoff_ts),
            "cycles": 0,
            "accounts": {m: {"balance_usdt": INITIAL_BALANCE_USDT, "trades": [], "seen": []} for m in MODELS},
        }
        raw = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
        sha = _atomic_write_0600(target / STATE_FILE, raw)
        _atomic_write_0600(
            target / MANIFEST_FILE,
            (json.dumps({"version": VERSION, "state_sha256": sha, "cycles": 0}, sort_keys=True) + "\n").encode("utf-8"),
        )
        return {"status": "INITIALIZED", "version": VERSION, "cycles": 0}


def evaluate_shadow_signal(
    signal: Mapping[str, Any],
    model: MultiOutcomeModel,
    *,
    available_balances: Mapping[str, float] | None = None,
) -> dict[str, dict[str, Any]]:
    """Read-only per-model evaluation for prospective Shadow accumulation."""
    bal = available_balances or {}
    geom = _geometry_metrics(signal)
    out: dict[str, dict[str, Any]] = {}
    for name in MODELS:
        if geom is None:
            out[name] = {"accepted": False, "reason": "INVALID_GEOMETRY"}
            continue
        is_ctrl = name == "A_CONTROL"
        sz = _size_position(
            signal,
            geom,
            is_control=is_ctrl,
            available_cash=float(bal.get(name, INITIAL_BALANCE_USDT)),
        )
        if sz is None:
            out[name] = {"accepted": False, "reason": "INSUFFICIENT_FREE_MARGIN"}
            continue
        pred = model.predict(signal, planned_loss_usd=sz["planned_loss"])
        if name == "A_CONTROL":
            accepted, reason = True, "OK"
        elif name == "B_TARGET10_V2":
            accepted = sz["planned_net_tp"] >= 10.0 and geom["net_rr"] >= 1.93
            reason = "OK" if accepted else "TARGET10_OR_RR_GATE"
        else:
            if pred["ev_status"] != "ESTIMATED" or pred["expected_realized_pnl_usd"] is None:
                accepted, reason = False, "EV_UNKNOWN_REJECTED"
            elif pred["expected_realized_pnl_usd"] <= 0:
                accepted, reason = False, "NEGATIVE_REALIZED_EV"
            elif sz["planned_net_tp"] < 10.0 or geom["net_rr"] < 1.93:
                accepted, reason = False, "TARGET10_OR_RR_GATE"
            else:
                accepted, reason = True, "OK"
        out[name] = {
            "accepted": accepted,
            "reason": reason,
            "planned_loss_usd": round(sz["planned_loss"], 4),
            "planned_net_tp_usd": round(sz["planned_net_tp"], 4),
            "net_rr": round(geom["net_rr"], 4),
            **pred,
        }
    return out
