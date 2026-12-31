import contextlib
import copy
from datetime import datetime, timezone
import hashlib
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from ops import alfa_telegram_delivery as d

TOKEN = "123456789:abcdefghijklmnopqrstuvwxyz123456"
CHAT = "-1001234567890"
GH = "secret-fake-github"
NOW = datetime(2026, 12, 31, 22, 1, tzinfo=timezone.utc)
TS = int(NOW.timestamp() * 1000)
OLD = "a" * 40
NEW = "b" * 40
NEWER = "c" * 40
RUN = "123456"
PRIOR_RUN = "123455"

def iso(ms):
    return datetime.fromtimestamp(ms/1000, timezone.utc).isoformat().replace('+00:00','Z')
RUNTIME_TREE = "d"*40
STATE_TREE = "e"*40
STATE_BLOB = "f"*40

def env(**kwargs):
    x = {
        "ALFA_TELEGRAM_ALERTS_ENABLED": "true",
        "ALFA_TELEGRAM_BOT_TOKEN": TOKEN,
        "ALFA_TELEGRAM_CHAT_ID": CHAT,
        "ALFA_TELEGRAM_SOURCE_RUN_ID": RUN,
        "ALFA_TELEGRAM_SOURCE_CREATED_AT": iso(TS-30000),
        "ALFA_TELEGRAM_SOURCE_COMPLETED_AT": iso(TS+15000),
        "ALFA_TELEGRAM_SOURCE_BUILD": "9"*40,
        "GH_TOKEN": GH,
        "GITHUB_REPOSITORY": d.REPO,
        "GITHUB_REPOSITORY_ID": d.REPO_ID,
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_run",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    x.update(kwargs)
    return x

def snapshot(ts, run=RUN):
    return {
        "alfa_runtime": {"project": "ALFA", "mode": "PAPER", "schema": 1, "instance": "a"*32},
        "main_profile": "V168_PROFIT_5_7", "main_status": "OK", "updated_ts": ts,
        "main_summary": {"mode": "PAPER_SEPARATE_ACCOUNT", "asof_ts": ts, "financial_session": {"id": "TEST"}},
        "health": {"source": "GITHUB_ACTIONS", "run_id": run, "run_attempt": "1", "status": "OK"},
    }

def event(tag, when=TS, kind="OPEN"):
    return {"id": hashlib.sha256(tag.encode()).hexdigest(), "kind": kind, "when": when,
            "text": d.PREFIX + " " + tag}

class FakeGitHub:
    """No external network; content-addressed writes simulated in memory."""
    def __init__(self):
        self.head = None
        self.commits = {}
        self.trees = {}
        self.blobs = {}
        self.calls = []
        self.telegram = []
        self.runtime = {OLD: snapshot(TS-240000,"123454"), NEW: snapshot(TS-120000,PRIOR_RUN), NEWER: snapshot(TS)}
        self.published={OLD: TS-239000, NEW: TS-119000, NEWER: TS+1000}
        self.parents = {NEW: [OLD], NEWER: [NEW]}
        self.post_result = (200, {"ok": True, "result": {"message_id": 42}})
        self.ambiguous_claim = False
        self.conflict_once = False

    def sha(self, value):
        return hashlib.sha1(json.dumps(value, sort_keys=True).encode()).hexdigest()

    def __call__(self, url, *, method="GET", headers=None, body=None, limit=None):
        self.calls.append((method, url, body))
        if url.startswith("https://api.telegram.org/"):
            assert url == "https://api.telegram.org/bot" + TOKEN + "/sendMessage"
            assert method == "POST" and body["chat_id"] == CHAT
            assert "parse_mode" not in body and set(body) == {"chat_id", "text", "disable_notification"}
            self.telegram.append(body)
            if isinstance(self.post_result, Exception):
                raise self.post_result
            return self.post_result
        assert url.startswith(d.API + "/"), url
        assert headers["Authorization"] == "Bearer " + GH
        assert TOKEN not in json.dumps(body) and CHAT not in json.dumps(body)
        s = url[len(d.API):]
        if s == "/commits?sha=alfa-runtime&per_page=20":
            return 200, [{"sha": k, "commit":{"committer":{"date":iso(self.published[k])}, "message":"ALFA PAPER: persist verified state [skip ci]"}} for k in reversed(list(self.runtime))]
        if s.startswith("/contents/"):
            assert headers["Accept"] == "application/vnd.github.raw+json"
            return 200, self.runtime[s.split("ref=")[-1]]
        if s == "/git/ref/heads/alfa-telegram-state":
            if self.head is None:
                return 404, None
            return 200, {"ref": d.STATE_REF, "object":{"sha": self.head, "type": "commit"}}
        if s.startswith("/git/commits/"):
            sha = s.rsplit("/", 1)[-1]
            if sha in self.runtime:
                return 200, {"sha":sha, "parents":[{"sha": p} for p in self.parents.get(sha, [])], "tree":{"sha":RUNTIME_TREE}}
            return 200, self.commits[sha]
        if s.startswith("/git/trees/"):
            sha = s.rsplit("/",1)[-1]
            if sha == RUNTIME_TREE:
                return 200, {"tree":[dict(path="state",type="tree",sha=STATE_TREE)]}
            if sha == STATE_TREE:
                return 200, {"tree":[dict(path="multi_scanner_state.json",type="blob",mode="100644",sha=STATE_BLOB,size=1024)]}
            return 200, self.trees[sha]
        if s.startswith("/git/blobs/"):
            import base64
            raw = self.blobs[s.rsplit("/",1)[-1]]
            return 200, {"encoding":"base64","content":base64.b64encode(raw).decode()}
        if s == "/git/trees":
            assert method == "POST"
            [item] = body["tree"]
            assert item["path"] == d.STATE_FILE and item["mode"] == "100644" and item["type"] == "blob"
            raw = item["content"].encode()
            state = json.loads(raw)
            assert state == d._checked_state(state)
            assert "text" not in raw.decode() and "chat_id" not in raw.decode()
            blob = hashlib.sha1(raw).hexdigest()
            self.blobs[blob] = raw
            tree = {"tree":[dict(path=d.STATE_FILE,mode="100644",type="blob",sha=blob,size=len(raw))]}
            sha = self.sha(tree)
            self.trees[sha] = tree
            return 201, {"sha":sha}
        if s == "/git/commits":
            assert method == "POST"
            sha = self.sha(body)
            self.commits[sha] = dict(sha=sha, tree={"sha":body["tree"]}, parents=body["parents"])
            return 201, {"sha":sha}
        if s in ("/git/refs", "/git/refs/heads/alfa-telegram-state"):
            sha = body["sha"]
            if s == "/git/refs":
                assert method == "POST" and body["ref"] == d.STATE_REF
                if self.head is not None:
                    return 422, None
                wanted = 201
            else:
                assert method == "PATCH" and body["force"] is False
                if self.commits[sha]["parents"] != [self.head]:
                    return 422, None
                wanted = 200
            if self.conflict_once:
                self.conflict_once = False
                return 409, None
            self.head = sha
            if self.ambiguous_claim:
                self.ambiguous_claim = False
                raise TimeoutError("ambiguous claim secret")
            return wanted, {"ref":d.STATE_REF,"object":{"sha":sha,"type":"commit"}}
        raise AssertionError(s)

class DeliveryTests(unittest.TestCase):
    def invoke(self, fake, events=None, previous=NEW, current=NEWER, **overrides):
        logs=[]
        if current == NEW:
            overrides = {"ALFA_TELEGRAM_SOURCE_CREATED_AT":iso(TS-150000), "ALFA_TELEGRAM_SOURCE_COMPLETED_AT":iso(TS-105000), "ALFA_TELEGRAM_SOURCE_RUN_ID":PRIOR_RUN, **overrides}
        source = overrides.get("ALFA_TELEGRAM_SOURCE_RUN_ID",RUN)
        result=d.deliver(source,env=env(**overrides),http=fake,clock=lambda:NOW,
                         collect=lambda *_:events if events is not None else [event("OPEN")],log=logs.append)
        return result, logs

    def test_off_and_missing_secrets_are_full_noop(self):
        for overrides in ({"ALFA_TELEGRAM_ALERTS_ENABLED":"false"},
                          {"ALFA_TELEGRAM_ALERTS_ENABLED":""},
                          {"ALFA_TELEGRAM_BOT_TOKEN":""}, {"ALFA_TELEGRAM_CHAT_ID":""}):
            f=FakeGitHub();result,logs=self.invoke(f,**overrides)
            self.assertEqual((result,logs,f.calls),(0,[],[]))

    def test_all_alerts_dedup_and_no_secret_persistence(self):
        f=FakeGitHub()
        rows=[event(k,kind=k) for k in sorted(d.KINDS)]
        self.assertEqual(self.invoke(f,rows)[0],0)
        self.assertEqual(len(f.telegram),6)
        self.assertTrue(all(x["disable_notification"] for x in f.telegram))
        before=f.head
        self.invoke(f,rows)
        self.assertEqual((f.head,len(f.telegram)),(before,6))
        _, state=d.Github(GH,http=f).load()
        self.assertEqual(set(state["seen"]),{r["id"] for r in rows})
        self.assertFalse(any(TOKEN in blob.decode() or CHAT in blob.decode() or GH in blob.decode() for blob in f.blobs.values()))
        self.assertTrue(all(x["cursor_sha"]==NEWER for x in [state]))

    def test_stale_or_wrong_source_rejected(self):
        for typ in ("stale","run","parent","not_ancestor","identity","mode","epoch","health"):
            f=FakeGitHub()
            if typ=="stale": f.runtime[NEWER]=snapshot(TS-d.FRESH_MS-1);f.runtime[NEW]=snapshot(TS-d.FRESH_MS-120001,PRIOR_RUN)
            elif typ=="run": f.runtime[NEWER]["health"]["run_id"]="999"
            elif typ=="parent": f.parents[NEWER]=[OLD,NEW]
            elif typ=="not_ancestor":
                orig=f.__call__
                def fake(url,**kw):
                    if url.endswith("/commits?sha=alfa-runtime&per_page=20"):return 200,[{"sha":OLD}]
                    return orig(url,**kw)
                self.assertEqual(d.deliver(RUN,env=env(),http=fake,clock=lambda:NOW,collect=lambda *_:[event("x")]),0)
                self.assertFalse(f.telegram);self.assertIsNone(f.head);continue
            elif typ=="identity":f.runtime[NEWER]["alfa_runtime"]["instance"]="b"*32
            elif typ=="mode":f.runtime[NEWER]["main_summary"]["mode"]="SHADOW"
            elif typ=="epoch":f.runtime[NEWER]["main_summary"]["evaluation_epoch"]={"id":"NEW_EPOCH"}
            elif typ=="health":f.runtime[NEWER]["health"]["status"]="FAILED_DATA"
            self.assertEqual(self.invoke(f)[0],0)
            self.assertFalse(f.telegram);self.assertIsNone(f.head)

    def test_out_of_order_recent_accepted_and_watermark_preserved(self):
        f=FakeGitHub()
        self.invoke(f,[event("later")])
        self.invoke(f,[event("earlier",when=TS-120000)],previous=OLD,current=NEW)
        self.assertEqual(len(f.telegram),2)
        self.invoke(f,[event("earlier",when=TS-120000)],previous=OLD,current=NEW)
        self.assertEqual(len(f.telegram),2)
        _,state=d.Github(GH,http=f).load()
        self.assertEqual((state["cursor_ts"],state["cursor_sha"]),(TS,NEWER))

    def test_claim_explicit_conflict_and_ambiguous_failure(self):
        f=FakeGitHub();f.conflict_once=True
        self.invoke(f);self.assertEqual(len(f.telegram),1)
        f=FakeGitHub();f.ambiguous_claim=True
        self.invoke(f);self.assertEqual(len(f.telegram),0);self.assertIsNotNone(f.head)
        self.invoke(f);self.assertEqual(len(f.telegram),0)

    def test_discovery_wrong_window_and_degraded_valid_state(self):
        f=FakeGitHub()
        self.invoke(f,ALFA_TELEGRAM_SOURCE_CREATED_AT=iso(TS+120000))
        self.assertIsNone(f.head)
        self.assertFalse(f.telegram)
        f.runtime[NEWER]["health"]["status"]="DEGRADED"
        self.invoke(f)
        self.assertEqual(len(f.telegram),1)

    def test_duplicate_source_run_commit_fails_closed(self):
        f=FakeGitHub()
        f.runtime[NEW]["health"]["run_id"]=RUN
        self.invoke(f,ALFA_TELEGRAM_SOURCE_CREATED_AT=iso(TS-180000))
        self.assertFalse(f.telegram)
        self.assertIsNone(f.head)

    def test_unique_claim_commit_nonce(self):
        f=FakeGitHub()
        gh=d.Github(GH,http=f)
        state=d._new_state()
        with patch.object(d.secrets,"token_hex",side_effect=["a"*32,"b"*32]):
            self.assertTrue(gh.claim(None,state))
            self.assertFalse(gh.claim(None,state))
        commits=[b for m,u,b in f.calls if m=="POST" and u.endswith("/git/commits")]
        self.assertEqual(len(commits),2)
        self.assertNotEqual(commits[0]["message"],commits[1]["message"])

    def test_telegram_timeout_429_5xx_no_retry_or_secret_logs(self):
        for outcome in [(429,{"description":TOKEN}),(503,None),(200,{"ok":False}),TimeoutError(TOKEN+CHAT)]:
            f=FakeGitHub();f.post_result=outcome
            result,logs=self.invoke(f)
            self.assertEqual(result,0);self.assertEqual(len(f.telegram),1)
            self.assertIn("failed_posts=1",logs[-1])
            self.assertFalse(any(s in "\n".join(logs) for s in (TOKEN,CHAT,GH)))
            self.invoke(f);self.assertEqual(len(f.telegram),1)

    def test_smoke_once_separate_from_runtime(self):
        f=FakeGitHub()
        for _ in range(2):
            self.assertEqual(d.deliver(test=True,env=env(GITHUB_EVENT_NAME="workflow_dispatch"),http=f,clock=lambda:NOW),0)
        self.assertEqual(len(f.telegram),1)
        self.assertFalse(any("/contents/" in u for _,u,_ in f.calls))
        _,state=d.Github(GH,http=f).load();self.assertTrue(state["smoke_claimed"])
        self.assertEqual(state["seen"],{})
        self.invoke(f)
        self.assertEqual(len(f.telegram),2)

    def test_first_ordinary_run_automatic_smoke_once(self):
        f=FakeGitHub()
        self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true",ALFA_TELEGRAM_CHAT_ID="")
        self.assertEqual(f.calls,[])
        _,logs=self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        self.assertIn("test_successful_posts=1",logs[-1])
        self.assertEqual(len(f.telegram),1)
        self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        d.deliver(test=True,env=env(GITHUB_EVENT_NAME="workflow_dispatch"),http=f,clock=lambda:NOW)
        self.assertEqual(len(f.telegram),1)
        self.invoke(f,ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        self.assertEqual(len(f.telegram),2)

    def test_automatic_smoke_requires_verified_run_and_never_retries(self):
        f=FakeGitHub();f.runtime[NEWER]["health"]["run_id"]="999"
        self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        self.assertEqual(f.telegram,[]);self.assertIsNone(f.head)
        f.runtime[NEWER]["health"]["run_id"]=RUN;f.post_result=TimeoutError(TOKEN)
        _,logs=self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        self.assertIn("test_failed_posts=1",logs[-1])
        self.assertEqual(len(f.telegram),1)
        self.invoke(f,events=[],ALFA_TELEGRAM_INITIAL_TEST_ENABLED="true")
        self.assertEqual(len(f.telegram),1)

    def test_kyiv_boundary_winter_and_summer(self):
        for dt,quiet in [(datetime(2026,12,31,21,59,tzinfo=timezone.utc),False),
                         (datetime(2026,12,31,22,0,tzinfo=timezone.utc),True),
                         (datetime(2027,1,1,4,59,tzinfo=timezone.utc),True),
                         (datetime(2027,1,1,5,0,tzinfo=timezone.utc),False),
                         (datetime(2026,7,1,21,0,tzinfo=timezone.utc),True),
                         (datetime(2026,7,2,4,0,tzinfo=timezone.utc),False)]:
            self.assertEqual(d.silent(dt),quiet)

    def test_redirect_and_timeout(self):
        class Blocked:
            def open(self, req, timeout):
                self.timeout=timeout
                raise HTTPError(req.full_url,302,TOKEN,{},None)
        fake=Blocked()
        with patch.object(d,"build_opener",return_value=fake) as op:
            result=d.http_json("https://api.telegram.org/bot"+TOKEN+"/sendMessage",method="POST",body={"chat_id":CHAT})
        self.assertEqual(result,(302,None));self.assertEqual(fake.timeout,6)
        handlers=op.call_args.args
        self.assertTrue(any(isinstance(h,d._NoRedirect) for h in handlers))
        self.assertTrue(any(isinstance(h,d.ProxyHandler) and not h.proxies for h in handlers))

if __name__ == "__main__":
    unittest.main()
