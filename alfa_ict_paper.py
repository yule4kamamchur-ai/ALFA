"""Owner-scoped ICT native PAPER bridge. Pure candle evidence, no IO.
Only the protected HIGH_FREQ cycle may issue new geometry receipts.
Historical validation replays the exact frozen model geometry, independently
of current switches. No ICT receipt changes a prior position or order.
"""
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
import math
import os
import json
import alfa_ict_reason_diag as _rd

ROUTE_FLAGS={
    'ICT_BREAKER_BLOCK':'ALFA_ICT_BREAKER_ENABLED',
    'ICT_MITIGATION_BLOCK':'ALFA_ICT_MITIGATION_ENABLED',
    'ICT_REJECTION_BLOCK':'ALFA_ICT_REJECTION_ENABLED',
    'ICT_FALSE_FLAG':'ALFA_ICT_FALSE_FLAG_ENABLED',
}
ENHANCER_FLAGS={x:'ALFA_ICT_'+x+'_ENABLED' for x in ('SMT','LIQUIDITY_VOID','PROPULSION','TRAPS')}
ROUTES=tuple(ROUTE_FLAGS)
BLOCK_ROUTES=ROUTES[:2]
BLOCK_RANGE_VERSION='ICT_PREPATTERN_RANGE_V1'
VERSION='HIGH_FREQ_ICT_PAPER_V1'
TAG='ict_tags'
TF={'M5':300000,'M15':900000}
FRAMES=('M1','M5','M15','H1','H4')
_BTC=ContextVar('ict_native_btc',default=None)

def enabled(route):
    import alfa_high_freq_paper as hf
    return hf.active() and route in ROUTE_FLAGS and os.getenv(ROUTE_FLAGS[route])=='true'

def enhancer_flags():
    import alfa_high_freq_paper as hf
    return {k for k,v in ENHANCER_FLAGS.items() if hf.active() and os.getenv(v)=='true'}

def remember_btc(bars,now):
    if 'SMT' in enhancer_flags():
        try:_BTC.set((now,tuple(bars)))
        except Exception:_BTC.set(None)

def frame_map(series):
    return dict(zip(FRAMES,series)) if isinstance(series,(tuple,list)) else series

def _number(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x<=0:raise ValueError('number')
    return Decimal(str(x))

def _json_safe(x,depth=0):
    # Finite, bounded JSON witness; no raw series, arbitrary objects or NaNs.
    if depth>7:raise ValueError('nested evidence')
    if x is None or type(x) is bool:return x
    if type(x) in (int,float):
        if not math.isfinite(x):raise ValueError('nonfinite evidence')
        return x
    if type(x) is str and len(x)<=128:return x
    if type(x) is dict and len(x)<=32 and all(type(k) is str and len(k)<=64 for k in x):
        return {k:_json_safe(v,depth+1) for k,v in x.items()}
    if isinstance(x,(list,tuple)) and len(x)<=32:return [_json_safe(v,depth+1) for v in x]
    raise ValueError('unsupported evidence')

def _target_ok(proof,c,now):
    # Target is the model's independently witnessed raw price, rounded toward
    # entry, then front-run by one exchange tick. No copied ALT proof.
    from mexc_geometry import directional_round
    import alfa_high_freq_paper as hf
    try:
        if type(proof['front_run_ticks']) is not int or proof['front_run_ticks']!=1 or type(proof['known']) is not int or not 0<proof['known']<=now:return False
        s=c['side'];t=_number(c['tick']);raw=_number(proof['unoffset_level'])
        src=proof['source'];rng=proof['range'];e=_number(c['entry'])
        if (src.get('known')!=proof['known'] or src.get('tf') not in FRAMES[1:] or
                type(rng['known']) is not int or not 0<rng['known']<=rng['frozen_at']<=now):return False
        lo,hi=_number(rng['low']),_number(rng['high'])
        mid=(lo+hi)/2
        if not lo<=e<=hi or not lo<=raw<=hi or _number(rng['midpoint'])!=mid or s*(mid-e)<=0:return False
        step=src['step'];steps={'M5':300000,'M15':900000,'H1':3600000,'H4':14400000}
        if steps.get(src['tf'])!=step or type(step) is not int:return False
        range_step=steps.get(rng['tf'])
        if range_step not in (900000,3600000) or any(type(rng[k]) is not int or rng[k]<=0 or rng[k]%range_step for k in ('high_ts','low_ts')) or rng['known']!=max(rng['high_ts'],rng['low_ts'])+3*range_step:return False
        kind=src['kind']
        if kind==('EQUAL_HIGH' if s==1 else 'EQUAL_LOW'):
            levels=list(map(_number,src['levels']))
            centers=src['centers']
            if (len(levels)!=2 or not isinstance(centers,list) or len(centers)!=2 or any(type(k) is not int or k<=0 or k%step for k in centers)
                    or not centers[0]<centers[1] or src['known']!=centers[1]+3*step
                    or abs(levels[0]-levels[1])>2*t or raw!=(min(levels) if s==1 else max(levels))):return False
        elif kind in ('FVG','VOID'):
            zl,zh=_number(src['low']),_number(src['high'])
            centers=src['centers']
            if (zl>=zh or raw!=(zl if s==1 else zh) or not isinstance(centers,list) or len(centers)!=3
                    or any(type(k) is not int or k<=0 or k%step for k in centers)
                    or centers[1]!=centers[0]+step or centers[2]!=centers[1]+step or src['known']!=centers[2]+step):return False
        elif kind=='PRIOR_CANDLE_BODY_LIQUIDITY':
            edges=list(map(_number,(src['open'],src['close'])))
            if (type(src['center']) is not int or src['center']<=0 or src['center']%step or src['known']!=src['center']+step
                    or s*(edges[1]-edges[0])>=0 or raw!=(max(edges) if s==1 else min(edges))):return False
        else:return False
        offset=Decimal(str(directional_round(float(raw),float(t),-s)))-s*t
        return (offset==_number(c['tp'])==_number(proof['tp']) and lo<=offset<=hi and s*(offset-mid)>0 and
                proof['target_kind']==c.get('target_kind') and
                c['target_kind'] in ('V1684_CONFIRMED_ZONE','V168_CONFIRMED_SWING','CONFIRMED_LIQUIDITY') and
                hf.target_ok(c,c['tp']))
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False

def _block_range_ok(m,c):
    """Validate the compact bound path at the frozen source clock and at
    actual creation BBO. Historical prior-format receipts remain readable;
    only newly issued block candidates carry the new active receipt.
    """
    try:
        proof=m['target'];path=proof.get('block_range')
        if path is None:return True  # retained prior receipt, not live issuance
        if type(path) is not dict or set(path)!={'version','first_center_ms','from_ms','high_known_ms','low_known_ms','m15_through_ms','through_ms','m15_count','m1_count','path_low','path_high','bid','ask'}:return False
        if path['version']!=BLOCK_RANGE_VERSION:return False
        rng=proof['range'];f=m['evidence']['first'];now=m['decision_ms'];known=m['signal_known_ts']
        if any(type(path[k]) is not int for k in ('first_center_ms','from_ms','high_known_ms','low_known_ms','m15_through_ms','through_ms','m15_count','m1_count')):return False
        step={'M15':900000,'H1':3600000}.get(rng['tf'])
        if step is None:return False
        if not (path['high_known_ms']==rng['high_ts']+3*step and path['low_known_ms']==rng['low_ts']+3*step
                and path['from_ms']==min(path['high_known_ms'],path['low_known_ms'])
                and max(path['high_known_ms'],path['low_known_ms'])==rng['known']<=path['first_center_ms']==rng['frozen_at']==f['center_ms']<known<=now
                and proof['known']<=known):return False
        if not (path['m15_through_ms']==now//900000*900000 and path['through_ms']==now//60000*60000
                and path['m15_count']>0 and path['m1_count']>=0
                and path['m15_through_ms']-path['from_ms']==path['m15_count']*900000
                and path['through_ms']-path['m15_through_ms']==path['m1_count']*60000):return False
        lo,hi=_number(rng['low']),_number(rng['high'])
        return (lo<=_number(path['path_low'])<=_number(path['path_high'])<=hi
                and lo<=_number(path['bid'])<=_number(path['ask'])<=hi
                and lo<=_number(c['bid'])<=_number(c['ask'])<=hi)
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False


def geometry_ok(c):
    import alfa_high_freq_paper as hf
    from mexc_geometry import directional_round
    try:
        m=c[hf.KEY]
        if type(m) is not dict or set(m)!={'version','route','anchor_tf','anchor','anchor_known','anchor_source','buffer','original_invalidation','decision_ms','quote_known_ms','symbol','side','entry','stop','order_type','signal_id','signal_event_key','signal_known_ts','tp','target_kind','target','evidence'}:return False
        if m['version']!=VERSION or m['route'] not in ROUTES or m['anchor_tf']!='M15':return False
        if any(m[k]!=c.get(k) for k in ('symbol','side','entry','stop','order_type','signal_id','signal_event_key','signal_known_ts','tp','target_kind')):return False
        if c.get('setup')!=m['route'] or c.get('v167_route')!=m['route']:return False
        if not all(type(m[k]) is int and m[k]>0 for k in ('anchor_known','signal_known_ts','decision_ms','quote_known_ms')) or not m['anchor_known']<=m['signal_known_ts']<=m['quote_known_ms']<=m['decision_ms'] or m['decision_ms']-m['quote_known_ms']>60000:return False
        s=c['side'];e,sl,t,anchor,b,original=map(_number,(c['entry'],c['stop'],c['tick'],m['anchor'],m['buffer'],m['original_invalidation']))
        if type(s) is not int or s not in (-1,1) or c['order_type'] not in ('MARKET','LIMIT'):return False
        if not (Decimal('.006')*e<=s*(e-sl)<=Decimal('.03')*e and b>=2*t):return False
        src=m['anchor_source']
        if (type(src) is not dict or set(src)!={'center_ms','step','low','high'} or src['step']!=TF[m['anchor_tf']]
                or type(src['center_ms']) is not int or not 0<src['center_ms']+src['step']<=m['anchor_known']
                or _number(src['low'])>_number(src['high']) or anchor!=_number(src['low' if s==1 else 'high']) or original!=anchor):return False
        if directional_round(float(anchor)-s*float(b),float(t),-s)!=c['stop']:return False
        if s*(original-sl)+t*Decimal('0.000001')<b:return False
        if _json_safe(m['target'])!=m['target'] or _json_safe(m['evidence'])!=m['evidence']:return False
        if m['target'].get('source',{}).get('kind')=='PRIOR_CANDLE_BODY_LIQUIDITY' and m['target']['source'].get('model')!=m['route']:return False
        return (m['target'].get('target_authority')=='ICT_NATIVE_DETECTOR_SOURCE_V1' and _target_ok(m['target'],c,m['decision_ms'])
                and (m['route'] not in BLOCK_ROUTES or _block_range_ok(m,c)))
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False

def canonical(c):
    import alfa_high_freq_paper as hf
    m=c.get(hf.KEY)
    return m['route'] if type(m) is dict and m.get('version')==VERSION and geometry_ok(c) else None

def registered(c):
    import alfa_high_freq_paper as hf
    route=canonical(c)
    return bool(route and enabled(route) and hf.registered(c)
                and (route not in BLOCK_ROUTES or (c[hf.KEY]['target'].get('block_range') or {}).get('version')==BLOCK_RANGE_VERSION))

def annotate(c,series,now):
    flags=enhancer_flags()
    if not flags or not isinstance(c,dict):return
    tags={}
    try:
        from alfa_ict_market_context import evaluate
        btc=_BTC.get()
        evidence=evaluate(frame_map(series),{'M15':btc[1]} if btc and btc[0]==now else {},c['side'],c,c['tick'],now,flags)
        for k,f in (('smt','SMT'),('liquidity_void','LIQUIDITY_VOID')):
            if f in flags:tags[k]=_json_safe(evidence[k])
    except Exception:
        pass
    try:
        from alfa_ict_risk_targets import assess
        evidence=assess(c,frame_map(series),now,working_ob=c.get('v1686_zone'))
        for k,f in (('propulsion','PROPULSION'),('traps','TRAPS')):
            if f in flags:tags[k]=_json_safe(evidence[k])
    except Exception:
        pass
    for k,f in (('smt','SMT'),('liquidity_void','LIQUIDITY_VOID'),('propulsion','PROPULSION'),('traps','TRAPS')):
        if f in flags and k not in tags:tags[k]={'status':'UNKNOWN'}
    old=c.get(TAG)
    c[TAG]={**(old if isinstance(old,dict) else {}),**tags}

def position_advice(active,series,now):
    # Advisory only. Do not mutate the original position, entry receipt,
    # stop, exit policy or history. Missing working OB stays UNKNOWN.
    if 'PROPULSION' not in enhancer_flags() or not isinstance(active,dict) or active.get('phase')!='OPEN':return None
    try:
        from alfa_ict_risk_targets import assess
        return _json_safe(assess(active,frame_map(series),now,working_ob=active.get('v1686_zone'))['propulsion'])
    except Exception:return {'status':'UNKNOWN'}

def bonus(c):
    # Two independent directional cues; max shift 0.05 rank points. No
    # bonus for UNKNOWN or falsely labelled Propulsion/Trap advisory tags.
    flags=enhancer_flags()
    out=0.
    for k,f in (('smt','SMT'),('liquidity_void','LIQUIDITY_VOID')):
        if f not in flags:continue
        try:
            tags=c.get(TAG)
            tag=tags.get(k,{}) if isinstance(tags,dict) else {}
            if not isinstance(tag,dict):continue
            value=tag.get('rank_delta')
            if tag.get('status')=='OBSERVED' and type(value) in (int,float) and math.isfinite(value):
                out+=max(-.025,min(.025,value))
        except (AttributeError,TypeError,ValueError,OverflowError):continue
    return out

def _build(base,series,now,zones,proposal):
    import alfa_high_freq_paper as hf
    from mexc_geometry import directional_round
    from mexc_direction import signal_event_key, scale, contiguous
    from mexc_potential_v1684 import complete, zones as native_zones
    from mexc_opportunity import rates, cost_r
    from alfa_ict_risk_targets import select_target,prior_block_range
    route=proposal['route'];s=proposal['side'];order=proposal['order_type'];tf=proposal['anchor_tf']
    if not enabled(route) or type(s) is not int or s not in (-1,1) or order not in ('MARKET','LIMIT') or tf!='M15':return _rd.failed(route,s,'build','ROUTE_SIDE_ORDER_OR_TF')
    sym=base['symbol'];tick=float(base['tick']);bid,ask=base['bid'],base['ask'];q=ask if s==1 else bid
    e=directional_round(float(proposal['entry']),tick,s if order=='MARKET' else -s)
    if order=='MARKET' and e!=directional_round(q,tick,s):return _rd.failed(route,s,'build','MARKET_NOT_DIRECT_QUOTE')
    known=proposal['known_ms'];anchor_known=proposal['anchor_known_ms']
    qt=base.get('quote_ts')
    if (base.get('quote_valid') is not True or not all(type(v) is int and v>0 for v in (known,anchor_known,qt))
            or not anchor_known<=known<=qt<=now or now-qt>60000):return _rd.failed(route,s,'build','QUOTE_OR_CAUSAL_CLOCK')
    # User-authorized model invalidation, not the generic M15 fractal path.
    anchor=float(proposal['anchor_price']);original=float(proposal['invalidation'])
    f=complete(series[FRAMES.index(tf)],TF[tf],now)
    if not contiguous(f,TF[tf],15) or now-f[-1].ts-TF[tf]>=TF[tf]:return _rd.failed(route,s,'build','M15_HISTORY_OR_FRESHNESS')
    proposal_tags=_json_safe(proposal.get('ict_tags') or {})
    center=(proposal_tags.get('second') or {}).get('center_ms') if route=='ICT_BREAKER_BLOCK' else anchor_known-TF[tf]
    matched=[x for x in f if x.ts==center]
    if len(matched)!=1 or (matched[0].low if s==1 else matched[0].high)!=anchor or original!=anchor:return _rd.failed(route,s,'build','ANCHOR_SOURCE_MISMATCH')
    suffix=[x for x in f if x.ts>=center]
    if not contiguous(suffix,TF[tf],len(suffix)):return _rd.failed(route,s,'build','ANCHOR_SUFFIX_GAP')
    anchor_source=dict(center_ms=center,step=TF[tf],low=matched[0].low,high=matched[0].high)
    a=scale(f)
    if not a or not math.isfinite(a):return _rd.failed(route,s,'build','ATR_UNAVAILABLE')
    b=max(2*tick,.1*a)
    stop=directional_round(anchor-s*b,tick,-s);d=s*(e-stop)
    if d<=0 or not .006<=d/e<=.03:return _rd.failed(route,s,'build','STOP_OUTSIDE_BAND')
    if s*(original-stop)+tick*1e-6<b:return _rd.failed(route,s,'build','STOP_INSIDE_INVALIDATION_BUFFER')
    if ask-bid>.2*d:return _rd.failed(route,s,'build','WIDE_SPREAD')
    fees=rates(sym,order)
    ident=f'{sym}:{s}:{route}:{anchor_known}:{known}:{order}:{e}'
    event=signal_event_key(sym,s,known)
    c={**base,**fees,'symbol':sym,'side':s,'entry':e,'stop':stop,'risk':d,'tick':tick,'order_type':order,
       'fee_rate':(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,'slippage_rate':(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,
       'spread_cost_rate':.0004+(ask-bid)/(2*e),'status':'READY','side_ua':'LONG' if s==1 else 'SHORT',
       'status_ua':route,'reason_ua':route,'setup_ua':route,'setup':route,'v167_route':route,'ict_model':route,
       'family':'LIQUIDITY_SWEEP' if route in ('ICT_REJECTION_BLOCK','ICT_FALSE_FLAG') else 'BREAKOUT_RETEST',
       'regime':base.get('regime') if isinstance(base.get('regime'),str) else 'UNKNOWN','research_variant':None,
       'v167_variant':None,'v171_entry':None,'v1686_zone':None,'v178_context':None,'_clean_v2_adaptive_primary':False,'_clean_v2_adaptive_baseline':False,
       'signal_id':ident,'signal_event_key':event,'signal_known_ts':known,
       'trigger_tf':proposal.get('trigger_tf',tf),'trigger_ts':known-TF.get(proposal.get('trigger_tf',tf),TF[tf]),
       'valid':True,'rejection_codes':[],'structural_stop':original,'reference':q,'retest_level':e,'alpha_limit_strict':True,
       'limit_ttl_min':hf.TTL_MIN,'maker_pullback':order=='LIMIT','trail_atr_m5':scale(series[1]),
       'risk_multiplier':1.,'score':0.,'v1684_deferred_target':True}
    if order=='LIMIT' and not hf.resting(c):return _rd.failed(route,s,'build','LIMIT_NOT_RESTING')
    frames=frame_map(series)
    rng=prior_block_range(frames,s,proposal_tags,known,base,now) if route in BLOCK_ROUTES else None
    if route in BLOCK_ROUTES and rng is None:return _rd.failed(route,s,'build','PREPATTERN_RANGE_UNPROVEN')
    t=select_target(c,frames,now,zones=zones,**({'dealing_range':rng} if rng is not None else {'body_hint':proposal_tags}))
    if not isinstance(t,dict):return _rd.failed(route,s,'build','STRUCTURAL_TARGET_UNAVAILABLE')
    # Model source proof shape normalized by the pure selector. Preserve
    # exact observed origin and one-tick offset, reject UNKNOWN.
    proof=_json_safe(t)
    c.update(tp=proof['tp'],target_kind=proof['target_kind'])
    if not _target_ok(proof,c,now):return _rd.failed(route,s,'build','TARGET_WITNESS_INVALID')
    # Do not leap over a nearer meaningful native barrier for PD or money.
    source=float(proof['unoffset_level'])
    nearest=native_zones(c,series,now,zones,high_freq=True,_observe=False)
    if any(s*(directional_round(e+s*z['distance'],tick,-s)-source)<-tick*.5 for z in nearest):return _rd.failed(route,s,'build','NEARER_NATIVE_BARRIER')
    if rng is not None:
        if proof['known']>known:return _rd.failed(route,s,'build','TARGET_AFTER_SIGNAL')
        proof['block_range']=_json_safe(rng['_block_path'])
    proof['target_authority']='ICT_NATIVE_DETECTOR_SOURCE_V1'
    rr=s*(c['tp']-e)/d
    c.update(rr=rr,net_rr=rr-cost_r(c,c['tp'],partial=False),net_rr_estimate=rr-cost_r(c,c['tp'],partial=False))
    c[hf.KEY]=dict(version=VERSION,route=route,anchor_tf=tf,anchor=anchor,anchor_known=anchor_known,anchor_source=anchor_source,buffer=b,
        original_invalidation=original,decision_ms=now,quote_known_ms=qt,symbol=sym,side=s,entry=e,stop=stop,order_type=order,
        signal_id=ident,signal_event_key=event,signal_known_ts=known,tp=c['tp'],target_kind=c['target_kind'],
        target=proof,evidence=proposal_tags)
    c[TAG]={'entry':proposal_tags,'target':proof}
    if not geometry_ok(c):return _rd.failed(route,s,'build','NATIVE_GEOMETRY_RECEIPT_INVALID')
    hf._SCOPE.get().add(hf._key(c[hf.KEY]))
    annotate(c,series,now)
    _rd.note(route,s,'build','GEOMETRY_READY')
    return c

def nominate(base,series,now,zones):
    if not any(enabled(r) for r in ROUTES):return []
    out=[];seen=set()
    for module,rs in (('alfa_ict_block_entries',ROUTES[:2]),('alfa_ict_reversal_routes',ROUTES[2:])):
        if not any(enabled(r) for r in rs):continue
        try:
            from importlib import import_module
            detector=import_module(module).detect
        except Exception:
            for side in (1,-1):_rd.both(rs,side,'result','DETECTOR_IMPORT_FAILED')
            continue
        frames=frame_map(series)
        # M15 causal pattern/anchor only. M5-only reversal research is not
        # a M15-derived retest and cannot become an active model proposal.
        if module=='alfa_ict_reversal_routes':frames={'M1':frames.get('M1',()),'M15':frames.get('M15',())}
        for side in (1,-1):
            _rd.both(rs,side,'invoke','DETECTOR_CALLED')
            try:candidates=detector(frames,side,base,float(base['tick']),now)
            except Exception:
                _rd.both(rs,side,'result','DETECTOR_EXCEPTION');continue
            if not isinstance(candidates,(tuple,list)):
                _rd.both(rs,side,'result','INVALID_DETECTOR_RETURN');continue
            for r in rs:
                _rd.note(r,side,'result','DETECTOR_RETURNED')
            for proposal in candidates[:8]:
                try:
                    if proposal.get('route') not in rs or proposal.get('side')!=side:continue
                    route=proposal['route']
                    _rd.note(route,side,'proposal','BUILD_ATTEMPT')
                    c=_build(base,series,now,zones,proposal)
                    if c is not None and c['signal_id'] not in seen:
                        seen.add(c['signal_id']);out.append(c)
                        _rd.note(route,side,'result','NOMINATED')
                    elif c is not None:_rd.note(route,side,'result','DUPLICATE_NOMINATION')
                except Exception:
                    _rd.note(proposal.get('route') if isinstance(proposal,dict) else None,side,'result','PROPOSAL_BUILD_EXCEPTION');continue
    return out


def nominate_observed(base,series,now,zones):
    """One native invocation, with an optional bounded passive observation."""
    with _rd.observe(r for r in ROUTES if enabled(r)) as report:
        result=nominate(base,series,now,zones)
        return result,report

