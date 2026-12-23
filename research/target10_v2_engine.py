"""TARGET10 Adaptive V2 — chronological cohort replay with real slots, margin,
purged walk-forward validation, and 5 alternative entry approaches.

Explicitly labeled LIMITED_COHORT_REPLAY_NOT_INDEPENDENT_BACKTEST whenever
orderbook/L2/M1 mark streams are unavailable. Pure Python 3.11+ stdlib.
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .target10_outcome_model import MultiOutcomeModel, classify_outcome

INITIAL_BALANCE_USDT = 100.0
REPLAY_LABEL = "LIMITED_COHORT_REPLAY_NOT_INDEPENDENT_BACKTEST"

PULLBACK_ROUTES = {"MEMORY_RETEST", "RETEST_12", "ST_M1_SHORT_PULLBACK", "SMC_ORDER_BLOCK", "SMC_FVG"}
STRUCTURE_ROUTES = {"SMC_ACCUMULATION", "SMC_ORDER_BLOCK", "LOCAL_M5_BOS", "LIQUIDITY_SWEEP", "ST_M5_STRUCTURE"}


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _cost_rates(ep: Mapping[str, Any], extra_per_side: float = 0.0, maker_credit_rt: float = 0.0) -> float:
    base = 0.0002 + 0.0002 + 0.0001 + 0.0001 + 0.0005 + 0.0002  # 13 bps RT baseline
    return max(0.0, base + 2.0 * max(0.0, extra_per_side) - max(0.0, maker_credit_rt))


def _geometry_metrics(ep: Mapping[str, Any], *, extra_per_side: float = 0.0, maker_credit_rt: float = 0.0) -> dict[str, float] | None:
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
    rt = _cost_rates(ep, extra_per_side=extra_per_side, maker_credit_rt=maker_credit_rt)
    return {
        "sl_frac": sl_frac,
        "tp_frac": tp_frac,
        "rt_rate": rt,
        "gross_rr": tp_frac / sl_frac,
        "net_rr": (tp_frac - rt) / (sl_frac + rt),
    }


def _baseline_risk_usd(ep: Mapping[str, Any]) -> float:
    r = _num(ep.get("risk_usd"))
    return r if (r is not None and r > 0) else 4.5


def _size_position(
    ep: Mapping[str, Any],
    geom: Mapping[str, float],
    *,
    is_control: bool,
    available_cash: float,
    max_margin: float = 65.0,
    max_leverage: float = 5.0,
    max_risk: float = 7.5,
) -> dict[str, float] | None:
    if available_cash <= 0:
        return None
    if is_control:
        # CONTROL MUST preserve ALFA's exact baseline risk_usd without resizing!
        base_risk = _baseline_risk_usd(ep)
        notional = base_risk / (geom["sl_frac"] + geom["rt_rate"])
        margin = min(available_cash, notional / max_leverage)
        return {
            "notional": notional,
            "margin": margin,
            "planned_loss": base_risk,
            "planned_net_tp": notional * (geom["tp_frac"] - geom["rt_rate"]),
        }
    eff_margin = min(max_margin, available_cash)
    notional = min(max_risk / (geom["sl_frac"] + geom["rt_rate"]), eff_margin * max_leverage)
    if notional <= 0:
        return None
    lev = min(max_leverage, max(1.0, notional / eff_margin))
    margin = notional / lev
    return {
        "notional": notional,
        "margin": margin,
        "planned_loss": notional * (geom["sl_frac"] + geom["rt_rate"]),
        "planned_net_tp": notional * (geom["tp_frac"] - geom["rt_rate"]),
    }


def chronological_slot_replay(
    episodes: Sequence[Mapping[str, Any]],
    *,
    name: str,
    entry_filter: Callable[[Mapping[str, Any], Mapping[str, float], dict[str, Any]], tuple[bool, str]],
    model: MultiOutcomeModel | None = None,
    is_control: bool = False,
    require_target10: bool = False,
    require_positive_ev: bool = False,
    max_slots: int = 2,
    max_margin: float = 65.0,
    max_leverage: float = 5.0,
    max_risk: float = 7.5,
    extra_per_side: float = 0.0,
    maker_credit_rt: float = 0.0,
    best_per_bucket_ms: int | None = None,
) -> dict[str, Any]:
    """Event-driven chronological cohort replay with real slots, reserved margin, and zero lookahead."""
    # Sort strictly by placed_ts (entry decision time)
    ordered = sorted(episodes, key=lambda e: (int(e.get("placed_ts") or 0), str(e.get("identity") or "")))
    balance = INITIAL_BALANCE_USDT
    peak = INITIAL_BALANCE_USDT
    max_dd = 0.0
    # Active positions: list of dicts with end_ts, margin, pnl, net_r, reason, identity, symbol, planned_net_tp, net_rr
    active: list[dict[str, Any]] = []
    closed: list[dict[str, Any]] = []
    rejections: Counter[str] = Counter()
    seen_buckets: set[int] = set()

    def settle_up_to(ts: int) -> None:
        nonlocal balance, peak, max_dd
        due = [p for p in active if p["end_ts"] <= ts]
        due.sort(key=lambda p: (p["end_ts"], p["identity"]))
        for p in due:
            active.remove(p)
            balance = round(balance + p["pnl"], 4)
            peak = max(peak, balance)
            max_dd = max(max_dd, round(peak - balance, 4))
            closed.append(p)

    for ep in ordered:
        t_now = int(ep.get("placed_ts") or 0)
        t_end = int(ep.get("end_ts") or t_now)
        settle_up_to(t_now)

        # Optional cross-asset best-pick-per-time-bucket throttle (E5)
        if best_per_bucket_ms is not None and best_per_bucket_ms > 0:
            bucket = t_now // best_per_bucket_ms
            if bucket in seen_buckets:
                rejections["BUCKET_ALREADY_SELECTED"] += 1
                continue

        if len(active) >= max_slots:
            rejections["SLOTS_FULL"] += 1
            continue

        geom = _geometry_metrics(ep, extra_per_side=extra_per_side, maker_credit_rt=maker_credit_rt)
        if geom is None:
            rejections["INVALID_GEOMETRY"] += 1
            continue

        used_margin = sum(p["margin"] for p in active)
        free_cash = max(0.0, balance - used_margin)
        sz = _size_position(
            ep,
            geom,
            is_control=is_control,
            available_cash=free_cash,
            max_margin=max_margin,
            max_leverage=max_leverage,
            max_risk=max_risk,
        )
        if sz is None or sz["margin"] > free_cash + 1e-6:
            rejections["INSUFFICIENT_FREE_MARGIN"] += 1
            continue

        if require_target10 and (sz["planned_net_tp"] < 10.0 or geom["net_rr"] < 1.93):
            rejections["TARGET10_OR_RR_GATE"] += 1
            continue

        pred = model.predict(ep, planned_loss_usd=sz["planned_loss"]) if model is not None else {
            "ev_status": "EV_UNKNOWN",
            "expected_realized_pnl_usd": None,
            "expected_realized_r": None,
        }
        if require_positive_ev:
            # Fail-closed: NEVER admit if EV is unknown!
            if pred["ev_status"] != "ESTIMATED" or pred["expected_realized_pnl_usd"] is None:
                rejections["EV_UNKNOWN_REJECTED"] += 1
                continue
            if pred["expected_realized_pnl_usd"] <= 0:
                rejections["NEGATIVE_REALIZED_EV"] += 1
                continue

        ok, why = entry_filter(ep, geom, pred)
        if not ok:
            rejections[why] += 1
            continue

        realized_r = _num(ep.get("net_r"))
        if realized_r is None:
            rejections["MISSING_NET_R"] += 1
            continue
        stress_r_drag = (2.0 * max(0.0, extra_per_side) - max(0.0, maker_credit_rt)) / geom["sl_frac"]
        adj_r = realized_r - stress_r_drag
        pnl = adj_r * sz["planned_loss"]

        if best_per_bucket_ms is not None and best_per_bucket_ms > 0:
            seen_buckets.add(t_now // best_per_bucket_ms)

        active.append(
            {
                "identity": str(ep.get("identity") or ""),
                "symbol": ep.get("symbol"),
                "end_ts": t_end,
                "margin": sz["margin"],
                "pnl": round(pnl, 4),
                "net_r": round(adj_r, 4),
                "planned_net_tp": round(sz["planned_net_tp"], 4),
                "net_rr": round(geom["net_rr"], 4),
                "outcome": classify_outcome(ep),
            }
        )

    # Settle remaining open positions at end of replay horizon
    if active:
        settle_up_to(max(p["end_ts"] for p in active) + 1)

    n = len(closed)
    wins = [t["pnl"] for t in closed if t["pnl"] > 0]
    losses = [t["pnl"] for t in closed if t["pnl"] <= 0]
    gw = sum(wins)
    gl = abs(sum(losses))
    pnl_total = round(balance - INITIAL_BALANCE_USDT, 4)
    return {
        "model": name,
        "data_kind": REPLAY_LABEL,
        "trades": n,
        "rejected": len(ordered) - n,
        "rejection_reasons": dict(rejections),
        "net_pnl_usdt": pnl_total,
        "final_balance_usdt": balance,
        "wr_pct": round(100.0 * len(wins) / n, 2) if n else None,
        "pf": round(gw / gl, 4) if gl > 0 else (None if gw == 0 else float("inf")),
        "avg_win_usd": round(gw / len(wins), 4) if wins else None,
        "avg_loss_usd": round(-gl / len(losses), 4) if losses else None,
        "avg_realized_r": round(sum(t["net_r"] for t in closed) / n, 4) if n else None,
        "avg_net_rr": round(sum(t["net_rr"] for t in closed) / n, 4) if n else None,
        "max_dd_usdt": round(max_dd, 4),
        "expectancy_usd": round(pnl_total / n, 4) if n else None,
        "full_tp_pct": round(100.0 * sum(1 for t in closed if t["outcome"] == "FULL_TP") / n, 2) if n else None,
        "profit_lock_pct": round(100.0 * sum(1 for t in closed if t["outcome"] == "PROFIT_LOCK_STOP") / n, 2) if n else None,
        "tp10_potential_pct": round(100.0 * sum(1 for t in closed if t["planned_net_tp"] >= 10.0) / n, 2) if n else None,
    }


def purged_walk_forward(episodes: Sequence[Mapping[str, Any]], folds: int = 3) -> dict[str, Any]:
    """Expanding chronological walk-forward with strict purge of overlapping episodes."""
    ordered = sorted(episodes, key=lambda e: (int(e.get("placed_ts") or 0), str(e.get("identity") or "")))
    n = len(ordered)
    if n < 60:
        return {"status": "INSUFFICIENT_SAMPLE", "folds": []}
    start_train = int(n * 0.45)
    step = max(10, (n - start_train) // folds)
    out_folds = []
    for i in range(folds):
        te_start = start_train + i * step
        te_end = n if i == folds - 1 else min(n, te_start + step)
        test_slice = ordered[te_start:te_end]
        if not test_slice:
            continue
        cutoff_ts = int(test_slice[0].get("placed_ts") or 0)
        raw_train = ordered[:te_start]
        # STRICT PURGE: exclude any training episode whose end_ts >= test start
        purged_train = [e for e in raw_train if int(e.get("end_ts") or 0) < cutoff_ts]
        purged_count = len(raw_train) - len(purged_train)

        model = MultiOutcomeModel()
        model.fit(purged_train)
        cal = model.evaluate_vs_baseline(test_slice)

        r_ctrl = chronological_slot_replay(test_slice, name="A_CONTROL", entry_filter=lambda e, g, p: (True, ""), is_control=True)
        r_ev = chronological_slot_replay(
            test_slice,
            name="V2_REALIZED_EV",
            entry_filter=lambda e, g, p: (True, ""),
            model=model,
            require_positive_ev=True,
        )
        out_folds.append(
            {
                "fold": i + 1,
                "train_n": len(purged_train),
                "purged_overlap_n": purged_count,
                "test_n": len(test_slice),
                "control_pnl": r_ctrl["net_pnl_usdt"],
                "control_trades": r_ctrl["trades"],
                "v2_ev_pnl": r_ev["net_pnl_usdt"],
                "v2_ev_trades": r_ev["trades"],
                "v2_ev_wr": r_ev["wr_pct"],
                "calibration_vs_baseline": cal,
            }
        )
    return {"status": "OK", "data_kind": REPLAY_LABEL, "folds": out_folds}


def _make_entry_filters() -> dict[str, tuple[Callable[[Mapping[str, Any], Mapping[str, float], dict[str, Any]], tuple[bool, str]], dict[str, Any]]]:
    def f_all(e, g, p):
        return True, ""

    def f_e1_early(e, g, p):
        atr = _num((e.get("context") or {}).get("local_move_atr"))
        return (atr is not None and 0.5 <= atr < 1.3), "NOT_EARLY_IMPULSE"

    def f_e2_pullback(e, g, p):
        route = str(e.get("route") or "")
        atr = _num((e.get("context") or {}).get("local_move_atr"))
        return (route in PULLBACK_ROUTES and (atr is None or atr < 2.0)), "NOT_PULLBACK_SETUP"

    def f_e3_struct(e, g, p):
        route = str(e.get("route") or "")
        er = _num((e.get("context") or {}).get("local_er"))
        return (route in STRUCTURE_ROUTES and (er is None or er >= 0.40)), "NOT_STRUCT_ER"

    def f_e4_dyn_limit(e, g, p):
        atr = _num((e.get("context") or {}).get("local_move_atr"))
        return (atr is not None and 0.5 <= atr < 2.0), "OUTSIDE_VOL_BAND"

    return {
        "A_CONTROL": (f_all, {"is_control": True}),
        "B_TARGET10_MIN10_RR193": (f_all, {"require_target10": True}),
        "C_TARGET10_V2_REALIZED_EV": (f_all, {"require_target10": True, "require_positive_ev": True}),
        "E1_EARLY_IMPULSE": (f_e1_early, {}),
        "E2_CONFIRMED_PULLBACK": (f_e2_pullback, {}),
        "E3_STRUCTURE_VOLUME": (f_e3_struct, {}),
        "E4_DYNAMIC_LIMIT_VOL": (f_e4_dyn_limit, {"maker_credit_rt": 0.0002}),
        "E5_BEST_ASSET_30M_BUCKET": (f_all, {"best_per_bucket_ms": 30 * 60 * 1000}),
    }


def run_v2_evaluation(memory_path: str | Path) -> dict[str, Any]:
    mem = json.loads(Path(memory_path).read_text(encoding="utf-8"))
    pairs = (mem["parallel_v164"]["books"]["V168_PROFIT_5_7"].get("v178_pairs") or {}).get("results") or []
    strict: list[dict[str, Any]] = []
    for r in pairs:
        arm = (r.get("arms") or {}).get("A") or {}
        if arm.get("status") != "closed" or arm.get("quality") != "OBSERVED_M1":
            continue
        if arm.get("net_r") is None or arm.get("entry") is None or arm.get("initial_stop") is None or arm.get("tp") is None:
            continue
        strict.append(
            {
                "identity": r.get("identity"),
                "symbol": r.get("symbol"),
                "side": r.get("side"),
                "route": r.get("route"),
                "risk_usd": r.get("risk_usd"),
                "placed_ts": arm.get("placed_ts") or r.get("placed_ts"),
                "end_ts": arm.get("end_ts") or r.get("end_ts"),
                "entry": arm.get("entry"),
                "initial_stop": arm.get("initial_stop"),
                "tp": arm.get("tp"),
                "net_r": arm.get("net_r"),
                "peak_r": arm.get("peak_r"),
                "reason": arm.get("reason"),
                "context": r.get("context") or {},
            }
        )
    strict.sort(key=lambda e: (int(e.get("placed_ts") or 0), str(e.get("identity") or "")))
    split = int(len(strict) * 0.6)
    cutoff_ts = int(strict[split].get("placed_ts") or 0)
    raw_train = strict[:split]
    purged_train = [e for e in raw_train if int(e.get("end_ts") or 0) < cutoff_ts]
    oos = strict[split:]

    model = MultiOutcomeModel()
    model.fit(purged_train)
    cal_oos = model.evaluate_vs_baseline(oos)

    filters = _make_entry_filters()
    oos_results = {}
    ctrl_pnl = None
    for name, (fn, kw) in filters.items():
        use_m = model if kw.get("require_positive_ev") else None
        res = chronological_slot_replay(oos, name=name, entry_filter=fn, model=use_m, **kw)
        if name == "A_CONTROL":
            ctrl_pnl = res["net_pnl_usdt"]
        res["delta_vs_control_usdt"] = round(res["net_pnl_usdt"] - (ctrl_pnl or 0.0), 4)
        oos_results[name] = res

    wf = purged_walk_forward(strict, folds=3)

    return {
        "data_kind": REPLAY_LABEL,
        "dataset": {
            "source": "origin/alfa-runtime (ec1c7c0e7d571190afc371b3ece72c978dde59f4)",
            "total_strict_m1_arm_a": len(strict),
            "raw_train_n": len(raw_train),
            "purged_train_n": len(purged_train),
            "purged_overlap_n": len(raw_train) - len(purged_train),
            "oos_n": len(oos),
            "note": "Limited ~2.1-day sample; NOT sufficient to claim guaranteed weekly profitability or WR>=60%.",
        },
        "calibration_oos_vs_baseline": cal_oos,
        "oos_model_comparison": oos_results,
        "purged_walk_forward": wf,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    mem_path = args[0] if args else "/tmp/alfa_runtime_latest_memory.json"
    out_path = args[1] if len(args) > 1 else "/tmp/target10_v2_eval.json"
    res = run_v2_evaluation(mem_path)
    Path(out_path).write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
