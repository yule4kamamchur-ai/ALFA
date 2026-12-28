"""Causal, read-only sweep/reclaim ranking evidence.

Not a probability, admission rule or market-data request. Each score must
reconcile to an existing native detector's frozen source (not to an optimized
entry, stop, target, or post-decision wick). The bounded heuristic is fixed
before observing outcomes: 40% capped penetration/ATR, 35% inverse closed-bar
reclaim delay, 25% swept-side wick fraction. A same-bar reclaim has delay 0;
OHLCV cannot establish intrabar timing.
"""
from __future__ import annotations

from math import isfinite

STEPS=(60000,300000,900000,3600000,14400000)
FRAMES=('M1','M5','M15','H1','H4')
ADAPTIVE='ATLAS_INTRADAY_RECLAIM_1'
KEYS=('sweep_score','sweep_penetration_atr','sweep_reclaim_delay_bars',
      'sweep_wick_rejection','sweep_tf','sweep_known_ms')


def _missing(source='UNAVAILABLE'):
    return {**dict.fromkeys(KEYS), 'sweep_source':source}


def _num(value):
    return type(value) in (int,float) and isfinite(value)


def _timestamp(value):
    return type(value) is int and value>0


def _close(a,b,tick):
    # Strict detector handoff equality, not proximity to another price zone.
    return _num(a) and _num(b) and abs(a-b)<=tick*1e-7


def _window(series,step,end,count):
    """Exact closed, contiguous source window. Ignore bars after its cutoff."""
    if not isinstance(series,(tuple,list)) or not _timestamp(end) or end%step:
        return None
    rows=series[STEPS.index(step)]
    if not isinstance(rows,(tuple,list)):return None
    start=end-count*step
    selected=[]
    for b in rows:
        ts=getattr(b,'ts',None)
        if not _timestamp(ts):return None
        if not start<=ts<end:continue
        o,h,l,c=(getattr(b,k,None) for k in ('open','high','low','close'))
        if not all(_num(v) for v in (o,h,l,c)) or not 0<l<=min(o,c)<=max(o,c)<=h:
            return None
        selected.append(b)
    if [b.ts for b in selected]!=list(range(start,end,step)):return None
    return selected


def _atr(rows):
    """Native 14-TR mean, obtained only from pre-sweep closed bars."""
    ranges=[max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
            for a,b in zip(rows[-15:],rows[-14:])]
    return sum(ranges)/len(ranges) if len(ranges)==14 else 0.


def _edge(b,s):return b.low if s==1 else b.high
def _far(b,s):return b.high if s==1 else b.low


def _score(b,s,level,atr,delay,source,step,known):
    penetration=s*(level-_edge(b,s))
    width=b.high-b.low
    wick=min(b.open,b.close)-b.low if s==1 else b.high-max(b.open,b.close)
    if not (isfinite(atr) and atr>0 and penetration>0 and width>0 and 0<=wick<=width):
        return _missing()
    depth=penetration/atr
    rejection=wick/width
    if not isfinite(depth):return _missing()
    score=.40*min(depth,1.)+.35/(1+delay)+.25*rejection
    return dict(sweep_source=source,sweep_score=round(score,12),
                sweep_penetration_atr=round(depth,12),
                sweep_reclaim_delay_bars=delay,sweep_wick_rejection=round(rejection,12),
                sweep_tf=FRAMES[STEPS.index(step)],sweep_known_ms=known)


def _legacy(c,series,s,tick,known):
    tf=c.get('trigger_tf')
    if tf not in ('M1','M5'):return _missing()
    step=STEPS[FRAMES.index(tf)]
    ts=c.get('trigger_ts')
    if not _timestamp(ts) or ts+step!=known:return _missing()
    rows=_window(series,step,known,22)
    if rows is None:return _missing()
    b=rows[-1];pre=rows[-11:-1]
    level=min((_edge(x,s) for x in pre),key=lambda p:s*p)
    anchor=_edge(b,s)-s*tick
    atr=_atr(rows[:-1])
    if not (_close(c.get('retest_level'),level,tick) and _close(c.get('structural_stop'),anchor,tick)
            and s*(level-_edge(b,s))>=tick-tick*1e-7
            and s*(b.close-level)>tick and s*(b.close-b.open)>=.35*atr
            and b.high>b.low and s*(b.close-(b.high+b.low)/2)>=.10*(b.high-b.low)):
        return _missing()
    return _score(b,s,level,atr,0,'LEGACY_HYBRID',step,known)


def _smc(c,series,s,tick,known):
    z=c.get('v1686_zone')
    if not isinstance(z,dict) or z.get('kind')!='SWEEP_MSS' or type(z.get('side')) is not int or z['side']!=s:
        return _missing()
    step=z.get('step');formed=z.get('known')
    tf=c.get('trigger_tf');ts=c.get('trigger_ts')
    if tf not in ('M1','M5') or not _timestamp(ts) or ts+STEPS[FRAMES.index(tf)]!=known:return _missing()
    if type(step) is not int or step not in STEPS[1:] or not _timestamp(formed) or formed>known:
        return _missing()
    # structure_map uses the original formation bar, six preceding extrema,
    # and a 15-bar ATR window. Verify exact zone, not its later reaction.
    rows=_window(series,step,formed,17)
    if rows is None:return _missing()
    b=rows[-1];pre=rows[:-1]
    level=min((_edge(x,s) for x in pre[-6:]),key=lambda p:s*p)
    atr=_atr(pre)
    lo,hi=(b.low,min(b.open,b.close)) if s==1 else (max(b.open,b.close),b.high)
    if not (_close(z.get('low'),lo,tick) and _close(z.get('high'),hi,tick)
            and _close(z.get('atr'),atr,tick) and atr>0 and hi-lo>=tick-tick*1e-7
            and s*(level-_edge(b,s))>=.12*atr and s*(b.close-level)>=.12*atr
            and s*(b.close-b.open)>=.4*atr and s*(b.close-_far(pre[-1],s))>tick):
        return _missing()
    return _score(b,s,level,atr,0,'NATIVE_SMC_SWEEP_MSS',step,formed)


def _adaptive(c,series,s,tick,known):
    entry=c.get('v171_entry')
    if not isinstance(entry,dict) or entry.get('kind')!=ADAPTIVE:return _missing()
    ts=entry.get('sweep_ts')
    if not _timestamp(ts) or entry.get('known')!=known or c.get('trigger_tf')!='M1' or c.get('trigger_ts')!=known-STEPS[0]:
        return _missing()
    # Native detector uses the most extreme of five bars immediately before
    # its confirmation. Stable min chooses the first equal wick, as in detect.
    m=_window(series,60000,known,6)
    if m is None:return _missing()
    sweep=min(m[:-1],key=lambda b:s*_edge(b,s))
    if sweep.ts!=ts:return _missing()
    five_end=ts//300000*300000
    f=_window(series,300000,five_end,15)
    if f is None:return _missing()
    anchor=_edge(sweep,s)
    level=min((_edge(b,s) for b in f[-6:]),key=lambda p:s*p)
    last=m[-1]
    shift=max((_far(b,s) for b in m[-3:-1]),key=lambda p:s*p)
    if not (_close(entry.get('anchor'),anchor,tick) and _close(entry.get('level'),level,tick)
            and _close(c.get('structural_stop'),anchor,tick) and _close(c.get('retest_level'),level,tick)
            and s*(level-anchor)>=.999*tick and s*(_edge(last,s)-anchor)>0
            and s*(last.close-shift)>=.499*tick and s*(last.close-level)>0):
        return _missing()
    reclaim=next((b for b in m if b.ts>=ts and s*(b.close-level)>0),None)
    if reclaim is None:return _missing()
    delay=(reclaim.ts-ts)//60000
    return _score(sweep,s,level,_atr(f),delay,'ADAPTIVE_SWEEP_RECLAIM',60000,known)


def sweep_features(candidate,series,now_ms):
    """Return bounded observational features or None-valued, neutral evidence.

    Call only with the native prepared/source candidate and native tuple of
    Bar arrays ordered M1/M5/M15/H1/H4. Does not alter any input.
    """
    if not isinstance(candidate,dict):return _missing()
    c=candidate
    if c.get('research_variant') or c.get('v167_variant'):return _missing('NOT_APPLICABLE')
    setup=c.get('setup');route=c.get('v167_route')
    legacy=setup=='M5_LIQUIDITY_SWEEP_RECLAIM' and route in (None,'LIQUIDITY_SWEEP')
    sweep=setup=='SMC_SWEEP_MSS' and route in (None,'SMC_SWEEP_MSS')
    if not (legacy or sweep) or c.get('family')!='LIQUIDITY_SWEEP':return _missing('NOT_APPLICABLE')
    try:
        s=c.get('side');tick=c.get('tick');known=c.get('signal_known_ts')
        if type(s) is not int or s not in (-1,1) or not _num(tick) or tick<=0 or not _timestamp(known) or not _timestamp(now_ms) or known>now_ms:
            return _missing()
        if not isinstance(series,(tuple,list)) or len(series)<4:return _missing()
        if legacy:return _legacy(c,series,s,tick,known)
        entry=c.get('v171_entry')
        if isinstance(entry,dict) and entry.get('kind')==ADAPTIVE:return _adaptive(c,series,s,tick,known)
        return _smc(c,series,s,tick,known)
    except (AttributeError,IndexError,KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        return _missing()
