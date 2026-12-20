"""Offline synthetic checks. Run: python3 research/test_residual_veto.py"""
from copy import deepcopy
import unittest

from research.residual_veto import STEP, decision, label, report


class GateTest(unittest.TestCase):
    def row(self, side=1, z=-.75, turn=0, asof=STEP):
        return {"placed_ts": STEP + 1, "side": side,
                "context": {"residual": {"asof": asof, "z60": z, "turn": turn}}}

    def test_veto(self):
        self.assertEqual(decision(self.row()), "skip")
        self.assertEqual(decision(self.row(-1, .75, .1)), "skip")
        self.assertEqual(decision(self.row(1, -1, .01)), "keep")

    def test_uncertain_data(self):
        for r in [self.row(asof=2 * STEP), self.row(asof=1), self.row(z=float("nan")),
                  self.row(side=True), dict(self.row(), placed_ts=2 * STEP)]:
            self.assertEqual(decision(r), "keep_unknown")

    def test_cost_label_and_unresolved(self):
        a = {"status": "closed", "quality": "OBSERVED_M1", "net_r": -.62, "opened_ts": STEP + 1}
        self.assertEqual(label(a), ("filled", -.62))
        self.assertIsNone(label(dict(a, quality="PARTIAL_ENTRY_BAR"))[1])
        self.assertIsNone(label({})[1])
        self.assertIsNone(label({"status": "expired", "net_r": 0, "opened_ts": STEP})[1])

    def test_chronology_and_dedup(self):
        split = STEP + 100
        a = {"status": "closed", "quality": "OBSERVED_M1", "net_r": -.62,
             "opened_ts": split, "end_ts": split + 40}
        r = dict(self.row(), identity="r1", arms={"A": a}, source="SELECTED")
        s = dict(deepcopy(r), identity="r2", placed_ts=split)
        d = {"results": [r, s], "active": {}}
        m = {"last_run_ts": split + 100, "parallel_v164": {"books": {
            "V168_PROFIT_5_7": {"v178_pairs": d}}}}
        original = deepcopy(m)
        g = report(m, split)["groups"]
        self.assertEqual(g["purged/SELECTED"]["counts"]["filled"], 1)
        self.assertEqual(g["holdout/SELECTED"]["delta_r"], .62)
        self.assertEqual(m, original)
        d["active"]["r1"] = r
        with self.assertRaises(ValueError):
            report(m, split)


if __name__ == "__main__":
    unittest.main()
