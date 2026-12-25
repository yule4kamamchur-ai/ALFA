#!/usr/bin/env python3
"""Sealed read-only native paired JIT entrypoint, no workflow or auto-run.

One reviewed proof-branch opened-PR attempt1 only. No production mode,
persistence, exchange order, cron or automatic retry.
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


def aggregate_result(paired,broker,checkpoint_head,code_head):
    """Only bounded status/count/time receipts; never export source rows."""
    a=paired.get('A') or {};b=paired.get('B') or {}
    ga=a.get('native_gates') or {};gb=b.get('native_gates') or {}
    selected=a.get('ordinary_A_selected') or {}
    b_receipts=gb.get('sequential_receipts') or []
    a_ages=selected.get('post_admission_wall_age_ms') or []
    b_ages=[(r.get('boundary') or {}).get('depth_age_ms',{}).get('source_to_decision_ms')
        for r in b_receipts if r.get('would_reserve') and type((r.get('boundary') or {}).get('depth_age_ms')) is dict]
    attempts=broker.attempt_log
    count={}
    for arm in ('COMMON','A','B'):
        rows=[x for x in attempts if x.get('arm')==arm]
        count[arm]={'attempted':len(rows),'wire_send_invoked':sum(type(x.get('wire_ms')) is int for x in rows),
            'depth_requests':sum('/depth/' in x.get('url','') for x in rows),
            'funding_current_requests':sum('/funding_rate/' in x.get('url','') and '/history' not in x.get('url','') for x in rows)}
    wire=[x.get('wire_mono') for x in attempts if type(x.get('wire_mono')) in (float,int)]
    gaps=[round((v-u)*1000,3) for u,v in zip(wire,wire[1:])]
    return {'status':paired.get('status','HOLD'),'checkpoint_head':checkpoint_head,'code_head':code_head,
        'native_admission':None,'actual_performance':'NOT_EVALUATED','production_passive_capture_timing':'EXCLUDED_BOTH_ARMS',
        'transport_comparison':'SERIALIZED_BOTH_ARMS_PLUS_UP_TO_TWO_CURRENT_FUNDING_GET_EACH',
        'age_comparison':'A_POST_ADMISSION_BOUND_VS_B_ACTUAL_PRE_CREATION_NOT_IDENTICAL_TIMING',
        'A_final_rank_count':ga.get('native_postflow_ranked_count'),'B_final_rank_count':gb.get('native_postflow_ranked_count'),
        'A_detached_would_reserve':selected.get('would_admit_count'),
        'B_detached_would_reserve':gb.get('detached_selected_count'),
        'A_post_admission_depth_age_upper_bound_ms':a_ages,'B_actual_pre_creation_depth_age_ms':b_ages,
        'A_complete_parallel':a.get('complete_parallel_postflow',False),'B_complete_parallel':b.get('complete_parallel_postflow',False),
        'full_final_lifecycle_exact':bool(a.get('final_lifecycle_sha256') and a.get('final_lifecycle_sha256')==b.get('final_lifecycle_sha256')),
        'requests':count,'min_observed_wire_send_gap_ms':min(gaps) if gaps else None,
        'real_orders':0,'persistent_mutations':0,'broker_stop':broker.stop}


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
    from alfa_jit_live_transport import Broker,Hold as TransportHold
    memory=load_memory(checkpoint/"state"/"multi_scanner_memory.json")
    state=json.loads((checkpoint/"state"/"multi_scanner_state.json").read_text())
    events=json.loads((checkpoint/"state"/"multi_scanner_events.json").read_text())
    require(archive_health(memory,checkpoint/"state"/"research_archive",verify=True)["status"]=="OK","ARCHIVE_INCOMPLETE")
    before=adapter.digest(memory)
    policy=adapter.verify_checkpoint_and_policy(memory,state,events,args.policy_sha256,args.code_head,args.checkpoint_head)
    # The proof-only event authorization precedes broker construction.
    one_shot=adapter.authorize_one_shot_read_only(policy)
    with adapter.sealed_entrypoint(policy,one_shot=one_shot):
        plan=adapter.plan_common_frame(memory,state,policy)
        broker=Broker(plan.urls,optional_urls=plan.optional_urls)
        try:
            frame=adapter.capture_common_native_frame(plan,memory,policy,broker)
            require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
            paired=adapter.run_native_pair(frame,memory,policy,plan,broker)
        except (adapter.Hold,TransportHold) as exc:
            reason=str(exc)
            paired={'status':reason if re.fullmatch(r'[A-Z0-9_]{1,96}',reason) else 'NATIVE_PROOF_HOLD'}
        finally:
            require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
        return aggregate_result(paired,broker,args.checkpoint_head,args.code_head)


if __name__=="__main__":
    try:
        print(json.dumps(main(),sort_keys=True,allow_nan=False))
    except Hold as e:
        print(json.dumps({"status":"HOLD","reason":str(e)}))
        raise SystemExit(2)
    except Exception as e:
        # Do not print potentially sensitive raw checkpoint/market exceptions.
        approved_hold=type(e).__module__ in ('alfa_jit_live_adapter','alfa_jit_live_transport') and type(e).__name__=='Hold' and re.fullmatch(r'[A-Z0-9_]{1,96}',str(e))
        print(json.dumps({"status":"HOLD","reason":str(e) if approved_hold else "NATIVE_HARNESS_ERROR"}))
        raise SystemExit(2)
