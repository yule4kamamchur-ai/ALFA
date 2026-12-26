"""Detached opt-in geometry experiment for ATLAS_INTRADAY_RECLAIM_1.

No production activation or external data fetch. All input timestamps are bar
opens in ms. Higher-frame targets must pre-exist and remain untouched.
"""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from math import ceil, isfinite

from mexc_direction import contiguous
from mexc_geometry import directional_round

MINUTE = 60000
M5, M15, H1 = 5 * MINUTE, 15 * MINUTE, 60 * MINUTE
_SCOPE = ContextVar("atlas_geometry_research", default=None)
MAX_OBSERVATIONS = 8192


class Receipt:
    def __init__(self, enabled):
        self.enabled = enabled is True
        self.observations = set()
        self.counts = Counter()
        self.dropped = 0
        self.proofs = {}
        self.proof_dropped = 0

    def record(self, decision, event, order, stage, reason):
        # Deduplicate the same cycle, signal, route, stage and reason. No raw data.
        ident = sha256(repr((decision, event, order, stage, reason)).encode()).hexdigest()
        if ident in self.observations:
            return
        if len(self.observations) >= MAX_OBSERVATIONS:
            self.dropped += 1
            return
        self.observations.add(ident)
        self.counts[(order, stage, reason)] += 1

    def target(self, decision, event, order, frame, pivot, known, price):
        # Bounded offline provenance; only public market level/timestamps,
        # hashed event identity. No raw candles, quotes, or financial data.
        ident = sha256(repr((decision,event,order,frame,pivot,known,price)).encode()).hexdigest()
        if ident in self.proofs:
            return
        if len(self.proofs) >= 128:
            self.proof_dropped += 1
            return
        self.proofs[ident] = {"decision":decision,"order":order,"frame":frame,
                              "pivot":pivot,"known":known,"price":price}
    def report(self):
        return {"enabled": self.enabled, "observations": len(self.observations),
                "dropped": self.dropped,
                "counts": {"|".join(k): v for k, v in sorted(self.counts.items())},
                "target_proofs":dict(self.proofs),"proof_dropped":self.proof_dropped}


@contextmanager
def research_scope(enabled=False):
    """Only explicit boolean True selects B. Explicit False records baseline A."""
    receipt = Receipt(enabled)
    token = _SCOPE.set(receipt)
    try:
        yield receipt
    finally:
        _SCOPE.reset(token)


def observing():
    return _SCOPE.get() is not None


def enabled():
    scope = _SCOPE.get()
    return scope is not None and scope.enabled


def note(now, event, order, stage, reason):
    scope = _SCOPE.get()
    if scope is not None:
        scope.record(now, event, order, stage, reason)


def target_proof(now,event,order,frame,pivot,known,price):
    scope = _SCOPE.get()
    if scope is not None and scope.enabled:
        scope.target(now,event,order,frame,pivot,known,price)


def calm(atr, entry):
    # The prior 0.8% fixed floor would bind above 1.6 ATR.
    return isfinite(atr) and isfinite(entry) and entry > 0 and 0 < atr <= .005 * entry


def stop_width(entry, anchor, side, atr, tick, spec, experiment):
    # Never lower the per-symbol protected floor or the structural/ATR floors.
    floor = float(spec["min_stop_pct"])
    minimum = floor if experiment is True and calm(atr, entry) else max(.008, floor)
    return max(side * (entry - anchor) + max(.3 * atr, 2 * tick),
               1.6 * atr, minimum * entry)


def _closed(rows, step, cutoff, history_ms, minimum):
    """Reject missing/misaligned/stale or malformed support; do not sort/fill gaps."""
    start = cutoff // step * step - history_ms
    bars = [b for b in rows if start <= b.ts and b.ts + step <= cutoff]
    if len(bars) < minimum or not contiguous(bars, step, len(bars)):
        return []
    if not 0 <= cutoff - bars[-1].ts - step < step:
        return []
    if not all(type(b.ts) is int and b.ts % step == 0
               and all(isfinite(x) and x > 0 for x in (b.open, b.high, b.low, b.close))
               and b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high
               for b in bars):
        return []
    return bars


def _far(b, side):
    return b.high if side == 1 else b.low


def _recent_tail(rows, step, start, cutoff):
    """All complete constituent bars after a coarser frame's last close."""
    if start % step or start > cutoff:
        return None
    count = (cutoff - start) // step
    tail = [b for b in rows if start <= b.ts and b.ts + step <= cutoff]
    if not count:
        return [] if not tail else None
    if len(tail) != count or tail[0].ts != start or not contiguous(tail, step, count):
        return None
    if not all(type(b.ts) is int and all(isfinite(x) and x > 0 for x in
               (b.open, b.high, b.low, b.close))
               and b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high
               for b in tail):
        return None
    return tail


def favorable_reach(rows, side, cutoff, horizon_ms):
    """75th empirical favorable percentage move over complete prior M5 windows.

    This is a causal *reach screen*, not a TP-first, WR, or probability claim.
    Uses nearest-rank percentile of >=20 completed, potentially overlapping
    windows, normalized by each window's own starting open. No future bars.
    """
    bars_n = horizon_ms // M5
    if bars_n < 6 or bars_n > 48:
        return None
    anchor_cutoff = cutoff // M5 * M5
    bars = _closed(rows, M5, anchor_cutoff, 24 * H1, bars_n + 19)
    if not bars:
        return None
    moves = sorted(max(0., max(side * (_far(b, side) - bars[i].open)
                                  for b in bars[i:i + bars_n]) / bars[i].open)
                   for i in range(len(bars) - bars_n + 1))
    return moves[ceil(.75 * len(moves)) - 1]


def higher_targets(series, now, sweep_ts, horizon_ms, side, entry, quote, risk, tick):
    """Return eligible native frame levels and distinct rejection causes.

    Confirmation requires two fully closed neighbours on each side, and no
    equal or crossed level afterward, including finer closed tails + quote.
    Full horizon is bounded by caller's actual intraday deadline.
    """
    reach = favorable_reach(series[1], side, sweep_ts, horizon_ms)
    if reach is None:
        return [], {"REACH_HISTORY_UNKNOWN"}
    levels = []
    rejected = set()
    # Native M15 up to 24h, H1 up to 48h. The H1 path needs real H1 input.
    for index, step, history, name in ((2, M15, 24*H1, "M15"),
                                       (3, H1, 48*H1, "H1")):
        bars = _closed(series[index], step, now, history, history//step) if len(series)>index else []
        if not bars:
            rejected.add(name+"_HISTORY_UNKNOWN")
            continue
        # Check every suffix after the coarse close, never infer from absent bars.
        close = bars[-1].ts + step
        finer = []
        for j, smaller in ((2, M15), (1, M5), (0, MINUTE)):
            if smaller >= step:
                continue
            tail = _recent_tail(series[j], smaller, close, now)
            if tail is None:
                finer = None
                break
            finer.extend(tail)
            if tail:
                close = tail[-1].ts + smaller
        if finer is None:
            rejected.add(name+"_TAIL_UNKNOWN")
            continue
        if close != now // MINUTE * MINUTE:
            rejected.add(name+"_TAIL_UNKNOWN")
            continue
        possible = False
        for i in range(2, len(bars)-2):
            price = _far(bars[i], side)
            rr = side * (price-entry) / risk
            if not 2 <= rr <= 3.5:
                continue
            if any(side*(price-_far(b,side)) <= 0
                   for j,b in enumerate(bars[i-2:]) if j != 2):
                continue
            if any(side*(price-_far(b,side)) <= 0 for b in finer):
                continue
            if side*(price-quote) <= tick:
                continue
            possible = True
            rounded = directional_round(price,tick,-side)
            # The executable tick-rounded target, not just the raw pivot,
            # must itself still be untouched.
            if any(side*(rounded-_far(b,side)) <= 0
                   for j,b in enumerate(bars[i-2:]) if j != 2):
                rejected.add(name+"_ROUNDED_TOUCHED")
                continue
            if any(side*(rounded-_far(b,side)) <= 0 for b in finer):
                rejected.add(name+"_ROUNDED_TOUCHED")
                continue
            if (not 2 <= side*(rounded-entry)/risk <= 3.5
                    or side*(rounded-quote) <= tick):
                continue
            if side*(rounded-entry)/entry > reach:
                rejected.add(name+"_REACH_EXCEEDED")
                continue
            levels.append((rounded,name,bars[i].ts,bars[i+2].ts+step))
        if not possible:
            rejected.add(name+"_NO_LIVE_PIVOT")
    return levels,rejected
