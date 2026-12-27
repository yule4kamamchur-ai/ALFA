"""Optional PAPER overlay for new primary Atlas runners, after native BE.

Rollback suppresses new adjustments, never undoes an effective stop.
"""
import math
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

ENABLED = False
KEY = 'atlas_structural_lock_policy'
POLICY = 'PIVOT_2_2_ATR14_QUARTER_V1'


def enroll(active):
    """Called at primary creation only. Never retrofit a persisted order."""
    if (ENABLED is True and active.get('v171_runner') is True
            and active.get('tp1_enabled') is False and not active.get('v1713_policy')
            and not active.get('v1715_policy')):
        active[KEY] = POLICY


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


def protect(active, item, stop, peak, price, end, tick):
    """Compare against the already cost-adjusted native stop after M1 exits."""
    if (ENABLED is not True or active.get(KEY) != POLICY
            or active.get('phase') != 'OPEN' or active.get('data_gap')
            or not active.get('be_armed') or active.get('tp1_enabled')
            or item.get('symbol') != active.get('symbol') or peak < 1):
        return stop
    try:
        side, entry = active['side'], active['entry']
        if (side not in (-1,1) or not all(math.isfinite(v) for v in (peak, entry, price, tick, stop))
                or tick <= 0 or side*(stop-entry) <= 0 or active.get('stop_effective_ts', 0) > end):
            return stop
        choices = []
        for minutes in (5,15):
            for level in _levels(item.get(f'candles_{minutes}m') or [], minutes,
                                 end, active['opened_ts'], side, tick):
                new = level['stop']
                if (new > 0 and side*(new-stop) > tick*.5
                        and side*(price-level['level']) > 0):
                    choices.append(level)
        if not choices:
            return stop
        best = max(choices, key=lambda x: side*x['stop'])
    except (ArithmeticError, TypeError, KeyError, ValueError):
        return stop
    active.update(stop_effective_ts=end, trail_reason=POLICY,
                  atlas_lock_decision=dict(best, prior_stop=stop, decision_ts=end),
                  action_alert=dict(code=POLICY, level='success', ts=end,
                                    title_ua=f"Стоп Runner підтягнуто до {best['stop']}",
                                    detail_ua=f"Підтверджено рівень M{best['minutes']} з буфером ATR."))
    return best['stop']
