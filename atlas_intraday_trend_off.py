"""Detached ATLAS H1 trend continuation hypothesis; default OFF.

No engine hooks, environment toggle, candidate admission or state mutation.
The solely exported nomination requires literal True; returned records are
RESEARCH_ONLY even when their direction and geometry are proved.  The existing
counter-H1 reclaim route and every production filter remain unchanged.

Hypothesis frozen before replay: M5 close breaks its previous six-bar range,
followed by a causal M1 retest and micro structure break.  Native M15-derived
H1/M15 structures must align and native residual conflict must be absent.
"""
from hashlib import sha256
from json import dumps
from math import isfinite

from alfa_alt_trend_research import market_frame, trend_verdict
from atlas_intraday import MINUTE, deadline
from mexc_direction import scale, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r

MODEL = 'ATLAS_H1_BREAK_RETEST_1'
ROUTE = MODEL + '_OFF'
M5 = 5 * MINUTE
M15 = 15 * MINUTE

def _number(value):
    return type(value) in (int,float) and isfinite(value)

def _closed(rows,step,now,count):
    """Contiguous, aligned, closed tail; ignore future/open bars before OHLC access."""
    rows = [r for r in rows if type(r.ts) is int and r.ts + step <= now][-count:]
    end = now//step*step
    if len(rows)!=count or any(r.ts!=end-(count-i)*step for i,r in enumerate(rows)):
        return None
    for r in rows:
        p=(r.open,r.high,r.low,r.close)
        if not all(_number(v) and v>0 for v in p) or not r.low<=min(r.open,r.close)<=max(r.open,r.close)<=r.high:
            return None
    return rows

def _digest(row):
    # Immutable local witness only; verify() recomputes from original prefix and
    # context rather than accepting a self-supplied digest as authority.
    return sha256(dumps(row,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _candidate(base, series, ctx, now, consumed, spec):
    if type(now) is not int or now<=0 or deadline(now)-now<30*MINUTE:
        return []
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if datetime.fromtimestamp(now/1000,ZoneInfo('Europe/Kyiv')).hour<7:
        return []
    if base.get('quote_valid') is not True or type(base.get('quote_ts')) is not int:
        return []
    m=_closed(series[0],MINUTE,now,30)
    f=_closed(series[1],M5,now,72)
    if m is None or f is None or not m[-1].ts+MINUTE<=base['quote_ts']<=now:
        return []
    symbol=base.get('symbol')
    if not isinstance(symbol,str) or symbol!=spec.get('symbol'):
        return []
    ask,bid,tick=base['ask'],base['bid'],base['tick']
    if not all(_number(v) and v>0 for v in (ask,bid,tick)) or ask<bid:
        return []
    frame=market_frame(series[2],now)
    side=frame.get('h1_side')
    if type(side) is not int or side not in (1,-1) or frame.get('m15_side')!=side:
        return []
    verdict=trend_verdict(frame,side,ctx,now)
    if (verdict.get('status')!='OBSERVED' or verdict.get('h1_side')!=side
            or verdict.get('m15_side')!=side or verdict.get('relative_conflict') is not False):
        return []
    quote=ask if side==1 else bid
    edge=lambda b:b.low if side==1 else b.high
    far=lambda b:b.high if side==1 else b.low
    confirm=m[-1]
    # Freeze the *latest* qualifying breakout, not the one giving the best RR.
    # A fully closed breakout must precede each retest bar. Expire after <=2 M5.
    br=None
    for i in range(len(f)-1,len(f)-4,-1):
        prior=f[i-6:i]
        a=scale(f[:i])
        if not a>0 or len(prior)!=6:
            continue
        b=f[i]
        level=max(map(far,prior),key=lambda p:side*p)
        if (side*(b.close-level)>=max(tick,.08*a)
                and side*(b.close-b.open)>=.40*a
                and all(side*(x.close-level)>=-.20*a for x in f[i+1:])):
            br=(b,a,level)
            break
    if br is None:
        return []
    b,a,level=br
    br_known=b.ts+M5
    after=[r for r in m if r.ts>=br_known]
    if len(after)<4 or after[-1] is not confirm:
        return []
    # Retest of the precise pre-existing break level, in the 1–3 last completed
    # M1 bars before confirmation. No close below invalidation or future bars.
    rt=None
    for r in reversed(after[-4:-1]):
        if abs(edge(r)-level)<=max(tick,.10*a) and side*(r.close-level)>=0:
            rt=r;break
    if rt is None or not all(side*(r.close-level)>=-.20*a for r in after):
        return []
    subsequent=[r for r in after if r.ts>=rt.ts]
    if any(side*(edge(r)-level)<-max(2*tick,.20*a) for r in subsequent):
        return []
    anchor=min(map(edge,subsequent),key=lambda p:side*p)
    micro=max(map(far,m[-3:-1]),key=lambda p:side*p)
    if (side*(confirm.close-micro)<.499*tick or side*(confirm.close-level)<=0
            or side*(confirm.close-confirm.open)<.15*scale(m[:-1])):
        return []
    distance=side*(quote-level)
    if not 0<distance<=1.6*a or abs(quote-confirm.close)>.55*a:
        return []
    order='LIMIT' if distance>max(.48*a,2*tick) else 'MARKET'
    e=directional_round(level if order=='LIMIT' else quote,tick,-side if order=='LIMIT' else side)
    if order=='LIMIT':
        recent=f[-30:]
        reach=sorted(max(side*(recent[i].open-edge(r)) for r in recent[i:i+3]) for i in range(28))[20]
        if side*((bid if side==1 else ask)-e)<.999*tick or side*(quote-e)+tick>reach:
            return []
    # Existing adaptive model width limits preserved. No geometry change for
    # monetary objectives; the native sizing stage is NOT run by this module.
    minimum=spec['min_stop_pct']; maximum=spec['max_stop_pct']
    if not all(_number(v) and v>=0 for v in (minimum,maximum)) or not 0<minimum<=maximum:
        return []
    width=max(side*(e-anchor)+max(.30*a,2*tick),1.6*a,max(.008,minimum)*e)
    stop=directional_round(e-side*width,tick,-side)
    risk=side*(e-stop)
    if not stop>0 or not 0<risk<=e*min(.016,maximum) or ask-bid>.15*risk:
        return []
    # Nearest untouched, strictly confirmed M5 opposing liquidity, including
    # all closed M1 after pivot confirmation and the executable quote.  Do not
    # skip nearer targets to fabricate a qualifying gross-RR window.
    levels=[]
    for i in range(2,len(f)-2):
        price=far(f[i])
        known=f[i+2].ts+M5
        if side*(price-e)<=tick:
            continue
        if not all(side*(price-far(r))>0 for j,r in enumerate(f[i-2:]) if j!=2):
            continue
        rounded=directional_round(price,tick,-side)
        if (side*(rounded-quote)<=tick
                or any(side*(rounded-far(r))<=0 for r in f[i+1:])
                or any(side*(rounded-far(r))<=0 for r in m if r.ts>=known)):
            continue
        levels.append((rounded,f[i].ts,known,price))
    if not levels:
        return []
    tp,pivot_ts,pivot_known,pivot_price=min(levels,key=lambda r:side*r[0])
    rr=side*(tp-e)/risk
    if not 2<=rr<=3.5:
        return []
    event=signal_event_key(symbol,side,b.ts+M5)
    ident=f'{symbol}:{side}:{MODEL}:{b.ts}'
    if ident in consumed or event in consumed:
        return []
    fees=rates(symbol,order)
    row=dict(model=MODEL,mode='RESEARCH_ONLY',status='RESEARCH_ONLY',symbol=symbol,
             side=side,entry=e,stop=stop,risk=risk,tp=tp,tick=tick,rr=rr,
             order_type=order,route=ROUTE,signal_id=ident,signal_event_key=event,
             signal_known_ts=confirm.ts+MINUTE,decision_ts=now,quote_ts=base['quote_ts'],
             bid=bid,ask=ask,break_ts=b.ts,break_known_ts=br_known,break_level=level,
             retest_ts=rt.ts,retest_known_ts=rt.ts+MINUTE,structural_stop=anchor,
             target_kind='CONFIRMED_M5_PIVOT_OFF',target_pivot_ts=pivot_ts,
             target_known_ts=pivot_known,target_raw_price=pivot_price,
             trend_verdict=verdict,v171_entry={'kind':MODEL,'known':confirm.ts+MINUTE},
             alpha_limit_strict=True,limit_ttl_min=15,tp1_enabled=False,partial_pct=0.,
             session_end_ms=deadline(now),max_leverage=10,min_net_tp_usdt=10.,
             financial_status='NATIVE_SIZING_REQUIRED',depth_status='NATIVE_FINAL_GATE_REQUIRED',
             fee_rate=(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,
             slippage_rate=(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,
             spread_cost_rate=.0004+(ask-bid)/(2*e),**fees)
    row['net_rr_estimate']=rr-cost_r(row,tp,partial=False)
    if not _number(row['net_rr_estimate']) or row['net_rr_estimate']>5:
        return []
    row['receipt_digest']=_digest(row)
    return [row]

def nominate(base, series, ctx, now, consumed, spec, *, enabled=False):
    """Detached research only. No environment-controlled or native-scope entry."""
    if enabled is not True:
        return []
    try:
        return _candidate(base,series,ctx,now,consumed,spec)
    except (AttributeError,KeyError,IndexError,TypeError,ValueError,OverflowError,ArithmeticError):
        return []

def verify(candidate, base, series, ctx, now, consumed, spec, *, enabled=False):
    """Gate only this research model, recomputing frozen prefix evidence.

    A valid result is still not a native candidate, allocation, order, or fill;
    admission and final funded/Depth gates would require a separately approved
    integration.  It neither accepts nor changes the active reversal model.
    """
    if enabled is not True or not isinstance(candidate,dict) or candidate.get('model')!=MODEL:
        return False
    rows=nominate(base,series,ctx,now,consumed,spec,enabled=True)
    return len(rows)==1 and candidate==rows[0]

