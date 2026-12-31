from __future__ import annotations
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from ops import alfa_telegram_receipt as r

PARENT = "a"*40
CURRENT = "b"*40
BUILD = "c"*40
RUN = "53025275339"
STAMP = 1798745265454

def source_env():
    return {"GITHUB_REPOSITORY":r.REPO,"GITHUB_REPOSITORY_ID":str(r.REPO_ID),"GITHUB_ACTOR_ID":r.OWNER,
            "GITHUB_ACTOR":"owner","GITHUB_TRIGGERING_ACTOR":"owner","GITHUB_REF":"refs/heads/main",
            "GITHUB_REF_PROTECTED":"true","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1",
            "GITHUB_ACTIONS":"true","GITHUB_WORKFLOW_REF":r.REPO+"/"+r.WORKFLOW+"@refs/heads/main",
            "ACTUAL_PUBLIC_PERSIST_OUTCOME":"success","GITHUB_SHA":BUILD,"GITHUB_WORKFLOW_SHA":BUILD,
            "GITHUB_RUN_ID":RUN,"ALFA_TELEGRAM_PARENT_SHA":PARENT,"RUNNER_TEMP":"/tmp"}

def native_state():
    return {"alfa_runtime":r.IDENT,"main_profile":"V168_PROFIT_5_7","main_status":"OK",
            "exchange":"MEXC","manual_control":{"mode":"DISABLED"},"updated_ts":STAMP,
            "main_summary":{"mode":"PAPER_SEPARATE_ACCOUNT","asof_ts":STAMP},
            "health":{"source":"GITHUB_ACTIONS","run_id":RUN,"run_attempt":"1","status":"OK"}}

def fake_git(state=None, parents=PARENT, corrupt=False):
    state=native_state() if state is None else state
    raw=r.canonical(state)
    blob=hashlib.sha1(b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw).hexdigest()
    if corrupt:
        blob="d"*40
    def git(repo,*args):
        table={("remote","get-url","origin"):("https://github.com/"+r.REPO+".git").encode(),
               ("rev-parse","--verify","HEAD"):CURRENT.encode(),
               ("show","-s","--format=%P",CURRENT):parents.encode(),
               ("rev-parse",CURRENT+":"+r.STATE):blob.encode(),
               ("cat-file","blob",blob):raw}
        return table[args]
    return git

def body():
    return {"version":"ALFA_TELEGRAM_V1","repo_id":r.REPO_ID,"run_id":RUN,"run_attempt":1,
            "build":BUILD,"previous":PARENT,"current":CURRENT,"state_blob":"d"*40,"updated_ts":STAMP}

def event():
    return {"action":"completed","workflow_run":{"id":int(RUN),"head_sha":BUILD,"workflow_id":r.WORKFLOW_ID,
            "path":r.WORKFLOW,"event":"workflow_dispatch","head_branch":"main","status":"completed","conclusion":"success",
            "run_attempt":1,"head_repository":{"id":r.REPO_ID},"repository":{"id":r.REPO_ID},
            "actor":{"id":int(r.OWNER)},"triggering_actor":{"id":int(r.OWNER)}}}

def receiver_env():
    return dict(source_env(),GITHUB_EVENT_NAME="workflow_run")

class ReceiptTests(unittest.TestCase):
    def capture(self, env=None, git=None):
        with patch.object(Path,"is_dir",return_value=True),patch.object(Path,"resolve",lambda p:p):
            return r.build(source_env() if env is None else env,fake_git() if git is None else git)

    def test_exact_native_commit(self):
        b=self.capture()
        self.assertEqual((b["previous"],b["current"],b["run_id"],b["build"]),(PARENT,CURRENT,RUN,BUILD))
        self.assertEqual(r.validate(r.canonical(r.envelope(b)),RUN,BUILD),b)
        self.assertEqual(set(b),set(body()))

    def test_reject_rerun_nonpersist_wrong_repo_scope(self):
        for key,val in [("GITHUB_RUN_ATTEMPT","2"),("ACTUAL_PUBLIC_PERSIST_OUTCOME","failure"),
                        ("GITHUB_EVENT_NAME","push"),("GITHUB_REPOSITORY","elsewhere"),("GITHUB_REF","refs/heads/feature"),
                        ("GITHUB_REF_PROTECTED","false"),("GITHUB_TRIGGERING_ACTOR","other")]:
            e=source_env(); e[key]=val
            with self.subTest(key=key), self.assertRaises(r.Invalid):
                self.capture(e)

    def test_native_identity_is_validated_without_binding_old_epoch(self):
        state=native_state();state["alfa_runtime"]=dict(r.IDENT,instance="f"*32)
        self.assertEqual(self.capture(git=fake_git(state))["current"],CURRENT)
        for marker in (dict(r.IDENT,instance="invalid"),dict(r.IDENT,schema=True),dict(r.IDENT,mode="SHADOW")):
            state=native_state();state["alfa_runtime"]=marker
            with self.assertRaises(r.Invalid):
                self.capture(git=fake_git(state))

    def test_reject_parent_or_blob_mismatch(self):
        for git in (fake_git(parents="d"*40),fake_git(parents=PARENT+" "+"e"*40),fake_git(corrupt=True)):
            with self.assertRaises(r.Invalid):
                self.capture(git=git)

    def test_reject_stale_or_non_native_snapshot(self):
        for k,val in [("run_id","1"),("run_attempt","2"),("source","OTHER"),("status","FAILED_CYCLE")]:
            d=native_state(); d["health"][k]=val
            with self.subTest(key=k),self.assertRaises(r.Invalid):
                self.capture(git=fake_git(d))

    def test_event_source_binding(self):
        self.assertEqual(r.event_source(receiver_env(),event()),(RUN,BUILD))
        for k,val in [("workflow_id",0),("path",".github/workflows/other.yml"),("run_attempt",2),
                      ("head_branch","dev"),("event","push"),("conclusion","failure"),("status","in_progress"),
                      ("head_repository",{"id":1}),("repository",{"id":1}),
                      ("actor",{"id":1}),("triggering_actor",{"id":1})]:
            e=event(); e["workflow_run"][k]=val
            with self.subTest(key=k),self.assertRaises(r.Invalid):
                r.event_source(receiver_env(),e)

    def test_receipt_tamper_wrong_run_build_duplicate_unknown_fields(self):
        good=r.canonical(r.envelope(body()))
        for raw,run,build in [(good,RUN, "d"*40),(good,"1",BUILD),
                              (good.replace(CURRENT.encode(),PARENT.encode()),RUN,BUILD),
                              (b'{"receipt":{},"receipt":{},"digest":"x"}',RUN,BUILD),
                              (r.canonical(r.envelope(dict(body(),token="not allowed"))),RUN,BUILD),
                              (r.canonical(r.envelope(dict(body(),previous=CURRENT))),RUN,BUILD),
                              (b" "*4097,RUN,BUILD)]:
            with self.assertRaises(r.Invalid):
                r.validate(raw,run,build)

    def test_workflows_isolation_and_guard(self):
        source=Path(r.WORKFLOW).read_text()
        notify=Path(".github/workflows/alfa-telegram.yml").read_text()
        capture=source.split("      - name: Pin ordinary committed PAPER transition for Telegram",1)[1].split("      - name: Bounded one-shot",1)[0]
        for key in ("inputs.persist","!inputs.bootstrap","!inputs.reset_session_v2","inputs.reset_session_v3_parent == ''",
                    "inputs.clean_profile_cutover == ''","!inputs.candidate_only_v2","inputs.dna_v2_prospective_permit == ''",
                    "inputs.dna_v2_successor_permit == ''","inputs.shared_off_permit == ''",
                    "github.run_attempt == 1","steps.restore.outputs.new_ledger == 'false'",
                    "steps.ordinary_revision_guard.outcome == 'success'","steps.paper_scan.outcome == 'success'",
                    "steps.paper_persist.outcome == 'success'","steps.shadow_prepare.outcome != 'success'",
                    "steps.auto_permit.outputs.eligible != 'true'","steps.staged_permit.outputs.eligible != 'true'"):
            self.assertIn(key,capture)
        self.assertNotIn("ALFA_TELEGRAM_BOT_TOKEN:",source)
        self.assertNotIn("ALFA_TELEGRAM_CHAT_ID:",source)
        self.assertIn("ALFA_TELEGRAM_CREDENTIALS_READY: ",capture)
        self.assertIn("steps.telegram_receipt.outputs.ready == 'true'",capture)
        self.assertIn('if [[ "$ALFA_TELEGRAM_CREDENTIALS_READY" != true ]]; then exit 0; fi',capture)
        self.assertNotIn("alfa_telegram_delivery",source)
        self.assertIn("alfa-telegram-receipt-v1",capture)
        self.assertLess(source.index('id: paper_persist'),source.index('id: telegram_receipt'))
        self.assertIn("workflow_run:",notify)
        self.assertNotIn("alfa-paper-private-state",notify)
        self.assertNotIn("alfa_runtime.py",notify)
        self.assertIn("github.event.workflow_run.workflow_id == 461041859",notify)
        self.assertIn("github.event.workflow_run.run_attempt == 1",notify)
        self.assertIn("github.run_attempt == 1",notify)
        self.assertIn("steps.verified_receipt.outcome == 'success'",notify)
        self.assertIn("persist-credentials: false",notify)
        self.assertIn("continue-on-error: true",notify)
        self.assertIn(" --test",notify)
        self.assertEqual(notify.count("ALFA_TELEGRAM_BOT_TOKEN: "),3)
        self.assertEqual(notify.count("ALFA_TELEGRAM_CHAT_ID: "),3)
