#!/usr/bin/env python3
"""Detached native-source acknowledgment probe; not a Shadow delivery adapter."""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = "yule4kamamchur-ai/ALFA"
REPO_ID = "1503999681"
REF = "refs/heads/alfa-runtime"
ORIGIN = f"https://github.com/{REPO}.git"
GIT = "/usr/bin/git"
RUN_NUMBER = 0       # independent OFF; any later release must pin a single run
EXPIRES_MS = 0
HEX40 = re.compile(r"[a-f0-9]{40}", re.ASCII)
NATIVE_NUMBER = re.compile(r"[1-9][0-9]{0,15}", re.ASCII)
EXPECTED_CONFIG = (
    "[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n"
    "\tbare = false\n\tlogallrefupdates = true\n"
    f'[remote "origin"]\n\turl = {ORIGIN}\n'
    "\tfetch = +refs/heads/*:refs/remotes/origin/*\n"
).encode()
GIT_ENV_ALLOWED = {"GIT_ASKPASS", "GIT_TERMINAL_PROMPT", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL"}
PROXY_OR_CA_OVERRIDES = {
    "CURL_CA_BUNDLE", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "ALL_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "http_proxy", "https_proxy",
}
MAX_CAPTURE = 4096

def now_ms():
    return time.time_ns() // 1_000_000

def held_context(env, run_number, expiry, when):
    if type(run_number) is not int or run_number <= 0 or type(expiry) is not int:
        return None
    if not (0 < expiry - when <= 10 * 60_000):
        return None
    expected = {
        "GITHUB_REPOSITORY": REPO, "GITHUB_REPOSITORY_ID": REPO_ID,
        "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": REPO + "/.github/workflows/alfa-paper.yml@refs/heads/main",
        "GITHUB_JOB": "paper", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_NUMBER": str(run_number),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
    }
    if any(env.get(key) != value for key, value in expected.items()):
        return None
    if PROXY_OR_CA_OVERRIDES.intersection(env) or any(
        key.startswith("GIT_") and key not in GIT_ENV_ALLOWED for key in env
    ):
        return None
    run = env.get("GITHUB_RUN_ID", "")
    check = env.get("ALFA_SOURCE_CHECK_RUN_ID", "")
    head = env.get("GITHUB_SHA", "")
    if not (NATIVE_NUMBER.fullmatch(run) and NATIVE_NUMBER.fullmatch(check) and
            HEX40.fullmatch(head) and head == env.get("GITHUB_WORKFLOW_SHA")):
        return None
    return {"run_id": run, "attempt": 1, "check_run_id": check, "workflow_sha": head}

def sig(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

def only_known_config(gitdir):
    # Bounded exact comparison against normal nonsecret Git-init + remote-add bytes.
    # Never extract arbitrary config fields or emit any observed config/URL.
    path = gitdir / "config"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
                before.st_uid != os.geteuid() or before.st_size != len(EXPECTED_CONFIG)):
            return None
        if os.pread(fd, len(EXPECTED_CONFIG) + 1, 0) != EXPECTED_CONFIG:
            return None
        if sig(before) != sig(os.fstat(fd)) or sig(before) != sig(path.lstat()):
            return None
        return sig(before)
    finally:
        os.close(fd)

def read_local(repo, *args):
    return subprocess.run([GIT, "-C", os.fspath(repo), *args], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=0.2, check=True).stdout

def guard_repo(transport, env, git_read=read_local):
    temp = Path(env.get("RUNNER_TEMP", ""))
    repo = Path(transport)
    if not temp.is_absolute() or temp.resolve(strict=True) != temp or repo != temp / "alfa-transport":
        return None
    gitdir = repo / ".git"
    for folder in (repo, gitdir):
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            return None
    banned = ("commondir", "config.worktree", "objects/info/alternates",
              "objects/info/http-alternates", "info/grafts", "hooks/pre-push")
    if any(os.path.lexists(gitdir / rel) for rel in banned):
        return None
    for rel in ("remotes", "branches"):
        p = gitdir / rel
        if os.path.lexists(p) and (p.is_symlink() or not p.is_dir() or any(p.iterdir())):
            return None
    observed = only_known_config(gitdir)
    if observed is None:
        return None
    # Actual effective push resolver (not stock first fetch-URL check).
    if git_read(repo, "remote", "get-url", "--push", "--all", "origin") != (ORIGIN + "\n").encode():
        return None
    if git_read(repo, "for-each-ref", "--format=%(refname)", "refs/replace"):
        return None
    ids = git_read(repo, "rev-list", "--parents", "-n", "1", "HEAD").strip().split()
    if len(ids) != 2 or not all(re.fullmatch(rb"[a-f0-9]{40}", x) for x in ids):
        return None
    if ids[0] == ids[1] or observed != only_known_config(gitdir):
        return None
    return (repo, observed, ids[1].decode(), ids[0].decode())

def parse_ack(payload, old, new):
    expected = (f"To {ORIGIN}\n \tHEAD:{REF}\t{old}..{new}\nDone\n").encode()
    return old != new and payload == expected

def save_receipt(temp, context, old, new):
    # Optional reader is NOT wired; no stderr/stdout, artifact, upload, or sink.
    path = temp / ("alfa-source-ack-" + context["run_id"] + "-1.json")
    data = dict(context, kind="SOURCE_PUSH_ACK_LOCAL_ONLY", before=old, after=new, ref=REF)
    raw = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        if os.write(fd, raw) != len(raw):
            raise OSError("short receipt")
        os.fsync(fd)
    except OSError:
        try:  # remove only the exclusively-created object; not a known prior receipt
            if sig(path.lstat()) == sig(os.fstat(fd)):
                path.unlink()
        except OSError:
            pass
        raise
    finally:
        os.close(fd)

def stock_exec(args):
    os.execv(GIT, args)  # shell separately requires its stock git resolves here

def run(transport, branch, *, env=os.environ, clock=now_ms, run_number=RUN_NUMBER,
        expiry=EXPIRES_MS, git_read=read_local, spawn=subprocess.run, fallback=stock_exec,
        temp_file=tempfile.TemporaryFile, writer=save_receipt):
    base = [GIT, "-C", transport, "push", "--atomic", "origin", f"HEAD:{branch}"]
    ctx = held_context(env, run_number, expiry, clock())
    if ctx is None or branch != REF:
        return fallback(base)
    proof = out = None
    try:
        proof = guard_repo(transport, env, git_read)
        if proof is not None:
            # Same anonymous descriptor for Git stdout and bounded pread.
            out = temp_file(mode="w+b", dir=Path(transport).parent)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    if proof is None or out is None:
        return fallback(base)

    repo, config_seen, prev, new = proof
    try:
        try:
            info = os.fstat(out.fileno())
            geometry = os.fstatvfs(out.fileno())
            ready = (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and
                     info.st_nlink == 0 and geometry.f_bavail * geometry.f_frsize >= MAX_CAPTURE + 65536 and
                     held_context(env, run_number, expiry, clock()) == ctx and
                     only_known_config(repo / ".git") == config_seen)
        except (OSError, ValueError):
            ready = False
        if not ready:
            try:
                out.close()
            except OSError:
                pass
            return fallback(base)
        observed = [GIT, "-C", transport, "-c", "core.abbrev=40",
                    "push", "--atomic", "--porcelain", "origin", f"HEAD:{branch}"]
        # Never fall back after entering spawn, including startup ambiguity.
        # Existing Git stderr, credentials, environment and refspec are untouched.
        try:
            process = spawn(observed, stdout=out, check=False)
        except (OSError, subprocess.SubprocessError, ValueError):
            return 126
        rc = process.returncode
        if rc == 0:
            try:
                data = os.pread(out.fileno(), MAX_CAPTURE + 1, 0)
                if (len(data) <= MAX_CAPTURE and parse_ack(data, prev, new) and
                        held_context(env, run_number, expiry, clock()) == ctx and
                        guard_repo(transport, env, git_read) == proof):
                    writer(Path(transport).parent, ctx, prev, new)
            except (OSError, subprocess.SubprocessError, ValueError):
                pass  # proof loss cannot change Git's exit status
        return rc if rc >= 0 else 128 - rc
    finally:
        try:
            out.close()
        except OSError:
            pass

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(2)
    raise SystemExit(run(sys.argv[1], sys.argv[2]))
