"""Detached-only H1 ALT_BASE frame replay adapter; no ordinary caller.

Consumes the already sealed runner-local native frame BEFORE its cleanup.
No new capture, market request, source receipt fabrication, model delta,
runtime write, live gate or activation. The output is bounded counts/hashes.
"""
from contextlib import ExitStack,contextmanager
from copy import deepcopy
from hashlib import sha256
from time import perf_counter_ns
from weakref import WeakKeyDictionary
from unittest.mock import patch

import alfa_primary_alt_horizon as h
import alfa_market_receipt_provenance as market
import alfa_target_origin_diagnostics as origins
import alfa_alt_target_receipt_provenance as provenance
import alfa_native_dna_ab_source as source
import alfa_native_dna_ab_post_persist as replay
import alfa_dna_native_replay_receipts as native
import mexc_potential_v1684 as potential
import alfa_h1_opposing_zone_alt_off as off

VERSION='ALFA_H1_ALT_BASE_EXACT_FRAME_REPLAY_OFF_V1'
CAP=1000
BINDING_BUDGET_NS=100_000_000  # fail closed if digest preflight or seal exceeds this
TRACE_BUDGET_NS=20_000_000  # detached observer only; stop on budget, never extend B timeout
EVALUATION_RESERVE_NS=500_000_000  # require explicitly known caller slack
MAX_PAIRS=3
_CUSTODY=WeakKeyDictionary()  # process-local single-use opaque A/trace custody, no persistence

class _BoundA:
    pass
REFUSAL='ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'
MISSING='NOT_ATTEMPTED_SOURCE_MISSING'
REASONS=('CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY','CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY','NO_TP_FIRST','NO_COMPATIBLE_WINDOWS',
         'ATR_HISTORY_UNKNOWN','H1_ZONE_REPLAY_UNKNOWN','M15_ZONE_REPLAY_UNKNOWN','FROZEN_SOURCE_UNKNOWN',
         'ACTUAL_VARIANT_PARITY_UNKNOWN','UNKNOWN')

def _hold(reason):
    return dict(version=VERSION,mode='OFF_ONLY',status='HOLD',reason=reason,
                actual_financial_status='NOT_EVALUATED',actual_execution_status='NOT_EVALUATED',
                activation_allowed=False,raw_publication=False)

def _key(c):
    return h._source_key(c)

def _identity(c):
    return origins.snapshot(c)[5]

def _match_actual(c,r):
    try:return (r.get('identity_status')=='OBSERVED' and r.get('symbol')==c['symbol'] and
        r.get('signal_event_key')==c['signal_event_key'] and
        r.get('signal_id_sha256')==sha256(c['signal_id'].encode()).hexdigest() and
        r.get('signal_known_ts')==c['signal_known_ts'] and r.get('side')==c['side'] and
        r.get('route')==c['v167_route'] and r.get('model_schema')==c['model_schema'] and
        r.get('order_type')==c['order_type'] and all(r.get(k)==c[k] for k in ('entry','stop','tp')) and
        r.get('target_origin')=='ALTERNATIVE_BASE' and r.get('target_kind')==c['target_kind'] and
        r.get('horizon_status')==MISSING and r.get('outcome')==REFUSAL)
    except Exception:return False

class _Trace:
    """Original raw object -> actual retained representative -> target.
    Never choose another zone by price. All hooks forward native calls once.
    """
    def __init__(self,source_steps=(h.H1,)):
        if type(source_steps) is not tuple or source_steps not in ((h.H1,),(h.M15,),(h.H1,h.M15)):raise ValueError('SOURCE_STEP_SCOPE')
        self.source_steps=source_steps
        self.local=None;self.pending={};self.targets={};self.failed=False;self.observer_ns=0
    def clear(self):
        self.local=None;self.pending.clear();self.targets.clear()
    def _run(self,fn,*args):
        if self.failed:return
        start=perf_counter_ns()
        try:fn(*args)
        except Exception:self.failed=True
        finally:
            self.observer_ns+=max(0,perf_counter_ns()-start)
            if self.observer_ns>TRACE_BUDGET_NS:self.failed=True
            if self.failed:self.clear()
    @contextmanager
    def capture(self):
        original={k:getattr(provenance,k) for k in ('zone_level','representative','target_level','target')}
        levels=potential.levels
        def zone(c,raw,z):
            original['zone_level'](c,raw,z)
            self._run(self.zone,raw,z)
        def representative(merged,raw):
            original['representative'](merged,raw)
            self._run(self.representative,merged,raw)
        def target_level(c,merged):
            original['target_level'](c,merged)
            self._run(self.target_level,c,merged)
        def target(audit,c):
            original['target'](audit,c)
            self._run(self.target,c)
        def wrap_levels(c,series,now,*args,**kwargs):
            old=self.local
            self.local=({}, {}, series)
            try:return levels(c,series,now,*args,**kwargs)
            finally:self.local=old
        with ExitStack() as stack:
            stack.enter_context(patch.object(potential,'levels',wrap_levels))
            for k,fn in (('zone_level',zone),('representative',representative),('target_level',target_level),('target',target)):
                stack.enter_context(patch.object(provenance,k,fn))
            yield self
    def zone(self,raw,z):
        if self.local is None or z.get('step') not in self.source_steps:return
        rawmap=self.local[0]
        if len(rawmap)>=CAP:raise ValueError('TRACE_CAP')
        rawmap[id(raw)]=(raw,z)
    def representative(self,merged,raw):
        if self.local is None:return
        rawmap,mergedmap,_=self.local
        item=rawmap.get(id(raw))
        if item and item[0] is raw:
            if len(mergedmap)>=CAP:raise ValueError('TRACE_CAP')
            mergedmap[id(merged)]=(merged,item[1])
    def target_level(self,c,merged):
        if self.local is None:return
        _,mergedmap,series=self.local
        item=mergedmap.get(id(merged))
        if not item or item[0] is not merged:return
        key=_key(c);value=(deepcopy(item[1]),series)
        if key in self.pending:self.pending[key]=None # ambiguous association
        elif len(self.pending)>=CAP:raise ValueError('TRACE_CAP')
        else:self.pending[key]=value
    def target(self,c):
        if c.get('primary_target_origin')!='ALTERNATIVE_BASE':return
        item=self.pending.get(_key(c))
        ident=_identity(c)
        if item is None or ident is None:return
        fields=h.FIELDS+('v167_route','model_schema','signal_known_ts','tick','target_kind',
                         'primary_target_frozen','primary_target_origin','v168_tp_band')
        if ident in self.targets:self.targets[ident]=None
        elif len(self.targets)>=CAP:raise ValueError('TRACE_CAP')
        else:self.targets[ident]=({k:deepcopy(c.get(k)) for k in fields},item[0],item[1])

def _pair(c,zone,series,ready,now,*,source_steps=(h.H1,)):
    """Only for an original deterministic representative from exact frame.
    Does not synthesize a private source receipt or grant the current gate.
    """
    try:
        if (c['primary_target_origin']!='ALTERNATIVE_BASE' or c['v168_tp_band']!='BASE' or
            c['primary_target_frozen']!=[c[k] for k in h.FIELDS]):return 'FROZEN_SOURCE_UNKNOWN'
        cut=c['signal_known_ts'];side=c['side'];e,sl,tp,tick=[c[k] for k in ('entry','stop','tp','tick')]
        if not (h._time(ready) and h._time(cut) and ready<now and cut<=now and type(side) is int and side in (-1,1) and all(h._num(x) and x>0 for x in (e,sl,tp,tick))):return 'FROZEN_SOURCE_UNKNOWN'
        if side*(e-sl)<=0 or not 2.-1e-8<=side*(tp-e)/(side*(e-sl))<=2.5+1e-8:return 'FROZEN_SOURCE_UNKNOWN'
        if (type(source_steps) is not tuple or source_steps not in ((h.H1,),(h.M15,),(h.H1,h.M15)) or
            type(zone) is not dict or set(zone)!=set(off.ZONE_FIELDS) or zone['kind'] not in off.KINDS or
            zone['step'] not in source_steps or zone['side']!=-side or not h._time(zone['known']) or zone['known']>=cut or
            not all(h._num(zone[k]) and zone[k]>0 for k in ('low','high','atr')) or zone['low']>=zone['high']):return 'FROZEN_SOURCE_UNKNOWN'
        level=zone['low'] if side==1 else zone['high']
        distance=side*(level-e)
        if distance<=tick or h._round(e+side*distance,tick,side)!=tp:return 'FROZEN_SOURCE_UNKNOWN'
        step=zone['step'];idx=3 if step==h.H1 else 2
        unknown='H1_ZONE_REPLAY_UNKNOWN' if step==h.H1 else 'M15_ZONE_REPLAY_UNKNOWN'
        bars=off._bars_native(series[idx],now,step)
        if bars is None:return unknown
        prior=[x for x in bars if x.ts+step<cut]
        m=h._frame(prior if step==h.M15 else series[2],h.M15,cut)
        hh=h._frame(prior if step==h.H1 else series[3],h.H1,cut)
        if not m or not hh:return unknown
        formation={k:zone[k] for k in off.FORMATION_FIELDS}
        if (sum(z==zone for z in off._native_zones_for_step(bars,now,tick,step))!=1 or
            sum({k:z[k] for k in off.FORMATION_FIELDS}==formation for z in off._native_zones_for_step(prior,cut,tick,step))!=1):
            return unknown
        x=off._paths(m,hh,side,e,sl,tp)
        if x is None:return 'ATR_HISTORY_UNKNOWN'
        return (('CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY' if step==h.H1 else 'CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY') if any(p[3]=='TP' for p in x['paths'])
                else 'NO_TP_FIRST' if x['paths'] else 'NO_COMPATIBLE_WINDOWS')
    except Exception:return 'FROZEN_SOURCE_UNKNOWN'

def _trace_digest(trace):
    # Bind each exact candidate/representative to the original in-process
    # native M15/H1 frame tuples. Hash each shared bar list only once.
    frames={};rows=[]
    for ident,item in trace.targets.items():
        if item is None:
            rows.append([ident,None]);continue
        c,z,series=item
        key=(id(series[2]),id(series[3]))
        if key not in frames:
            frames[key]=source.digest([[market.bar_tuple(b) for b in series[i]] for i in (2,3)])
        rows.append([ident,c,z,frames[key]])
    return source.digest({'source_steps':list(trace.source_steps),'rows':rows})

def _binding(meta,frame_sha,prior_sha,depth,a,trace):
    audit=a['summary']['decision_audit']
    return source.digest(dict(frame=frame_sha,prior=prior_sha,build=meta['code_build_sha'],
        nominal=meta['asof_ts'],source_baseline=meta['baseline_receipt_sha256'],
        depth=source.digest(depth),a_depth=a['depth_status'],
        a_baseline=source.digest(audit['native_dna_ab_receipts']),
        a_context=source.digest(audit['base_context_diag']),a_origin=source.digest(audit['alt_origin_audit']),
        a_placements=source.digest(a['placements']),trace=_trace_digest(trace)))

def capture_existing_a_once(frame,prior_book,actual_depth_report,meta,*,deadline_ns=None,source_steps=(h.H1,)):
    """Explicit OFF-only replacement for the caller's one existing A call.
    Never call both this wrapper and _arm independently for the same A.
    On missing evidence or budget, invoke the original A once WITHOUT
    observation; no automatic retry. Detached runner only, never production.
    """
    if h.active() or market.current() is not None:
        raise ValueError('ACTIVE_NATIVE_OR_PRIVATE_SCOPE_FORBIDDEN')
    trace=None
    begin=perf_counter_ns()
    try:
        if type(deadline_ns) is int and deadline_ns-begin>=EVALUATION_RESERVE_NS:
            frame_sha=source.digest(frame);prior_sha=source.digest(prior_book)
            if (meta.get('status')=='SOURCE_STORED_EPHEMERAL' and frame_sha==meta.get('frame_sha256') and
                prior_sha==meta.get('prior_book_sha256') and
                all(frame.get(k)==meta.get(k) for k in ('code_build_sha','prior_runtime_sha','asof_ts'))):
                if perf_counter_ns()-begin<=BINDING_BUDGET_NS:trace=_Trace(source_steps)
    except Exception:trace=None
    if trace is None:return replay._arm(frame,prior_book,False,actual_depth_report),None
    # The only execution of native A in this wrapper, preserving result/errors.
    preflight_ms=round((perf_counter_ns()-begin)/1000000,3)
    try:
        with trace.capture():
            a=replay._arm(frame,prior_book,False,actual_depth_report)
    except BaseException:
        trace.clear();raise
    seal_started=perf_counter_ns()
    try:
        trace.pending.clear()
        if trace.failed or deadline_ns-seal_started<EVALUATION_RESERVE_NS:
            trace.clear();return a,None
        digest=_binding(meta,frame_sha,prior_sha,actual_depth_report,a,trace)
        if perf_counter_ns()-seal_started>BINDING_BUDGET_NS or deadline_ns-perf_counter_ns()<EVALUATION_RESERVE_NS:
            trace.clear();return a,None
        bound=_BoundA()
        _CUSTODY[bound]=(frame,prior_book,a,trace,digest,
            preflight_ms,round((perf_counter_ns()-seal_started)/1000000,3))
        return a,bound
    except Exception:
        trace.clear();return a,None

def discard_existing_a(bound):
    """Explicit cleanup if the existing B stage fails or the caller aborts."""
    try:
        rec=_CUSTODY.pop(bound,None)
        if rec is not None:rec[3].clear()
    except Exception:pass

def evaluate_existing_a_off(frame,prior_book,actual_book,actual_state,already_a,bound,*,deadline_ns=None):
    """Consume the already-run baseline A and its explicit detached observer.
    Never invokes native A/B, never opens/reloads the raw source file, no
    ordinary caller. The caller must have loaded the exact frame once using
    the existing source.load_exact and execute A in the native source-build
    checkout through capture_existing_a_once(). Invoke only AFTER that existing A and
    B have finished, with genuinely known residual child deadline. A budget
    HOLD has no effect on either arm or their immutable journal.
    """
    trace=None
    try:
        custody=_CUSTODY.pop(bound,None) if isinstance(bound,_BoundA) else None
        if custody is not None:trace=custody[3]
        # Even refusal consumes opaque custody and clears the source trace.
        if h.active() or market.current() is not None:return _hold('ACTIVE_NATIVE_OR_PRIVATE_SCOPE_FORBIDDEN')
        if frame is None:return _hold('SOURCE_UNAVAILABLE')
        if (custody is None or type(already_a) is not dict or custody[0] is not frame or
            custody[1] is not prior_book or custody[2] is not already_a):return _hold('EXISTING_A_CUSTODY_REQUIRED')
        if type(deadline_ns) is not int or deadline_ns-perf_counter_ns()<EVALUATION_RESERVE_NS:
            return _hold('DETACHED_BUDGET_UNKNOWN_OR_INSUFFICIENT')
        if trace.failed:return _hold('DETACHED_SOURCE_TRACE_INCOMPLETE')
        summary=actual_state['main_summary'];da=summary['decision_audit'];meta=da['native_dna_ab_source']
        baseline=da['native_dna_ab_receipts'];contexts=da['base_context_diag'];alt=da['alt_origin_audit']
        if (contexts.get('status')!='OBSERVED' or contexts.get('truncated') is not False or
            alt.get('status')!='OBSERVED' or (alt.get('base_source_missing_provenance') or {}).get('status')!='OBSERVED'):
            return _hold('ACTUAL_VARIANT_CONTEXT_INCOMPLETE')
        frame_sha=source.digest(frame);prior_sha=source.digest(prior_book)
        if (meta.get('status')!='SOURCE_STORED_EPHEMERAL' or
            frame_sha!=meta.get('frame_sha256') or prior_sha!=meta.get('prior_book_sha256') or
            source.digest(baseline)!=meta.get('baseline_receipt_sha256') or
            any(frame.get(k)!=meta.get(k) for k in ('code_build_sha','prior_runtime_sha','asof_ts')) or
            actual_state.get('updated_ts')!=frame['asof_ts'] or
            frame.get('state',{}).get('updated_ts')!=frame['asof_ts']):
            return _hold('EXACT_STORED_SOURCE_IDENTITY_MISMATCH')
        a=already_a
        if _binding(meta,frame_sha,prior_sha,summary['primary_depth_final_gate'],a,trace)!=custody[4]:
            return _hold('EXISTING_A_CUSTODY_DIGEST_MISMATCH')
        if a.get('depth_status')!='EXACT_ACTUAL_WALL_PROOF':return _hold('EXISTING_NATIVE_A_WALL_PROOF_REQUIRED')
        audit=a['summary']['decision_audit']
        if (source.digest(audit['native_dna_ab_receipts'])!=source.digest(baseline) or
            source.digest(audit['base_context_diag'])!=source.digest(contexts) or
            source.digest(audit['alt_origin_audit'])!=source.digest(alt)):
            return _hold('ACTUAL_BASELINE_VARIANT_RECEIPT_PARITY_MISMATCH')
        with patch.dict('os.environ',replay._allowed_env(frame),clear=True):
            observed=native.capture_native_placements(prior_book,actual_book,frame['asof_ts'])
        if observed.get('status')!='OBSERVED_NATIVE_PLACEMENTS' or observed!=a['placements']:
            return _hold('ACTUAL_NATIVE_PLACEMENT_PARITY_MISMATCH')
        by_source=alt['base_source_missing_provenance']['by_producer']
        eligible_source=sum(by_source.get('OPPOSING_ZONE_H1' if x==h.H1 else 'OPPOSING_ZONE_M15',0) for x in trace.source_steps)
        if eligible_source==0:
            return {**_hold('NO_OBSERVED_OPPOSING_SOURCE_IN_SCOPE'),'status':'NO_ELIGIBLE_SOURCE',
                    'actual_context_parity':True,'actual_placement_parity':True,
                    'observer_ms':round(trace.observer_ns/1000000,3),'custody_sha256':custody[4],
                    'custody_preflight_ms':custody[5],'custody_seal_ms':custody[6]}
        ready={}
        for r in frame['state']['instruments']:
            s=r['symbol'];ready[s]=None if s in ready else r.get(h.READY)
        counts=dict.fromkeys(REASONS,0);matched=not_evaluated=0
        for item in trace.targets.values():
            if item is None:counts['UNKNOWN']+=1;continue
            c,z,series=item
            rows=[r for r in contexts['records'] if _match_actual(c,r)]
            if len(rows)!=1:
                counts['ACTUAL_VARIANT_PARITY_UNKNOWN']+=1;continue
            # Fixed original order and at most three matches; no outcome-driven selection.
            if matched>=MAX_PAIRS or deadline_ns-perf_counter_ns()<EVALUATION_RESERVE_NS:
                not_evaluated+=1;continue
            matched+=1
            counts[_pair(c,z,series,ready.get(c['symbol']),frame['asof_ts'],source_steps=trace.source_steps)]+=1
        return dict(version=VERSION,mode='OFF_ONLY',status='OBSERVED_DETACHED_SOURCE_PARITY',
            evidence_kind='EXACT_FRAME_DETERMINISTIC_REPLAY_ONLY',source_frame_sha256=meta['frame_sha256'],
            source_build_sha=meta['code_build_sha'],baseline_receipt_sha256=meta['baseline_receipt_sha256'],
            asof_ts=frame['asof_ts'],actual_context_parity=True,actual_placement_parity=True,
            actual_h1_missing_observations=by_source.get('OPPOSING_ZONE_H1',0) if h.H1 in trace.source_steps else 0,
            actual_m15_missing_observations=by_source.get('OPPOSING_ZONE_M15',0) if h.M15 in trace.source_steps else 0,
            source_steps=list(trace.source_steps),
            matched_unique_variants=matched,budget_or_fixed_cap_not_evaluated=not_evaluated,counts=counts,baseline_status=MISSING,
            observer_ms=round(trace.observer_ns/1000000,3),custody_sha256=custody[4],custody_preflight_ms=custody[5],custody_seal_ms=custody[6],
            actual_financial_status='NOT_EVALUATED',actual_execution_status='NOT_EVALUATED',
            activation_allowed=False,raw_publication=False)
    except Exception:return _hold('DETACHED_REPLAY_OR_SOURCE_UNAVAILABLE')
    finally:
        # Never retain the raw frame/series or native target source beyond this call.
        if isinstance(trace,_Trace):trace.clear()
        elif isinstance(bound,_Trace):bound.clear()  # refused manually supplied trace, never trusted
