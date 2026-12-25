"""Comprehensive tests for TARGET10 Adaptive V3 FINAL HOTFIX:
per-model config bounds, exact CONTROL sizing (no 4.5 fallback), causal E5 batch ranking,
2 unprotected slots with cost-adjusted BE, chronological open/protect/cancel/close events,
observed vs unconfirmed cost tracking, crash between local COMMITTED and checkpoint,
strict read-only dry-run on existing state, multiprocess lock, 10 consecutive cycles,
privacy by default & 0600 perms."""
from __future__ import annotations

import copy
import json
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from research.target10_v3_runner import run_cycle as _production_run_cycle, DEFAULT_REF
from research.target10_proxy_policy import protected_config
from unittest.mock import patch
from research.target10_v3_shadow import (
    LOCK_FILE,
    MODE_LABEL,
    MODELS,
    STATE_FILE,
    CheckpointError,
    ExternalCheckpoint,
    advance,
    classify_tp_unified,
    initialize,
    load_model_config,
    private_summary,
    read_verified_state,
    _reconcile_checkpoint,
    _recover_if_interrupted,
    _write_unlocked,
    ledger_lock,
    safe_status,
)



def write_fixture(state,state_dir,*,simulate_crash_after=None,checkpoint=None):
    with ledger_lock(state_dir):
        _write_unlocked(state,Path(state_dir),simulate_crash_after=simulate_crash_after,checkpoint=checkpoint)

def recover_fixture(state_dir,*,checkpoint=None):
    with ledger_lock(state_dir):
        _recover_if_interrupted(Path(state_dir),checkpoint=checkpoint)
    return read_verified_state(state_dir,checkpoint=checkpoint)

def run_cycle(repo, state_dir, **kwargs):
    # Synthetic runner integration fixture, never a provider assertion.
    _git(repo,"update-ref","refs/remotes/origin/alfa-runtime","HEAD")
    kwargs.update(target_ref=DEFAULT_REF,approved_proxy=True)
    with patch.dict(os.environ,{"ALFA_APPROVED_SOURCE_BUILD":"a"*40}),patch("research.target10_v3_runner._verified_native_terminal",return_value=True):
        return _production_run_cycle(repo,state_dir,**kwargs)

def _git(repo: str, *args: str) -> None:
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)


def _commit_mem(repo: str, ts: int, act: dict, res: list) -> None:
    p = Path(repo) / "state" / "multi_scanner_memory.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"last_run_ts": ts, "parallel_v164": {"books": {"V168_PROFIT_5_7": {"v178_pairs": {"active": act, "results": res}}}}}
    p.write_text(json.dumps(payload), encoding="utf-8")
    _git(repo, "add", "state/multi_scanner_memory.json")
    _git(repo, "commit", "-m", f"snap {ts}")


def _ep(
    route: str,
    ts: int,
    *,
    symbol: str = "SOL_USDT",
    side: int = -1,
    entry: float = 100.0,
    stop: float = 101.2,
    tp: float = 95.8,
    move_atr: float = 1.0,
    risk_usd: float | None = 5.0,
    notional_usd: float | None = 200.0,
    margin_usd: float | None = 40.0,
    leverage: float | None = 5.0,
    rt_cost_bps: float | None = None,
    phase: str = "OPEN",
) -> dict:
    arm_a: dict = {"phase": phase, "entry": entry, "initial_stop": stop, "tp": tp}
    if rt_cost_bps is not None:
        arm_a["round_trip_cost_bps"] = rt_cost_bps
    out: dict = {
        "symbol": symbol,
        "side": side,
        "route": route,
        "placed_ts": ts,
        "context": {"local_move_atr": move_atr},
        "arms": {"A": arm_a},
    }
    if risk_usd is not None:
        out["risk_usd"] = risk_usd
    if notional_usd is not None:
        out["notional_usd"] = notional_usd
    if margin_usd is not None:
        out["margin_usd"] = margin_usd
    if leverage is not None:
        out["leverage"] = leverage
    return out


def _closed(eid: str, ep: dict, end_ts: int, *, net_r: float = 0.85, reason: str = "PROFIT_LOCK_STOP", quality: str = "OBSERVED_M1") -> dict:
    return {
        **ep,
        "identity": eid,
        "end_ts": end_ts,
        "arms": {
            "A": {
                "status": "closed",
                "quality": quality,
                "net_r": net_r,
                "reason": reason,
                "end_ts": end_ts,
                "peak_r": max(0.0, net_r + 0.2),
                "trough_r": -0.3,
            }
        },
    }


def _mp_worker(repo: str, state_dir: str, cp_path: str, q: multiprocessing.Queue) -> None:
    try:
        cp = ExternalCheckpoint(cp_path, forbid_inside=state_dir)
        r = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
        q.put(("OK", r["status"], r["cycles"]))
    except Exception as exc:
        q.put(("ERR", type(exc).__name__, str(exc)))


class Target10V3Tests(unittest.TestCase):
    def test_unified_tp_classification_distinguishes_exact_vs_proxy(self):
        c1 = classify_tp_unified("PROFIT_LOCK_STOP", 1.9858, 1.9773)
        self.assertFalse(c1["exact_take_profit_exit"])
        self.assertTrue(c1["near_full_tp_net_rr_proxy"])
        c2 = classify_tp_unified("TAKE_PROFIT", 2.05, 1.98)
        self.assertTrue(c2["exact_take_profit_exit"])
        self.assertTrue(c2["near_full_tp_net_rr_proxy"])

    def test_mode_label_preserved(self):
        s = initialize("a" * 40, 1_800_000_000)
        self.assertEqual(s["mode"], MODE_LABEL)
        self.assertEqual(safe_status(s, "OK")["mode"], MODE_LABEL)
        self.assertEqual(private_summary(s)["mode"], MODE_LABEL)

    def test_control_exact_source_params_and_never_fabricates_4_5(self):
        s = initialize("a" * 40, 1_800_000_000)
        e_valid = _ep("MEMORY_RETEST", 1_800_000_100, risk_usd=3.2, notional_usd=160.0, margin_usd=32.0, leverage=5.0)
        e_missing = _ep("MEMORY_RETEST", 1_800_000_200, risk_usd=None, notional_usd=None, margin_usd=None, leverage=None)
        s1 = advance(s, "b" * 40, 1_800_000_500, {"active": {"ev": e_valid, "em": e_missing}, "results": []})
        ctrl = s1["accounts"]["A_CONTROL"]
        pos = ctrl["open_positions"]["ev"]
        self.assertAlmostEqual(pos["planned_loss"], 3.2)
        self.assertAlmostEqual(pos["notional"], 160.0)
        self.assertAlmostEqual(pos["margin"], 32.0)
        self.assertAlmostEqual(pos["leverage"], 5.0)
        self.assertNotIn("em", ctrl["open_positions"])
        self.assertEqual(ctrl["rejection_reasons"].get("UNKNOWN_CONTROL_PARAMS"), 1)
        self.assertEqual(len(ctrl["unknown_events"]), 1)
        self.assertEqual(ctrl["unknown_events"][0]["code"], "UNKNOWN_CONTROL_PARAMS")

    def test_per_model_config_bounds_no_hardcoded_global_caps(self):
        cfg = copy.deepcopy(load_model_config())
        cfg["models"]["B_TARGET10"]["max_margin_usd"] = 25.0
        cfg["models"]["B_TARGET10"]["max_leverage"] = 3.0
        cfg["models"]["B_TARGET10"]["min_net_tp_usd"] = 0.0
        cfg["models"]["B_TARGET10"]["min_net_rr"] = 0.0
        s = initialize("a" * 40, 1_800_000_000, model_config=cfg)
        e1 = _ep("MEMORY_RETEST", 1_800_000_100, entry=100.0, stop=101.2, tp=95.0)
        s1 = advance(s, "b" * 40, 1_800_000_500, {"active": {"e1": e1}, "results": []}, model_config=cfg)
        pos = s1["accounts"]["B_TARGET10"]["open_positions"]["e1"]
        self.assertLessEqual(pos["margin"], 25.0 + 1e-6)
        self.assertLessEqual(pos["leverage"], 3.0 + 1e-6)

    def test_e5_causal_batch_ranking_without_lookahead(self):
        s = initialize("a" * 40, 1_800_000_000)
        # Same exact placed_ts: a_low has worse net_rr than z_high -> E5 MUST pick z_high (NOT first key a_low)
        e_low = _ep("MEMORY_RETEST", 1_800_000_100, symbol="SOL_USDT", entry=100.0, stop=101.2, tp=97.0)
        e_high = _ep("SMC_FVG", 1_800_000_100, symbol="APT_USDT", entry=100.0, stop=101.2, tp=94.0)
        # Later placed_ts in SAME 30m bucket with even better TP -> E5 MUST NOT look ahead to pick it
        e_future = _ep("SMC_FVG", 1_800_000_200, symbol="BTC_USDT", entry=100.0, stop=101.2, tp=88.0)
        s1 = advance(s, "b" * 40, 1_800_000_500, {"active": {"a_low": e_low, "z_high": e_high, "f_future": e_future}, "results": []})
        e5 = s1["accounts"]["E5_BEST_ASSET_30M_BUCKET"]
        self.assertEqual(list(e5["open_positions"].keys()), ["z_high"])
        self.assertEqual(e5["open_positions"]["z_high"]["selection_mode"], "CAUSAL_RANKED_BATCH")
        self.assertEqual(e5["open_positions"]["z_high"]["batch_size"], 2)
        self.assertEqual(e5["rejection_reasons"].get("NOT_BEST_IN_CAUSAL_BATCH"), 1)
        self.assertEqual(e5["rejection_reasons"].get("BUCKET_ALREADY_SELECTED"), 1)
        # C_TARGET10_REALIZED_EV has < 10 baseline closures -> MUST reject EV_UNKNOWN_REJECTED
        self.assertEqual(s1["accounts"]["C_TARGET10_REALIZED_EV"]["rejection_reasons"].get("TARGET10_OR_RR_GATE"), 1)
        self.assertEqual(s1["accounts"]["C_TARGET10_REALIZED_EV"]["rejection_reasons"].get("EV_UNKNOWN_REJECTED"), 2)

    def test_two_unprotected_slots_and_cost_adjusted_protection(self):
        s = initialize("a" * 40, 1_800_000_000)
        e1 = _ep("MEMORY_RETEST", 1_800_000_100, symbol="SOL_USDT", risk_usd=2.0, notional_usd=100.0, margin_usd=20.0, leverage=5.0, rt_cost_bps=10.0)
        e2 = _ep("MEMORY_RETEST", 1_800_000_110, symbol="APT_USDT", risk_usd=2.0, notional_usd=100.0, margin_usd=20.0, leverage=5.0, rt_cost_bps=10.0)
        e3 = _ep("MEMORY_RETEST", 1_800_000_200, symbol="XRP_USDT", risk_usd=2.0, notional_usd=100.0, margin_usd=20.0, leverage=5.0, rt_cost_bps=10.0)
        # Without protection, 3rd entry is rejected (SLOTS_FULL)
        s_blocked = advance(s, "b" * 40, 1_800_000_300, {"active": {"e1": e1, "e2": e2, "e3": e3}, "results": []})
        self.assertEqual(s_blocked["accounts"]["A_CONTROL"]["rejection_reasons"].get("SLOTS_FULL"), 1)

        # With confirmed cost-adjusted profitable BE on e1 at ts=150, e3 IS admitted while e1 keeps reserved margin!
        s_open = advance(s, "b" * 40, 1_800_000_120, {"active": {"e1": e1, "e2": e2}, "results": []})
        prot_upd = [{"identity": "e1", "protected_ts": 1_800_000_150, "protected_profit_lock": True, "protection_net_r": 0.25}]
        s_prot = advance(s_open, "c" * 40, 1_800_000_300, {"active": {"e3": e3}, "protection_updates": prot_upd, "results": []})
        ctrl = s_prot["accounts"]["A_CONTROL"]
        self.assertIn("e3", ctrl["open_positions"])
        self.assertTrue(ctrl["open_positions"]["e1"]["protected"])
        # Margin of all 3 positions is still reserved (20 * 3 = 60)
        self.assertAlmostEqual(sum(p["margin"] for p in ctrl["open_positions"].values()), 60.0)

        # Unconfirmed protection (missing net_r) must NOT release slot
        s_open2 = advance(s, "b" * 40, 1_800_000_120, {"active": {"e1": e1, "e2": e2}, "results": []})
        bad_upd = [{"identity": "e1", "protected_ts": 1_800_000_150, "protected_profit_lock": True}]
        s_bad = advance(s_open2, "c" * 40, 1_800_000_300, {"active": {"e3": e3}, "protection_updates": bad_upd, "results": []})
        self.assertFalse(s_bad["accounts"]["A_CONTROL"]["open_positions"]["e1"]["protected"])
        self.assertEqual(s_bad["accounts"]["A_CONTROL"]["rejection_reasons"].get("SLOTS_FULL"), 1)
        self.assertEqual(len(s_bad["accounts"]["A_CONTROL"]["unknown_events"]), 1)

    def test_chronological_cancel_unverified_close_and_cost_labels(self):
        s = initialize("a" * 40, 1_800_000_000)
        e_obs = _ep("MEMORY_RETEST", 1_800_000_100, rt_cost_bps=8.0, phase="PENDING_LIMIT")
        e_est = _ep("MEMORY_RETEST", 1_800_000_110, rt_cost_bps=None)
        s1 = advance(s, "b" * 40, 1_800_000_200, {"active": {"e_obs": e_obs, "e_est": e_est}, "results": []})
        ctrl = s1["accounts"]["A_CONTROL"]
        self.assertEqual(ctrl["open_positions"]["e_obs"]["cost_source"], "OBSERVED_SOURCE_COST")
        self.assertFalse(ctrl["open_positions"]["e_obs"]["estimated_cost_used"])
        self.assertEqual(ctrl["open_positions"]["e_est"]["cost_source"], "ESTIMATE_UNCONFIRMED")
        self.assertTrue(ctrl["open_positions"]["e_est"]["estimated_cost_used"])

        # Cancel LIMIT e_obs + unverified close on e_est (quality=ESTIMATED -> must log unknown, not invent PnL)
        s2 = advance(
            s1,
            "c" * 40,
            1_800_000_400,
            {
                "active": {},
                "cancelled": [{"identity": "e_obs", "end_ts": 1_800_000_250, "reason": "LIMIT_EXPIRED"}],
                "results": [_closed("e_est", e_est, 1_800_000_350, quality="ESTIMATED")],
            },
        )
        ctrl2 = s2["accounts"]["A_CONTROL"]
        self.assertNotIn("e_obs", ctrl2["open_positions"])
        self.assertEqual(len(ctrl2["cancelled_orders"]), 1)
        self.assertEqual(len(ctrl2["trades"]), 0)
        self.assertTrue(any(u["code"] == "UNVERIFIED_CLOSE_OUTCOME" for u in ctrl2["unknown_events"]))

    def test_crash_between_committed_and_checkpoint_blocks_and_reconciles(self):
        with tempfile.TemporaryDirectory() as sd, tempfile.TemporaryDirectory() as cpd:
            cp = ExternalCheckpoint(Path(cpd) / "checkpoint.json", forbid_inside=sd)
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, sd, checkpoint=cp)
            s1 = advance(s0, "b" * 40, 1200, {"active": {}, "results": []})
            with self.assertRaises(RuntimeError):
                write_fixture(s1, sd, simulate_crash_after="PRE_CHECKPOINT", checkpoint=cp)
            # Silent read MUST refuse uncheckpointed local advancement
            with self.assertRaisesRegex(CheckpointError, "UNCHECKPOINTED_LOCAL_ADVANCEMENT"):
                read_verified_state(sd, auto_recover=False, checkpoint=cp)
            # Explicit reconcile verifies prev_state against checkpoint witness and advances checkpoint
            rec = _reconcile_checkpoint(sd, cp)
            self.assertEqual(rec["cycles"], 1)
            self.assertEqual(read_verified_state(sd, checkpoint=cp)["cycles"], 1)

    def test_dry_run_existing_state_creates_no_lock_or_chmod(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as sd, tempfile.TemporaryDirectory() as cpd:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            cp = ExternalCheckpoint(Path(cpd) / "checkpoint.json", forbid_inside=sd)
            _commit_mem(repo, 1000, {}, [])
            run_cycle(repo, sd, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
            lp = Path(sd) / LOCK_FILE
            if lp.exists():
                lp.unlink()
            os.chmod(sd, 0o755)
            out = run_cycle(repo, sd, target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp)
            self.assertEqual(out["status"], "DRY_RUN_UP_TO_DATE")
            self.assertFalse(lp.exists())
            self.assertEqual(stat.S_IMODE(Path(sd).stat().st_mode), 0o755)

    def test_multiprocess_contention_and_crash_recovery(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as sd, tempfile.TemporaryDirectory() as cpd:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            cp_path = str(Path(cpd) / "checkpoint.json")
            cp = ExternalCheckpoint(cp_path, forbid_inside=sd)
            _commit_mem(repo, 1000, {}, [])
            run_cycle(repo, sd, target_ref="alfa-runtime", fetch=False, checkpoint=cp)

            e1 = _ep("MEMORY_RETEST", 1100)
            _commit_mem(repo, 1200, {"e1": e1}, [])
            _commit_mem(repo, 1300, {}, [_closed("e1", e1, 1250, net_r=1.0)])

            q: multiprocessing.Queue = multiprocessing.Queue()
            procs = [multiprocessing.Process(target=_mp_worker, args=(repo, sd, cp_path, q)) for _ in range(4)]
            for p in procs:
                p.start()
            for p in procs:
                p.join(timeout=15)
                self.assertEqual(p.exitcode, 0)
            for _ in range(4):
                kind, _st, cyc = q.get(timeout=2)
                self.assertEqual(kind, "OK")
                self.assertEqual(cyc, 2)

            st = read_verified_state(sd, checkpoint=cp)
            self.assertEqual(len(st["accounts"]["A_CONTROL"]["trades"]), 0)  # fixture lacks witnessed economics

            # Simulated crash mid-write -> auto-recovery keeps checkpoint intact & zero lost trades
            cp_before = Path(cp_path).read_text(encoding="utf-8")
            dummy = advance(st, "c" * 40, 1400, {"active": {}, "results": []},model_config=protected_config(load_model_config()))
            with self.assertRaises(RuntimeError):
                write_fixture(dummy, sd, simulate_crash_after=STATE_FILE, checkpoint=cp)
            rec = recover_fixture(sd,checkpoint=cp)
            self.assertEqual(rec["cycles"], 2)
            self.assertEqual(Path(cp_path).read_text(encoding="utf-8"), cp_before)

    def test_ten_cycles_privacy_0600_and_mandatory_loop_checkpoint(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as sd, tempfile.TemporaryDirectory() as cpd:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            cp_path = Path(cpd) / "checkpoint.json"
            cp = ExternalCheckpoint(cp_path, forbid_inside=sd)

            # Loop mode without checkpoint MUST fail with exit code 2
            env = {**os.environ, "PYTHONPATH": str(Path.cwd())}
            p_err = subprocess.run(
                [sys.executable, "-m", "research.target10_v3_runner", "--repo", repo, "--state-dir", sd, "--ref", "alfa-runtime", "--no-fetch", "--loop", "--approved-proxy"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(p_err.returncode, 2)

            # Dry-run creates zero files
            _commit_mem(repo, 1000, {}, [])
            dry = run_cycle(repo, Path(sd) / "empty_dry", target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp)
            self.assertEqual(dry["status"], "DRY_RUN_WOULD_INIT")
            self.assertFalse((Path(sd) / "empty_dry").exists())

            # Initialize + 10 consecutive cycles
            run_cycle(repo, sd, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
            for i in range(1, 11):
                ts = 1000 + i * 120
                ep = _ep("MEMORY_RETEST", ts - 60)
                _commit_mem(repo, ts, {f"ep_{i}": ep}, [_closed(f"ep_{i}", ep, ts - 10, net_r=0.8 if i % 2 == 0 else -1.0)])
                out = run_cycle(repo, sd, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
                self.assertEqual(out["status"], "ADVANCED")
                self.assertEqual(out["evaluation_gate"], "KEEP_OBSERVING")
                # Privacy by default: zero balances, PnL, or symbols leaked
                txt = json.dumps(out)
                for secret in ("SOL_USDT", "balance_usdt", "trades", "open_positions"):
                    self.assertNotIn(secret, txt)

            # Genesis blocked when checkpoint exists & local dir missing
            with tempfile.TemporaryDirectory() as empty_sd:
                with self.assertRaisesRegex(CheckpointError, "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT"):
                    run_cycle(repo, empty_sd, target_ref="alfa-runtime", fetch=False, checkpoint=ExternalCheckpoint(cp_path, forbid_inside=empty_sd))

            self.assertEqual(stat.S_IMODE(Path(sd).stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(cp_path.stat().st_mode), 0o600)
            for f in Path(sd).iterdir():
                self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
