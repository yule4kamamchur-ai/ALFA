"""Immutable hash-only ALFA Telegram source receipt. Never sends or modifies ledger."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

REPO = "yule4kamamchur-ai/ALFA"
REPO_ID = 1503999681
OWNER = "286479969"
WORKFLOW = ".github/workflows/alfa-paper.yml"
WORKFLOW_ID = 461041859
IDENT = {"project":"ALFA","mode":"PAPER","schema":1,"instance":"87ce9395a35a493788c238a09162ebd1"}
STATE = "state/multi_scanner_state.json"
OUTDIR = "alfa-telegram-receipt-v1"
MAX_RECEIPT = 4096
MAX_STATE = 4 * 1024 * 1024

class Invalid(ValueError):
    pass

def require(ok):
    if not ok:
        raise Invalid("invalid Telegram source receipt")

def sha(s):
    return type(s) is str and bool(re.fullmatch(r"[a-f0-9]{40}", s))

def run_id(s):
    return type(s) is str and bool(re.fullmatch(r"[1-9][0-9]{0,15}", s))

def canonical(o):
    return json.dumps(o,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")

def git_bytes(repo, *args):
    # Public committed local objects only; never inspect memory, secret variables or network.
    env = {"PATH":os.defpath,"LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
           "GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","GIT_NO_REPLACE_OBJECTS":"1"}
    return subprocess.check_output(["git","-C",str(repo),*args],env=env,
                                   stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)

def build(env, git=git_bytes):
    expected={"GITHUB_REPOSITORY":REPO,"GITHUB_REPOSITORY_ID":str(REPO_ID),"GITHUB_ACTOR_ID":OWNER,
              "GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true","GITHUB_EVENT_NAME":"workflow_dispatch",
              "GITHUB_RUN_ATTEMPT":"1","GITHUB_ACTIONS":"true","GITHUB_WORKFLOW_REF":REPO+"/"+WORKFLOW+"@refs/heads/main",
              "ACTUAL_PUBLIC_PERSIST_OUTCOME":"success"}
    require(all(env.get(k)==v for k,v in expected.items()) and env.get("GITHUB_ACTOR")
            and env.get("GITHUB_ACTOR")==env.get("GITHUB_TRIGGERING_ACTOR"))
    build_sha=env.get("GITHUB_SHA")
    source_run=env.get("GITHUB_RUN_ID")
    parent=env.get("ALFA_TELEGRAM_PARENT_SHA")
    require(sha(build_sha) and env.get("GITHUB_WORKFLOW_SHA")==build_sha and sha(parent) and run_id(source_run))
    temp=Path(env["RUNNER_TEMP"])
    repo=temp/"alfa-transport"
    require(temp.is_absolute() and temp.resolve()==temp and repo.resolve()==repo and repo.is_dir())
    def one(*args):
        return git(repo,*args).decode("ascii").strip()
    require(one("remote","get-url","origin")=="https://github.com/"+REPO+".git")
    current=one("rev-parse","--verify","HEAD")
    require(sha(current) and current!=parent and one("show","-s","--format=%P",current)==parent)
    blob=one("rev-parse",current+":"+STATE)
    require(sha(blob))
    raw=git(repo,"cat-file","blob",blob)
    require(0<len(raw)<=MAX_STATE and hashlib.sha1(b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw).hexdigest()==blob)
    state=json.loads(raw)
    health=state.get("health",{})
    summary=state.get("main_summary",{})
    ts=state.get("updated_ts")
    marker=state.get("alfa_runtime")
    require(type(marker) is dict and set(marker)==set(IDENT)
            and marker.get("project")=="ALFA" and marker.get("mode")=="PAPER"
            and type(marker.get("schema")) is int and marker["schema"]==1
            and type(marker.get("instance")) is str and re.fullmatch(r"[a-f0-9]{32}",marker["instance"])
            and state.get("main_profile")=="V168_PROFIT_5_7"
            and state.get("main_status")=="OK" and summary.get("mode")=="PAPER_SEPARATE_ACCOUNT"
            and state.get("exchange")=="MEXC" and state.get("manual_control",{}).get("mode")=="DISABLED"
            and health.get("source")=="GITHUB_ACTIONS" and str(health.get("run_id"))==source_run
            and str(health.get("run_attempt"))=="1" and health.get("status") in ("OK","DEGRADED")
            and type(ts) is int and 1577836800000<=ts<4102444800000 and summary.get("asof_ts")==ts)
    return {"version":"ALFA_TELEGRAM_V1","repo_id":REPO_ID,"run_id":source_run,"run_attempt":1,
           "build":build_sha,"previous":parent,"current":current,"state_blob":blob,"updated_ts":ts}

def envelope(body):
    return {"receipt":body,"digest":hashlib.sha256(canonical(body)).hexdigest()}

def write(temp, body):
    raw=canonical(envelope(body))+b"\n"
    require(temp.resolve()==temp and temp.is_dir() and 0<len(raw)<=MAX_RECEIPT)
    dest=temp/OUTDIR
    dest.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(dest/"receipt.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw)

def no_duplicates(pairs):
    record={}
    for k,v in pairs:
        require(k not in record)
        record[k]=v
    return record

def event_source(env, event):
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
    rid=str(source.get("id"))
    build=source.get("head_sha")
    require(run_id(rid) and sha(build))
    return rid,build

def validate(raw, expected_run, expected_build):
    require(type(raw) is bytes and 0<len(raw)<=MAX_RECEIPT)
    obj=json.loads(raw.decode("ascii"),object_pairs_hook=no_duplicates)
    require(type(obj) is dict and set(obj)=={"receipt","digest"})
    body=obj["receipt"]
    require(type(body) is dict and set(body)=={"version","repo_id","run_id","run_attempt","build","previous","current","state_blob","updated_ts"})
    ts=body["updated_ts"]
    require(obj["digest"]==hashlib.sha256(canonical(body)).hexdigest()
            and body["version"]=="ALFA_TELEGRAM_V1" and type(body["repo_id"]) is int and body["repo_id"]==REPO_ID
            and body["run_id"]==expected_run and run_id(expected_run)
            and type(body["run_attempt"]) is int and body["run_attempt"]==1
            and body["build"]==expected_build and sha(expected_build)
            and all(sha(body[k]) for k in ("previous","current","state_blob"))
            and body["current"]!=body["previous"]
            and type(ts) is int and 1577836800000<=ts<4102444800000)
    return body

def verify_input(env):
    temp=Path(env["RUNNER_TEMP"])
    inp=temp/"alfa-telegram-input"
    require(temp.is_absolute() and temp.resolve()==temp and inp.resolve()==inp and inp.is_dir())
    require(list(p.name for p in inp.iterdir())==["receipt.json"])
    path=inp/"receipt.json"
    require(path.resolve()==path and path.is_file() and 0<path.stat().st_size<=MAX_RECEIPT)
    source=event_source(env,json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8")))
    body=validate(path.read_bytes(),*source)
    output=Path(env["GITHUB_OUTPUT"])
    require(output.resolve()==output and output.parent==temp/"_runner_file_commands"
            and re.fullmatch(r"set_output_[a-f0-9-]+",output.name))
    fd=os.open(output,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode))
        payload="".join(f"{key}={body[key]}\n" for key in ("previous","current","run_id","state_blob"))
        require(os.write(fd,payload.encode("ascii"))==len(payload))
    finally:
        os.close(fd)

def main(argv=None):
    argv=sys.argv[1:] if argv is None else argv
    try:
        if argv==["capture"]:
            write(Path(os.environ["RUNNER_TEMP"]),build(os.environ))
        elif argv==["verify"]:
            verify_input(os.environ)
        else:
            raise Invalid("invalid receipt command")
    except Exception:
        # Only a fixed sanitized code; no source bytes, refs from untrusted input,
        # secrets, subprocess args, or URLs in logs.
        print("ALFA_TELEGRAM_RECEIPT_HOLD")
        return 2
    print("ALFA_TELEGRAM_RECEIPT_OK")
    return 0

if __name__=="__main__":
    raise SystemExit(main())
