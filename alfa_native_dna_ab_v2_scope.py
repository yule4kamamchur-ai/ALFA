"""Owner-bound prospective native V2 journal; disabled absent exact workflow permit.

Existing V1 history is immutable. This owns a nested decision/terminal stream
only; never alters PAPER state, asks the exchange, or recovers the lost epochs.
"""
from __future__ import annotations
import json,os,re,time
from pathlib import Path
import alfa_native_dna_ab_source as s

KEY='v2_prospective'
VERSION='ALFA_NATIVE_DNA_AB_V2_PROSPECTIVE_JOURNAL_V1'
PURPOSE='NEW_PROSPECTIVE_V2_ONLY'
INPUT='dna_v2_prospective_permit'
REQUEST_FLAG='ALFA_NATIVE_DNA_V2_REQUESTED'
REPO='yule4kamamchur-ai/ALFA'
REPO_ID='1503999681'
OWNER_ID='286479969'
WORKFLOW=REPO+'/.github/workflows/alfa-paper.yml@refs/heads/main'
CONTRACT='NATIVE_V168_REGENERATED_LAST_SUMMARY_PLACEHOLDER_V1'
DELTA_VERSION='ALFA_DNA_NATIVE_MODEL_DECISION_STATE_DELTA_V2'
DELTA_READY='READY_EXACT_DECISION_STATE_DELTA'
MAX_PERMIT_BYTES=4096
MAX_PERMIT_INTERVAL_MS=15*60*1000
OLD_COUNT=12
OLD_HEAD='7857ec998a0752f57fd8649103ed5fd727cd6d762508f0dbfdc33e580f2879f0'
FIRST_HEAD='6c47ef1572a28b3e25519e38a2292ee6da37c94c53822487a78a09b3366fdeb3'
SECOND_EPOCH='fbad2b74b036d920b7ae17025d66e06ef73953fa3e4bdd59196478775dde0153'
FAILURE_HEAD='162e68f2ea0de5dab0c0f740ee4e695a2a105b9090aba560aedd4a2f2e2255a6'
V1_DELTA='b6927d7a7eed4552231178a30daee102a32bdf5c03355130b213549df5c68a0c'
ARCHIVE_V2='9757bb5e43c2da353e01cf6d4e90005f83468846ee13d3f14dd155d731a8673c'
OLD_PROOF=dict(decision_count=OLD_COUNT,decision_head_sha256=OLD_HEAD,first_censored_head_sha256=FIRST_HEAD,
    second_censored_epoch_sha256=SECOND_EPOCH,failure_head_sha256=FAILURE_HEAD,
    retained_v1_delta_sha256=V1_DELTA,archive_v2_delta_sha256=ARCHIVE_V2,historical_completed_pairs=0)
PERMIT_KEYS={'version','purpose','code_build_sha','prior_runtime_sha','issued_ms','expires_ms','nonce','expected_run_number','old_proof'}
SOURCE_KEYS=s.EPOCH_SOURCE_KEYS
def _sha(v,n=64):return type(v) is str and re.fullmatch(r'[a-f0-9]{'+str(n)+'}',v) is not None
def _signed(body,key='record_sha256'):return {**body,key:s.digest(body)}
def _strict_json(raw):
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError('V2_JSON_DUPLICATE')
            out[k]=v
        return out
    def invalid(_):raise ValueError('V2_JSON_NONFINITE')
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)
def _verified(rec,key='record_sha256'):return type(rec) is dict and _sha(rec.get(key)) and s.digest({k:v for k,v in rec.items() if k!=key})==rec[key]
def _old_root(previous):
    if type(previous) is not dict:raise ValueError('V2_HISTORY_UNKNOWN')
    return {k:v for k,v in previous.items() if k not in (KEY,'v2_launch_refusal')}
def _historical(previous):
    old=_old_root(previous)
    rows,head=s._previous_chain(old)
    marker=old.get('model_epoch_transition') or {}
    failures,failure_head=s._failure_chain(old)
    terms,terminal_head,_=s._terminals(old,{r['event_sha256']:r['decision'] for r in rows})
    delta=old.get('model_delta') or {}
    if (len(rows)!=OLD_COUNT or head!=OLD_HEAD or rows[5]['record_sha256']!=FIRST_HEAD or
        marker.get('epoch_sha256')!=SECOND_EPOCH or failure_head!=FAILURE_HEAD or
        delta.get('delta_sha256')!=V1_DELTA or not _verified(delta,'delta_sha256') or old.get('model_failure')!='DELTA_OP_CAP' or
        old.get('model_continuity_status') not in ('MODEL_DELTA_UNKNOWN','MODEL_CONTINUITY_HOLD') or
        len(terms)!=12 or old.get('terminal_count')!=12 or old.get('paired_complete')!=0 or
        s._paired_summary({r['event_sha256']:r['decision'] for r in rows},terms)['paired_complete']!=0):
        raise ValueError('V2_HISTORY_SCOPE_MISMATCH')
    inherited=marker.get('inherited_event_sha256') or []
    if s._epoch_boundary(marker,rows,old.get('continuity_privacy_diagnostic'),old.get('continuity_cap_diagnostic'))!=6:raise ValueError('V2_HISTORY_BOUNDARY')
    if type(inherited) is not list or any(not _sha(x) for x in inherited):raise ValueError('V2_HISTORY_INHERITED')
    return old,rows,sorted(set(inherited))
def _permit_shape(p,build,prior,now,run_number):
    return (type(p) is dict and set(p)==PERMIT_KEYS and p['version']==VERSION and p['purpose']==PURPOSE and
        _sha(p['code_build_sha'],40) and p['code_build_sha']==build and _sha(p['prior_runtime_sha'],40) and
        p['prior_runtime_sha']==prior and _sha(p['nonce']) and p['old_proof']==OLD_PROOF and
        type(p['expected_run_number']) is int and p['expected_run_number']>0 and str(p['expected_run_number'])==run_number and
        type(p['issued_ms']) is int and type(p['expires_ms']) is int and
        0<p['issued_ms']<=now<=p['expires_ms'] and 0<p['expires_ms']-p['issued_ms']<=MAX_PERMIT_INTERVAL_MS)
def _workflow_event(env):
    raw=env.get('GITHUB_EVENT_PATH')
    if not raw:return None
    path=Path(raw)
    if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_size>256*1024:
        raise ValueError('V2_EVENT_UNAVAILABLE')
    event=_strict_json(path.read_bytes())
    if type(event) is not dict:raise ValueError('V2_EVENT_UNKNOWN')
    return event
def owner_launch_context(previous,env=None,now_ms=None):
    """Parent only: verify provider-supplied workflow dispatch and exact restore.
    Returns NONE (ordinary), REFUSED (no attempt), or scoped owner permit.
    The original input/nonce is never persisted or printed.
    """
    if env is None:env=os.environ
    if env.get('ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED')=='true':
        from ops.alfa_v2_one_successor import owner_context
        return owner_context(previous,env,time.time_ns()//1_000_000 if now_ms is None else now_ms)
    if env.get(REQUEST_FLAG)!='true':return None
    now_ms=time.time_ns()//1_000_000 if now_ms is None else now_ms
    try:
        event=_workflow_event(env)
        if event is None:raise ValueError('V2_EVENT_UNAVAILABLE')
        inputs=event.get('inputs') or {}
        raw=inputs.get(INPUT,'')
        if raw=='':raise ValueError('V2_PERMIT_SCOPE')
        if (KEY in (previous or {}) or
            ((previous or {}).get('v2_launch_refusal') or {}).get('continuity_broken') is True):raise ValueError('V2_PERMIT_ALREADY_USED')
        if (type(raw) is not str or len(raw.encode())>MAX_PERMIT_BYTES or
            env.get('GITHUB_EVENT_NAME')!='workflow_dispatch' or env.get('GITHUB_REPOSITORY')!=REPO or
            env.get('GITHUB_REPOSITORY_ID')!=REPO_ID or env.get('GITHUB_ACTOR_ID')!=OWNER_ID or
            not env.get('GITHUB_ACTOR') or env.get('GITHUB_TRIGGERING_ACTOR')!=env.get('GITHUB_ACTOR') or
            env.get('GITHUB_REF')!='refs/heads/main' or env.get('GITHUB_REF_PROTECTED')!='true' or
            env.get('GITHUB_WORKFLOW_REF')!=WORKFLOW or env.get('GITHUB_WORKFLOW_SHA')!=env.get('GITHUB_SHA') or env.get('GITHUB_RUN_ATTEMPT')!='1' or
            not re.fullmatch(r'[1-9][0-9]{0,19}',env.get('GITHUB_RUN_ID','')) or
            (event.get('repository') or {}).get('id')!=int(REPO_ID) or
            (event.get('repository') or {}).get('full_name')!=REPO or
            (event.get('repository') or {}).get('private') is not False or
            (event.get('sender') or {}).get('id')!=int(OWNER_ID) or
            inputs.get('persist')!='true' or inputs.get('bootstrap','false')!='false' or
            inputs.get('reset_session_v3_parent','')!='' or inputs.get('reset_session_v2','false')!='false' or inputs.get('candidate_only_v2','false')!='false' or
            env.get(s.FLAG)!='true' or any(env.get(k,'false').lower() in ('true','success','1') for k in s.PRIVATE_FLAGS)):
            raise ValueError('V2_OWNER_PROVENANCE')
        p=_strict_json(raw)
        if not _permit_shape(p,env.get('GITHUB_SHA'),env.get('ALFA_RESET_PRIOR_RUNTIME_SHA'),now_ms,env.get('GITHUB_RUN_NUMBER')):
            raise ValueError('V2_PERMIT_SCOPE')
        # The original exact-pointer launch scope was consumed by #3774.
        # Retain legacy receipt validation/continuation, but never mint
        # another legacy genesis. Only the separately approved new protocol
        # can authorize a new scope; preserve previous refusal evidence.
        return dict(mode='REFUSED',reason='V2_PERMIT_ALREADY_USED',unauthorized=True)
    except Exception as exc:
        reason=str(exc)
        return dict(mode='REFUSED',reason=reason if reason in ('V2_PERMIT_ALREADY_USED','V2_OWNER_PROVENANCE',
            'V2_PERMIT_SCOPE','V2_HISTORY_SCOPE_MISMATCH','V2_EVENT_UNAVAILABLE','V2_EVENT_UNKNOWN') else 'V2_PERMIT_UNAVAILABLE',unauthorized=True)
def _successor_receipt_valid(p):
    from ops import alfa_v2_one_successor as v2
    from ops import alfa_v2_ordinary_proof as op
    lineage=p.get('lineage');prior=p.get('prior_denied_scope_proof')
    if (p.get('protocol')!=v2.PROTOCOL or prior!=op.DENIED_PROOF or
        p.get('prior_denied_scope_proof_sha256')!=op.digest(prior) or
        not _sha(p.get('anchor_runtime_sha'),40) or not _sha(p.get('actual_parent_sha'),40) or
        not _sha(p.get('anchor_proof_sha256')) or not _sha(p.get('actual_prior_proof_sha256')) or
        not _sha(p.get('protected_primary_sha256')) or type(p.get('anchor_run_number')) is not int or
        p['anchor_run_number']+1!=p.get('run_number') or type(p.get('actual_prior_run_id')) is not int or
        p['actual_prior_run_id']<=0 or type(p.get('actual_prior_run_number')) is not int or
        type(p.get('successor_count')) is not int or p['successor_count'] not in (0,1) or
        type(p.get('preflight_verified_ms')) is not int or
        not p['issued_ms']<=p['preflight_verified_ms']<=p['authorized_ms'] or
        type(lineage) is not dict or set(lineage)!={'prior_denied','first_run_number','last_run_number','verified_count','lineage_sha256','no_intervening_v2','anchor_updated_ts'} or
        type(lineage.get('anchor_updated_ts')) is not int or lineage['anchor_updated_ts']<=1798199059099 or
        lineage.get('no_intervening_v2') is not True or
        lineage.get('first_run_number')!=v2.OLD_REFUSAL_NO+1 or lineage.get('last_run_number')!=p['anchor_run_number'] or
        lineage.get('verified_count')!=p['anchor_run_number']-v2.OLD_REFUSAL_NO or
        not 0<lineage['verified_count']<=v2.MAX_RUNS or not _sha(lineage.get('lineage_sha256'))):
        return False
    denied=lineage.get('prior_denied')
    if (type(denied) is not dict or set(denied)!={'prior_denied_scope_sha256','provider_receipt_sha256','artifact_id','artifact_sha256','updated_ts'} or
        denied.get('updated_ts')!=1798199059099 or
        denied['prior_denied_scope_sha256']!=p['prior_denied_scope_proof_sha256'] or
        not _sha(denied.get('provider_receipt_sha256')) or not _sha(denied.get('artifact_sha256')) or
        type(denied.get('artifact_id')) is not int or denied['artifact_id']<=0):
        return False
    for key in ('anchor_artifact','actual_prior_artifact'):
        a=p.get(key)
        if (type(a) is not dict or set(a)!={'artifact_id','artifact_sha256','content_sha256'} or
            type(a.get('artifact_id')) is not int or a['artifact_id']<=0 or
            not _sha(a.get('artifact_sha256')) or not _sha(a.get('content_sha256'))):return False
    if p['successor_count']==0:
        return (p['prior_runtime_sha']==p['anchor_runtime_sha'] and p['actual_prior_run_number']==p['anchor_run_number'] and
            p['anchor_proof_sha256']==p['actual_prior_proof_sha256'] and p['anchor_artifact']==p['actual_prior_artifact'])
    return (p['prior_runtime_sha']!=p['anchor_runtime_sha'] and p['actual_parent_sha']==p['anchor_runtime_sha'] and
        p['actual_prior_run_number']==p['run_number']+1 and p['anchor_artifact']!=p['actual_prior_artifact'])
def _permit_receipt_valid(p,old):
    if not _verified(p,'scope_sha256'):return False
    base_keys={'version','purpose','owner_actor_id','repository_id','workflow_ref','run_id','run_number','run_attempt',
        'code_build_sha','prior_runtime_sha','issued_ms','authorized_ms','expires_ms','permit_sha256','old_proof','history_sha256','scope_sha256'}
    extra={'protocol','preflight_verified_ms','anchor_runtime_sha','anchor_run_number','anchor_proof_sha256','anchor_artifact',
        'actual_prior_proof_sha256','actual_prior_artifact','actual_prior_run_id','actual_prior_run_number',
        'actual_parent_sha','successor_count','protected_primary_sha256','prior_denied_scope_proof_sha256','prior_denied_scope_proof','lineage'}
    common=(set(p) in (base_keys,base_keys|extra) and p['version']==VERSION and p['purpose']==PURPOSE and
        p['owner_actor_id']==OWNER_ID and p['repository_id']==REPO_ID and p['workflow_ref']==WORKFLOW and
        type(p['run_attempt']) is int and p['run_attempt']==1 and type(p['run_number']) is int and p['run_number']>0 and
        type(p['run_id']) is str and re.fullmatch(r'[1-9][0-9]{0,19}',p['run_id']) is not None and
        _sha(p['permit_sha256']) and _sha(p['code_build_sha'],40) and _sha(p['prior_runtime_sha'],40) and
        p['old_proof']==OLD_PROOF and p['history_sha256']==s.digest(old) and
        type(p['issued_ms']) is int and type(p['authorized_ms']) is int and type(p['expires_ms']) is int and
        0<p['issued_ms']<=p['authorized_ms']<=p['expires_ms'] and p['expires_ms']-p['issued_ms']<=MAX_PERMIT_INTERVAL_MS)
    return common and (set(p)==base_keys or _successor_receipt_valid(p))
def _initial_source_valid(p,ident):
    try:
        return (_source(ident)==ident and p['code_build_sha']==ident['code_build_sha'] and
            p['prior_runtime_sha']==ident['prior_runtime_sha'] and p['issued_ms']<=ident['asof_ts']<=p['authorized_ms'])
    except (ValueError,KeyError,TypeError):return False
def validate_context(previous,context,meta):
    """Child/parent deterministic identity checks. Only parent obtains owner context."""
    old,rows,excluded=_historical(previous)
    if type(context) is not dict or context.get('mode') not in ('GENESIS','CONTINUE'):raise ValueError('V2_CONTEXT')
    if context['mode']=='GENESIS':
        p=context.get('permit')
        if (set(context)!={'mode','permit'} or KEY in previous or not _permit_receipt_valid(p,old) or
            p['code_build_sha']!=meta.get('code_build_sha') or p['prior_runtime_sha']!=meta.get('prior_runtime_sha') or
            (meta.get('asof_ts') is not None and not _initial_source_valid(p,_source(meta)))):
            raise ValueError('V2_CONTEXT_SCOPE')
        return p,None,rows,excluded
    journal=previous.get(KEY)
    if (set(context)!={'mode','journal_sha256'} or not _verified(journal) or context['journal_sha256']!=journal['record_sha256'] or
        journal.get('status')!='READY' or journal.get('version')!=VERSION or journal.get('history_sha256')!=s.digest(old) or
        journal.get('historical_proof')!=OLD_PROOF or journal.get('old_decisions_censored')!=OLD_COUNT or
        journal.get('inherited_excluded_sha256')!=excluded or journal.get('permit_consumed') is not True or
        journal.get('historical_continuity_restored') is not False or journal.get('new_epoch_started') is not True or
        not _permit_receipt_valid(journal.get('permit'),old) or journal['permit']['code_build_sha']!=meta.get('code_build_sha') or
        not _initial_source_valid(journal['permit'],journal.get('initial_source')) or
        journal.get('epoch_sha256')!=s.digest(dict(permit_scope_sha256=journal['permit']['scope_sha256'],initial_source=journal['initial_source'])) or
        journal.get('model_source',{}).get('asof_ts',0)>=meta.get('asof_ts',0) or
        not delta_ready(journal.get('model_delta'),journal.get('model_source',{}))):
        raise ValueError('V2_CONTINUITY_HOLD')
    ready=journal.get('ready_receipts')
    if (type(ready) is not list or not 1<=len(ready)<=3 or journal.get('consecutive_ready')!=len(ready) or
        journal.get('three_cycle_ready')!=(len(ready)==3) or any(not _verified(r) for r in ready) or
        ready[-1].get('source')!=journal['model_source'] or ready[-1].get('delta_sha256')!=journal['model_delta']['delta_sha256'] or
        ready[-1].get('actual_summary_sha256')!=journal['model_delta']['baseline_cache']['summary_sha256'] or
        ready[-1].get('model_summary_sha256')!=journal['model_delta']['model_cache']['summary_sha256'] or
        any(_source(r.get('source'))!=r.get('source') or r['source']['code_build_sha']!=journal['permit']['code_build_sha'] or
            not _sha(r.get('delta_sha256')) or not _sha(r.get('actual_summary_sha256')) or not _sha(r.get('model_summary_sha256')) for r in ready) or
        any(len({r['source'][k] for r in ready})!=len(ready) for k in ('prior_runtime_sha','frame_sha256')) or
        len({r['delta_sha256'] for r in ready})!=len(ready) or
        any(a['source']['asof_ts']>=b['source']['asof_ts'] or b.get('previous_delta_sha256')!=a['delta_sha256'] for a,b in zip(ready,ready[1:]))):
        raise ValueError('V2_READY_CHAIN')
    return journal['permit'],journal,rows,excluded
def continuation_context(previous):
    journal=(previous or {}).get(KEY)
    if ((previous or {}).get('v2_launch_refusal') or {}).get('continuity_broken') is True:return dict(mode='HOLD')
    if journal is None:return None
    if not _verified(journal) or journal.get('status')!='READY':return dict(mode='HOLD')
    return dict(mode='CONTINUE',journal_sha256=journal['record_sha256'])
def _source(meta):
    if (type(meta) is not dict or type(meta.get('asof_ts')) is not int or meta['asof_ts']<=0 or
        not all(_sha(meta.get(k),40) for k in ('code_build_sha','prior_runtime_sha')) or
        not all(_sha(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256','actual_depth_report_sha256'))):
        raise ValueError('V2_SOURCE_IDENTITY')
    return {k:meta[k] for k in SOURCE_KEYS}
def delta_ready(d,meta):
    return (type(d) is dict and d.get('version')==DELTA_VERSION and d.get('cache_contract')==CONTRACT and
        d.get('status')==DELTA_READY and len(s._json_bytes(d))<=65536 and _verified(d,'delta_sha256') and
        d.get('build_sha')==meta.get('code_build_sha') and d.get('anchor_runtime_sha')==meta.get('prior_runtime_sha') and
        d.get('source_frame_sha256')==meta.get('frame_sha256') and d.get('nominal_asof')==meta.get('asof_ts') and
        _sha((d.get('baseline_cache') or {}).get('summary_sha256')) and _sha((d.get('model_cache') or {}).get('summary_sha256')))
def _new_rows(journal,old_rows):
    addition=(journal or {}).get('decisions',[])
    combined=old_rows+addition
    checked,head=s._previous_chain(dict(version=s.JOURNAL_VERSION,decisions=combined,head_sha256=(journal or {}).get('decision_head_sha256',OLD_HEAD)))
    if checked[:OLD_COUNT]!=old_rows:raise ValueError('V2_HISTORY_PREFIX')
    return checked[OLD_COUNT:],head
def terminal_context(previous,context,meta):
    permit,journal,old_rows,excluded=validate_context(previous,context,meta)
    active,_=_new_rows(journal,old_rows)
    terms,_,_=s._terminals(dict(terminals=(journal or {}).get('terminals',[]),terminal_head_sha256=(journal or {}).get('terminal_head_sha256',s.GENESIS)),
        {r['event_sha256']:r['decision'] for r in active})
    return active,terms,{r['event_sha256'] for r in old_rows+active}|set(excluded)
def _reason(result):
    known=('DETACHED_REPLAY_TIMEOUT','DETACHED_REPLAY_UNAVAILABLE','SOURCE_NOT_STORED','V2_CONTINUITY_HOLD',
        'V2_SOURCE_IDENTITY','V2_CONTEXT_SCOPE','V2_HISTORY_SCOPE_MISMATCH','V2_GENESIS_NOT_FLAT',
        'V2_PRIOR_RESTORE_UNKNOWN','V2_PRIOR_SOURCE_GAP','V2_NATIVE_INCOMPLETE','NATIVE_A_DEPTH_RECEIPT_INCOMPLETE',
        'NATIVE_A_DEPTH_ATTEMPT_ORDER','NATIVE_A_DEPTH_WALL_UNKNOWN','NATIVE_A_DEPTH_PROOF_MISMATCH','NATIVE_B_DEPTH_TIMING_UNKNOWN',
        'BASELINE_RECEIPT_PARITY_MISMATCH','BASELINE_NATIVE_PLACEMENT_PARITY_MISMATCH','BASELINE_TRADING_BOOK_PARITY_MISMATCH')
    reason=result.get('reason')
    if reason in known:return reason
    if isinstance(result.get('model_delta'),dict):return s._safe_failure_parts(result['model_delta'])[0]
    return 'V2_NATIVE_INCOMPLETE'
def append(previous,result,meta,context):
    """Separate V2 chain anchored to old12; failure never rewrites old or reattempts."""
    permit,journal,old_rows,excluded=validate_context(previous,context,meta)
    old=_old_root(previous)
    body=dict(journal or {},version=VERSION,permit=permit,history_sha256=s.digest(old),historical_proof=dict(OLD_PROOF),
        inherited_excluded_sha256=excluded,old_decisions_censored=OLD_COUNT,historical_continuity_restored=False,
        paired_complete=0 if journal is None else journal.get('paired_complete',0))
    body.pop('record_sha256',None)
    # Preserve failed attempts even when source could not be sealed.
    observed=(result.get('status')=='OBSERVED_NATIVE_PAIRED_DECISIONS' and result.get('asof_ts')==meta.get('asof_ts') and
        result.get('depth_a_status')=='EXACT_ACTUAL_WALL_PROOF' and result.get('depth_b_status') in ('B_NO_FINAL_ATTEMPT','B_EXACT_A_WALL_MATCH') and
        result.get('actual_depth_report_sha256')==meta.get('actual_depth_report_sha256') and delta_ready(result.get('model_delta'),meta))
    try:ident=_source(meta)
    except ValueError:observed=False;ident=None
    if not observed:
        body.update(status='HOLD',reason=_reason(result),permit_consumed=True,new_epoch_started=bool(journal),
            failure_source=ident,consecutive_ready=0,three_cycle_ready=False,ready_receipts=[])
        return {**old,KEY:_signed(body)}
    active,head=_new_rows(journal,old_rows)
    seen={r['event_sha256'] for r in old_rows+active}|set(excluded)
    duplicates=0;inherited_skipped=0;unknown_records=0
    for decision in result.get('records') or []:
        ev=decision.get('event_sha256')
        if not _sha(ev) or decision.get('paired_complete') is not False or decision.get('terminal_status')!='NOT_EVALUATED':unknown_records+=1;continue
        if ev in excluded:inherited_skipped+=1;continue
        if ev in seen:duplicates+=1;continue
        rec=_signed(dict(sequence=OLD_COUNT+len(active)+1,previous_sha256=head,event_sha256=ev,
            asof_ts=ident['asof_ts'],source={k:ident[k] for k in SOURCE_KEYS if k!='asof_ts'},decision=decision))
        if len(old_rows)+len(active)>=s.JOURNAL_MAX_DECISIONS or len(s._json_bytes(old_rows+active+[rec]))>s.JOURNAL_MAX_BYTES:
            raise ValueError('V2_DECISION_CAP')
        active.append(rec);seen.add(ev);head=rec['record_sha256']
    decisions={r['event_sha256']:r['decision'] for r in active}
    terminal,terminal_head,terminal_seen=s._terminals(dict(terminals=(journal or {}).get('terminals',[]),
        terminal_head_sha256=(journal or {}).get('terminal_head_sha256',s.GENESIS)),decisions)
    for update in result.get('terminal_updates') or []:
        ev=update.get('event_sha256');key=(ev,update.get('arm'))
        if key in terminal_seen:continue
        if ev not in decisions or not s._terminal_valid(update,decisions[ev]):raise ValueError('V2_TERMINAL_SCOPE')
        rec=_signed(dict(sequence=len(terminal)+1,previous_sha256=terminal_head,event_sha256=ev,
            arm=update['arm'],observed_asof_ts=update['observed_asof_ts'],source_frame_sha256=ident['frame_sha256'],outcome=update['outcome']))
        if len(terminal)>=2*s.JOURNAL_MAX_DECISIONS or len(s._json_bytes(terminal+[rec]))>s.TERMINAL_MAX_BYTES:raise ValueError('V2_TERMINAL_CAP')
        terminal.append(rec);terminal_seen.add(key);terminal_head=rec['record_sha256']
    delta=result['model_delta'];prior_ready=(journal or {}).get('ready_receipts',[])
    if journal and (not prior_ready or prior_ready[-1].get('delta_sha256')!=journal.get('model_delta',{}).get('delta_sha256')):
        raise ValueError('V2_READY_GAP')
    next_ready=_signed(dict(source=ident,delta_sha256=delta['delta_sha256'],
        previous_delta_sha256=(journal or {}).get('model_delta',{}).get('delta_sha256'),
        actual_summary_sha256=delta['baseline_cache']['summary_sha256'],model_summary_sha256=delta['model_cache']['summary_sha256']))
    if (len(prior_ready)>3 or any(not _verified(r) for r in prior_ready) or
        any(r['source']['code_build_sha']!=ident['code_build_sha'] or r['source']['asof_ts']>=ident['asof_ts'] or
            any(r['source'][k]==ident[k] for k in ('prior_runtime_sha','frame_sha256')) or r['delta_sha256']==delta['delta_sha256'] for r in prior_ready) or
        any(a['source']['asof_ts']>=b['source']['asof_ts'] or b['previous_delta_sha256']!=a['delta_sha256'] for a,b in zip(prior_ready,prior_ready[1:]))):
        raise ValueError('V2_READY_CHAIN')
    ready=(prior_ready+[next_ready])[-3:]
    pair=s._paired_summary(decisions,terminal)
    body.update(status='READY',reason=None,permit_consumed=True,new_epoch_started=True,
        initial_source=(journal or {}).get('initial_source') or ident,
        epoch_sha256=(journal or {}).get('epoch_sha256') or s.digest(dict(permit_scope_sha256=permit['scope_sha256'],initial_source=ident)),
        decisions=active,decision_head_sha256=head,decision_count=len(active),total_decision_count=OLD_COUNT+len(active),
        duplicate_events_this_cycle=duplicates,inherited_event_exclusions_this_cycle=inherited_skipped,unknown_records_this_cycle=unknown_records,
        terminals=terminal,terminal_head_sha256=terminal_head,
        model_delta=delta,model_source=ident,ready_receipts=ready,consecutive_ready=len(ready),three_cycle_ready=len(ready)==3,
        **pair,pair_report_threshold=30,report_ready_sha256=(journal or {}).get('report_ready_sha256') or (terminal_head if len(ready)==3 and pair['paired_complete']>=30 else None))
    return {**old,KEY:_signed(body)}

def force_hold(previous,context,meta,reason):
    """Parent fail-open on source loss, invalid result or append error.
    A valid owner attempt is consumed even if no B state can be sealed.
    """
    old,_,excluded=_historical(previous)
    journal=previous.get(KEY)
    if context.get('mode')=='GENESIS':
        p0=context.get('permit') or {}
        p,journal,_,_=validate_context(previous,context,{'code_build_sha':p0.get('code_build_sha'),'prior_runtime_sha':p0.get('prior_runtime_sha')})
        body=dict(version=VERSION,permit=p,history_sha256=s.digest(old),historical_proof=dict(OLD_PROOF),
            inherited_excluded_sha256=excluded,old_decisions_censored=OLD_COUNT,historical_continuity_restored=False,
            decisions=[],decision_head_sha256=OLD_HEAD,decision_count=0,terminals=[],terminal_head_sha256=s.GENESIS,
            model_delta=None,model_source=None,paired_complete=0,new_epoch_started=False,pair_report_threshold=30)
    else:
        if not _verified(journal) or context.get('journal_sha256')!=journal['record_sha256']:
            raise ValueError('V2_CONTINUITY_HOLD')
        body=dict(journal)
        body.pop('record_sha256',None)
    try:ident=_source(meta)
    except ValueError:ident=None
    body.update(status='HOLD',reason=_reason(dict(reason=reason)),permit_consumed=True,
        failure_source=ident,consecutive_ready=0,three_cycle_ready=False,ready_receipts=[])
    return {**old,KEY:_signed(body)}
