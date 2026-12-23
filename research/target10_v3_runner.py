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
import hashlib
import io
import os
import re
import zipfile
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from .target10_proxy_policy import POLICY, protected_config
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
APPROVED_CONFIG_SHA256 = "ac55a7847a09d443c74e5e5fa626d62058f0c56ffb4b1869cc1326afd7335b25"


def _approved_config() -> dict[str, Any]:
    try:
        cfg = protected_config(load_model_config())
        digest = hashlib.sha256(json.dumps(cfg, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    except (TypeError, ValueError, KeyError, OSError) as exc:
        raise CheckpointError("HOLD_UNAPPROVED_PROXY_CONFIGURATION") from exc
    if cfg.get("integration_policy") != POLICY or digest != APPROVED_CONFIG_SHA256:
        raise CheckpointError("HOLD_UNAPPROVED_PROXY_CONFIGURATION")
    return cfg


def _source_build_pin() -> str:
    build=os.getenv("ALFA_APPROVED_SOURCE_BUILD", "")
    if not re.fullmatch(r"[0-9a-f]{40}",build):
        raise CheckpointError("HOLD_APPROVED_SOURCE_BUILD_PIN_REQUIRED")
    return build


def _check_state_policy(state: dict[str, Any]) -> None:
    if (state.get("integration_policy") != POLICY or state.get("approved_config_sha256") != APPROVED_CONFIG_SHA256
        or state.get("approved_source_build_sha") != _source_build_pin()):
        raise CheckpointError("HOLD_UNAPPROVED_PROXY_STATE")


def _check_external_checkpoint(checkpoint: ExternalCheckpoint | None, target: Path) -> None:
    if checkpoint is None or checkpoint.path == target.resolve() or target.resolve() in checkpoint.path.parents:
        raise CheckpointError("HOLD_EXTERNAL_CHECKPOINT_REQUIRED")



def _handle_stop(_signum: int, _frame: Any) -> None:
    global _STOP
    _STOP = True


def _git_env():
    env={**os.environ,"GIT_NO_REPLACE_OBJECTS":"1","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
    for k in ("GIT_CONFIG_COUNT","GIT_CONFIG_PARAMETERS","GIT_DIR","GIT_WORK_TREE","GIT_OBJECT_DIRECTORY","GIT_ALTERNATE_OBJECT_DIRECTORIES","GIT_REPLACE_REF_BASE"):
        env.pop(k,None)
    return env


def _git_raw(repo_dir: str,args: Sequence[str]) -> bytes:
    return subprocess.run(["git","-C",repo_dir,*args],env=_git_env(),check=True,capture_output=True).stdout


def _run_git(repo_dir: str, args: Sequence[str]) -> str:
    return _git_raw(repo_dir,args).decode("utf-8").strip()


def _is_ancestor(repo_dir: str, older: str, newer: str) -> bool:
    return subprocess.run(["git", "-C", repo_dir, "merge-base", "--is-ancestor", older, newer],env=_git_env(),capture_output=True).returncode == 0


def _blob_matches(raw:bytes,oid:str)->bool:
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==oid


def _extract_pairs(mem: dict[str, Any]) -> dict[str, Any]:
    return mem["parallel_v164"]["books"]["V168_PROFIT_5_7"]["v178_pairs"]


def _artifact_receipt(run: int, reviewed_build: str) -> dict[str, Any] | None:
    """Read an exact run-owned immutable artifact; never infer receipt from run metadata.

    ALFA currently publishes no such artifact. That is HOLD, not permission to
    synthesize one. A future source publisher requires a separately reviewed build.
    Credentials, if authorized, must have Actions:read scoped solely to ALFA.
    """
    from urllib.error import HTTPError
    from urllib.parse import urlsplit
    from urllib.request import Request, build_opener, HTTPRedirectHandler
    token = os.getenv("ALFA_SOURCE_READ_TOKEN")
    if not token:
        return None
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs): return None
    opener = build_opener(NoRedirect())
    base = "https://api.github.com/repos/yule4kamamchur-ai/ALFA/actions/"
    headers = {"Accept":"application/vnd.github+json", "Authorization":"Bearer "+token}
    req = Request(base + f"runs/{run}/artifacts?name=alfa-paper-persist-receipt-v1&per_page=2", headers=headers)
    with opener.open(req, timeout=6) as res:
        data = json.loads(res.read(65537))
    if data.get("total_count")!=1 or len(data.get("artifacts", []))!=1: return None
    a = data["artifacts"][0]
    ar = a.get("workflow_run", {})
    aid, digest = a.get("id"), a.get("digest")
    if (type(aid) is not int or aid<=0 or a.get("expired") is not False or a.get("name")!="alfa-paper-persist-receipt-v1"
        or type(digest) is not str or not re.fullmatch(r"sha256:[0-9a-f]{64}",digest)
        or ar.get("id") != run or ar.get("repository_id") != 1503999681 or ar.get("head_repository_id") != 1503999681
        or ar.get("head_branch")!="main" or ar.get("head_sha")!=reviewed_build
        or type(a.get("size_in_bytes")) is not int or not 0<a["size_in_bytes"]<=65536): return None
    # Construct endpoint from validated integer ID; never follow redirects with token.
    try:
        opener.open(Request(base+f"artifacts/{aid}/zip",headers=headers),timeout=6).close()
        return None
    except HTTPError as err:
        if err.code != 302: return None
        dest = err.headers.get("Location", "")
        err.close()
    u = urlsplit(dest)
    # GitHub's signed artifact URL is a short-lived Azure blob URL, no userinfo or port.
    if u.scheme!="https" or not u.hostname or not u.hostname.endswith(".blob.core.windows.net") or u.netloc!=u.hostname or u.fragment:
        return None
    with opener.open(Request(dest,headers={"Accept":"application/zip"}),timeout=6) as res:
        raw=res.read(65537)
    if len(raw)>65536 or "sha256:"+hashlib.sha256(raw).hexdigest()!=digest: return None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist()
        if len(members)!=1 or members[0].filename!="receipt.json" or members[0].file_size>4096 or members[0].is_dir(): return None
        d=json.loads(z.read(members[0]));return d if type(d) is dict else None


def _verified_native_terminal(repo_dir,ref,sha,mem,run_lookup=None,receipt_lookup=None):
    """Require a native run + exact runtime commit/tree/blob binding, never copied metadata."""
    from urllib.request import Request, urlopen
    try:
        if ref!=DEFAULT_REF:return False
        if type(sha) is not str or not re.fullmatch(r"[0-9a-f]{40}",sha):return False
        remote=_run_git(repo_dir,["remote","get-url","origin"]).removesuffix(".git").rstrip("/")
        if remote!="https://github.com/yule4kamamchur-ai/ALFA" or not _is_ancestor(repo_dir,sha,ref):return False
        parent=_run_git(repo_dir,["show","-s","--format=%P",sha]).split()
        tree=_run_git(repo_dir,["rev-parse",f"{sha}^{{tree}}"])
        sb=_run_git(repo_dir,["rev-parse",f"{sha}:state/multi_scanner_state.json"])
        mb=_run_git(repo_dir,["rev-parse",f"{sha}:{DEFAULT_MEMORY_PATH}"])
        if len(parent)!=1 or not all(re.fullmatch(r"[0-9a-f]{40}",v) for v in [parent[0],tree,sb,mb]):return False
        raw_state=_git_raw(repo_dir,["cat-file","blob",sb]);raw_mem=_git_raw(repo_dir,["cat-file","blob",mb])
        if not 0<len(raw_state)<=16*1024*1024 or not 0<len(raw_mem)<=112*1024*1024:return False
        if not _blob_matches(raw_state,sb) or not _blob_matches(raw_mem,mb):return False
        snapshot=json.loads(raw_state);verified_mem=json.loads(raw_mem)
        if verified_mem!=mem:return False
        ident=snapshot.get("alfa_runtime",{});health=snapshot.get("health",{})
        if ident!={"project":"ALFA","mode":"PAPER","schema":1,"instance":"87ce9395a35a493788c238a09162ebd1"}:return False
        run=str(health.get("run_id") or "")
        if (len(run)>16 or not run.isascii() or not run.isdecimal() or health.get("source")!="GITHUB_ACTIONS"
                or str(health.get("run_attempt"))!="1" or snapshot["updated_ts"]!=mem["last_run_ts"]):return False
        if run_lookup is None:
            req=Request("https://api.github.com/repos/yule4kamamchur-ai/ALFA/actions/runs/"+run,headers={"Accept":"application/vnd.github+json"})
            with urlopen(req,timeout=6) as res:r=json.loads(res.read(1_000_001))
        else:r=run_lookup(run)
        build=_source_build_pin()
        if not (r.get("id")==int(run) and r.get("repository",{}).get("id")==1503999681
                and r.get("head_repository",{}).get("id")==1503999681
                and r.get("head_branch")=="main" and r.get("event")=="workflow_dispatch"
                and r.get("path")==".github/workflows/alfa-paper.yml" and r.get("run_attempt")==1
                and r.get("status")=="completed" and r.get("conclusion")=="success" and r.get("head_sha")==build):return False
        receipt=(receipt_lookup or _artifact_receipt)(int(run),build)
        if not isinstance(receipt,dict):return False
        return receipt=={"version":"ALFA_PERSIST_RECEIPT_V1","repository_id":1503999681,"run_id":int(run),"run_attempt":1,
                          "workflow":".github/workflows/alfa-paper.yml","build_sha":build,"runtime_sha":sha,
                          "runtime_parent":parent[0],"runtime_tree":tree,"state_blob":sb,"memory_blob":mb,"updated_ts":mem["last_run_ts"]}
    except (CheckpointError,KeyError,ValueError,TypeError,OSError,subprocess.SubprocessError,zipfile.BadZipFile):return False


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
    target = Path(state_dir)
    cfg = None
    if not dry_run:
        # All writer entrypoints fail closed before lock, mkdir, fetch or checkpoint access.
        if approved_proxy is not True:
            raise CheckpointError("HOLD_UNAPPROVED_PROXY_MODE")
        if target_ref != DEFAULT_REF or memory_path != DEFAULT_MEMORY_PATH:
            raise CheckpointError("HOLD_UNAPPROVED_SOURCE")
        _check_external_checkpoint(checkpoint, target)
        cfg = _approved_config()
        _source_build_pin()
        if (target / STATE_FILE).exists():
            # The state file is atomically replaced; the verified manifest check is repeated under lock.
            _check_state_policy(json.loads((target / STATE_FILE).read_text(encoding="utf-8")))
    if fetch and not dry_run:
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

    head_mem = json.loads(_run_git(repo_dir, ["show", f"{head_sha}:{memory_path}"]))
    if not _verified_native_terminal(repo_dir, target_ref, head_sha, head_mem):
        raise CheckpointError("HOLD_HEAD_SOURCE_PROOF")
    with ledger_lock(target):
        if not (target / STATE_FILE).exists() and not (target / MANIFEST_FILE).exists():
            if checkpoint is not None and checkpoint.read() is not None:
                raise CheckpointError("GENESIS_BLOCKED_BY_EXISTING_CHECKPOINT")
            mem = head_mem
            state = initialize(head_sha, int(mem["last_run_ts"]),model_config=cfg)
            state["approved_config_sha256"] = APPROVED_CONFIG_SHA256
            state["approved_source_build_sha"] = _source_build_pin()
            _write_unlocked(state, target, checkpoint=checkpoint)
            out = safe_status(state, "INITIALIZED", processed_commits=0, checkpoint_mode=cp_mode)
            if include_private_summary:
                out["summary"] = private_summary(state)
            return out

        # No self-authorized recovery of unapproved or interrupted books. Explicit audited recovery is separate.
        state = read_verified_state(target, auto_recover=False, checkpoint=checkpoint)
        _check_state_policy(state)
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
            if int(mem["last_run_ts"]) <= int(state["cursor"]["ts"]):
                raise CheckpointError("HOLD_NONMONOTONIC_SOURCE")
            if sha != head_sha and not _verified_native_terminal(repo_dir, target_ref, sha, mem):
                raise CheckpointError("HOLD_CYCLE_SOURCE_PROOF")
            proven = True  # every candidate and terminal originates in a witnessed native cycle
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
    if show_priv and (os.getenv("GITHUB_ACTIONS")=="true" or not sys.stdout.isatty()):
        sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_TTY_REQUIRED\n");return 3
    allow_no_cp = "--allow-no-checkpoint-test-mode" in args
    approved_proxy = "--approved-proxy" in args
    if not dry_run and not approved_proxy:
        sys.stderr.write("INTEGRITY_HALT: HOLD_UNAPPROVED_PROXY_MODE\n")
        return 3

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
            res = run_cycle(repo_dir, state_dir, target_ref=ref, fetch=fetch, dry_run=dry_run, checkpoint=cp, include_private_summary=show_priv,approved_proxy=approved_proxy)
            json.dump(res, sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0
        except Exception:
            sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_STATE_OR_SOURCE\n")
            return 3

    while not _STOP:
        try:
            res = run_cycle(repo_dir, state_dir, target_ref=ref, fetch=fetch, dry_run=dry_run, checkpoint=cp, include_private_summary=show_priv,approved_proxy=approved_proxy)
            json.dump(res, sys.stdout)
            sys.stdout.write("\n")
            sys.stdout.flush()
        except (IntegrityError, CheckpointError) as exc:
            sys.stderr.write("INTEGRITY_HALT: HOLD_PRIVATE_STATE_OR_SOURCE\n")
            return 3
        except Exception as exc:
            sys.stderr.write("CYCLE_ERROR: HOLD_PRIVATE_STATE_OR_SOURCE\n")
        for _ in range(interval):
            if _STOP:
                break
            time.sleep(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
