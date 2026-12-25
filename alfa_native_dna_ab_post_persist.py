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
from mexc_storage_v1716 import archival_cycle, STAGE, compact_summary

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

def _proof_digest(x):
    try:return source.digest(x)
    except (TypeError,ValueError,OverflowError):return None

class _DepthWallReplay:
    """Use the actual ordinary final wall receipt, never detached wall/nominal.

    A exact ordered source proof is mandatory. B may consume one only when
    the entire prior native state and all upstream native DNA outputs match
    A; a changed candidate/ordinal/source/time path is UNKNOWN, not a modeled
    admission/rejection, and the model cannot continue as if it were known.
    """
    def __init__(self,report,alternative,prior_book,baseline_prior,baseline_screens,screens):
        import alfa_primary_depth_gate as g
        self.module=g;self.original=g.check;self.alternative=alternative
        self.prior_same=(not alternative or source.digest(prior_book)==source.digest(baseline_prior))
        self.baseline_screens=baseline_screens;self.screens=screens
        self.records=[];self.failed=None;self.calls=0
        self.report=report
        if (type(report) is not dict or report.get('version')!=g.VERSION
            or report.get('threshold_ms')!=g.MAX_AGE_MS or report.get('source_kind')!=g.SOURCE
            or report.get('status')!='OBSERVED' or report.get('omitted')!=0
            or report.get('unknown_identity')!=0 or report.get('selected_without_pass')!=0
            or type(report.get('attempts')) is not int or not 0<=report['attempts']<=g.MAX_RECORDS
            or type(report.get('records')) is not list or len(report['records'])!=report['attempts']
            or type(report.get('counts')) is not dict or set(report['counts'])!={'PASS','STALE','UNKNOWN'}
            or not all(type(n) is int and n>=0 for n in report['counts'].values())
            or sum(report['counts'].values())!=report['attempts']):
            raise ValueError('NATIVE_A_DEPTH_RECEIPT_INCOMPLETE')
        expected_keys={'version','variant_sha256','source_kind','status','reason','source_ts','receive_ts',
                       'checked_ms','age_ms','snapshot_sha256','nominal_ms','attempt_ordinal','selected'}
        if any(type(r) is not dict or set(r)!=expected_keys or type(r.get('attempt_ordinal')) is not int
                or type(r.get('selected')) is not bool or r.get('status') not in ('PASS','STALE','UNKNOWN')
                or not re.fullmatch('[a-f0-9]{64}',r.get('variant_sha256') or '') for r in report['records']):
            raise ValueError('NATIVE_A_DEPTH_RECEIPT_INCOMPLETE')
        self.records=sorted(report['records'],key=lambda r:r['attempt_ordinal'])
        if ([r['attempt_ordinal'] for r in self.records]!=list(range(1,len(self.records)+1))
            or any(sum(r['status']==k for r in self.records)!=n for k,n in report['counts'].items())
            or any(r['selected'] and r['status']!='PASS' for r in self.records)):
            raise ValueError('NATIVE_A_DEPTH_ATTEMPT_ORDER')
    def _same_upstream(self):
        # Every displaced call in actual native prep must have the same
        # input/output/post-state digest. No reuse on a B-only candidate or
        # on a changed branch order, even if one later variant hash matches.
        if not self.prior_same or type(self.baseline_screens) is not list or len(self.baseline_screens)!=len(self.screens):return False
        keys=('depth_input_sha256','depth_output_sha256','depth_after_sha256','event_sha256')
        return all(all(a.get(k) is not None and a.get(k)==b.get(k) for k in keys)
                   for a,b in zip(self.baseline_screens,self.screens))
    def _unknown(self,c,snapshot,nominal,reason):
        self.failed=self.failed or reason
        return self.original(c,snapshot,nominal,None) # detached fail-closed; never used as observed proof
    def check(self,c,snapshot,nominal,actual_ms):
        i=self.calls;self.calls+=1
        if self.alternative and not self._same_upstream():
            return self._unknown(c,snapshot,nominal,'NATIVE_B_DEPTH_TIMING_UNKNOWN')
        if i>=len(self.records):
            return self._unknown(c,snapshot,nominal,'NATIVE_B_DEPTH_TIMING_UNKNOWN' if self.alternative else 'NATIVE_A_DEPTH_ATTEMPT_ORDER')
        r=self.records[i]
        if self.module.variant_id(c)!=r['variant_sha256'] or nominal!=r['nominal_ms']:
            return self._unknown(c,snapshot,nominal,'NATIVE_B_DEPTH_TIMING_UNKNOWN' if self.alternative else 'NATIVE_A_DEPTH_ATTEMPT_ORDER')
        # A missing snapshot returns UNKNOWN before clock is read in native
        # helper; otherwise require an observed actual checked_ms, not nominal.
        checked=r['checked_ms']
        if type(checked) is not int and snapshot is not None:
            return self._unknown(c,snapshot,nominal,'NATIVE_B_DEPTH_TIMING_UNKNOWN' if self.alternative else 'NATIVE_A_DEPTH_WALL_UNKNOWN')
        proof=self.original(c,snapshot,nominal,checked)
        expected={k:v for k,v in r.items() if k not in ('attempt_ordinal','selected')}
        if source.digest(proof)!=source.digest(expected):
            return self._unknown(c,snapshot,nominal,'NATIVE_B_DEPTH_TIMING_UNKNOWN' if self.alternative else 'NATIVE_A_DEPTH_PROOF_MISMATCH')
        return proof
    def finish(self,summary):
        if self.failed:raise ValueError(self.failed)
        current=summary.get('primary_depth_final_gate')
        if self.alternative and self.calls==0:
            if type(current) is not dict or current.get('status')!='OBSERVED' or current.get('attempts')!=0:raise ValueError('NATIVE_B_DEPTH_TIMING_UNKNOWN')
            return
        if self.calls!=len(self.records) or _proof_digest(current)!=_proof_digest(self.report):
            raise ValueError('NATIVE_B_DEPTH_TIMING_UNKNOWN' if self.alternative else 'NATIVE_A_DEPTH_PROOF_MISMATCH')

@archival_cycle
def _arm(frame,prior_book,alternative=False,actual_depth_report=None,baseline_prior=None,baseline_screens=None):
    """Native decision on independently owned copies, no persist/actual orders."""
    now=frame['asof_ts'];b=deepcopy(prior_book);screens=[]
    original=p.dna.displaced
    def displaced(c,series,zones,when,**kwargs):
        if kwargs or when!=now:raise ValueError('UNEXPECTED_REPLAY_SCOPE')
        r={}
        before_sha=_proof_digest(c)
        if alternative:
            result=native.native_reachability_displaced(original,c,series,zones,when,r)
        else:
            result=original(c,series,zones,when)
            r['status']='NATIVE_UNCHANGED_BASELINE'
        r['depth_input_sha256']=before_sha
        r['depth_output_sha256']=_proof_digest(result)
        r['depth_after_sha256']=_proof_digest(c)
        r['event_sha256']=_event_hash((prior_book.get(p.paper_session.KEY) or {}).get('id'),c)
        r['native_level_count']=len(result[0]);r['native_reason']=str(result[1])[:220]
        screens.append(r)
        return result
    env=_allowed_env(frame)
    wall=_DepthWallReplay(actual_depth_report,alternative,prior_book,baseline_prior,baseline_screens,screens)
    with patch.dict(os.environ,env,clear=True),patch('socket.socket',side_effect=_blocked_network),            patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),            audit.capture_private() as trace,receipts.capture() as scope:
        with patch.object(p.dna,'displaced',side_effect=displaced),patch.object(wall.module,'check',side_effect=wall.check):
            summary=p.update(sc,b,deepcopy(frame['state']),deepcopy(frame['inputs']),
                deepcopy(frame['transfers']),allow_new=frame['allow_new'],flow=deepcopy(frame['flow']))
        wall.finish(summary)
        if not (scope.get('finished') is True and scope.get('failed') is False and len(trace)==2
                and trace[0].get('version')==audit.VERSION and trace[1].get('version')==receipts.VERSION
                and trace[1].get('status')=='OBSERVED'):
            raise ValueError('NATIVE_GATE_RECEIPT_INCOMPLETE')
        rows=trace[1]['rows'];receipts.validate(rows,trace[0]['targets'],now)
        actual=native.capture_native_placements(prior_book,b,now)
    if summary.get('mode')!='PAPER_SEPARATE_ACCOUNT' or actual.get('status')!='OBSERVED_NATIVE_PLACEMENTS':
        raise ValueError('NATIVE_ARM_NOT_OBSERVED')
    return dict(book=b,summary=summary,trace=trace[0],gate_rows=rows,placements=actual,screens=screens,
        depth_status=('B_NO_FINAL_ATTEMPT' if alternative and wall.calls==0 else 'B_EXACT_A_WALL_MATCH' if alternative else 'EXACT_ACTUAL_WALL_PROOF'),
        depth_attempts=wall.calls)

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

def _persist_shape(book):
    # Storage-only native presentation compaction is deterministic. A model
    # archive flush would require persistent B-specific archive custody;
    # fail closed rather than write/archive an experimental ledger.
    staged=book.get(STAGE)
    if staged is not None:
        if not isinstance(staged,dict) or any(not isinstance(v,list) or len(v)>=128 for v in staged.values()):
            raise ValueError('MODEL_ARCHIVE_FLUSH_UNSUPPORTED')
        for k in list(staged):
            if not staged[k]:staged.pop(k)
        if not staged:book.pop(STAGE)
    compact_summary(book.get('last_summary'))
    return book

def _model_prior(frame,prior_book,previous,previous_asof):
    if previous is None or not previous.get('model_epoch_started'):
        # Initial model epoch only; never silently reset a previously
        # started or partially observed alternate account.
        if previous is not None and previous.get('decision_count',0):
            raise ValueError('MODEL_CONTINUITY_MISSING')
        return prior_book,True
    delta=previous.get('model_delta')
    if previous.get('model_continuity_status')!='READY_EXACT_MODEL_DELTA':raise ValueError('MODEL_CONTINUITY_HOLD')
    if not isinstance(delta,dict) or delta.get('status')!='READY_EXACT_MODEL_DELTA':
        raise ValueError('MODEL_CONTINUITY_MISSING')
    if delta.get('build_sha')!=frame['code_build_sha']:
        raise ValueError('MODEL_BUILD_CHANGED')
    anchor=previous.get('model_source') or {}
    if (previous_asof!=delta.get('nominal_asof') or previous_asof!=anchor.get('asof_ts') or
            delta.get('anchor_runtime_sha')!=anchor.get('prior_runtime_sha') or
            delta.get('source_frame_sha256')!=anchor.get('frame_sha256') or frame['asof_ts']<=previous_asof):
        raise ValueError('MODEL_PRIOR_SOURCE_GAP')
    restored=native.restore_model_book_delta(prior_book,delta,frame['code_build_sha'],anchor['prior_runtime_sha'],
        source_frame_sha256=anchor['frame_sha256'],nominal_asof=previous_asof)
    if restored is None:raise ValueError('MODEL_PRIOR_DIGEST_MISMATCH')
    return restored,False

def _terminal_updates(previous,new_rows,prior_a,after_a,prior_b,after_b,now):
    # The prior native offer receipt and actual active witness must match.
    # Recover only exact order identity; never infer a fill from price touch.
    existing=(previous or {}).get('terminals') or []
    seen={(r.get('event_sha256'),r.get('arm')) for r in existing if isinstance(r,dict)}
    old=source.active_epoch_rows(previous)
    all_old={r['event_sha256'] for r in (previous or {}).get('decisions') or []}
    all_old.update(((previous or {}).get('model_epoch_transition') or {}).get('inherited_event_sha256') or [])
    decisions={r['event_sha256']:r['decision'] for r in old}
    for r in new_rows:
        if r['event_sha256'] not in all_old:decisions.setdefault(r['event_sha256'],r)
    updates=[];unknown=0
    for ev,d in decisions.items():
        for arm,key,prior,after in (('A','actual_paper_placement',prior_a,after_a),
                                   ('B','hypothetical_b_placement',prior_b,after_b)):
            if (ev,arm) in seen:continue
            place=d.get(key)
            if place is None:
                # Full native replay was observed at the frozen decision.
                # No admission is not a filled trade or realised profit.
                out=dict(status='NO_ADMISSION_AT_FROZEN_DECISION',terminal=True,cost_complete=True,
                    opportunity_net_usdt=0.,net_usdt=None,reason='NO_NATIVE_PLACEMENT')
            else:
                admission=native.recover_admission(place,prior)
                if admission is None:
                    # Newly selected orders need their next exact source
                    # observation; older missing identity is UNKNOWN.
                    if ev in {r.get('event_sha256') for r in old}:unknown+=1
                    continue
                out=native.terminal_receipt(admission,after,now)
                if not out.get('terminal') or not out.get('cost_complete'):
                    if out.get('status')==UNKNOWN:unknown+=1
                    continue
                if out.get('status')=='NATIVE_MODEL_CLOSED':
                    if out.get('strict_observed_m1') is not True:
                        unknown+=1;continue
                    out['status']='ACTUAL_PAPER_LEDGER_CLOSED' if arm=='A' else 'HYPOTHETICAL_NATIVE_MODEL_CLOSED'
                elif out.get('status')=='NATIVE_LIMIT_UNFILLED':
                    out['status']='ACTUAL_PAPER_LIMIT_UNFILLED' if arm=='A' else 'HYPOTHETICAL_NATIVE_LIMIT_UNFILLED'
                else:
                    unknown+=1;continue
            updates.append(dict(event_sha256=ev,arm=arm,observed_asof_ts=now,outcome=out))
    return updates,unknown

def evaluate(frame,prior_book,actual_book,actual_baseline,meta=None,previous=None,previous_asof=None,actual_depth_report=None):
    transition=None
    try:
        now=frame['asof_ts'];session=(prior_book.get(p.paper_session.KEY) or {}).get('id')
        if not isinstance(session,str) or not session:return _hold('SESSION_UNKNOWN')
        a=_arm(frame,prior_book,False,actual_depth_report)
        depth_digest=source.digest(actual_depth_report)
        if isinstance(meta,dict):meta={**meta,'actual_depth_report_sha256':depth_digest}
        live_digest=source.digest(actual_baseline)
        replay_receipt=a['summary'].get('decision_audit',{}).get('native_dna_ab_receipts')
        if source.digest(replay_receipt)!=live_digest:return _hold('BASELINE_RECEIPT_PARITY_MISMATCH')
        with patch.dict(os.environ,_allowed_env(frame),clear=True):
            actual=native.capture_native_placements(prior_book,actual_book,now)
        if actual.get('status')!='OBSERVED_NATIVE_PLACEMENTS' or actual!=a['placements']:
            return _hold('BASELINE_NATIVE_PLACEMENT_PARITY_MISMATCH')
        failed_epoch=(isinstance(previous,dict) and previous.get('model_epoch_started') is True
            and previous.get('model_failure')=='DELTA_RAW_SOURCE_SHAPE' and previous.get('model_delta') is None)
        cap_diagnostic=(failed_epoch and (previous.get('continuity_privacy_diagnostic') or {}).get('reason')=='DELTA_OP_CAP'
            and previous.get('continuity_cap_diagnostic') is None)
        diagnostic_only=(failed_epoch and (previous.get('continuity_privacy_diagnostic') is None or cap_diagnostic))
        if not diagnostic_only and isinstance(meta,dict):
            inherited=p.positions(prior_book)
            inherited_ids=[_event_hash(session,native._id(x)) for x in inherited]
            if all(inherited_ids):
                transition=source.prospective_epoch_transition(previous,meta,len(inherited),
                    source.digest([native._id(x) for x in inherited]),sorted(set(inherited_ids)))
        if diagnostic_only:model_prior,genesis=prior_book,False
        elif transition is not None:model_prior,genesis=prior_book,True
        else:model_prior,genesis=_model_prior(frame,prior_book,previous,previous_asof)
        b=_arm(frame,model_prior,True,actual_depth_report,prior_book,a['screens'])
        ga,ua=_gate_groups(a,session);gb,ub=_gate_groups(b,session)
        pa,pb=_placements_map(a,session),_placements_map(b,session)
        rows=[];unknown=0
        pre_a,pre_b={},{}
        for arm,group in ((a,pre_a),(b,pre_b)):
            for s in arm['screens']:
                if s.get('event_sha256') is not None:group.setdefault(s['event_sha256'],[]).append(s)
        both=sorted(set(pre_a)&set(pre_b),key=lambda ev:(ev not in pa and ev not in pb,ev))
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
        terminal_updates=[];terminal_unknown=0;delta=None
        if isinstance(meta,dict):
            _persist_shape(a['book']);_persist_shape(b['book'])
            # The source measurement and cached last_summary contain
            # wall-clock-only diagnostics; check the complete remaining
            # native trading state, not a reconstructed risk proxy.
            if source.digest({k:v for k,v in a['book'].items() if k!='last_summary'})!=source.digest({k:v for k,v in actual_book.items() if k!='last_summary'}):
                return _hold('BASELINE_TRADING_BOOK_PARITY_MISMATCH')
            operations={}
            delta=native.make_model_book_delta(actual_book,b['book'],frame['code_build_sha'],frame['prior_runtime_sha'],
                source_frame_sha256=meta['frame_sha256'],nominal_asof=now,operation_measure=operations)
            if diagnostic_only:
                # One fresh detached decision-only check; NEVER resume, reseed,
                # publish B delta, or enroll new events in the failed epoch.
                diagnostic=dict(version='DNA_DELTA_CAP_DIAG_V1' if cap_diagnostic else 'DNA_DELTA_PRIVACY_DIAG_V1',
                    status=delta.get('status'),reason=delta.get('reason'),
                    privacy_diagnostic=delta.get('privacy_diagnostic'),asof_ts=now,
                    frame_sha256=meta['frame_sha256'],code_build_sha=frame['code_build_sha'],
                    prior_runtime_sha=frame['prior_runtime_sha'],historic_continuity_restored=False)
                if cap_diagnostic:
                    diagnostic['operation_diagnostic']=delta.get('operation_diagnostic') or operations or None
                return dict(version=VERSION,status='HOLD',reason='ORIGINAL_B_CONTINUITY_UNRECOVERABLE',asof_ts=now,
                    **{'continuity_cap_diagnostic' if cap_diagnostic else 'continuity_privacy_diagnostic':diagnostic})
            if transition is not None and delta.get('status')!='READY_EXACT_MODEL_DELTA':
                return _hold('PROSPECTIVE_EPOCH_DELTA_UNKNOWN',prospective_epoch_attempt={
                    'version':source.EPOCH_VERSION,'status':'HOLD','reason':'PROSPECTIVE_EPOCH_DELTA_UNKNOWN',
                    'source':{k:meta.get(k) for k in source.EPOCH_SOURCE_KEYS},'old_head_sha256':transition['old_head_sha256']})
            # Terminal paired evidence is only eligible while exact B
            # continuation is sealed. No fake result from a broken delta.
            if delta.get('status')=='READY_EXACT_MODEL_DELTA':
                with patch.dict(os.environ,_allowed_env(frame),clear=True):
                    terminal_previous={**previous,'model_epoch_transition':transition} if transition is not None else previous
                    terminal_updates,terminal_unknown=_terminal_updates(terminal_previous,rows,prior_book,actual_book,model_prior,b['book'],now)
        return dict(version=VERSION,status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=now,
            model_epoch_started=True,model_genesis=genesis,model_delta=delta,
            model_continuity_status=delta.get('status',UNKNOWN) if isinstance(delta,dict) else UNKNOWN,
            baseline_receipt_sha256=live_digest,baseline_actual_placement_count=len(pa),
            alternative_hypothetical_placement_count=len(pb),known_events_A=len(pre_a),known_events_B=len(pre_b),
            unknown_identity_rows_A=ua,unknown_identity_rows_B=ub,common_events=len(both),
            recorded_decisions=len(rows),unknown_paired_decisions=unknown,omitted=max(0,len(both)-MAX_EVENTS),
            screen_calls=len(b['screens']),paired_complete=0,pair_report_threshold=30,
            terminal_status='TERMINAL_UPDATES_OBSERVED' if terminal_updates else 'PENDING_OR_UNKNOWN',terminal_updates=terminal_updates,
            terminal_unknown=terminal_unknown,actual_realised_from_counterfactual=False,records=rows,
            depth_a_status=a['depth_status'],depth_b_status=b['depth_status'],depth_a_attempts=a['depth_attempts'],
            depth_b_attempts=b['depth_attempts'],actual_depth_report_sha256=depth_digest,
            **({'model_epoch_transition':transition} if transition is not None else {}))
    except Exception as exc:
        # Only fixed known codes, never print native exceptions or raw book.
        if transition is not None:
            reason='PROSPECTIVE_EPOCH_DEPTH_UNKNOWN' if str(exc)=='NATIVE_B_DEPTH_TIMING_UNKNOWN' else 'PROSPECTIVE_EPOCH_NATIVE_INCOMPLETE'
            return _hold(reason,prospective_epoch_attempt={'version':source.EPOCH_VERSION,'status':'HOLD','reason':reason,
                'source':{k:meta.get(k) for k in source.EPOCH_SOURCE_KEYS},'old_head_sha256':transition['old_head_sha256']})
        allowed={'CONFIG_SCOPE','CONFIG_TYPE','NOT_ORDINARY_PRIMARY','BUILD_IDENTITY','UNEXPECTED_REPLAY_SCOPE','NATIVE_GATE_RECEIPT_INCOMPLETE','PRIVATE_CANDIDATE_V2_HOLD','NATIVE_ARM_NOT_OBSERVED','PLACEMENT_UNKNOWN','PLACEMENT_IDENTITY_UNKNOWN','MODEL_ARCHIVE_FLUSH_UNSUPPORTED','MODEL_CONTINUITY_MISSING','MODEL_BUILD_CHANGED','MODEL_PRIOR_SOURCE_GAP','MODEL_PRIOR_DIGEST_MISMATCH','MODEL_CONTINUITY_HOLD','NATIVE_A_DEPTH_RECEIPT_INCOMPLETE','NATIVE_A_DEPTH_ATTEMPT_ORDER','NATIVE_A_DEPTH_WALL_UNKNOWN','NATIVE_A_DEPTH_PROOF_MISMATCH','NATIVE_B_DEPTH_TIMING_UNKNOWN'}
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
        previous_state=_read_json(prior/'multi_scanner_state.json')
        prior_book=_book(prior/'multi_scanner_memory.json')
        actual=_book(stage/'multi_scanner_memory.json')
        frame,reason=source.load_exact(root,meta,prior_book,da.get('native_dna_ab_receipts'))
        result=_hold(reason) if frame is None else evaluate(frame,prior_book,actual,da['native_dna_ab_receipts'],meta,previous_state.get(source.RUNTIME_KEY),previous_state.get('updated_ts'),state['main_summary'].get('primary_depth_final_gate'))
        result['source_prior_runtime_sha']=meta['prior_runtime_sha'];result['source_frame_sha256']=meta['frame_sha256']
    except Exception:
        result=_hold('EXACT_STORED_SOURCE_UNAVAILABLE')
    print(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))
    return 0
if __name__=='__main__':
    raise SystemExit(main())
