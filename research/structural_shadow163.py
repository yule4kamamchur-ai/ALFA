"""Exact PR163 structural pivot level formula, research-only.
Source: db7cd34601dccfae3a0395c087b4c6232859c0c7,
atlas_structural_lock.py, _levels only. No enrollment, ENABLED or protect hook.
"""
import math
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

def _levels(rows, minutes, end, opened, side, tick):
    step = minutes * 60000
    cutoff = end - end % step
    start = cutoff - 15 * step
    bars = []
    for row in rows:
        ts = row['t'] * 1000
        if ts < start or ts >= cutoff:
            continue
        if ts != start + len(bars)*step:
            return
        o, h, l, c = (float(row[k]) for k in 'ohlc')
        if not 0 < l <= min(o, c) <= max(o, c) <= h or not all(map(math.isfinite, (o,h,l,c))):
            return
        bars.append((h,l,c))
    if len(bars) != 15:
        return
    atr = sum(max(h,prev[2])-min(l,prev[2])
              for prev,(h,l,c) in zip(bars,bars[1:])) / 14
    if not 0 < atr < math.inf:
        return
    # A pivot needs two complete bars on each side and no subsequent breach.
    values = [l if side == 1 else h for h,l,c in bars]
    unit = Decimal(str(tick))
    for i in range(2,13):
        ts = start + i*step
        level = values[i]
        if ts < opened or any(side*(v-level) <= 0 for v in values[i-2:i] + values[i+1:]):
            continue
        raw = Decimal(str(level)) - side * Decimal(str(max(tick, atr*.25)))
        rounding = ROUND_FLOOR if side == 1 else ROUND_CEILING
        price = float((raw / unit).to_integral_value(rounding=rounding)*unit)
        yield dict(minutes=minutes, pivot_ts=ts, confirmed_ts=ts+3*step,
                   level=level, atr14=atr, stop=price)

