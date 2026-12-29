"""Pure, causal ICT ranking evidence: no IO, target creation, candidate
nomination, risk/admission/exit decisions or state writes.

SMT compares aligned 12-bar reference extrema with 3 latest closed bars.
An exclusive HH/LL break is divergence, conflicting signs neutral.
Liquidity void uses 1–3 trailing same-direction candle bodies strictly
above 2 times their own prior ATR14. An observed 3-candle FVG is a price
interval only, neither a synthetic target nor proof of orderbook void.
"""
from math import fsum, isfinite

STEP_M15 = 900_000
STEPS = (60_000, 300_000, STEP_M15, 3_600_000, 14_400_000)
MAX_RANK_DELTA = .025
SMT_REFERENCE = 12
SMT_RECENT = 3
VOID_ATR = 14
VOID_MAX = 3

def _positive(x):
    try:
        return type(x) in (int, float) and isfinite(x) and x > 0
    except (OverflowError, ValueError):
        return False

def _neutral(status='UNKNOWN', tag=None, evidence=None):
    return dict(status=status, tag=tag, rank_delta=0., evidence=evidence)

def _tail(rows, step, now, count):
    # Native Bar.ts is the open clock. Reconcile exact contiguous closed
    # window, including current completed bar; ignore future/unfinished.
    if (not isinstance(rows, (list,tuple)) or type(now) is not int
            or now <= 0 or type(step) is not int or step not in STEPS):
        return None
    end = now // step * step
    start = end - count * step
    if start <= 0:
        return None
    found = {}
    try:
        for b in rows:
            ts = b.ts
            if type(ts) is not int or ts <= 0:
                return None
            if not start <= ts < end:
                continue
            if ts % step or ts in found:
                return None
            o,h,l,c = b.open,b.high,b.low,b.close
            if not all(_positive(v) for v in (o,h,l,c)) or not l <= min(o,c) <= max(o,c) <= h:
                return None
            found[ts] = (ts, float(o), float(h), float(l), float(c))
        if len(found) != count:
            return None
        return tuple(found[t] for t in range(start,end,step))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None

def _breaks(rows, tick):
    baseline, recent = rows[:SMT_REFERENCE], rows[SMT_REFERENCE:]
    old_high = max(x[2] for x in baseline)
    old_low = min(x[3] for x in baseline)
    new_high = max(x[2] for x in recent)
    new_low = min(x[3] for x in recent)
    # Missing BTC tick: strict numerical separation, not a fabricated spec.
    tol = max(old_high,old_low,new_high,new_low) * 1e-12
    high_break = (new_high-old_high >= tick-tol and new_high-old_high > tol
                  if tick is not None else new_high-old_high > tol)
    low_break = (old_low-new_low >= tick-tol and old_low-new_low > tol
                 if tick is not None else old_low-new_low > tol)
    return dict(ref_high=old_high, ref_low=old_low, recent_high=new_high,
                recent_low=new_low, hh=high_break,ll=low_break,
                high_ts=next(x[0] for x in recent if x[2] == new_high),
                low_ts=next(x[0] for x in recent if x[3] == new_low),
                reference_high_ts=next(x[0] for x in baseline if x[2] == old_high),
                reference_low_ts=next(x[0] for x in baseline if x[3] == old_low),
                tick=tick)

def _directional(tag, direction, side, evidence):
    return dict(status='OBSERVED', tag=tag, rank_delta=MAX_RANK_DELTA*side*direction,
                evidence=evidence)

def smt_divergence(alt_bars, btc_bars, *, now_ms, step_ms, side, alt_tick, btc_tick=None):
    """Direction-aware, aligned HH/LL disagreement in closed bars."""
    if (type(side) is not int or side not in (-1,1) or not _positive(alt_tick)
            or (btc_tick is not None and not _positive(btc_tick))):
        return _neutral()
    count = SMT_REFERENCE + SMT_RECENT
    alt = _tail(alt_bars,step_ms,now_ms,count)
    btc = _tail(btc_bars,step_ms,now_ms,count)
    if alt is None or btc is None or tuple(x[0] for x in alt) != tuple(x[0] for x in btc):
        return _neutral()
    a,b = _breaks(alt,alt_tick), _breaks(btc,btc_tick)
    bullish = a['ll'] != b['ll']
    bearish = a['hh'] != b['hh']
    evidence=dict(version='SMT_EXTREMA_12_3_V1', known_ms=alt[-1][0]+step_ms,
                  step_ms=step_ms, reference_start_ms=alt[0][0],
                  recent_start_ms=alt[SMT_REFERENCE][0],
                  alt=a, btc=b, bullish=bullish, bearish=bearish)
    if bullish == bearish:
        return _neutral('AMBIGUOUS' if bullish else 'NO_SIGNAL', evidence=evidence)
    return _directional('ICT_SMT_DIVERGENCE_BULLISH' if bullish else 'ICT_SMT_DIVERGENCE_BEARISH',
                        1 if bullish else -1,side,evidence)

def _atr_prior(rows, i):
    # 14 TR ending in prior bar, with its predecessor.
    prev = rows[i-VOID_ATR-1:i]
    if len(prev) != VOID_ATR+1:
        return None
    try:
        atr = fsum(max(b[2]-b[3], abs(b[2]-a[4]), abs(b[3]-a[4]))
                   for a,b in zip(prev,prev[1:])) / VOID_ATR
        return atr if _positive(atr) else None
    except (OverflowError, ValueError):
        return None

def liquidity_void(bars, *, now_ms, step_ms, side):
    """Trailing displacement and optional FVG evidence only."""
    if type(side) is not int or side not in (-1,1):
        return _neutral()
    rows = _tail(bars,step_ms,now_ms,VOID_ATR+1+VOID_MAX)
    if rows is None:
        return _neutral()
    direction = 1 if rows[-1][4] > rows[-1][1] else -1
    bodies=[]
    for i in range(len(rows)-1,len(rows)-VOID_MAX-1,-1):
        b=rows[i]
        atr = _atr_prior(rows,i)
        if atr is None:
            return _neutral()
        signed_body = direction*(b[4]-b[1])
        ratio = signed_body/atr
        if not isfinite(ratio):
            return _neutral()
        if ratio <= 2.0:
            break
        bodies.append((b,atr,ratio))
    if not bodies:
        return _neutral('NO_SIGNAL', evidence=dict(version='VOID_PRIOR_ATR14_V1',
                                                    known_ms=rows[-1][0]+step_ms,
                                                    step_ms=step_ms,impulse_count=0))
    bodies.reverse()
    first,last = bodies[0][0], bodies[-1][0]
    x,z = rows[-3],rows[-1]
    fvg = None
    if direction == 1 and z[3] > x[2]:
        fvg = [x[2],z[3]]
    elif direction == -1 and z[2] < x[3]:
        fvg = [z[2],x[3]]
    evidence=dict(version='VOID_PRIOR_ATR14_V1',known_ms=last[0]+step_ms,
                  step_ms=step_ms, impulse_count=len(bodies), direction=direction,
                  impulse_start_ms=first[0], body_atr=[v[2] for v in bodies],
                  prior_atr=[v[1] for v in bodies], impulse_open=first[1],
                  impulse_close=last[4], fvg_range=fvg,
                  fvg_source_ms=[x[0],z[0]] if fvg else None,
                  fvg_known_ms=z[0]+step_ms if fvg else None)
    return _directional('ICT_LIQUIDITY_VOID_BULLISH' if direction==1 else 'ICT_LIQUIDITY_VOID_BEARISH',
                        direction,side,evidence)

def _m15(series):
    if isinstance(series,dict):
        return series.get('M15')
    if isinstance(series,(tuple,list)) and len(series)==len(STEPS):
        return series[2]
    return None

def evaluate(series, btc_series, side, quote, tick, now, enabled):
    """Use existing native series only; quote intentionally unused.
    Benchmark may be a mapping with M15 or the native 5-frame tuple.
    """
    enabled = enabled if isinstance(enabled,(set,frozenset,tuple,list)) else ()
    bars = _m15(series)
    return dict(smt=smt_divergence(bars,_m15(btc_series),now_ms=now,step_ms=STEP_M15,
                                    side=side,alt_tick=tick) if 'SMT' in enabled else _neutral('OFF'),
                liquidity_void=liquidity_void(bars,now_ms=now,step_ms=STEP_M15,
                                              side=side) if 'LIQUIDITY_VOID' in enabled else _neutral('OFF'))
