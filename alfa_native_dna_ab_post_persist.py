"""Detached after-persist native DNA A/B, exact stored input only.

Never invokes a scanner, fetches a market, writes a PAPER book, or enables
private transport. B is an owned native-model replay, never an actual trade.
Only verified baseline parity and independently captured native gate receipts
can produce a paired decision. Terminal outcomes remain pending/unknown until
exact chronological ledger evidence is joined; no 30-pair claim here.
"""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
import hashlib,json,os,re,sys
from unittest.mock import patch
import alfa_native_dna_ab_source as source
import alfa_native_dna_ab_receipts as public_ab
import alfa_candidate_receipts_v2 as receipts
import alfa_decision_audit as audit
import alfa_dna_native_replay_receipts as native
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_storage_v17181 as storage
from mexc_storage_v1716 import archival_cycle

VERSION='ALFA_NATIVE_DNA_AB_POST_PERSIST_V1'
MAX_EVENTS=64
MAX_GIT_BYTES=64*1024*1024
UNKNOWN='UNKNOWN'

def _hold(reason,**extra):
    return dict(version=VERSION,status='HOLD',reason=reason,paired_complete=0,
                pair_report_threshold=30,actual_realised_from_counterfactual=False,**extra)

def _blocked_network(*args,**kwargs):
    raise RuntimeError('DETACHED_REPLAY_NETWORK_FORBIDDEN')

def _allowed_env(frame):
    from alfa_runtime import PROFILE
    cfg=frame.get('ordinary_profile')
    if not isinstance(cfg,dict) or set(cfg)!=set(PROFILE)|set(source.EXTRA_ENV):raise ValueError('CONFIG_SCOPE')
    if any(v is not None and (type(v) is not str or len(v)>220) for v in cfg.values()):raise ValueError('CONFIG_TYPE')
    if cfg.get('ALFA_PAPER_TARGET10')!='false' or cfg.get('ALFA_OWNER_SESSION_RESET') not in (None,'false') or cfg.get('ALFA_OWNER_SESSION_RESET_V2_INTERNAL') not in (None,''):
        raise ValueError('NOT_ORDINARY_PRIMARY')
    if not re.fullmatch('[a-f0-9]{40}',frame.get('code_build_sha','')):raise ValueError('BUILD_IDENTITY')
    return {**{k:v for k,v in cfg.items() if v is not None},'GITHUB_SHA':frame['code_build_sha'],source.FLAG:'false'}

@archival_cycle
def _arm(frame,prior_book,alternative=False):
    """Native decision on independently owned copies, no persist/actual orders."""
    now=frame['asof_ts'];b=deepcopy(prior_book);screens=[]
    original=p.dna.displaced
    def displaced(c,series,zones,when,**kwargs):
        if kwargs or when!=now:raise ValueError('UNEXPECTED_REPLAY_SCOPE')
        r={}
        if alternative:
            result=native.native_reachability_displaced(original,c,series,zones,when,r)
        else:
            result=original(c,series,zones,when)
            r['status']='NATIVE_UNCHANGED_BASELINE'
        r['event_sha256']=_event_hash((prior_book.get(p.paper_session.KEY) or {}).get('id'),c)
        r['native_level_count']=len(result[0]);r['native_reason']=str(result[1])[:220]
        screens.append(r)
        return result
    env=_allowed_env(frame)
    with patch.dict(os.environ,env,clear=True),patch('socket.socket',side_effect=_blocked_network),            patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),            audit.capture_private() as trace,receipts.capture() as scope:
        with patch.object(p.dna,'displaced',side_effect=displaced):
            summary=p.update(sc,b,deepcopy(frame['state']),deepcopy(frame['inputs']),
                deepcopy(frame['transfers']),allow_new=frame['allow_new'],flow=deepcopy(frame['flow']))
        if not (scope.get('finished') is True and scope.get('failed') is False and len(trace)==2
                and trace[0].get('version')==audit.VERSION and trace[1].get('version')==receipts.VERSION
                and trace[1].get('status')=='OBSERVED'):
            raise ValueError('NATIVE_GATE_RECEIPT_INCOMPLETE')
        rows=trace[1]['rows'];receipts.validate(rows,trace[0]['targets'],now)
        actual=native.capture_native_placements(prior_book,b,now)
    if summary.get('mode')!='PAPER_SEPARATE_ACCOUNT' or actual.get('status')!='OBSERVED_NATIVE_PLACEMENTS':
        raise ValueError('NATIVE_ARM_NOT_OBSERVED')
    return dict(book=b,summary=summary,trace=trace[0],gate_rows=rows,placements=actual,screens=screens)

def _event_hash(session,identity):
    return public_ab._event(identity,session)

def _gate_groups(arm,session):
    grouped={}
    unknown=0
    for r in arm['gate_rows']:
        ident=r.get('identity') or {};ev=_event_hash(session,ident)
        if ev is None or r.get('variant_id') is None:
            unknown+=1;continue
        # Keep exact native stage/cost receipt in RAM; output only a digest
        # of the complete per-event receipt and bounded summary counts.
        grouped.setdefault(ev,[]).append(r)
    out={}
    for ev,rows in grouped.items():
        selected=[r for r in rows if r['stages'][-1]]
        digest=receipts.hashval(rows)
        out[ev]=dict(native_gate_rows=len(rows),native_gate_receipt_sha256=digest,
            final_funded_rows=sum(r['funded']['phase']=='ACTUAL_FINAL' for r in rows),
            selected=len(selected),selected_variant_sha256=selected[0]['variant_id'] if len(selected)==1 else None,
            statuses={reason:sum(r['outcome']==reason for r in rows) for reason in sorted({r['outcome'] for r in rows})})
    return out,unknown

def _placements_map(arm,session):
    out={}
    for item in arm['placements']['placements']:
        if item.get('status')!='NATIVE_PLACEMENT_OBSERVED':raise ValueError('PLACEMENT_UNKNOWN')
        ev=_event_hash(session,item['identity'])
        if ev is None or ev in out:raise ValueError('PLACEMENT_IDENTITY_UNKNOWN')
        out[ev]=item
    return out

def _safe_placement(item,model):
    if item is None:return None
    return dict(status='DETACHED_MODEL_PLACEMENT' if model else 'EXACT_ACTUAL_PAPER_PLACEMENT',
        identity_sha256=item['identity_sha256'],witness_sha256=item['witness_sha256'],
        economics=item['economics'],phase=item['phase'],expires_ts=item['expires_ts'],
        execution_confirmed=False)

def evaluate(frame,prior_book,actual_book,actual_baseline):
    try:
        now=frame['asof_ts'];session=(prior_book.get(p.paper_session.KEY) or {}).get('id')
        if not isinstance(session,str) or not session:return _hold('SESSION_UNKNOWN')
        a=_arm(frame,prior_book,False)
        live_digest=source.digest(actual_baseline)
        replay_receipt=a['summary'].get('decision_audit',{}).get('native_dna_ab_receipts')
        if source.digest(replay_receipt)!=live_digest:return _hold('BASELINE_RECEIPT_PARITY_MISMATCH')
        with patch.dict(os.environ,_allowed_env(frame),clear=True):
            actual=native.capture_native_placements(prior_book,actual_book,now)
        if actual.get('status')!='OBSERVED_NATIVE_PLACEMENTS' or actual!=a['placements']:
            return _hold('BASELINE_NATIVE_PLACEMENT_PARITY_MISMATCH')
        b=_arm(frame,prior_book,True)
        ga,ua=_gate_groups(a,session);gb,ub=_gate_groups(b,session)
        pa,pb=_placements_map(a,session),_placements_map(b,session)
        rows=[];unknown=0
        pre_a,pre_b={},{}
        for arm,group in ((a,pre_a),(b,pre_b)):
            for s in arm['screens']:
                if s.get('event_sha256') is not None:group.setdefault(s['event_sha256'],[]).append(s)
        both=sorted(set(pre_a)&set(pre_b))
        for ev in both[:MAX_EVENTS]:
            ap=pa.get(ev);bp=pb.get(ev)
            screen_rows=pre_b[ev]
            # Enrollment starts from native prepared DNA event identity, not
            # whether A happened to reach the pool. A truly empty native
            # level set is a distinct known no-variant, not a filled order.
            x,y=ga.get(ev),gb.get(ev)
            for label,item,pre in (('A',x,pre_a[ev]),('B',y,screen_rows)):
                if item is None and all(s['native_level_count']==0 for s in pre):
                    empty=dict(native_gate_rows=0,native_gate_receipt_sha256=receipts.hashval(pre),final_funded_rows=0,selected=0,selected_variant_sha256=None,statuses={'NATIVE_NO_VARIANT':len(pre)})
                    if label=='A':x=empty
                    else:y=empty
            if x is None or y is None:
                unknown+=1;continue
            if not any(s.get('status')=='CONDITIONAL_HISTORICAL_SCREEN' for s in screen_rows) or any(s.get('status') not in ('CONDITIONAL_HISTORICAL_SCREEN','NOT_EVALUATED') for s in screen_rows):
                unknown+=1;continue
            if x['selected']!=int(ap is not None) or y['selected']!=int(bp is not None):
                unknown+=1;continue
            if bp is not None and bp['identity'].get('order_type')=='LIMIT':
                matches=[s for s in b['screens'] if native.placement_ttl_status(s,bp)=='MATCH']
                if len(matches)!=1:
                    unknown+=1;continue
            # Native actual baseline has passed exact persisted parity. B is a
            # hypothetical native pipeline only, even if it selected OPEN.
            rows.append(dict(event_sha256=ev,baseline=x,alternative=y,
                actual_paper_placement=_safe_placement(ap,False),hypothetical_b_placement=_safe_placement(bp,True),
                terminal_status='NOT_EVALUATED',paired_complete=False))
        return dict(version=VERSION,status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=now,
            baseline_receipt_sha256=live_digest,baseline_actual_placement_count=len(pa),
            alternative_hypothetical_placement_count=len(pb),known_events_A=len(pre_a),known_events_B=len(pre_b),
            unknown_identity_rows_A=ua,unknown_identity_rows_B=ub,common_events=len(both),
            recorded_decisions=len(rows),unknown_paired_decisions=unknown,omitted=max(0,len(both)-MAX_EVENTS),
            screen_calls=len(b['screens']),paired_complete=0,pair_report_threshold=30,
            terminal_status='NOT_EVALUATED',actual_realised_from_counterfactual=False,records=rows)
    except Exception as exc:
        # Only fixed known codes, never print native exceptions or raw book.
        allowed={'CONFIG_SCOPE','CONFIG_TYPE','NOT_ORDINARY_PRIMARY','BUILD_IDENTITY','UNEXPECTED_REPLAY_SCOPE','NATIVE_GATE_RECEIPT_INCOMPLETE','PRIVATE_CANDIDATE_V2_HOLD','NATIVE_ARM_NOT_OBSERVED','PLACEMENT_UNKNOWN','PLACEMENT_IDENTITY_UNKNOWN'}
        return _hold(str(exc) if str(exc) in allowed else 'DETACHED_NATIVE_REPLAY_INCOMPLETE')

def _read_json(path,cap=MAX_GIT_BYTES):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>cap:
        raise ValueError('STAGE_FILE')
    return json.loads(path.read_bytes())

def _book(path):
    return storage.unpack_memory(_read_json(path))['parallel_v164']['books'][p.PROFILE]

def main():
    # Local paths only, provided by the ordinary run_one stage after its
    # native state and memory files were written and ledger guard passed.
    try:
        if len(sys.argv)!=3:raise ValueError('STAGE_ARGS')
        prior=Path(sys.argv[1]);stage=Path(sys.argv[2])
        root=Path(os.environ['RUNNER_TEMP'])/'alfa-private'
        snaps=root/'.alfa-state'/'snapshots'
        if (snaps.is_symlink() or prior.parent!=snaps or stage.parent!=snaps or
                prior.is_symlink() or stage.is_symlink() or not prior.is_dir() or not stage.is_dir() or
                not re.fullmatch(r'[0-9]{13}-[0-9a-f]{12}',prior.name) or
                not re.fullmatch(r'[.]stage-[0-9a-f]{32}',stage.name)):
            raise ValueError('STAGE_PATH')
        state=_read_json(stage/'multi_scanner_state.json')
        da=state['main_summary']['decision_audit'];meta=da.get('native_dna_ab_source')
        if (not isinstance(meta,dict) or meta.get('prior_runtime_sha')!=os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA') or
                meta.get('code_build_sha')!=os.environ.get('GITHUB_SHA')):
            raise ValueError('SOURCE_RUNTIME_IDENTITY')
        prior_book=_book(prior/'multi_scanner_memory.json')
        actual=_book(stage/'multi_scanner_memory.json')
        frame,reason=source.load_exact(root,meta,prior_book,da.get('native_dna_ab_receipts'))
        result=_hold(reason) if frame is None else evaluate(frame,prior_book,actual,da['native_dna_ab_receipts'])
        result['source_prior_runtime_sha']=meta['prior_runtime_sha'];result['source_frame_sha256']=meta['frame_sha256']
    except Exception:
        result=_hold('EXACT_STORED_SOURCE_UNAVAILABLE')
    print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    return 0
if __name__=='__main__':
    raise SystemExit(main())
