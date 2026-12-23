"""ALFA HELIUM V3 FINAL — read-only 120-second private runner.

Guarantees:
  - Holds exclusive OS ``fcntl.flock`` across the ENTIRE READ -> VALIDATE -> ADVANCE -> COMMIT cycle.
  - Halts interrupted transactions and requires independent ``FileCheckpointStore`` verification.
  - Prints ONLY non-sensitive operational status to stdout/stderr by default (zero balances, PnL,
    positions, symbols, or private trade logs). Use ``--print-private-summary`` only in private TTY.
  - Pure Python 3.11+ standard library; zero paid services; read-only to ``alfa-runtime``.
"""
from __future__ import annotations

import json
import os
import re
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


HELIUM_POLICY = "ALFA_HELIUM_PROSPECTIVE_GUARDED_R1"


def _git_env():
    env={**os.environ,"GIT_NO_REPLACE_OBJECTS":"1","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
    for k in ("GIT_CONFIG_COUNT","GIT_CONFIG_PARAMETERS","GIT_DIR","GIT_WORK_TREE","GIT_OBJECT_DIRECTORY","GIT_ALTERNATE_OBJECT_DIRECTORIES","GIT_REPLACE_REF_BASE"):
        env.pop(k,None)
    return env


def _run_git(repo_dir: str,args: Sequence[str])->str:
    return subprocess.run(["git","-C",repo_dir,*args],env=_git_env(),check=True,capture_output=True,text=True).stdout.strip()


def is_git_ancestor(repo_dir: str,older_sha:str,newer_sha:str)->bool:
    return subprocess.run(["git","-C",repo_dir,"merge-base","--is-ancestor",older_sha,newer_sha],env=_git_env(),capture_output=True).returncode==0


def _source_pin():
    pin=os.getenv("ALFA_APPROVED_SOURCE_BUILD", "")
    if not re.fullmatch(r"[0-9a-f]{40}",pin):raise CheckpointError("HOLD_APPROVED_SOURCE_BUILD_PIN_REQUIRED")
    return pin


def _source_proof(repo_dir,ref,sha,mem):
    # Reuse the independently reviewed TARGET10 source receipt verifier in a combined
    # audited custody deployment. This isolated HELIUM branch cannot synthesize proof.
    try:
        from .target10_v3_runner import _verified_native_terminal
        return _verified_native_terminal(repo_dir,ref,sha,mem)
    except ImportError:return False


def _check_state_pin(state):
    if state.get("integration_policy")!=HELIUM_POLICY or state.get("approved_source_build_sha")!=_source_pin():
        raise CheckpointError("HOLD_UNAPPROVED_HELIUM_STATE")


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
    approved_proxy: bool = False,
) -> dict[str, Any]:
    """Execute one whole-cycle-locked, read-only, sequential, privacy-safe sync cycle."""
    target = Path(state_dir)
    if not dry_run:
        if approved_proxy is not True:raise CheckpointError("HOLD_UNAPPROVED_HELIUM_MODE")
        if not isinstance(checkpoint,FileCheckpointStore) or checkpoint.path==target.resolve() or target.resolve() in checkpoint.path.parents:
            raise CheckpointError("HOLD_EXTERNAL_CHECKPOINT_REQUIRED")
        if target_ref!=DEFAULT_REMOTE_REF or memory_path!=DEFAULT_MEMORY_PATH:raise CheckpointError("HOLD_UNAPPROVED_SOURCE")
        _source_pin()
        if (target/STATE_FILE).exists():_check_state_pin(json.loads((target/STATE_FILE).read_text(encoding="utf-8")))
        if _run_git(repo_dir,["remote","get-url","origin"]).removesuffix(".git")!="https://github.com/yule4kamamchur-ai/ALFA":raise CheckpointError("HOLD_UNAPPROVED_SOURCE")
    if fetch and not dry_run:
        remote = target_ref.split("/", 1)[0] if "/" in target_ref else "origin"
        branch = target_ref.split("/", 1)[1] if "/" in target_ref else target_ref
        _run_git(repo_dir, ["fetch", "--no-tags", remote, branch])

    head_sha = _run_git(repo_dir, ["rev-parse", target_ref])

    local_exists = (target / STATE_FILE).exists() or (target / MANIFEST_FILE).exists()
    if dry_run:
        # Strictly read-only, including no fetch, directory creation/chmod, lock or recovery.
        if not local_exists:
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError("GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT: external checkpoint exists while local state is missing")
            return {"status":"DRY_RUN_WOULD_INIT","integrity":"OK"}
        state=read_verified_state(target,auto_recover=False,checkpoint=checkpoint)
        commits=list_new_commits(repo_dir,state["cursor"]["source"],head_sha)
        if commits:return {"status":"DRY_RUN_PENDING_COMMITS","pending_count":len(commits),"integrity":"OK"}
        out=safe_status(state,"DRY_RUN_UP_TO_DATE",processed_commits=0)
        if include_private_summary:out["summary"]=summary(state)
        return out
    head_mem=read_memory_at_commit(repo_dir,head_sha,memory_path)
    if not _source_proof(repo_dir,target_ref,head_sha,head_mem):raise CheckpointError("HOLD_HEAD_SOURCE_PROOF")

    with ledger_lock(target):
        if not (target / STATE_FILE).exists() and not (target / MANIFEST_FILE).exists():
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError(
                    "GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT: external checkpoint exists while local state is missing"
                )
            mem = head_mem
            ts = int(mem["last_run_ts"])
            state = initialize(head_sha, ts)
            state["integration_policy"]=HELIUM_POLICY
            state["approved_source_build_sha"]=_source_pin()
            _write_unlocked(state, target, checkpoint=checkpoint)
            out = safe_status(state, "INITIALIZED", processed_commits=0)
            if checkpoint is None:
                out["checkpoint_mode"] = "TEST_MODE_NO_CHECKPOINT"
            if include_private_summary:
                out["summary"] = summary(state)
            return out

        state = read_verified_state(target, auto_recover=False, checkpoint=checkpoint)
        _check_state_pin(state)
        witness=checkpoint.read()
        if witness is None or witness.get("cycles")!=state["cycles"] or witness.get("cursor_source")!=state["cursor"]["source"] or witness.get("cursor_ts")!=state["cursor"]["ts"]:raise CheckpointError("HOLD_CHECKPOINT_NOT_EXACT")
        last_sha = state["cursor"]["source"]
        new_commits = list_new_commits(repo_dir, last_sha, head_sha)

        if not new_commits:
            out = safe_status(state, "UP_TO_DATE", processed_commits=0)
            if include_private_summary:
                out["summary"] = summary(state)
            return out

        processed = 0
        for sha in new_commits:
            mem = read_memory_at_commit(repo_dir, sha, memory_path)
            ts = int(mem["last_run_ts"])
            if sha!=head_sha and not _source_proof(repo_dir,target_ref,sha,mem):raise CheckpointError("HOLD_CYCLE_SOURCE_PROOF")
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
    if show_private and (os.getenv("GITHUB_ACTIONS")=="true" or not sys.stdout.isatty()):
        sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_TTY_REQUIRED\n");return 3
    approved_proxy = "--approved-proxy" in args
    if not dry_run and not approved_proxy:
        sys.stderr.write("INTEGRITY_HALT: HOLD_UNAPPROVED_HELIUM_MODE\n");return 3

    if not repo_dir or not state_dir:
        sys.stderr.write("Error: --repo and --state-dir (or --config) are required\n")
        return 2
    if interval < 10:
        sys.stderr.write("Error: --interval must be >= 10 seconds\n")
        return 2

    if not dry_run and not checkpoint_path:
        sys.stderr.write("INTEGRITY_HALT: HOLD_EXTERNAL_CHECKPOINT_REQUIRED\n");return 3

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
                approved_proxy=approved_proxy,
            )
            json.dump(result, sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0
        except Exception:
            sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_STATE_OR_SOURCE\n")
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
                approved_proxy=approved_proxy,
            )
            json.dump(result, sys.stdout)
            sys.stdout.write("\n")
            sys.stdout.flush()
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_STATE_OR_SOURCE\n")
            sys.stderr.flush()
            return 3
        except Exception as exc:
            sys.stderr.write("CYCLE_ERROR: HOLD_PRIVATE_STATE_OR_SOURCE\n")
            sys.stderr.flush()
        for _ in range(interval):
            if _STOP:
                break
            time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
