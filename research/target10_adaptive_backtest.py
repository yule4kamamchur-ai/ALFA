"""Authentic historical evaluation of TARGET10 Adaptive Planner (A/B/C/D).

Runs strictly on authentic ALFA origin/alfa-runtime data (zero fabricated candles
or outcomes). Performs:
  - Forensic LTC SHORT (closed 22.12.2026) & SUI LONG (pending LIMIT) audit
  - Chronological backtest on strict OBSERVED_M1 Arm A episodes
  - Out-of-sample (60/40) validation & TP probability calibration (Brier/log-loss)
  - 3-fold expanding walk-forward validation
  - Pure-stdlib train-only parameter stability sweep (note: optuna unavailable in VM)
  - Cost stress tests (+0, +5, +10, +20 bps per side)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .target10_adaptive_planner import (
    MODEL_CONFIGS,
    CalibratedTPModel,
    ModelConfig,
    evaluate_for_shadow_ledger,
    simulate_model_on_episodes,
)


def load_strict_episodes(memory_path: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any] | None, dict[str, Any] | None]:
    mem = json.loads(Path(memory_path).read_text(encoding="utf-8"))
    book = mem["parallel_v164"]["books"]["V168_PROFIT_5_7"]

    # Extract actual LTC SHORT (most recent closed LTC trade) and active SUI LONG LIMIT
    ltc_hist = book.get("v168_ltc_usdt_history") or []
    ltc_trade = ltc_hist[-1] if ltc_hist else None
    sui_active = book.get("v168_sui_usdt_active")

    # Extract strict OBSERVED_M1 closed Arm A episodes from v178_pairs
    pairs = (book.get("v178_pairs") or {}).get("results") or []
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
                "order_type": r.get("original_order_type") or "MARKET",
                "placed_ts": arm.get("placed_ts") or r.get("placed_ts"),
                "opened_ts": arm.get("opened_ts"),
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
    strict.sort(key=lambda e: (e.get("end_ts") or 0, e.get("placed_ts") or 0, str(e.get("identity") or "")))
    return strict, ltc_trade, sui_active


def run_evaluation(memory_path: str | Path) -> dict[str, Any]:
    strict, ltc_trade, sui_active = load_strict_episodes(memory_path)
    n = len(strict)
    split_idx = int(n * 0.6)
    train = strict[:split_idx]
    oos = strict[split_idx:]

    # Fit calibrated TP-before-SL model strictly on chronological TRAIN split (zero leakage)
    tp_model = CalibratedTPModel()
    train_pairs = [(ep, 1 if float(ep["net_r"]) > 0 else 0) for ep in train]
    oos_pairs = [(ep, 1 if float(ep["net_r"]) > 0 else 0) for ep in oos]
    tp_model.fit(train_pairs, lr=0.08, l2=0.8, epochs=400)
    cal_train = tp_model.evaluate(train_pairs)
    cal_oos = tp_model.evaluate(oos_pairs)

    # Forensic LTC SHORT & SUI LONG evaluation under A/B/C/D
    ltc_plans = evaluate_for_shadow_ledger(ltc_trade, tp_model=tp_model) if ltc_trade else {}
    sui_plans = evaluate_for_shadow_ledger(sui_active, tp_model=tp_model) if sui_active else {}

    # Full backtest + OOS comparison
    full_results = {}
    oos_results = {}
    ctrl_full = None
    for name, cfg in MODEL_CONFIGS.items():
        use_model = tp_model if cfg.require_positive_ev else None
        full_r = simulate_model_on_episodes(strict, cfg, tp_model=use_model, data_kind="HISTORICAL_STRICT_OBSERVED_M1_FULL")
        oos_r = simulate_model_on_episodes(oos, cfg, tp_model=use_model, data_kind="HISTORICAL_STRICT_OBSERVED_M1_OOS_HOLDOUT")
        if name == "A_CONTROL":
            ctrl_full = full_r["net_pnl_usdt"]
            ctrl_oos = oos_r["net_pnl_usdt"]
        full_r["delta_vs_control_usdt"] = round(full_r["net_pnl_usdt"] - (ctrl_full or 0.0), 4)
        oos_r["delta_vs_control_usdt"] = round(oos_r["net_pnl_usdt"] - (ctrl_oos or 0.0), 4)
        full_results[name] = full_r
        oos_results[name] = oos_r

    # 3-fold expanding walk-forward validation on Model C
    wf_folds = []
    fold_bounds = [(0, 48, 68), (0, 68, 88), (0, 88, n)]
    for idx, (a, b, c) in enumerate(fold_bounds, start=1):
        tr = strict[a:b]
        te = strict[b:c]
        if not te:
            continue
        m = CalibratedTPModel()
        m.fit([(ep, 1 if float(ep["net_r"]) > 0 else 0) for ep in tr], lr=0.08, l2=0.8, epochs=400)
        r_ctrl = simulate_model_on_episodes(te, MODEL_CONFIGS["A_CONTROL"], data_kind=f"WALK_FORWARD_FOLD_{idx}")
        r_c = simulate_model_on_episodes(te, MODEL_CONFIGS["C_TARGET10_ADAPTIVE_SELECT"], tp_model=m, data_kind=f"WALK_FORWARD_FOLD_{idx}")
        wf_folds.append(
            {
                "fold": idx,
                "train_n": len(tr),
                "test_n": len(te),
                "control_trades": r_ctrl["trades"],
                "control_pnl": r_ctrl["net_pnl_usdt"],
                "model_c_trades": r_c["trades"],
                "model_c_pnl": r_c["net_pnl_usdt"],
                "model_c_wr": r_c["wr_pct"],
                "model_c_pf": r_c["pf"],
                "cal_test": m.evaluate([(ep, 1 if float(ep["net_r"]) > 0 else 0) for ep in te]),
            }
        )

    # Cost stress tests on Model C and Model A_CONTROL
    stress = {}
    for bps in (0, 5, 10, 20):
        extra = bps / 10000.0
        stress[f"+{bps}bps_per_side"] = {
            "A_CONTROL": simulate_model_on_episodes(oos, MODEL_CONFIGS["A_CONTROL"], extra_cost_per_side=extra, data_kind="OOS_COST_STRESS")["net_pnl_usdt"],
            "C_TARGET10_ADAPTIVE_SELECT": simulate_model_on_episodes(oos, MODEL_CONFIGS["C_TARGET10_ADAPTIVE_SELECT"], tp_model=tp_model, extra_cost_per_side=extra, data_kind="OOS_COST_STRESS")["net_pnl_usdt"],
        }

    # Train-only parameter stability sweep (pure stdlib; optuna not installed in VM)
    sweep = []
    for max_atr in (1.6, 2.0, 2.5):
        for min_er in (0.35, 0.45, 0.55):
            cfg = ModelConfig(
                name=f"C_atr{max_atr}_er{min_er}",
                min_net_tp_usd=10.0,
                min_net_rr=1.93,
                max_margin_usd=65.0,
                max_leverage=5.0,
                max_notional_usd=325.0,
                max_planned_risk_usd=7.5,
                max_slots=2,
                quality_gate=True,
                require_positive_ev=True,
                impulse_min_atr=0.5,
                impulse_max_atr=max_atr,
                min_local_er=min_er,
            )
            tr_res = simulate_model_on_episodes(train, cfg, tp_model=tp_model, data_kind="TRAIN_SWEEP")
            sweep.append(
                {
                    "impulse_max_atr": max_atr,
                    "min_local_er": min_er,
                    "train_trades": tr_res["trades"],
                    "train_pnl": tr_res["net_pnl_usdt"],
                    "train_wr": tr_res["wr_pct"],
                    "train_pf": tr_res["pf"],
                }
            )

    return {
        "dataset": {
            "source": "origin/alfa-runtime (ec1c7c0e7d571190afc371b3ece72c978dde59f4)",
            "strict_observed_m1_closed_arm_a": n,
            "train_n": len(train),
            "oos_n": len(oos),
            "sample_limitation": "Only ~2.1 days (108 strict M1 Arm A episodes) available; insufficient for statistically conclusive live promotion or Optuna tuning.",
            "optuna_available": False,
        },
        "calibration": {"train": cal_train, "oos": cal_oos, "weights": [round(w, 4) for w in tp_model.weights]},
        "forensic_ltc_short": {
            "actual_net_usd": ltc_trade.get("net_usd") if ltc_trade else None,
            "actual_net_r": ltc_trade.get("net_r") if ltc_trade else None,
            "plans": ltc_plans,
        },
        "forensic_sui_long_limit": {
            "actual_planned_net_tp_usd": (sui_active.get("sizing") or {}).get("v168_net_tp_usd") if sui_active else None,
            "actual_planned_loss_usd": (sui_active.get("sizing") or {}).get("portfolio_reserved_risk_usd") if sui_active else None,
            "plans": sui_plans,
        },
        "backtest_full": full_results,
        "backtest_oos": oos_results,
        "walk_forward": wf_folds,
        "cost_stress_oos": stress,
        "param_stability_train_sweep": sweep,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    mem_path = args[0] if args else "/tmp/alfa_runtime_latest_memory.json"
    out_path = args[1] if len(args) > 1 else "/tmp/target10_eval_results.json"
    report = run_evaluation(mem_path)
    Path(out_path).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}")
    print(json.dumps({"n": report["dataset"]["strict_observed_m1_closed_arm_a"], "cal_oos": report["calibration"]["oos"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
