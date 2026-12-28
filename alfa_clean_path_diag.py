"""Bounded passive clean-primary geometry coverage; never a decision input."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import math
import os
import re

FLAG='ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED'
KEY='clean_path_diagnostics'
VERSION='ALFA_CLEAN_PATH_DIAGNOSTICS_V1'
MAX_RECORDS=128
_CONTEXT=ContextVar('alfa_clean_path_diag',default=None)
_SAFE_CODE=re.compile(r'^[A-Z0-9_]{1,80}$')

def _reason(value):
    return value if type(value) is str and _SAFE_CODE.fullmatch(value) else 'UNKNOWN'

def _event_hash(value):
    return hashlib.sha256(value.encode()).hexdigest() if type(value) is str and 0<len(value)<=512 else None

def make_cycle(now,*,ordinary,clean_scope):
    if ordinary is not True or clean_scope is not True or os.getenv(FLAG)!='true':
        return None
    try:return Cycle(now)
    except Exception:return None

def _safe(fn):
    def call(self,*a,**kw):
        try:return fn(self,*a,**kw)
        except Exception:
            self.errors+=1
            return None
    return call

class Cycle:
    def __init__(self,now):
        self.now=now;self.observed=0;self.errors=0;self.records=[];self.by_raw={}
        self.generation=Counter();self.finished=0;self.ref_counts=Counter()

    @_safe
    def begin(self,raw_id,symbol,route,raw):
        self.observed+=1
        event=_event_hash(raw.get('signal_event_key'))
        rec=dict(ordinal=self.observed,raw_id=raw_id if type(raw_id) is int else None,
            symbol=_reason(symbol),route=_reason(route),
            event_sha256=event,signal_sha256=_event_hash(raw.get('signal_id')),
            identity_status='EVENT_OBSERVED' if event else 'EVENT_UNKNOWN',
            side=raw.get('side') if type(raw.get('side')) is int and raw.get('side') in (-1,1) else None,
            order_type=raw.get('order_type') if raw.get('order_type') in ('MARKET','LIMIT') else 'UNKNOWN',
            canonical_route=None,scope='NOT_EVALUATED',prepare='NOT_EVALUATED',
            limit_reason='NOT_EVALUATED',market_reason='NOT_EVALUATED',
            limit_entries=0,market_entries=0,entries_before_retry=0,entries_after_retry=0,
            targets_returned=0,duplicate_targets=0,clean_targets=0,baseline_targets=0,
            generation_reason='UNKNOWN',checks={},nearest_targets=[],nearest_targets_omitted=0,dna_path='NOT_EVALUATED',pre_clean_reason=None,clean_ref_targets=0,clean_marker_scope_lost_targets=0,target_outcomes={'clean':{},'baseline':{}},horizon_status={})
        if len(self.records)<MAX_RECORDS:
            self.records.append(rec)
            if rec['raw_id'] is not None:self.by_raw[rec['raw_id']]=rec
        # Even omitted records are counted in the aggregate generation reasons.
        # Only this ephemeral record survives until the next raw candidate.
        return rec

    @_safe
    def mark(self,rec,**fields):
        if rec is not None:
            for k in ('limit_reason','market_reason','pre_clean_reason'):
                if k in fields:fields[k]=_reason(fields[k])
            rec.update(fields)
    @_safe
    def route_scope(self,rec,clean_route,allowed):
        if rec is None:return
        import alfa_clean_profile as clean
        import mexc_early_v1687 as early
        name=clean_route.get('v167_route')
        canonical=clean.canonical_route(clean_route)
        route_known=name in clean.ROUTES or name==early.BOS
        rec.update(canonical_route=canonical,scope='ALLOWED' if allowed else
            'CLEAN_CANONICAL_ROUTE_PROOF_MISSING' if route_known else 'ALFA_CLEAN_PROFILE_ROUTE_BLOCKED')

    @_safe
    def classify(self,rec):
        if rec is None:return
        if rec['scope']!='ALLOWED':
            reason=rec['scope']
        elif rec['prepare']!='READY':
            reason=rec['prepare']
        elif rec['pre_clean_reason'] is not None:
            reason='CLEAN_BRANCH_NOT_REACHED_BASELINE_GATE'
        elif rec['clean_targets']>0:
            reason='CLEAN_TARGETS_GENERATED'
        elif rec['entries_before_retry']==0:
            reason='CLEAN_DNA_NOT_APPLICABLE' if rec['dna_path']=='NOT_APPLICABLE' else 'NO_CLEAN_ENTRIES'
        elif rec['entries_after_retry']==0:
            reason='ALL_CLEAN_ENTRIES_RETRY_BLOCKED'
        elif rec['targets_returned']==0:
            reason='NO_CLEAN_TARGETS'
        elif rec['duplicate_targets']==rec['targets_returned']:
            reason='ALL_CLEAN_TARGETS_DUPLICATE'
        else:reason='UNKNOWN'
        rec['generation_reason']=_reason(reason)
        self.generation[rec['generation_reason']]+=1;self.finished+=1

    @_safe
    def reference(self,rec,marked,actual):
        if actual:
            self.ref_counts['clean_ref_targets']+=1
            if rec is not None:rec['clean_ref_targets']+=1
        elif marked:
            self.ref_counts['clean_marker_scope_lost_targets']+=1
            if rec is not None:rec['clean_marker_scope_lost_targets']+=1

    @_safe
    def report(self,targets,horizons,*,audit_errors=0,native_raw_count=None):
        targets_seen=0;admitted=set();admitted_unknown=0
        for i,(raw,c,o) in enumerate(targets):
            if o.get('final_admission_status')=='ADMITTED':
                if type(raw) is int:admitted.add(raw)
                else:admitted_unknown+=1
            rec=self.by_raw.get(raw)
            if rec is None:continue
            lane='clean' if c.get('_clean_v2_primary_target') is True else 'baseline'
            # These fields were written by existing decision audit after native
            # selection, never used as input or reconstructed into new decisions.
            final=o.get('final_admission_status')
            if final=='ADMITTED': outcome='ADMITTED'
            elif final=='REJECTED': outcome=_reason(o.get('final_admission_reason'))
            elif final=='NOT_SELECTED':outcome='NOT_SELECTED'
            else:outcome=_reason(o.get('reason'))
            counts=rec['target_outcomes'][lane]
            counts[outcome]=counts.get(outcome,0)+1
            if lane=='clean' and horizons is not None and i<len(horizons):
                h=_reason(horizons[i]);rec['horizon_status'][h]=rec['horizon_status'].get(h,0)+1
            targets_seen+=1
        # Errors, including incomplete per-raw classification, are explicit.
        return dict(version=VERSION,asof_ts=self.now,
            status='INCOMPLETE' if self.errors or audit_errors or self.finished!=self.observed or (native_raw_count is not None and native_raw_count!=self.observed) else 'OBSERVED',
            observed=self.observed,classified=self.finished,recorded=len(self.records),
            omitted=self.observed-len(self.records),observer_errors=self.errors,
            max_records=MAX_RECORDS,generation_reasons=dict(self.generation),native_audit_errors=audit_errors,
            native_raw_count=native_raw_count,raw_admitted=len(admitted),raw_admitted_omitted=len(admitted-set(self.by_raw)),
            admitted_target_raw_identity_unknown=admitted_unknown,clean_ref_targets=self.ref_counts['clean_ref_targets'],
            clean_marker_scope_lost_targets=self.ref_counts['clean_marker_scope_lost_targets'],
            target_outcomes_recorded=targets_seen,target_outcomes_omitted=max(0,len(targets)-targets_seen),
            records=self.records)

def begin(cycle,*args):
    return cycle.begin(*args) if cycle is not None else None

def mark(cycle,rec,**fields):
    if cycle is not None:cycle.mark(rec,**fields)

def route_scope(cycle,rec,clean_route,allowed):
    if cycle is not None:cycle.route_scope(rec,clean_route,allowed)

def reference(cycle,rec,marked,actual):
    if cycle is not None:cycle.reference(rec,marked,actual)

def classify(cycle,rec):
    if cycle is not None:cycle.classify(rec)

@contextmanager
def scope(cycle,rec,stage):
    if cycle is None or rec is None:
        yield
        return
    token=_CONTEXT.set((cycle,rec,stage))
    try:yield
    finally:_CONTEXT.reset(token)

def note(reason):
    ctx=_CONTEXT.get()
    if ctx is None:return
    cycle,rec,stage=ctx
    try:
        k=_reason(reason)
        checks=rec['checks'].setdefault(stage,{})
        checks[k]=checks.get(k,0)+1
    except Exception:cycle.errors+=1

def h1_refusal(stop,distance,entry,quote_gap,floor,ceiling,*,old_stop_ok=True,spread_ok=True):
    """Explain the first failed guard of the existing H1 stop predicate.
    Only the already-refused case calls this; no result feeds back to trading.
    """
    if _CONTEXT.get() is None:return
    try:
        if not stop>0:reason='H1_STOP_NONPOSITIVE'
        elif not floor-1e-10<=distance/entry<=ceiling+1e-10:
            reason=('H1_STOP_BELOW_MIN_1_2_PCT' if distance/entry<floor-1e-10 else
                'H1_STOP_ABOVE_MAX_3_PCT' if distance/entry>ceiling+1e-10 else 'H1_STOP_RANGE_UNKNOWN')
        elif not old_stop_ok:reason='H1_INSIDE_ORIGINAL_STOP'
        elif not quote_gap>0:reason='H1_STOP_WRONG_QUOTE_SIDE'
        elif not spread_ok:reason='H1_SPREAD_GT_20_PERCENT_RISK'
        else:reason='H1_REFUSAL_UNKNOWN'
        note(reason)
    except Exception:_CONTEXT.get()[0].errors+=1

def observe_nearest(c):
    ctx=_CONTEXT.get()
    if ctx is None:return
    cycle,rec,_=ctx
    try:
        if len(rec['nearest_targets'])>=4:
            rec['nearest_targets_omitted']+=1;return
        rr=c.get('rr')
        rr=float(rr) if type(rr) in (float,int) and math.isfinite(rr) else None
        rec['nearest_targets'].append(dict(order_type=_reason(c.get('order_type')),kind=_reason(c.get('target_kind')),
            gross_rr=rr,band=_reason(c.get('v168_tp_band')) if c.get('v168_tp_band') is not None else None))
    except Exception:cycle.errors+=1
