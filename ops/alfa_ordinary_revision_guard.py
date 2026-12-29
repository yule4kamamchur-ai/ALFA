"""Fail-closed revision check for ordinary queued ALFA PAPER runs.

Only the existing GitHub token and fixed public GitHub branch endpoint;
no exchange data, ledger access, checkout switching or owner cancellation.
A newer main after this preflight does not steal the claimed running
owner: the unchanged runtime persistence CAS owns that boundary.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener

BRANCH_URL = "https://api.github.com/repos/yule4kamamchur-ai/ALFA/branches/main"
COMMIT_URL = "https://api.github.com/repos/yule4kamamchur-ai/ALFA/commits/"
CURRENT = "CURRENT_MAIN_REVISION"
STALE = "STALE_MAIN_REVISION"
UNVERIFIED = "UNVERIFIED_MAIN_REVISION"
MAX_BYTES = 64 * 1024
TIMEOUT_S = 5
_SHA = re.compile(r"[0-9a-f]{40}")

def valid_sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def protected_main(body):
    if (not isinstance(body, dict) or body.get("name") != "main"
            or body.get("protected") is not True):
        return None
    commit = body.get("commit")
    if not isinstance(commit, dict):
        return None
    sha = commit.get("sha")
    links = body.get("_links")
    if (not valid_sha(sha) or commit.get("url") != COMMIT_URL + sha
            or not isinstance(links, dict) or links.get("self") != BRANCH_URL):
        return None
    return sha

def fetch_branch(token):
    # No redirect or ambient proxy: token stays on exact api.github.com URL.
    req = Request(BRANCH_URL, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Cache-Control": "no-cache",
    }, method="GET")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=TIMEOUT_S) as response:
        if response.status != 200 or response.geturl() != BRANCH_URL:
            return None
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        return json.loads(raw)

def checkout_sha():
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", "HEAD"],
        text=True, timeout=3, stderr=subprocess.DEVNULL).strip()

def check(run_sha, local_sha, token, fetch=fetch_branch):
    if not valid_sha(run_sha) or local_sha != run_sha or not token:
        return UNVERIFIED, None
    try:
        sha = protected_main(fetch(token))
    except Exception:
        # Fail closed; no exception details (headers/token may be sensitive).
        return UNVERIFIED, None
    if sha is None:
        return UNVERIFIED, None
    return (CURRENT if sha == run_sha else STALE), sha

def main():
    run = os.environ.get("ALFA_ORDINARY_RUN_SHA")
    try:
        local = checkout_sha()
    except Exception:
        local = None
    result, main_sha = check(run, local, os.environ.get("GH_TOKEN"))
    line = result + " (ordinary PAPER before ledger restore; no stale scan or persist)"
    if valid_sha(run):
        line += " run_sha=" + run
    if main_sha is not None:
        line += " protected_main=" + main_sha
    print(line)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        try:
            with open(summary_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    return 0 if result == CURRENT else 78 if result == STALE else 1

if __name__ == "__main__":
    raise SystemExit(main())
