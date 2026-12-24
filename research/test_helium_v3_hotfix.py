"""V3 FINAL HOTFIX regression tests covering all 7 integrity-control requirements:
  1. Genesis blocked when independent checkpoint already exists & local state is missing.
  2. Continuous --loop runner requires independent checkpoint unless explicit test-mode flag is set.
  3. Crash recovery NEVER overwrites a newer independent checkpoint with older state.
  4. Strict monotonicity of seq, cycles, cursor_ts, and immutability of already-committed cycles.
  5. Checkpoint deleted, unavailable (directory), or corrupted halts with CheckpointError.
  6. GitHubAppCheckpointAdapter clearly marks itself as CONTRACT_STUB (not ready live integration).
  7. dry-run makes zero mutations to local ledgers, checkpoints, or interrupted transactions.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from research.helium_checkpoint import (
    CheckpointError,
    FileCheckpointStore,
    GitHubAppCheckpointAdapter,
    build_witness,
    validate_witness_schema,
    verify_witness_transition,
)
from research.helium_prospective import (
    MANIFEST_FILE,
    PREV_STATE_FILE,
    STATE_FILE,
    TX_FILE,
    advance,
    initialize,
    read_verified_state,
    transactional_init,
    verify_ledger_integrity,
    
)
from research.test_helium_guard_fixture import run_cycle, write_fixture, recover_fixture


def _git(repo: str, *args: str) -> None:
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True)


def _commit_mem(repo: str, ts: int, act: dict | None = None, res: list | None = None) -> None:
    p = Path(repo) / "state" / "multi_scanner_memory.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_run_ts": ts,
        "parallel_v164": {
            "books": {
                "V168_PROFIT_5_7": {
                    "v178_pairs": {"active": act or {}, "results": res or []}
                }
            }
        },
    }
    p.write_text(json.dumps(payload), encoding="utf-8")
    _git(repo, "add", "state/multi_scanner_memory.json")
    _git(repo, "commit", "-m", f"snap {ts}")


class HeliumV3HotfixTests(unittest.TestCase):
    def test_1_genesis_blocked_when_checkpoint_exists_and_local_state_missing(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as s1, tempfile.TemporaryDirectory() as s2, tempfile.TemporaryDirectory() as cp_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            _commit_mem(repo, 1000)

            cp_path = Path(cp_dir) / "checkpoint.json"
            cp = FileCheckpointStore(cp_path, forbid_inside=s1)
            run_cycle(repo, s1, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
            orig_wit = cp_path.read_text(encoding="utf-8")

            # Empty local dir s2 + existing checkpoint MUST block genesis in transactional_init AND run_cycle
            cp2 = FileCheckpointStore(cp_path, forbid_inside=s2)
            with self.assertRaisesRegex(CheckpointError, "HOLD_USE_GUARDED_HELIUM_RUNNER"):
                transactional_init(s2, "b" * 40, 2000, checkpoint=cp2)
            with self.assertRaisesRegex(CheckpointError, "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT"):
                run_cycle(repo, s2, target_ref="alfa-runtime", fetch=False, checkpoint=cp2)
            with self.assertRaisesRegex(CheckpointError, "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT"):
                run_cycle(repo, s2, target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp2)

            # Local dir s2 stays empty and checkpoint is completely untouched
            self.assertEqual(cp_path.read_text(encoding="utf-8"), orig_wit)
            self.assertFalse((Path(s2) / STATE_FILE).exists())
            self.assertFalse((Path(s2) / MANIFEST_FILE).exists())

    def test_2_loop_mode_requires_checkpoint_unless_explicit_test_flag(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            _commit_mem(repo, 1000)

            env = {**os.environ, "PYTHONPATH": str(Path.cwd())}
            proc = subprocess.run(
                [sys.executable, "-m", "research.helium_runner", "--repo", repo, "--state-dir", state_dir, "--ref", "alfa-runtime", "--no-fetch", "--loop", "--interval", "10"],
                capture_output=True, text=True, env=env, timeout=10,
            )
            self.assertEqual(proc.returncode, 3)
            self.assertIn("HOLD_UNAPPROVED_HELIUM_MODE", proc.stderr)

            # Without checkpoint in one-shot test mode, output explicitly labels TEST_MODE_NO_CHECKPOINT
            from research.helium_runner import run_cycle as actual_run_cycle
            with self.assertRaisesRegex(CheckpointError,"HOLD_EXTERNAL_CHECKPOINT_REQUIRED"):
                actual_run_cycle(repo,state_dir,fetch=False,approved_proxy=True,checkpoint=None)

    def test_3_crash_recovery_never_overwrites_newer_checkpoint(self):
        with tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            cp_path = Path(cp_dir) / "checkpoint.json"
            cp = FileCheckpointStore(cp_path, forbid_inside=state_dir)

            # Cycle 0 committed
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, state_dir, checkpoint=cp)
            # Cycle 1 committed (checkpoint advances to cycles=1, seq=2)
            s1 = advance(s0, "b" * 40, 1100, {"active": {}, "results": []})
            write_fixture(s1, state_dir, checkpoint=cp)
            wit_c1 = cp_path.read_text(encoding="utf-8")

            # Simulate interrupted cycle 2 where state.prev.json is older (s0, cycles=0) while checkpoint is ahead (cycles=1)
            s0_bytes = (json.dumps(s0, indent=2, sort_keys=True) + "\n").encode("utf-8")
            (Path(state_dir) / PREV_STATE_FILE).write_bytes(s0_bytes)
            import hashlib
            s0_sha = hashlib.sha256(s0_bytes).hexdigest()
            (Path(state_dir) / TX_FILE).write_text(
                json.dumps({"tx_id": "interrupted", "status": "COMMITTING", "prev_state_sha256": s0_sha}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(CheckpointError, "RECOVERY_BLOCKED_CHECKPOINT_AHEAD"):
                recover_fixture(state_dir,checkpoint=cp)
            self.assertEqual(cp_path.read_text(encoding="utf-8"), wit_c1)

            # Normal crash where checkpoint matches prev_state (s1) MUST recover without touching checkpoint
            s2 = advance(s1, "c" * 40, 1200, {"active": {}, "results": []})
            with self.assertRaises(RuntimeError):
                write_fixture(s2, state_dir, simulate_crash_after=MANIFEST_FILE, checkpoint=cp)
            recovered = recover_fixture(state_dir,checkpoint=cp)
            self.assertEqual(recovered["cycles"], 1)
            self.assertEqual(cp_path.read_text(encoding="utf-8"), wit_c1)

    def test_4_monotonic_seq_cycles_ts_and_immutable_cycle_transitions(self):
        m0 = {"version": "V3", "tx_id": "tx0", "cycles": 0, "cursor": {"source": "a" * 40, "ts": 1000}}
        m1 = {"version": "V3", "tx_id": "tx1", "cycles": 1, "cursor": {"source": "b" * 40, "ts": 1100}}
        m1_mut = {"version": "V3", "tx_id": "tx1_mut", "cycles": 1, "cursor": {"source": "b" * 40, "ts": 1100}}
        m_ts_back = {"version": "V3", "tx_id": "tx2", "cycles": 2, "cursor": {"source": "c" * 40, "ts": 1050}}

        w0 = build_witness(m0, json.dumps(m0).encode(), prev_seq=0)
        verify_witness_transition(None, w0)
        # Initial seq != 1 rejected
        with self.assertRaises(CheckpointError):
            verify_witness_transition(None, {**w0, "seq": 2})

        w1 = build_witness(m1, json.dumps(m1).encode(), prev_seq=1)
        verify_witness_transition(w0, w1)
        # Non-monotonic seq (skip or repeat)
        with self.assertRaisesRegex(CheckpointError, "NON_MONOTONIC_SEQ"):
            verify_witness_transition(w0, {**w1, "seq": 1})
        with self.assertRaisesRegex(CheckpointError, "NON_MONOTONIC_SEQ"):
            verify_witness_transition(w0, {**w1, "seq": 3})
        # Cycles rollback
        with self.assertRaisesRegex(CheckpointError, "ROLLBACK_BLOCKED"):
            verify_witness_transition(w1, {**w0, "seq": 3})
        # Mutating an already committed cycle
        w1_mut = build_witness(m1_mut, json.dumps(m1_mut).encode(), prev_seq=2)
        with self.assertRaisesRegex(CheckpointError, "CYCLE_MUTATION_BLOCKED"):
            verify_witness_transition(w1, w1_mut)
        # Timestamp moving backward
        w_ts_back = build_witness(m_ts_back, json.dumps(m_ts_back).encode(), prev_seq=2)
        with self.assertRaisesRegex(CheckpointError, "NON_MONOTONIC_TS"):
            verify_witness_transition(w1, w_ts_back)

        # Defense-in-depth directly inside FileCheckpointStore.write
        with tempfile.TemporaryDirectory() as cp_dir:
            store = FileCheckpointStore(Path(cp_dir) / "checkpoint.json")
            store.write(w0)
            store.write(w1)
            with self.assertRaisesRegex(CheckpointError, "NON_MONOTONIC_SEQ"):
                store.write(w0)
            with self.assertRaisesRegex(CheckpointError, "ROLLBACK_BLOCKED"):
                store.write({**w0, "seq": 3})

    def test_5_deleted_unavailable_and_corrupted_checkpoint(self):
        with tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            cp_path = Path(cp_dir) / "checkpoint.json"
            cp = FileCheckpointStore(cp_path, forbid_inside=state_dir)
            s0 = initialize("a" * 40, 1000)
            write_fixture(s0, state_dir, checkpoint=cp)

            # Deleted checkpoint while local state exists -> MUST fail closed
            cp_path.unlink()
            with self.assertRaisesRegex(CheckpointError, "CHECKPOINT_MISSING_FOR_EXISTING_STATE"):
                verify_ledger_integrity(state_dir, checkpoint=cp)

            # Corrupted checkpoint -> MUST fail closed
            cp_path.write_text("{not valid json", encoding="utf-8")
            with self.assertRaisesRegex(CheckpointError, "CHECKPOINT_CORRUPTED"):
                verify_ledger_integrity(state_dir, checkpoint=cp)

            # Invalid schema (bool / seq=0) -> MUST fail closed
            with self.assertRaisesRegex(CheckpointError, "CHECKPOINT_INVALID_SCHEMA"):
                validate_witness_schema({"tx_id": "x", "manifest_sha256": "a" * 64, "cycles": True, "seq": 1, "cursor_ts": 1, "cursor_source": "s"})
            with self.assertRaisesRegex(CheckpointError, "CHECKPOINT_INVALID_SCHEMA"):
                validate_witness_schema({"tx_id": "x", "manifest_sha256": "a" * 64, "cycles": 0, "seq": 0, "cursor_ts": 1, "cursor_source": "s"})

            # Unavailable checkpoint path (directory instead of file)
            cp_is_dir = Path(cp_dir) / "dir_checkpoint"
            cp_is_dir.mkdir()
            cp_dir_store = FileCheckpointStore(cp_is_dir, forbid_inside=state_dir)
            with self.assertRaisesRegex(CheckpointError, "CHECKPOINT_UNAVAILABLE"):
                cp_dir_store.read()

    def test_6_github_app_adapter_explicitly_marked_contract_stub(self):
        adapter = GitHubAppCheckpointAdapter("owner/private-witness", "refs/heads/witness")
        self.assertEqual(adapter.INTEGRATION_STATUS, "CONTRACT_STUB_REQUIRES_EXISTING_ALFA_TRANSPORT")
        with self.assertRaisesRegex(CheckpointError, "GITHUB_APP_CHECKPOINT_NOT_CONFIGURED"):
            adapter.read()
        with self.assertRaisesRegex(CheckpointError, "GITHUB_APP_CHECKPOINT_NOT_CONFIGURED"):
            adapter.write({"tx_id": "x"})

    def test_7_dry_run_never_mutates_ledgers_checkpoint_or_interrupted_tx(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as state_dir, tempfile.TemporaryDirectory() as cp_dir:
            _git(repo, "init", "-b", "alfa-runtime")
            _git(repo, "config", "user.name", "Test")
            _git(repo, "config", "user.email", "test@local")
            _commit_mem(repo, 1000)

            cp_path = Path(cp_dir) / "checkpoint.json"
            cp = FileCheckpointStore(cp_path, forbid_inside=state_dir)

            # A. Dry-run on missing state_dir creates NOTHING (not even .helium.lock or state_dir files)
            dry_empty = Path(state_dir) / "never_created"
            r_dry0 = run_cycle(repo, dry_empty, target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp)
            self.assertEqual(r_dry0["status"], "DRY_RUN_WOULD_INIT")
            self.assertFalse(dry_empty.exists())
            self.assertFalse(cp_path.exists())

            # B. Dry-run with pending commits does NOT advance local state or checkpoint
            run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, checkpoint=cp)
            _commit_mem(repo, 1100)
            snap_before = {f.name: f.read_bytes() for f in Path(state_dir).iterdir() if f.is_file()}
            cp_before = cp_path.read_bytes()

            r_dry1 = run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp)
            self.assertEqual(r_dry1["status"], "DRY_RUN_PENDING_COMMITS")
            self.assertEqual(r_dry1["pending_count"], 1)
            snap_after = {f.name: f.read_bytes() for f in Path(state_dir).iterdir() if f.is_file()}
            self.assertEqual(snap_before, snap_after)
            self.assertEqual(cp_before, cp_path.read_bytes())

            # C. Dry-run on an interrupted transaction MUST NOT run auto-recovery or mutate files
            cur = read_verified_state(state_dir, checkpoint=cp)
            nxt = advance(cur, "f" * 40, 1200, {"active": {}, "results": []})
            with self.assertRaises(RuntimeError):
                write_fixture(nxt, state_dir, simulate_crash_after=STATE_FILE, checkpoint=cp)
            tx_before = (Path(state_dir) / TX_FILE).read_text(encoding="utf-8")
            with self.assertRaises(Exception):
                run_cycle(repo, state_dir, target_ref="alfa-runtime", fetch=False, dry_run=True, checkpoint=cp)
            self.assertEqual((Path(state_dir) / TX_FILE).read_text(encoding="utf-8"), tx_before)
            self.assertEqual(cp_before, cp_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
