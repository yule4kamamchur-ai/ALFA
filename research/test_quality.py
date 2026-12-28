"""Synthetic-only test suite; no exchange or bot state access."""
import unittest
from research.test_trade_quality_engine import TradeQualityEngineTests  # dedicated OFF rubric tests via existing CI
import optuna
from hypothesis import given, settings, strategies as st
from sklearn.metrics import brier_score_loss
from research.quality import (chronological_folds, reserve_holdout,
                              assert_prefix_invariance, realized_metrics)


class QualityTests(unittest.TestCase):
    def test_equal_times_and_unmatured_labels_purged(self):
        times = [0, 0, 10, 20, 30, 40, 50, 60, 70, 80]
        ends = [1, 99, 12, 21, 32, 41, 52, 61, 72, 81]
        train, held = reserve_holdout(times, ends, holdout_groups=2)
        self.assertNotIn(1, train)
        self.assertEqual([times[i] for i in held], [70, 80])
        for tr, va in chronological_folds(times, ends, n_splits=2):
            self.assertNotIn(1, tr)
            self.assertLess(max(ends[i] for i in tr), min(times[i] for i in va))
            self.assertTrue(set(times[i] for i in tr).isdisjoint(times[i] for i in va))

    @settings(max_examples=40, derandomize=True, deadline=None, database=None)
    @given(st.lists(st.integers(min_value=1, max_value=3), min_size=10, max_size=30))
    def test_folds_and_holdout_have_no_time_overlap(self, counts):
        d = [10*t for t, count in enumerate(counts) for _ in range(count)]
        ends = [t+1 for t in d]
        fit, hold = reserve_holdout(d, ends, holdout_groups=2)
        self.assertLess(max(ends[i] for i in fit), min(d[i] for i in hold))
        train_d, train_e = [d[i] for i in fit], [ends[i] for i in fit]
        for tr, va in chronological_folds(train_d, train_e, n_splits=3):
            self.assertLess(max(train_e[i] for i in tr), min(train_d[i] for i in va))
            self.assertLess(max(train_d[i] for i in tr), min(train_d[i] for i in va))

    def test_reject_invalid_timestamps(self):
        for d, end in [([2,1],[3,2]),([1],[0]),([1,2],[3]),([1.5],[2])]:
            with self.assertRaises(ValueError):
                reserve_holdout(d, end, holdout_groups=1)

    def test_prefix_detects_future_leak(self):
        rows = [1, 2, 4, 8]
        assert_prefix_invariance(lambda x: list(x), rows, [1,2,3])
        with self.assertRaises(AssertionError):
            assert_prefix_invariance(lambda x: [sum(x)]*len(x), rows, [2])

    def test_metrics_empty_and_no_losses(self):
        self.assertIsNone(realized_metrics([])["win_rate"])
        self.assertIsNone(realized_metrics([1, 2])["profit_factor"])
        result = realized_metrics([2, -3, 1, -1])
        self.assertEqual(result["net_usdt"], -1)
        self.assertAlmostEqual(result["profit_factor"], 0.75)
        self.assertEqual(result["realized_max_drawdown_usdt"], 3)
        with self.assertRaises(ValueError):
            realized_metrics([float("nan")])

    def test_optuna_seeded_fixture_and_probability_metric(self):
        # No historical or real-market claims; prove the optimizer and metric run.
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        study = optuna.create_study(sampler=optuna.samplers.RandomSampler(seed=7))
        study.enqueue_trial({"x": 3})
        study.optimize(lambda trial: (trial.suggest_int("x", 0, 10)-3)**2, n_trials=8)
        self.assertEqual(study.best_value, 0)
        self.assertAlmostEqual(brier_score_loss([0, 1],[0.25,0.75]), 0.0625)

if __name__ == "__main__":
    unittest.main()
