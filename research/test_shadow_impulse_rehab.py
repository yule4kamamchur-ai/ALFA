"""Regression and no-lookahead tests for research.shadow_impulse_rehab."""

from __future__ import annotations

import unittest

from research.shadow_impulse_rehab import (
    DEFAULT_MAX_MOVE_ATR,
    DEFAULT_MIN_MOVE_ATR,
    REHABILITATED_ROUTES,
    ShadowImpulseRehabBook,
    evaluate_shadow_candidate,
    is_shadow_observer_enabled,
    replay_snapshot,
)


def _assert_prefix_invariance(fn, rows):
    full = fn(rows)
    for k in range(1, len(rows) + 1):
        sub = fn(rows[:k])
        if sub != full[:k]:
            raise AssertionError(f"Lookahead detected at prefix length {k}: {sub} != {full[:k]}")


class ShadowImpulseRehabTests(unittest.TestCase):
    def test_default_off_guard(self) -> None:
        self.assertFalse(is_shadow_observer_enabled())
        self.assertFalse(is_shadow_observer_enabled({}))
        self.assertFalse(is_shadow_observer_enabled({"ALFA_SHADOW_IMPULSE_REHAB": "0"}))
        self.assertTrue(is_shadow_observer_enabled({"ALFA_SHADOW_IMPULSE_REHAB": "1"}))

    def test_early_trend_m1_always_excluded(self) -> None:
        for move in (0.2, 0.75, 1.5, 2.5, None):
            v = evaluate_shadow_candidate("EARLY_TREND_M1", {"local_move_atr": move})
            self.assertEqual(v.decision, "VETO")
            self.assertEqual(v.reason, "EXCLUDED_EARLY_TREND_M1")
            self.assertFalse(v.rehabilitated)

    def test_rehab_three_routes_inside_and_outside_band(self) -> None:
        for route in sorted(REHABILITATED_ROUTES):
            ok = evaluate_shadow_candidate(route, {"local_move_atr": 0.85})
            self.assertEqual(ok.decision, "ALLOW")
            self.assertEqual(ok.reason, "REHAB_IN_IMPULSE_BAND")
            self.assertTrue(ok.rehabilitated)

            low = evaluate_shadow_candidate(route, {"local_move_atr": 0.49})
            self.assertEqual(low.decision, "VETO")
            self.assertEqual(low.reason, "CHOP_WEAK_IMPULSE")

            high = evaluate_shadow_candidate(route, {"local_move_atr": 2.0})
            self.assertEqual(high.decision, "VETO")
            self.assertEqual(high.reason, "LATE_OVEREXTENDED_IMPULSE")

    def test_missing_context_fails_open(self) -> None:
        for bad in (None, {}, {"local_move_atr": None}, {"local_move_atr": float("nan")}, {"local_move_atr": -1.0}):
            v = evaluate_shadow_candidate("SMC_ACCUMULATION", bad)
            self.assertEqual(v.decision, "ALLOW_UNKNOWN")
            self.assertTrue(v.allowed)
            self.assertTrue(v.rehabilitated)

    def test_prefix_invariance_no_lookahead(self) -> None:
        rows = [
            ("EARLY_TREND_M1", {"local_move_atr": 0.8}),
            ("RETEST_12", {"local_move_atr": 0.7}),
            ("SMC_ACCUMULATION", {"local_move_atr": 0.3}),
            ("LOCAL_M1_IGNITION", {"local_move_atr": 1.2}),
            ("SMC_FVG", {"local_move_atr": 2.4}),
            ("RETEST_12", {"local_move_atr": None}),
        ]

        def decide(prefix):
            return [
                evaluate_shadow_candidate(
                    rt, ctx, min_move_atr=DEFAULT_MIN_MOVE_ATR, max_move_atr=DEFAULT_MAX_MOVE_ATR
                ).decision
                for rt, ctx in prefix
            ]

        _assert_prefix_invariance(decide, rows)

    def test_shadow_book_isolated_and_idempotent(self) -> None:
        book = ShadowImpulseRehabBook()
        book.record_decision("ep1", "RETEST_12", {"local_move_atr": 0.8}, placed_ts=100)
        book.record_decision("ep2", "EARLY_TREND_M1", {"local_move_atr": 0.8}, placed_ts=200)
        book.record_decision("ep3", "SMC_FVG", {"local_move_atr": 1.1}, placed_ts=300)
        # Duplicate episode_id must not overwrite prior decision
        book.record_decision("ep1", "EARLY_TREND_M1", {"local_move_atr": 5.0}, placed_ts=400)

        self.assertTrue(book.record_outcome("ep1", 1.5))
        self.assertFalse(book.record_outcome("ep1", -9.0))  # immutable once closed
        self.assertTrue(book.record_outcome("ep2", -1.0))
        self.assertTrue(book.record_outcome("ep3", -0.5))

        s = book.summary()
        self.assertEqual(s["total_observed"], 3)
        self.assertEqual(s["admitted_count"], 2)
        self.assertEqual(s["rehabilitated_admitted_count"], 1)
        self.assertEqual(s["vetoed_count"], 1)
        self.assertEqual(s["admitted_realized"]["net_r"], 1.0)
        self.assertEqual(s["rehabilitated_realized"]["net_r"], 1.5)
        self.assertEqual(s["vetoed_counterfactual"]["net_r"], -1.0)

    def test_unknown_atr_not_counted_as_confirmed_rehabilitation(self):
        book = ShadowImpulseRehabBook()
        book.record_decision("known", "RETEST_12", {"local_move_atr": 0.8})
        book.record_decision("unknown", "RETEST_12", {})
        book.record_decision("excluded", "EARLY_TREND_M1", {})
        book.record_outcome("known", -1.0)
        book.record_outcome("unknown", 4.0)
        summary = book.summary()
        self.assertEqual(summary["confirmed_rehab_realized"]["net_r"], -1.0)
        self.assertEqual(summary["unknown_atr_admitted_realized"]["net_r"], 4.0)
        self.assertEqual(summary["unknown_atr_admitted_count"], 1)
        self.assertEqual(summary["unknown_atr_count"], 2)
        cols = ["v167_route", "v168_tp_band", "net_r", "placed_ts", "v178_context"]
        memory = {"parallel_v164": {"books": {"V168_PROFIT_5_7": {
            "v168_probe_history": {"schemas": [cols], "rows": [
                [0, "RETEST_12", "BASE", 4.0, 1000, {}],
                [0, "RETEST_12", "BASE", -1.0, 2000, {"local_move_atr": 0.8}],
            ]}}}}}
        result = replay_snapshot(memory)["v168_base_probes"]["rehab3_subset_in_band"]["all"]
        self.assertEqual(result["known_atr"]["net_r"], -1.0)
        self.assertEqual(result["unknown_atr"]["net_r"], 4.0)

    def test_replay_snapshot_metrics(self) -> None:
        cols = ["v167_route", "v168_tp_band", "net_r", "placed_ts", "v178_context"]
        memory = {
            "parallel_v164": {
                "books": {
                    "V168_PROFIT_5_7": {
                        "v168_probe_history": {
                            "schemas": [cols],
                            "rows": [
                                [0, "RETEST_12", "BASE", 2.0, 1000, {"local_move_atr": 0.8}],
                                [0, "EARLY_TREND_M1", "BASE", -1.0, 2000, {"local_move_atr": 0.8}],
                                [0, "SMC_ACCUMULATION", "BASE", -1.0, 3000, {"local_move_atr": 0.2}],
                                [0, "LOCAL_M1_IGNITION", "BASE", 1.0, 4000, {"local_move_atr": 1.1}],
                            ],
                        },
                        "v178_pairs": {"results": []},
                    }
                }
            }
        }
        rep = replay_snapshot(memory)["v168_base_probes"]
        self.assertEqual(rep["current_main_weak4"]["all"]["n"], 0)
        self.assertEqual(rep["shadow_rehab_no_early_m1"]["all"]["n"], 2)
        self.assertEqual(rep["shadow_rehab_no_early_m1"]["all"]["net_r"], 3.0)
        self.assertEqual(rep["rehab3_subset_in_band"]["all"]["n"], 2)


if __name__ == "__main__":
    unittest.main()
