"""Conservative, independent ICT-inspired reversal setup proposals.

Pure OHLC-only research/default rules, not an authentic/proprietary ICT
implementation or an assertion of edge. These functions never admit orders:
returned LIMIT geometry is a first-retest proposal after the latest closed
confirmation. The native PAPER scope, target/SL policy, fee/stress sizing,
Depth/tape, cooldown, TTL, lifecycle (including 1-tick fill), and risk gates
remain in authority. No fetch, book mutation, hindsight or RR-driven price fit.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
import alfa_ict_reason_diag as _rd

REJECTION = 'ICT_REJECTION_BLOCK'
FALSE_FLAG = 'ICT_FALSE_FLAG'
TIMEFRAMES = (('M15', 900_000), ('M5', 300_000))
# Frozen conservative defaults, not calibrated against outcomes.
BODY_LOOKBACK = 6
WICK_SHARE = .60
WICK_BODY_RATIO = 2.0
IMPULSE_BARS = 3
FLAG_BARS = 4
IMPULSE_MEDIAN_RANGE = 1.5
FLAG_IMPULSE_RATIO = .70
BREAK_WAIT_BARS = 3
MAX_REST_GAP = .01
HISTORY = 32
M1_STEP = 60_000
MAX_PREPHASE_QUOTE_AGE_MS = 60_000  # existing native pre-Phase2 gate


@dataclass(frozen=True)
class _Candle:
    """Price transformed by side; favourable direction is always upward."""
    ts: int
    o: float
    h: float
    l: float
    c: float

    @property
    def body_lo(self):
        return min(self.o, self.c)

    @property
    def body_hi(self):
        return max(self.o, self.c)

    @property
    def span(self):
        return self.h - self.l


def _price(value):
    if type(value) not in (int, float):
        return None
    x = float(value)
    return x if math.isfinite(x) and x > 0 else None


def _closed(rows, step, now, side):
    """Preserve input ordering, reject duplicate/conflicting or gapped prefix.

    Valid future/incomplete rows are ignored before reading prices. Only the
    finite, aligned, contiguous tail used by the detector may influence it.
    Require the latest expected complete candle at this decision time.
    """
    try:
        closed = []
        for b in rows:
            ts = b.ts
            if type(ts) is not int or ts < 0:
                return []
            if ts + step <= now:
                closed.append(b)
        tail = closed[-HISTORY:]
        if not tail or tail[-1].ts + step != now // step * step:
            return []
        out = []
        for i, b in enumerate(tail):
            if b.ts % step or (i and b.ts != tail[i-1].ts + step):
                return []
            o, h, l, c = map(_price, (b.open, b.high, b.low, b.close))
            if None in (o, h, l, c) or not l <= min(o, c) <= max(o, c) <= h:
                return []
            out.append(_Candle(b.ts, side*o, side*h if side == 1 else side*l,
                               side*l if side == 1 else side*h, side*c))
        return out
    except (AttributeError, TypeError, ValueError, OverflowError):
        return []


def _first_retest_still_pending(raw, known, now, side, entry, invalidation, tick):
    """Require the actual complete closed M1 suffix after confirmation.

    Unclosed/future bars are never read. An exact historical touch already
    falsifies the FIRST_RESTING_RETEST label, even if the stricter native
    execution threshold would not have filled. No backdated fills. Return a
    count only when coverage and pre-touch state are directly established.
    """
    end=now//M1_STEP*M1_STEP
    if (type(known) is not int or known%M1_STEP or known>end or
            known<0 or end-known>TIMEFRAMES[0][1]):
        return None
    expected=known
    eps=tick*1e-8
    try:
        for b in raw:
            ts=b.ts
            if type(ts) is not int or ts<0:
                return None
            if not known<=ts<end:
                continue
            # All expected rows, exact order (including duplicate rejection).
            if ts!=expected:
                return None
            o,h,l,c=map(_price,(b.open,b.high,b.low,b.close))
            if None in (o,h,l,c) or not l<=min(o,c)<=max(o,c)<=h:
                return None
            worst=side*(l if side==1 else h)
            if worst<=side*entry+eps or worst<=side*invalidation+eps:
                return None
            expected+=M1_STEP
    except (AttributeError,TypeError,ValueError,OverflowError):
        return None
    if expected!=end:
        return None
    return (end-known)//M1_STEP


def _rest_ok(entry, invalidation, q, tick, side):
    # Raw technical prices only. The host rounds and buffers the SL, and
    # independently enforces the final 0.6–3% band. Never stretch a stop here.
    eps = tick * 1e-8
    e, a = side*entry, side*invalidation
    return (e > 0 and a > 0 and q - entry >= tick - eps and
            entry - invalidation >= tick - eps and
            (q - entry) / abs(q) <= MAX_REST_GAP + 1e-12 and
            (entry - invalidation) / e <= .03 + 1e-12)


def _body_target(rows, observed, side, step, entry, q, tick):
    """Nearest prior opposite-polarity body edge; never jump a failed one.

    All prices here are side-normalized. Select on distance from entry alone,
    prior to reachability/PD/RR. The earliest source wins a same-price tie.
    If that selected source was later penetrated or is no longer ahead of
    the resting quote plus the one-tick front-run, fail closed, not farther.
    The native host verifies the exact closed body and its causal timestamp.
    """
    eps=tick*1e-8
    sources=[b for b in rows if b.c < b.o and b.body_hi > entry+eps]
    if not sources:
        return None
    b=min(sources,key=lambda x:(x.body_hi,x.ts))
    if (b.body_hi-q<2*tick-eps or
            any(x.ts>b.ts and x.h>=b.body_hi+tick-eps for x in observed)):
        return None
    return {'target_level':side*b.body_hi, 'target_known_ms':b.ts+step,
            'target_candle_ts':b.ts,'target_type':'PRIOR_CANDLE_BODY_LIQUIDITY',
            'target_pad_ticks':1,'target_ahead_quote':True}


def _proposal(route, side, tf, step, confirmed, origin, entry, anchor, tags):
    return {'route':route, 'side':side, 'order_type':'LIMIT',
            'entry':side*entry, 'invalidation':side*anchor.l,
            'known_ms':confirmed.ts+step, 'anchor_known_ms':anchor.ts+step,
            'anchor_price':side*anchor.l, 'anchor_tf':tf,
            'event_key':f'{route}:{side}:{tf}:{origin.ts}:{confirmed.ts+step}',
            'ict_tags':{'setup_tf':tf, 'origin_known_ms':origin.ts+step,
                        'confirmed_ms':confirmed.ts+step, 'retest_policy':'FIRST_RESTING_RETEST',
                        **tags}}


def _rejection(rows, side, q, tick, tf, step):
    if len(rows) < BODY_LOOKBACK + 1:
        if tf=='M15':_rd.note(REJECTION,side,'detector','CLOSED_M15_HISTORY')
        return None
    b = rows[-1]
    prior = rows[-1-BODY_LOOKBACK:-1]
    pool_bar = min(prior, key=lambda x: (x.body_lo, x.ts))
    pool = pool_bar.body_lo
    wick, body = b.body_lo-b.l, b.body_hi-b.body_lo
    eps = tick * 1e-8
    if (b.span <= 0 or wick < WICK_SHARE*b.span-eps or
            wick < WICK_BODY_RATIO*max(body, tick)-eps or
            b.l > pool-tick+eps or b.body_lo < pool+tick-eps or
            b.c <= b.o):
        return _rd.failed(REJECTION,side,'detector','WICK_SWEEP_RECLAIM_PREDICATES')
    entry = b.body_lo
    target = _body_target(prior, rows, side, step, entry, q, tick)
    # A freshly reclaimed body edge and a not-yet-traversed opposite prior
    # body level. One tick is the documented natural TP pad, native host
    # may impose additional conservative rounding; do not stretch target.
    if not _rest_ok(entry,b.l,q,tick,side):
        return _rd.failed(REJECTION,side,'detector','RESTING_GEOMETRY')
    if target is None or side*target['target_level'] - q < 2*tick-eps:
        return _rd.failed(REJECTION,side,'detector','PRIOR_BODY_TARGET_UNAVAILABLE')
    return _proposal(REJECTION,side,tf,step,b,b,entry,b,{
        'swept_body_level':side*pool, 'swept_body_known_ms':pool_bar.ts+step,
        'wick_share':wick/b.span, 'wick_to_body':wick/max(body,tick),
        'retest_edge':'WICK_NEAR_BODY_EDGE', **target})


def _false_flag(rows, side, q, tick, tf, step):
    # Search only setups whose FIRST opposite close-break is the latest bar.
    # Wait length bounded and deterministic; latest sweep takes precedence.
    eps = tick * 1e-8
    n = len(rows)
    for wait in range(1, BREAK_WAIT_BARS+1):
        if n < IMPULSE_BARS + FLAG_BARS + 1 + wait:
            if tf=='M15':_rd.note(FALSE_FLAG,side,'detector','CLOSED_M15_HISTORY')
            continue
        k = n-1-wait
        sweep, br = rows[k], rows[-1]
        flag = rows[k-FLAG_BARS:k]
        impulse = rows[k-FLAG_BARS-IMPULSE_BARS:k-FLAG_BARS]
        inter = rows[k+1:-1]
        adversity = impulse[0].o - impulse[-1].c
        flag_hi, flag_lo = max(x.h for x in flag), min(x.l for x in flag)
        body_pool_bar = min(flag, key=lambda x:(x.body_lo,x.ts))
        body_pool = body_pool_bar.body_lo
        if (adversity < IMPULSE_MEDIAN_RANGE*median(x.span for x in impulse)-eps or
                adversity < 2*tick-eps or sum(x.c<x.o for x in impulse)<2 or
                flag_hi-flag_lo > FLAG_IMPULSE_RATIO*adversity+eps or
                not flag_lo-tick <= impulse[-1].c <= flag_hi+tick):
            _rd.note(FALSE_FLAG,side,'detector','IMPULSE_FLAG_PREDICATES');continue
        # False exit behind resting candle BODY liquidity, then reclaim it.
        # The favourable structural break must be a different closed bar;
        # reject same-candle opposite-extremum ambiguity.
        if (sweep.l > body_pool-tick+eps or sweep.c < body_pool+tick-eps or
                sweep.c >= flag_hi or sweep.h > flag_hi+tick+eps):
            _rd.note(FALSE_FLAG,side,'detector','FALSE_SWEEP_RECLAIM');continue
        if any(x.l < sweep.l-tick+eps or x.c >= flag_hi+tick-eps for x in inter):
            _rd.note(FALSE_FLAG,side,'detector','INTERIM_INVALIDATION_OR_PRIOR_BREAK');continue
        if (br.c < flag_hi+tick-eps or br.c <= br.o or br.o > flag_hi+tick+eps or
                br.l < sweep.l-tick+eps):
            _rd.note(FALSE_FLAG,side,'detector','NO_FIRST_OPPOSITE_CLOSE_BREAK');continue
        # Last opposite-bodied candle before the FIRST closed favourable
        # break is the source OB. A bullish sweep need not form an OB;
        # reject instead of inventing a midpoint. Use body proximal edge.
        source = [x for x in [sweep,*inter] if x.c < x.o]
        if not source:
            _rd.note(FALSE_FLAG,side,'detector','NO_OPPOSITE_BODY_OB');continue
        ob = source[-1]
        entry = ob.body_hi
        # No earlier touch after OB exists before confirmation; if a later
        # interim candle has already visited its edge, the first-retest
        # thesis is ambiguous/stale and no proposal is emitted.
        if any(x.ts > ob.ts and x.l <= entry+eps for x in inter):
            _rd.note(FALSE_FLAG,side,'detector','PRIOR_OB_EDGE_TOUCH');continue
        anchor = min([sweep,ob],key=lambda x:(x.l,x.ts))
        if not _rest_ok(entry,anchor.l,q,tick,side):
            _rd.note(FALSE_FLAG,side,'detector','RESTING_GEOMETRY');continue
        target = _body_target(impulse,rows,side,step,entry,q,tick)
        if target is None:
            _rd.note(FALSE_FLAG,side,'detector','PRIOR_BODY_TARGET_UNAVAILABLE');continue
        return _proposal(FALSE_FLAG,side,tf,step,br,ob,entry,anchor,{
            'impulse_start_ms':impulse[0].ts, 'impulse_known_ms':impulse[-1].ts+step,
            'flag_start_ms':flag[0].ts, 'flag_known_ms':flag[-1].ts+step,
            'flag_opposite_extremum':side*flag_hi,
            'swept_body_level':side*body_pool,
            'swept_body_known_ms':body_pool_bar.ts+step,
            'sweep_known_ms':sweep.ts+step, 'ob_known_ms':ob.ts+step,
            'ob_body_lo':min(side*ob.body_lo,side*ob.body_hi),
            'ob_body_hi':max(side*ob.body_lo,side*ob.body_hi),
            'retest_edge':'OB_BODY_PROXIMAL', **(target or {})})
    return None


def detect(series, side, quote, tick, now):
    """Return at most one proposal per route; M15 wins equal confirmation.

    No MARKET conversion, no past candidate if confirmation is no longer the
    latest complete candle. Require native prephase quote validity/age and a
    complete untouched closed M1 suffix through now. Resting LIMIT is emitted only on the first
    confirmed pattern; stable event_key lets the native book de-duplicate
    repeated scans of that same closed candle.
    """
    if (not isinstance(series,dict) or not isinstance(quote,dict) or
            type(side) is not int or side not in (-1,1) or
            type(now) is not int or now<0):
        return []
    tick = _price(tick)
    bid, ask = _price(quote.get('bid')), _price(quote.get('ask'))
    qt=quote.get('quote_ts')
    if (tick is None or bid is None or ask is None or bid>ask or
            quote.get('quote_valid') is not True or type(qt) is not int or
            not 0<=now-qt<=MAX_PREPHASE_QUOTE_AGE_MS):
        _rd.both((REJECTION,FALSE_FLAG),side,'detector','QUOTE_INVALID_OR_STALE');return []
    q = side*(ask if side==1 else bid)
    out = {}
    for tf,step in TIMEFRAMES:
        rows = _closed(series.get(tf,()),step,now,side)
        for fn in (_rejection,_false_flag):
            found=fn(rows,side,q,tick,tf,step)
            if found is None:continue
            if qt<found['known_ms']:
                _rd.note(found['route'],side,'detector','QUOTE_BEFORE_CONFIRMATION');continue
            checked=_first_retest_still_pending(series.get('M1',()),
                found['known_ms'],now,side,found['entry'],found['invalidation'],tick)
            if checked is None:
                _rd.note(found['route'],side,'detector','M1_SUFFIX_GAP_TOUCH_OR_INVALIDATION');continue
            found['ict_tags']['post_confirm_closed_m1_checked']=checked
            found['ict_tags']['post_confirm_m1_through_ms']=now//M1_STEP*M1_STEP
            old=out.get(found['route'])
            if old is None or found['known_ms']>old['known_ms']:
                out[found['route']]=found
    seen=set()
    proposals=[]
    for route in (REJECTION,FALSE_FLAG):
        p=out.get(route)
        if p is None: continue
        k=(route,p['entry'],p['invalidation'],p['known_ms'])
        if k in seen:continue
        seen.add(k)
        proposals.append(p)
        _rd.note(route,side,'detector','PROPOSAL_RETURNED')
    return proposals

