"""Regression & methodology tests for TARGET10 Adaptive V2."""
from __future__ import annotations

import stat
import tempfile
import unittest
from pathlib import Path

from research.target10_outcome_model import MultiOutcomeModel, classify_outcome
from research.target10_v2_engine import (
    REPLAY_LABEL,
    chronological_slot_replay,
    purged_walk_forward,
)
from research.target10_v2_shadow_bridge import (
    MANIFEST_FILE,
    STATE_FILE,
    evaluate_shadow_signal,
    init_shadow_state,
)


def _ep(idx: int, *, side: int = -1, r: float = 0.8, reason: str = "PROFIT_LOCK_STOP", placed: int = 1000, end: int = 2000, move_atr: float = 1.0, risk_usd: float = 4.5, entry: float = 100.0, stop: float = 101.2, tp: float = 95.8):
    return {
        "identity": f"e{idx}",
        "symbol": "SOL_USDT",
        "side": side,
        "route": "MEMORY_RETEST",
        "risk_usd": risk_usd,
        "placed_ts": placed,
        "end_ts": end,
        "entry": entry,
        "initial_stop": stop,
        "tp": tp,
        "net_r": r,
        "reason": reason,
        "context": {"local_move_atr": move_atr, "local_er": 0.6, "local_side": side, "relative": "ALIGNED", "btc_pressure": 0},
    }


class Target10V2Tests(unittest.TestCase):
    def test_outcome_classification_separates_profit_lock_and_full_tp(self):
        self.assertEqual(classify_outcome(_ep(1, r=0.82, reason="PROFIT_LOCK_STOP")), "PROFIT_LOCK_STOP")
        self.assertEqual(classify_outcome(_ep(2, r=-1.05, reason="STOP")), "LOSS_CLOSE")
        self.assertEqual(classify_outcome(_ep(3, r=3.45, reason="TAKE_PROFIT")), "FULL_TP")

    def test_ev_unknown_fails_closed_when_positive_ev_required(self):
        m = MultiOutcomeModel()  # untrained => EV_UNKNOWN
        pred = m.predict(_ep(1), planned_loss_usd=5.0)
        self.assertEqual(pred["ev_status"], "EV_UNKNOWN")
        res = chronological_slot_replay(
            [_ep(1)],
            name="C_EV",
            entry_filter=lambda e, g, p: (True, ""),
            model=m,
            require_positive_ev=True,
        )
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["rejection_reasons"].get("EV_UNKNOWN_REJECTED"), 1)
        self.assertEqual(res["data_kind"], REPLAY_LABEL)

    def test_multi_outcome_probabilities_consistent_and_no_full_tp_inflation(self):
        eps = [_ep(i, r=0.82, reason="PROFIT_LOCK_STOP", placed=i * 1000, end=i * 1000 + 500) for i in range(15)] + [
            _ep(15 + i, r=-1.06, reason="STOP", placed=(15 + i) * 1000, end=(15 + i) * 1000 + 500) for i in range(15)
        ]
        m = MultiOutcomeModel()
        m.fit(eps)
        p = m.predict(_ep(99), planned_loss_usd=5.0)
        self.assertEqual(p["ev_status"], "ESTIMATED")
        self.assertAlmostEqual(p["p_positive_close"] + p["p_loss_close"], 1.0, places=3)
        self.assertLessEqual(p["p_full_tp"] + p["p_profit_lock_stop"], p["p_positive_close"] + 1e-3)
        # With 0% full TP in training, expected realized R must stay negative (NOT inflated by full planned TP!)
        self.assertLess(p["expected_realized_r"], 0.1)

    def test_control_preserves_baseline_risk_and_enforces_slots(self):
        # 3 overlapping trades at t=1000..5000 with max_slots=2 => 3rd MUST be rejected SLOTS_FULL
        eps = [
            _ep(1, risk_usd=3.0, r=1.0, placed=1000, end=5000),
            _ep(2, risk_usd=3.0, r=1.0, placed=1100, end=5000),
            _ep(3, risk_usd=3.0, r=1.0, placed=1200, end=5000),
        ]
        res = chronological_slot_replay(eps, name="A_CONTROL", entry_filter=lambda e, g, p: (True, ""), is_control=True, max_slots=2)
        self.assertEqual(res["trades"], 2)
        self.assertEqual(res["rejection_reasons"].get("SLOTS_FULL"), 1)
        # Exact baseline risk_usd preserved: 2 * (1.0 * 3.0) = +6.0 USDT
        self.assertEqual(res["net_pnl_usdt"], 6.0)

    def test_purged_walk_forward_removes_overlapping_training_episodes(self):
        # Create 70 episodes where early ones overlap into later test windows
        eps = []
        for i in range(70):
            placed = i * 1000
            end = placed + (12000 if i in (29, 30) else 500)
            eps.append(_ep(i, r=0.8 if i % 2 == 0 else -1.0, reason="PROFIT_LOCK_STOP" if i % 2 == 0 else "STOP", placed=placed, end=end))
        wf = purged_walk_forward(eps, folds=3)
        self.assertEqual(wf["status"], "OK")
        self.assertGreaterEqual(wf["folds"][0]["purged_overlap_n"], 2)

    def test_shadow_bridge_permissions_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = init_shadow_state(tmp, 1000)
            self.assertEqual(st["status"], "INITIALIZED")
            self.assertEqual(stat.S_IMODE(Path(tmp).stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((Path(tmp) / STATE_FILE).stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((Path(tmp) / MANIFEST_FILE).stat().st_mode), 0o600)
            with self.assertRaises(ValueError):
                init_shadow_state(tmp, 2000)

            m = MultiOutcomeModel()  # untrained => C rejects EV_UNKNOWN
            ev = evaluate_shadow_signal(_ep(1), m)
            self.assertTrue(ev["A_CONTROL"]["accepted"])
            self.assertFalse(ev["C_TARGET10_V2_REALIZED_EV"]["accepted"])
            self.assertEqual(ev["C_TARGET10_V2_REALIZED_EV"]["reason"], "EV_UNKNOWN_REJECTED")


if __name__ == "__main__":
    unittest.main()
