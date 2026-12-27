"""Offline execution study on pre-reviewed pairs. No runtime hooks or orders."""
from decimal import Decimal
from itertools import groupby
from math import isfinite
from statistics import mean

from alfa_depth_fallback import candidate_cap, receipt_valid
from alfa_primary_depth_gate import check, variant_id

HORIZONS = (30, 60, 180, 300)
TTL = 900_000
KINDS = ('LIMIT', 'MARKET')
INVALID = (KeyError, TypeError, ValueError, ArithmeticError, IndexError)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(x):
    require(type(x) in (int, float) and isfinite(x) and x >= 0, 'NUMBER')
    return x


def positive(x):
    require(number(x) > 0, 'POSITIVE')
    return x


def clock(x):
    require(type(x) is int and x > 0, 'CLOCK')
    return x


def _quotes(symbol, rows, asof):
    usable = {}
    for q in rows:
        if q['symbol'] != symbol or clock(q['received']) > asof:
            continue
        ts = clock(q['ts'])
        require(ts <= q['received'] and positive(q['bid']) < positive(q['ask']), 'BBO')
        pair = q['bid'], q['ask']
        require(ts not in usable or usable[ts][0] == pair, 'CONFLICTING_BBO')
        if ts not in usable or q['received'] < usable[ts][1]:
            usable[ts] = pair, q['received']
    return sorted((ts, received, *pair) for ts, (pair, received) in usable.items())


def markouts(symbol, side, entry, fill_ms, quotes, asof):
    """Last known midpoint at target, maximum staleness 2s, no lookahead."""
    require(type(side) is int and side in (-1, 1), 'SIDE')
    positive(entry)
    clock(asof)
    out = {}
    for h in HORIZONS:
        target = clock(fill_ms) + 1000*h
        try:
            cutoff = min(asof, target)
            window = []
            for q in quotes:
                if q['symbol'] != symbol or clock(q['received']) > cutoff:
                    continue
                ts = clock(q['ts'])
                if target-2000 <= ts <= target:
                    window.append(q)
            rows = _quotes(symbol, window, cutoff)
        except INVALID:
            out[str(h)] = None
            continue
        mid = next(((b+a)/2 for t, r, b, a in reversed(rows)
                    if target-2000 <= t <= r <= target <= asof), None)
        out[str(h)] = None if mid is None else 1e4*side*(mid-entry)/entry
    return out


def _vwap(depth, side, qty):
    levels = depth['asks' if side == 1 else 'bids']
    best = depth['best_ask' if side == 1 else 'best_bid']
    require(levels and levels[0][0] == best, 'DEPTH_BBO')
    used = value = 0.
    prev = None
    for price, size in levels:
        positive(price)
        positive(size)
        require(prev is None or side*(price-prev) > 0, 'DEPTH_ORDER')
        prev = price
        take = min(size, qty-used)
        value += take*price
        used += take
        if used >= qty:
            return value/qty
    raise ValueError('DEPTH_VOLUME')


def _plan(x, kind):
    t, d, side = clock(x['decision_ms']), x['depth'], x['side']
    require(x['v167_route'] != 'MEMORY_RETEST' and x['primary_target_origin']
            in ('NATIVE_BASE', 'NATIVE_DETECTOR', 'ALTERNATIVE_BASE'), 'ROUTE')
    require(d['symbol'] == x['symbol'], 'SYMBOL')
    a = x['arms'][kind]
    c = dict(x, bid=d['best_bid'], ask=d['best_ask'], order_type=kind, entry=a['entry'], signal_id=a['signal_id'],
             quote_ts=a.get('quote_ts'), liquidation_mark=a.get('liquidation_mark'))
    require(variant_id(c) is not None and variant_id(c) == a['native_pass_id']
            and clock(a['native_decision_ms']) == t, 'ADMISSION_JOIN')
    proof = check(c, d, t, t)
    bid, ask = d['best_bid'], d['best_ask']
    if proof['status'] != 'PASS':
        require(proof['status'] == 'STALE' and proof['age_ms'] <= candidate_cap(c)
                and receipt_valid(c, a.get('fresh_bbo_recheck'), t, source=d['depth_ts'],
                                  receive=d['depth_received_ts'], decision=t,
                                  digest=proof['snapshot_sha256']), 'DEPTH_OR_RECHECK')
        mark = c['liquidation_mark']
        require((bid, ask) == (mark['bid'], mark['ask']), 'BBO_CHANGED')
    qty, price, tick = positive(a['qty']), positive(a['entry']), positive(x['tick'])
    if kind == 'MARKET':
        require(abs(_vwap(d, side, qty)-price) < tick*1e-7, 'VWAP_MISMATCH')
    else:
        require(Decimal(str(price)) % Decimal(str(tick)) == 0, 'OFF_TICK')
        require(price <= bid if side == 1 else price >= ask, 'NOT_PASSIVE')
    stop, tp = c['stop'], c['tp']
    risk, reward = side*(price-stop), side*(tp-price)
    require(risk > 0 and reward+1e-12 >= 2*risk, 'GROSS_RR')
    lev = positive(a['leverage'])
    require(type(lev) is int and lev <= 10, 'LEVERAGE')
    in_cost = price*(number(a['entry_fee'])+number(a['funding_reserve']))
    out_rate = number(a['exit_fee'])+number(a['exit_slip'])

    def costs(exit_px):
        return in_cost + exit_px*out_rate + max(price, exit_px)*number(a['extra_cost'])

    loss, gain = qty*(risk+costs(stop)), qty*(reward-costs(tp))
    require(loss <= 7.5 and loss+number(a['other_risk']) <= 15, 'RISK')
    require(gain >= 10 and gain <= 5*loss, 'NET_TP_OR_RR')
    require(qty*(price/lev+costs(stop)) <= number(a['free_margin']), 'MARGIN')
    return dict(entry=price, qty=qty, arrival_bps=1e4*side*(price-(ask+bid)/2)/((ask+bid)/2),
                risk_usdt=loss, net_tp_usdt=gain, entry_fee_bps=a['entry_fee']*1e4)


def _limit_prefix(symbol, evidence, asof, decision, expiry, through):
    """Yield BBO in first-availability order, rejecting conflicts known then.

    Validate each simultaneous receipt group before yielding its records. A
    caller may stop at the first causal fill; later contradictory quotes cannot
    erase that historical observation (nor can they validate later markouts).
    """
    # Receipt clocks are the only fields inspected before the as-of filter.
    # Missing clocks cannot be located causally and fail closed; a well-timed
    # future malformed payload must not erase a previously known prefix.
    available = [q for q in evidence if q['symbol'] == symbol
                 and clock(q['received']) <= asof and q['received'] < expiry]
    seen = {}
    for received, group in groupby(sorted(available, key=lambda q: q['received']),
                                   key=lambda q: q['received']):
        rows = list(group)
        validated = {}
        for q in rows:
            ts = clock(q['ts'])
            if not decision < ts < expiry or ts > through:
                continue
            require(ts <= received and positive(q['bid']) < positive(q['ask']), 'BBO')
            pair = q['bid'], q['ask']
            require(ts not in seen or seen[ts] == pair, 'CONFLICTING_BBO')
            require(ts not in validated or validated[ts] == pair, 'CONFLICTING_BBO')
            validated[ts] = pair
        for ts, pair in sorted(validated.items()):
            if ts in seen:
                continue
            seen[ts] = pair
            yield ts, received, *pair


def _arm(x, kind, quotes, asof, complete):
    plan = _plan(x, kind)
    t, symbol, s = x['decision_ms'], x['symbol'], x['side']
    require(t <= clock(asof), 'FUTURE_DECISION')
    fill = fill_known = t
    if kind == 'LIMIT':
        end = t+TTL
        if complete is None:
            return dict(plan, status='INCOMPLETE')
        through = min(clock(complete), asof)
        fill = fill_known = None
        previous = t
        for ts, received, bid, ask in _limit_prefix(symbol, quotes, asof, t, end, through):
            if ts <= previous or ts-previous > 2000 or received-ts > 2000:
                return dict(plan, status='INCOMPLETE')
            previous = ts
            touch = Decimal(str(ask if s == 1 else bid))
            if s*(touch-Decimal(str(plan['entry']))) <= -Decimal(str(x['tick'])):
                fill, fill_known = ts, received
                break
        if fill is None:
            return dict(plan, status='EXPIRED' if through >= end and end-previous <= 2000 else 'INCOMPLETE')
    labels = markouts(symbol, s, plan['entry'], fill, quotes, asof)
    return dict(plan, status='MODELED', fill_ms=fill, fill_known_ms=fill_known, markout_bps=labels)


def router(event, quotes, asof_ms, complete_through_ms=None):
    """complete_through_ms attests contiguous per-symbol BBO coverage since decision."""
    result = {key: event[key] for key in ('symbol', 'side', 'v167_route', 'signal_event_key', 'decision_ms')}
    result['asof_ms'] = clock(asof_ms)
    for kind in KINDS:
        try:
            result[kind] = _arm(event, kind, quotes, asof_ms, complete_through_ms)
        except INVALID as error:
            result[kind] = dict(status='UNAVAILABLE', reason=str(error))
    return result


def summarize(records):
    """One preselected pair per event. Discard conflicting duplicates."""
    events = {}
    for r in records:
        key = (r['symbol'], r['signal_event_key'])
        if key not in events:
            events[key] = r
        elif events[key] != r:
            events[key] = None

    def mature(r, kind):
        a = r[kind]
        t, end = clock(r['decision_ms']), clock(r['asof_ms'])
        if a['status'] == 'EXPIRED':
            return kind == 'LIMIT' and t+TTL <= end
        if a['status'] != 'MODELED':
            return False
        fill = clock(a['fill_ms'])
        timely = t < fill < t+TTL if kind == 'LIMIT' else fill == t
        return timely and fill+300000 <= end and a['markout_bps']['300'] is not None

    paired = [r for r in events.values() if r and all(mature(r, k) for k in KINDS)]
    data = dict(unique_events=len(events), paired=len(paired), excluded=len(events)-len(paired))
    for kind in KINDS:
        fills = [r[kind] for r in paired if r[kind]['status'] == 'MODELED']
        # Expiries score zero. No imputation for missing observations.
        total = sum(a['markout_bps']['300']-a['entry_fee_bps'] for a in fills)
        data[kind] = dict(fills=len(fills), fill_rate=len(fills)/len(paired) if paired else None,
                          score_bps=total/len(paired) if paired else None,
                          mean_markout_bps={str(h): _mean(fills, str(h)) for h in HORIZONS},
                          n_markout={str(h): sum(a['markout_bps'][str(h)] is not None
                                                for a in fills) for h in HORIZONS})
    return data


def _mean(rows, key):
    values = [a['markout_bps'][key] for a in rows if a['markout_bps'][key] is not None]
    return mean(values) if values else None


def choose(event, records):
    """Offline challenger only, no access to the current event's future tape."""
    past = [r for r in records if r['decision_ms'] <= r['asof_ms'] < event['decision_ms']
            and r['v167_route'] == event['v167_route'] and r['side'] == event['side']
            and r['signal_event_key'] != event['signal_event_key']]
    stats = summarize(past)
    if stats['paired'] < 300 or min(stats[k]['fills'] for k in KINDS) < 75:
        return dict(choice='INSUFFICIENT', stats=stats)
    valid = []
    for kind in KINDS:
        try:
            _plan(event, kind)
        except INVALID:
            continue
        if stats[kind]['score_bps'] > 0:
            valid.append(kind)
    choice = max(valid, key=lambda k: stats[k]['score_bps']) if valid else 'ABSTAIN'
    return dict(choice=choice, stats=stats)
