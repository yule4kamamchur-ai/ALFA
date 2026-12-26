"""Primary BASE-only conditional historical price feasibility, not execution.
No I/O, no simulated fills, no forecast probability. Ordinary scan owns issuance.
"""
from contextlib import contextmanager
from copy import deepcopy
from contextvars import ContextVar
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
import math
import os
import alfa_alt_first_passage_diag as first_passage
from statistics import mean

VERSION='ALFA_PRIMARY_ALT_BASE_PRICE_PATH_V1'
ZONE_VERSION='ALFA_PRIMARY_ALT_BASE_OPPOSING_ZONE_V1'
ZONE_SOURCE='OPPOSING_ZONE'
ZONE_FIELDS=('kind','side','low','high','known','step','touches','atr')
FIELDS=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')
PROOF='primary_alt_horizon_proof'
JIT_ORIGIN='primary_alt_jit_origin'
DIGEST='primary_alt_horizon_sha256'
SOURCE='_primary_alt_source'
READY='_primary_alt_inputs_ready_ms'
_SCOPE=ContextVar('primary_alt_price_path',default=None)
_DIAGNOSTIC=ContextVar('primary_alt_price_path_diagnostic',default=None)
MAX_DIAGNOSTIC_ROWS=10000
SOURCE_DIAG_VERSION='ALFA_ALT_BASE_SOURCE_MISSING_V1'
SOURCE_DIAG_PRODUCERS=tuple(f'{kind}_{step}' for kind in ('SWING','OPPOSING_ZONE') for step in ('M1','M5','M15','H1','H4'))+('UNKNOWN',)
SOURCE_DIAG_REASONS=('UNSUPPORTED_PRODUCER','MERGED_ALLOWED_DIFFERENT_PRICE','EXACT_ALLOWED_SOURCE_PRESENT_BUT_MISSING','UNKNOWN')
SOURCE_DIAG_HANDOFF=('MISSING_AT_MERGE','MISSING_AT_FORWARD','MISSING_BEFORE_ISSUE','NOT_APPLICABLE','UNKNOWN')
_SOURCE_DIAG_TF={60000:'M1',300000:'M5',900000:'M15',3600000:'H1',14400000:'H4'}
LEGACY_BASE_STATUS=('VERIFIED_CONDITIONAL_PRICE_PATH','NOT_ATTEMPTED_INPUT_CLOCK','NOT_ATTEMPTED_SOURCE_MISSING','NOT_ATTEMPTED_FRAME_MISSING',
             'NOT_ATTEMPTED_H4_DISABLED',
             'TARGET_POLICY_UNKNOWN','TARGET_IDENTITY_UNKNOWN','TARGET_CLOCK_UNKNOWN','TARGET_GEOMETRY_UNKNOWN','SOURCE_UNKNOWN',
             'FRAME_UNKNOWN','SOURCE_PIVOT_UNKNOWN','SOURCE_CLOCK_UNKNOWN','SOURCE_GEOMETRY_UNKNOWN','ATR_HISTORY_UNKNOWN',
             'H4_LIVENESS_UNKNOWN','H4_TARGET_ALREADY_TOUCHED','NO_COMPATIBLE_WINDOWS','NO_TP_FIRST','EVALUATION_ERROR','ISSUE_ERROR')
OPPOSING_ZONE_STATUS=('OPPOSING_ZONE_REPLAY_UNKNOWN','OPPOSING_ZONE_LIVENESS_UNKNOWN','OPPOSING_ZONE_TARGET_ALREADY_TOUCHED','OPPOSING_ZONE_DISTAL_BREACHED')
BASE_STATUS=LEGACY_BASE_STATUS+OPPOSING_ZONE_STATUS
M1=60000
M15=900000
H1=3600000
H4=14400000
SWING_SOURCE_STEPS=(M15,H1,H4)
N=16  # existing fixed 240m M15 first-passage window
MAX_BARS=145

def _num(x):return type(x) in (int,float) and math.isfinite(x)
def _time(x):return type(x) is int and x>0
def _digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

@contextmanager
def cycle(now,rows,enabled,*,opposing_zone=False):
    ready={}
    for r in rows:
        if isinstance(r,dict) and isinstance(r.get('symbol'),str):
            sym=r['symbol'];ready[sym]=None if sym in ready else r.get(READY)
    token=_SCOPE.set((now,ready,{},opposing_zone is True) if enabled and any(_time(v) and v<now for v in ready.values()) else None)
    # A nested JIT t1 historical reissue is NOT a second observed t0
    # candidate. Only the explicitly requested outer native scope observes.
    observer=None;observer_failed=False
    if enabled is True and first_passage.requested() and _DIAGNOSTIC.get() is None:
        try:observer=first_passage.Observer(now)
        except Exception:observer_failed=True  # preserve native decisions/audits
    diagnostic=_DIAGNOSTIC.set({'now':now,'rows':{},'observed':set(),'failed':False,'source_rows':{},'source_failed':False,'source_offers':{},'offer_failed':False,'first_passage':observer,'first_passage_failed':observer_failed} if enabled else None)
    try:yield
    finally:
        _DIAGNOSTIC.reset(diagnostic)
        _SCOPE.reset(token)

def active():return _SCOPE.get() is not None

def opposing_zone_enabled():
    scope=_SCOPE.get()
    return scope is not None and scope[3]


def base_statuses():
    # Preserve the legacy public diagnostic dictionary exactly when OFF.
    return BASE_STATUS if opposing_zone_enabled() else LEGACY_BASE_STATUS


def _diagnostic_key(c):
    # Same frozen target identity across native tag/TTL copies; no exported ID.
    return _digest([c.get(k) for k in FIELDS+('v167_route','signal_known_ts','tick','target_kind','v168_tp_band')])

def note_diagnostic(c,now,status):
    d=_DIAGNOSTIC.get()
    if d is None:return
    try:
        if d['failed']:return
        if d['now']!=now or c.get('primary_target_origin')!='ALTERNATIVE_BASE' or status not in base_statuses():
            d['failed']=True;return
        key=_diagnostic_key(c);rows=d['rows']
        observer=d.get('first_passage')
        if observer is not None:
            try:observer.status(key,status)
            except Exception:d['first_passage_failed']=True
        if key in rows:
            if rows[key]!=status:d['failed']=True
        elif len(rows)>=MAX_DIAGNOSTIC_ROWS:d['failed']=True
        else:rows[key]=status
    except Exception:d['failed']=True

def diagnostic_status(c,now):
    origin=c.get('primary_target_origin')
    if origin=='ALTERNATIVE_EXT':return 'NOT_EVALUATED_BY_CATEGORICAL_GATE'
    if origin in ('NATIVE_DETECTOR','NATIVE_BASE'):return 'NATIVE_NOT_APPLICABLE'
    if origin!='ALTERNATIVE_BASE':return 'NOT_EVALUATED_INVALID_ORIGIN'
    d=_DIAGNOSTIC.get()
    if d is None or d['failed'] or d['now']!=now:return None
    try:
        key=_diagnostic_key(c);reason=d['rows'].get(key)
        if (reason not in base_statuses() or (reason=='VERIFIED_CONDITIONAL_PRICE_PATH' and not live_verified(c)) or
                (reason!='VERIFIED_CONDITIONAL_PRICE_PATH' and (PROOF in c or DIGEST in c))):
            d['failed']=True;return None
        d['observed'].add(key)
        return reason
    except Exception:d['failed']=True;return None

def diagnostic_complete(now):
    d=_DIAGNOSTIC.get()
    return bool(d is not None and d['now']==now and not d['failed'] and d['rows'].keys()==d['observed'])

def _source_key(c):
    # Source is recorded before target policy tags and joined after native tags.
    # No identity or price leaves the process in this aggregate.
    return _digest([c.get(k) for k in FIELDS+('v167_route','signal_known_ts','tick','target_kind')])

def source_trace(now):
    """A per-levels-call, bounded sidecar; never changes native targets."""
    try:
        d=_DIAGNOSTIC.get()
        return {'raw':{},'merged':{},'failed':False} if d is not None and d['now']==now and not d['source_failed'] else None
    except Exception:return None

def source_raw(trace,raw,kind,step,*,opposing_zone=False):
    if trace is None:return
    try:
        if trace['failed']:return
        if len(trace['raw'])>=MAX_DIAGNOSTIC_ROWS:raise ValueError('SOURCE_TRACE_CAP')
        producer=f'{kind}_{_SOURCE_DIAG_TF.get(step,"UNKNOWN")}'
        if producer not in SOURCE_DIAG_PRODUCERS:producer='UNKNOWN'
        # Independent producer classification, not inferred from presence of SOURCE.
        trace['raw'][id(raw)]=(producer,step in SWING_SOURCE_STEPS and (kind=='SWING' or
            (kind==ZONE_SOURCE and opposing_zone is True and opposing_zone_enabled())))
    except Exception:trace['failed']=True

def source_merge(trace,merged,raw,*,new,exact):
    if trace is None:return
    try:
        if trace['failed']:return
        producer,allowed=trace['raw'][id(raw)]
        if new:
            if len(trace['merged'])>=MAX_DIAGNOSTIC_ROWS:raise ValueError('SOURCE_TRACE_CAP')
            trace['merged'][id(merged)]=(producer,allowed,False)
        else:
            first,has_exact,has_other=trace['merged'][id(merged)]
            trace['merged'][id(merged)]=(first,has_exact or (allowed and exact),has_other or (allowed and not exact))
    except Exception:trace['failed']=True

def source_target(trace,merged,target,now):
    """Record only immutable classification and actual handoff booleans."""
    if trace is None:return
    d=_DIAGNOSTIC.get()
    if d is None:return
    try:
        if d['now']!=now or d['source_failed']:return
        key=_source_key(target);rows=d['source_rows']
        value=None
        if not trace['failed']:
            producer,exact,other=trace['merged'][id(merged)]
            value=(producer,exact,other,SOURCE in merged,SOURCE in target)
        if key in rows:
            if rows[key]!=value:rows[key]=None  # ambiguous producer, never pick a convenient witness
        elif len(rows)>=MAX_DIAGNOSTIC_ROWS:d['source_failed']=True
        else:rows[key]=value
    except Exception:d['source_failed']=True

def source_missing_report(targets,snapshots,history_statuses,outcomes,now):
    """Aggregate only native ALTERNATIVE_BASE actual SOURCE_MISSING refusals.
    Known stable variant identity is identical to the existing origin audit.
    Conflicting observations of the same variant count as UNKNOWN once.
    No raw producer coordinates, IDs, hashes or prices are exported.
    """
    unavailable={'version':SOURCE_DIAG_VERSION,'status':'INCOMPLETE'}
    try:
        d=_DIAGNOSTIC.get()
        if (d is None or d['now']!=now or d['source_failed'] or
            not len(targets)==len(snapshots)==len(history_statuses)==len(outcomes) or
            len(targets)>MAX_DIAGNOSTIC_ROWS):return unavailable
        counts=dict.fromkeys(SOURCE_DIAG_REASONS,0)
        producers=dict.fromkeys(SOURCE_DIAG_PRODUCERS,0)
        handoffs=dict.fromkeys(SOURCE_DIAG_HANDOFF,0)
        unique={};unknown_identity=total=0
        for (_,c,_),snap,hs,outcome in zip(targets,snapshots,history_statuses,outcomes):
            if hs!='NOT_ATTEMPTED_SOURCE_MISSING' or outcome!='ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN':continue
            if snap is None or snap[0]!='ALTERNATIVE_BASE':return unavailable
            total+=1
            data=d['source_rows'].get(_source_key(c))
            producer=reason=handoff='UNKNOWN'
            if data is not None:
                producer,exact,other,merged,forwarded=data
                if exact:
                    reason='EXACT_ALLOWED_SOURCE_PRESENT_BUT_MISSING'
                    handoff='MISSING_AT_MERGE' if not merged else 'MISSING_AT_FORWARD' if not forwarded else 'MISSING_BEFORE_ISSUE'
                elif other:
                    reason='MERGED_ALLOWED_DIFFERENT_PRICE';handoff='NOT_APPLICABLE'
                elif producer!='UNKNOWN':
                    reason='UNSUPPORTED_PRODUCER';handoff='NOT_APPLICABLE'
            counts[reason]+=1;producers[producer]+=1;handoffs[handoff]+=1
            variant=snap[5]
            if variant is None:unknown_identity+=1
            elif variant in unique:
                if unique[variant]!=reason:unique[variant]='UNKNOWN'
            else:unique[variant]=reason
        by_unique=dict.fromkeys(SOURCE_DIAG_REASONS,0)
        for reason in unique.values():by_unique[reason]+=1
        return dict(version=SOURCE_DIAG_VERSION,status='OBSERVED',observations=total,
                    by_reason=counts,by_producer=producers,by_handoff=handoffs,
                    known_unique_variants=len(unique),unknown_variant_identity_observations=unknown_identity,
                    unique_variants_by_reason=by_unique)
    except Exception:return unavailable

def _ohlc(row):
    return list(row) if isinstance(row,(list,tuple)) else [row.ts,row.open,row.high,row.low,row.close]

def _valid_prices(bar):
    return (all(_num(x) and x>0 for x in bar[1:]) and
            bar[3]<=min(bar[1],bar[4])<=max(bar[1],bar[4])<=bar[2])

def _frame(rows,step,cutoff):
    out=[]
    for b in rows:
        v=_ohlc(b)
        if len(v)!=5 or not _time(v[0]) or v[0]%step:return None
        if v[0]+step>=cutoff:continue  # strictly prior to event/decision
        if not _valid_prices(v):return None
        out.append(v)
    out=out[-MAX_BARS:]
    if len(out)<15 or not all(b[0]-a[0]==step for a,b in zip(out,out[1:])):return None
    if not 0<cutoff-(out[-1][0]+step)<=step:return None
    return out

def _exact_interval(rows,step,first,end):
    """Return exactly the expected closed rows, rejecting gaps and duplicates."""
    by_time={}
    for row in rows:
        bar=_ohlc(row)
        if len(bar)!=5 or not _time(bar[0]):return None
        ts=bar[0]
        if not first<=ts<end:continue
        if ts%step or ts in by_time or not _valid_prices(bar):return None
        by_time[ts]=bar
    times=range(first,end,step)
    if any(t not in by_time for t in times):return None
    return [by_time[t] for t in times]

def _h4_quote(c):
    return [c.get('quote_ts'),c.get('bid'),c.get('ask')]

def _h4_liveness(c,closed_m1,signal,now):
    # Cover every closed minute overlapping the signal, including a partial
    # first minute conservatively. The observed BBO anchors the open minute.
    # This is closed-bar/quote evidence, not continuous intraminute tick data.
    end=now//M1*M1
    first=min(signal//M1*M1,end-M1)
    quote=_h4_quote(c)
    ts,bid,ask=quote
    if (c.get('quote_valid') is not True or not _time(ts) or not max(signal,end)<=ts<=now or
            not all(_num(x) for x in (bid,ask)) or not 0<bid<=ask or end-first>11*M1):
        return None,None,'H4_LIVENESS_UNKNOWN'
    bars=_exact_interval(closed_m1,M1,first,end)
    if not bars:return None,None,'H4_LIVENESS_UNKNOWN'
    side=c['side'];tp=c['tp']
    if (side*((ask if side==1 else bid)-tp)>=0 or
            any(side*(bar[2 if side==1 else 3]-tp)>=0 for bar in bars)):
        return None,None,'H4_TARGET_ALREADY_TOUCHED'
    return bars,quote,None

def _atr(rows):
    r=rows[-15:]
    return mean(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(r,r[1:]))

def _er(rows):
    r=rows[-9:];path=sum(abs(b[4]-a[4]) for a,b in zip(r,r[1:]))
    return abs(r[-1][4]-r[0][4])/path if path else 0.

def _round(p,tick,side):
    p,t=Decimal(str(p)),Decimal(str(tick))
    return float((p/t).to_integral_value(rounding=ROUND_FLOOR if side==1 else ROUND_CEILING)*t)

def _opposing_zone_frame(rows, step, now):
    frame=[]
    for row in rows:
        bar=_ohlc(row)
        if len(bar)!=5 or not _time(bar[0]) or bar[0]%step:
            return None
        if bar[0]+step>now:
            continue
        if not _valid_prices(bar):
            return None
        frame.append(bar)
    frame=frame[-180:]
    if (len(frame)<17 or frame[-1][0]+step!=now//step*step
            or any(b[0]-a[0]!=step for a,b in zip(frame,frame[1:]))):
        return None
    return frame


def _verify_opposing_zone(c, source, frames, cutoff, now):
    # Import lazily: the native producer imports the target module.
    from types import SimpleNamespace
    from mexc_smc_v1686 import structure_map

    if set(source)!={'source_type','zone'}:
        return None
    zone=source['zone'];side=c['side'];step=zone['step'];known=zone['known']
    if (type(zone) is not dict or set(zone)!=set(ZONE_FIELDS) or
            zone['kind'] not in ('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS') or
            type(step) is not int or step not in frames or type(zone['side']) is not int or zone['side']!=-side or
            not _time(known) or known%step or known>=cutoff or
            type(zone['touches']) is not int or zone['touches']<0 or
            not all(_num(zone[k]) and zone[k]>0 for k in ('low','high','atr')) or zone['low']>=zone['high']):
        return None
    level=zone['low'] if side==1 else zone['high']
    distance=side*(level-c['entry'])
    if distance<=c['tick'] or _round(c['entry']+side*distance,c['tick'],side)!=c['tp']:
        return None
    frame=_opposing_zone_frame(frames[step],step,now)
    if frame is None:
        return None
    series_index=SWING_SOURCE_STEPS.index(step)+2

    def replay(rows, at):
        series=[() for _ in range(5)]
        # structure_map and scale use OHLC only.
        series[series_index]=[SimpleNamespace(ts=t,open=o,high=hi,low=lo,close=cl) for t,o,hi,lo,cl in rows]
        return structure_map(series,at,c['tick'])

    if sum(z==zone for z in replay(frame, now))!=1:
        return None
    prefix=[bar for bar in frame if bar[0]+step<cutoff]
    matches=[z for z in replay(prefix, cutoff)
             if all(z[k]==zone[k] for k in ZONE_FIELDS if k!='touches')]
    if len(matches)!=1:
        return None
    return frame, matches[0]['touches']


def _opposing_zone_distal_liveness(zone,tick,frames,now):
    # structure_map has already checked closed bars at the source timeframe.
    # Cover exactly the open source candle's closed lower-TF remainder. This
    # decision-time liveness check cannot invent a formation/price-path input
    # before the signal cutoff; it only refuses an observed later breach.
    step=zone['step'];start=now//step*step;cursor=start;end=now//M1*M1
    coverage=[];overlap=[]
    for lower in (H1,M15,M1):
        if lower>=step:continue
        observed={}
        # Coarse coverage is necessary, but cannot overrule an observed closed
        # lower-frame distal breach within that same source-candle tail. Store
        # all supplied relevant smaller rows; missing redundant rows are OK.
        for row in frames.get(lower,()):
            bar=_ohlc(row)
            if not bar or not _time(bar[0]):return None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'
            ts=bar[0]
            if ts<start or ts+lower>end:continue  # ignore future/open/outside bars
            if len(bar)!=5 or ts%lower or ts in observed or not _valid_prices(bar):
                return None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'
            observed[ts]=bar
            if (bar[3]<zone['low']-tick if zone['side']==1 else bar[2]>zone['high']+tick):
                return None,'OPPOSING_ZONE_DISTAL_BREACHED'
        stop=end//lower*lower
        selected=set()
        if stop>cursor:
            bars=_exact_interval(observed.values(),lower,cursor,stop)
            if bars is None:return None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'
            coverage.append([lower,bars]);selected={b[0] for b in bars};cursor=stop
        extra=[observed[t] for t in sorted(observed) if t not in selected]
        if extra:overlap.append([lower,extra])
    if cursor!=end:return None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'
    return dict(coverage=coverage,overlap=overlap),None


def _merge_zone_receipt_rows(a,b):
    # A lower-frame witness may overlap the separately bound signal-prefix
    # or post-signal M1 data. Equal rows can be shared; conflicting copies fail.
    merged={}
    for row in (*a,*b):
        bar=_ohlc(row)
        if len(bar)!=5 or not _time(bar[0]) or not _valid_prices(bar):
            return None
        if bar[0] in merged and merged[bar[0]]!=bar:return None
        merged[bar[0]]=bar
    return [merged[t] for t in sorted(merged)]


def verify_alt_horizon(c,closed_m15,closed_h1,now_ms,*,closed_h4=(),closed_m1=(),opposing_zone=False,_diagnostic=None,_path_observation=None):
    """Return a deterministic, replayable price-path receipt or None (UNKNOWN).
    The caller's ordinary scope supplies actual input readiness and representative.
    Bars received in this scan are decision-known; no historical receive time is invented.
    """
    def unknown(reason):
        if _diagnostic is not None:
            try:_diagnostic(reason)
            except Exception:pass
        return None
    try:
        if c.get('primary_target_origin')!='ALTERNATIVE_BASE' or c.get('v168_tp_band')!='BASE' or c.get('target_kind')!='V1684_CONFIRMED_ZONE':return unknown('TARGET_POLICY_UNKNOWN')
        frozen=[c.get(k) for k in FIELDS]
        if _digest(c.get('primary_target_frozen'))!=_digest(frozen) or not all(x is not None and type(x) is not bool for x in frozen):return unknown('TARGET_IDENTITY_UNKNOWN')
        if not all(isinstance(c.get(k),str) and c[k] for k in ('symbol','v167_route')) or any(not ((type(c.get(k)) is str and c[k]) or (type(c.get(k)) is int and c[k]>0)) for k in ('signal_event_key','signal_id')) or c.get('order_type') not in ('MARKET','LIMIT'):return unknown('TARGET_IDENTITY_UNKNOWN')
        ready=c.get(READY);signal=c.get('signal_known_ts')
        if not all(_time(x) for x in (now_ms,ready,signal)) or not (ready<now_ms and signal<=now_ms):return unknown('TARGET_CLOCK_UNKNOWN')
        cutoff=min(signal,now_ms)
        side=c['side'];entry,sl,tp,tick=(c[k] for k in ('entry','stop','tp','tick'))
        if type(side) is not int or side not in (-1,1) or not all(_num(x) and x>0 for x in (entry,sl,tp,tick)):return unknown('TARGET_GEOMETRY_UNKNOWN')
        risk=side*(entry-sl);gain=side*(tp-entry)
        if risk<=0 or gain<=0 or not 1.8-1e-8<=gain/risk<=2.5+1e-8:return unknown('TARGET_GEOMETRY_UNKNOWN')
        source=c.get(SOURCE)
        is_zone=type(source) is dict and source.get('source_type')==ZONE_SOURCE
        if is_zone:
            if opposing_zone is not True or c['v167_route']=='MEMORY_RETEST':return unknown('SOURCE_UNKNOWN')
            m=_frame(closed_m15,M15,cutoff);h=_frame(closed_h1,H1,cutoff)
            if not m or not h:return unknown('FRAME_UNKNOWN')
            zone_proof=_verify_opposing_zone(c,source,
                {M15:closed_m15,H1:closed_h1,H4:closed_h4},cutoff,now_ms)
            if zone_proof is None:return unknown('OPPOSING_ZONE_REPLAY_UNKNOWN')
            distal_witness,reason=_opposing_zone_distal_liveness(source['zone'],tick,
                {H1:closed_h1,M15:closed_m15,M1:closed_m1},now_ms)
            if reason:return unknown(reason)
            minutes,quote,reason=_h4_liveness(c,closed_m1,signal,now_ms)
            if reason:return unknown(reason.replace('H4_','OPPOSING_ZONE_',1))
        else:
            if type(source) is not dict or set(source)!={'step','center_ts','native_level','distance','confirmed_ms'} or type(source['step']) is not int or source['step'] not in SWING_SOURCE_STEPS or not _time(source['center_ts']) or not all(_num(source[k]) for k in ('native_level','distance')):return unknown('SOURCE_UNKNOWN')
            step=source['step'];center_ts=source['center_ts']
            if step==H4 and center_ts+2*H4>=cutoff:return unknown('SOURCE_CLOCK_UNKNOWN')
            m=_frame(closed_m15,M15,cutoff);h=_frame(closed_h1,H1,cutoff)
            if not m or not h:return unknown('FRAME_UNKNOWN')
            if step==H4:
                pivot=_exact_interval(closed_h4,H4,center_ts-H4,center_ts+2*H4)
                if not pivot:return unknown('SOURCE_PIVOT_UNKNOWN')
            else:
                src=m if step==M15 else h
                hits=[i for i,b in enumerate(src) if b[0]==center_ts]
                if len(hits)!=1:return unknown('SOURCE_PIVOT_UNKNOWN')
                ix=hits[0]
                if ix<=0 or ix>=len(src)-1:return unknown('SOURCE_PIVOT_UNKNOWN')
                pivot=src[ix-1:ix+2]
            before,center,after=pivot;p=center[2 if side==1 else 3]
            if not _time(source['confirmed_ms']) or source['confirmed_ms']!=after[0]+source['step'] or source['confirmed_ms']>=cutoff:return unknown('SOURCE_CLOCK_UNKNOWN')
            if source['native_level']!=p or source['distance']!=side*(p-entry) or source['distance']<=tick:return unknown('SOURCE_GEOMETRY_UNKNOWN')
            if not all(side*(p-x[2 if side==1 else 3])>=tick*.5 for x in (before,after)):return unknown('SOURCE_GEOMETRY_UNKNOWN')
            if _round(entry+side*source['distance'],tick,side)!=tp:return unknown('SOURCE_GEOMETRY_UNKNOWN')
            if step==H4:
                minutes,quote,reason=_h4_liveness(c,closed_m1,signal,now_ms)
                if reason:return unknown(reason)
        a,ah=_atr(m),_atr(h)
        if not all(_num(x) and x>0 for x in (a,ah)) or len(m)<N+16:return unknown('ATR_HISTORY_UNKNOWN')
        # The existing fixed 240m M15 model: contiguous disjoint historical
        # windows, ATR ratio .4..2.5, ER difference<=.25, direction agreement,
        # STOP wins same-bar ambiguity. Only a demonstrated price path, no fill.
        current=m[-1][4]-m[-9][4];er=_er(m)
        target_units=gain/a;stop_units=risk/a;paths=[]
        for i in range(len(m)-N-1,14,-N):
            pre=m[i-14:i+1];future=m[i+1:i+N+1];v=_atr(pre)
            if not v or not .4<=v/a<=2.5 or abs(er-_er(pre))>.25:continue
            trend=m[i][4]-m[i-8][4]
            if abs(current)>.5*a and current*trend<0:continue
            ref=m[i][4];outcome='TIMEOUT';event=future[-1][0]+M15
            for b in future:
                fav=side*((b[2] if side==1 else b[3])-ref)/v
                adv=-side*((b[3] if side==1 else b[2])-ref)/v
                if adv>=stop_units:outcome='STOP';event=b[0]+M15;break
                if fav>=target_units:outcome='TP';event=b[0]+M15;break
            paths.append([pre[-1][0]+M15,future[-1][0]+M15,event,outcome])
        if _path_observation is not None:
            try:_path_observation(len(m),len(h),cutoff,tuple(tuple(p) for p in paths))
            except Exception:pass  # observation is never an additional gate
        if not any(x[3]=='TP' for x in paths):return unknown('NO_TP_FIRST' if paths else 'NO_COMPATIBLE_WINDOWS')
        proof=dict(version=ZONE_VERSION if is_zone else VERSION,status='OBSERVED_CONDITIONAL_PRICE_PATH',frozen=frozen,route=c['v167_route'],
            origin=c['primary_target_origin'],source=dict(source),signal_known_ts=signal,input_ready_ms=ready,asof_ms=now_ms,
            cutoff_ms=cutoff,tick=tick,atr_m15=a,atr_h1=ah,target_atr_m15=target_units,target_atr_h1=gain/ah,
            stop_atr_m15=stop_units,horizon_min=240,paths=paths,closed_m15=m,closed_h1=h)
        if is_zone:
            frame,touches=zone_proof
            proof.update(source_type=ZONE_SOURCE,zone_frame=frame,touches_at_cutoff=touches,
                distal_liveness=distal_witness,closed_m1=minutes,decision_quote=quote)
        elif step==H4:proof.update(closed_h4=pivot,closed_m1=minutes,h4_quote=quote)
        return proof
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError,AttributeError):return unknown('EVALUATION_ERROR')

def issue(c,m15,h1,now,source,*,closed_h4=(),closed_m1=()):
    s=_SCOPE.get()
    d=_DIAGNOSTIC.get()
    observer=d.get('first_passage') if d is not None and d['now']==now else None
    path_observation=None
    if observer is not None:
        try:
            key=_diagnostic_key(c)
            observer.offer(key,source)
            path_observation=lambda n_m,n_h,cutoff,paths:observer.paths(key,n_m,n_h,cutoff,paths)
        except Exception:observer.errors+=1
    if not s or s[0]!=now or not source:
        note_diagnostic(c,now,'NOT_ATTEMPTED_INPUT_CLOCK' if not s or s[0]!=now else 'NOT_ATTEMPTED_SOURCE_MISSING')
        return
    try:
        # Roll back new H4 admissions without invalidating already placed
        # orders whose leverage witnesses replay this source format.
        is_zone=source.get('source_type')==ZONE_SOURCE
        if s[3]:
            d=_DIAGNOSTIC.get()
            if d is not None:
                try:
                    zone=source.get('zone') or {};step=zone.get('step') if is_zone else source.get('step')
                    offer=(ZONE_SOURCE if is_zone else 'SWING',_SOURCE_DIAG_TF.get(step,'UNKNOWN'),
                           zone.get('kind') if zone.get('kind') in ('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS') else None)
                    key=_diagnostic_key(c);offers=d['source_offers']
                    if key in offers and offers[key]!=offer:offers[key]=None
                    elif key not in offers:
                        if len(offers)>=MAX_DIAGNOSTIC_ROWS:d['offer_failed']=True
                        else:offers[key]=offer
                except Exception:d['offer_failed']=True
        if is_zone and not s[3]:
            note_diagnostic(c,now,'NOT_ATTEMPTED_SOURCE_MISSING')
            return
        if source.get('step')==H4 and os.getenv('ALFA_PRIMARY_H4_BASE_PROOF','true').strip().lower()!='true':
            note_diagnostic(c,now,'NOT_ATTEMPTED_H4_DISABLED')
            return
        ready=s[1].get(c.get('symbol'))
        d={**c,SOURCE:source,READY:ready}
        proof=verify_alt_horizon(d,m15,h1,now,closed_h4=closed_h4,closed_m1=closed_m1,opposing_zone=s[3],
            _diagnostic=lambda reason:note_diagnostic(c,now,reason),_path_observation=path_observation)
        if proof is None:return
        digest=_digest(proof);s[2][digest]=deepcopy(proof)
        c[PROOF]=proof;c[DIGEST]=digest
        note_diagnostic(c,now,'VERIFIED_CONDITIONAL_PRICE_PATH')
    except (TypeError,ValueError,OverflowError):
        note_diagnostic(c,now,'ISSUE_ERROR')
        return

def live_verified(c):
    s=_SCOPE.get()
    try:
        p=c[PROOF];d=c[DIGEST]
        return bool(s and p['asof_ms']==s[0] and d in s[2] and d==_digest(p) and p==s[2][d] and
            _digest(p['frozen'])==_digest([c.get(k) for k in FIELDS])==_digest(c.get('primary_target_frozen')) and
            p['route']==c.get('v167_route') and p['signal_known_ts']==c.get('signal_known_ts') and
            p['tick']==c.get('tick') and c.get('primary_target_origin')=='ALTERNATIVE_BASE' and
            c.get('v168_tp_band')=='BASE' and c.get('target_kind')=='V1684_CONFIRMED_ZONE' and
            (p.get('version')!=ZONE_VERSION or s[3]) and
            (p.get('version')!=ZONE_VERSION and p['source'].get('step')!=H4 or
                (c.get('quote_valid') is True and p['decision_quote' if p.get('version')==ZONE_VERSION else 'h4_quote']==_h4_quote(c))))
    except (KeyError,TypeError,ValueError,OverflowError):return False

def historical_verified(c,now,*,opposing_zone=False):
    try:
        p=c[PROOF];d=c[DIGEST]
        if p['asof_ms']!=now or d!=_digest(p):return False
        base={**c,SOURCE:p['source'],READY:p['input_ready_ms']}
        is_zone=p.get('version')==ZONE_VERSION
        if is_zone and opposing_zone is not True:return False
        if is_zone or p['source'].get('step')==H4:
            qt=p['decision_quote' if is_zone else 'h4_quote'][0]
            if c.get('quote_ts',qt)!=qt or c.get('quote_valid',True) is not True:return False
            base.update(quote_ts=qt,quote_valid=True)
        frames=_receipt_frames(p)
        if frames is None:return False
        return _digest(verify_alt_horizon(base,frames[M15],frames[H1],now,
            closed_h4=frames[H4],closed_m1=frames[M1],opposing_zone=is_zone))==d
    except (KeyError,TypeError,ValueError,OverflowError,IndexError,AttributeError):return False


def _receipt_frames(p):
    is_zone=p.get('version')==ZONE_VERSION
    frames={M15:p['closed_m15'],H1:p['closed_h1'],H4:p.get('closed_h4',()),M1:p.get('closed_m1',())}
    if is_zone:
        step=p['source']['zone']['step']
        frames[step]=p['zone_frame']
        tail=p['distal_liveness']
        if type(tail) is not dict or set(tail)!={'coverage','overlap'}:return None
        for role in ('coverage','overlap'):
            seen=set()
            for lower,bars in tail[role]:
                if lower not in (H1,M15,M1) or lower>=step or lower in seen:return None
                seen.add(lower)
                frames[lower]=_merge_zone_receipt_rows(frames[lower],bars)
                if frames[lower] is None:return None
    return frames


def jit_eligible(c,nominal):
    """Only an existing trusted same-cycle BASE receipt; no historical-only uplift."""
    if c.get('v167_route')=='MEMORY_RETEST':return False
    if c.get('primary_target_origin') in ('NATIVE_BASE','NATIVE_DETECTOR'):return True
    if c.get('primary_target_origin')!='ALTERNATIVE_BASE':return False
    try:
        p=c[PROOF];s=_SCOPE.get()
        zone=p.get('version')==ZONE_VERSION
        if not (zone or (p.get('version')==VERSION and p['source'].get('step')==H4)):return False
        return bool(s and s[0]==nominal and live_verified(c) and historical_verified(c,nominal,opposing_zone=zone))
    except (TypeError,KeyError,ValueError):return False


@contextmanager
def jit_reissue(original,staged,nominal,decision):
    """Re-execute the native verifier at the actual clock, not relabel a proof.

    Same closed M1 prefix; no additional closed observations can appear.
    Native quote and frozen geometry are checked separately by the JIT gate.
    Original t0 proof and diagnostics stay in their ordinary scope.
    """
    if not jit_eligible(original,nominal):
        yield False;return
    if original.get('primary_target_origin')!='ALTERNATIVE_BASE':
        yield True;return
    if not (type(decision) is int and nominal<decision and decision//M1==nominal//M1):
        yield False;return
    p=original[PROOF];zone=p.get('version')==ZONE_VERSION
    frames=_receipt_frames(p)
    if frames is None:
        yield False;return
    with cycle(decision,[{'symbol':original['symbol'],READY:p['input_ready_ms']}],True,opposing_zone=zone):
        staged.pop(PROOF,None);staged.pop(DIGEST,None)
        issue(staged,frames[M15],frames[H1],decision,p['source'],closed_h4=frames[H4],closed_m1=frames[M1])
        q=staged.get(PROOF)
        valid=bool(q and live_verified(staged) and historical_verified(staged,decision,opposing_zone=zone)
            and q['asof_ms']==decision and {k:v for k,v in q.items() if k!='asof_ms'}=={k:v for k,v in p.items() if k!='asof_ms'})
        if valid:
            staged[JIT_ORIGIN]={'nominal_ms':nominal,'alt_t0_sha256':original[DIGEST]}
        yield valid


def jit_receipt_pair(c,staged,nominal,decision):
    """Final trusted sizing receipt must carry the actual replayed t1 proof."""
    if c.get('primary_target_origin')!='ALTERNATIVE_BASE':return {}
    if not jit_eligible(c,nominal):return None
    p=c[PROOF];q=staged.get(PROOF)
    marker=staged.get(JIT_ORIGIN)
    if not (type(marker) is dict and marker.get('nominal_ms')==nominal and marker.get('alt_t0_sha256')==c[DIGEST]
        and set(marker) in ({'nominal_ms','alt_t0_sha256'},{'nominal_ms','alt_t0_sha256','depth_receipt_sha256'}) and type(q) is dict and staged.get(DIGEST)!=c[DIGEST] and q.get('asof_ms')==decision
        and historical_verified(staged,decision,opposing_zone=p.get('version')==ZONE_VERSION)
        and {k:v for k,v in q.items() if k!='asof_ms'}=={k:v for k,v in p.items() if k!='asof_ms'}):
        return None
    return {'alt_t0_sha256':c[DIGEST],'alt_t1_sha256':staged[DIGEST]}


def retained_jit_verified(active,c,now):
    """Verify both causal receipts from immutable persisted source frames.
    Retained old non-JIT orders use their unchanged historical verifier.
    """
    try:
        from alfa_primary_depth_gate import _hash,MAX_AGE_MS,variant_id
        from mexc_microstructure_v164 import REST_DEPTH_LAYOUT
        w=active['primary_depth_admission'];p=c[PROOF]
        if w['version']!='ALFA_PRIMARY_FINAL_DEPTH_JIT_V1' or w['source_kind']!='REST_SYSTEM_JIT' or w['status']!='PASS' or w['reason'] is not None:return False
        t0,ts,rcv,t1,checked,age=(w[k] for k in ('nominal_ms','source_ts','receive_ts','jit_decision_ms','checked_ms','age_ms'))
        if not all(_time(x) for x in (t0,ts,rcv,t1,checked)) or type(age) is not int or not (t0<t1==now and t0<=ts<=rcv<=t1<=checked and t0//M1==checked//M1 and age==checked-ts and 0<=age<=MAX_AGE_MS):return False
        if c.get(JIT_ORIGIN)!={'nominal_ms':t0,'alt_t0_sha256':w['alt_t0_sha256'],'depth_receipt_sha256':jit_depth_receipt_digest(w)}:return False
        if w['alt_t1_sha256']!=c[DIGEST] or active[DIGEST]!=c[DIGEST] or w['variant_sha256']!=variant_id({**active,**c}):return False
        obs=w['alt_snapshot'];quote=p['decision_quote' if p.get('version')==ZONE_VERSION else 'h4_quote']
        if (type(obs) is not list or len(obs)!=8 or obs[:6]!=[c['symbol'],ts,rcv,quote[1],quote[2],REST_DEPTH_LAYOUT]
                or not all(_num(v) and -1<=v<=1 for v in obs[6:]) or not 0<obs[3]<obs[4]
                or w['snapshot_sha256']!=_hash(obs)):return False
        zone=p.get('version')==ZONE_VERSION
        if not (zone or (p.get('version')==VERSION and p['source'].get('step')==H4)):return False
        if not historical_verified(c,now,opposing_zone=zone):return False
        frames=_receipt_frames(p)
        base={**c,SOURCE:p['source'],READY:p['input_ready_ms'],'quote_ts':quote[0],'quote_valid':True}
        old=verify_alt_horizon(base,frames[M15],frames[H1],t0,closed_h4=frames[H4],closed_m1=frames[M1],opposing_zone=zone)
        return bool(old and w['alt_t0_sha256']==_digest(old)
                    and old['asof_ms']==t0 and {k:v for k,v in old.items() if k!='asof_ms'}=={k:v for k,v in p.items() if k!='asof_ms'})
    except (KeyError,ValueError,TypeError,OverflowError,AttributeError,IndexError):return False


def source_offer_report(targets,history_statuses,outcomes,now):
    """Bounded actual offered-source funnel, not count of structural formations.
    No raw IDs/price or raw private source frames; report unknown explicitly.
    """
    from collections import Counter
    from alfa_primary_depth_gate import variant_id
    d=_DIAGNOSTIC.get()
    try:
        if not (d and d['now']==now and not d['offer_failed'] and len(targets)==len(history_statuses)==len(outcomes)<=MAX_DIAGNOSTIC_ROWS):
            raise ValueError('COVERAGE')
        counts={};unique={};records=[];unknown=0
        for (_,c,option),hs,outcome in zip(targets,history_statuses,outcomes):
            if c.get('primary_target_origin')!='ALTERNATIVE_BASE':continue
            offer=d['source_offers'].get(_diagnostic_key(c))
            if offer is None:
                unknown+=1
                continue
            source,tf,kind=offer
            key=source+'_'+tf
            v=counts.setdefault(key,Counter())
            v['offered']+=1;v['verified']+=int(hs=='VERIFIED_CONDITIONAL_PRICE_PATH')
            v['admitted']+=int(outcome=='ADMITTED');v['funded_preview']+=int(option.get('money_ok') is True)
            vid=variant_id(c);event=c.get('signal_event_key')
            if vid is None:continue
            record=dict(variant_sha256=vid,event_sha256=_digest(event) if type(event) is str else None,
                        symbol=c.get('symbol'),side=c.get('side'),order_type=c.get('order_type'),source_type=source,source_tf=tf,zone_kind=kind,
                        horizon_status=hs,funded_preview=option.get('money_ok') is True,outcome=outcome)
            old=unique.get(vid)
            if vid not in unique:unique[vid]=record
            elif old!=record:unique[vid]=None
        records=[r for r in unique.values() if r is not None]
        records.sort(key=lambda r:r['outcome']!='ADMITTED')
        return dict(version='ATLAS_ALT_SOURCE_OFFERS_V1',status='OBSERVED',by_source={k:dict(v) for k,v in counts.items()},
                    missing_offer_observations=unknown,unique_variant_records=len(records),conflicting_variant_records=sum(v is None for v in unique.values()),
                    omitted=max(0,len(records)-64),records=records[:64],formation_counts='UNKNOWN_NOT_MEASURED')
    except Exception:return {'version':'ATLAS_ALT_SOURCE_OFFERS_V1','status':'INCOMPLETE'}


def jit_depth_receipt_digest(witness):
    # The native ranked loop assigns an observation ordinal after creation;
    # it is not part of the authority or economic/lifecycle witness.
    return _digest({k:v for k,v in witness.items() if k!='attempt_ordinal'})


def first_passage_report(targets,snapshots,statuses,now,parent_observed):
    d=_DIAGNOSTIC.get()
    observer=d.get('first_passage') if d is not None and d['now']==now else None
    if d is not None and d['now']==now and d.get('first_passage_failed'):
        return {'version':first_passage.VERSION,'status':'INCOMPLETE','reason':'OBSERVER_FAILURE'}
    if observer is None:return None
    try:
        if not parent_observed:
            return {'version':first_passage.VERSION,'status':'INCOMPLETE','reason':'NATIVE_ORIGIN_AUDIT_UNKNOWN'}
        return observer.report(targets,snapshots,statuses,_diagnostic_key)
    except Exception:
        return {'version':first_passage.VERSION,'status':'INCOMPLETE','reason':'OBSERVATION_UNKNOWN'}
