"""P1 offline thesis observation, with no authority to move a stop or exit.

Inputs must come from one symbol and a frozen entry record. Known timestamps
are bar-close boundaries. asof_ms is the observation time, never backdate an
action to a bar boundary. Carry confirmed breaks until a closed M5 reclaims the frozen level.
"""
from math import isfinite

M5, M15 = 300000, 900000


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _positive(x):
    return type(x) in (float, int) and isfinite(x) and x > 0


def _time(x):
    return type(x) is int and x > 0


def _origin(p, cutoff):
    """Do not substitute a current pivot, stop or target for the entry level."""
    side = p['side']
    dna, zone = p.get('v171_entry') or {}, p.get('v1686_zone')
    if dna.get('kind') == 'ATLAS_INTRADAY_RECLAIM_1':
        level, known, source = dna['level'], dna['known'], 'RECLAIM'
        _check(_positive(level) and _positive(dna['anchor'])
               and side*(level-dna['anchor']) > 0
               and side*(dna['anchor']-p['initial_stop']) > 0, 'BAD_SWEEP')
    elif zone is not None:
        _check(type(zone['side']) is int and zone['side'] == side
               and _positive(zone['low']) and _positive(zone['high'])
               and zone['low'] <= zone['high'], 'BAD_ZONE')
        level = zone['low' if side == 1 else 'high']
        known, source = zone['known'], 'ZONE_DISTAL'
    elif dna.get('kind') in ('ORIGIN_RETEST', 'OB_DISTAL'):
        level, known, source = dna['level'], dna['known'], dna['kind']
    else:
        _check(p['v167_route'] not in ('SMC_FVG', 'SMC_ORDER_BLOCK'), 'MISSING_ORIGIN_ZONE')
        level, known, source = dna['h1_anchor'], dna['h1_known'], 'H1_ANCHOR'
    _check(_time(known) and known <= cutoff, 'ORIGIN_NOT_KNOWN')
    _check(_positive(level) and side*(p['entry']-level) >= 0
           and side*(level-p['initial_stop']) > 0, 'INVALID_ORIGIN_GEOMETRY')
    return level, known, source


def _closed(rows, step, start, end, symbol, asof):
    data = {}
    for bar in rows:
        t = bar['t']
        _check(_time(t), 'BAR_CLOCK')
        t *= 1000
        if t < start or t+step > end:
            continue
        received = bar.get('received_ms', t+step)
        _check(_time(received) and received >= t+step, 'BAR_RECEIPT')
        if received > asof:
            continue
        _check(bar.get('symbol', symbol) == symbol, 'WRONG_SYMBOL')
        _check(t % step == 0 and t not in data, 'DUPLICATE_OR_MISALIGNED')
        o, h, l, c = (bar[k] for k in ('o', 'h', 'l', 'c'))
        _check(all(map(_positive, (o,h,l,c))) and l <= min(o,c) <= max(o,c) <= h, 'BAD_OHLC')
        data[t] = bar
    _check(len(data) == (end-start)//step, 'GAP_OR_STALE')
    return data


def thesis(position, bars5, bars15, asof_ms, *, checkpoint=None, recent=False):
    """Native candle {t: open seconds, o, h, l, c}. Evaluate closed, post-fill bars."""
    evidence = {}
    def result(state, reason):
        return dict(state=state, reason=reason, asof_ms=asof_ms if _time(asof_ms) else None,
                    evidence=evidence)

    try:
        p = position
        opened, side, tick = p['opened_ts'], p['side'], p['tick']
        placed = p.get('placed_ts', opened)
        _check(all(map(_time, (placed, opened, asof_ms))) and placed <= opened <= asof_ms, 'BAD_CLOCK')
        _check(p['phase'] == 'OPEN' and type(side) is int and side in (-1,1)
               and all(_positive(x) for x in (tick, p['entry'], p['initial_stop']))
               and all(type(p[k]) is str and p[k] for k in ('symbol','signal_id','v167_route'))
               and p['v167_route'] != 'MEMORY_RETEST', 'BAD_POSITION')
        level, known, source = _origin(p, placed)
        evidence.update(origin=level, origin_known_ms=known, source=source)
        end15, end5 = asof_ms//M15*M15, asof_ms//M5*M5
        start = (opened+M15-1)//M15*M15
        # Late attachment is allowed for structural display only.
        cursor = None
        breach = failed = None
        if recent:
            limit = end15-2*M15
            if checkpoint:
                cursor = checkpoint['m5_known_ms']
                breach, failed = checkpoint['break_ms'], checkpoint['failed_reclaim_ms']
                _check(_time(cursor) and cursor % M5 == 0 and start <= cursor <= end5
                       and level == checkpoint['origin'], 'BAD_CURSOR')
                _check(breach is None or (_time(breach) and start < breach <= cursor
                       and breach % M15 == 0), 'BAD_BREAK')
                _check(failed is None or (_time(failed) and breach is not None
                       and breach < failed <= cursor and failed % M5 == 0), 'BAD_RETEST')
                limit = min(limit, cursor//M15*M15)
            start = max(start,limit)
        _check(start < end15, 'AWAIT_FULL_POST_FILL_M15')
        five = _closed(bars5, M5, start, end5, p['symbol'], asof_ms)
        fifteen = _closed(bars15, M15, start, end15, p['symbol'], asof_ms)
        # Native timeframes must agree on the closing print.
        for t, b in fifteen.items():
            _check(abs(b['c']-five[t+M15-M5]['c']) < tick*1e-6, 'CONFLICTING_CLOSE')
        evidence.update(m5_known_ms=end5, m15_known_ms=end15, from_ms=start,
                        break_ms=None, failed_reclaim_ms=None)
        recovered = None
        close, prior = None, None
        wick = False
        # One tick through on M15 is a warning. Only a subsequent independent
        # M5 that actually retests the boundary and rejects it can confirm.
        for t in range(start, end5, M5):
            b = five[t]
            prior, close = close, side*(b['c']-level)/tick
            wick = side*(b['l' if side == 1 else 'h']-level) < 0
            beyond = close <= -1+1e-8
            if cursor is not None and t < cursor:
                continue
            if close >= 0:
                if breach is not None:
                    recovered = t+M5
                    evidence.update(recovered_break_ms=breach, recovered_ms=recovered)
                breach, failed = None, None
            elif breach is not None and beyond and side*(b['h' if side == 1 else 'l']-level) >= 0:
                failed = failed or t+M5
            if (t+M5) % M15 == 0 and beyond and breach is None:
                breach = t+M5
        evidence.update(break_ms=breach, failed_reclaim_ms=failed, close_ticks=close)
        if failed is not None:
            return result('INVALIDATED', 'M15_BREAK_THEN_FAILED_M5_RECLAIM')
        if breach is not None:
            return result('AT_RISK', 'M15_BREAK_UNCONFIRMED')
        if close < 0:
            return result('WEAKENING', 'M5_BELOW_SIGNED_ORIGIN')
        if recovered == end5 or wick or prior < 0:
            return result('NORMAL_PULLBACK', 'ORIGIN_RECLAIMED')
        if close < prior:
            return result('NORMAL_PULLBACK', 'ORIGIN_INTACT')
        return result('HEALTHY', 'ORIGIN_HELD')
    except ValueError as error:
        return result('DATA_UNKNOWN', str(error))
    except (AttributeError, ArithmeticError, KeyError, TypeError, IndexError):
        return result('DATA_UNKNOWN', 'INCOMPLETE_RECORD')
