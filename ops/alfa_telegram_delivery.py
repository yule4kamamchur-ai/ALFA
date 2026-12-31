"""Isolated post-persist ALFA PAPER Telegram transport. Never imports the scanner.

State is one bounded hash-only JSON blob on alfa-telegram-state, not alfa-runtime.
Fresh, independently witnessed direct pairs only; no historical replay. Atomic
non-force Git ref advance claims event IDs before sending (at-most-once).
An ambiguous network failure can lose an alert, but must never trigger a retry.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
import re
import secrets
from urllib.error import HTTPError
from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener
from zoneinfo import ZoneInfo

REPO = "yule4kamamchur-ai/ALFA"
REPO_ID = "1503999681"
API = "https://api.github.com/repos/" + REPO
STATE_REF = "refs/heads/alfa-telegram-state"
STATE_FILE = "telegram_state.json"
RUNTIME_FILE = "state/multi_scanner_state.json"
TIMEOUT = 6
FRESH_MS = 15 * 60 * 1000
MAX_FUTURE_MS = 2 * 60 * 1000
MAX_IDS = 512
MAX_EVENTS = 32
MAX_STATE_BYTES = 64 * 1024
MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024
SHA_RE = re.compile(r"[0-9a-f]{40}")
ID_RE = re.compile(r"[0-9a-f]{64}")
TOKEN_RE = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{16,128}")
CHAT_RE = re.compile(r"(?:-?[0-9]{1,20}|@[A-Za-z0-9_]{5,32})")
KINDS = {"OPEN", "BE", "PROFIT_LOCK", "TRAIL", "HIGH_RISK", "CLOSE"}
PREFIX = "[ALFA PAPER]"


class _Invalid(ValueError):
    """Sanitized internal failure. Never log exception text."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(url, *, method="GET", headers=None, body=None, limit=MAX_STATE_BYTES):
    """Reject redirects, cap response bytes; never inspect API error bodies."""
    payload = None if body is None else json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
    headers = dict(headers or {})
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=payload, headers=headers, method=method)
    try:
        with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=TIMEOUT) as resp:
            raw = resp.read(limit + 1)
            if len(raw) > limit:
                raise _Invalid()
            return resp.status, json.loads(raw)
    except HTTPError as e:
        # The object can include the bot token in its URL. Never print it.
        return int(e.code), None


def _sha(x):
    if not isinstance(x, str) or not SHA_RE.fullmatch(x):
        raise _Invalid()
    return x


def _ms(x):
    if type(x) is not int or not 10**12 <= x < 10**13:
        raise _Invalid()
    return x


def _iso_ms(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z", value):
        raise _Invalid()
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def _new_state():
    return dict(schema=1, seen={}, smoke_claimed=False, cursor_ts=0, cursor_sha=None)


def _checked_state(x):
    if not isinstance(x, dict) or set(x) != {"schema", "seen", "smoke_claimed", "cursor_ts", "cursor_sha"}:
        raise _Invalid()
    if type(x["schema"]) is not int or x["schema"] != 1 or type(x["smoke_claimed"]) is not bool:
        raise _Invalid()
    if type(x["cursor_ts"]) is not int or x["cursor_ts"] < 0:
        raise _Invalid()
    if x["cursor_ts"] == 0:
        if x["cursor_sha"] is not None or x["seen"]:
            raise _Invalid()
    else:
        _ms(x["cursor_ts"])
        _sha(x["cursor_sha"])
    seen = x["seen"]
    if not isinstance(seen, dict) or len(seen) > MAX_IDS:
        raise _Invalid()
    for key, ts in seen.items():
        if not isinstance(key, str) or not ID_RE.fullmatch(key) or _ms(ts) > x["cursor_ts"]:
            raise _Invalid()
    return x


class Github:
    def __init__(self, token, http=http_json):
        self.http = http
        self.headers = {
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ALFA-PAPER-notify/1",
        }

    def request(self, suffix, *, method="GET", body=None, limit=MAX_STATE_BYTES, raw=False):
        h = dict(self.headers)
        if raw:
            h["Accept"] = "application/vnd.github.raw+json"
        return self.http(API + suffix, method=method, headers=h, body=body, limit=limit)

    def expect(self, suffix, *, status=200, **kwargs):
        rc, obj = self.request(suffix, **kwargs)
        if rc != status or not isinstance(obj, dict):
            raise _Invalid()
        return obj

    def snapshot(self, row):
        sha = _sha(row.get("sha"))
        commit = self.expect("/git/commits/" + sha)
        if commit.get("sha") != sha:
            raise _Invalid()
        tree = self.expect("/git/trees/" + _sha(commit.get("tree", {}).get("sha")))
        directory = [e for e in tree.get("tree", []) if e.get("path") == "state" and e.get("type") == "tree"]
        if tree.get("truncated") or len(directory) != 1:
            raise _Invalid()
        state_tree = self.expect("/git/trees/" + _sha(directory[0].get("sha")), limit=256 * 1024)
        blobs = [e for e in state_tree.get("tree", []) if e.get("path") == "multi_scanner_state.json"]
        if state_tree.get("truncated") or len(blobs) != 1:
            raise _Invalid()
        meta = blobs[0]
        if (meta.get("type") != "blob" or meta.get("mode") != "100644"
                or type(meta.get("size")) is not int or not 0 < meta["size"] <= MAX_SNAPSHOT_BYTES):
            raise _Invalid()
        _sha(meta.get("sha"))
        path = "/contents/" + RUNTIME_FILE + "?ref=" + sha
        return commit, self.expect(path, raw=True, limit=MAX_SNAPSHOT_BYTES)

    def discover(self, run_id, created, completed, now_ms):
        """Locate exactly one native state published by this trusted source run."""
        lo = max(created - 60000, now_ms - FRESH_MS)
        hi = completed + 60000
        rc, chain = self.request("/commits?sha=alfa-runtime&per_page=20", limit=512 * 1024)
        if rc != 200 or not isinstance(chain, list) or not 1 <= len(chain) <= 20:
            raise _Invalid()
        rows = []
        for row in chain:
            sha = _sha(row.get("sha"))
            meta = row.get("commit") or {}
            published = _iso_ms((meta.get("committer") or {}).get("date"))
            rows.append((sha, published, meta.get("message"), row))
        # If the bounded list cannot cover the entire relevant time window,
        # uniqueness is not provable. Never silently truncate candidates.
        if len(rows) == 20 and min(r[1] for r in rows) >= lo:
            raise _Invalid()
        if len({r[0] for r in rows}) != len(rows):
            raise _Invalid()
        candidates = [r for r in rows if lo <= r[1] <= hi and r[2] == "ALFA PAPER: persist verified state [skip ci]"]
        if len(candidates) > 8:
            raise _Invalid()
        matches = []
        for sha, published, message, row in candidates:
            commit, current = self.snapshot(row)
            h = current.get("health") or {}
            if str(h.get("run_id")) == run_id:
                matches.append((sha, commit, current, published))
        if len(matches) != 1:
            raise _Invalid()
        sha, commit, current, published = matches[0]
        parents = commit.get("parents")
        if not isinstance(parents, list) or len(parents) != 1:
            raise _Invalid()
        previous = _sha(parents[0].get("sha"))
        if previous == sha:
            raise _Invalid()
        _, before = self.snapshot({"sha": previous})
        ts = validate_pair(before, current, run_id, now_ms)
        if not created - 60000 <= ts <= completed + 60000 or ts > published + 60000:
            raise _Invalid()
        return sha, before, current, ts

    def load(self):
        rc, item = self.request("/git/ref/heads/alfa-telegram-state")
        if rc == 404:
            return None, _new_state()
        if rc != 200 or not isinstance(item, dict) or item.get("ref") != STATE_REF:
            raise _Invalid()
        if item.get("object", {}).get("type") != "commit":
            raise _Invalid()
        head = _sha(item["object"].get("sha"))
        commit = self.expect("/git/commits/" + head)
        if commit.get("sha") != head:
            raise _Invalid()
        tree = self.expect("/git/trees/" + _sha(commit.get("tree", {}).get("sha")))
        items = tree.get("tree")
        if tree.get("truncated") or not isinstance(items, list) or len(items) != 1:
            raise _Invalid()
        entry = items[0]
        if (entry.get("path"), entry.get("mode"), entry.get("type")) != (STATE_FILE, "100644", "blob"):
            raise _Invalid()
        if type(entry.get("size")) is not int or not 0 < entry["size"] <= MAX_STATE_BYTES:
            raise _Invalid()
        blob = self.expect("/git/blobs/" + _sha(entry.get("sha")), limit=MAX_STATE_BYTES * 2)
        if blob.get("encoding") != "base64":
            raise _Invalid()
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
        if len(raw) != entry["size"]:
            raise _Invalid()
        return head, _checked_state(json.loads(raw))

    def claim(self, expected, state):
        """Return False ONLY for an explicit ref conflict. Ambiguous outcome raises."""
        payload = json.dumps(_checked_state(state), sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        if len(payload.encode()) > MAX_STATE_BYTES:
            raise _Invalid()
        tree = self.expect("/git/trees", method="POST", status=201,
                           body={"tree": [{"path": STATE_FILE, "mode": "100644", "type": "blob", "content": payload}]})
        commit = self.expect("/git/commits", method="POST", status=201,
                             body={"message": "ALFA notification claims [skip ci] " + secrets.token_hex(16),
                                   "tree": _sha(tree.get("sha")),
                                   "parents": [] if expected is None else [_sha(expected)]})
        sha = _sha(commit.get("sha"))
        if expected is None:
            rc, obj = self.request("/git/refs", method="POST", body={"ref": STATE_REF, "sha": sha})
            wanted = 201
        else:
            rc, obj = self.request("/git/refs/heads/alfa-telegram-state", method="PATCH",
                                   body={"sha": sha, "force": False})
            wanted = 200
        if rc in (409, 422):
            return False
        if rc != wanted or not isinstance(obj, dict) or obj.get("ref") != STATE_REF or obj.get("object", {}).get("sha") != sha:
            raise _Invalid()
        return True


def validate_pair(before, after, source_run, now_ms):
    def check(s):
        marker = s.get("alfa_runtime") or {}
        if ((marker.get("project"), marker.get("mode"), marker.get("schema")) != ("ALFA", "PAPER", 1)
                or not re.fullmatch(r"[0-9a-f]{32}", str(marker.get("instance")))
                or s.get("main_profile") != "V168_PROFIT_5_7" or s.get("main_status") != "OK"):
            raise _Invalid()
        summary = s.get("main_summary") or {}
        ts = _ms(s.get("updated_ts"))
        if summary.get("mode") != "PAPER_SEPARATE_ACCOUNT" or summary.get("asof_ts") != ts:
            raise _Invalid()
        return marker, ts, (summary.get("financial_session") or {}).get("id"), (summary.get("evaluation_epoch") or {}).get("id")
    a, prior_ts, session, epoch = check(before)
    b, ts, current_session, current_epoch = check(after)
    h = after.get("health") or {}
    if (a != b or not session or session != current_session or epoch != current_epoch or ts <= prior_ts
            or now_ms - ts > FRESH_MS or ts - now_ms > MAX_FUTURE_MS
            or h.get("source") != "GITHUB_ACTIONS" or str(h.get("run_id")) != source_run
            or str(h.get("run_attempt")) != "1" or h.get("status") not in ("OK", "DEGRADED")):
        raise _Invalid()
    return ts


def _validate_events(events, current_ts, token):
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise _Invalid()
    unique = {}
    for row in events:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not ID_RE.fullmatch(row["id"]):
            raise _Invalid()
        message = row.get("text")
        if (row.get("kind") not in KINDS or _ms(row.get("when")) > current_ts + MAX_FUTURE_MS
                or not isinstance(message, str) or not message.startswith(PREFIX)
                or len(message.encode("utf-16-le")) // 2 > 2000 or token in message):
            raise _Invalid()
        if row["id"] in unique and unique[row["id"]] != row:
            raise _Invalid()
        unique[row["id"]] = row
    return list(unique.values())


def claim_events(store, events, current_sha, ts, *, smoke=False):
    """Three attempts on explicit CAS conflict; never retry a transport exception."""
    for _ in range(3):
        expected, state = store.load()
        state = _checked_state(state)
        work = dict(state, seen=dict(state["seen"]))
        if smoke:
            if state["smoke_claimed"]:
                return []
            work["smoke_claimed"] = True
            candidates = [{"text": PREFIX + " Тест сповіщень успішний. Торговий цикл не змінено."}]
        else:
            candidates = [r for r in events if r["id"] not in state["seen"]]
            if not candidates:
                return []
            if ts > work["cursor_ts"]:
                work["cursor_ts"], work["cursor_sha"] = ts, current_sha
            for row in candidates:
                work["seen"][row["id"]] = ts
            # Keep a bounded tail, but never evict an ID whose source is still
            # eligible for delayed delivery (15 minutes + 2 minutes clock tolerance).
            tail = sorted(work["seen"].items(), key=lambda kv: (kv[1], kv[0]))[-MAX_IDS:]
            retained = dict(tail)
            if any(k not in retained and t >= work["cursor_ts"] - FRESH_MS - MAX_FUTURE_MS
                   for k, t in work["seen"].items()):
                raise _Invalid()
            work["seen"] = retained
        if store.claim(expected, work):
            return candidates
    raise _Invalid()


def silent(now=None):
    now = datetime.now(timezone.utc) if now is None else now
    if now.tzinfo is None:
        raise _Invalid()
    return 0 <= now.astimezone(ZoneInfo("Europe/Kyiv")).hour < 7


def send_message(token, chat, text, *, http=http_json, clock=None):
    # Telegram's Bot API has no idempotency key. Never retry this POST.
    try:
        rc, obj = http("https://api.telegram.org/bot" + token + "/sendMessage", method="POST",
                       body={"chat_id": chat, "text": text, "disable_notification": silent(clock() if clock else None)},
                       headers={"User-Agent": "ALFA-PAPER-notify/1"}, limit=MAX_STATE_BYTES)
        result = obj.get("result") if isinstance(obj, dict) else None
        return rc == 200 and isinstance(obj, dict) and obj.get("ok") is True and isinstance(result, dict) and type(result.get("message_id")) is int
    except Exception:
        return False


def messages(rows):
    """Preserve individual alerts in normal cycles; bound rare bursts by size."""
    if len(rows) <= 8:
        return [r["text"] for r in rows]
    out = []
    for row in rows:
        text = row["text"]
        if out and len((out[-1] + "\n\n" + text).encode("utf-16-le")) // 2 <= 3900:
            out[-1] += "\n\n" + text
        else:
            out.append(text)
    return out


def smoke_once(gh, token, chat, *, http, clock, log):
    try:
        rows = claim_events(gh, [], None, 0, smoke=True)
        if not rows:
            log("ALFA_TELEGRAM: test already claimed")
            return
        ok = send_message(token, chat, rows[0]["text"], http=http, clock=clock)
        log(f"ALFA_TELEGRAM: test_successful_posts={int(ok)} test_failed_posts={int(not ok)}")
    except Exception:
        log("ALFA_TELEGRAM: test skipped (validation/state/network failure)")


def deliver(source_run=None, *, test=False, env=None, http=http_json,
            clock=None, collect=None, log=print):
    env = os.environ if env is None else env
    if env.get("ALFA_TELEGRAM_ALERTS_ENABLED", "").lower() != "true":
        return 0
    token, chat = env.get("ALFA_TELEGRAM_BOT_TOKEN", ""), env.get("ALFA_TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        return 0
    try:
        if not TOKEN_RE.fullmatch(token) or not CHAT_RE.fullmatch(chat):
            raise _Invalid()
        if (env.get("GITHUB_REPOSITORY") != REPO or env.get("GITHUB_REPOSITORY_ID") != REPO_ID
                or env.get("GITHUB_REF") != "refs/heads/main" or env.get("GITHUB_RUN_ATTEMPT") != "1"
                or env.get("GITHUB_EVENT_NAME") != ("workflow_dispatch" if test else "workflow_run")
                or not env.get("GH_TOKEN")):
            raise _Invalid()
        gh = Github(env["GH_TOKEN"], http=http)
        if test:
            smoke_once(gh, token, chat, http=http, clock=clock, log=log)
            return 0
        else:
            run_id = env.get("ALFA_TELEGRAM_SOURCE_RUN_ID", "")
            if not re.fullmatch(r"[1-9][0-9]{0,19}", run_id) or source_run != run_id:
                raise _Invalid()
            _sha(env.get("ALFA_TELEGRAM_SOURCE_BUILD"))
            created = _iso_ms(env.get("ALFA_TELEGRAM_SOURCE_CREATED_AT"))
            completed = _iso_ms(env.get("ALFA_TELEGRAM_SOURCE_COMPLETED_AT"))
            now = clock() if clock else datetime.now(timezone.utc)
            if now.tzinfo is None:
                raise _Invalid()
            now_ms = int(now.timestamp() * 1000)
            if not created <= completed or not now_ms - FRESH_MS <= completed <= now_ms + MAX_FUTURE_MS:
                raise _Invalid()
            current, before, after, ts = gh.discover(run_id, created, completed, now_ms)
            if env.get("ALFA_TELEGRAM_INITIAL_TEST_ENABLED", "").lower() == "true":
                smoke_once(gh, token, chat, http=http, clock=clock, log=log)
            if collect is None:
                from alfa_telegram_events import collect_events as collect
            rows = _validate_events(collect(before, after), ts, token)
            if not rows:
                return 0
            results = claim_events(gh, rows, _sha(current), ts)
        if not results:
            log("ALFA_TELEGRAM: already claimed")
            return 0
        succeeded = failed = 0
        for text in messages(results):
            if send_message(token, chat, text, http=http, clock=clock):
                succeeded += 1
            else:
                failed += 1
        log(f"ALFA_TELEGRAM: claimed={len(results)} successful_posts={succeeded} failed_posts={failed}")
        # Notification failure must never affect PAPER outcome. No retry.
        return 0
    except Exception:
        # Never log exception text, URL, token, chat ID, message or API response.
        log("ALFA_TELEGRAM: delivery skipped (validation/state/network failure)")
        return 0


def main():
    p = argparse.ArgumentParser()
    options = p.add_mutually_exclusive_group(required=True)
    options.add_argument("--source-run")
    options.add_argument("--test", action="store_true")
    a = p.parse_args()
    return deliver(a.source_run, test=a.test)


if __name__ == "__main__":
    raise SystemExit(main())
