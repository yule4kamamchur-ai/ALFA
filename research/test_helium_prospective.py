"""Comprehensive audit, reliability, concurrency, and integration tests for HELIUM V2."""
from __future__ import annotations

import json
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from research.helium_prospective import (
    ATR_INVALID_TYPE,
    ATR_MISSING,
    ATR_MISSING_CONTEXT,
    ATR_NEGATIVE,
    ATR_NON_FINITE,
    ATR_OVERFLOW,
    ATR_VALID,
    ATR_ZERO_UNVERIFIED,
    IntegrityError,
    MANIFEST_FILE,
    MODEL_FILE_NAMES,
    STATE_FILE,
    TX_FILE,
    advance,
    initialize,
    read_verified_state,
    summary,
    validate_atr,
    verify_ledger_integrity,
    write_private_ledgers,
)
from research.helium_runner import run_cycle
from research.impulse_band_gate import evaluate_impulse_band
from research.shadow_impulse_rehab import ShadowImpulseRehabBook, evaluate_shadow_candidate


class AuditTests(unittest.TestCase):
    def test_invalid_thresholds(self):
        for f in (
            lambda **k: evaluate_impulse_band({}, **k),
            lambda **k: evaluate_shadow_candidate("RETEST_12", {}, **k),
        ):
            for a, b in [(float("nan"), 2), (0.5, float("inf")), (True, 2), (0.5, False)]:
                with self.assertRaises(ValueError):
                    f(min_move_atr=a, max_move_atr=b)

    def test_duplicate_decision_and_invalid_outcome(self):
        b = ShadowImpulseRehabBook()
        v = b.record_decision("id", "RETEST_12", {"local_move_atr": 1.0})
        self.assertEqual(v, b.record_decision("id", "EARLY_TREND_M1", {"local_move_atr": 9.0}))
        for bad in [None, True, "invalid", float("nan"), 10**1000]:
            self.assertFalse(b.record_outcome("id", bad))

    def test_unified_atr_validator_all_modes(self):
        self.assertEqual(validate_atr(None), (None, None, ATR_MISSING_CONTEXT))
        self.assertEqual(validate_atr({}), (None, None, ATR_MISSING))
        self.assertEqual(validate_atr({"local_move_atr": None}), (None, None, ATR_MISSING))
        self.assertEqual(validate_atr({"local_move_atr": True}), (None, None, ATR_INVALID_TYPE))
        self.assertEqual(validate_atr({"local_move_atr": "1.0"}), (None, None, ATR_INVALID_TYPE))
        self.assertEqual(validate_atr({"local_move_atr": 10**1000}), (None, None, ATR_OVERFLOW))
        self.assertEqual(validate_atr({"local_move_atr": float("nan")}), (None, None, ATR_NON_FINITE))
        self.assertEqual(validate_atr({"local_move_atr": float("inf")}), (None, None, ATR_NON_FINITE))
        self.assertEqual(validate_atr({"local_move_atr": -0.5}), (None, -0.5, ATR_NEGATIVE))
        self.assertEqual(validate_atr({"local_move_atr": 0.0}), (None, 0.0, ATR_ZERO_UNVERIFIED))
        self.assertEqual(validate_atr({"local_move_atr": 0.85}), (0.85, 0.85, ATR_VALID))


def active(
    route,
    atr,
    ts,
    *,
    symbol="SOL_USDT",
    side=-1,
    risk_usd=11.4,
    margin_usd=80.0,
):
    return {
        "symbol": symbol,
        "side": side,
        "route": route,
        "placed_ts": ts,
        "risk_usd": risk_usd,
        "context": {"local_move_atr": atr},
        "arms": {
            "A": {
                "phase": "OPEN",
                "fee_rate": 0.0002,
                "slippage_rate": 0.0001,
                "spread_cost_rate": 0.0005,
                "funding_rate": 0.0001,
                "sizing": {
                    "reference_planned_loss_usd": risk_usd,
                    "v168_margin_usd": margin_usd,
                    "position_usdt": margin_usd * 5,
                    "effective_leverage": 5.0,
                    "max_leverage": 5.0,
                },
            }
        },
    }


def closed(identity, p, ts, r=1.0, quality="OBSERVED_M1", status="closed", peak_r=None, trough_r=None):
    arm = {
        "status": status,
        "quality": quality,
        "net_r": r,
        "opened_ts": p["placed_ts"],
        "end_ts": ts,
    }
    if peak_r is not None:
        arm["peak_r"] = peak_r
    if trough_r is not None:
        arm["trough_r"] = trough_r
    return {**p, "identity": identity, "end_ts": ts, "arms": {"A": arm}}


class ProspectiveTests(unittest.TestCase):
    def test_strict_forward_no_artificial_cap_and_mfe_mae(self):
        s = initialize("a" * 40, 100)
        old = active("RETEST_12", 1.0, 90)
        p = active("RETEST_12", 1.0, 110, risk_usd=10.0)  # > 5.0 USDT must NOT be capped!
        q = active("OTHER", 0.7, 111, risk_usd=4.5)
        z = active("OTHER", 0.0, 112, risk_usd=4.5)
        a = advance(s, "b" * 40, 120, {"active": {"old": old, "p": p, "q": q, "z": z}, "results": []})
        self.assertEqual(len(a["entries"]), 3)
        self.assertEqual(a["entries"]["p"]["risk_usd"], 10.0)
        self.assertEqual(a["entries"]["z"]["atr_reason"], ATR_ZERO_UNVERIFIED)
        self.assertEqual(a["entries"]["z"]["verdicts"]["HELIUM-1"], "UNKNOWN")

        unseen = closed("unseen", active("OTHER", 1.0, 121), 130)
        b = advance(
            a,
            "c" * 40,
            140,
            {
                "active": {},
                "results": [
                    closed("p", p, 130, r=1.5, peak_r=2.1, trough_r=-0.3),
                    closed("q", q, 131, r=-1.0, peak_r=0.4, trough_r=-1.0),
                    closed("z", z, 132, r=1.0),
                    unseen,
                ],
            },
        )
        rep = summary(b)
        self.assertEqual(rep["missed_unseen"], 1)
        # HELIUM-2 admitted p (+15.0 USDT) and q (-4.5 USDT) -> 110.50 USDT
        self.assertEqual(rep["models"]["HELIUM-2"]["account"]["balance_usdt"], 110.5)
        self.assertEqual(rep["models"]["HELIUM-2"]["account"]["max_dd_usdt"], 4.5)
        self.assertIsNone(rep["models"]["HELIUM-2"]["account"]["equity_max_dd_usdt"])
        # Verify MFE/MAE recorded accurately
        t_p = [t for t in b["accounts"]["HELIUM-2"]["trades"] if t["identity"] == "p"][0]
        self.assertEqual(t_p["mfe_r"], 2.1)
        self.assertEqual(t_p["mae_r"], -0.3)
        # CONTROL admitted q (-4.5) and z (+4.5) -> 100.0
        self.assertEqual(rep["models"]["CONTROL"]["account"]["balance_usdt"], 100.0)
        # HELIUM-1 admitted only q (-4.5) -> 95.5
        self.assertEqual(rep["models"]["HELIUM-1"]["account"]["balance_usdt"], 95.5)
        # Idempotent replay of same commit+ts
        self.assertEqual(b, advance(b, "c" * 40, 140, {"active": {}, "results": []}))

    def test_censored_overflow_and_invalid_chronology(self):
        p = active("OTHER", 1.0, 110, risk_usd=4.5)
        a = advance(initialize("a" * 40, 100), "b" * 40, 120, {"active": {"p": p}, "results": []})
        for bad in [
            closed("p", p, 119),
            closed("p", p, 150),
            closed("p", p, 130, quality="PARTIAL_ENTRY_BAR"),
            closed("p", p, 130, r=10**1000),
            closed("p", p, 130, r=True),
            closed("p", p, 130, r=float("nan")),
        ]:
            b = advance(a, "c" * 40, 140, {"active": {}, "results": [bad]})
            self.assertEqual(summary(b)["models"]["CONTROL"]["closed"], 0)
            self.assertEqual(summary(b)["models"]["CONTROL"]["account"]["balance_usdt"], 100.0)
        with self.assertRaises(ValueError):
            advance(a, "c" * 40, 119, {"active": {}, "results": []})

    def test_out_of_order_closure_drawdown_chronology(self):
        s = initialize("a" * 40, 100)
        e1 = active("OTHER", 0.8, 105, risk_usd=10.0)
        e2 = active("OTHER", 0.8, 106, risk_usd=10.0)
        s = advance(s, "b" * 40, 110, {"active": {"e1": e1, "e2": e2}, "results": []})
        # Settle later trade (e2, end=130, +20) FIRST, then earlier trade (e1, end=120, -10)
        s = advance(s, "c" * 40, 140, {"active": {}, "results": [closed("e2", e2, 130, r=2.0)]})
        s = advance(s, "d" * 40, 150, {"active": {}, "results": [closed("e1", e1, 120, r=-1.0)]})
        # Chronological order is: e1 (100 -> 90, dd=10) then e2 (90 -> 110, dd=0) => max_dd = 10.0
        acct = s["accounts"]["CONTROL"]
        self.assertEqual(acct["trades"][0]["identity"], "e1")
        self.assertEqual(acct["trades"][1]["identity"], "e2")
        self.assertEqual(acct["balance_usdt"], 110.0)
        self.assertEqual(acct["max_dd_usdt"], 10.0)

    def test_risk_and_margin_exceedance_flagged_without_mutating_risk(self):
        s = initialize("a" * 40, 100)
        p = active("OTHER", 0.8, 110, risk_usd=120.0, margin_usd=200.0)
        s = advance(s, "b" * 40, 120, {"active": {"p": p}, "results": []})
        s = advance(s, "c" * 40, 140, {"active": {}, "results": [closed("p", p, 130, r=0.1)]})
        acct = s["accounts"]["CONTROL"]
        self.assertEqual(acct["risk_exceeded_count"], 1)
        self.assertEqual(acct["margin_exceeded_count"], 1)
        self.assertEqual(acct["trades"][0]["risk_usd"], 120.0)

    def test_rollback_and_duplicate_commit_rejected(self):
        s = initialize("a" * 40, 100)
        s = advance(s, "b" * 40, 120, {"active": {}, "results": []})
        with self.assertRaises(IntegrityError):
            advance(s, "a" * 40, 130, {"active": {}, "results": []})
        with self.assertRaises(IntegrityError):
            advance(
                s,
                "c" * 40,
                130,
                {"active": {}, "results": []},
                ancestry_checker=lambda old, new: False,
            )

    def test_crash_recovery_corruption_and_permissions(self):
        s = initialize("a" * 40, 100)
        with tempfile.TemporaryDirectory() as tmp:
            write_private_ledgers(s, tmp)
            # Verify strict 0700 dir and 0600 files
            self.assertEqual(stat.S_IMODE(Path(tmp).stat().st_mode), 0o700)
            for fname in (STATE_FILE, MANIFEST_FILE, TX_FILE, *MODEL_FILE_NAMES.values()):
                self.assertEqual(stat.S_IMODE((Path(tmp) / fname).stat().st_mode), 0o600)
            verify_ledger_integrity(tmp)

            # Simulate mid-transaction crash
            s2 = advance(s, "b" * 40, 120, {"active": {}, "results": []})
            with self.assertRaises(RuntimeError):
                write_private_ledgers(s2, tmp, simulate_crash_after=STATE_FILE)
            with self.assertRaises(IntegrityError):
                read_verified_state(tmp, auto_recover=False)

            # Recover cleanly with completed write
            write_private_ledgers(s2, tmp)
            self.assertEqual(read_verified_state(tmp)["cycles"], 1)

            # Tamper with a single ledger file -> checksum mismatch MUST halt
            led = Path(tmp) / MODEL_FILE_NAMES["HELIUM-2"]
            led.write_text(led.read_text(encoding="utf-8") + " ", encoding="utf-8")
            with self.assertRaises(IntegrityError):
                verify_ledger_integrity(tmp)

    def test_concurrent_ledger_writes(self):
        s = initialize("a" * 40, 100)
        errors: list[Exception] = []
        with tempfile.TemporaryDirectory() as tmp:
            write_private_ledgers(s, tmp)

            def worker(idx: int):
                try:
                    st = initialize("a" * 40, 100 + idx)
                    write_private_ledgers(st, tmp)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(1, 6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(errors, [])
            verify_ledger_integrity(tmp)

    def test_no_paper_runtime_imports(self):
        src = Path("research/helium_prospective.py").read_text(encoding="utf-8")
        runner_src = Path("research/helium_runner.py").read_text(encoding="utf-8")
        for forbidden in ("alfa_runtime", "mexc_profit_v168", "mexc_multi_scanner"):
            self.assertNotIn(forbidden, src)
            self.assertNotIn(forbidden, runner_src)

    def test_runner_three_consecutive_cycles_and_restart(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir:
            def git(*args):
                subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)

            git("init", "-b", "alfa-runtime")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@local")

            def commit_mem(ts: int, act: dict, res: list):
                p = Path(repo) / "state" / "multi_scanner_memory.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                payload = {
                    "last_run_ts": ts,
                    "parallel_v164": {
                        "books": {
                            "V168_PROFIT_5_7": {
                                "v178_pairs": {"active": act, "results": res}
                            }
                        }
                    },
                }
                p.write_text(json.dumps(payload), encoding="utf-8")
                git("add", "state/multi_scanner_memory.json")
                git("commit", "-m", f"snap {ts}")

            # Commit 0: genesis (pre-cutoff episode must be ignored)
            commit_mem(1000, {}, [])
            r0 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False)
            self.assertEqual(r0["status"], "INITIALIZED")

            # Commit 1: admit RETEST_12 (0.8 ATR) & OTHER (0.9 ATR)
            e1 = active("RETEST_12", 0.8, 1050, risk_usd=5.0)
            e2 = active("OTHER", 0.9, 1060, risk_usd=5.0)
            commit_mem(1100, {"e1": e1, "e2": e2}, [])
            r1 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False)
            self.assertEqual(r1["status"], "ADVANCED")
            self.assertEqual(r1["processed_commits"], 1)

            # Commit 2 & 3: settle e1 (+2R) and e2 (-1R), run cycle after restart
            commit_mem(1200, {"e2": e2}, [closed("e1", e1, 1150, r=2.0, peak_r=2.2, trough_r=-0.2)])
            commit_mem(1300, {}, [closed("e1", e1, 1150, r=2.0), closed("e2", e2, 1250, r=-1.0)])
            r2 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False)
            self.assertEqual(r2["status"], "ADVANCED")
            self.assertEqual(r2["processed_commits"], 2)

            # Control restart: must stay UP_TO_DATE and never re-init genesis
            r3 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, include_private_summary=True)
            self.assertEqual(r3["status"], "UP_TO_DATE")
            rep = r3["summary"]
            self.assertEqual(rep["cutoff_ts"], 1000)
            self.assertEqual(rep["cycles"], 3)
            self.assertEqual(rep["models"]["HELIUM-2"]["account"]["balance_usdt"], 105.0)
            self.assertEqual(rep["models"]["HELIUM-1"]["account"]["balance_usdt"], 95.0)
            self.assertEqual(rep["models"]["CONTROL"]["account"]["balance_usdt"], 95.0)


if __name__ == "__main__":
    unittest.main()
