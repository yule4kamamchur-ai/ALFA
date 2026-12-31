from __future__ import annotations
import copy
from pathlib import Path
import unittest

from ops import alfa_telegram_receipt as r

RUN="53025275339"
BUILD="a"*40
CREATED="2026-12-31T19:10:00Z"
COMPLETED="2026-12-31T19:11:00Z"

def env():
    return {"GITHUB_REPOSITORY":r.REPO,"GITHUB_REPOSITORY_ID":str(r.REPO_ID),
            "GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"workflow_run","GITHUB_REF":"refs/heads/main",
            "GITHUB_REF_PROTECTED":"true","GITHUB_RUN_ATTEMPT":"1"}

def event():
    return {"action":"completed","workflow_run":{
        "id":int(RUN),"head_sha":BUILD,"workflow_id":r.WORKFLOW_ID,"path":r.WORKFLOW,
        "event":"workflow_dispatch","head_branch":"main","status":"completed","conclusion":"success",
        "run_attempt":1,"head_repository":{"id":r.REPO_ID},"repository":{"id":r.REPO_ID},
        "actor":{"id":int(r.OWNER)},"triggering_actor":{"id":int(r.OWNER)},
        "created_at":CREATED,"updated_at":COMPLETED}}

def source():
    return r.event_source(env(),event())

def jobs():
    steps=[{"name":name,"status":"completed","conclusion":"success","number":i}
           for i,name in enumerate(r.REQUIRED_STEPS,1)]
    steps.append({"name":"Verify private A/B/C pilot checkpoint and scoped permission","status":"completed","conclusion":"success","number":5})
    steps += [{"name":name,"status":"completed","conclusion":"skipped","number":i}
              for i,name in enumerate(r.EXCLUDED_STEPS,10)]
    return {"total_count":1,"jobs":[{"name":"paper","run_id":int(RUN),"head_sha":BUILD,
             "run_attempt":1,"status":"completed","conclusion":"success","started_at":CREATED,
             "completed_at":COMPLETED,"steps":steps}]}

class SourceProofTests(unittest.TestCase):
    def test_trusted_ordinary_source(self):
        proof=source()
        self.assertEqual(proof,{"run_id":RUN,"build":BUILD,"created_at":CREATED,"completed_at":COMPLETED})
        self.assertEqual(r.verify_jobs(proof,jobs()),proof)

    def test_reject_unsafe_event_or_environment(self):
        for key,val in (("workflow_id",1),("path","bad"),("event","pull_request"),
                       ("head_branch","feature"),("status","queued"),("conclusion","failure"),
                       ("run_attempt",2),("head_repository",{"id":1}),("repository",{"id":1}),
                       ("actor",{"id":1}),("triggering_actor",{"id":1}),("head_sha","an injection"),
                       ("updated_at","2026-12-31T01:01:00Z")):
            e=event(); e["workflow_run"][key]=val
            with self.subTest(key=key),self.assertRaises(r.Invalid):
                r.event_source(env(),e)
        for key,val in (("GITHUB_REPOSITORY","other"),("GITHUB_REF_PROTECTED","false"),
                        ("GITHUB_REF","refs/heads/other"),("GITHUB_RUN_ATTEMPT","2")):
            E=env(); E[key]=val
            with self.subTest(key=key),self.assertRaises(r.Invalid):
                r.event_source(E,event())

    def test_reject_job_wrong_attempt_build_or_duplicate(self):
        for key,val in (("run_id",1),("head_sha","b"*40),("run_attempt",2),
                        ("status","in_progress"),("conclusion","failure"),("name","not paper")):
            j=jobs(); j["jobs"][0][key]=val
            with self.subTest(key=key),self.assertRaises(r.Invalid):
                r.verify_jobs(source(),j)
        j=jobs(); j["total_count"]=2; j["jobs"].append(copy.deepcopy(j["jobs"][0]))
        with self.assertRaises(r.Invalid):
            r.verify_jobs(source(),j)

    def test_every_required_step_and_special_lane(self):
        for i,name in enumerate(r.REQUIRED_STEPS):
            for replacement in ("skipped","failure"):
                j=jobs(); j["jobs"][0]["steps"][i]["conclusion"]=replacement
                with self.subTest(name=name,result=replacement),self.assertRaises(r.Invalid):
                    r.verify_jobs(source(),j)
        for i,name in enumerate(r.EXCLUDED_STEPS,len(r.REQUIRED_STEPS)+1):
            for replacement in ("success","failure"):
                j=jobs(); j["jobs"][0]["steps"][i]["conclusion"]=replacement
                with self.subTest(name=name,result=replacement),self.assertRaises(r.Invalid):
                    r.verify_jobs(source(),j)

    def test_missing_duplicate_and_reordered_steps(self):
        j=jobs(); j["jobs"][0]["steps"].pop(0)
        with self.assertRaises(r.Invalid):
            r.verify_jobs(source(),j)
        j=jobs(); j["jobs"][0]["steps"].append(copy.deepcopy(j["jobs"][0]["steps"][0]))
        with self.assertRaises(r.Invalid):
            r.verify_jobs(source(),j)
        j=jobs(); j["jobs"][0]["steps"][0]["number"]=900
        with self.assertRaises(r.Invalid):
            r.verify_jobs(source(),j)

    def test_workflow_isolation_and_guard(self):
        parent=Path(r.WORKFLOW).read_text()
        notify=Path(".github/workflows/alfa-telegram.yml").read_text()
        self.assertNotIn("ALFA_TELEGRAM",parent)
        self.assertNotIn("alfa_telegram",parent)
        self.assertIn("workflow_run:",notify)
        self.assertNotIn("alfa-paper-private-state",notify)
        self.assertNotIn("alfa_runtime.py",notify)
        self.assertNotIn("upload-artifact",notify)
        self.assertNotIn("download-artifact",notify)
        self.assertNotIn("gh run download",notify)
        self.assertIn("github.event.workflow_run.workflow_id == 461041859",notify)
        self.assertIn("github.event.workflow_run.run_attempt == 1",notify)
        self.assertIn("github.run_attempt == 1",notify)
        self.assertIn("steps.verified_source.outcome == 'success'",notify)
        self.assertIn("persist-credentials: false",notify)
        self.assertIn("continue-on-error: true",notify)
        self.assertIn(" --source-run ",notify)
        self.assertIn(" --test",notify)
        self.assertEqual(notify.count("ALFA_TELEGRAM_BOT_TOKEN: "),3)
        self.assertEqual(notify.count("ALFA_TELEGRAM_CHAT_ID: "),3)
