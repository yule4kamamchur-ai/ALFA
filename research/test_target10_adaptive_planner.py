"""Regression & unit tests for TARGET10 Adaptive Planner (Models A/B/C/D)."""
from __future__ import annotations

import unittest

from research.target10_adaptive_planner import (
    MODEL_CONFIGS,
    CalibratedTPModel,
    evaluate_for_shadow_ledger,
    evaluate_trade_plan,
    liquidation_distance_pct,
    simulate_model_on_episodes,
)


def _sig(
    *,
    symbol="SOL_USDT",
    side=-1,
    entry=100.0,
    stop=101.0,
    tp=97.0,
    move_atr=1.0,
    local_er=0.65,
    relative="ALIGNED",
    local_side=-1,
    stop_atr=3.0,
    conf="CONFIRMED",
    h1_side=-1,
    m15_side=-1,
):
    return {
        "symbol": symbol,
        "side": side,
        "entry": entry,
        "initial_stop": stop,
        "tp": tp,
        "order_type": "MARKET",
        "v1685_features": {"stop_atr": stop_atr},
        "context": {
            "htf_state": "TREND",
            "local_side": local_side,
            "local_er": local_er,
            "local_move_atr": move_atr,
            "relative": relative,
            "btc_pressure": 0,
            "alt_trend_v1": {"confirmation": conf, "h1_side": h1_side, "m15_side": m15_side},
        },
    }


class Target10AdaptivePlannerTests(unittest.TestCase):
    def test_sui_like_low_net_tp_and_exhausted_atr_rejected_in_b_c_d(self):
        # Exact SUI 22.12.2026 geometry & context
        sui = _sig(
            symbol="SUI_USDT",
            side=1,
            entry=0.5535,
            stop=0.5467,
            tp=0.5680,
            move_atr=2.071,
            local_er=0.641,
            relative="OPPOSED",
            local_side=-1,
            stop_atr=5.99,
            conf="NONE",
            h1_side=1,
            m15_side=0,
        )
        plans = evaluate_for_shadow_ledger(sui)
        self.assertTrue(plans["A_CONTROL"]["accepted"])
        self.assertFalse(plans["C_TARGET10_ADAPTIVE_SELECT"]["accepted"])
        self.assertIn("EXHAUSTED_OR_FLAT_IMPULSE_ATR", plans["C_TARGET10_ADAPTIVE_SELECT"]["reasons"])
        self.assertIn("OPPOSED_RELATIVE", plans["C_TARGET10_ADAPTIVE_SELECT"]["reasons"])
        self.assertFalse(plans["D_SELECT_X10"]["accepted"])
        # SL and TP are NEVER mutated artificially
        self.assertEqual(plans["C_TARGET10_ADAPTIVE_SELECT"]["stop"], 0.5467)
        self.assertEqual(plans["C_TARGET10_ADAPTIVE_SELECT"]["tp"], 0.5680)

    def test_ltc_like_break_only_neutral_htf_rejected_in_c(self):
        # Exact LTC 22.12.2026 geometry & context
        ltc = _sig(
            symbol="LTC_USDT",
            side=-1,
            entry=41.24,
            stop=42.40,
            tp=39.08,
            move_atr=0.64,
            local_er=0.391,
            relative="MIXED",
            local_side=0,
            stop_atr=8.46,
            conf="BREAK_ONLY",
            h1_side=0,
            m15_side=0,
        )
        plans = evaluate_for_shadow_ledger(ltc)
        self.assertTrue(plans["A_CONTROL"]["accepted"])
        self.assertFalse(plans["C_TARGET10_ADAPTIVE_SELECT"]["accepted"])
        for expected in ("LOW_LOCAL_ER", "WIDE_STOP_ATR", "UNCONFIRMED_BREAK_ONLY_NEUTRAL_HTF"):
            self.assertIn(expected, plans["C_TARGET10_ADAPTIVE_SELECT"]["reasons"])

    def test_no_mechanical_leverage_increase_and_liquidation_guard(self):
        # Tight SL with high leverage cap must stay within cfg.max_leverage and verify liq safety
        s = _sig(entry=100.0, stop=98.8, tp=104.2, side=1, local_side=1, h1_side=1, m15_side=1)
        p = evaluate_trade_plan(s, MODEL_CONFIGS["B_TARGET10_ADAPTIVE"])
        self.assertLessEqual(p["leverage"], 5.0)
        self.assertTrue(p["liq_safe"])
        self.assertGreater(liquidation_distance_pct(1, 100.0, 5.0), 10.0)
        self.assertGreaterEqual(p["net_tp_usd"], 10.0)
        self.assertGreaterEqual(p["net_rr"], 1.93)

    def test_invalid_geometry_and_slots_full_rejected(self):
        bad = _sig(entry=100.0, stop=100.0, tp=105.0, side=1)
        self.assertIn("INVALID_GEOMETRY", evaluate_trade_plan(bad, MODEL_CONFIGS["A_CONTROL"])["reasons"])
        good = _sig()
        self.assertIn("SLOTS_FULL", evaluate_trade_plan(good, MODEL_CONFIGS["D_SELECT_X10"], open_slots=1)["reasons"])

    def test_calibrated_tp_model_and_isolated_replay(self):
        samples = [(_sig(side=-1, local_side=-1, move_atr=1.0), 1) for _ in range(10)] + [
            (_sig(side=1, local_side=-1, move_atr=2.8, relative="OPPOSED"), 0) for _ in range(10)
        ]
        m = CalibratedTPModel()
        m.fit(samples)
        ev = m.evaluate(samples)
        self.assertEqual(ev["n"], 20)
        self.assertLess(ev["brier"], 0.25)

        eps = [
            {**_sig(side=-1, entry=100.0, stop=101.2, tp=95.8, local_side=-1, move_atr=1.0), "identity": "e1", "placed_ts": 1000, "end_ts": 2000, "net_r": 2.0, "reason": "TAKE_PROFIT"},
            {**_sig(side=1, entry=100.0, stop=98.5, tp=103.5, local_side=-1, move_atr=2.8, relative="OPPOSED"), "identity": "e2", "placed_ts": 2100, "end_ts": 3000, "net_r": -1.0, "reason": "STOP"},
        ]
        res_a = simulate_model_on_episodes(eps, MODEL_CONFIGS["A_CONTROL"])
        res_c = simulate_model_on_episodes(eps, MODEL_CONFIGS["C_TARGET10_ADAPTIVE_SELECT"], tp_model=m)
        self.assertEqual(res_a["trades"], 2)
        self.assertEqual(res_c["trades"], 1)
        self.assertGreater(res_c["net_pnl_usdt"], res_a["net_pnl_usdt"])
        self.assertEqual(res_c["initial_balance_usdt"], 100.0)


if __name__ == "__main__":
    unittest.main()
