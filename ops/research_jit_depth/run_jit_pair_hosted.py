#!/usr/bin/env python3
"""Sealed read-only native paired JIT entrypoint, no workflow or auto-run.

The current adapter deliberately refuses before network while full native
two-clock lifecycle/reservation/admission proof remains incomplete.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,subprocess,sys
from pathlib import Path
from copy import deepcopy

ROOT=Path(__file__).resolve().parents[2]
HEX40=re.compile(r"[0-9a-f]{40}\Z")
HEX64=re.compile(r"[0-9a-f]{64}\Z")


class Hold(RuntimeError):pass


def require(cond,reason):
    if not cond:raise Hold(reason)


def sha_file(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def git(path,*args):
    return subprocess.check_output(["git","-C",str(path),*args],text=True).strip()


def checkpoint_files(path):
    return {name:sha_file(path/"state"/name) for name in
        ("multi_scanner_state.json","multi_scanner_memory.json","multi_scanner_events.json")}


def main(argv=None):
    parser=argparse.ArgumentParser()
    for arg in ("code-head","adapter-sha256","transport-sha256","checkpoint-head","policy-sha256"):
        parser.add_argument("--"+arg,required=True)
    parser.add_argument("--checkpoint-dir",required=True,type=Path)
    args=parser.parse_args(argv)
    require(HEX40.fullmatch(args.code_head) and HEX40.fullmatch(args.checkpoint_head),"UNPINNED_CHECKOUT")
    require(all(HEX64.fullmatch(x) for x in (args.adapter_sha256,args.transport_sha256,args.policy_sha256)),"UNPINNED_SOURCE")
    require(sha_file(ROOT/"alfa_jit_live_adapter.py")==args.adapter_sha256 and sha_file(ROOT/"alfa_jit_live_transport.py")==args.transport_sha256,"SOURCE_MISMATCH")
    checkpoint=args.checkpoint_dir.resolve()
    require(checkpoint!=ROOT and ROOT not in checkpoint.parents,"CHECKPOINT_NOT_SEPARATE")
    require(git(ROOT,"rev-parse","HEAD")==args.code_head and git(checkpoint,"rev-parse","HEAD")==args.checkpoint_head,"CHECKOUT_MISMATCH")
    require(not git(ROOT,"status","--porcelain","--untracked-files=all") and not git(checkpoint,"status","--porcelain","--untracked-files=all"),"DIRTY_CHECKOUT")
    initial=checkpoint_files(checkpoint)
    sys.path.insert(0,str(ROOT))
    import alfa_runtime
    # No caller env/secret can silently activate a mode in this isolated job.
    for key in tuple(os.environ):
        if key.startswith("ALFA_"):os.environ.pop(key,None)
    alfa_runtime._paper_environment()
    os.environ.update(ALFA_PRIMARY_DEPTH_LAST="true",ALFA_PAPER_CAT_A_GUARDS="true",
        ALFA_CAT_A_MIN_NET_RR="disabled",ALFA_CAT_A_RELATIVE_OPPOSED="false",
        ALFA_SHADOW_ECONOMIC_MODE="OFF")
    from mexc_storage_v17181 import load_memory,archive_health
    import alfa_jit_live_adapter as adapter
    from alfa_jit_live_transport import Broker
    memory=load_memory(checkpoint/"state"/"multi_scanner_memory.json")
    state=json.loads((checkpoint/"state"/"multi_scanner_state.json").read_text())
    events=json.loads((checkpoint/"state"/"multi_scanner_events.json").read_text())
    require(archive_health(memory,checkpoint/"state"/"research_archive",verify=True)["status"]=="OK","ARCHIVE_INCOMPLETE")
    before=adapter.digest(memory)
    policy=adapter.verify_checkpoint_and_policy(memory,state,events,args.policy_sha256,args.code_head,args.checkpoint_head)
    # Hard release check happens before even constructing a broker.
    with adapter.sealed_entrypoint(policy):
        plan=adapter.plan_common_frame(memory,state,policy)
        broker=Broker(plan.urls,optional_urls=plan.optional_urls)
        frame=adapter.capture_common_native_frame(plan,memory,policy,broker)
        require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
        paired=adapter.run_native_pair(frame,memory,policy,plan,broker)
        require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
        # Emit only safe aggregate result. No raw candidate/market/ledger data.
        return {'status':paired['status'],'native_admission':None,'actual_performance':'NOT_EVALUATED'}


if __name__=="__main__":
    try:
        print(json.dumps(main(),sort_keys=True,allow_nan=False))
    except Hold as e:
        print(json.dumps({"status":"HOLD","reason":str(e)}))
        raise SystemExit(2)
    except Exception as e:
        # Do not print potentially sensitive raw checkpoint/market exceptions.
        approved_hold=type(e).__module__=='alfa_jit_live_adapter' and type(e).__name__=='Hold'
        print(json.dumps({"status":"HOLD","reason":str(e) if approved_hold else "NATIVE_HARNESS_ERROR"}))
        raise SystemExit(2)
