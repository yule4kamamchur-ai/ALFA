"""Isolated Shadow observer for impulse band [0.5, 2.0) excluding EARLY_TREND_M1.

Re-includes ``RETEST_12``, ``SMC_ACCUMULATION``, and ``LOCAL_M1_IGNITION`` strictly
for Shadow observation when causal ``context["local_move_atr"]`` is within
``[0.5, 2.0)`` (or fails open on missing/invalid values). ``EARLY_TREND_M1``
remains unconditionally vetoed.

Zero runtime hooks into ``alfa_runtime.py`` or primary ``PAPER``; does not modify
SL/TP/BE, position sizing, leverage, portfolio caps, or existing Shadow books.

CLI replay:
    python3 -m research.shadow_impulse_rehab /path/to/multi_scanner_memory.json
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

DEFAULT_MIN_MOVE_ATR = 0.5
DEFAULT_MAX_MOVE_ATR = 2.0
EXCLUDED_ROUTES = frozenset(("EARLY_TREND_M1",))
REHABILITATED_ROUTES = frozenset(("RETEST_12", "SMC_ACCUMULATION", "LOCAL_M1_IGNITION"))
WEAK_ROUTE_PAPER_V1 = EXCLUDED_ROUTES | REHABILITATED_ROUTES


@dataclass(frozen=True)
class ShadowVerdict:
    decision: str  # "ALLOW" | "ALLOW_UNKNOWN" | "VETO"
    reason: str
    route: str
    rehabilitated: bool
    local_move_atr: float | None

    @property
    def allowed(self) -> bool:
        return self.decision != "VETO"


def is_shadow_observer_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Default-off guard; never activates automatically in primary PAPER."""
    if not env:
        return False
    return str(env.get("ALFA_SHADOW_IMPULSE_REHAB", "")).strip().lower() in ("1", "true", "yes")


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


def evaluate_shadow_candidate(
    route: str,
    context: Mapping[str, Any] | None,
    *,
    min_move_atr: float = DEFAULT_MIN_MOVE_ATR,
    max_move_atr: float = DEFAULT_MAX_MOVE_ATR,
) -> ShadowVerdict:
    """Evaluate a candidate strictly from placement-time route and causal context."""
    if (type(min_move_atr) not in (int, float) or type(max_move_atr) not in (int, float)
            or not math.isfinite(min_move_atr) or not math.isfinite(max_move_atr)
            or not 0 <= min_move_atr < max_move_atr):
        raise ValueError("Require 0 <= min_move_atr < max_move_atr")
    norm_route = str(route or "").strip().upper()
    is_rehab = norm_route in REHABILITATED_ROUTES
    val = _parse_move_atr(context)

    if norm_route in EXCLUDED_ROUTES:
        return ShadowVerdict("VETO", "EXCLUDED_EARLY_TREND_M1", norm_route, False, val)
    if val is None:
        return ShadowVerdict("ALLOW_UNKNOWN", "MISSING_OR_INVALID_MOVE_ATR", norm_route, is_rehab, None)
    if val < min_move_atr:
        return ShadowVerdict("VETO", "CHOP_WEAK_IMPULSE", norm_route, False, val)
    if val >= max_move_atr:
        return ShadowVerdict("VETO", "LATE_OVEREXTENDED_IMPULSE", norm_route, False, val)
    reason = "REHAB_IN_IMPULSE_BAND" if is_rehab else "IN_IMPULSE_BAND"
    return ShadowVerdict("ALLOW", reason, norm_route, is_rehab, val)


def _metrics(rs: Sequence[float]) -> dict[str, Any]:
    clean = [float(r) for r in rs if math.isfinite(float(r))]
    if not clean:
        return {"n": 0, "wins": 0, "wr_pct": None, "net_r": 0.0, "avg_r": None, "pf": None, "mdd_r": 0.0}
    wins = [r for r in clean if r > 0.0]
    losses = [r for r in clean if r < 0.0]
    gw, gl = sum(wins), abs(sum(losses))
    eq = peak = mdd = 0.0
    for r in clean:
        eq += r
        if eq > peak:
            peak = eq
        if peak - eq > mdd:
            mdd = peak - eq
    return {
        "n": len(clean),
        "wins": len(wins),
        "wr_pct": round(100.0 * len(wins) / len(clean), 1),
        "net_r": round(sum(clean), 4),
        "avg_r": round(sum(clean) / len(clean), 4),
        "pf": round(gw / gl, 4) if gl > 0.0 else None,
        "mdd_r": round(mdd, 4),
    }


@dataclass
class ShadowImpulseRehabBook:
    """Isolated append-only Shadow observation ledger (no PAPER side effects)."""

    min_move_atr: float = DEFAULT_MIN_MOVE_ATR
    max_move_atr: float = DEFAULT_MAX_MOVE_ATR
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)

    def record_decision(
        self,
        episode_id: str,
        route: str,
        context: Mapping[str, Any] | None,
        *,
        placed_ts: int | None = None,
    ) -> ShadowVerdict:
        prior = self.entries.get(episode_id)
        if prior is not None:
            return ShadowVerdict(prior["decision"], prior["reason"], prior["route"],
                                 prior["rehabilitated"], prior["local_move_atr"])
        verdict = evaluate_shadow_candidate(
            route,
            context,
            min_move_atr=self.min_move_atr,
            max_move_atr=self.max_move_atr,
        )
        if episode_id not in self.entries:
            self.entries[episode_id] = {
                "route": verdict.route,
                "decision": verdict.decision,
                "reason": verdict.reason,
                "rehabilitated": verdict.rehabilitated,
                "local_move_atr": verdict.local_move_atr,
                "placed_ts": placed_ts,
                "net_r": None,
            }
        return verdict

    def record_outcome(self, episode_id: str, net_r: float) -> bool:
        rec = self.entries.get(episode_id)
        if rec is None or rec["net_r"] is not None or type(net_r) not in (int, float):
            return False
        try:
            value = float(net_r)
        except (TypeError, ValueError, OverflowError):
            return False
        if not math.isfinite(value):
            return False
        rec["net_r"] = value
        return True

    def summary(self) -> dict[str, Any]:
        ordered = sorted(
            self.entries.values(),
            key=lambda r: (r["placed_ts"] is None, r["placed_ts"] or 0),
        )
        admitted_r = [r["net_r"] for r in ordered if r["decision"] != "VETO" and r["net_r"] is not None]
        rehab_r = [
            r["net_r"]
            for r in ordered
            if r["decision"] != "VETO" and r["rehabilitated"] and r["net_r"] is not None
        ]
        vetoed_r = [r["net_r"] for r in ordered if r["decision"] == "VETO" and r["net_r"] is not None]
        unknown_admitted = [r for r in ordered if r["decision"] == "ALLOW_UNKNOWN"]
        confirmed_admitted = [r for r in ordered if r["decision"] == "ALLOW"]
        confirmed_rehab = [r for r in confirmed_admitted if r["rehabilitated"]]
        return {
            "total_observed": len(ordered),
            "unknown_atr_count": sum(r["local_move_atr"] is None for r in ordered),
            "unknown_atr_admitted_count": len(unknown_admitted),
            "known_atr_admitted_count": len(confirmed_admitted),
            "confirmed_rehab_admitted_count": len(confirmed_rehab),
            "unknown_atr_admitted_realized": _metrics([r["net_r"] for r in unknown_admitted if r["net_r"] is not None]),
            "known_atr_admitted_realized": _metrics([r["net_r"] for r in confirmed_admitted if r["net_r"] is not None]),
            "confirmed_rehab_realized": _metrics([r["net_r"] for r in confirmed_rehab if r["net_r"] is not None]),
            "admitted_count": sum(1 for r in ordered if r["decision"] != "VETO"),
            "rehabilitated_admitted_count": sum(
                1 for r in ordered if r["decision"] != "VETO" and r["rehabilitated"]
            ),
            "vetoed_count": sum(1 for r in ordered if r["decision"] == "VETO"),
            "admitted_realized": _metrics(admitted_r),
            "rehabilitated_realized": _metrics(rehab_r),
            "vetoed_counterfactual": _metrics(vetoed_r),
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
    """Compare baseline, current main WEAK4 veto, and the new Shadow rehab rule."""

    def _run(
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
                and evaluate_shadow_candidate(
                    route_getter(r), ctx_getter(r), min_move_atr=min_move_atr, max_move_atr=max_move_atr
                ).allowed
            ),
            "shadow_rehab_no_early_m1": lambda r: evaluate_shadow_candidate(
                route_getter(r), ctx_getter(r), min_move_atr=min_move_atr, max_move_atr=max_move_atr
            ).allowed,
            "rehab3_subset_in_band": lambda r: (
                route_getter(r) in REHABILITATED_ROUTES
                and evaluate_shadow_candidate(
                    route_getter(r), ctx_getter(r), min_move_atr=min_move_atr, max_move_atr=max_move_atr
                ).allowed
            ),
        }
        def stratified(selected):
            known = [x for x in selected if _parse_move_atr(ctx_getter(x)) is not None]
            unknown = [x for x in selected if _parse_move_atr(ctx_getter(x)) is None]
            return {**_metrics([float(r_getter(x)) for x in selected]),
                    "known_atr_count": len(known), "unknown_atr_count": len(unknown),
                    "known_atr": _metrics([float(r_getter(x)) for x in known]),
                    "unknown_atr": _metrics([float(r_getter(x)) for x in unknown])}
        return {
            name: {p: stratified([x for x in prows if pred(x)]) for p, prows in parts.items()}
            for name, pred in modes.items()
        }

    return {
        "params": {
            "min_move_atr": min_move_atr,
            "max_move_atr": max_move_atr,
            "excluded_routes": sorted(EXCLUDED_ROUTES),
            "rehabilitated_routes": sorted(REHABILITATED_ROUTES),
            "train_fraction": train_fraction,
        },
        "v168_base_probes": _run(
            _decode_base_probes(memory),
            lambda r: float(r["net_r"]),
            lambda r: r.get("v178_context"),
            lambda r: str(r.get("v167_route") or ""),
        ),
        "v178_strict_a": _run(
            _decode_strict_pairs(memory),
            lambda r: float(r["arms"]["A"]["net_r"]),
            lambda r: r.get("context"),
            lambda r: str(r.get("route") or ""),
        ),
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        sys.stderr.write("Usage: python3 -m research.shadow_impulse_rehab <memory.json>\n")
        return 2
    with open(args[0], "r", encoding="utf-8") as fh:
        memory = json.load(fh)
    json.dump(replay_snapshot(memory), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
