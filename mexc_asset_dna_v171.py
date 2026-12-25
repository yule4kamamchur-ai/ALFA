"""Asset-conditioned PAPER routing and causal profit-lock runner.
Old-policy observations inform rank and provisional Shadow quarantine, never claim a calibrated new-policy edge.
OHLC zones are proxies, not observations of resting client stops.
"""
from __future__ import annotations
import math, os
from statistics import mean
from contextvars import ContextVar
from mexc_direction import contiguous, scale
from mexc_geometry import directional_round
from mexc_potential_v1684 import complete
from mexc_opportunity import rates, cost_r
import mexc_supertrend_v166 as st

POLICY='V171_PROFIT_LOCK_RUNNER'
MIN_TP=8.; METAL_OIL_MIN_TP=7.; RISK_TARGET=4.5
SCHEMA_PREFIX="MEXC_V1711_"
SWEEP_ROUTES=("LIQUIDITY_SWEEP","SMC_SWEEP_MSS")
H1_STOP_MIN=.012; H1_STOP_MAX=.030
PREF={'OIL':('ST_M15_CONTROL','ST_M1_SHORT_PULLBACK','RETEST_12','MEMORY_RETEST','ST_M5_STRUCTURE','LOCAL_M5_BOS','LOCAL_M5_CONTINUATION'),
      'METAL':('MEMORY_RETEST','RETEST_12','SMC_ORDER_BLOCK','SMC_FVG','LIQUIDITY_SWEEP','SMC_SWEEP_MSS'),
      'ALT':('SMC_ACCUMULATION','LIQUIDITY_SWEEP','SMC_SWEEP_MSS','SMC_ORDER_BLOCK','SMC_FVG')}

def enabled():return os.getenv('BZU_V171_ASSET_DNA','false').lower() in ('true','1','yes')
def strict_risk():return os.getenv('BZU_V171_STRICT_RISK','false').lower() in ('true','1','yes')
def asset_class(symbol):return 'OIL' if symbol=='UKOIL_USDT' else 'METAL' if symbol=='XPT_USDT' else 'ALT'
def schema(c,band):return SCHEMA_PREFIX+asset_class(c['symbol'])+'_'+c['v167_route']+'_'+band

def minimum_tp(c):return MIN_TP if asset_class(c['symbol'])=='ALT' else METAL_OIL_MIN_TP
def full_risk_required(c):return strict_risk() or asset_class(c['symbol'])=='ALT'

def evidence(c,history,now):
    """First placed variant per episode, no future labels or cross-class transfer."""
    cls=asset_class(c['symbol']);side=c['side'];route=c['v167_route'];seen={};exact={};route_exact={};class_route={}
    for h in history:
        if not h.get('symbol') or asset_class(h.get('symbol'))!=cls or h.get('side')!=side or h.get('v167_route')!=route:continue
        end=h.get('closed_ts');start=h.get('placed_ts') or h.get('opened_ts');v=h.get('net_r');key=h.get('signal_event_key') or h.get('trade_id')
        if not key or not isinstance(end,int) or not isinstance(start,int) or not start<end<now or now-end>21*86400000 or h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR','QUOTE_EXIT_UNOBSERVED_INTRABAR') or h.get('close_origin')=='MANUAL' or h.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY' or not isinstance(v,(int,float)) or not math.isfinite(v):continue
        new_policy=h.get('alpha_exit_policy')==POLICY and str(h.get('model_schema') or '').startswith(SCHEMA_PREFIX)
        destinations=[]
        if new_policy:
            if h.get('source')=='SHADOW':continue
            destinations.append(class_route)
            if h.get('symbol')==c['symbol'] and h.get('route')==c['order_type']:
                destinations.append(route_exact)
                if h.get('model_schema')==c.get('model_schema'):destinations.append(exact)
        elif h.get('quality')=='OBSERVED_M1':destinations.append(seen)
        weight=.4 if h.get('quality')=='AMBIGUOUS_LIMIT_FILL' else 1.
        key=(h['symbol'],key);order=(start,str(h.get('model_schema')),str(h.get('signal_id')),end)
        for dest in destinations:
            if key not in dest or order<dest[key][0]:dest[key]=(order,max(-4.,min(6.,v)),weight)
    vals=[v for _,v,_ in seen.values()];new=[(v,w) for _,v,w in exact.values()];ew=sum(w for _,w in new);total=sum(v*w for v,w in new)
    rt=[(v,w) for _,v,w in route_exact.values()];rw=sum(w for _,w in rt);rs=sum(v*w for v,w in rt);rwins=sum(1 for v,_ in rt if v>0)
    cr=[(v,w) for _,v,w in class_route.values()];cw=sum(w for _,w in cr);cs=sum(v*w for v,w in cr);cwins=sum(1 for v,_ in cr if v>0)
    return dict(n=len(vals),prior_r=sum(vals)/(8+len(vals)),observed_mean_r=mean(vals) if vals else None,prior_wr=sum(v>0 for v in vals)/len(vals) if vals else None,exact_n=len(new),exact_effective_n=ew,exact_mean_r=total/ew if ew else None,exact_r=total/(8+ew),route_exact_n=len(rt),route_exact_effective_n=rw,route_exact_mean_r=rs/rw if rw else None,route_exact_sum_r=rs,route_exact_wins=rwins,class_route_n=len(cr),class_route_effective_n=cw,class_route_mean_r=cs/cw if cw else None,class_route_sum_r=cs,class_route_wins=cwins)

class EvidenceCache:
    """Scan-local index over the frozen history + probe-history snapshot.

    Preserve original iteration order, dedup rules and floating-point sums.
    Never store evidence across scans or share mutable results with candidates.
    """
    def __init__(self, history, now):
        self.now=now
        self.groups={}
        self.by_route={}
        self.cache={}
        for row in history:
            if row.get('symbol'):
                key=(asset_class(row['symbol']),row.get('side'),row.get('v167_route'))
                self.groups.setdefault(key,[]).append(row)
                if row.get('v167_route'):
                    self.by_route.setdefault(row['v167_route'],[]).append(row)

    def get(self,c):
        key=(c['symbol'],c['side'],c['v167_route'],c['order_type'],c.get('model_schema'))
        if key not in self.cache:
            group=(asset_class(c['symbol']),c['side'],c['v167_route'])
            self.cache[key]=evidence(c,self.groups.get(group,()),self.now)
        return dict(self.cache[key])


def _pivots(rows,side,step,depth=2):
    # side=1 -> lows behind long, side=-1 -> highs behind short.
    for i in range(depth,len(rows)-depth):
        around=rows[i-depth:i+depth+1];b=rows[i]
        if not contiguous(around,step,2*depth+1):continue
        level=b.low if side==1 else b.high
        if not all(side*((x.low if side==1 else x.high)-level)>0 for j,x in enumerate(around) if j!=depth):continue
        if any(side*((x.low if side==1 else x.high)-level)<0 for x in rows[i+depth+1:]):continue
        yield level,b.ts+step*(depth+1)

def ttl_reach_budget(five, side, atr_m5, now, ttl_seconds):
    """Conditional offline screen only; not an executable fill probability.

    ttl_seconds must be the observed native final LIMIT expiry interval for
    this candidate, never the preliminary DNA 45m or an assumed default.
    Use only complete M5 windows no longer than TTL; UNKNOWN is not a veto.
    """
    unknown=dict(status='UNKNOWN',budget=None,windows=0,window_seconds=None)
    if (type(side) is not int or side not in (-1,1) or
            type(now) is not int or type(ttl_seconds) is not int or
            not 300<=ttl_seconds<=5400 or
            not isinstance(atr_m5,(int,float)) or isinstance(atr_m5,bool) or
            not math.isfinite(atr_m5) or atr_m5<=0):
        return unknown
    horizon=ttl_seconds//300
    rows=list(five[-30:])
    if len(rows)<horizon+4 or not rows:
        return unknown
    for row in rows:
        try:
            if type(row.ts) is not int or row.ts+300000>now:
                return unknown
            o,h,l,cl=(row.open,row.high,row.low,row.close)
            if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (o,h,l,cl)) or not l<=min(o,cl)<=max(o,cl)<=h:
                return unknown
        except (AttributeError,TypeError):
            return unknown
    if not contiguous(rows,300000,len(rows)) or not 0<=now-rows[-1].ts-300000<300000:
        return unknown
    excursions=[]
    for i in range(len(rows)-horizon+1):
        w=rows[i:i+horizon]
        ref=w[0].open
        excursions.append(max(0.,ref-min(b.low for b in w)) if side==1 else max(0.,max(b.high for b in w)-ref))
    if len(excursions)<4:return unknown
    excursions.sort()
    budget=min(4.*atr_m5,excursions[int(.75*(len(excursions)-1))])
    return dict(status='CONDITIONAL_HISTORICAL_SCREEN',budget=budget,windows=len(excursions),window_seconds=horizon*300)


_ST_DETECTOR_RETEST_SCOPE=ContextVar('ST_DETECTOR_RETEST_SCOPE',default=None)


def _confirmed_st_detector_level(c, raw):
    """Exact source binding for the OFF detector-owned retest proposal.

    raw must come from a fresh native entries.select replay over the frozen
    input, never a manufactured proof flag or an arbitrary price. Prepared
    candidates retain the detector identity, level, anchor and quote.
    """
    keys=('symbol','side','signal_id','signal_event_key','signal_known_ts','trigger_tf',
          'trigger_ts','retest_level','structural_stop','reference','entry','tick','quote_ts','bid','ask')
    if (type(raw) is not dict or c.get('v167_route')!='ST_LIMIT_RETEST' or
            raw.get('setup')!='ST_LIMIT_RETEST' or c.get('setup')!='ST_LIMIT_RETEST' or
            c.get('v1686_zone') is not None or raw.get('order_type')!='LIMIT' or c.get('order_type')!='LIMIT' or
            raw.get('status')!='READY' or c.get('status')!='READY' or
            raw.get('valid') is not True or c.get('valid') is not True or
            raw.get('alpha_limit_strict') is not True or c.get('alpha_limit_strict') is not True or
            raw.get('maker_pullback') is not True or c.get('maker_pullback') is not True or
            raw.get('rejection_codes') or c.get('rejection_codes') or
            any(k not in raw or k not in c or raw[k]!=c[k] for k in keys)):
        return None
    level=raw['retest_level'];known=raw['signal_known_ts'];side=raw['side'];tick=raw['tick']
    if (type(side) is not int or side not in (-1,1) or raw['trigger_tf']!='M1' or
            type(known) is not int or type(raw['trigger_ts']) is not int or known!=raw['trigger_ts']+60000 or
            not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (level,tick,raw['structural_stop'],raw['reference'])) or
            directional_round(level,tick,-side)!=raw['entry']):
        return None
    return level,known


def detector_retest_origin_proposal(sc,c,series,zones,now,*,base,consumed,spec):
    """Detached OFF proposal: preserve a native ST_LIMIT_RETEST's own level.

    Re-run existing detector validation on the exact original source frame
    and compare the resulting raw identity to the already prepared contender.
    Never use a reconstructed H1 frame, a different signal, or the current
    reachability B definition. Baseline native candidates stay intact. The
    returned extra contender has ONLY native placeholder TP; caller's
    existing target generation and *all* downstream gates are still required.
    No runtime/market/production callsite and no admission.
    """
    if len(series)<4:
        return dict(baseline=[],baseline_reason="HOLD_NATIVE_SOURCE_UNKNOWN",additional=[],status="HOLD_NATIVE_SOURCE_UNKNOWN")
    baseline,why=displaced(c,series,zones,now)
    result=dict(baseline=baseline,baseline_reason=why,additional=[],status='NOT_APPLICABLE')
    if c.get('v167_route')!='ST_LIMIT_RETEST':return result
    hour=complete(series[3],3600000,now)
    if not contiguous(hour,3600000,12) or not 0<=now-hour[-1].ts-3600000<3600000:
        result['status']='HOLD_NATIVE_H1_UNKNOWN';return result
    import mexc_entry_v1683 as detector
    raw_rows,diagnostics=detector.select(sc,base,consumed,now,m1=series[0],m5=series[1],m15=series[2],h1=series[3],
                                        spec=spec,defer_target=True)
    matches=[r for r in raw_rows if r.get('setup')==detector.RETEST and r.get('signal_id')==c.get('signal_id')
             and r.get('signal_event_key')==c.get('signal_event_key')]
    if len(matches)!=1 or _confirmed_st_detector_level(c,matches[0]) is None:
        result.update(status='HOLD_NATIVE_DETECTOR_NOT_CONFIRMED',detector_reason=diagnostics.get(detector.RETEST));return result
    token=object()
    scope=_ST_DETECTOR_RETEST_SCOPE.set((token,c,now,matches[0]))
    try:
        extra,reason=displaced(c,series,zones,now,_confirmed_detector_retest=token)
    finally:
        _ST_DETECTOR_RETEST_SCOPE.reset(scope)
    seen={(a['entry'],a['stop']) for a in baseline}
    result.update(additional=[a for a in extra if (a['entry'],a['stop']) not in seen],
                  proposal_reason=reason,detector_reason=diagnostics.get(detector.RETEST),status='NATIVE_ORIGIN_CANDIDATE_ONLY')
    if not result['additional']:result['status']='NO_DISTINCT_VALID_NATIVE_GEOMETRY'
    return result


_SMC_DETECTOR_PROXIMAL_SCOPE=ContextVar('SMC_DETECTOR_PROXIMAL_SCOPE',default=None)


def _confirmed_smc_proximal(c,raw):
    """Bind only a native detector's own proximal LIMIT, not a fitted price."""
    keys=('symbol','side','signal_id','signal_event_key','signal_known_ts','trigger_tf',
          'trigger_ts','retest_level','structural_stop','reference','entry','tick','quote_ts','bid','ask','v1686_zone')
    name=c.get('v167_route')
    if (type(raw) is not dict or name not in ('SMC_ORDER_BLOCK','SMC_ACCUMULATION') or
            raw.get('setup')!=name or c.get('setup')!=name or any(k not in raw or k not in c or raw[k]!=c[k] for k in keys)):
        return None
    for row in (raw,c):
        if (row.get('order_type')!='LIMIT' or row.get('status')!='READY' or row.get('valid') is not True or
                row.get('alpha_limit_strict') is not True or row.get('maker_pullback') is not True or row.get('rejection_codes')):
            return None
    z=raw['v1686_zone'];side=raw['side'];tick=raw['tick'];known=raw['signal_known_ts']
    if type(z) is not dict or type(side) is not int or side not in (-1,1) or z.get('side')!=side or 'SMC_'+str(z.get('kind'))!=name:
        return None
    lo,hi,zone_known=z.get('low'),z.get('high'),z.get('known')
    if (not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (lo,hi,tick,raw['reference'],raw['structural_stop'])) or
            lo>=hi or type(zone_known) is not int or type(known) is not int or zone_known>known or
            raw['trigger_tf'] not in ('M1','M5') or type(raw['trigger_ts']) is not int or
            known!=raw['trigger_ts']+({'M1':60000,'M5':300000}[raw['trigger_tf']])):
        return None
    proximal=hi if side==1 else lo;distal=lo if side==1 else hi
    if raw.get('retest_level')!=proximal or raw['structural_stop']!=distal:
        return None  # overextended midpoint is not the detector's proximal.
    e=directional_round(proximal,tick,-side);old=directional_round(distal,tick,-side)
    if raw.get('v177_two_step_limit') is True:
        for k in ('v177_two_step_limit','v177_limit_stage','v177_distal_entry','v177_prox_entry'):
            if raw.get(k)!=c.get(k):return None
        if (raw.get('v177_limit_stage')!='DISTAL' or raw.get('v177_distal_entry')!=old or
                raw.get('v177_prox_entry')!=e or raw['entry']!=old):
            return None
    elif raw['entry']!=e or c.get('v177_two_step_limit') is True:
        return None
    return proximal,known


def detector_smc_origin_proposal(sc,c,series,zones,now,*,base,consumed,spec):
    """Detached OFF: add the detector-owned proximal only from exact same inputs.

    Recreate native zones and local detector context; require exact original
    source and raw/prepared identity. Never use the generic OB of another
    episode or invent an earlier quote. The extra contender has a native
    placeholder target only; downstream native target search and all gates
    remain mandatory. Never combines with reachability B.
    """
    if len(series)<5:
        return dict(baseline=[],baseline_reason='HOLD_NATIVE_SOURCE_UNKNOWN',additional=[],status='HOLD_NATIVE_SOURCE_UNKNOWN')
    baseline,why=displaced(c,series,zones,now)
    result=dict(baseline=baseline,baseline_reason=why,additional=[],status='NOT_APPLICABLE')
    if c.get('v167_route') not in ('SMC_ORDER_BLOCK','SMC_ACCUMULATION'):return result
    hour=complete(series[3],3600000,now)
    if not contiguous(hour,3600000,12) or not 0<=now-hour[-1].ts-3600000<3600000:
        result['status']='HOLD_NATIVE_H1_UNKNOWN';return result
    import mexc_smc_v1686 as detector
    import mexc_early_v1687 as early
    try:
        replay_zones=detector.structure_map(series,now,float(base['tick']),symbol=base['symbol'])
        if replay_zones!=zones:
            result['status']='HOLD_NATIVE_ZONE_SOURCE_UNKNOWN';return result
        _,_,local=early.select(sc,base,consumed,now,m1=series[0],m5=series[1],m15=series[2],h1=series[3],spec=spec)
        rows,diagnostics=detector.select(sc,base,series,spec,now,consumed,replay_zones,local=local)
    except (KeyError,ValueError,TypeError,AttributeError,IndexError,OverflowError):
        result['status']='HOLD_NATIVE_SOURCE_UNKNOWN';return result
    matches=[r for r in rows if r.get('setup')==c.get('v167_route') and r.get('signal_id')==c.get('signal_id')
             and r.get('signal_event_key')==c.get('signal_event_key')]
    if len(matches)!=1 or _confirmed_smc_proximal(c,matches[0]) is None:
        result.update(status='HOLD_NATIVE_DETECTOR_NOT_CONFIRMED',detector_reason=diagnostics.get(c.get('v167_route')));return result
    token=object()
    scope=_SMC_DETECTOR_PROXIMAL_SCOPE.set((token,c,now,matches[0]))
    try:
        extra,reason=displaced(c,series,zones,now,_confirmed_smc_origin=token)
    finally:
        _SMC_DETECTOR_PROXIMAL_SCOPE.reset(scope)
    seen={(a['entry'],a['stop']) for a in baseline}
    result.update(additional=[a for a in extra if (a['entry'],a['stop']) not in seen],
                  proposal_reason=reason,detector_reason=diagnostics.get(c.get('v167_route')),status='NATIVE_ORIGIN_CANDIDATE_ONLY')
    if not result['additional']:result['status']='NO_DISTINCT_VALID_NATIVE_GEOMETRY'
    return result


def displaced(c,series,zones,now,*,reachability_research=None,_confirmed_detector_retest=None,_confirmed_smc_origin=None):
    """Rest behind confirmed M5 liquidity or a live OB distal edge. H1 stop
    must be beyond a confirmed, unbroken swing in the requested 1.2--3.0% band.
    No invented H1 anchor or widening just to meet a dollar risk target.
    """
    if ((_confirmed_detector_retest is not None or _confirmed_smc_origin is not None) and reachability_research is not None) or (_confirmed_detector_retest is not None and _confirmed_smc_origin is not None):
        raise ValueError('Separate origin proposal; do not alter native reachability B epoch')
    if reachability_research is not None:
        if not isinstance(reachability_research,dict):raise TypeError('research receipt required')
        reachability_research.update(status='NOT_EVALUATED',budget=None,windows=0,window_seconds=None,screened=0,native_valid_examined=0)
    s=int(c['side']);tick=float(c['tick']);bid=float(c['bid']);ask=float(c['ask'])
    five=complete(series[1],300000,now);hour=complete(series[3],3600000,now)
    if not contiguous(five,300000,16) or len(hour)<12 or not contiguous(hour,3600000,12) or now-hour[-1].ts-3600000>=3600000:return [],'V171_H1_STRUCTURE_UNAVAILABLE'
    a=scale(five);ah=scale(hour)
    if not a or not ah:return [],'V171_H1_STRUCTURE_UNAVAILABLE'
    quote=bid if s==1 else ask;levels=[]
    # A named SMC route must retain its own detector zone. An unrelated
    # liquidity level is not evidence for this episode.
    source=c.get('v1686_zone')
    if _confirmed_detector_retest is not None:
        proof=_ST_DETECTOR_RETEST_SCOPE.get()
        if proof is None or proof[0] is not _confirmed_detector_retest or proof[1] is not c or proof[2]!=now:
            return [],'V171_DETECTOR_RETEST_PROOF_UNKNOWN'
        detector_level=_confirmed_st_detector_level(c,proof[3])
        if source or detector_level is None:return [],'V171_DETECTOR_RETEST_PROOF_UNKNOWN'
        level,known=detector_level
        levels=[(level,level,known,'ORIGIN_RETEST')]
    elif _confirmed_smc_origin is not None and not source:
        return [],'V171_DETECTOR_SMC_PROOF_UNKNOWN'
    elif source:
        lo,hi,known=source.get('low'),source.get('high'),source.get('known')
        if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (lo,hi,known)) or lo<=0 or hi<lo or known>now or source.get('side')!=s:
            return [],'V178_INVALID_ORIGIN_ZONE'
        distal=lo if s==1 else hi
        if _confirmed_smc_origin is not None:
            proof=_SMC_DETECTOR_PROXIMAL_SCOPE.get()
            if proof is None or proof[0] is not _confirmed_smc_origin or proof[1] is not c or proof[2]!=now:
                return [],'V171_DETECTOR_SMC_PROOF_UNKNOWN'
            detector_level=_confirmed_smc_proximal(c,proof[3])
            if detector_level is None:return [],'V171_DETECTOR_SMC_PROOF_UNKNOWN'
            level,detector_known=detector_level
            levels=[(level,level,detector_known,'ORIGIN_PROXIMAL')]
        else:
            levels=[(distal,distal,known,'ORIGIN_DISTAL'),((lo+hi)/2,distal,known,'ORIGIN_MID')]
    elif str(c.get('v167_route','')).startswith('R24_') or c.get('v167_route') in ('RETEST_12','MEMORY_RETEST'):
        # A confirmed retest retains its detector level, not an OB from a
        # different event. The detector anchor also constrains the new stop.
        level=c.get('retest_level') or c['entry'];known=c.get('signal_known_ts') or now
        levels=[(level,level,known,'ORIGIN_RETEST')]
    else:
        # Generic routes retain their existing liquidity-search geometry.
        for p,known in _pivots(five[-30:],s,300000):
            levels.append((p-s*.65*a,p,known,'M5_SWEEP_PROXY'))
        for z in zones:
            if z.get('kind')=='ORDER_BLOCK' and z.get('side')==s and z.get('known',now+1)<=now:
                levels.append((z['low'] if s==1 else z['high'],z['low'] if s==1 else z['high'],z['known'],'OB_DISTAL'))
    # No environment switch or native call-site: explicit OFF research API.
    # Caller supplies observed final TTL from the frozen native decision.
    screen=None;screened=0
    if reachability_research is not None:
        screen=ttl_reach_budget(five,s,a,now,reachability_research.get('ttl_seconds'))
        reachability_research.update(screen,screened=0,native_valid_examined=0)
    anchors=list(_pivots(hour[-96:],s,3600000));out=[];seen=set()
    for price,level,known,kind in sorted(levels,key=lambda x:abs(quote-x[0])):
        e=directional_round(price,tick,-s)
        if e in seen or e<=0 or not tick<=s*(quote-e)<=4*a:continue
        if source and not lo-tick*1e-6<=e<=hi+tick*1e-6:continue
        stops=[]
        for anchor,anchor_known in anchors:
            stop=directional_round(anchor-s*max(2*tick,.1*ah),tick,-s);d=s*(e-stop)
            if source and (s*(distal-stop)<tick*.5 or s*(float(c.get('structural_stop') or c['stop'])-stop)<-tick*1e-6):continue
            if kind=='ORIGIN_RETEST' and s*(float(c.get('structural_stop') or c['stop'])-stop)<-tick*1e-6:continue
            if stop>0 and H1_STOP_MIN-1e-10<=d/e<=H1_STOP_MAX+1e-10 and s*(quote-stop)>0:stops.append((d,stop,anchor,anchor_known))
        if not stops:continue
        d,stop,anchor,anchor_known=min(stops)
        if ask-bid>.20*d:continue
        # The old target is not evidence for the new geometry. Search anew.
        r=rates(c['symbol'],'LIMIT');x={**c,**r,'entry':e,'stop':stop,'risk':d,'tp':e+s*d,'target_kind':'SMC_PLACEHOLDER','order_type':'LIMIT','maker_pullback':True,'alpha_limit_strict':True,'limit_ttl_min':45,'fee_rate':(r['entry_fee_rate']+r['exit_fee_rate'])/2,'slippage_rate':(r['entry_slip_rate']+r['exit_slip_rate'])/2,'spread_cost_rate':.0004+(ask-bid)/(2*e),'signal_id':str(c['signal_id'])+':DNA:'+str(e),'v171_entry':{'kind':kind,'level':level,'known':known,'h1_anchor':anchor,'h1_known':anchor_known,'offset_atr':.65 if kind=='M5_SWEEP_PROXY' else None},'v1684_entry_optimizer':True,'structural_anchor':anchor}
        if screen is not None:
            reachability_research['native_valid_examined']+=1
            executable_quote=ask if s==1 else bid
            distance=s*(executable_quote-e)
            if screen['status']=='CONDITIONAL_HISTORICAL_SCREEN' and distance>screen['budget']+1e-12:
                screened+=1
                reachability_research['screened']=screened
                seen.add(e);continue
        seen.add(e);out.append(x)
        if len(out)>=2:break
    if not out and screened:
        return [],'V171_REACHABILITY_RESEARCH_SCREENED'
    return out,'V171_NO_DISPLACED_STRUCTURE' if not out else 'V171_DISPLACED_LIMIT'

def market_variant_reason(c,series,now):
    """Return (variant_or_None, reason_code) for passive MARKET diagnostics.
    Identical decision logic to market_variant(); never alters eligibility.
    """
    if c.get('order_type')!='MARKET' or c.get('status')!='READY' or c.get('rejection_codes'):
        return None,'V171_MKT_NOT_MARKET_OR_NOT_READY'
    try:
        s=int(c['side']);tick=float(c['tick']);bid=float(c['bid']);ask=float(c['ask']);old_stop=float(c['stop']);old_entry=float(c['entry'])
        if s not in (-1,1) or not all(math.isfinite(v) and v>0 for v in (tick,bid,ask,old_stop,old_entry)) or bid>ask:
            return None,'V171_MKT_INVALID_QUOTE'
        q=ask if s==1 else bid;e=directional_round(q,tick,s)
        if abs(old_entry-q)>tick*1.01 or s*(e-old_stop)<=0:
            return None,'V171_MKT_ENTRY_SLIPPED_FROM_QUOTE'
    except (KeyError,ValueError,TypeError,OverflowError):
        return None,'V171_MKT_INVALID_QUOTE'
    five=complete(series[1],300000,now);hour=complete(series[3],3600000,now)
    if not contiguous(five,300000,16) or not contiguous(hour,3600000,12) or now-five[-1].ts-300000>=300000 or now-hour[-1].ts-3600000>=3600000:
        return None,'V171_MKT_STRUCTURE_STALE'
    ah=scale(hour)
    if not ah:return None,'V171_MKT_NO_ATR'
    stops=[]
    for anchor,known in _pivots(hour[-96:],s,3600000):
        stop=directional_round(anchor-s*max(2*tick,.1*ah),tick,-s);d=s*(e-stop)
        if stop>0 and H1_STOP_MIN-1e-10<=d/e<=H1_STOP_MAX+1e-10 and s*(old_stop-stop)>=-tick*1e-6 and s*((bid if s==1 else ask)-stop)>0 and ask-bid<=.20*d:
            stops.append((d,stop,anchor,known))
    if not stops:return None,'V171_MKT_NO_H1_ANCHOR_IN_BAND'
    d,stop,anchor,known=min(stops);cost=rates(c['symbol'],'MARKET')
    # Original detector TP is preserved only if its structural level remains
    # valid with the new stop. Otherwise potential_targets searches fresh zones.
    tp=float(c['tp']);kind=c.get('target_kind')
    if kind=='SMC_PLACEHOLDER' or not math.isfinite(tp) or s*(tp-e)<1.8*d:
        tp=e+s*d;kind='SMC_PLACEHOLDER'
    return ({**c,**cost,'entry':e,'stop':stop,'risk':d,'tp':tp,'target_kind':kind,'order_type':'MARKET','maker_pullback':False,
            'fee_rate':(cost['entry_fee_rate']+cost['exit_fee_rate'])/2,'slippage_rate':(cost['entry_slip_rate']+cost['exit_slip_rate'])/2,
            'spread_cost_rate':st.EXTRA_SPREAD+(ask-bid)/(2*e),'v1684_entry_optimizer':True,'structural_anchor':anchor,
            'v171_entry':{'kind':'MARKET_H1_CONFIRMED','level':e,'known':now,'h1_anchor':anchor,'h1_known':known}},'OK')

def market_variant(c,series,now):
    """Keep an independently READY MARKET signal, not a converted pending LIMIT.
    Same confirmed H1 anchors, stop band, spread and cost requirements as DNA.
    Rebuild TP for the actual executable entry; never chase a displaced level.
    """
    return market_variant_reason(c,series,now)[0]

def tag(c):
    # DNA has rebuilt entry/stop. The legacy SMC reprice coordinates are no
    # longer valid. Existing open positions retain their stored state.
    c={k:v for k,v in c.items() if not k.startswith('v177_')}
    return {**c,'v171_asset_class':asset_class(c['symbol']),'alpha_exit_policy':POLICY,'v171_runner':True,'model_schema':schema(c,c['v168_tp_band'])}


def _calibration_htf(h):
    return (h.get('v178_context') or {}).get('htf_state') or (h.get('v167_expected') or {}).get('v1711_regime')

def _route_calibration(route, ra_rows):
    """Derive per-route calibration constraints strictly from this route's own losing live trades."""
    losses = [h for h in ra_rows if isinstance(h.get('net_r'), (int, float)) and float(h['net_r']) < 0]
    if not losses:
        return {'limit_only': False, 'require_htf_trend': False, 'strict_expansion': False, 'label_ua': ''}
    n_loss = len(losses)
    mkt_losses = sum(1 for h in losses if (h.get('order_type') or h.get('route')) == 'MARKET')
    known_states=[_calibration_htf(h) for h in losses if _calibration_htf(h) in ('TREND','FLAT','TRANSITION')]
    known_peaks=[h['peak_r'] for h in losses if isinstance(h.get('peak_r'),(int,float)) and math.isfinite(h['peak_r'])]
    non_trend_losses=sum(v!='TREND' for v in known_states)
    no_follow_losses=sum(v<.35 for v in known_peaks)
    limit_only = mkt_losses * 2 >= n_loss
    require_htf_trend = (route not in SWEEP_ROUTES) and bool(known_states and non_trend_losses / len(known_states) >= 0.6)
    strict_expansion = bool(known_peaks and no_follow_losses / len(known_peaks) >= 0.6)
    parts = []
    if limit_only:
        parts.append('тільки LIMIT')
    if require_htf_trend:
        parts.append('лише HTF TREND (M15/H1)')
    if strict_expansion:
        parts.append('сильний імпульс (ER≥0.65)')
    return {
        'limit_only': limit_only,
        'require_htf_trend': require_htf_trend,
        'strict_expansion': strict_expansion,
        'label_ua': ' · '.join(parts),
    }


def _shadow_matches_calibration(h, calib):
    """Filter SHADOW probes through this route's per-route calibration."""
    if calib.get('limit_only') and (h.get('order_type') or h.get('route')) == 'MARKET':
        return False
    if calib.get('require_htf_trend') and _calibration_htf(h)!='TREND':
        return False
    if calib.get('strict_expansion'):
        ctx=h.get('v178_context') or {}
        er=ctx.get('local_er');move=ctx.get('local_move_atr')
        if not (isinstance(er,(int,float)) and isinstance(move,(int,float)) and er>=.65 and move>=1.3 and ctx.get('local_side')==h.get('side')):
            return False
    return True

def _recovery_event_hint(h,*,ignore_side=False):
    symbol=h.get('symbol');side=h.get('side');key=h.get('signal_event_key')
    if not isinstance(symbol,str) or not symbol or not isinstance(key,str):return None
    bits=key.rsplit(':',3)
    if len(bits)!=4 or bits[0]!=symbol or bits[1] not in ('-1','1') or bits[2]!='EVENT':return None
    if not ignore_side and type(side) is int and side in (-1,1) and side!=int(bits[1]):return None
    bucket=bits[3]
    if not bucket or len(bucket)>12 or not bucket.isascii() or not bucket.isdecimal() or bucket.startswith('0'):return None
    return (symbol,key)


def _native_recovery_event(h):
    event=_recovery_event_hint(h);side=h.get('side')
    start=h.get('placed_ts') or h.get('opened_ts')
    if event is None or type(side) is not int or side not in (-1,1) or type(start) is not int:return None
    bucket=int(event[1].rsplit(':',1)[1])
    if bucket*300000>=start:return None
    known=h.get('signal_known_ts')
    if known is not None and (type(known) is not int or not 0<known<=start or bucket!=(known-1)//300000):return None
    return event


def _could_overlap_recovery(h,events,start,*,ignore_known=False,ignore_side=False,closed=None):
    symbol=h.get('symbol');known=h.get('signal_known_ts');side=h.get('side')
    # Native final admission caps age at <3m M1 / <10m otherwise. A missing LIMIT
    # placement can make the first known clock up to 15m later than admission.
    delay=180000 if h.get('trigger_tf')=='M1' else 600000
    if h.get('placed_ts')!=start and (h.get('route') or h.get('order_type'))!='MARKET':delay+=900000
    for sym,key in events:
        if sym!=symbol:continue
        _,event_side,_,bucket=key.rsplit(':',3)
        if not ignore_side and type(side) is int and side in (-1,1) and side!=int(event_side):continue
        begin=int(bucket)*300000;end=begin+300000
        if start is None:
            if type(closed) is not int or begin>=closed:continue
            if ignore_known or (type(known) is int and begin<known<=min(end,closed)):return True
        elif begin<start<end+delay:
            if ignore_known or type(known) is not int or not 0<known<=start:return True
            if begin<known<=end and start-known<delay:return True
    return False


def _independent_shadow_recovery(recovery,history,route,now):
    """Check only the original last three; do not substitute older outcomes."""
    events={_native_recovery_event(row[4]) for row in recovery}
    if None in events or len(events)!=3:return False
    symbols={symbol for symbol,_ in events}
    for h in history:
        source=h.get('source');same_route=h.get('v167_route')==route
        if h.get('symbol') not in symbols or source=='SHADOW':continue
        primary=source=='PAPER' or (source is None and h.get('alpha_profile')=='V168_PROFIT_5_7')
        if not primary and not (same_route and source is None):continue
        end=h.get('closed_ts');placed=h.get('placed_ts');opened=h.get('opened_ts')
        if type(end) is not int or not 0<end<now or now-end>21*86400000:continue
        if primary:
            # Prefer a causal placement; the ledger permits opened==closed.
            valid_open=type(opened) is int and 0<opened<=end
            valid_place=type(placed) is int and 0<placed<=end and (not valid_open or placed<=opened)
            start=placed if valid_place else opened if valid_open else None
        else:
            start=placed or opened
            if type(start) is not int or not 0<start<end:continue
            # Only infer an untyped legacy PAPER member from the stock route scope.
            v=h.get('net_r')
            if (start is None or h.get('alpha_exit_policy')!=POLICY or not str(h.get('model_schema') or '').startswith(SCHEMA_PREFIX)
                    or h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR','QUOTE_EXIT_UNOBSERVED_INTRABAR')
                    or h.get('close_origin')=='MANUAL' or h.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY'
                    or not isinstance(v,(int,float)) or not math.isfinite(v)):continue
        # Neither incompatible economics nor one conflicting clock can make a
        # credible matching identity independent. Never stretch proven chronology.
        hint=_recovery_event_hint(h,ignore_side=primary)
        if hint in events and _could_overlap_recovery(h,{hint},start,ignore_known=True,ignore_side=primary,closed=end):return False
        if (hint is None or _native_recovery_event(h) is None) and _could_overlap_recovery(h,events,start,closed=end):return False
    return True


def admission(c,z,history,now,htf=None,local=None,*,evidence_cache=None,btc_pressure=None,rel_alpha=None,btc_macro=None,validated_challenger=False):
    ev=evidence_cache.get(c) if evidence_cache is not None else evidence(c,history,now);cls=asset_class(c['symbol']);preferred=c['v167_route'] in PREF[cls]
    # Adaptive Route Health: aggregate deduplicated outcomes (including Shadow probes) chronologically.
    ra_rows=evidence_cache.by_route.get(c['v167_route'],()) if evidence_cache is not None else [h for h in history if h.get('v167_route')==c['v167_route']]
    ra={};sh={};sh_mkt={}
    for h in ra_rows:
        end=h.get('closed_ts');start=h.get('placed_ts') or h.get('opened_ts');v=h.get('net_r');key=h.get('signal_event_key') or h.get('trade_id')
        if not h.get('symbol') or not key or not isinstance(end,int) or not isinstance(start,int) or not start<end<now or now-end>21*86400000 or h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR','QUOTE_EXIT_UNOBSERVED_INTRABAR') or h.get('close_origin')=='MANUAL' or h.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY' or not isinstance(v,(int,float)) or not math.isfinite(v):continue
        if h.get('alpha_exit_policy')==POLICY and str(h.get('model_schema') or '').startswith(SCHEMA_PREFIX):
            k=(h['symbol'],key);o=(start,str(h.get('model_schema')),str(h.get('signal_id')),end)
            row=(o,max(-4.,min(6.,v)),.4 if h.get('quality')=='AMBIGUOUS_LIMIT_FILL' else 1.,end,h)
            target=sh if h.get('source')=='SHADOW' else ra
            if k not in target or o<target[k][0]:target[k]=row
            if h.get('source')=='SHADOW' and (h.get('order_type') or h.get('route'))=='MARKET':
                if k not in sh_mkt or o<sh_mkt[k][0]:sh_mkt[k]=row
    ra_sorted=sorted(ra.values(),key=lambda x:x[3])
    ra_w=sum(x[2] for x in ra_sorted);ra_s=sum(x[1]*x[2] for x in ra_sorted);ra_wins=sum(1 for x in ra_sorted if x[1]>0)
    sh_w=sum(x[2] for x in sh.values());sh_s=sum(x[1]*x[2] for x in sh.values())
    sh_market=[x for x in sh_mkt.values() if x[4].get('side')==c['side'] and asset_class(x[4]['symbol'])==cls]
    nonpref_market_proven=(ev['route_exact_effective_n']>=3 and (ev['route_exact_mean_r'] or 0)>0) or (sum(x[2] for x in sh_market)>=10 and sum(x[1]*x[2] for x in sh_market)>0)
    last_live_ts=ra_sorted[-1][3] if ra_sorted else 0
    calib_pre=_route_calibration(c['v167_route'],[x[4] for x in ra_sorted])
    sh_after=[x for x in sorted(sh.values(),key=lambda x:x[3]) if x[3]>last_live_ts and _shadow_matches_calibration(x[4],calib_pre)]
    last3=[x[1] for x in sh_after[-3:]]
    rehabilitated=(len(last3)==3 and sum(last3)/3>=.15 and last3[-1]>0 and sum(v>0 for v in last3)>=2)
    drawdown_streak=(len(ra_sorted)>=2 and all(x[1]<0 for x in ra_sorted[-2:]))
    # Rank structural plausibility and asset-conditioned evidence; never call a
    # hand-authored score a win probability or extrapolate old stop outcomes.
    f=c.get('v1685_features') or {};units=float(f.get('target_atr') or 100*abs(c['tp']-c['entry'])/c['entry'])
    barriers=float(c.get('v1684_barrier_strength') or 0)
    # Prior and exact observations remain distinct; weak routes can be researched in Shadow.
    score=(2.5 if preferred else 0.)+3*ev['prior_r']+4*ev['exact_r']-.18*units-.22*barriers
    # Confirm fresh local directional expansion, not a mandatory M15 alignment.
    local=local or {};htf=htf or {};side=int(c['side']);route=c['v167_route']
    expansion=(local.get('side')==side and float(local.get('er') or 0)>=.55 and float(local.get('move_atr') or 0)>=1.)
    is_sweep=route in SWEEP_ROUTES
    regime=htf.get('state','UNKNOWN')
    route_negative=(ra_w>=3 and ra_s/ra_w<=-.35) or (ra_w>=2 and ra_wins==0 and ra_s<=-2.4)
    exact_positive=ev['route_exact_effective_n']>=2 and ev['route_exact_mean_r']>0
    route_quarantined=route_negative and not rehabilitated and not exact_positive
    probation=rehabilitated or (ra_w>=3 and -.35<ra_s/ra_w<=-.15) or drawdown_streak
    health='SHADOW_QUARANTINE' if route_quarantined else ('PROBATION_REHABILITATED' if rehabilitated else ('PROBATION_STRICT' if probation else 'ACTIVE'))
    calib=_route_calibration(route,[h for _,_,_,_,h in ra.values()]) if health in ('SHADOW_QUARANTINE','PROBATION_REHABILITATED') else {'limit_only':False,'require_htf_trend':False,'strict_expansion':False,'label_ua':''}
    strict_exp=(local.get('side')==side and float(local.get('er') or 0)>=.65 and float(local.get('move_atr') or 0)>=1.3)
    # An isolated M1 ignition is not enough: require a directional M5 leg.
    # Range sweeps retain independent entry logic, and new BOS can exit a flat.
    reason=None
    if not validated_challenger and ((ev['exact_effective_n']>=12 and ev['exact_mean_r']<=-.25) or (ev['route_exact_effective_n']>=3 and ev['route_exact_mean_r']<=-.35) or (ev['route_exact_effective_n']>=2 and ev['route_exact_wins']==0 and ev['route_exact_sum_r']<=-1.6)):
        reason='V171_NEGATIVE_EXACT_POLICY'
    elif not validated_challenger and route_quarantined and not (route=='MEMORY_RETEST' and htf.get('side')==side and (regime=='TREND' or expansion)):
        reason='V171_SHADOW_QUARANTINE'
    elif not validated_challenger and ev['n']>=8 and ev['observed_mean_r']<=-.35 and ev['prior_wr']<=.25 and not (ev['route_exact_effective_n']>=8 and ev['route_exact_mean_r']>0):
        reason='V1711_PRIOR_ROUTE_WEAK'
    elif not validated_challenger and health=='PROBATION_REHABILITATED' and calib['limit_only'] and c.get('order_type')=='MARKET':
        reason='V171_CALIB_LIMIT_ONLY'
    elif not validated_challenger and health=='PROBATION_REHABILITATED' and calib['require_htf_trend'] and not (regime=='TREND' and htf.get('side')==side):
        reason='V171_CALIB_NEEDS_TREND'
    elif not validated_challenger and health=='PROBATION_REHABILITATED' and calib['strict_expansion'] and not (strict_exp or is_sweep):
        reason='V171_CALIB_NEEDS_STRONG_EXPANSION'
    elif not validated_challenger and probation and not (expansion or is_sweep):
        reason='V171_PROBATION_NEEDS_EXPANSION'
    elif route=='MEMORY_RETEST' and not (htf.get('side')==side and (regime=='TREND' or expansion)):
        reason='V171_MEMORY_RETEST_NEEDS_TREND'
    elif route=='LOCAL_M1_IGNITION' and not expansion:
        reason='V1711_IGNITION_NEEDS_LOCAL_STRUCTURE'
    elif regime=='FLAT' and not (expansion or is_sweep):
        reason='V1711_FLAT_WITHOUT_BREAK'
    elif local.get('side')==-side and float(local.get('er') or 0)>=.65 and float(local.get('move_atr') or 0)>=1.5 and not is_sweep:
        reason='V1711_LOCAL_OPPOSING'
    pr=btc_pressure if isinstance(btc_pressure,dict) else {};ra_ctx=rel_alpha if isinstance(rel_alpha,dict) else {}
    bm=btc_macro if isinstance(btc_macro,dict) else {}
    if not pr and isinstance(bm.get('pressure'),dict):pr=bm['pressure']
    p_level=int(pr.get('level') or 0) if isinstance(pr.get('level'),(int,float)) else 0
    p_side=int(pr.get('pressure_side') or 0) if isinstance(pr.get('pressure_side'),(int,float)) else 0
    z15=pr.get('z_15m');z15_ok=isinstance(z15,(int,float)) and abs(float(z15))<2.5
    ra_lbl=ra_ctx.get('label')
    if reason is None and side==-1 and bm.get('state')=='BULLISH' and ra_ctx.get('available'):
        b15=ra_ctx.get('btc_ret_15m_pct')
        if not isinstance(b15,(int,float)) or not math.isfinite(b15):b15=pr.get('ret_15m')
        b30=ra_ctx.get('btc_ret_30m_pct')
        b1h=ra_ctx.get('btc_ret_1h_pct')
        if not isinstance(b1h,(int,float)) or not math.isfinite(b1h):b1h=pr.get('ret_1h')
        b15_ok=isinstance(b15,(int,float)) and math.isfinite(b15)
        b30_ok=isinstance(b30,(int,float)) and math.isfinite(b30)
        b1h_ok=isinstance(b1h,(int,float)) and math.isfinite(b1h)
        if ra_lbl=='LEADER':
            reason='V176_BTC_BULLISH_SHORT_LEADER'
        elif b15_ok and (b30_ok or b1h_ok):
            if not (float(b15)<0.0 and ((b30_ok and float(b30)<0.0) or (b1h_ok and float(b1h)<0.0))):
                reason='V176_BTC_BULLISH_SHORT_GUARD'
    if reason is None and side==1 and bm.get('state')=='BEARISH' and ra_ctx.get('available') and ra_lbl=='LAGGARD':
        reason='V176_BTC_BEARISH_LONG_LAGGARD'
    moderate_market_ok=(
        c.get('order_type')=='MARKET' and p_level==1 and z15_ok and (
            (side==1 and p_side==1 and ra_lbl=='LEADER') or
            (side==-1 and p_side==-1 and ra_lbl=='LAGGARD')
        )
    )
    if reason is None and not preferred and c.get('order_type')=='MARKET' and not nonpref_market_proven and not moderate_market_ok:
        reason='V171_NONPREF_MARKET_NEEDS_PROOF'
    if (reason is None and not validated_challenger and route_negative and rehabilitated and not exact_positive
            and not (route=='MEMORY_RETEST' and htf.get('side')==side and (regime=='TREND' or expansion))
            and not _independent_shadow_recovery(sh_after[-3:],history,route,now)):
        reason='V171_RECOVERY_IDENTITY_UNCONFIRMED'
    if expansion:score+=1.
    if probation:score-=(.75 if rehabilitated else 1.0)
    if regime=='FLAT' and not is_sweep:score-=.5
    eligible=reason is None
    return {'eligible':eligible,'status':reason or ('V180_OPTIMIZED_PROBATION' if validated_challenger else 'V176_MODERATE_ALPHA_MARKET' if (moderate_market_ok and not preferred and not nonpref_market_proven) else ('V171_REHABILITATED_PROBATION' if rehabilitated else ('V171_PROBATION_STRICT' if probation else 'V1711_ASSET_DNA_PAPER'))),'v171_route_health':health,'v1711_regime':regime,'v1711_local_expansion':expansion,'expected_r':0.,'expected_usd':0.,'p_fill':1.,'p_target':None,'v171_rank':score,'v171_evidence':ev,'v171_preferred':preferred,'net_tp_usd':z['v168_net_tp_usd'],'planned_loss_usd':z['portfolio_reserved_risk_usd'],'validated':False,'n':ev['exact_n'],'effective_n':ev['exact_effective_n']}

def trend_series(item,now):
    from types import SimpleNamespace
    result={}
    for key,step in (('candles_15m',900000),('_trend_h1',3600000)):
        try:
            rows=[SimpleNamespace(ts=int(x['t'])*1000,open=float(x['o']),high=float(x['h']),low=float(x['l']),close=float(x['c'])) for x in item.get(key,[]) if int(x['t'])*1000+step<=now]
            rows=sorted(rows,key=lambda x:x.ts)
            # Do not carry trend bands across gaps. Use last contiguous segment.
            i=len(rows)-1
            while i>0 and rows[i].ts-rows[i-1].ts==step:i-=1
            rows=rows[i:] if rows else []
            result[step]=[(x['ts']+step,x) for x in st.supertrend(rows) if x['ts']+step<=now]
        except (KeyError,TypeError,ValueError,OverflowError):result[step]=[]
    return result

def protect(active,stop,peak,price,ts,tick,trends):
    """After closed M1 only: +1.5 gross price-R -> lock +0.4 price-R NET
    under modeled costs, then monotone SuperTrend. Never retroactive fills.
    """
    s=int(active['side']);e=float(active['entry']);d=float(active['risk'])
    from mexc_adaptive_profit_lock import trigger_r
    # Account for modeled round-trip costs and stressed funding/slippage at lock.
    f=float((active.get('sizing') or {}).get('v168_funding_reserve_rate',active.get('v168_funding_reserve_rate',.0006)));accrued=max(0.,float(active.get('funding_r',0.)))*d
    if peak+1e-10<trigger_r(active) and not active.get('v171_locked'):
        if peak+1e-10<1.0:return stop
        be_lock=e
        for _ in range(4):
            cost=cost_r(active,be_lock,partial=False)*d+.0004*max(e,be_lock)+f*e+accrued
            be_lock=e+s*cost
        be_lock=directional_round(be_lock,tick,s)
        if be_lock<=0 or s*(price-be_lock)<tick*.5:return stop
        if s*(be_lock-stop)>tick*.5:
            active.update(be_armed=True,stop_effective_ts=ts,trail_reason='V171_BE_1R',action_alert={'code':POLICY,'level':'success','ts':ts,'title_ua':f'Б/У +1.0R: SL {be_lock}','detail_ua':'Ціна досягла +1.0R; стоп перенесено в чистий беззбиток із запасом на комісію та funding.'})
            return be_lock
        return stop
    lock=e+s*.4*d
    for _ in range(4):
        cost=cost_r(active,lock,partial=False)*d+.0004*max(e,lock)+f*e+accrued
        lock=e+s*(.4*d+cost)
    lock=directional_round(lock,tick,s)
    if lock<=0 or s*(price-lock)<tick*.5:return stop
    new=lock
    # After a substantial extension prefer the slower H1 band if aligned;
    # otherwise M15. Never loosen the protected stop.
    for step in ((3600000,900000) if peak>=3 else (900000,)):
        values=[(t,v) for t,v in trends.get(step,[]) if t<=ts and ts-t<step]
        if not values:continue
        _,v=values[-1]
        if v['side']!=s:continue
        line=directional_round(v['line'],tick,-s)
        if line>0 and s*(price-line)>=tick and s*(line-new)>0:new=line
        break
    if s*(new-stop)>tick*.5:
        active.update(v171_locked=True,be_armed=True,stop_effective_ts=ts,trail_reason='V171_PROFIT_LOCK_RUNNER',action_alert={'code':POLICY,'level':'success','ts':ts,'title_ua':f'Profit-Lock Runner: SL {new}','detail_ua':'Стоп у модельній зоні прибутку; цінової стелі TP немає. Гепи, прослизання і funding можуть змінити фактичний результат.'})
        return new
    return stop

def _kyiv_dt(ts_ms):
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(int(ts_ms) / 1000.0, timezone.utc).astimezone(ZoneInfo('Europe/Kyiv')).strftime('%d.%m.%Y %H:%M')


def quarantine_monitor_update(routes, history, now, memory):
    """Track route quarantine/probation health and log enter/exit transitions in memory."""
    by_route = {}
    for h in history:
        r = h.get('v167_route')
        if r:
            by_route.setdefault(r, []).append(h)

    route_rows = []
    for r in routes:
        ra = {}
        sh = {}
        for h in by_route.get(r, ()):
            end = h.get('closed_ts')
            start = h.get('placed_ts') or h.get('opened_ts')
            v = h.get('net_r')
            key = h.get('signal_event_key') or h.get('trade_id')
            if not h.get('symbol') or not key or not isinstance(end, int) or not isinstance(start, int) or not start < end <= now or now - end > 21 * 86400000 or h.get('quality') not in ('OBSERVED_M1', 'AMBIGUOUS_LIMIT_FILL', 'PARTIAL_ENTRY_BAR', 'QUOTE_EXIT_UNOBSERVED_INTRABAR') or h.get('close_origin') == 'MANUAL' or h.get('cost_status') != 'FUNDING_SETTLED_RATE_MARK_PROXY' or not isinstance(v, (int, float)) or not math.isfinite(v):
                continue
            if h.get('alpha_exit_policy') == POLICY and str(h.get('model_schema') or '').startswith(SCHEMA_PREFIX):
                k = (h['symbol'], key)
                o = (start, str(h.get('model_schema')), str(h.get('signal_id')), end)
                target = sh if h.get('source') == 'SHADOW' else ra
                if k not in target or o < target[k][0]:
                    target[k] = (o, max(-4., min(6., v)), .4 if h.get('quality') == 'AMBIGUOUS_LIMIT_FILL' else 1., end, h)
        ra_sorted = sorted(ra.values(), key=lambda x: x[3])
        ra_w = sum(x[2] for x in ra_sorted)
        ra_s = sum(x[1] * x[2] for x in ra_sorted)
        ra_wins = sum(1 for x in ra_sorted if x[1] > 0)
        last_live_ts = ra_sorted[-1][3] if ra_sorted else 0
        calib_pre = _route_calibration(r, [x[4] for x in ra_sorted])
        sh_after = [x for x in sorted(sh.values(), key=lambda x: x[3]) if x[3] > last_live_ts and _shadow_matches_calibration(x[4], calib_pre)]
        last3 = [x[1] for x in sh_after[-3:]]
        rehabilitated = (len(last3) == 3 and sum(last3) / 3 >= .15 and last3[-1] > 0 and sum(v > 0 for v in last3) >= 2)
        drawdown_streak = (len(ra_sorted) >= 2 and all(x[1] < 0 for x in ra_sorted[-2:]))
        route_quarantined = ((ra_w >= 3 and ra_s / ra_w <= -.35) or (ra_w >= 2 and ra_wins == 0 and ra_s <= -2.4)) and not rehabilitated
        probation = rehabilitated or (ra_w >= 3 and -.35 < ra_s / ra_w <= -.15) or drawdown_streak
        health = 'SHADOW_QUARANTINE' if route_quarantined else ('PROBATION_REHABILITATED' if rehabilitated else ('PROBATION_STRICT' if probation else 'ACTIVE'))
        avg_r = (ra_s / ra_w) if ra_w else None
        calib = _route_calibration(r, [x[4] for x in ra_sorted]) if health in ('SHADOW_QUARANTINE', 'PROBATION_REHABILITATED') else {'label_ua': ''}
        calib_note = f" · Калібровка: {calib['label_ua']}" if calib.get('label_ua') else ''
        if health == 'SHADOW_QUARANTINE':
            if ra_w >= 2 and ra_wins == 0 and ra_s <= -2.4:
                reason_ua = f'Live: {len(ra_sorted)} збитки (0+), сума {ra_s:+.2f}R · Shadow після: {len(sh_after)}/3{calib_note}'
            else:
                reason_ua = f'Live: n={len(ra_sorted)}, сер. {avg_r:+.2f}R (≤ -0.35R) · Shadow після: {len(sh_after)}/3{calib_note}'
        elif health == 'PROBATION_REHABILITATED':
            reason_ua = f'Вийшов з карантину через Shadow ({len(last3)}/3){calib_note}'
        elif health == 'PROBATION_STRICT':
            if drawdown_streak:
                reason_ua = f'На випробуванні: 2 збитки поспіль (Live n={len(ra_sorted)}, сер. {avg_r:+.2f}R)'
            else:
                reason_ua = f'На випробуванні: Live n={len(ra_sorted)}, сер. {avg_r:+.2f}R'
        else:
            reason_ua = f'Активний · Live n={len(ra_sorted)}, сер. {avg_r:+.2f}R' if ra_sorted else 'Активний · без збитків'
        route_rows.append({
            'route': r,
            'health': health,
            'in_quarantine': bool(route_quarantined),
            'on_probation': bool(probation and not route_quarantined),
            'preferred': r in PREF['ALT'],
            'live_n': len(ra_sorted),
            'live_wins': ra_wins,
            'live_avg_r': round(avg_r, 2) if avg_r is not None else None,
            'live_sum_r': round(ra_s, 2) if ra_w else 0.0,
            'shadow_after_n': len(sh_after),
            'shadow_last3': [round(v, 2) for v in last3],
            'last_live_ts': last_live_ts or None,
            'reason_ua': reason_ua,
        })

    mon = memory.setdefault('v171_quarantine_monitor', {'states': {}, 'events': []})
    prev_states = mon.get('states') or {}
    events = list(mon.get('events') or [])
    is_initial = not prev_states
    new_states = {row['route']: row['health'] for row in route_rows}

    for row in route_rows:
        r = row['route']
        prev_h = prev_states.get(r)
        curr_h = row['health']
        if is_initial:
            if curr_h == 'SHADOW_QUARANTINE':
                ev_ts = row['last_live_ts'] or now
                events.append({
                    'ts': ev_ts,
                    'kyiv': _kyiv_dt(ev_ts),
                    'route': r,
                    'event': 'ENTER_QUARANTINE',
                    'event_ua': 'Пішов у карантин',
                    'from_health': 'ACTIVE',
                    'to_health': curr_h,
                    'detail_ua': row['reason_ua'],
                })
        elif prev_h != curr_h:
            if prev_h != 'SHADOW_QUARANTINE' and curr_h == 'SHADOW_QUARANTINE':
                events.append({
                    'ts': now,
                    'kyiv': _kyiv_dt(now),
                    'route': r,
                    'event': 'ENTER_QUARANTINE',
                    'event_ua': 'Пішов у карантин',
                    'from_health': prev_h or 'ACTIVE',
                    'to_health': curr_h,
                    'detail_ua': row['reason_ua'],
                })
            elif prev_h == 'SHADOW_QUARANTINE' and curr_h != 'SHADOW_QUARANTINE':
                events.append({
                    'ts': now,
                    'kyiv': _kyiv_dt(now),
                    'route': r,
                    'event': 'EXIT_QUARANTINE',
                    'event_ua': 'Вийшов з карантину',
                    'from_health': prev_h,
                    'to_health': curr_h,
                    'detail_ua': row['reason_ua'],
                })

    events.sort(key=lambda e: int(e.get('ts') or 0), reverse=True)
    events = events[:60]
    mon['states'] = new_states
    mon['events'] = events
    mon['updated_ts'] = now

    active_routes = [row['route'] for row in route_rows if not row['in_quarantine']]
    quarantined_routes = [row['route'] for row in route_rows if row['in_quarantine']]
    probation_routes = [row['route'] for row in route_rows if row['on_probation']]
    return {
        'updated_ts': now,
        'updated_kyiv': _kyiv_dt(now),
        'total_count': len(route_rows),
        'active_count': len(active_routes),
        'quarantined_count': len(quarantined_routes),
        'probation_count': len(probation_routes),
        'active_routes': active_routes,
        'quarantined_routes': quarantined_routes,
        'probation_routes': probation_routes,
        'routes': route_rows,
        'events': events[:30],
    }

def evaluate_origin_levels_research(c,series,zones,now,tp_ref=None,cost_frac=None):
    """Explicit offline structural comparison only; never called by admission.
    No actual fill, funded economics, probability, order or TP admission claim.
    The reference TP is not re-derived for a new entry; net RR stays UNKNOWN.
    """
    try:
        source=c.get('v1686_zone')
        if type(source) is not dict or type(now) is not int or now<=0:return []
        s=c.get('side');known=source.get('known')
        if s not in (-1,1) or source.get('side')!=s or type(known) is not int or not 0<known<=now:return []
        lo,hi,tick,bid,ask=[float(x) for x in (source['low'],source['high'],c['tick'],c['bid'],c['ask'])]
        if not all(math.isfinite(x) and x>0 for x in (lo,hi,tick,bid,ask)) or hi<lo or ask<bid:return []
        qt=c.get('quote_ts')
        quote_ok=c.get('quote_valid') is True and c.get('analysis_fresh') is True and type(qt) is int and 0<qt<=now and now-qt<60000
        quote=(ask if s==1 else bid) if quote_ok else None
        native_quote=(bid if s==1 else ask) if quote_ok else None
        if len(series)!=4:return []
        one=complete(series[0],60000,now);five=complete(series[1],300000,now);hour=complete(series[3],3600000,now)
        a1=scale(one) if contiguous(one,60000,16) else None
        a5=scale(five) if contiguous(five,300000,16) and now-five[-1].ts-300000<300000 else None
        ah=scale(hour) if contiguous(hour,3600000,12) and now-hour[-1].ts-3600000<3600000 else None
        anchors=list(_pivots(hour[-96:],s,3600000)) if ah else []
        distal=lo if s==1 else hi;proximal=hi if s==1 else lo;mid=(lo+hi)/2.
        old_stop=float(c['structural_stop'] if c.get('structural_stop') is not None else c['stop'])
        if not math.isfinite(old_stop) or old_stop<=0:return []
        tp=float(tp_ref if tp_ref is not None else c['tp'])
        if not math.isfinite(tp) or tp<=0:return []
        out=[]
        for kind,raw_e in (('ORIGIN_PROXIMAL',proximal),('ORIGIN_MID',mid),('ORIGIN_DISTAL',distal)):
            e=directional_round(raw_e,tick,-s)
            if not (e>0 and lo-tick*1e-6<=e<=hi+tick*1e-6):continue
            dist=s*(quote-e) if quote is not None else None
            native_dist=s*(native_quote-e) if native_quote is not None else None
            reachable=bool(tick<=native_dist<=4*a5) if a5 and native_dist is not None else None
            stops=[]
            if ah and a5 and native_quote is not None and reachable:
                for anchor,anchor_known in anchors:
                    if not 0<anchor_known<=now:continue
                    stop=directional_round(anchor-s*max(2*tick,.1*ah),tick,-s);d=s*(e-stop)
                    if s*(distal-stop)<tick*.5 or s*(old_stop-stop)<-tick*1e-6:continue
                    if stop>0 and H1_STOP_MIN-1e-10<=d/e<=H1_STOP_MAX+1e-10 and s*(native_quote-stop)>0 and ask-bid<=.20*d:stops.append((d,stop))
            risk,stop=min(stops) if stops else (None,None)
            gross=s*(tp-e)/risk if risk and s*(tp-e)>0 else None
            out.append(dict(entry_type=kind,entry=e,dist_ticks=round(dist/tick,2) if dist is not None else None,
                 dist_atr_m1=round(dist/a1,4) if dist is not None and a1 else None,
                 dist_atr_m5=round(dist/a5,4) if dist is not None and a5 else None,
                 reachable_4atr_m5=reachable,sl=stop,h1_stop_status='STRUCTURAL_PROXY' if stop is not None else 'UNKNOWN',
                 tp=tp,tp_status='REFERENCE_ONLY_NOT_CONFIRMED_FOR_NEW_ENTRY',
                 gross_rr=round(gross,3) if gross is not None else None,gross_rr_status='REFERENCE_ONLY_NOT_ADMISSION',
                 net_rr=None,net_rr_status='UNKNOWN_NO_FUNDED_COST_WITNESS',status='OFFLINE_PRICE_GEOMETRY_ONLY'))
        return out
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):return []
