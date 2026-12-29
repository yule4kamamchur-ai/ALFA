"""Causal ICT Breaker and Mitigation LIMIT nominations (no live authority).

Bar clocks are open timestamps in milliseconds; 2+2 M15 pivots are known
only after the second following bar closes. A first closed structure break
must occur no earlier than the third pivot's confirmation; no retrospective
break acceptance. Expiry/first retest is from that fixed confirmation.
All prices are observed candle extremes or a real candle midpoint.
The caller must separately apply native SL buffer, RR, sizing and admission.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
from mexc_geometry import directional_round

STEP = 900000
MAX_AGE = 3600000
QUOTE_AGE = 60000
WINDOW = 96
DEPTH = 2
ROUTES = ("ICT_BREAKER_BLOCK", "ICT_MITIGATION_BLOCK")
LIMIT_DISTANCE = Decimal(".01")

@dataclass(frozen=True)
class _Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float

import alfa_ict_reason_diag as _rd

def _field(row, name):
    return row[name] if isinstance(row, dict) else getattr(row, name)

def _num(x):
    if type(x) not in (int, float) or not math.isfinite(x) or x <= 0:
        raise ValueError("positive finite number required")
    return float(x)

def _rows(series, now):
    """Reject invalid/stale/gapped/duplicate closed clocks. Ignore future OHLC."""
    src = series.get("M15", ()) if isinstance(series, dict) else series[2]
    closed = []
    for row in src:
        ts = _field(row, "ts")
        if type(ts) is not int or ts <= 0 or ts % STEP:
            return []
        if ts + STEP > now:
            continue
        o, h, l, c = (_num(_field(row, k)) for k in ("open","high","low","close"))
        if not l <= min(o,c) <= max(o,c) <= h:
            return []
        closed.append(_Bar(ts,o,h,l,c))
    closed = closed[-WINDOW:]
    if (len(closed) < 15 or not 0 <= now - closed[-1].ts - STEP < STEP
            or any(b.ts-a.ts != STEP for a,b in zip(closed,closed[1:]))):
        return []
    return closed

def _tail_m1(series, after, now):
    """Complete minute bars in the open M15 suffix, no exchange requests."""
    step=60000
    end=now-now%step
    if end<=after:return []
    src=series.get("M1",()) if isinstance(series,dict) else series[0]
    tail=[]
    for row in src:
        ts=_field(row,"ts")
        if type(ts) is not int or ts<=0 or ts%step:return None
        if ts<after or ts+step>now:continue
        o,h,l,c=(_num(_field(row,k)) for k in ("open","high","low","close"))
        if not l<=min(o,c)<=max(o,c)<=h:return None
        tail.append(_Bar(ts,o,h,l,c))
    if [b.ts for b in tail]!=list(range(after,end,step)):return None
    return tail

def _atr(rows):
    r=rows[-15:]
    return sum(max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
               for a,b in zip(r,r[1:]))/14

def _pivots(rows, side):
    # 0=adverse (low for LONG/high for SHORT), 1=favourable. Outside bars
    # that simultaneously qualify both ways are ambiguous, not ordered.
    def level(b, kind):
        return (b.low if side==1 else b.high) if kind==0 else (b.high if side==1 else b.low)
    out=[]
    for i in range(DEPTH,len(rows)-DEPTH):
        around=rows[i-DEPTH:i]+rows[i+1:i+DEPTH+1]
        hits=[]
        for kind in (0,1):
            p=level(rows[i],kind)
            sign=side if kind==1 else -side
            if all(sign*(p-level(b,kind))>0 for b in around):
                hits.append((kind,i,p,rows[i+DEPTH].ts+STEP))
        if len(hits)==2:
            out.append((None,i,0.,rows[i+DEPTH].ts+STEP))
        else:
            out.extend(hits)
    return out

def _first_break(rows, mid, last, side):
    # A close through the intermediate pivot before the last pivot is known
    # invalidates the sequence; never back-date such a break.
    for j in range(mid[1]+1,len(rows)):
        if side*(rows[j].close-mid[2])>0:
            if j <= last[1] or rows[j].ts+STEP < last[3]:
                return None
            return j
    return None

def _pivot_tag(p, rows):
    return {"price":p[2],"center_ms":rows[p[1]].ts,"known_ms":p[3]}

def _decimal(x): return Decimal(str(x))

def _distance_ok(entry, q, tick, side):
    e,b,t=map(_decimal,(entry,q,tick))
    g=side*(b-e)
    return t<=g<=LIMIT_DISTANCE*b

def _zone(b, side):
    return {"kind":"ICT_CANDLE_WICK_RANGE","side":side,"low":b.low,
            "high":b.high,"step":STEP,"known":b.ts+STEP,"center_ms":b.ts}

def _first_retest(rows, j, zone, side, q, invalidation, m1_tail):
    # The fresh quote must remain beyond the proximal edge and subsequent
    # complete bars must not have touched the zone or broken invalidation.
    prox=zone["high"] if side==1 else zone["low"]
    if side*(q-prox)<=0 or side*(q-invalidation)<=0:
        return False
    for bar in rows[j+1:]+m1_tail:
        if ((bar.low<=prox if side==1 else bar.high>=prox)
                or (bar.low<=invalidation if side==1 else bar.high>=invalidation)):
            return False
    return True

def _breaker(rows, first, mid, last, side, tick):
    # First actual sweep must be at least one tick through the already
    # confirmed first pivot, with intermediate pivot also known by that bar.
    if side*_decimal(first[2])-side*_decimal(last[2]) < _decimal(tick):
        return _rd.failed(ROUTES[0],side,'detector','NO_SWEEP_TICK')
    def extreme(b):return b.low if side==1 else b.high
    swept=next((j for j in range(mid[1]+1,last[1]+1)
                if side*(_decimal(first[2])-_decimal(extreme(rows[j])))>=_decimal(tick)),None)
    if swept is None or rows[swept].ts<max(first[3],mid[3]):
        return _rd.failed(ROUTES[0],side,'detector','SWEEP_NOT_CAUSALLY_CONFIRMED')
    a=next((j for j in range(swept-1,mid[1]-1,-1)
            if side*(rows[j].close-rows[j].open)>0),None)
    if a is None:
        return _rd.failed(ROUTES[0],side,'detector','NO_BREAKER_SOURCE_CANDLE')
    return a,last[2],last[3],{"sweep_bar_ms":rows[swept].ts,
                             "swept_level":first[2]}

def _mitigation(rows, first, mid, last, side, tick, break_idx):
    # Operational M/W definition: two strict same-side peaks within a fixed
    # max(2 ticks, .25 ATR14) band. ATR is frozen at the second pivot's
    # confirmation, NEVER recalculated with later candles.
    confirm_i=last[1]+DEPTH
    prefix=rows[:confirm_i+1]
    if len(prefix)<15:
        return _rd.failed(ROUTES[1],side,'detector','INSUFFICIENT_PREPATTERN_HISTORY')
    tol=max(2*tick,.25*_atr(prefix))
    if abs(last[2]-first[2])>tol:
        return _rd.failed(ROUTES[1],side,'detector','DOUBLE_PIVOT_TOLERANCE')
    # Candle A = latest same-direction candle in second-leg approach, before
    # the second peak/trough. Full wick range, not body; do not choose using
    # the later break. LONG bullish/SHORT bearish.
    a=next((j for j in range(last[1]-1,mid[1],-1)
            if side*(rows[j].close-rows[j].open)>0),None)
    if a is None:
        return _rd.failed(ROUTES[1],side,'detector','NO_MITIGATION_SOURCE_CANDLE')
    b=rows[a];invalidation=b.low if side==1 else b.high
    return a,invalidation,b.ts+STEP,{"double_pivot_tolerance":tol}

def detect(series, side, quote, tick, now):
    """Pure LIMIT nominations. No synthetic targets, quantity, funds, or GET.

    `series` is a scanner tuple (M1,M5,M15,H1,H4) or a {"M15": rows} map.
    Quote must have fresh bid/ask and quote_ts. Every nomination fixes its
    event to the first closed break, preserving one event across re-scans.
    Breaker top/mid are two variants of that event; mitigation only its
    specified wick edge. Native host applies actual buffer and all economics.
    """
    if type(side) is not int or side not in (-1,1) or type(now) is not int:
        return []
    try:
        tick=_num(tick);bid=_num(quote["bid"]);ask=_num(quote["ask"])
        q=ask if side==1 else bid
        qt=quote["quote_ts"]
        if (bid>ask or type(qt) is not int or not 0<=now-qt<=QUOTE_AGE
                or quote.get("quote_valid") is False):
            _rd.both(ROUTES,side,'detector','QUOTE_INVALID_OR_STALE');return []
        rows=_rows(series,now)
        if not rows:
            _rd.both(ROUTES,side,'detector','CLOSED_M15_HISTORY');return []
        tail=_tail_m1(series,rows[-1].ts+STEP,now)
        if tail is None:
            _rd.both(ROUTES,side,'detector','M1_SUFFIX_INVALID');return []
        pivots=_pivots(rows,side)
        if len(pivots)<3:_rd.both(ROUTES,side,'detector','INSUFFICIENT_CONFIRMED_PIVOTS')
        result=[];latest={route:0 for route in ROUTES}
        for first,mid,last in zip(pivots,pivots[1:],pivots[2:]):
            if (first[0],mid[0],last[0])!=(0,1,0):
                _rd.both(ROUTES,side,'detector','PIVOT_TRIPLE_PATTERN');continue
            if not first[1]<mid[1]<last[1]:
                _rd.both(ROUTES,side,'detector','PIVOT_TRIPLE_ORDER');continue
            j=_first_break(rows,mid,last,side)
            if j is None:
                _rd.both(ROUTES,side,'detector','NO_FIRST_BREAK');continue
            known=rows[j].ts+STEP
            if not 0<=now-known<MAX_AGE:
                _rd.both(ROUTES,side,'detector','BREAK_STALE');continue
            for route, spec in (
                (ROUTES[0],_breaker(rows,first,mid,last,side,tick)),
                (ROUTES[1],_mitigation(rows,first,mid,last,side,tick,j))):
                if spec is None:
                    continue
                a,anchor,anchor_known,extra=spec
                latest[route]=max(latest[route],known)
                zone=_zone(rows[a],side)
                if zone["high"]-zone["low"]<tick:
                    _rd.note(route,side,'detector','ZONE_BELOW_TICK');continue
                if not _first_retest(rows,j,zone,side,q,anchor,tail):
                    _rd.note(route,side,'detector','FIRST_RETEST_ALREADY_TOUCHED_OR_INVALID');continue
                prox=zone["high"] if side==1 else zone["low"]
                levels=[("PROXIMAL",prox)]
                if route==ROUTES[0]:
                    levels.append(("MID",(zone["high"]+zone["low"])/2))
                seen=set()
                for variant, raw_level in levels:
                    entry=directional_round(raw_level,tick,-side)
                    if (entry in seen or not zone["low"]<=entry<=zone["high"]
                            or side*(entry-anchor)<=0 or not _distance_ok(entry,q,tick,side)):
                        _rd.note(route,side,'detector','RESTING_GEOMETRY');continue
                    seen.add(entry)
                    result.append({"route":route,"side":side,"order_type":"LIMIT",
                        "entry":entry,"invalidation":anchor,"known_ms":known,
                        "anchor_price":anchor,"anchor_known_ms":anchor_known,
                        "anchor_tf":"M15","ict_tags":{"model_version":"ICT_BLOCKS_V1",
                            "variant":variant,"first":_pivot_tag(first,rows),
                            "intermediate":_pivot_tag(mid,rows),
                            "second":_pivot_tag(last,rows),"break_ms":known,
                            "break_close":rows[j].close,"entry_zone":zone,
                            **extra}})
        # Keep most recent confirmed identity per route, no retrospective
        # optimal-price selection. Both fixed Breaker variants remain paired.
        returned=[r for r in result if r["known_ms"]==latest[r["route"]]]
        for r in returned:_rd.note(r['route'],side,'detector','PROPOSAL_RETURNED')
        return returned
    except (KeyError,IndexError,AttributeError,TypeError,ValueError,OverflowError,InvalidOperation):
        _rd.both(ROUTES,side,'detector','DETECTOR_INPUT_EXCEPTION');return []


