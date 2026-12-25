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
PB_PROOF_MODE=True  # exact one-shot proof branch; owner/event grant required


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


def unique_depth_snapshot_metrics(broker):
    """One immutable REST receipt per roster symbol/arm, no new acquisition.

    REST system timestamp != matching-engine event. Socket-send invocation to
    full body read is HTTP elapsed, not network RTT or exchange clock offset.
    The bound decision clock precedes native parsing; it is not final creation.
    """
    from urllib.parse import urlsplit
    from alfa_jit_live_transport import SYMBOLS
    def elapsed(a,b):
        return b-a if type(a) is int and type(b) is int and 0<a<=b else None
    def summary(rows,key):
        vals=sorted(r[key] for r in rows.values() if type(r.get(key)) is int)
        n=len(vals)
        return {'known':n,'unknown':len(rows)-n,'min_ms':vals[0] if n else None,
                'median_ms':(vals[(n-1)//2]+vals[n//2])/2 if n else None,
                'p95_ms':vals[(95*n+99)//100-1] if n else None,'max_ms':vals[-1] if n else None}
    def fresh(rows,key):
        vals=[r.get(key) for r in rows.values()]
        return {'fresh_le_2000':sum(type(x) is int and x<=2000 for x in vals),
                'stale_gt_2000':sum(type(x) is int and x>2000 for x in vals),
                'unknown':sum(type(x) is not int for x in vals)}
    fields=('system_age_at_body_ms','queue_to_attempt_ms','attempt_to_socket_send_ms',
            'socket_send_to_full_body_ms','body_to_bound_decision_ms','system_age_at_bound_decision_ms')
    out={}
    for arm in ('A','B'):
        rows={s:{'status':'NOT_FETCHED_OR_INVALID',**{k:None for k in fields},
                 'matching_engine_cts':'UNKNOWN_REST_NOT_DOCUMENTED','body_bytes':None} for s in sorted(SYMBOLS)}
        valid=set();initializers={}
        for (receipt_arm,url),r in broker.receipts.items():
            if receipt_arm!=arm or '/api/v1/contract/depth/' not in url:continue
            sym=urlsplit(url).path.rsplit('/',1)[-1]
            if sym not in rows or sym in valid:raise Hold('DEPTH_TELEMETRY_ROSTER_MISMATCH')
            valid.add(sym);decision=broker.bound.get((arm,url))
            attempts=[x for x in broker.attempt_log if x['arm']==arm and x['url']==url]
            if len(attempts)!=1:raise Hold('DEPTH_TELEMETRY_ATTEMPT_MISMATCH')
            payload_bytes=attempts[0].get('body_bytes')
            if url.endswith('?limit=1000'):
                # Historical initializer must never be counted as decision-fresh REST.
                if arm!='B':raise Hold('PB_INITIALIZER_TELEMETRY_SCOPE')
                x=attempts[0]
                initializers[sym]={'status':'HISTORICAL_INITIALIZER_ONLY','body_bytes':x.get('body_bytes'),
                    'source_system_age_at_body_ms':elapsed(r.source_ms,r.receive_ms),
                    'socket_send_to_full_body_ms':elapsed(r.wire_ms,r.receive_ms),
                    'attempt_to_socket_send_ms':elapsed(r.attempt_ms,r.wire_ms),'decision_eligible':False}
                rows[sym]['status']='HISTORICAL_INITIALIZER_ONLY_NOT_REST_DECISION'
                continue
            rows[sym]={'status':'VALID_REST_SYSTEM_RECEIPT','body_bytes':payload_bytes,
                'system_age_at_body_ms':elapsed(r.source_ms,r.receive_ms),
                'queue_to_attempt_ms':elapsed(r.queue_ms,r.attempt_ms),
                'attempt_to_socket_send_ms':elapsed(r.attempt_ms,r.wire_ms),
                'socket_send_to_full_body_ms':elapsed(r.wire_ms,r.receive_ms),
                'body_to_bound_decision_ms':elapsed(r.receive_ms,decision),
                'system_age_at_bound_decision_ms':elapsed(r.source_ms,decision),
                'matching_engine_cts':'UNKNOWN_REST_NOT_DOCUMENTED'}
        out[arm]={'expected_unique':len(rows),'valid_unique':len(valid),
            'decision_input_rest_unique':len(valid)-len(initializers),
            'source_timestamp_semantics':'REST_SYSTEM_TIMESTAMP_NOT_ENGINE',
            'clock_sync_status':'UNKNOWN_NO_EXCHANGE_OFFSET_WITNESS',
            'http_elapsed_semantics':'SOCKET_SEND_INVOCATION_TO_BODY_COMPLETE_NOT_RTT',
            'bound_decision_semantics':'ACTUAL_ARM_BIND_BEFORE_NATIVE_PARSE_NOT_CREATE',
            'decode_parse_apply_split':'UNKNOWN_NOT_MEASURED_BY_THIS_BROKER',
            'historical_initializers':initializers,'historical_initializer_count':len(initializers),
            'at_body':fresh(rows,'system_age_at_body_ms'),
            'at_bound_decision':fresh(rows,'system_age_at_bound_decision_ms'),
            'distributions':{k:summary(rows,k) for k in fields},
            'rest_decision_body_bytes':{k.replace('_ms','_bytes'):v for k,v in summary(rows,'body_bytes').items()},'by_symbol':rows}
    marks=[(x.get('wire_ms'),x.get('wire_mono')) for x in broker.attempt_log
           if type(x.get('wire_ms')) is int and type(x.get('wire_mono')) in (int,float)]
    local_errors=[round(abs((w2-w1)-1000*(m2-m1)),3) for (w1,m1),(w2,m2) in zip(marks,marks[1:])
                  if m2>=m1]
    return {'arms':out,'local_clock_consistency':{'observed_adjacent_send_pairs':len(local_errors),
        'max_wall_minus_monotonic_delta_ms':max(local_errors) if local_errors else None,
        'semantics':'LOCAL_WALL_MONOTONIC_DELTA_ONLY_NOT_EXCHANGE_SYNC'}}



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
    from alfa_jit_live_transport import Broker,Hold as TransportHold
    from ops.alfa_mexc_pb_depth_off import Hold as PBHold
    memory=load_memory(checkpoint/"state"/"multi_scanner_memory.json")
    state=json.loads((checkpoint/"state"/"multi_scanner_state.json").read_text())
    events=json.loads((checkpoint/"state"/"multi_scanner_events.json").read_text())
    require(archive_health(memory,checkpoint/"state"/"research_archive",verify=True)["status"]=="OK","ARCHIVE_INCOMPLETE")
    before=adapter.digest(memory)
    policy=adapter.verify_checkpoint_and_policy(memory,state,events,args.policy_sha256,args.code_head,args.checkpoint_head)
    # Exact one-shot owner/event grant happens before even constructing a broker.
    one_shot=adapter.authorize_one_shot_read_only(policy)
    with adapter.sealed_entrypoint(policy,one_shot=one_shot):
        plan=adapter.plan_common_frame(memory,state,policy)
        broker=Broker(plan.urls,optional_urls=plan.optional_urls)
        try:
            frame=adapter.capture_common_native_frame(plan,memory,policy,broker)
            require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
            paired=adapter.run_native_pair(frame,memory,policy,plan,broker,pb_priority=PB_PROOF_MODE)
        except (adapter.Hold,TransportHold,PBHold,ValueError) as exc:
            reason=str(exc)
            paired={'status':reason if re.fullmatch(r'[A-Z0-9_]{1,96}',reason) else 'NATIVE_PB_PROOF_HOLD'}
        finally:
            require(adapter.digest(memory)==before and checkpoint_files(checkpoint)==initial,"CHECKPOINT_MUTATED")
        # Emit only safe aggregate result. No raw candidate/market/ledger data.
        result={'status':paired['status'],'native_admission':None,'actual_performance':'NOT_EVALUATED'}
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
                production='UNCHANGED',exchange_execution='UNKNOWN',real_orders=0,persistent_mutations=0,
                broker_stop=broker.stop,unique_rest_seed_snapshot_metrics=unique_depth_snapshot_metrics(broker),
                PB_initializer_attempts=[{'status':x['result'],'body_bytes':x.get('body_bytes'),
                    'socket_send_to_full_body_ms':x['receive_ms']-x['wire_ms'] if type(x.get('receive_ms')) is int and type(x.get('wire_ms')) is int and x['receive_ms']>=x['wire_ms'] else None}
                    for x in broker.attempt_log if x['arm']=='B' and x['url'].endswith('?limit=1000')])
        return result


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
