"""Read-only proof of a trusted ordinary ALFA PAPER workflow_run.

No changes to the source PAPER workflow; no artifacts, secrets, or trade payloads.
"""
from __future__ import annotations
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

REPO="yule4kamamchur-ai/ALFA"
REPO_ID=1503999681
OWNER="286479969"
WORKFLOW=".github/workflows/alfa-paper.yml"
WORKFLOW_ID=461041859
REQUIRED_STEPS=(
    "Guard ordinary PAPER revision before ledger restore",
    "Restore only the verified public ALFA PAPER ledger",
    "Run exactly one PAPER cycle using public GET data",
    "Persist only after a successful, explicitly requested cycle",
)
EXCLUDED_STEPS=(
    "Verify independent candidate-only permit before scanner and private tokens",
    "Prepare explicit one-shot OFF source permit (no market access)",
    "Verify explicit owner V2 successor permit against restored public prior",
    # The checkpoint probe itself is routine in current ordinary runs.
    # Actual private persistence or scoped writers must remain skipped.
    "Bounded one-shot shared OFF evidence after ordinary provider push (always cleanup)",
    "Persist private A/B/C checkpoint after public persist",
    "Prepare pinned source-verification library without private credentials",
    "Scoped private shadow_writer",
    "Scoped private shadow_witness",
    "Attach private modeled receipt to exact successful ordinary persist",
    "Attach one private candidate-only receipt after exact successful ordinary persist",
    "Attach AUTO bounded private source-only receipt after ordinary persist",
    "Confirm AUTO private writer outcome",
    "Seal immutable private native source stage",
)
class Invalid(ValueError):
    pass
def require(ok):
    if not ok:
        raise Invalid("invalid Telegram source proof")
def sha(s):
    return type(s) is str and bool(re.fullmatch(r"[a-f0-9]{40}",s))
def run_id(s):
    return type(s) is str and bool(re.fullmatch(r"[1-9][0-9]{0,15}",s))
def timestamp(s):
    require(type(s) is str and bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",s)))
    return datetime.fromisoformat(s[:-1]+"+00:00")
def event_source(env,event):
    require(env.get("GITHUB_REPOSITORY")==REPO and env.get("GITHUB_REPOSITORY_ID")==str(REPO_ID)
            and env.get("GITHUB_ACTIONS")=="true" and env.get("GITHUB_EVENT_NAME")=="workflow_run"
            and env.get("GITHUB_REF")=="refs/heads/main" and env.get("GITHUB_REF_PROTECTED")=="true"
            and env.get("GITHUB_RUN_ATTEMPT")=="1")
    source=event.get("workflow_run",{})
    require(event.get("action")=="completed" and source.get("workflow_id")==WORKFLOW_ID
            and source.get("path")==WORKFLOW and source.get("event")=="workflow_dispatch"
            and source.get("head_branch")=="main" and source.get("status")=="completed"
            and source.get("conclusion")=="success" and source.get("run_attempt")==1
            and source.get("head_repository",{}).get("id")==REPO_ID
            and source.get("repository",{}).get("id")==REPO_ID
            and str(source.get("actor",{}).get("id"))==OWNER
            and str(source.get("triggering_actor",{}).get("id"))==OWNER)
    rid=str(source.get("id")); build=source.get("head_sha")
    created=source.get("created_at"); completed=source.get("updated_at")
    require(run_id(rid) and sha(build) and timestamp(created)<=timestamp(completed))
    return {"run_id":rid,"build":build,"created_at":created,"completed_at":completed}

def verify_jobs(source,jobs):
    require(type(jobs) is dict and type(jobs.get("jobs")) is list and jobs.get("total_count")==len(jobs["jobs"])
            and 1<=len(jobs["jobs"])<=10)
    candidates=[j for j in jobs["jobs"] if j.get("name")=="paper"]
    require(len(candidates)==1)
    job=candidates[0]
    require(str(job.get("run_id"))==source["run_id"] and job.get("head_sha")==source["build"]
            and job.get("run_attempt")==1 and job.get("status")=="completed" and job.get("conclusion")=="success")
    require(timestamp(source["created_at"])<=timestamp(job["started_at"])<=timestamp(job["completed_at"])<=timestamp(source["completed_at"]))
    steps=job.get("steps")
    require(type(steps) is list and 1<=len(steps)<=100)
    by_name={}
    for step in steps:
        name=step.get("name")
        if name in REQUIRED_STEPS or name in EXCLUDED_STEPS:
            require(name not in by_name)
            by_name[name]=step
    for name in REQUIRED_STEPS:
        step=by_name.get(name,{})
        require(step.get("status")=="completed" and step.get("conclusion")=="success" and type(step.get("number")) is int)
    require([by_name[n]["number"] for n in REQUIRED_STEPS]==sorted(set(by_name[n]["number"] for n in REQUIRED_STEPS)))
    for name in EXCLUDED_STEPS:
        step=by_name.get(name,{})
        require(step.get("status")=="completed" and step.get("conclusion")=="skipped")
    return source

def read_jobs(source, env):
    # Query trusted GitHub metadata only, using the notification job scoped token.
    token=env.get("GH_TOKEN")
    require(type(token) is str and bool(token))
    safe_env={"PATH":os.environ.get("PATH",os.defpath),"GH_TOKEN":token,"GH_NO_UPDATE_NOTIFIER":"1",
              "GH_PROMPT_DISABLED":"1","GH_HOST":"github.com","LC_ALL":"C"}
    raw=subprocess.check_output(["gh","api","--hostname","github.com",
       "repos/"+REPO+"/actions/runs/"+source["run_id"]+"/attempts/1/jobs?per_page=100"],
       stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=safe_env,timeout=10)
    require(0<len(raw)<=262144)
    return json.loads(raw)

def write_outputs(env,source):
    temp=Path(env["RUNNER_TEMP"])
    output=Path(env["GITHUB_OUTPUT"])
    require(temp.is_absolute() and temp.resolve()==temp and output.resolve()==output
            and output.parent==temp/"_runner_file_commands" and re.fullmatch(r"set_output_[a-f0-9-]+",output.name))
    fd=os.open(output,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode))
        raw="".join(f"{key}={source[key]}\n" for key in ("run_id","build","created_at","completed_at")).encode("ascii")
        require(os.write(fd,raw)==len(raw))
    finally:
        os.close(fd)

def main(argv=None):
    argv=sys.argv[1:] if argv is None else argv
    try:
        require(argv==["verify"])
        env=os.environ
        source=event_source(env,json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")))
        write_outputs(env,verify_jobs(source,read_jobs(source,env)))
    except Exception:
        # Never log metadata payloads, credentials, subprocess arguments, or exceptions.
        print("ALFA_TELEGRAM_SOURCE_PROOF_HOLD")
        return 2
    print("ALFA_TELEGRAM_SOURCE_PROOF_OK")
    return 0
if __name__=="__main__":
    raise SystemExit(main())
