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
PB_PROOF_MODE=False  # exact one-shot release only, never env/CLI activation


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
    parser.add_argument('--pb-source-sha256',default=None)
    parser.add_argument('--pb-parser-sha256',default=None)
    parser.add_argument('--pb-wire-sha256',default=None)
    parser.add_argument('--pb-binding-sha256',default=None)
    parser.add_argument("--checkpoint-dir",required=True,type=Path)
    args=parser.parse_args(argv)
    require(HEX40.fullmatch(args.code_head) and HEX40.fullmatch(args.checkpoint_head),"UNPINNED_CHECKOUT")
    require(all(HEX64.fullmatch(x) for x in (args.adapter_sha256,args.transport_sha256,args.policy_sha256)),"UNPINNED_SOURCE")
    require(sha_file(ROOT/"alfa_jit_live_adapter.py")==args.adapter_sha256 and sha_file(ROOT/"alfa_jit_live_transport.py")==args.transport_sha256,"SOURCE_MISMATCH")
    if PB_PROOF_MODE:
        pins={'ops/alfa_mexc_pb_source_off.py':args.pb_source_sha256,'ops/alfa_mexc_pb_depth_off.py':args.pb_parser_sha256,
            'ops/alfa_mexc_pb_wire.py':args.pb_wire_sha256,'alfa_jit_pb_bridge.py':args.pb_binding_sha256}
        require(all(type(x) is str and HEX64.fullmatch(x) and sha_file(ROOT/p)==x for p,x in pins.items()),'PB_SOURCE_PIN_MISMATCH')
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
        broker=None
        try:
            with adapter.measurement_phase('PREFLIGHT'):
                plan=adapter.plan_common_frame(memory,state,policy)
                broker=Broker(plan.urls,optional_urls=plan.optional_urls)
            with adapter.measurement_phase('COMMON'):
                frame=adapter.capture_common_native_frame(plan,memory,policy,broker)
                if adapter.digest(memory)!=before or checkpoint_files(checkpoint)!=initial:raise adapter.Hold("CHECKPOINT_MUTATED")
            with adapter.measurement_phase('B_PREFLOW'):
                paired=adapter.run_native_pair(frame,memory,policy,plan,broker,pb_priority=PB_PROOF_MODE)
        except adapter.ProofFailure as exc:
            paired={'status':str(exc),'failure_phase':exc.phase}
        finally:
            require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
        # Emit only safe aggregate result. No raw candidate/market/ledger data.
        result={'status':paired['status'],'native_admission':None,'actual_performance':'NOT_EVALUATED'}
        if 'failure_phase' in paired:result['failure_phase']=paired['failure_phase']
        if broker is None:
            return {**result,'REST_attempts':{'COMMON':0,'A':0,'B':0},'real_orders':0,'persistent_mutations':0,'production':'UNCHANGED'}
        if PB_PROOF_MODE:
            a=paired.get('A') or {};b=paired.get('B') or {};ag=a.get('native_gates') or {};bg=b.get('native_gates') or {}
            result.update(A={'native_final_ranked':ag.get('native_postflow_ranked_count'),
                    'native_would_reserve':(a.get('ordinary_A_selected') or {}).get('would_admit_count'),
                    'actual_final_depth_gate':a.get('actual_final_depth_gate')},
                B={'native_final_ranked':bg.get('native_postflow_ranked_count'),
                    'native_would_reserve':bg.get('detached_selected_count'),
                    'actual_final_depth_gate':b.get('actual_final_depth_gate'),'pb_acquisition':b.get('pb_acquisition')},
                REST_attempts={arm:sum(x['arm']==arm for x in broker.attempt_log) for arm in ('COMMON','A','B')},
                REST_depth_attempts={arm:sum(x['arm']==arm and '/depth/' in x['url'] for x in broker.attempt_log) for arm in ('A','B')},
                production='UNCHANGED',exchange_execution='UNKNOWN')
        return result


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
