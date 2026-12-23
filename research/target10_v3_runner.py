"""TARGET10 Adaptive V3 FINAL HOTFIX — 120-second read-only private Shadow runner.

Reuses HELIUM V3 FINAL HOTFIX safety contract:
  - Whole-cycle exclusive OS ``fcntl.flock`` (writes only; NEVER on ``--dry-run``)
  - Mandatory external ``--checkpoint-file`` in ``--loop`` mode
    (unless ``--allow-no-checkpoint-test-mode`` is explicitly set)
  - Strict read-only ``--dry-run`` even for existing state (zero files created, no lock file, no chmod, no auto_recover)
  - Privacy-by-default stdout/stderr (safe operational status only)
  - Graceful SIGTERM/SIGINT shutdown; INTEGRITY_HALT exits with code 3
"""
from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from .target10_proxy_policy import protected_config
from .target10_v3_shadow import (
    MANIFEST_FILE,
    MODE_LABEL,
    STATE_FILE,
    VERSION,
    CheckpointError,
    ExternalCheckpoint,
    IntegrityError,
    _write_unlocked,
    advance,
    initialize,
    ledger_lock,
    load_model_config,
    private_summary,
    read_verified_state,
    safe_status,
)

DEFAULT_INTERVAL_SEC = 120
DEFAULT_REF = "origin/alfa-runtime"
DEFAULT_MEMORY_PATH = "state/multi_scanner_memory.json"
_STOP = False


def _handle_stop(_signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True


def _run_git(repo_dir: str, args: Sequence[str]) -> str:
    return subprocess.run(["git", "-C", repo_dir, *args], check=True, capture_output=True, text=True).stdout.strip()


def _is_ancestor(repo_dir: str, older: str, newer: str) -> bool:
    return subprocess.run(["git", "-C", repo_dir, "merge-base", "--is-ancestor", older, newer], capture_output=True).returncode == 0


def _extract_pairs(mem: dict[str, Any]) -> dict[str, Any]:
    return mem["parallel_v164"]["books"]["V168_PROFIT_5_7"]["v178_pairs"]


def _verified_native_terminal(repo_dir,ref,sha,mem, run_lookup=None):
    """Anchor terminal .quality to a known ALFA run/build, not an unauthenticated input field."""
    from urllib.request import Request, urlopen
    try:
        if ref!=DEFAULT_REF:return False
        remote=_run_git(repo_dir,["remote","get-url","origin"]).removesuffix(".git").rstrip("/")
        if remote!="https://github.com/yule4kamamchur-ai/ALFA" or not _is_ancestor(repo_dir,sha,ref):return False
        snapshot=json.loads(_run_git(repo_dir,["show",f"{sha}:state/multi_scanner_state.json"]))
        ident=snapshot.get("alfa_runtime",{});health=snapshot.get("health",{})
        if ident!={"project":"ALFA","mode":"PAPER","schema":1,"instance":"87ce9395a35a493788c238a09162ebd1"}:return False
        run=str(health.get("run_id") or "")
        if (len(run)>16 or not run.isascii() or not run.isdecimal() or health.get("source")!="GITHUB_ACTIONS"
                or str(health.get("run_attempt"))!="1" or snapshot["updated_ts"]!=mem["last_run_ts"]):return False
        if run_lookup is None:
            req=Request("https://api.github.com/repos/yule4kamamchur-ai/ALFA/actions/runs/"+run,headers={"Accept":"application/vnd.github+json"})
            with urlopen(req,timeout=6) as res:r=json.loads(res.read(1_000_001))
        else:r=run_lookup(run)
        return (r.get("id")==int(run) and r.get("repository",{}).get("id")==1503999681
                and r.get("head_branch")=="main" and r.get("event")=="workflow_dispatch"
                and r.get("path")==".github/workflows/alfa-paper.yml" and r.get("run_attempt")==1
                and r.get("status")=="completed" and r.get("conclusion")=="success"
                and r.get("head_sha")=="a33504db94ee1ad6b76ec7415103f2f8698814d8")
    except (KeyError,ValueError,OSError,subprocess.SubprocessError):return False


def run_cycle(
    repo_dir: str,
    state_dir: str | Path,
    *,
    target_ref: str = DEFAULT_REF,
    memory_path: str = DEFAULT_MEMORY_PATH,
    fetch: bool = True,
    dry_run: bool = False,
    checkpoint: ExternalCheckpoint | None = None,
    include_private_summary: bool = False,
    approved_proxy: bool = False,
) -> dict[str, Any]:
    cfg=protected_config(load_model_config()) if approved_proxy else None
    target = Path(state_dir)
    if fetch:
        remote, branch = target_ref.split("/", 1) if "/" in target_ref else ("origin", target_ref)
        _run_git(repo_dir, ["fetch", "--no-tags", remote, branch])
    head_sha = _run_git(repo_dir, ["rev-parse", target_ref])
    cp_mode = "EXTERNAL_CHECKPOINT" if checkpoint is not None else "TEST_MODE_NO_CHECKPOINT"

    local_exists = (target / STATE_FILE).exists() or (target / MANIFEST_FILE).exists()
    if dry_run:
        # Strictly read-only: NEVER call ledger_lock, mkdir, chmod, or auto_recover
        if not local_exists:
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError("GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT")
            return {
                "version": VERSION,
                "mode": MODE_LABEL,
                "status": "DRY_RUN_WOULD_INIT",
                "checkpoint_mode": cp_mode,
                "integrity": "OK",
            }
        state = read_verified_state(target, auto_recover=False, checkpoint=checkpoint)
        last_sha = state["cursor"]["source"]
        if not _is_ancestor(repo_dir, last_sha, head_sha):
            raise IntegrityError(f"Git rollback or divergence: {last_sha} -> {head_sha}")
        new_commits = [ln.strip() for ln in _run_git(repo_dir, ["rev-list", "--reverse", f"{last_sha}..{head_sha}"]).splitlines() if ln.strip()]
        if not new_commits:
            out = safe_status(state, "DRY_RUN_UP_TO_DATE", processed_commits=0, checkpoint_mode=cp_mode)
            if include_private_summary:
                out["summary"] = private_summary(state)
            return out
        return {
            "version": VERSION,
            "mode": MODE_LABEL,
            "status": "DRY_RUN_PENDING_COMMITS",
            "pending_count": len(new_commits),
            "cycles": int(state["cycles"]),
            "checkpoint_mode": cp_mode,
            "integrity": "OK",
        }

    with ledger_lock(target):
        if not (target / STATE_FILE).exists() and not (target / MANIFEST_FILE).exists():
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError("GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT")
            mem = json.loads(_run_git(repo_dir, ["show", f"{head_sha}:{memory_path}"]))
            state = initialize(head_sha, int(mem["last_run_ts"]),model_config=cfg)
            _write_unlocked(state, target, checkpoint=checkpoint)
            out = safe_status(state, "INITIALIZED", processed_commits=0, checkpoint_mode=cp_mode)
            if include_private_summary:
                out["summary"] = private_summary(state)
            return out

        state = read_verified_state(target, auto_recover=True, checkpoint=checkpoint)
        last_sha = state["cursor"]["source"]
        if not _is_ancestor(repo_dir, last_sha, head_sha):
            raise IntegrityError(f"Git rollback or divergence: {last_sha} -> {head_sha}")
        new_commits = [ln.strip() for ln in _run_git(repo_dir, ["rev-list", "--reverse", f"{last_sha}..{head_sha}"]).splitlines() if ln.strip()]
        if not new_commits:
            out = safe_status(state, "UP_TO_DATE", processed_commits=0, checkpoint_mode=cp_mode)
            if include_private_summary:
                out["summary"] = private_summary(state)
            return out

        for sha in new_commits:
            mem = json.loads(_run_git(repo_dir, ["show", f"{sha}:{memory_path}"]))
            pairs=_extract_pairs(mem)
            # Source API lookup only when a newly seen native terminal can affect an owned book.
            held={k for a in state["accounts"].values() for k in a["open_positions"]}
            relevant=approved_proxy and any(r.get("identity") in held and (r.get("arms") or {}).get("A",{}).get("status")=="closed" for r in pairs.get("results",[]))
            proven=bool(relevant and _verified_native_terminal(repo_dir,target_ref,sha,mem))
            if relevant and not proven:
                # Workflow may not yet have completed; don't burn a legitimate receipt on transient API unavailability.
                raise CheckpointError("HOLD_TERMINAL_BUILD_OR_RUN_PROOF")
            state = advance(state, sha, int(mem["last_run_ts"]), pairs, ancestry_checker=lambda o, n: _is_ancestor(repo_dir, o, n),
                            model_config=cfg,native_terminal_provenance=proven)
            _write_unlocked(state, target, checkpoint=checkpoint)
        out = safe_status(state, "ADVANCED", processed_commits=len(new_commits), checkpoint_mode=cp_mode)
        if include_private_summary:
            out["summary"] = private_summary(state)
        return out


def _arg(args: Sequence[str], flag: str) -> str | None:
    if flag not in args:
        return None
    i = args.index(flag)
    return args[i + 1] if i + 1 < len(args) else None


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cfg_path = _arg(args, "--config")
    cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8")) if cfg_path else {}
    repo_dir = _arg(args, "--repo") or cfg.get("repo_dir")
    state_dir = _arg(args, "--state-dir") or cfg.get("state_dir")
    cp_path = _arg(args, "--checkpoint-file") or cfg.get("checkpoint_file")
    ref = _arg(args, "--ref") or cfg.get("target_ref", DEFAULT_REF)
    interval = int(_arg(args, "--interval") or cfg.get("interval_sec", DEFAULT_INTERVAL_SEC))
    fetch = bool(cfg.get("fetch", True)) and ("--no-fetch" not in args)
    dry_run = "--dry-run" in args
    loop_mode = "--loop" in args
    show_priv = "--print-private-summary" in args
    allow_no_cp = "--allow-no-checkpoint-test-mode" in args

    if not repo_dir or not state_dir:
        sys.stderr.write("Error: --repo and --state-dir required\n")
        return 2
    if loop_mode and not cp_path and not allow_no_cp:
        sys.stderr.write("Error: --checkpoint-file is REQUIRED in continuous --loop mode\n")
        return 2
    cp = ExternalCheckpoint(cp_path, forbid_inside=state_dir) if cp_path else None
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    if not loop_mode:
        try:
            res = run_cycle(repo_dir, state_dir, target_ref=ref, fetch=fetch, dry_run=dry_run, checkpoint=cp, include_private_summary=show_priv,approved_proxy=True)
            json.dump(res, sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write(f"INTEGRITY_HALT: {exc}\n")
            return 3

    while not _STOP:
        try:
            res = run_cycle(repo_dir, state_dir, target_ref=ref, fetch=fetch, dry_run=dry_run, checkpoint=cp, include_private_summary=show_priv,approved_proxy=True)
            json.dump(res, sys.stdout)
            sys.stdout.write("\n")
            sys.stdout.flush()
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write(f"INTEGRITY_HALT: {exc}\n")
            return 3
        except Exception as exc:
            sys.stderr.write(f"CYCLE_ERROR: {type(exc).__name__}\n")
        for _ in range(interval):
            if _STOP:
                break
            time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
