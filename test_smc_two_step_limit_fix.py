import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import mexc_smc_v1686 as smc


def _make_bars(count, step_ms, start_ts, base_price=100.0, half_range=0.80):
    return [
        SimpleNamespace(
            ts=start_ts + i * step_ms,
            open=base_price,
            high=base_price + half_range,
            low=base_price - half_range,
            close=base_price,
        )
        for i in range(count)
    ]


def _run_case(side, kind, low, high, ask=100.00, bid=99.99, tick=0.01, two_step="true", step=300_000):
    now = 2_000_000 * 1000
    mid = (ask + bid) / 2.0
    m1 = _make_bars(30, 60_000, now - 30 * 60_000, base_price=mid, half_range=0.20)
    m5 = _make_bars(30, 300_000, now - 30 * 300_000, base_price=mid, half_range=0.80)
    base = {
        "symbol": "SOL_USDT", "tick": tick, "bid": bid, "ask": ask,
        "quote_ts": now, "quote_valid": True, "analysis_fresh": True,
        "trend_tick_valid": True, "contract_spec": True, "price_step": tick,
    }
    spec = {"min_stop_pct": 0.002, "max_stop_pct": 0.06}
    zone = {
        "kind": kind, "side": side, "low": low, "high": high,
        "known": now - 600_000, "step": step, "touches": 0, "atr": 1.60,
    }
    with patch.dict(os.environ, {"BZU_SMC_TWO_STEP_LIMIT": two_step}):
        return smc.select(None, base, [m1, m5, [], []], spec, now, set(), [zone], local={"side": side, "er": 0.6})


class SmcTwoStepLimitFixV2Tests(unittest.TestCase):
    # ATR_M5 = 1.60 -> 1.25 * ATR_M5 = 2.00 cap.
    def test_long_order_block_beyond_cap_keeps_proximal(self):
        out, _ = _run_case(1, "ORDER_BLOCK", low=97.00, high=99.00)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["entry"], 99.00, places=4)
        self.assertFalse(out[0].get("v177_two_step_limit", False))

    def test_long_accumulation_beyond_cap_keeps_proximal(self):
        out, _ = _run_case(1, "ACCUMULATION", low=97.20, high=99.00)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["entry"], 99.00, places=4)

    def test_short_order_block_beyond_cap_keeps_proximal(self):
        out, _ = _run_case(-1, "ORDER_BLOCK", low=101.00, high=103.00, ask=100.01, bid=100.00)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["entry"], 101.00, places=4)

    def test_short_accumulation_beyond_cap_keeps_proximal(self):
        out, _ = _run_case(-1, "ACCUMULATION", low=101.00, high=102.80, ask=100.01, bid=100.00)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["entry"], 101.00, places=4)

    def test_distal_below_and_exact_boundary_still_allowed(self):
        # Below cap: dist = 1.80 <= 2.00
        out_below, _ = _run_case(1, "ORDER_BLOCK", low=98.20, high=99.00)
        self.assertEqual(len(out_below), 1)
        self.assertAlmostEqual(out_below[0]["entry"], 98.20, places=4)
        self.assertTrue(out_below[0].get("v177_two_step_limit", False))
        # Exact boundary: dist = 2.00 == 2.00
        out_eq, _ = _run_case(1, "ORDER_BLOCK", low=98.00, high=99.00)
        self.assertEqual(len(out_eq), 1)
        self.assertAlmostEqual(out_eq[0]["entry"], 98.00, places=4)
        self.assertTrue(out_eq[0].get("v177_two_step_limit", False))

    def test_fvg_untouched(self):
        # FVG midpoint = 98.10 (dist 1.90 < 2.00 cap); never uses TWO_STEP_LIMIT
        out, reasons = _run_case(1, "FVG", low=97.00, high=99.20, step=900_000)
        self.assertEqual(len(out), 1, f"FVG failed: {reasons}")
        self.assertAlmostEqual(out[0]["entry"], 98.10, places=4)
        self.assertFalse(out[0].get("v177_two_step_limit", False))

    def test_two_step_off_unchanged(self):
        out, _ = _run_case(1, "ORDER_BLOCK", low=98.20, high=99.00, two_step="false")
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["entry"], 99.00, places=4)
        self.assertFalse(out[0].get("v177_two_step_limit", False))

    def test_tick_rounding_and_final_rr_preserved(self):
        out, _ = _run_case(1, "ORDER_BLOCK", low=97.003, high=99.007, tick=0.01)
        self.assertEqual(len(out), 1)
        c = out[0]
        # Rounded down to tick grid for LONG LIMIT
        self.assertAlmostEqual(c["entry"], 99.00, places=6)
        self.assertGreaterEqual(c["rr"], 2.0 - 1e-8)
        self.assertGreater(c["risk"], 0.0)


if __name__ == "__main__":
    unittest.main()
