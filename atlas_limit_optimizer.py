"""Optional Phase2 Legacy PAPER repricing. Never fetch or replace orders."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal, ROUND_FLOOR
import time

LIMIT_ENTRY_OPTIMIZER = False


def dec(x):
    return Decimal(str(x))


def grid(c, levels):
    """Closest first, no further than microprice or a tick ahead of support."""
    s, tick = c['side'], dec(c['tick'])
    e, stop, tp = map(dec, (c['entry'], c['stop'], c['tp']))
    bids, asks = sorted(levels['bids'], reverse=True), sorted(levels['asks'])
    bid, ask = dec(bids[0][0]), dec(asks[0][0])
    b, a = dec(bids[0][1]), dec(asks[0][1])
    micro = (ask*b + bid*a)/(a+b)
    rows = bids if s == 1 else asks
    # Three-level cluster by displayed contracts, ties nearest BBO.
    volumes = [dec(x[1]) for x in rows]
    i = max(range(len(rows)-2), key=lambda j: sum(volumes[j:j+3]))
    support = dec(rows[i][0])
    bound = min(s*(ask if s == 1 else bid)-tick, s*micro, s*support+tick,
                s*(tp+2*stop)/3)
    n = int(((bound-s*e)/tick).to_integral_value(rounding=ROUND_FLOOR))
    # Contract rounding makes net feasibility discontinuous.
    return (e+s*k*tick for k in range(n, 0, -1)), micro, support


def _stage(c, price, snap, book, budget, now):
    import mexc_profit_v168 as p
    import alfa_jit_depth_refresh as jit
    from atlas_requote import _fund
    from mexc_opportunity import cost_r
    x = deepcopy(c)
    s = x['side']
    risk = s*(price-dec(x['stop']))
    gain = s*(dec(x['tp'])-price)
    if risk <= 0 or gain < 2*risk or dec(float(price)) != price:
        return None
    x.update(entry=float(price), risk=s*(float(price)-x['stop']), rr=float(gain/risk))
    if (not jit.absence.resting(x, snap) or not jit._fresh_quote(x, snap, now)
            or x.get('v168_tp_band') and p.tp_band(x['rr']) != x['v168_tp_band']):
        return None
    x['spread_cost_rate'] += max(0., (x['ask']-x['bid'])/2*(1/x['entry']-1/c['entry']))
    x['net_rr'] = x['net_rr_estimate'] = x['rr'] - cost_r(x, x['tp'], partial=False)
    x[p.PRIMARY_TARGET_FROZEN] = [x[k] for k in p.PRIMARY_TARGET_ID_FIELDS]
    verdict = jit.gate.check(x, snap, book, now)
    if not verdict['ok']:
        return None
    z = _fund(x, book, budget, now)
    if p._primary_final_floor_reason(x, z['v168_net_tp_usd']):
        return None
    return x, z, verdict


def optimize(cycle, result, pick, book, budget):
    if not LIMIT_ENTRY_OPTIMIZER or pick.get('order_type') != 'LIMIT':
        return result
    try:
        return _optimize(cycle, result, pick, book, budget)
    except Exception as exc:
        result.row['optimizer_fallback'] = type(exc).__name__
        return result


def _optimize(cycle, r, c, book, budget):
    import atlas_intraday as pilot
    import atlas_passive_gates as passive
    import alfa_jit_depth_refresh as jit
    import mexc_profit_v168 as p
    from atlas_requote import Capture
    wire, snap, t, nominal = cycle.fetcher, r.snapshot, r.decision_ms, r.nominal_ms
    scope = pilot._SCOPE.get()
    if not (isinstance(wire, Capture) and scope and scope.get('book') is book
            and cycle._two_phase and r.ready and r.trade_capture is not None
            and r.fallback_receipt is None and pilot.legacy_allowed(c)
            and not c.get('v177_two_step_limit') and jit.absence.resting(c, snap)
            and c.get('primary_target_origin') in ('NATIVE_BASE', 'NATIVE_DETECTOR')
            and not p._primary_target_origin_reason(c, required=True)
            and r.variant == jit.ordinary.variant_id(c)
            and pilot.phase_two_authorized(c, nominal, t)
            and cycle.result_tape_valid(c, r, t)):
        return r
    _, payload = wire.raw[jit.URL+c['symbol']+'?limit=10']
    parsed = jit.micro.parse_depth(payload, snap['depth_received_ts'])
    if any(snap[k] != v for k, v in parsed.items()):
        return r
    prices, micro, support = grid(c, payload['data'])
    start = time.monotonic()
    # Test the full directed interval lazily. Only an individually funded
    # tick is feasible. Never infer net eligibility across rounding gaps.
    for attempt, price in enumerate(prices, 1):
        if time.monotonic()-start > .015 or cycle.clock()-snap['depth_ts'] > 1950:
            r.row['optimizer_fallback'] = 'TIME_BUDGET'
            return r
        try:
            staged = _stage(c, price, snap, book, budget, t)
        except (ValueError, ArithmeticError):
            continue
        if not staged:
            continue
        x, z, verdict = staged
        vid = jit.ordinary.variant_id(x)
        if not vid or passive.identity(c)[:-1] != passive.identity(x)[:-1]:
            return r
        cap = r.trade_capture
        sparse = type(cap) is jit.absence.Bound
        if sparse:
            # Replay the original authenticated raw response at both prices.
            _, deals = wire.raw[jit.DEALS_URL+c['symbol']+'?limit=100']
            diag = {}
            tape = jit._parse_jit_tape(deals, cap.raw.received, diag)
            if cycle.replay_sparse(c, deals, tape, diag, t) is not cap.raw:
                return r
            raw = jit.absence.parse(x, deals, tape, diag, nominal, cap.raw.requested, cap.raw.received)
            if not raw or raw.variant != vid:
                return r
            cap = jit.absence.Bound(raw, cap.depth_digest)
        elif jit._bound_trade_capture(x, r, t) is None:
            return r
        log = dict(ticks_checked=attempt, old_entry=c['entry'], new_entry=x['entry'],
                   shift_ticks=int(c['side']*(price-dec(c['entry']))/dec(c['tick'])),
                   old_gross_rr=c['rr'], old_net_rr=r.sizing['v168_net_rr_usd'],
                   old_net_tp=r.sizing['v168_net_tp_usd'], gross_rr=x['rr'],
                   net_rr=z['v168_net_rr_usd'], net_tp=z['v168_net_tp_usd'],
                   risk_usd=z['portfolio_reserved_risk_usd'], micro_price=float(micro),
                   orderbook_level_support=float(support), original_variant=r.variant)
        out = replace(r, variant=vid, sizing=z, verdict=verdict, trade_capture=cap)
        wall = cycle.clock()
        if not (t <= wall <= snap['depth_ts']+2000 and pilot.phase_two_authorized(c, nominal, wall)
                and cycle.result_tape_valid(c, r, wall) and jit._fresh_quote(x, snap, wall)):
            return r
        # PR159 observes direction independently of price. Re-bind only
        # the authenticated, unchanged verdict on this exact Legacy object.
        if sparse and type(r.row.get('trade_refresh')) is not dict:
            return r
        if passive.enabled(passive.TREND, nominal):
            record = scope['passive_observations'][id(c)]
            proof = record[2][passive.TREND][1]
            if not passive.trend_authorized(c, nominal) or proof != x['v178_context']['alt_trend_v1']:
                return r
            record[2][passive.TREND] = (passive.identity(x), proof)
        if sparse:
            cycle._sparse_issued[id(c)] = (c, raw)
            r.row['trade_refresh']['raw_response_sha256'] = raw.raw_sha256
        c.update(x)
        r.row.update(variant_sha256=vid, limit_optimizer=log)
        return out
    return r
