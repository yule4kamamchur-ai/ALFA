"""Ephemeral source receipt for detached native DNA replay, never a second scan.

Only already-loaded ordinary primary state/inputs/flow/actual transfer rows.
Prior book stays in native memory and is hashed after decision on its original
untouched object (ordinary p.update owns the existing deepcopy). No book dump,
no publication of raw inputs. Source capture fail-closed and default OFF.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import time

VERSION='ALFA_NATIVE_DNA_AB_SOURCE_V1'
MAX_FRAME_BYTES=6*1024*1024
FLAG='ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE'
SOURCE_NAME='native-dna-ab-input-v1.json'
META_NAME='native-dna-ab-source-v1.json'
# Ordinary PAPER configuration keys only; never enumerate or copy secrets.
EXTRA_ENV=('ALFA_PAPER_CAT_A_GUARDS','ALFA_CAT_A_RELATIVE_OPPOSED','ALFA_CAT_A_MIN_NET_RR',
           'ALFA_PRIMARY_DEPTH_LAST','ALFA_PAPER_TARGET10','ALFA_PAPER_TARGET10_OBSERVE',
           'ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE','ALFA_ALT_TREND_PAPER_PILOT',
           'ALFA_OWNER_SESSION_RESET','ALFA_OWNER_SESSION_RESET_V2_INTERNAL')
PRIVATE_FLAGS=('ALFA_STAGED_CAPTURE','ALFA_CANDIDATE_AUTO_CAPTURE','ALFA_CANDIDATE_ONLY_CAPTURE',
               'ALFA_AUDITED_NEW_SEGMENT_CAPTURE','ALFA_SHADOW_PREPARE')

def _json_bytes(obj):
    # Dict insertion order is part of the native source. Do not sort keys.
    return json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf-8')

def digest(obj):
    return hashlib.sha256(_json_bytes(obj)).hexdigest()

def _sha(v):
    return type(v) is str and re.fullmatch('[a-f0-9]{40}',v) is not None

def _root():
    raw=os.environ.get('RUNNER_TEMP')
    if not raw:return None
    root=Path(raw)/'alfa-private'
    if root.is_symlink() or not root.is_dir() or not Path(raw).is_absolute():return None
    return root

def _configuration():
    # _paper_environment has already installed this explicitly known profile.
    from alfa_runtime import PROFILE
    keys=sorted(set(PROFILE)|set(EXTRA_ENV))
    env={k:os.environ.get(k) for k in keys}
    if any(v is not None and (type(v) is not str or len(v)>220) for v in env.values()):
        raise ValueError('invalid ordinary profile')
    return env

def _base_status(status,reason=None):
    return dict(version=VERSION,status=status,reason=reason,prior_runtime_sha=None,
                code_build_sha=None,frame_sha256=None,prior_book_sha256=None,
                baseline_receipt_sha256=None,frame_bytes=None,capture_ms=None,seal_ms=None,
                raw_publication=False,book_dump=False)

def before(state,inputs,flow,transfers,allow_new,manual_requests=()):
    """Capture exact input bytes before decision; no extra market read.

    Nothing is written here. Only if explicit ordinary source capture is
    enabled, and bounded exact source material is available. This serializer
    costs time on the hot phase, so its actual measured cost is retained.
    """
    if os.environ.get(FLAG)!='true':return None
    start=time.perf_counter_ns()
    try:
        root=_root();build=os.environ.get('GITHUB_SHA');prior=os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA')
        if root is None or not _sha(build) or not _sha(prior):return _base_status('UNKNOWN','SOURCE_IDENTITY_UNAVAILABLE')
        if any(os.environ.get(k,'false').lower() in ('true','success','1') for k in PRIVATE_FLAGS):
            return _base_status('UNKNOWN','PRIVATE_MODE_NOT_ORDINARY')
        if manual_requests:return _base_status('UNKNOWN','MANUAL_INPUT_NOT_SUPPORTED')
        if type(allow_new) is not bool or type(state) is not dict or type(inputs) is not dict or type(flow) is not dict:
            return _base_status('UNKNOWN','INPUT_TYPE')
        now=state.get('updated_ts')
        if type(now) is not int or now<=0:return _base_status('UNKNOWN','INPUT_CLOCK')
        cfg=_configuration()
        if cfg.get('ALFA_OWNER_SESSION_RESET') not in (None,'false') or cfg.get('ALFA_OWNER_SESSION_RESET_V2_INTERNAL') not in (None,''):
            return _base_status('UNKNOWN','RESET_NOT_SUPPORTED')
        payload=dict(version=VERSION,code_build_sha=build,prior_runtime_sha=prior,
            asof_ts=now,ordinary_profile=cfg,allow_new=allow_new,
            state=state,inputs=inputs,flow=flow,transfers=transfers)
        data=_json_bytes(payload)
        if not 0<len(data)<=MAX_FRAME_BYTES:return _base_status('UNKNOWN','FRAME_CAP')
        # Store immutable bytes; no alias or mutation of native decision inputs.
        return {**_base_status('PREPARED'), 'code_build_sha':build,'prior_runtime_sha':prior,
            'asof_ts':now,'frame_sha256':hashlib.sha256(data).hexdigest(),
            'frame_bytes':len(data),'capture_ms':round((time.perf_counter_ns()-start)/1e6,3),
            '_frame':data,'_root':root}
    except Exception:
        return _base_status('UNKNOWN','CAPTURE_ERROR')

def _exclusive_write(path,data):
    # Runner-local owner directory only. Never append to/rewrite an existing
    # path, follow a symlink, or leak raw source into a public runtime file.
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0)
    fd=os.open(path,flags,0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(data)
        f.flush()

def finish(capture,prior_book,summary):
    """Seal after native decision, before normal primary summary commit.

    prior_book is the untouched original object, not the book native update
    already changed in its existing deepcopy. A digest is sufficient; the
    exact prior book is read from the authorized prior runtime commit later.
    """
    if capture is None:return
    if not isinstance(summary,dict):return
    audit=summary.get('decision_audit')
    if not isinstance(audit,dict):return
    clean={k:v for k,v in capture.items() if not k.startswith('_')}
    if clean.get('status')!='PREPARED':
        audit['native_dna_ab_source']=clean;return
    root=capture['_root'];written=[];seal_start=time.perf_counter_ns()
    try:
        receipt=audit.get('native_dna_ab_receipts')
        if not isinstance(receipt,dict) or receipt.get('asof_ts')!=clean['asof_ts']:
            raise ValueError('native baseline receipt missing')
        if not isinstance(prior_book,dict):raise ValueError('missing prior primary book')
        clean.update(status='SOURCE_STORED_EPHEMERAL',prior_book_sha256=digest(prior_book),
                     baseline_receipt_sha256=digest(receipt))
        path=root/SOURCE_NAME
        _exclusive_write(path,capture['_frame']);written.append(path)
        clean['seal_ms']=round((time.perf_counter_ns()-seal_start)/1e6,3)
        path=root/META_NAME
        _exclusive_write(path,_json_bytes(clean));written.append(path)
        audit['native_dna_ab_source']=clean
    except Exception:
        for path in written:
            try:path.unlink()
            except OSError:pass
        audit['native_dna_ab_source']={**_base_status('UNKNOWN','SOURCE_SEAL_ERROR'),
            'asof_ts':clean.get('asof_ts'),'capture_ms':clean.get('capture_ms')}

def load_exact(root,public_meta,prior_book,actual_baseline):
    """Detached after-persist source validation, never fetch or reconstruct.

    public_meta is the exact committed ordinary state receipt. The caller
    independently reads prior runtime commit's memory and actual baseline
    receipt. Reject unknown/mismatched prior native book instead of replay.
    """
    try:
        if root.is_symlink() or not root.is_dir() or type(public_meta) is not dict:
            return None,'SOURCE_UNAVAILABLE'
        if public_meta.get('status')!='SOURCE_STORED_EPHEMERAL':return None,'SOURCE_UNAVAILABLE'
        fp=root/SOURCE_NAME;mp=root/META_NAME
        if any(p.is_symlink() or not p.is_file() for p in (fp,mp)):return None,'SOURCE_UNAVAILABLE'
        if fp.stat().st_size>MAX_FRAME_BYTES or mp.stat().st_size>8192:return None,'SOURCE_CAP'
        meta=json.loads(mp.read_bytes());data=fp.read_bytes()
        if meta!=public_meta or len(data)!=meta.get('frame_bytes') or hashlib.sha256(data).hexdigest()!=meta.get('frame_sha256'):
            return None,'SOURCE_DIGEST_MISMATCH'
        if digest(prior_book)!=meta.get('prior_book_sha256'):return None,'PRIOR_BOOK_DIGEST_MISMATCH'
        if digest(actual_baseline)!=meta.get('baseline_receipt_sha256'):return None,'BASELINE_DIGEST_MISMATCH'
        frame=json.loads(data)
        if any(frame.get(k)!=meta.get(k) for k in ('code_build_sha','prior_runtime_sha','asof_ts')):
            return None,'SOURCE_IDENTITY_MISMATCH'
        if frame.get('version')!=VERSION or frame.get('state',{}).get('updated_ts')!=meta['asof_ts']:
            return None,'SOURCE_CLOCK_MISMATCH'
        return frame,None
    except (TypeError,ValueError,KeyError,OSError,OverflowError):
        return None,'SOURCE_INVALID'

# The existing ordinary runtime state is the immutable receipt chain, not a
# cloned model account or a new repository. Only bounded hashed decision
# metadata survives this run. Terminal records are never manufactured here.
RUNTIME_KEY='native_dna_ab_replay'
JOURNAL_VERSION='ALFA_NATIVE_DNA_AB_JOURNAL_V1'
JOURNAL_MAX_DECISIONS=128
JOURNAL_MAX_BYTES=512*1024
GENESIS='0'*64

def _digest64(v):
    return type(v) is str and re.fullmatch('[a-f0-9]{64}',v) is not None

def _previous_chain(previous):
    if previous is None:return [],GENESIS
    if not isinstance(previous,dict) or previous.get('version')!=JOURNAL_VERSION:raise ValueError('PRIOR_CHAIN_VERSION')
    rows=previous.get('decisions')
    if not isinstance(rows,list) or len(rows)>JOURNAL_MAX_DECISIONS or len(_json_bytes(rows))>JOURNAL_MAX_BYTES:raise ValueError('PRIOR_CHAIN_CAP')
    head=GENESIS;seen=set()
    for i,r in enumerate(rows,1):
        if not isinstance(r,dict) or r.get('sequence')!=i or r.get('previous_sha256')!=head:raise ValueError('PRIOR_CHAIN_SEQUENCE')
        event=r.get('event_sha256')
        if not _digest64(event) or event in seen:raise ValueError('PRIOR_CHAIN_EVENT')
        seen.add(event)
        d=r.get('record_sha256')
        if not _digest64(d) or digest({k:v for k,v in r.items() if k!='record_sha256'})!=d:raise ValueError('PRIOR_CHAIN_DIGEST')
        head=d
    if previous.get('head_sha256')!=head:raise ValueError('PRIOR_CHAIN_HEAD')
    return list(rows),head

_TERMINAL_STATUSES={
    'A':{'ACTUAL_PAPER_LEDGER_CLOSED','ACTUAL_PAPER_LIMIT_UNFILLED','NO_ADMISSION_AT_FROZEN_DECISION'},
    'B':{'HYPOTHETICAL_NATIVE_MODEL_CLOSED','HYPOTHETICAL_NATIVE_LIMIT_UNFILLED','NO_ADMISSION_AT_FROZEN_DECISION'}}
TERMINAL_MAX_BYTES=256*1024

def _terminal_valid(row,decision):
    arm=row.get('arm');out=row.get('outcome')
    if arm not in _TERMINAL_STATUSES or not isinstance(out,dict) or out.get('status') not in _TERMINAL_STATUSES[arm] or out.get('terminal') is not True or out.get('cost_complete') is not True:return False
    observed=row.get('observed_asof_ts')
    if type(observed) is not int or observed<=0:return False
    if out.get('status')!='NO_ADMISSION_AT_FROZEN_DECISION' and (type(out.get('terminal_ts')) is not int or not 0<out['terminal_ts']<=observed or type(out.get('reason')) is not str or not out['reason']):return False
    place=decision.get('actual_paper_placement' if arm=='A' else 'hypothetical_b_placement')
    if place is None:
        return out.get('status')=='NO_ADMISSION_AT_FROZEN_DECISION' and out.get('net_usdt') is None and out.get('opportunity_net_usdt')==0.
    if out.get('status')=='NO_ADMISSION_AT_FROZEN_DECISION':return False
    if out.get('status').endswith('_UNFILLED'):
        return out.get('net_usdt') is None and out.get('opportunity_net_usdt')==0.
    import math
    return (out.get('strict_observed_m1') is True and type(out.get('net_usdt')) in (int,float)
        and math.isfinite(out['net_usdt']) and out.get('opportunity_net_usdt')==out['net_usdt'])

def _terminals(previous,decisions):
    prior=(previous or {}).get('terminals',[])
    if not isinstance(prior,list) or len(prior)>2*JOURNAL_MAX_DECISIONS or len(_json_bytes(prior))>TERMINAL_MAX_BYTES:raise ValueError('TERMINAL_CHAIN_CAP')
    head=GENESIS;seen=set()
    for i,r in enumerate(prior,1):
        if not isinstance(r,dict) or r.get('sequence')!=i or r.get('previous_sha256')!=head:raise ValueError('TERMINAL_CHAIN_SEQUENCE')
        ev=r.get('event_sha256');key=(ev,r.get('arm'))
        if ev not in decisions or key in seen or not _terminal_valid(r,decisions[ev]):raise ValueError('TERMINAL_CHAIN_ID')
        d=r.get('record_sha256')
        if not _digest64(d) or digest({k:v for k,v in r.items() if k!='record_sha256'})!=d:raise ValueError('TERMINAL_CHAIN_DIGEST')
        head=d;seen.add(key)
    if (previous or {}).get('terminal_head_sha256',GENESIS)!=head:raise ValueError('TERMINAL_CHAIN_HEAD')
    return list(prior),head,seen

def _paired_summary(decisions,terminal):
    a={r['event_sha256']:r['outcome'] for r in terminal if r['arm']=='A'}
    b={r['event_sha256']:r['outcome'] for r in terminal if r['arm']=='B'}
    common=set(a)&set(b)
    complete={ev for ev in common if decisions[ev].get('actual_paper_placement') is not None or decisions[ev].get('hypothetical_b_placement') is not None}
    def stats(rows,closed_status):
        vals=[v['net_usdt'] for ev,v in rows.items() if ev in complete and v['status']==closed_status]
        wins=[v for v in vals if v>0];loss=[v for v in vals if v<0]
        return dict(closed=len(vals),net_usdt=round(sum(vals),8),wr_pct=100*len(wins)/len(vals) if vals else None,
                    pf=sum(wins)/abs(sum(loss)) if loss else None,
                    unfilled=sum(rows[ev]['status'].endswith('_UNFILLED') for ev in complete),
                    no_admission=sum(rows[ev]['status']=='NO_ADMISSION_AT_FROZEN_DECISION' for ev in complete))
    return dict(paired_complete=len(complete),both_no_admission=len(common-complete),
        actual_paper_A=stats(a,'ACTUAL_PAPER_LEDGER_CLOSED'),
        hypothetical_native_B=stats(b,'HYPOTHETICAL_NATIVE_MODEL_CLOSED'))

def append_decisions(previous,result,meta):
    """Enroll each exact native prepared event once; no hypothetical terminal
    completion or prior-revision overwrite. Ordinary Git snapshot is durable.
    """
    rows,head=_previous_chain(previous)
    seen={r['event_sha256'] for r in rows};duplicates=0;omitted=0
    if result.get('status')=='OBSERVED_NATIVE_PAIRED_DECISIONS':
        if (type(result.get('asof_ts')) is not int or result.get('asof_ts')!=meta.get('asof_ts') or
                not all(_digest64(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256')) or
                not all(_sha(meta.get(k)) for k in ('code_build_sha','prior_runtime_sha'))):raise ValueError('DECISION_SOURCE_IDENTITY')
        for decision in result.get('records') or []:
            event=decision.get('event_sha256')
            if (not _digest64(event) or decision.get('paired_complete') is not False or
                    decision.get('terminal_status')!='NOT_EVALUATED'):
                omitted+=1;continue
            if event in seen:duplicates+=1;continue
            record=dict(sequence=len(rows)+1,previous_sha256=head,event_sha256=event,
                asof_ts=result.get('asof_ts'),source={k:meta.get(k) for k in
                    ('code_build_sha','prior_runtime_sha','frame_sha256','prior_book_sha256','baseline_receipt_sha256')},
                decision=decision)
            record['record_sha256']=digest(record)
            if len(rows)>=JOURNAL_MAX_DECISIONS or len(_json_bytes(rows+[record]))>JOURNAL_MAX_BYTES:
                omitted+=1;continue
            rows.append(record);seen.add(event);head=record['record_sha256']
    decisions={r['event_sha256']:r['decision'] for r in rows}
    terminal,terminal_head,terminal_seen=_terminals(previous,decisions)
    if result.get('status')=='OBSERVED_NATIVE_PAIRED_DECISIONS':
        for update in result.get('terminal_updates') or []:
            ev=update.get('event_sha256');key=(ev,update.get('arm'))
            if key in terminal_seen:continue
            if ev not in decisions or not _terminal_valid(update,decisions[ev]):
                omitted+=1;continue
            rr=dict(sequence=len(terminal)+1,previous_sha256=terminal_head,event_sha256=ev,arm=update['arm'],
                observed_asof_ts=update.get('observed_asof_ts'),source_frame_sha256=meta.get('frame_sha256'),outcome=update['outcome'])
            rr['record_sha256']=digest(rr)
            if len(terminal)>=2*JOURNAL_MAX_DECISIONS or len(_json_bytes(terminal+[rr]))>TERMINAL_MAX_BYTES:
                omitted+=1;continue
            terminal.append(rr);terminal_seen.add(key);terminal_head=rr['record_sha256']
    pair=_paired_summary(decisions,terminal)
    report_ready=(previous or {}).get('report_ready_sha256')
    if not report_ready and pair['paired_complete']>=30:report_ready=terminal_head
    counts={k:result.get(k) for k in ('status','reason','asof_ts','known_events_A','known_events_B','common_events','recorded_decisions','unknown_paired_decisions','baseline_actual_placement_count','alternative_hypothetical_placement_count','screen_calls','terminal_unknown')}
    model_started=bool((previous or {}).get('model_epoch_started') or result.get('model_epoch_started'))
    model_delta=(previous or {}).get('model_delta')
    model_source=(previous or {}).get('model_source')
    continuation_status=(previous or {}).get('model_continuity_status','NOT_EVALUATED')
    model_failure=(previous or {}).get('model_failure')
    diagnostic=(previous or {}).get('continuity_privacy_diagnostic')
    candidate_diag=result.get('continuity_privacy_diagnostic')
    if diagnostic is None and isinstance(candidate_diag,dict):
        # Only fixed shaped detached diagnostic receipt, no B model data.
        pd=candidate_diag.get('privacy_diagnostic')
        if (set(candidate_diag)=={'version','status','reason','privacy_diagnostic','asof_ts','frame_sha256','code_build_sha','prior_runtime_sha','historic_continuity_restored'}
                and candidate_diag.get('version')=='DNA_DELTA_PRIVACY_DIAG_V1'
                and candidate_diag.get('asof_ts')==meta.get('asof_ts')
                and candidate_diag.get('frame_sha256')==meta.get('frame_sha256')
                and candidate_diag.get('code_build_sha')==meta.get('code_build_sha')
                and candidate_diag.get('prior_runtime_sha')==meta.get('prior_runtime_sha')
                and candidate_diag.get('historic_continuity_restored') is False
                and candidate_diag.get('status') in ('READY_EXACT_MODEL_DELTA','UNKNOWN')
                and candidate_diag.get('reason') in (None,'DELTA_RAW_SOURCE_SHAPE','DELTA_FORBIDDEN_PATH','DELTA_VALUE_CAP','DELTA_VALUE_DEPTH','DELTA_VALUE_SHAPE','DELTA_OP_CAP','DELTA_BYTE_CAP','DELTA_PATH','DELTA_PATH_DEPTH','DELTA_RESTORE_MISMATCH','DELTA_SCOPE_UNKNOWN','BOOK_SHAPE','DELTA_SOURCE_IDENTITY_UNKNOWN','DELTA_SOURCE_OR_CAP_UNKNOWN','DETACHED_DIAGNOSTIC_INCOMPLETE')
                and (pd is None or (isinstance(pd,dict) and set(pd)=={'kind','path_class','structure_sha256'}
                                and pd['kind'] in ('RAW_CONTAINER_PATH','RAW_CONTAINER_VALUE','RAW_OHLC_DICT','RAW_TRADE_DICT','RAW_TIMESTAMP_PRICE_TUPLE','DISPLAY_MARKET_COUNTER_SCHEMA')
                                and pd['path_class'] in ('DISPLAY_MARKET_COUNTER','OTHER_REVIEWED_SLOT','_v167_slots','_v168_asof','admissions','archived','archived_last_closed_ts','cat_a_counts','cat_a_cycle','cat_a_rejections','consumed_signals','cycles','last_run_ts','last_summary','mdd','peak','started_ts','v168_probe_history','v168_probe_seen','v168_probe_unfilled','v168_probes','v168_quota_cancelled_total','v1712_restore_cancelled','v1718_archived_asset_stats','v178_pairs','v176_gate','v175_pressure','v172_capital','v179_contexts','v180_rehabilitation')
                                and _digest64(pd['structure_sha256'])))):
            diagnostic=candidate_diag
    cap_receipt=(previous or {}).get('continuity_cap_diagnostic')
    proposed_cap=result.get('continuity_cap_diagnostic')
    if cap_receipt is None and isinstance(proposed_cap,dict):
        # Reuse the reviewed privacy diagnostic schema and add only bounded,
        # fixed-class operation counts. No paths/values or model delta.
        candidate_diag={k:v for k,v in proposed_cap.items() if k!='operation_diagnostic'}
        if candidate_diag.get('version')=='DNA_DELTA_CAP_DIAG_V1':
            candidate_diag['version']='DNA_DELTA_PRIVACY_DIAG_V1'
            pd=candidate_diag.get('privacy_diagnostic')
            ops=proposed_cap.get('operation_diagnostic')
            classes={'NATIVE_ROOT_ORDER','DISPLAY_MARKET_COUNTERS','DISPLAY_NATIVE_RECEIPTS','DISPLAY_OTHER','NATIVE_PROBES','NATIVE_PAIRS','NATIVE_ACTIVE','NATIVE_LEDGER','NATIVE_OTHER'}
            valid_ops=(ops is None or (type(ops) is dict and set(ops)=={'observed_operations','histogram','cap_class','compacted_display_rows','prefix_only'}
                and type(ops['observed_operations']) is int and 0<=ops['observed_operations']<=4097
                and type(ops['histogram']) is dict and set(ops['histogram'])<=classes
                and all(type(n) is int and n>=0 for n in ops['histogram'].values())
                and sum(ops['histogram'].values())==ops['observed_operations']
                and (ops['cap_class'] is None or ops['cap_class'] in classes)
                and type(ops['compacted_display_rows']) is int and 0<=ops['compacted_display_rows']<=ops['observed_operations']
                and type(ops['prefix_only']) is bool))
            if valid_ops and candidate_diag.get('status')=='READY_EXACT_MODEL_DELTA':
                valid_ops=ops is not None and ops['cap_class'] is None and ops['prefix_only'] is False and ops['observed_operations']<=256
            if valid_ops and candidate_diag.get('reason')=='DELTA_OP_CAP':
                valid_ops=ops is not None and ops['cap_class'] in classes and ops['observed_operations']>=257
            if (valid_ops and set(candidate_diag)=={'version','status','reason','privacy_diagnostic','asof_ts','frame_sha256','code_build_sha','prior_runtime_sha','historic_continuity_restored'}
                    and candidate_diag.get('version')=='DNA_DELTA_PRIVACY_DIAG_V1'
                    and candidate_diag.get('asof_ts')==meta.get('asof_ts')
                    and candidate_diag.get('frame_sha256')==meta.get('frame_sha256')
                    and candidate_diag.get('code_build_sha')==meta.get('code_build_sha')
                    and candidate_diag.get('prior_runtime_sha')==meta.get('prior_runtime_sha')
                    and candidate_diag.get('historic_continuity_restored') is False
                    and candidate_diag.get('status') in ('READY_EXACT_MODEL_DELTA','UNKNOWN')
                    and candidate_diag.get('reason') in (None,'DELTA_RAW_SOURCE_SHAPE','DELTA_FORBIDDEN_PATH','DELTA_VALUE_CAP','DELTA_VALUE_DEPTH','DELTA_VALUE_SHAPE','DELTA_OP_CAP','DELTA_BYTE_CAP','DELTA_PATH','DELTA_PATH_DEPTH','DELTA_RESTORE_MISMATCH','DELTA_SCOPE_UNKNOWN','BOOK_SHAPE','DELTA_SOURCE_IDENTITY_UNKNOWN','DELTA_SOURCE_OR_CAP_UNKNOWN','DETACHED_DIAGNOSTIC_INCOMPLETE')
                    and (pd is None or (isinstance(pd,dict) and set(pd)=={'kind','path_class','structure_sha256'}
                                    and pd['kind'] in ('RAW_CONTAINER_PATH','RAW_CONTAINER_VALUE','RAW_OHLC_DICT','RAW_TRADE_DICT','RAW_TIMESTAMP_PRICE_TUPLE','DISPLAY_MARKET_COUNTER_SCHEMA')
                                    and pd['path_class'] in ('DISPLAY_MARKET_COUNTER','OTHER_REVIEWED_SLOT','_v167_slots','_v168_asof','admissions','archived','archived_last_closed_ts','cat_a_counts','cat_a_cycle','cat_a_rejections','consumed_signals','cycles','last_run_ts','last_summary','mdd','peak','started_ts','v168_probe_history','v168_probe_seen','v168_probe_unfilled','v168_probes','v168_quota_cancelled_total','v1712_restore_cancelled','v1718_archived_asset_stats','v178_pairs','v176_gate','v175_pressure','v172_capital','v179_contexts','v180_rehabilitation')
                                    and _digest64(pd['structure_sha256'])))):
                cap_receipt=proposed_cap
    prior_delta_sha=(model_delta or {}).get('delta_sha256')
    if result.get('model_epoch_started'):
        next_delta=result.get('model_delta')
        if (isinstance(next_delta,dict) and next_delta.get('status')=='READY_EXACT_MODEL_DELTA'
                and len(_json_bytes(next_delta))<=65536 and
                digest({k:v for k,v in next_delta.items() if k!='delta_sha256'})==next_delta.get('delta_sha256')
                and next_delta.get('anchor_runtime_sha')==meta.get('prior_runtime_sha')
                and next_delta.get('source_frame_sha256')==meta.get('frame_sha256')
                and next_delta.get('nominal_asof')==result.get('asof_ts')):
            model_delta=next_delta
            model_source={k:meta.get(k) for k in ('asof_ts','prior_runtime_sha','frame_sha256','code_build_sha')}
            continuation_status='READY_EXACT_MODEL_DELTA';model_failure=None
        else:
            continuation_status='MODEL_DELTA_UNKNOWN'
            model_failure=(next_delta or {}).get('reason') if isinstance(next_delta,dict) else 'MODEL_DELTA_MISSING'
    elif model_started:
        continuation_status='MODEL_CONTINUITY_HOLD'
    return dict(version=JOURNAL_VERSION,status='HOLD_CAPACITY' if omitted else ('HOLD_MODEL_CONTINUITY' if model_started and continuation_status!='READY_EXACT_MODEL_DELTA' else (result.get('status') or 'UNKNOWN')),
        head_sha256=head,decision_count=len(rows),duplicate_events_this_cycle=duplicates,omitted_this_cycle=omitted,
        **pair,pair_report_threshold=30,terminal_count=len(terminal),terminal_head_sha256=terminal_head,terminals=terminal,
        report_ready_sha256=report_ready,terminal_status='OBSERVED_EXACT_TERMINALS' if terminal else 'PENDING_OR_UNKNOWN',
        model_epoch_started=model_started,model_continuity_status=continuation_status,model_failure=model_failure,
        previous_model_delta_sha256=prior_delta_sha,model_delta=model_delta,model_source=model_source,
        continuity_privacy_diagnostic=diagnostic,continuity_cap_diagnostic=cap_receipt,
        last=counts,decisions=rows)

def after_stage(previous_path,stage_path,state,previous_state):
    """Bounded isolated read-only replay after native stage persistence.

    Never blocks ordinary export on research failure. Only receipt metadata
    goes into the existing state root; native summary/book remain unchanged.
    """
    previous=(previous_state or {}).get(RUNTIME_KEY)
    if os.environ.get(FLAG)!='true':
        if previous is not None:state[RUNTIME_KEY]=previous
        return
    import subprocess,sys
    meta=(state.get('main_summary') or {}).get('decision_audit',{}).get('native_dna_ab_source')
    result=dict(status='HOLD',reason='SOURCE_NOT_STORED')
    stage_start=time.perf_counter_ns()
    root=_root()
    if (root is not None and previous_path is not None and isinstance(meta,dict)
            and meta.get('status')=='SOURCE_STORED_EPHEMERAL'):
        try:
            env={k:os.environ[k] for k in ('RUNNER_TEMP','GITHUB_SHA','ALFA_RESET_PRIOR_RUNTIME_SHA') if k in os.environ}
            call=subprocess.run([sys.executable,'-B','-m','alfa_native_dna_ab_post_persist',str(previous_path),str(stage_path)],
                env=env,capture_output=True,timeout=8,check=True)
            if len(call.stdout)>JOURNAL_MAX_BYTES:raise ValueError('RESULT_CAP')
            result=json.loads(call.stdout)
            if (not isinstance(result,dict) or result.get('version')!='ALFA_NATIVE_DNA_AB_POST_PERSIST_V1'
                    or result.get('source_prior_runtime_sha')!=meta.get('prior_runtime_sha')
                    or result.get('source_frame_sha256')!=meta.get('frame_sha256')):
                raise ValueError('RESULT_IDENTITY')
        except subprocess.TimeoutExpired:
            result=dict(status='HOLD',reason='DETACHED_REPLAY_TIMEOUT')
        except (OSError,ValueError,subprocess.SubprocessError):
            result=dict(status='HOLD',reason='DETACHED_REPLAY_UNAVAILABLE')
        finally:
            # Nothing raw is exported or retained for another process.
            for name in (SOURCE_NAME,META_NAME):
                f=root/name
                try:
                    if not f.is_symlink() and f.is_file():f.unlink()
                except OSError:pass
    if (isinstance(previous,dict) and previous.get('model_epoch_started') is True
            and previous.get('model_failure')=='DELTA_RAW_SOURCE_SHAPE' and previous.get('model_delta') is None
            and previous.get('continuity_privacy_diagnostic') is None
            and isinstance(meta,dict) and meta.get('status')=='SOURCE_STORED_EPHEMERAL'
            and 'continuity_privacy_diagnostic' not in result):
        result['continuity_privacy_diagnostic']=dict(version='DNA_DELTA_PRIVACY_DIAG_V1',
            status='UNKNOWN',reason='DETACHED_DIAGNOSTIC_INCOMPLETE',privacy_diagnostic=None,
            asof_ts=meta.get('asof_ts'),frame_sha256=meta.get('frame_sha256'),
            code_build_sha=meta.get('code_build_sha'),prior_runtime_sha=meta.get('prior_runtime_sha'),
            historic_continuity_restored=False)
    if (isinstance(previous,dict) and previous.get('model_epoch_started') is True
            and previous.get('model_failure')=='DELTA_RAW_SOURCE_SHAPE' and previous.get('model_delta') is None
            and (previous.get('continuity_privacy_diagnostic') or {}).get('reason')=='DELTA_OP_CAP'
            and previous.get('continuity_cap_diagnostic') is None
            and isinstance(meta,dict) and meta.get('status')=='SOURCE_STORED_EPHEMERAL'
            and 'continuity_cap_diagnostic' not in result):
        result['continuity_cap_diagnostic']=dict(version='DNA_DELTA_CAP_DIAG_V1',
            status='UNKNOWN',reason='DETACHED_DIAGNOSTIC_INCOMPLETE',privacy_diagnostic=None,operation_diagnostic=None,
            asof_ts=meta.get('asof_ts'),frame_sha256=meta.get('frame_sha256'),
            code_build_sha=meta.get('code_build_sha'),prior_runtime_sha=meta.get('prior_runtime_sha'),
            historic_continuity_restored=False)
    try:
        state[RUNTIME_KEY]=append_decisions(previous,result,meta or {})
        state[RUNTIME_KEY]['stage_replay_ms']=round((time.perf_counter_ns()-stage_start)/1e6,3)
    except Exception:
        # Never destroy or silently reset an existing valid history.
        if isinstance(previous,dict):state[RUNTIME_KEY]=previous
        else:state[RUNTIME_KEY]=dict(version=JOURNAL_VERSION,status='HOLD_PRIOR_CHAIN',decisions=[],head_sha256=GENESIS,
                                      decision_count=0,paired_complete=0,pair_report_threshold=30)
