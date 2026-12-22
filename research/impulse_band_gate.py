"""Isolated causal impulse-band admission gate (research-only, default-off).

Filters entries using the already-computed, strictly causal M5 wave magnitude
``context["local_move_atr"]`` (from closed M5 candles where ``bar_ts + 300_000 <= now``):

- Rejects dead/choppy impulse entries where ``local_move_atr < min_move_atr`` (default 0.5).
- Rejects late/overextended chase entries where ``local_move_atr >= max_move_atr`` (default 2.0).
- Fails open (``ALLOW_UNKNOWN``) when ``local_move_atr`` is missing, None, non-numeric,
  non-finite, or negative — unknown data is never coerced to zero.

This module has zero runtime hooks into ``alfa_runtime.py``, does not modify SL/TP/BE,
position sizing, leverage, portfolio risk caps, Shadow books, or primary PAPER.

CLI replay:
    python3 -m research.impulse_band_gate /path/to/multi_scanner_memory.json
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

DEFAULT_MIN_MOVE_ATR = 0.5
DEFAULT_MAX_MOVE_ATR = 2.0
WEAK_ROUTE_PAPER_V1 = frozenset(
    ("EARLY_TREND_M1", "LOCAL_M1_IGNITION", "SMC_ACCUMULATION", "RETEST_12")
)


@dataclass(frozen=True)
class ImpulseBandVerdict:
    decision: str  # "ALLOW" | "VETO" | "ALLOW_UNKNOWN"
    reason: str
    local_move_atr: float | None

    @property
    def allowed(self) -> bool:
        return self.decision != "VETO"


def _parse_move_atr(context: Mapping[str, Any] | None) -> float | None:
    if not isinstance(context, Mapping):
        return None
    raw = context.get("local_move_atr")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


def evaluate_impulse_band(
    context: Mapping[str, Any] | None,
    *,
    min_move_atr: float = DEFAULT_MIN_MOVE_ATR,
    max_move_atr: float = DEFAULT_MAX_MOVE_ATR,
) -> ImpulseBandVerdict:
    """Evaluate a single candidate using only causal placement-time context."""
    if (type(min_move_atr) not in (int, float) or type(max_move_atr) not in (int, float)
            or not math.isfinite(min_move_atr) or not math.isfinite(max_move_atr)
            or not 0 <= min_move_atr < max_move_atr):
        raise ValueError("Require 0 <= min_move_atr < max_move_atr")
    val = _parse_move_atr(context)
    if val is None:
        return ImpulseBandVerdict("ALLOW_UNKNOWN", "MISSING_OR_INVALID_MOVE_ATR", None)
    if val < min_move_atr:
        return ImpulseBandVerdict("VETO", "CHOP_WEAK_IMPULSE", val)
    if val >= max_move_atr:
        return ImpulseBandVerdict("VETO", "LATE_OVEREXTENDED_IMPULSE", val)
    return ImpulseBandVerdict("ALLOW", "IN_IMPULSE_BAND", val)


def is_gate_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Default-off guard; never activates automatically in primary PAPER."""
    if not env:
        return False
    return str(env.get("ALFA_IMPULSE_BAND_GATE", "")).strip().lower() in ("1", "true", "yes")


def _metrics(rows: Sequence[Mapping[str, Any]], r_getter: Callable[[Mapping[str, Any]], float]) -> dict[str, Any]:
    rs: list[float] = []
    for row in rows:
        try:
            rv = float(r_getter(row))
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(rv):
            rs.append(rv)
    if not rs:
        return {"n": 0, "wins": 0, "wr_pct": None, "net_r": 0.0, "avg_r": None, "pf": None, "mdd_r": 0.0}
    wins = [r for r in rs if r > 0.0]
    losses = [r for r in rs if r < 0.0]
    gw = sum(wins)
    gl = abs(sum(losses))
    eq = peak = mdd = 0.0
    for r in rs:
        eq += r
        if eq > peak:
            peak = eq
        if peak - eq > mdd:
            mdd = peak - eq
    return {
        "n": len(rs),
        "wins": len(wins),
        "wr_pct": round(100.0 * len(wins) / len(rs), 1),
        "net_r": round(sum(rs), 4),
        "avg_r": round(sum(rs) / len(rs), 4),
        "pf": round(gw / gl, 4) if gl > 0.0 else None,
        "mdd_r": round(mdd, 4),
    }


def _decode_base_probes(memory: Mapping[str, Any]) -> list[dict[str, Any]]:
    book = memory.get("parallel_v164", {}).get("books", {}).get("V168_PROFIT_5_7", {})
    ph = book.get("v168_probe_history") or {}
    schemas = ph.get("schemas") or []
    rows: list[dict[str, Any]] = []
    for raw in ph.get("rows") or []:
        idx = raw[0]
        cols = schemas[idx] if isinstance(schemas, list) else schemas.get(str(idx), [])
        rec = dict(zip(cols, raw[1:]))
        if rec.get("v168_tp_band") == "BASE" and rec.get("net_r") is not None:
            rows.append(rec)
    rows.sort(key=lambda r: int(r.get("placed_ts") or r.get("opened_ts") or 0))
    return rows


def _decode_strict_pairs(memory: Mapping[str, Any]) -> list[dict[str, Any]]:
    book = memory.get("parallel_v164", {}).get("books", {}).get("V168_PROFIT_5_7", {})
    pairs = book.get("v178_pairs", {}).get("results") or []
    out = [
        x
        for x in pairs
        if (x.get("arms") or {}).get("A", {}).get("quality") == "OBSERVED_M1"
        and str((x.get("arms") or {}).get("A", {}).get("status", "")).lower() == "closed"
        and (x.get("arms") or {}).get("A", {}).get("net_r") is not None
    ]
    out.sort(key=lambda r: int(r.get("placed_ts") or 0))
    return out


def replay_snapshot(
    memory: Mapping[str, Any],
    *,
    min_move_atr: float = DEFAULT_MIN_MOVE_ATR,
    max_move_atr: float = DEFAULT_MAX_MOVE_ATR,
    train_fraction: float = 0.6,
) -> dict[str, Any]:
    """Compare baseline, WEAK4 veto, and impulse-band gate chronologically."""
    def _summarize(
        rows: list[dict[str, Any]],
        r_getter: Callable[[Mapping[str, Any]], float],
        ctx_getter: Callable[[Mapping[str, Any]], Mapping[str, Any] | None],
        route_getter: Callable[[Mapping[str, Any]], str],
    ) -> dict[str, Any]:
        split = int(len(rows) * train_fraction)
        parts = {"all": rows, "train": rows[:split], "val": rows[split:]}
        modes = {
            "baseline_pre_veto": lambda r: True,
            "current_main_weak4": lambda r: route_getter(r) not in WEAK_ROUTE_PAPER_V1,
            "main_plus_impulse_band": lambda r: (
                route_getter(r) not in WEAK_ROUTE_PAPER_V1
                and evaluate_impulse_band(
                    ctx_getter(r), min_move_atr=min_move_atr, max_move_atr=max_move_atr
                ).allowed
            ),
            "only_impulse_band": lambda r: evaluate_impulse_band(
                ctx_getter(r), min_move_atr=min_move_atr, max_move_atr=max_move_atr
            ).allowed,
        }
        def stratified(selected):
            known = [r for r in selected if _parse_move_atr(ctx_getter(r)) is not None]
            unknown = [r for r in selected if _parse_move_atr(ctx_getter(r)) is None]
            # Retain original fail-open aggregate for reproducibility, not as proof of ATR coverage.
            return {**_metrics(selected, r_getter),
                    "known_atr_count": len(known), "unknown_atr_count": len(unknown),
                    "known_atr": _metrics(known, r_getter), "unknown_atr": _metrics(unknown, r_getter)}
        return {
            mode_name: {
                part_name: stratified([r for r in part_rows if pred(r)])
                for part_name, part_rows in parts.items()
            }
            for mode_name, pred in modes.items()
        }

    base_probes = _decode_base_probes(memory)
    strict_pairs = _decode_strict_pairs(memory)
    return {
        "params": {"min_move_atr": min_move_atr, "max_move_atr": max_move_atr, "train_fraction": train_fraction},
        "v168_base_probes": _summarize(
            base_probes,
            lambda r: float(r["net_r"]),
            lambda r: r.get("v178_context"),
            lambda r: str(r.get("v167_route") or ""),
        ),
        "v178_strict_a": _summarize(
            strict_pairs,
            lambda r: float(r["arms"]["A"]["net_r"]),
            lambda r: r.get("context"),
            lambda r: str(r.get("route") or ""),
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        sys.stderr.write("Usage: python3 -m research.impulse_band_gate <memory.json>\n")
        return 2
    with open(args[0], "r", encoding="utf-8") as fh:
        memory = json.load(fh)
    report = replay_snapshot(memory)
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
