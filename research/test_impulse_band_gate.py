"""Regression and no-lookahead tests for research.impulse_band_gate."""

from __future__ import annotations

import unittest

from research.impulse_band_gate import (
    DEFAULT_MAX_MOVE_ATR,
    DEFAULT_MIN_MOVE_ATR,
    evaluate_impulse_band,
    is_gate_enabled,
    replay_snapshot,
)


def _assert_prefix_invariance(fn, rows):
    """Pure-stdlib prefix-invariance check: future rows cannot alter earlier decisions."""
    full = fn(rows)
    for k in range(1, len(rows) + 1):
        sub = fn(rows[:k])
        if sub != full[:k]:
            raise AssertionError(f"Lookahead detected at prefix length {k}: {sub} != {full[:k]}")


class ImpulseBandGateTests(unittest.TestCase):
    def test_default_off_guard(self) -> None:
        self.assertFalse(is_gate_enabled())
        self.assertFalse(is_gate_enabled({}))
        self.assertFalse(is_gate_enabled({"ALFA_IMPULSE_BAND_GATE": "0"}))
        self.assertTrue(is_gate_enabled({"ALFA_IMPULSE_BAND_GATE": "1"}))

    def test_band_boundaries_and_reasons(self) -> None:
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 0.0}).decision, "VETO")
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 0.499}).reason, "CHOP_WEAK_IMPULSE")
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 0.5}).decision, "ALLOW")
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 1.0}).decision, "ALLOW")
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 1.999}).decision, "ALLOW")
        self.assertEqual(evaluate_impulse_band({"local_move_atr": 2.0}).decision, "VETO")
        self.assertEqual(
            evaluate_impulse_band({"local_move_atr": 2.0}).reason, "LATE_OVEREXTENDED_IMPULSE"
        )

    def test_missing_or_invalid_fails_open(self) -> None:
        for bad in (None, {}, {"local_move_atr": None}, {"local_move_atr": float("nan")},
                    {"local_move_atr": float("inf")}, {"local_move_atr": -0.3},
                    {"local_move_atr": "bad"}, {"local_move_atr": True}):
            verdict = evaluate_impulse_band(bad)
            self.assertEqual(verdict.decision, "ALLOW_UNKNOWN")
            self.assertTrue(verdict.allowed)
            self.assertIsNone(verdict.local_move_atr)

    def test_invalid_thresholds_rejected(self) -> None:
        with self.assertRaises(ValueError):
            evaluate_impulse_band({"local_move_atr": 1.0}, min_move_atr=-0.1, max_move_atr=2.0)
        with self.assertRaises(ValueError):
            evaluate_impulse_band({"local_move_atr": 1.0}, min_move_atr=2.0, max_move_atr=2.0)

    def test_prefix_invariance_no_lookahead(self) -> None:
        rows = [
            {"local_move_atr": 0.25},
            {"local_move_atr": 0.72},
            {"local_move_atr": 1.45},
            {"local_move_atr": 2.60},
            {"local_move_atr": None},
            {"local_move_atr": 0.88},
        ]

        def compute_decisions(prefix: list[dict[str, float | None]]) -> list[str]:
            return [
                evaluate_impulse_band(
                    ctx,
                    min_move_atr=DEFAULT_MIN_MOVE_ATR,
                    max_move_atr=DEFAULT_MAX_MOVE_ATR,
                ).decision
                for ctx in prefix
            ]

        _assert_prefix_invariance(compute_decisions, rows)

    def test_unknown_atr_metrics_separate_from_confirmed_band(self):
        cols = ["v167_route", "v168_tp_band", "net_r", "placed_ts", "v178_context"]
        memory = {"parallel_v164": {"books": {"V168_PROFIT_5_7": {
            "v168_probe_history": {"schemas": [cols], "rows": [
                [0, "SMC_FVG", "BASE", 3.0, 1000, {}],
                [0, "SMC_FVG", "BASE", -1.0, 2000, {"local_move_atr": 0.8}],
                [0, "SMC_FVG", "BASE", 9.0, 3000, {"local_move_atr": 0.1}],
            ]}}}}}
        result = replay_snapshot(memory)["v168_base_probes"]["main_plus_impulse_band"]["all"]
        self.assertEqual(result["n"], 2)
        self.assertEqual(result["known_atr"]["net_r"], -1.0)
        self.assertEqual(result["unknown_atr"]["net_r"], 3.0)
        self.assertEqual(result["unknown_atr_count"], 1)

    def test_replay_snapshot_separates_populations(self) -> None:
        cols = ["v167_route", "v168_tp_band", "net_r", "placed_ts", "v178_context"]
        memory = {
            "parallel_v164": {
                "books": {
                    "V168_PROFIT_5_7": {
                        "v168_probe_history": {
                            "schemas": [cols],
                            "rows": [
                                [0, "SMC_FVG", "BASE", -1.0, 1000, {"local_move_atr": 0.2}],
                                [0, "SMC_FVG", "BASE", 1.5, 2000, {"local_move_atr": 0.8}],
                                [0, "EARLY_TREND_M1", "BASE", -1.0, 3000, {"local_move_atr": 0.9}],
                                [0, "SMC_FVG", "EXT_30", 99.0, 4000, {"local_move_atr": 0.8}],
                                [0, "SMC_FVG", "BASE", -1.0, 5000, {"local_move_atr": 2.5}],
                            ],
                        },
                        "v178_pairs": {
                            "results": [
                                {
                                    "route": "SMC_FVG",
                                    "placed_ts": 1000,
                                    "context": {"local_move_atr": 0.8},
                                    "arms": {"A": {"quality": "OBSERVED_M1", "status": "closed", "net_r": 1.2}},
                                },
                                {
                                    "route": "SMC_FVG",
                                    "placed_ts": 2000,
                                    "context": {"local_move_atr": 2.3},
                                    "arms": {"A": {"quality": "OBSERVED_M1", "status": "closed", "net_r": -1.0}},
                                },
                            ]
                        },
                    }
                }
            }
        }
        report = replay_snapshot(memory)
        self.assertEqual(report["v168_base_probes"]["baseline_pre_veto"]["all"]["n"], 4)
        self.assertEqual(report["v168_base_probes"]["main_plus_impulse_band"]["all"]["n"], 1)
        self.assertEqual(report["v168_base_probes"]["main_plus_impulse_band"]["all"]["net_r"], 1.5)
        self.assertEqual(report["v178_strict_a"]["main_plus_impulse_band"]["all"]["n"], 1)
        self.assertEqual(report["v178_strict_a"]["main_plus_impulse_band"]["all"]["net_r"], 1.2)


if __name__ == "__main__":
    unittest.main()
