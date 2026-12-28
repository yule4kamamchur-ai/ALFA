"""Optional primary Phase 2 vetoes. No order construction, mutation or I/O."""
import math
import os

from atlas_intraday import looks_adaptive

FLAG = 'ALFA_PAPER_ENTRY_QUALITY'
RELEASE = False
MINUTE = 60_000


def enabled():
    # A deployment environment may veto a reviewed release, never grant one.
    return RELEASE is True and os.getenv(FLAG, 'ON') == 'ON'


def _positive(x):
    return type(x) in (int, float) and 0 < x < math.inf


def _windows(rows, minutes):
    # Use exchange boundaries, never a rolling, incomplete M5 or M15 bar.
    start = (-rows[0].ts // MINUTE) % minutes
    return [rows[i:i+minutes] for i in range(start, len(rows)-minutes+1, minutes)]


def veto(c, bars, now):
    """Return only an additional rejection reason for a new candidate."""
    route = c.get('v167_route')
    market = (route == 'LOCAL_M5_BOS' and c.get('order_type') == 'MARKET'
              and 'v168_market_break_retest' not in c)
    limit = route == 'R24_FRESH_BASE_CONTINUATION' and c.get('order_type') == 'LIMIT'
    if not (market or limit) or looks_adaptive(c):
        return None
    unknown = 'ENTRY_EVIDENCE_UNKNOWN'
    side, known, clock = c.get('side'), c.get('signal_known_ts'), c.get('quote_ts')
    end = now - now % MINUTE
    if (type(side) is not int or side not in (-1, 1) or type(known) is not int
            or type(clock) is not int or not 0 < known <= end <= clock <= now):
        return unknown
    rows = [b for b in bars if b.ts < end][-100:]
    if len(rows) != 100 or any(
            b.ts != end-(100-i)*MINUTE or
            not (0 < b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high < math.inf)
            or not _positive(b.close) or not _positive(b.open)
            for i, b in enumerate(rows)):
        return unknown
    five = _windows(rows, 5)
    if market:
        level = c.get('retest_level')
        if not _positive(level):
            return unknown
        if all(side*(w[-1].close-w[0].open) < 0 for w in (five[-1], _windows(rows, 15)[-1])):
            return 'ENTRY_M5_M15_OPPOSED'
        if side*(rows[-1].close-level) <= 0:
            return 'ENTRY_LEVEL_LOST'
        if side*(rows[-1].close-rows[-1].open) <= 0:
            return 'ENTRY_BODY_UNCONFIRMED'
        return None

    bid, ask, tick, entry = (c.get(k) for k in ('bid', 'ask', 'tick', 'entry'))
    if not all(map(_positive, (bid, ask, tick, entry))) or bid > ask:
        return unknown
    # Lower empirical 75th percentile of past directional 15-minute excursions.
    # Budget includes the spread at decision and one tick beyond the requested fill.
    moves = sorted(max(side*(w[0].open-(b.low if side == 1 else b.high))
                       for group in five[i:i+3] for b in group)
                   for i, w in enumerate(five[:-2]))
    reach = moves[(len(moves)-1)*3//4]
    quote = ask if side == 1 else bid
    if side*(quote-entry) + tick > reach + tick*1e-7:
        return 'ENTRY_LIMIT_OUT_OF_REACH'
    return None


def primary_clock():
    if not enabled():
        return None
    import atlas_intraday as pilot
    import mexc_profit_v168 as engine
    scope = pilot._SCOPE.get() or {}
    now = scope.get('nominal_ms')
    if (type(now) is int and scope.get('two_phase') is True
            and engine._primary_budget_enabled()):
        return now
    return None


def screen(scored, instruments, report, now):
    """Stable subsequence only. The native sizing and execution gates still own admission."""
    import mexc_multi_scanner as sc
    from mexc_profit_v167 import bars
    cache, kept, rejected = {}, [], {}
    for item, candidate in scored:
        symbol = candidate.get('symbol')
        if candidate.get('v167_route') not in ('LOCAL_M5_BOS', 'R24_FRESH_BASE_CONTINUATION'):
            kept.append((item, candidate))
            continue
        if symbol not in cache:
            row = instruments.get(symbol, {})
            series = row.get('_potential_series') or {}
            try:
                cache[symbol] = bars(sc, series.get('Min1', row.get('candles_1m')))
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                cache[symbol] = []
        reason = veto(candidate, cache[symbol], now)
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
        else:
            kept.append((item, candidate))
    report['entry_quality'] = dict(checked_pool=len(scored), rejected=rejected)
    return kept
