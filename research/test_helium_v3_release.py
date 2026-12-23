"""V3 FINAL release tests for ALFA HELIUM: multiprocess lock, stage crashes, checkpoint rollback,
privacy-by-default CLI, 0600 temp files, SimAccount probe, and 12-cycle integration test."""
from __future__ import annotations

import json
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from research.helium_checkpoint import (
    CheckpointError,
    FileCheckpointStore,
    GitHubAppCheckpointAdapter,
)
from research.helium_prospective import (
    MANIFEST_FILE,
    MODEL_FILE_NAMES,
    STATE_FILE,
    PREV_STATE_FILE,
    TX_FILE,
    IntegrityError,
    advance,
    initialize,
    ledger_lock,
    read_verified_state,
    verify_ledger_integrity,
    
)
from research.test_helium_guard_fixture import run_cycle, write_fixture, recover_fixture
from research.helium_sim_probe import MarketBar, SimAccount, assess_market_stream


def _active(
    route: str,
    atr: float | None,
    ts: int,
    *,
    symbol: str = "SOL_USDT",
    side: int = -1,
    risk_usd: float = 5.0,
    margin_usd: float = 20.0,
) -> dict:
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
                    "position_usdt": margin_usd * 5.0,
                    "effective_leverage": 5.0,
                    "max_leverage": 5.0,
                },
            }
        },
    }


def _closed(identity: str, p: dict, ts: int, r: float = 1.0, peak_r: float = 1.5, trough_r: float = -0.3) -> dict:
    return {
        **p,
        "identity": identity,
        "end_ts": ts,
        "arms": {
            "A": {
                "status": "closed",
                "quality": "OBSERVED_M1",
                "net_r": r,
                "opened_ts": p["placed_ts"],
                "end_ts": ts,
                "peak_r": peak_r,
                "trough_r": trough_r,
            }
        },
    }


def _mp_worker(repo: str, state_dir: str, checkpoint_path: str, out_q: multiprocessing.Queue) -> None:
    try:
        cp = FileCheckpointStore(checkpoint_path, forbid_inside=state_dir)
        res = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
        out_q.put(("OK", res["status"], res["cycles"]))
    except Exception as exc:
        out_q.put(("ERR", type(exc).__name__, str(exc)))


def _git(repo: str, *args: str) -> None:
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)


def _commit_mem(repo: str, ts: int, act: dict, res: list) -> None:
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
    _git(repo, "add", "state/multi_scanner_memory.json")
    _git(repo, "commit", "-m", f"snap {ts}")


class HeliumV3ReleaseTests(unittest.TestCase):
    def test_crash_at_every_stage_and_auto_recovery(self):
        stages = [
            STATE_FILE,
            MODEL_FILE_NAMES["CONTROL"],
            MODEL_FILE_NAMES["HELIUM-1"],
            MODEL_FILE_NAMES["HELIUM-2"],
            MANIFEST_FILE,
        ]
        for stage in stages:
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
                cp = FileCheckpointStore(Path(cp_dir) / "checkpoint.json", forbid_inside=state_dir)
                s0 = initialize("a" * 40, 1000)
                p1 = _active("RETEST_12", 1.0, 1010, risk_usd=5.0)
                s1 = advance(s0, "b" * 40, 1020, {"active": {"p1": p1}, "results": []})
                s1 = advance(s1, "c" * 40, 1030, {"active": {}, "results": [_closed("p1", p1, 1025, r=2.0)]})
                write_fixture(s1, state_dir, checkpoint=cp)

                p2 = _active("OTHER", 0.9, 1040, risk_usd=4.0)
                s2 = advance(s1, "d" * 40, 1050, {"active": {"p2": p2}, "results": []})
                with self.assertRaises(RuntimeError):
                    write_fixture(s2, state_dir, simulate_crash_after=stage, checkpoint=cp)

                # Auto-recovery MUST restore last confirmed state (s1) without losing p1 or duplicating trades.
                recovered = recover_fixture(state_dir,checkpoint=cp)
                self.assertEqual(recovered["cycles"], 2)
                self.assertEqual(len(recovered["accounts"]["HELIUM-2"]["trades"]), 1)
                self.assertEqual(recovered["accounts"]["HELIUM-2"]["balance_usdt"], 110.0)
                # Subsequent write succeeds cleanly with s2
                write_fixture(s2, state_dir, checkpoint=cp)
                final = read_verified_state(state_dir, auto_recover=False, checkpoint=cp)
                self.assertEqual(final["cycles"], 3)
                self.assertEqual(len(final["accounts"]["HELIUM-2"]["trades"]), 1)

    def test_corrupted_backup_fails_closed(self):
        with tempfile.TemporaryDirectory() as state_dir:
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, state_dir)
            s1 = advance(s0, "b" * 40, 1020, {"active": {}, "results": []})
            with self.assertRaises(RuntimeError):
                write_fixture(s1, state_dir, simulate_crash_after=STATE_FILE)
            # Corrupt state.prev.json so recovery cannot verify prev_state_sha256
            prev_path = Path(state_dir) / PREV_STATE_FILE
            prev_path.write_text('{"corrupted": true}\n', encoding="utf-8")
            with self.assertRaises(IntegrityError):
                recover_fixture(state_dir)

    def test_tx_id_mismatch_detected(self):
        with tempfile.TemporaryDirectory() as state_dir:
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, state_dir)
            tx_path = Path(state_dir) / TX_FILE
            tx = json.loads(tx_path.read_text(encoding="utf-8"))
            tx["tx_id"] = "tampered-tx-id"
            tx_path.write_text(json.dumps(tx), encoding="utf-8")
            with self.assertRaises(IntegrityError):
                verify_ledger_integrity(state_dir)

    def test_full_local_rollback_and_tampered_checkpoint_detected(self):
        with tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as backup_dir, tempfile.TemporaryDirectory() as cp_dir:
            cp_file = Path(cp_dir) / "checkpoint.json"
            cp = FileCheckpointStore(cp_file, forbid_inside=state_dir)
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, state_dir, checkpoint=cp)
            # Snapshot state_dir at cycle 0
            for f in Path(state_dir).iterdir():
                if f.is_file() and f.name != ".helium.lock":
                    (Path(backup_dir) / f.name).write_bytes(f.read_bytes())

            # Advance to cycle 1 (updates external checkpoint)
            s1 = advance(s0, "b" * 40, 1020, {"active": {}, "results": []})
            write_fixture(s1, state_dir, checkpoint=cp)

            # Full simultaneous rollback of ALL local files in state_dir to cycle 0
            for f in Path(backup_dir).iterdir():
                (Path(state_dir) / f.name).write_bytes(f.read_bytes())

            # Local checks alone cannot see rollback, but external checkpoint MUST halt!
            verify_ledger_integrity(state_dir)
            with self.assertRaises(CheckpointError):
                read_verified_state(state_dir, auto_recover=False, checkpoint=cp)

            # Also verify tampered checkpoint content halts
            cp_file.write_text("{bad json", encoding="utf-8")
            with self.assertRaises(CheckpointError):
                read_verified_state(state_dir, auto_recover=False, checkpoint=cp)

    def test_checkpoint_forbidden_inside_state_dir_and_github_stub(self):
        with tempfile.TemporaryDirectory() as state_dir:
            with self.assertRaises(CheckpointError):
                FileCheckpointStore(Path(state_dir) / "checkpoint.json", forbid_inside=state_dir)
        adapter = GitHubAppCheckpointAdapter("owner/private-witness", "refs/heads/witness")
        with self.assertRaises(CheckpointError):
            adapter.read()
        with self.assertRaises(CheckpointError):
            adapter.write({"tx_id": "x"})

    def test_multiprocess_contention_whole_cycle_lock(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            _commit_mem(repo, 1000, {}, [])
            cp_path = str(Path(cp_dir) / "checkpoint.json")
            cp = FileCheckpointStore(cp_path, forbid_inside=state_dir)
            run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)

            e1 = _active("RETEST_12", 1.0, 1010, risk_usd=5.0)
            _commit_mem(repo, 1100, {"e1": e1}, [])
            _commit_mem(repo, 1200, {}, [_closed("e1", e1, 1150, r=2.0)])

            q: multiprocessing.Queue = multiprocessing.Queue()
            procs = [
                multiprocessing.Process(target=_mp_worker, args=(repo, state_dir, cp_path, q))
                for _ in range(4)
            ]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=15)
                self.assertEqual(p.exitcode, 0)

            results = [q.get(timeout=2) for _ in range(4)]
            for kind, status, cycles in results:
                self.assertEqual(kind, "OK", f"Worker failed: {status} {cycles}")
                self.assertIn(status, ("ADVANCED", "UP_TO_DATE"))
                self.assertEqual(cycles, 2)

            st = read_verified_state(state_dir, checkpoint=cp)
            # Exactly ONE trade recorded despite 4 concurrent OS processes
            self.assertEqual(len(st["accounts"]["HELIUM-2"]["trades"]), 1)
            self.assertEqual(st["accounts"]["HELIUM-2"]["balance_usdt"], 110.0)

    def test_cli_privacy_by_default_and_0600_permissions(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            cp_file = str(Path(cp_dir) / "checkpoint.json")
            _commit_mem(repo, 1000, {}, [])
            e1 = _active("RETEST_12", 1.0, 1010, symbol="SOL_USDT", risk_usd=5.0)
            _commit_mem(repo, 1100, {"e1": e1}, [])
            _commit_mem(repo, 1200, {}, [_closed("e1", e1, 1150, r=2.0)])

            env = {**os.environ, "PYTHONPATH": str(Path.cwd())}
            p1 = subprocess.run([sys.executable,"-m","research.helium_runner","--repo",repo,"--state-dir",state_dir,"--checkpoint-file",cp_file,"--no-fetch","--once"],capture_output=True,text=True,env=env)
            self.assertEqual(p1.returncode,3)
            self.assertIn("HOLD_UNAPPROVED_HELIUM_MODE",p1.stderr)
            parsed=run_cycle(repo,state_dir,fetch=False,checkpoint=FileCheckpointStore(cp_file,forbid_inside=state_dir))
            self.assertEqual(parsed["status"],"INITIALIZED")
            for secret_word in ("SOL_USDT","balance_usdt","110.0","trades","accounts","RETEST_12"):
                self.assertNotIn(secret_word,json.dumps(parsed))

            # Verify strict 0700 dir and 0600 files (including checkpoint and no leftover .tmp)
            self.assertEqual(stat.S_IMODE(Path(state_dir).stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(Path(cp_file).stat().st_mode), 0o600)
            for f in Path(state_dir).iterdir():
                self.assertFalse(f.name.endswith(".tmp"), f"Leftover temp file: {f.name}")
                self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)

    def test_sim_probe_availability_and_account_mechanics(self):
        probe_empty = assess_market_stream([])
        self.assertFalse(probe_empty["ready_for_full_simulation"])
        self.assertEqual(probe_empty["reason"], "NEEDS_M1_MARK_STREAM")

        acct = SimAccount("HELIUM-2", balance_usdt=100.0, max_risk_slots=1)
        b_fill = MarketBar(ts=1060, symbol="SOL_USDT", open=101.0, high=102.0, low=99.5, close=101.0, mark_price=101.0)
        b_mark = MarketBar(ts=1120, symbol="SOL_USDT", open=101.0, high=101.5, low=98.0, close=98.5, mark_price=98.5)
        b_sl_tp = MarketBar(ts=1180, symbol="SOL_USDT", open=98.5, high=111.0, low=94.0, close=105.0, mark_price=105.0)
        probe_ok = assess_market_stream([b_fill, b_mark, b_sl_tp])
        self.assertTrue(probe_ok["ready_for_full_simulation"])
        self.assertTrue(probe_ok["has_mark_prices"])

        self.assertEqual(
            acct.submit_limit(
                "o1", symbol="SOL_USDT", side=1, limit_price=100.0, stop_price=95.0,
                tp_price=110.0, qty=1.0, margin_usd=20.0, risk_usd=5.0,
                placed_ts=1000, expires_ts=2000, fee_rate=0.0002, slippage_rate=0.0001,
            ),
            "PENDING_LIMIT",
        )
        # Duplicate event ignored
        self.assertEqual(
            acct.submit_limit(
                "o1", symbol="SOL_USDT", side=1, limit_price=100.0, stop_price=95.0,
                tp_price=110.0, qty=1.0, margin_usd=20.0, risk_usd=5.0,
                placed_ts=1000, expires_ts=2000,
            ),
            "DUPLICATE_IGNORED",
        )
        # Second order blocked by max_risk_slots=1
        self.assertEqual(
            acct.submit_limit(
                "o2", symbol="BTC_USDT", side=1, limit_price=100.0, stop_price=95.0,
                tp_price=110.0, qty=1.0, margin_usd=20.0, risk_usd=5.0,
                placed_ts=1000, expires_ts=2000,
            ),
            "SLOT_FULL",
        )
        # Insufficient margin check on a 2-slot account
        acct2 = SimAccount("CONTROL", balance_usdt=100.0, max_risk_slots=2)
        self.assertEqual(
            acct2.submit_limit(
                "o_big", symbol="SOL_USDT", side=1, limit_price=100.0, stop_price=95.0,
                tp_price=110.0, qty=1.0, margin_usd=150.0, risk_usd=5.0,
                placed_ts=1000, expires_ts=2000,
            ),
            "INSUFFICIENT_MARGIN",
        )

        # Causal fill, mark-to-market equity DD, and conservative SL-before-TP exit
        ev1 = acct.process_bar(b_fill)
        self.assertEqual(ev1, ["FILLED:o1"])
        acct.process_bar(b_mark)
        self.assertGreater(acct.max_equity_dd_usdt, 0.0)
        ev3 = acct.process_bar(b_sl_tp)
        self.assertEqual(ev3, ["CLOSED:o1:SL"])
        self.assertEqual(len(acct.closed_trades), 1)
        self.assertLess(acct.balance_usdt, 100.0)
        self.assertGreater(acct.max_balance_dd_usdt, 0.0)

    def test_no_lookahead_and_twelve_consecutive_cycles_with_crash(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            cp = FileCheckpointStore(Path(cp_dir) / "checkpoint.json", forbid_inside=state_dir)

            # Genesis at ts=1000 (cycle 0)
            _commit_mem(repo, 1000, {}, [])
            r0 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
            self.assertEqual(r0["status"], "INITIALIZED")

            # Run 12 consecutive cycles with controlled restarts and 1 mid-way simulated crash
            active_map: dict[str, dict] = {}
            results_list: list[dict] = []
            for i in range(1, 13):
                ts = 1000 + i * 120
                eid = f"ep_{i}"
                ep = _active("RETEST_12" if i % 2 == 1 else "OTHER", 0.9, ts - 60, risk_usd=5.0)
                if i % 3 == 0:
                    # Close oldest active trade
                    old_id = next(iter(active_map))
                    old_ep = active_map.pop(old_id)
                    results_list.append(_closed(old_id, old_ep, ts - 10, r=1.0 if i % 2 == 0 else -0.5))
                active_map[eid] = ep
                _commit_mem(repo, ts, active_map, results_list)

                if i == 6:
                    # Inject crash; operational runner holds. Explicit synthetic recovery is separately verified.
                    cur = read_verified_state(state_dir, checkpoint=cp)
                    dummy = advance(cur, "f" * 40, ts + 1, {"active": {}, "results": []})
                    with self.assertRaises(RuntimeError):
                        write_fixture(dummy, state_dir, simulate_crash_after=MODEL_FILE_NAMES["HELIUM-1"], checkpoint=cp)
                    with self.assertRaises(IntegrityError):run_cycle(repo,state_dir,fetch=False,checkpoint=cp)
                    recover_fixture(state_dir,checkpoint=cp)

                res = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
                self.assertEqual(res["status"], "ADVANCED")
                self.assertEqual(res["cycles"], i)
                # Ensure no private trade keys leak into default run_cycle return
                self.assertNotIn("summary", res)

            # Final lock check & prefix invariance: restarting again stays UP_TO_DATE
            r_final = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp, include_private_summary=True)
            self.assertEqual(r_final["status"], "UP_TO_DATE")
            self.assertEqual(r_final["cycles"], 12)
            self.assertEqual(r_final["summary"]["models"]["HELIUM-2"]["closed"], 4)


if __name__ == "__main__":
    unittest.main()
