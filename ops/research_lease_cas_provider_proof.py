"""One provider-only synthetic Git CAS proof. No ALFA production state/market."""
from __future__ import annotations
import concurrent.futures, json, os, re, subprocess, sys, tempfile
from pathlib import Path

REPO="yule4kamamchur-ai/ALFA"
BRANCH="research/lease-cas-provider-proof-20261225"
assert os.getenv("GITHUB_REPOSITORY")==REPO
assert os.getenv("GITHUB_EVENT_NAME")=="pull_request"
assert os.getenv("GITHUB_RUN_ATTEMPT")=="1"
assert os.getenv("GITHUB_HEAD_REF")==BRANCH
rid=os.environ["GITHUB_RUN_ID"]
assert re.fullmatch(r"[0-9]{1,20}",rid)
assert os.getenv("GH_TOKEN")
runtime="refs/heads/research/lease-cas-proof-"+rid+"-state"
lease="refs/heads/research/lease-cas-proof-"+rid+"-lease"
assert runtime.startswith("refs/heads/research/lease-cas-proof-")
assert lease.startswith("refs/heads/research/lease-cas-proof-")
root=Path.cwd()
env={**os.environ,"GIT_AUTHOR_NAME":"ALFA isolated CAS fixture","GIT_AUTHOR_EMAIL":"41898282+github-actions[bot]@users.noreply.github.com","GIT_COMMITTER_NAME":"ALFA isolated CAS fixture","GIT_COMMITTER_EMAIL":"41898282+github-actions[bot]@users.noreply.github.com","GIT_TERMINAL_PROMPT":"0","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"}
def cmd(*args,input=None,ok=True):
    p=subprocess.run(["git","-C",str(root),*args],input=input,text=True,capture_output=True,env=env,timeout=20)
    if ok and p.returncode:raise RuntimeError("GIT_OPERATION_FAILED:"+args[0])
    return p
def ref(branch):
    assert branch in (runtime,lease)
    p=cmd("ls-remote","--refs","origin",branch)
    rows=p.stdout.strip().splitlines()
    if not rows:return None
    if len(rows)!=1:raise RuntimeError("BAD_REF_READ")
    oid,name=rows[0].split()
    if name!=branch or not re.fullmatch(r"[0-9a-f]{40}",oid):raise RuntimeError("BAD_REF_READ")
    return oid
def commit(parent,name,data):
    b=cmd("hash-object","-w","--stdin",input=json.dumps(data,sort_keys=True)+"\n").stdout.strip()
    tree=cmd("mktree",input=f"100644 blob {b}\t{name}\n").stdout.strip()
    return cmd("commit-tree",tree,"-p",parent,input="ALFA isolated CAS fixture [skip ci]\n").stdout.strip()
def push(*updates):
    if not all(r in (runtime,lease) and re.fullmatch(r"[0-9a-f]{40}",s) for s,r in updates):raise RuntimeError("REF_OUTSIDE_PROOF_SCOPE")
    return cmd("push","--atomic","origin",*[s+":"+r for s,r in updates],ok=False).returncode
def main():
    if cmd("remote","get-url","origin").stdout.strip()!="https://github.com/"+REPO:
        raise RuntimeError("UNEXPECTED_REMOTE")
    with tempfile.TemporaryDirectory(prefix="alfa-cas-proof-") as d:
        ask=Path(d)/"askpass"
        ask.write_text("#!/bin/sh\ncase \"$1\" in\n *Username*) printf '%s\\n' 'x-access-token';;\n *Password*) printf '%s\\n' \"$GH_TOKEN\";;\n *) exit 1;;\nesac\n")
        ask.chmod(0o700);env["GIT_ASKPASS"]=str(ask)
        if ref(runtime) is not None or ref(lease) is not None:raise RuntimeError("PROOF_REFS_ALREADY_EXIST")
        base=cmd("rev-parse","HEAD").stdout.strip()
        R0=commit(base,"state.json",{"fixture":True,"events":[]})
        L0=commit(base,"lease.json",{"fixture":True,"owner":None,"generation":0,"runtime":R0})
        if push((R0,runtime),(L0,lease))!=0 or (ref(runtime),ref(lease))!=(R0,L0):raise RuntimeError("INITIAL_ATOMIC_CREATE_FAILED")
        print("PASS init atomic two-ref create")
        a=commit(L0,"lease.json",{"fixture":True,"owner":"A","generation":1,"runtime":R0})
        b=commit(L0,"lease.json",{"fixture":True,"owner":"B","generation":1,"runtime":R0})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(lambda s:push((s,lease)),[a,b]))
        if sum(x==0 for x in result)!=1:raise RuntimeError("ACQUIRE_NOT_EXCLUSIVE")
        win=a if result[0]==0 else b;owner="A" if result[0]==0 else "B"
        if (ref(runtime),ref(lease))!=(R0,win):raise RuntimeError("ACQUIRE_READBACK")
        print("PASS competing same-parent acquire one winner")
        R1=commit(R0,"state.json",{"fixture":True,"events":["F1"]})
        L1=commit(win,"lease.json",{"fixture":True,"owner":owner,"generation":1,"runtime":R1})
        if push((R1,runtime),(L1,lease))!=0 or (ref(runtime),ref(lease))!=(R1,L1):raise RuntimeError("CHECKPOINT_FAILED")
        print("PASS atomic linked checkpoint")
        R2=commit(R1,"state.json",{"fixture":True,"events":["F1"],"conflict":"synthetic"})
        if push((R2,runtime))!=0:raise RuntimeError("SETUP_RUNTIME_CONFLICT")
        staleR=commit(R1,"state.json",{"fixture":True,"events":["F1","STALE"]})
        staleL=commit(L1,"lease.json",{"fixture":True,"owner":owner,"generation":1,"runtime":staleR})
        if push((staleR,runtime),(staleL,lease))==0 or (ref(runtime),ref(lease))!=(R2,L1):raise RuntimeError("RUNTIME_CONFLICT_NOT_ATOMIC")
        print("PASS runtime conflict leaves lease unchanged")
        take=commit(L1,"lease.json",{"fixture":True,"owner":"NEXT","generation":2,"runtime":R2})
        if push((take,lease))!=0:raise RuntimeError("SETUP_TAKEOVER_FAILED")
        staleR2=commit(R2,"state.json",{"fixture":True,"events":["F1","STALE2"]})
        staleL2=commit(L1,"lease.json",{"fixture":True,"owner":owner,"generation":1,"runtime":staleR2})
        if push((staleR2,runtime),(staleL2,lease))==0 or (ref(runtime),ref(lease))!=(R2,take):raise RuntimeError("LEASE_CONFLICT_NOT_ATOMIC")
        print("PASS stale lease fence leaves state unchanged")
        R3=commit(R2,"state.json",{"fixture":True,"events":["F1","F2"]})
        L3=commit(take,"lease.json",{"fixture":True,"owner":"NEXT","generation":2,"runtime":R3})
        if push((R3,runtime),(L3,lease))!=0 or (ref(runtime),ref(lease))!=(R3,L3):raise RuntimeError("RECOVERY_FAILED")
        print("PASS next owner linked checkpoint")
        print(json.dumps({"status":"PASS_PROVIDER_GIT_CAS_ONLY","proof_refs":[runtime,lease],"final_state":R3,"final_lease":L3,"production":"UNCHANGED","market_requests":0,"rules_or_terminal_guard":"NOT_TESTED"},sort_keys=True))
if __name__=="__main__":main()
