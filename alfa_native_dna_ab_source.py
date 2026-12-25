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

# One explicitly authorized prospective boundary. The original failed B
# source is gone. This cannot reset any other journal/epoch or admit a prior
# actual order as an alternative experiment. All old chain records remain.
CENSOR_OLD_HEAD='6c47ef1572a28b3e25519e38a2292ee6da37c94c53822487a78a09b3366fdeb3'
CENSOR_OLD_COUNT=6
CENSOR_CAP_PROOF={
    'asof_ts':1798190024100,
    'frame_sha256':'02cb5664e85156dbc4c86820343fb400a0b328c97d732e3075d58d1ebccad335',
    'code_build_sha':'1f815e9ec5f6de9073bad5a54d64415c8db2e845',
    'prior_runtime_sha':'2a149ba579afdc779c7af9c7c60349971353af10'}
EPOCH_VERSION='ALFA_NATIVE_DNA_AB_EXPLICIT_PROSPECTIVE_EPOCH_V1'
EPOCH_REASON='ORIGINAL_B_SOURCE_LOST_DELTA_RAW_SOURCE_SHAPE'
EPOCH_SOURCE_KEYS=('asof_ts','code_build_sha','prior_runtime_sha','frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256')

def _old_epoch_eligible(previous,rows,head):
    if (type(previous) is not dict or previous.get('model_epoch_transition') is not None
        or previous.get('prospective_epoch_attempt') is not None or head!=CENSOR_OLD_HEAD
        or len(rows)!=CENSOR_OLD_COUNT or previous.get('decision_count')!=CENSOR_OLD_COUNT
        or previous.get('model_epoch_started') is not True or previous.get('model_delta') is not None
        or previous.get('model_failure')!='DELTA_RAW_SOURCE_SHAPE'
        or previous.get('model_continuity_status')!='MODEL_CONTINUITY_HOLD'
        or previous.get('terminal_count')!=0 or previous.get('terminals')!=[]
        or previous.get('terminal_head_sha256')!=GENESIS or previous.get('paired_complete')!=0):return False
    p=previous.get('continuity_privacy_diagnostic');c=previous.get('continuity_cap_diagnostic')
    if (type(p) is not dict or p.get('status')!='UNKNOWN' or p.get('reason')!='DELTA_OP_CAP'
        or p.get('historic_continuity_restored') is not False
        or type(c) is not dict or c.get('status')!='READY_EXACT_MODEL_DELTA'
        or c.get('historic_continuity_restored') is not False
        or any(c.get(k)!=v for k,v in CENSOR_CAP_PROOF.items())):return False
    op=c.get('operation_diagnostic')
    if (type(op) is not dict or op.get('prefix_only') is not False or op.get('cap_class') is not None
        or type(op.get('observed_operations')) is not int or op['observed_operations']>256):return False
    return all(type(r.get('decision')) is dict and r['decision'].get('actual_paper_placement') is None
        and r['decision'].get('hypothetical_b_placement') is None and r['decision'].get('paired_complete') is False
        and r['decision'].get('terminal_status')=='NOT_EVALUATED' for r in rows)

def prospective_epoch_transition(previous,meta,active_count,active_identity_sha256,inherited_event_sha256):
    # A fresh seed is an explicit new cohort, not restoration. Initial actual
    # active portfolio becomes inherited context only, never enrolled as a pair.
    try:
        rows,head=_previous_chain(previous)
        if not _old_epoch_eligible(previous,rows,head):return None
        if (type(meta) is not dict or type(meta.get('asof_ts')) is not int
            or meta['asof_ts']<=CENSOR_CAP_PROOF['asof_ts']
            or not all(_sha(meta.get(k)) for k in ('code_build_sha','prior_runtime_sha'))
            or not all(_digest64(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))
            or type(active_count) is not int or not 0<=active_count<=16 or not _digest64(active_identity_sha256)
            or type(inherited_event_sha256) is not list or len(inherited_event_sha256)!=active_count
            or not all(_digest64(x) for x in inherited_event_sha256)
            or inherited_event_sha256!=sorted(set(inherited_event_sha256))):return None
        body=dict(version=EPOCH_VERSION,reason=EPOCH_REASON,old_head_sha256=head,
            old_decision_count=len(rows),old_event_digest=digest([r['event_sha256'] for r in rows]),
            old_terminal_head_sha256=GENESIS,old_terminal_count=0,
            old_privacy_diagnostic_sha256=digest(previous['continuity_privacy_diagnostic']),
            old_cap_diagnostic_sha256=digest(previous['continuity_cap_diagnostic']),
            fresh_source={k:meta[k] for k in EPOCH_SOURCE_KEYS},initial_actual_active_count=active_count,
            initial_actual_active_identity_sha256=active_identity_sha256,inherited_event_sha256=list(inherited_event_sha256),
            historical_continuity_restored=False,old_decisions_censored=True,global_event_dedup=True)
        return {**body,'epoch_sha256':digest(body)}
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):return None

def _epoch_boundary(marker,rows,privacy=None,cap=None):
    if marker is None:return 0
    if (type(marker) is not dict or set(marker)!={'version','reason','old_head_sha256','old_decision_count','old_event_digest',
            'old_terminal_head_sha256','old_terminal_count','old_privacy_diagnostic_sha256','old_cap_diagnostic_sha256',
            'fresh_source','initial_actual_active_count','initial_actual_active_identity_sha256','inherited_event_sha256','historical_continuity_restored',
            'old_decisions_censored','global_event_dedup','epoch_sha256'} or marker.get('version')!=EPOCH_VERSION
        or marker.get('reason')!=EPOCH_REASON or marker.get('old_head_sha256')!=CENSOR_OLD_HEAD
        or marker.get('old_decision_count')!=CENSOR_OLD_COUNT or len(rows)<CENSOR_OLD_COUNT
        or marker.get('old_terminal_head_sha256')!=GENESIS or marker.get('old_terminal_count')!=0
        or marker.get('historical_continuity_restored') is not False
        or marker.get('old_decisions_censored') is not True or marker.get('global_event_dedup') is not True
        or not _digest64(marker.get('epoch_sha256'))
        or digest({k:v for k,v in marker.items() if k!='epoch_sha256'})!=marker['epoch_sha256']
        or rows[CENSOR_OLD_COUNT-1].get('record_sha256')!=CENSOR_OLD_HEAD
        or digest([r['event_sha256'] for r in rows[:CENSOR_OLD_COUNT]])!=marker.get('old_event_digest')):
        raise ValueError('PROSPECTIVE_EPOCH_BOUNDARY')
    if privacy is None or digest(privacy)!=marker.get('old_privacy_diagnostic_sha256'):raise ValueError('PROSPECTIVE_EPOCH_PRIVACY_PROOF')
    if cap is None or digest(cap)!=marker.get('old_cap_diagnostic_sha256'):raise ValueError('PROSPECTIVE_EPOCH_CAP_PROOF')
    source=marker.get('fresh_source')
    if (type(source) is not dict or set(source)!=set(EPOCH_SOURCE_KEYS)
        or type(source.get('asof_ts')) is not int or source['asof_ts']<=CENSOR_CAP_PROOF['asof_ts']
        or not all(_sha(source.get(k)) for k in ('code_build_sha','prior_runtime_sha'))
        or not all(_digest64(source.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))
        or type(marker.get('initial_actual_active_count')) is not int or not 0<=marker['initial_actual_active_count']<=16
        or not _digest64(marker.get('initial_actual_active_identity_sha256'))
        or type(marker.get('inherited_event_sha256')) is not list or len(marker['inherited_event_sha256'])!=marker['initial_actual_active_count']
        or not all(_digest64(x) for x in marker['inherited_event_sha256'])
        or marker['inherited_event_sha256']!=sorted(set(marker['inherited_event_sha256']))):
        raise ValueError('PROSPECTIVE_EPOCH_SOURCE')
    if any(r.get('event_sha256') in marker['inherited_event_sha256'] for r in rows[CENSOR_OLD_COUNT:]):
        raise ValueError('PROSPECTIVE_EPOCH_INHERITED_EVENT')
    return CENSOR_OLD_COUNT

def _delta_ready(result,meta):
    d=result.get('model_delta')
    return (isinstance(d,dict) and d.get('status')=='READY_EXACT_MODEL_DELTA'
            and len(_json_bytes(d))<=65536 and digest({k:v for k,v in d.items() if k!='delta_sha256'})==d.get('delta_sha256')
            and d.get('build_sha')==meta.get('code_build_sha')
            and d.get('anchor_runtime_sha')==meta.get('prior_runtime_sha')
            and d.get('source_frame_sha256')==meta.get('frame_sha256')
            and d.get('nominal_asof')==result.get('asof_ts')==meta.get('asof_ts'))

def active_epoch_rows(previous):
    rows,_=_previous_chain(previous)
    marker=(previous or {}).get('model_epoch_transition')
    boundary=_epoch_boundary(marker,rows,(previous or {}).get('continuity_privacy_diagnostic'),(previous or {}).get('continuity_cap_diagnostic'))
    return rows[boundary:]

# Retain the actual bounded cause of every ordinary failed model delta.
# Previous code persisted only reason, losing the count/shape receipt when
# the ephemeral raw source was erased.
FAILURE_VERSION='ALFA_NATIVE_DNA_AB_MODEL_FAILURE_V1'
FAILURE_MAX_RECEIPTS=8
FAILURE_CLASSES=frozenset(('NATIVE_ROOT_ORDER','DISPLAY_MARKET_COUNTERS','DISPLAY_NATIVE_RECEIPTS','DISPLAY_OTHER',
    'NATIVE_PROBES','NATIVE_PAIRS','NATIVE_ACTIVE','NATIVE_LEDGER','NATIVE_OTHER'))
FAILURE_REASONS=frozenset(('DELTA_RAW_SOURCE_SHAPE','DELTA_FORBIDDEN_PATH','DELTA_VALUE_CAP','DELTA_VALUE_DEPTH',
    'DELTA_VALUE_SHAPE','DELTA_OP_CAP','DELTA_BYTE_CAP','DELTA_PATH','DELTA_PATH_DEPTH','DELTA_RESTORE_MISMATCH',
    'DELTA_SCOPE_UNKNOWN','BOOK_SHAPE','DELTA_SOURCE_IDENTITY_UNKNOWN','DELTA_SOURCE_OR_CAP_UNKNOWN','MODEL_DELTA_MISSING'))
FAILURE_PRIVACY_CLASSES=frozenset(('DISPLAY_MARKET_COUNTER','OTHER_REVIEWED_SLOT','_v167_slots','_v168_asof','admissions',
    'archived','archived_last_closed_ts','cat_a_counts','cat_a_cycle','cat_a_rejections','consumed_signals','cycles',
    'last_run_ts','last_summary','mdd','peak','started_ts','v168_probe_history','v168_probe_seen','v168_probe_unfilled',
    'v168_probes','v168_quota_cancelled_total','v1712_restore_cancelled','v1718_archived_asset_stats','v178_pairs',
    'v176_gate','v175_pressure','v172_capital','v179_contexts','v180_rehabilitation'))
FAILURE_PRIVACY_KINDS=frozenset(('RAW_CONTAINER_PATH','RAW_CONTAINER_VALUE','RAW_OHLC_DICT','RAW_TRADE_DICT',
    'RAW_TIMESTAMP_PRICE_TUPLE','DISPLAY_MARKET_COUNTER_SCHEMA'))

def _safe_failure_parts(delta):
    d=delta if type(delta) is dict else {}
    reason=d.get('reason')
    reason=reason if type(reason) is str and reason in FAILURE_REASONS else 'MODEL_DELTA_MISSING' if not d else 'DELTA_SOURCE_OR_CAP_UNKNOWN'
    ops=d.get('operation_diagnostic');privacy=d.get('privacy_diagnostic')
    if not (type(ops) is dict and set(ops)=={'observed_operations','histogram','cap_class','compacted_display_rows','prefix_only'}
        and type(ops['observed_operations']) is int and 0<=ops['observed_operations']<=4097
        and type(ops['histogram']) is dict and set(ops['histogram'])<=FAILURE_CLASSES
        and all(type(n) is int and n>=0 for n in ops['histogram'].values())
        and sum(ops['histogram'].values())==ops['observed_operations']
        and (ops['cap_class'] is None or type(ops['cap_class']) is str and ops['cap_class'] in FAILURE_CLASSES)
        and type(ops['compacted_display_rows']) is int and 0<=ops['compacted_display_rows']<=ops['observed_operations']
        and type(ops['prefix_only']) is bool
        and (reason!='DELTA_OP_CAP' or ops['observed_operations']>=257 and ops['cap_class'] in FAILURE_CLASSES)):
        ops=None
    if not (type(privacy) is dict and set(privacy)=={'kind','path_class','structure_sha256'}
        and type(privacy['kind']) is str and privacy['kind'] in FAILURE_PRIVACY_KINDS
        and type(privacy['path_class']) is str and privacy['path_class'] in FAILURE_PRIVACY_CLASSES
        and _digest64(privacy['structure_sha256'])):privacy=None
    return reason,ops,privacy

def _failure_chain(previous):
    rows=(previous or {}).get('model_failure_receipts') or []
    if type(rows) is not list or len(rows)>FAILURE_MAX_RECEIPTS:raise ValueError('MODEL_FAILURE_CHAIN_CAP')
    head=GENESIS
    for i,r in enumerate(rows,1):
        if (type(r) is not dict or r.get('version')!=FAILURE_VERSION or r.get('sequence')!=i
            or r.get('previous_sha256')!=head or not _digest64(r.get('record_sha256'))
            or digest({k:v for k,v in r.items() if k!='record_sha256'})!=r['record_sha256']):
            raise ValueError('MODEL_FAILURE_CHAIN_DIGEST')
        src=r.get('source');reason,op,pd=_safe_failure_parts(r)
        if (set(r)!={'version','sequence','previous_sha256','epoch_sha256','reason','source','immutable_failure_runtime_sha',
                 'last_good_delta_sha256','decision_count_at_failure','operation_diagnostic','privacy_diagnostic',
                 'observed_minimum_operations','diagnostic_status','continuity_broken','failed_model_state_available','record_sha256'}
            or r['reason']!=reason or r['operation_diagnostic']!=op or r['privacy_diagnostic']!=pd
            or (r['epoch_sha256'] is not None and not _digest64(r['epoch_sha256']))
            or type(src) is not dict or set(src)!=set(EPOCH_SOURCE_KEYS)
            or type(src.get('asof_ts')) is not int or not all(_sha(src.get(k)) for k in ('code_build_sha','prior_runtime_sha'))
            or not all(_digest64(src.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))
            or (r['immutable_failure_runtime_sha'] is not None and not _sha(r['immutable_failure_runtime_sha']))
            or (r['last_good_delta_sha256'] is not None and not _digest64(r['last_good_delta_sha256']))
            or type(r['decision_count_at_failure']) is not int or not 0<=r['decision_count_at_failure']<=JOURNAL_MAX_DECISIONS
            or r['continuity_broken'] is not True or r['failed_model_state_available'] is not False
            or r['diagnostic_status'] not in ('OBSERVED_SANITIZED','UNKNOWN_DETAIL_NOT_AVAILABLE','NOT_RETAINED_BY_PREVIOUS_BUILD')
            or (r['observed_minimum_operations'] is not None and (type(r['observed_minimum_operations']) is not int or r['observed_minimum_operations']<257))):
            raise ValueError('MODEL_FAILURE_CHAIN_SCOPE')
        head=r['record_sha256']
    if (previous or {}).get('model_failure_head_sha256',GENESIS)!=head:raise ValueError('MODEL_FAILURE_CHAIN_HEAD')
    return list(rows),head

def _append_failure(rows,head,body):
    if any(r.get('epoch_sha256')==body.get('epoch_sha256') and r.get('source')==body.get('source') for r in rows):
        return rows,head
    if len(rows)>=FAILURE_MAX_RECEIPTS:raise ValueError('MODEL_FAILURE_CHAIN_CAP')
    r=dict(version=FAILURE_VERSION,sequence=len(rows)+1,previous_sha256=head,**body)
    r['record_sha256']=digest(r)
    return rows+[r],r['record_sha256']

def _known_second_epoch_failure(previous,marker,head,count,delta):
    # Exact immutable runtime 81985b... (11:37:51.840), observed in owner
    # control. No missing operation class is fabricated, no history rewritten.
    if (type(marker) is not dict or marker.get('epoch_sha256')!='fbad2b74b036d920b7ae17025d66e06ef73953fa3e4bdd59196478775dde0153'
        or head!='7857ec998a0752f57fd8649103ed5fd727cd6d762508f0dbfdc33e580f2879f0' or count!=12
        or (previous or {}).get('model_failure')!='DELTA_OP_CAP'
        or type(delta) is not dict or delta.get('delta_sha256')!='b6927d7a7eed4552231178a30daee102a32bdf5c03355130b213549df5c68a0c'):
        return None
    return dict(epoch_sha256=marker['epoch_sha256'],reason='DELTA_OP_CAP',
        source={'asof_ts':1798191471840,'code_build_sha':'19cfaf3246336c3331efa8815762bbd456530b25',
            'prior_runtime_sha':'db2aedc8c1eaf7c1e3216c2c6d9002d9f08779d0',
            'frame_sha256':'cb1bd787854ec2ce9d830c95bee4112dc7be1f8c9308e979a95d5e32c536b412',
            'prior_book_sha256':'57e0354366e6dc4c63a034b0c98e965c8bb2c6432dd5568a0bc42714378ae840',
            'baseline_receipt_sha256':'6aa4d99f3d08353cdb3ce025526f24750e41d4967866487cc97dff7ca6ff91ef',
            'actual_depth_report_sha256':'e01a4d7c2ecd2e18c92467f492354648ae0c8d9c3847c7ccf9e29571f52a0b6b'},
        immutable_failure_runtime_sha='81985b39876d6116dba3f2ea5c9e795d0330a06f',last_good_delta_sha256=delta['delta_sha256'],
        decision_count_at_failure=12,operation_diagnostic=None,privacy_diagnostic=None,
        observed_minimum_operations=257,diagnostic_status='NOT_RETAINED_BY_PREVIOUS_BUILD',
        continuity_broken=True,failed_model_state_available=False)

def append_decisions(previous,result,meta):
    """Enroll each exact native prepared event once; no hypothetical terminal
    completion or prior-revision overwrite. Ordinary Git snapshot is durable.
    """
    rows,head=_previous_chain(previous)
    marker=(previous or {}).get('model_epoch_transition')
    boundary=_epoch_boundary(marker,rows,(previous or {}).get('continuity_privacy_diagnostic'),(previous or {}).get('continuity_cap_diagnostic'))
    proposal=result.get('model_epoch_transition')
    attempt=(previous or {}).get('prospective_epoch_attempt')
    if proposal is not None:
        if (marker is not None or type(proposal) is not dict or not _delta_ready(result,meta)
            or result.get('model_epoch_started') is not True or result.get('model_genesis') is not True
            or result.get('status')!='OBSERVED_NATIVE_PAIRED_DECISIONS'):
            raise ValueError('PROSPECTIVE_EPOCH_INVALID_TRANSITION')
        expected=prospective_epoch_transition(previous,meta,proposal.get('initial_actual_active_count'),proposal.get('initial_actual_active_identity_sha256'),proposal.get('inherited_event_sha256'))
        if expected is None or proposal!=expected:raise ValueError('PROSPECTIVE_EPOCH_IDENTITY')
        marker=proposal
        boundary=_epoch_boundary(marker,rows,previous.get('continuity_privacy_diagnostic'),previous.get('continuity_cap_diagnostic'))
    proposed_attempt=result.get('prospective_epoch_attempt')
    if proposed_attempt is not None and attempt is None and marker is None:
        if not _old_epoch_eligible(previous,rows,head) or type(proposed_attempt) is not dict:
            raise ValueError('PROSPECTIVE_EPOCH_ATTEMPT_SCOPE')
        if (set(proposed_attempt)!={'version','status','reason','source','old_head_sha256'}
            or proposed_attempt['version']!=EPOCH_VERSION or proposed_attempt['status']!='HOLD'
            or proposed_attempt['reason'] not in ('PROSPECTIVE_EPOCH_DELTA_UNKNOWN','PROSPECTIVE_EPOCH_NATIVE_INCOMPLETE','PROSPECTIVE_EPOCH_DEPTH_UNKNOWN')
            or proposed_attempt['old_head_sha256']!=head
            or proposed_attempt['source']!={k:meta.get(k) for k in EPOCH_SOURCE_KEYS}
            or not all(_sha(meta.get(k)) for k in ('code_build_sha','prior_runtime_sha'))
            or not all(_digest64(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))
            or type(meta.get('asof_ts')) is not int or meta['asof_ts']<=CENSOR_CAP_PROOF['asof_ts']):
            raise ValueError('PROSPECTIVE_EPOCH_ATTEMPT_IDENTITY')
        attempt=proposed_attempt
    observed=(result.get('status')=='OBSERVED_NATIVE_PAIRED_DECISIONS' and (marker is None or _delta_ready(result,meta)))
    inherited=set(marker['inherited_event_sha256']) if marker is not None else set()
    seen={r['event_sha256'] for r in rows};duplicates=0;omitted=0;inherited_excluded=0
    if observed:
        if (type(result.get('asof_ts')) is not int or result.get('asof_ts')!=meta.get('asof_ts') or
                not all(_digest64(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256')) or
                (marker is not None and (not _digest64(meta.get('actual_depth_report_sha256'))
                    or result.get('actual_depth_report_sha256')!=meta.get('actual_depth_report_sha256')
                    or result.get('depth_a_status')!='EXACT_ACTUAL_WALL_PROOF'
                    or result.get('depth_b_status') not in ('B_NO_FINAL_ATTEMPT','B_EXACT_A_WALL_MATCH'))) or
                not all(_sha(meta.get(k)) for k in ('code_build_sha','prior_runtime_sha'))):raise ValueError('DECISION_SOURCE_IDENTITY')
        for decision in result.get('records') or []:
            event=decision.get('event_sha256')
            if (not _digest64(event) or decision.get('paired_complete') is not False or
                    decision.get('terminal_status')!='NOT_EVALUATED'):
                omitted+=1;continue
            if event in inherited:inherited_excluded+=1;continue
            if event in seen:duplicates+=1;continue
            record=dict(sequence=len(rows)+1,previous_sha256=head,event_sha256=event,
                asof_ts=result.get('asof_ts'),source={k:meta.get(k) for k in
                    ('code_build_sha','prior_runtime_sha','frame_sha256','prior_book_sha256','baseline_receipt_sha256')},
                decision=decision)
            if marker is not None:record['source']['actual_depth_report_sha256']=meta['actual_depth_report_sha256']
            record['record_sha256']=digest(record)
            if len(rows)>=JOURNAL_MAX_DECISIONS or len(_json_bytes(rows+[record]))>JOURNAL_MAX_BYTES:
                omitted+=1;continue
            rows.append(record);seen.add(event);head=record['record_sha256']
    decisions={r['event_sha256']:r['decision'] for r in rows}
    terminal,terminal_head,terminal_seen=_terminals(previous,decisions)
    censored={r['event_sha256'] for r in rows[:boundary]}
    if any(r['event_sha256'] in censored or r['event_sha256'] in inherited for r in terminal):raise ValueError('CENSORED_TERMINAL_CHAIN')
    if observed:
        for update in result.get('terminal_updates') or []:
            ev=update.get('event_sha256');key=(ev,update.get('arm'))
            if ev in censored or ev in inherited:raise ValueError('CENSORED_TERMINAL_ATTEMPT')
            if key in terminal_seen:continue
            if ev not in decisions or not _terminal_valid(update,decisions[ev]):
                omitted+=1;continue
            rr=dict(sequence=len(terminal)+1,previous_sha256=terminal_head,event_sha256=ev,arm=update['arm'],
                observed_asof_ts=update.get('observed_asof_ts'),source_frame_sha256=meta.get('frame_sha256'),outcome=update['outcome'])
            rr['record_sha256']=digest(rr)
            if len(terminal)>=2*JOURNAL_MAX_DECISIONS or len(_json_bytes(terminal+[rr]))>TERMINAL_MAX_BYTES:
                omitted+=1;continue
            terminal.append(rr);terminal_seen.add(key);terminal_head=rr['record_sha256']
    active_decisions={ev:d for ev,d in decisions.items() if ev not in censored}
    pair=_paired_summary(active_decisions,terminal)
    report_ready=(previous or {}).get('report_ready_sha256')
    counts={k:result.get(k) for k in ('status','reason','asof_ts','known_events_A','known_events_B','common_events','recorded_decisions','unknown_paired_decisions','baseline_actual_placement_count','alternative_hypothetical_placement_count','screen_calls','terminal_unknown','depth_a_status','depth_b_status','depth_a_attempts','depth_b_attempts','actual_depth_report_sha256')}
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
    failures,failure_head=_failure_chain(previous)
    historical=_known_second_epoch_failure(previous,marker,head,len(rows),model_delta)
    if historical is not None:failures,failure_head=_append_failure(failures,failure_head,historical)
    if result.get('model_epoch_started'):
        next_delta=result.get('model_delta')
        if _delta_ready(result,meta):
            model_delta=next_delta
            model_source={k:meta.get(k) for k in ('asof_ts','prior_runtime_sha','frame_sha256','code_build_sha')}
            continuation_status='READY_EXACT_MODEL_DELTA';model_failure=None
        else:
            continuation_status='MODEL_DELTA_UNKNOWN'
            reason,ops,privacy=_safe_failure_parts(next_delta)
            model_failure=reason
            if (type(meta.get('asof_ts')) is int
                and all(_sha(meta.get(k)) for k in ('code_build_sha','prior_runtime_sha'))
                and all(_digest64(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))):
                body=dict(epoch_sha256=marker['epoch_sha256'] if marker is not None else None,reason=reason,
                    source={k:meta[k] for k in EPOCH_SOURCE_KEYS},immutable_failure_runtime_sha=None,last_good_delta_sha256=prior_delta_sha,
                    decision_count_at_failure=len(rows),operation_diagnostic=ops,privacy_diagnostic=privacy,
                    observed_minimum_operations=(ops['observed_operations'] if ops is not None else 257) if reason=='DELTA_OP_CAP' else None,
                    diagnostic_status='OBSERVED_SANITIZED' if ops is not None or privacy is not None else 'UNKNOWN_DETAIL_NOT_AVAILABLE',
                    continuity_broken=True,failed_model_state_available=False)
                failures,failure_head=_append_failure(failures,failure_head,body)
    elif model_started:
        continuation_status='MODEL_CONTINUITY_HOLD'
    ready_receipts=[]
    if marker is not None:
        if continuation_status=='READY_EXACT_MODEL_DELTA' and observed:
            prior_ready=(previous or {}).get('prospective_ready_receipts') or []
            if type(prior_ready) is not list or len(prior_ready)>3:raise ValueError('PROSPECTIVE_READY_CHAIN')
            if proposal is not None:prior_ready=[]
            elif not prior_ready or prior_ready[-1].get('delta_sha256')!=prior_delta_sha:
                raise ValueError('PROSPECTIVE_READY_GAP')
            if any(type(r) is not dict or set(r)!={'epoch_sha256','asof_ts','code_build_sha','prior_runtime_sha','frame_sha256','actual_depth_report_sha256','delta_sha256'}
                    or r.get('epoch_sha256')!=marker['epoch_sha256']
                    or not _digest64(r.get('delta_sha256')) or not _digest64(r.get('frame_sha256')) or not _digest64(r.get('actual_depth_report_sha256'))
                    or not _sha(r.get('code_build_sha')) or not _sha(r.get('prior_runtime_sha')) or type(r.get('asof_ts')) is not int for r in prior_ready):
                raise ValueError('PROSPECTIVE_READY_PROOF')
            if prior_ready and (any(r['code_build_sha']!=meta['code_build_sha'] for r in prior_ready)
                    or any(a['asof_ts']>=b['asof_ts'] for a,b in zip(prior_ready,prior_ready[1:]))
                    or prior_ready[-1]['asof_ts']>=meta['asof_ts']
                    or any(len({r[k] for r in prior_ready})!=len(prior_ready) for k in ('prior_runtime_sha','frame_sha256','delta_sha256'))
                    or any(meta[k] in {r[k] for r in prior_ready} for k in ('prior_runtime_sha','frame_sha256'))
                    or model_delta['delta_sha256'] in {r['delta_sha256'] for r in prior_ready}):
                raise ValueError('PROSPECTIVE_READY_ORDER')
            if prior_ready and len(prior_ready)<3 and any(prior_ready[0][k]!=marker['fresh_source'][k] for k in
                    ('asof_ts','code_build_sha','prior_runtime_sha','frame_sha256','actual_depth_report_sha256')):
                raise ValueError('PROSPECTIVE_READY_GENESIS')
            ready_receipts=(prior_ready+[dict(epoch_sha256=marker['epoch_sha256'],asof_ts=meta['asof_ts'],
                code_build_sha=meta['code_build_sha'],prior_runtime_sha=meta['prior_runtime_sha'],
                frame_sha256=meta['frame_sha256'],actual_depth_report_sha256=meta['actual_depth_report_sha256'],delta_sha256=model_delta['delta_sha256'])])[-3:]
    if not report_ready and pair['paired_complete']>=30 and (marker is None or len(ready_receipts)==3):report_ready=terminal_head
    return dict(version=JOURNAL_VERSION,status='HOLD_CAPACITY' if omitted else ('HOLD_MODEL_CONTINUITY' if model_started and continuation_status!='READY_EXACT_MODEL_DELTA' else (result.get('status') or 'UNKNOWN')),
        head_sha256=head,decision_count=len(rows),duplicate_events_this_cycle=duplicates,omitted_this_cycle=omitted,
        inherited_event_exclusions_this_cycle=inherited_excluded,
        **pair,pair_report_threshold=30,terminal_count=len(terminal),terminal_head_sha256=terminal_head,terminals=terminal,
        report_ready_sha256=report_ready,terminal_status='OBSERVED_EXACT_TERMINALS' if terminal else 'PENDING_OR_UNKNOWN',
        model_epoch_started=model_started,model_continuity_status=continuation_status,model_failure=model_failure,
        previous_model_delta_sha256=prior_delta_sha,model_delta=model_delta,model_source=model_source,
        continuity_privacy_diagnostic=diagnostic,continuity_cap_diagnostic=cap_receipt,
        model_epoch_transition=marker,prospective_epoch_attempt=attempt,
        model_failure_receipts=failures,model_failure_head_sha256=failure_head,model_failure_receipt_count=len(failures),
        censored_old_decision_count=boundary,prospective_decision_count=len(active_decisions) if marker is not None else 0,
        prospective_ready_receipts=ready_receipts,prospective_consecutive_ready=len(ready_receipts),
        prospective_three_cycle_ready=len(ready_receipts)==3,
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
    depth=(state.get('main_summary') or {}).get('primary_depth_final_gate')
    if isinstance(meta,dict) and isinstance(depth,dict):
        meta={**meta,'actual_depth_report_sha256':digest(depth)}
    result=dict(status='HOLD',reason='SOURCE_NOT_STORED')
    stage_start=time.perf_counter_ns()
    root=_root()
    # No new epoch from old HOLD. Only provider-bound owner input can create
    # one new prospective V2 scope. Subsequent ordinary runs may continue its
    # exact durable marker, never initiate or retry a failed attempt.
    import alfa_native_dna_ab_v2_scope as v2
    owner_context=v2.owner_launch_context(previous)
    continuation=v2.continuation_context(previous)
    context=owner_context if owner_context is not None else continuation
    if owner_context is not None and owner_context.get('mode')=='REFUSED' and owner_context.get('unauthorized') is not True and continuation is not None:
        context=continuation if continuation.get('mode')=='CONTINUE' else dict(mode='HOLD')
        if context.get('mode')=='CONTINUE':
            # Duplicate permit request does not trigger another replay/epoch.
            try:state[RUNTIME_KEY]=v2.force_hold(previous,context,{'code_build_sha':os.environ.get('GITHUB_SHA'),'prior_runtime_sha':os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA'),**(meta or {})},'V2_CONTINUITY_HOLD')
            except Exception:state[RUNTIME_KEY]={**previous,'v2_launch_refusal':dict(status='HOLD_PRIOR_CHAIN',continuity_broken=True)}
            context=dict(mode='HOLD',already_handled=True)
    if context is not None and context.get('mode') in ('REFUSED','HOLD'):
        if not context.get('already_handled'):
            state[RUNTIME_KEY]=dict(previous or {})
            if context['mode']=='REFUSED' and context.get('unauthorized') is not True:
                marker=dict(status='HOLD_OWNER_PERMIT',reason=context['reason'],continuity_broken=context.get('fatal') is True)
                if context.get('fatal') is True:
                    # New successor attempt failed before a usable epoch.
                    # Preserve immutable previous refusal proof; never retry.
                    for key in ('attempted_scope_sha256','prior_denied_scope_proof_sha256'):
                        if _digest64(context.get(key)):marker[key]=context[key]
                    earlier=(previous or {}).get('v2_launch_refusal')
                    if isinstance(earlier,dict):marker['previous_refusal_sha256']=digest(earlier)
                state[RUNTIME_KEY]['v2_launch_refusal']=marker
        if root is not None:
            # Separate owner-bound OFF proof can retain this already acquired
            # exact source only when original B HOLD would delete it. No
            # native state/journal mutation or second scan/A here.
            if (root/'shared-off-one-shot-v1').is_dir():
                try:
                    from alfa_shared_off_scope import retain_from_ordinary
                    retain_from_ordinary(root,state,previous,context,owner_context)
                except Exception:pass
            for name in (SOURCE_NAME,META_NAME):
                f=root/name
                try:
                    if not f.is_symlink() and f.is_file():f.unlink()
                except OSError:pass
        return
    if context is not None:
        # Preserve permit consumption when a valid attempt cannot seal source.
        if not isinstance(meta,dict):meta={}
        meta={'code_build_sha':os.environ.get('GITHUB_SHA'),'prior_runtime_sha':os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA'),**meta}
    if (root is not None and previous_path is not None and isinstance(meta,dict)
            and meta.get('status')=='SOURCE_STORED_EPHEMERAL'):
        try:
            env={k:os.environ[k] for k in ('RUNNER_TEMP','GITHUB_SHA','ALFA_RESET_PRIOR_RUNTIME_SHA') if k in os.environ}
            args=[sys.executable,'-B','-m','alfa_native_dna_ab_post_persist',str(previous_path),str(stage_path)]
            if context is not None:args.append('--v2-owner-context')
            request_input={'input':_json_bytes(context)} if context is not None else {}
            call=subprocess.run(args,env=env,capture_output=True,timeout=8,check=True,**request_input)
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
    if context is not None:
        # Clean both fixed ephemeral source files even when the stage/source
        # was incomplete and the child never ran. No raw retain on V2 HOLD.
        if root is not None:
            for name in (SOURCE_NAME,META_NAME):
                f=root/name
                try:
                    if not f.is_symlink() and f.is_file():f.unlink()
                except OSError:pass
        try:
            state[RUNTIME_KEY]=v2.append(previous,result,meta or {},context)
        except Exception:
            try:state[RUNTIME_KEY]=v2.force_hold(previous,context,meta or {},'V2_CONTINUITY_HOLD')
            except Exception:
                state[RUNTIME_KEY]={**previous,'v2_launch_refusal':dict(status='HOLD_PRIOR_CHAIN',continuity_broken=True)}
        if isinstance(state[RUNTIME_KEY].get(v2.KEY),dict):
            record=state[RUNTIME_KEY][v2.KEY]
            if v2._verified(record):
                body={k:v for k,v in record.items() if k!='record_sha256'}
                body['stage_replay_ms']=round((time.perf_counter_ns()-stage_start)/1e6,3)
                state[RUNTIME_KEY][v2.KEY]=v2._signed(body)
        # No V1 update, state reseed, or normal fallback from this branch.
        return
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
    # An eligible, one-time transition whose staged subprocess could not
    # return any proof is explicitly attempted/HOLD, never silently retried.
    if ((result.get('status')!='OBSERVED_NATIVE_PAIRED_DECISIONS' or result.get('model_epoch_transition') is None)
            and result.get('prospective_epoch_attempt') is None
            and isinstance(meta,dict) and meta.get('status')=='SOURCE_STORED_EPHEMERAL'
            and meta.get('actual_depth_report_sha256') is not None and isinstance(depth,dict)
            and depth.get('status')=='OBSERVED' and isinstance(previous,dict)):
        try:
            old_rows,old_head=_previous_chain(previous)
            if _old_epoch_eligible(previous,old_rows,old_head):
                result['prospective_epoch_attempt']=dict(version=EPOCH_VERSION,status='HOLD',
                    reason=('PROSPECTIVE_EPOCH_DEPTH_UNKNOWN' if str(result.get('reason','')).startswith(('NATIVE_A_DEPTH_','NATIVE_B_DEPTH_')) else 'PROSPECTIVE_EPOCH_NATIVE_INCOMPLETE'),
                    source={k:meta.get(k) for k in EPOCH_SOURCE_KEYS},old_head_sha256=old_head)
        except (TypeError,ValueError,KeyError):pass
    try:
        state[RUNTIME_KEY]=append_decisions(previous,result,meta or {})
        state[RUNTIME_KEY]['stage_replay_ms']=round((time.perf_counter_ns()-stage_start)/1e6,3)
    except Exception:
        # Never destroy or silently reset an existing valid history.
        if isinstance(previous,dict):state[RUNTIME_KEY]=previous
        else:state[RUNTIME_KEY]=dict(version=JOURNAL_VERSION,status='HOLD_PRIOR_CHAIN',decisions=[],head_sha256=GENESIS,
                                      decision_count=0,paired_complete=0,pair_report_threshold=30)
