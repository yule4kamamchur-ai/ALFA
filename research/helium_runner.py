"""ALFA HELIUM V3 FINAL — read-only 120-second private runner.

Guarantees:
  - Holds exclusive OS ``fcntl.flock`` across the ENTIRE READ -> VALIDATE -> ADVANCE -> COMMIT cycle.
  - Supports automatic crash recovery and optional independent ``FileCheckpointStore`` verification.
  - Prints ONLY non-sensitive operational status to stdout/stderr by default (zero balances, PnL,
    positions, symbols, or private trade logs). Use ``--print-private-summary`` only in private TTY.
  - Pure Python 3.11+ standard library; zero paid services; read-only to ``alfa-runtime``.
"""
from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from .helium_checkpoint import CheckpointError, CheckpointStore, FileCheckpointStore
from .helium_prospective import (
    IntegrityError,
    MANIFEST_FILE,
    STATE_FILE,
    _extract_pairs,
    _write_unlocked,
    advance,
    initialize,
    ledger_lock,
    read_verified_state,
    safe_status,
    summary,
)

DEFAULT_INTERVAL_SEC = 120
DEFAULT_REMOTE_REF = "origin/alfa-runtime"
DEFAULT_MEMORY_PATH = "state/multi_scanner_memory.json"

_STOP = False


def _handle_stop(signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True


def _run_git(repo_dir: str, args: Sequence[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", repo_dir, *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def is_git_ancestor(repo_dir: str, older_sha: str, newer_sha: str) -> bool:
    proc = subprocess.run(
        ["git", "-C", repo_dir, "merge-base", "--is-ancestor", older_sha, newer_sha],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def read_memory_at_commit(repo_dir: str, commit_sha: str, memory_path: str = DEFAULT_MEMORY_PATH) -> dict[str, Any]:
    raw = _run_git(repo_dir, ["show", f"{commit_sha}:{memory_path}"])
    return json.loads(raw)


def list_new_commits(repo_dir: str, last_sha: str, target_ref: str) -> list[str]:
    if not is_git_ancestor(repo_dir, last_sha, target_ref):
        raise IntegrityError(
            f"Git rollback or divergence detected: {last_sha} is not an ancestor of {target_ref}"
        )
    out = _run_git(repo_dir, ["rev-list", "--reverse", f"{last_sha}..{target_ref}"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def run_cycle(
    repo_dir: str,
    state_dir: str | Path,
    *,
    target_ref: str = DEFAULT_REMOTE_REF,
    memory_path: str = DEFAULT_MEMORY_PATH,
    fetch: bool = True,
    dry_run: bool = False,
    checkpoint: CheckpointStore | None = None,
    include_private_summary: bool = False,
) -> dict[str, Any]:
    """Execute one whole-cycle-locked, read-only, sequential, privacy-safe sync cycle."""
    target = Path(state_dir)
    if fetch:
        remote = target_ref.split("/", 1)[0] if "/" in target_ref else "origin"
        branch = target_ref.split("/", 1)[1] if "/" in target_ref else target_ref
        _run_git(repo_dir, ["fetch", "--no-tags", remote, branch])

    head_sha = _run_git(repo_dir, ["rev-parse", target_ref])

    local_exists = (target / STATE_FILE).exists() or (target / MANIFEST_FILE).exists()
    if dry_run and not local_exists:
        if checkpoint is not None and checkpoint.read() is not None:
            raise CheckpointError(
                "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT: external checkpoint exists while local state is missing"
            )
        out = {"status": "DRY_RUN_WOULD_INIT", "integrity": "OK"}
        if checkpoint is None:
            out["checkpoint_mode"] = "TEST_MODE_NO_CHECKPOINT"
        return out

    with ledger_lock(target):
        if not (target / STATE_FILE).exists() and not (target / MANIFEST_FILE).exists():
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError(
                    "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT: external checkpoint exists while local state is missing"
                )
            mem = read_memory_at_commit(repo_dir, head_sha, memory_path)
            ts = int(mem["last_run_ts"])
            state = initialize(head_sha, ts)
            _write_unlocked(state, target, checkpoint=checkpoint)
            out = safe_status(state, "INITIALIZED", processed_commits=0)
            if checkpoint is None:
                out["checkpoint_mode"] = "TEST_MODE_NO_CHECKPOINT"
            if include_private_summary:
                out["summary"] = summary(state)
            return out

        state = read_verified_state(target, auto_recover=not dry_run, checkpoint=checkpoint)
        last_sha = state["cursor"]["source"]
        new_commits = list_new_commits(repo_dir, last_sha, head_sha)

        if not new_commits:
            out = safe_status(state, "UP_TO_DATE", processed_commits=0)
            if include_private_summary:
                out["summary"] = summary(state)
            return out

        if dry_run:
            return {
                "status": "DRY_RUN_PENDING_COMMITS",
                "pending_count": len(new_commits),
                "integrity": "OK",
            }

        processed = 0
        for sha in new_commits:
            mem = read_memory_at_commit(repo_dir, sha, memory_path)
            ts = int(mem["last_run_ts"])
            pairs = _extract_pairs(mem)
            state = advance(
                state,
                sha,
                ts,
                pairs,
                ancestry_checker=lambda old, new: is_git_ancestor(repo_dir, old, new),
            )
            _write_unlocked(state, target, checkpoint=checkpoint)
            processed += 1

        out = safe_status(state, "ADVANCED", processed_commits=processed)
        if include_private_summary:
            out["summary"] = summary(state)
        return out


def _load_config(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _get_arg(args: Sequence[str], flag: str) -> str | None:
    if flag not in args:
        return None
    idx = args.index(flag)
    if idx + 1 >= len(args):
        raise ValueError(f"Missing value for {flag}")
    return args[idx + 1]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cfg_path = _get_arg(args, "--config")
    cfg = _load_config(cfg_path) if cfg_path else {}

    repo_dir = _get_arg(args, "--repo") or cfg.get("repo_dir")
    state_dir = _get_arg(args, "--state-dir") or cfg.get("state_dir")
    checkpoint_path = _get_arg(args, "--checkpoint-file") or cfg.get("checkpoint_file")
    target_ref = _get_arg(args, "--ref") or cfg.get("target_ref", DEFAULT_REMOTE_REF)
    memory_path = _get_arg(args, "--memory-path") or cfg.get("memory_path", DEFAULT_MEMORY_PATH)
    interval = int(_get_arg(args, "--interval") or cfg.get("interval_sec", DEFAULT_INTERVAL_SEC))
    fetch = bool(cfg.get("fetch", True)) and ("--no-fetch" not in args)
    dry_run = "--dry-run" in args
    loop_mode = "--loop" in args
    show_private = "--print-private-summary" in args
    allow_no_cp_test = "--allow-no-checkpoint-test-mode" in args

    if not repo_dir or not state_dir:
        sys.stderr.write("Error: --repo and --state-dir (or --config) are required\n")
        return 2
    if interval < 10:
        sys.stderr.write("Error: --interval must be >= 10 seconds\n")
        return 2

    if loop_mode and not checkpoint_path and not allow_no_cp_test:
        sys.stderr.write(
            "Error: --checkpoint-file (or checkpoint_file in config) is REQUIRED in continuous --loop mode "
            "(use --allow-no-checkpoint-test-mode ONLY for isolated testing)\n"
        )
        return 2

    checkpoint = (
        FileCheckpointStore(checkpoint_path, forbid_inside=state_dir)
        if checkpoint_path
        else None
    )

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    if not loop_mode:
        try:
            result = run_cycle(
                repo_dir,
                state_dir,
                target_ref=target_ref,
                memory_path=memory_path,
                fetch=fetch,
                dry_run=dry_run,
                checkpoint=checkpoint,
                include_private_summary=show_private,
            )
            json.dump(result, sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write(f"INTEGRITY_HALT: {exc}\n")
            return 3

    while not _STOP:
        try:
            result = run_cycle(
                repo_dir,
                state_dir,
                target_ref=target_ref,
                memory_path=memory_path,
                fetch=fetch,
                dry_run=dry_run,
                checkpoint=checkpoint,
                include_private_summary=show_private,
            )
            json.dump(result, sys.stdout)
            sys.stdout.write("\n")
            sys.stdout.flush()
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write(f"INTEGRITY_HALT: {exc}\n")
            sys.stderr.flush()
            return 3
        except Exception as exc:
            sys.stderr.write(f"CYCLE_ERROR: {type(exc).__name__}\n")
            sys.stderr.flush()
        for _ in range(interval):
            if _STOP:
                break
            time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
