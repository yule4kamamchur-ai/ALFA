"""Closed-bar structural nominations. Never place or mutate an order."""
from contextlib import contextmanager
from contextvars import ContextVar
from math import isfinite
from mexc_direction import contiguous, scale
from atlas_cooldown import blocked

ENABLED = False
_scope = ContextVar("atlas_wave_primary", default=None)
MODEL = "ATLAS_WAVE_V1"


@contextmanager
def primary(book, ordinary):
    token = _scope.set(book if ENABLED and ordinary is True else None)
    try:
        yield
    finally:
        _scope.reset(token)


def active():
    return _scope.get() is not None


def veto(c, now):
    if not active():
        return None
    if c.get('v167_route') == 'MEMORY_RETEST' or c.get('primary_target_origin') == 'ALTERNATIVE_EXT':
        return 'ATLAS_FORBIDDEN'
    if blocked(_scope.get(), c['symbol'], c['side'], now):
        return 'ATLAS_COOLDOWN_6H'
    if c.get('atlas_wave') and (not c.get('atlas_swing') or c.get('target_kind') != 'V1684_CONFIRMED_ZONE'
            or c.get('primary_target_origin') != 'NATIVE_BASE'
            or c['side'] * (c['tp'] - c['entry']) < 2 * c['risk']):
        return 'ATLAS_NATIVE_RR'
    return None


def pattern(rows, step, side, tick, now):
    """Eight-bar range, impulse through edge, separate closed rejection."""
    if not contiguous(rows, step, 10) or not 0 <= now-rows[-1].ts-step < 120000:
        return None
    prior, impulse, bar = rows[-10:-2], rows[-2], rows[-1]
    edge = max(b.high for b in prior) if side == 1 else min(b.low for b in prior)
    anchor = bar.low if side == 1 else bar.high
    if (side*(impulse.close-edge) < tick*.999 or side*(impulse.close-impulse.open) <= 0
            or side*(anchor-edge) > tick*1.001 or side*(bar.close-edge) < tick*.999
            or side*(bar.close-bar.open) <= 0):
        return None
    return edge, anchor


def budget(five, side):
    """Nearest-rank p75 of 28 overlapping 900s adverse moves."""
    if not contiguous(five, 300000, 30):
        return None
    rows = five[-30:]
    moves = [max(side*(rows[i].open-(b.low if side == 1 else b.high))
                 for b in rows[i:i+3]) for i in range(28)]
    return sorted(moves)[20]


def nearby_level(m, side, quote, tick, anchor, reach):
    """Unbroken, two-sided M1 pivot. Never synthesize a price from RR."""
    if reach is None or not contiguous(m,60000,15):
        return None
    tail = m[-15:]
    levels = []
    for j in range(2,13):
        price = tail[j].low if side==1 else tail[j].high
        distance = side*(quote-price)
        if not (side*(price-anchor)>0 and 4.999999 <= distance/tick <= 12.000001
                and distance+tick <= reach):
            continue
        if all(side*((b.low if side==1 else b.high)-price)>0
               for i,b in enumerate(tail) if i>=j-2 and i!=j):
            levels.append((distance,price))
    return min(levels)[1] if levels else None


def detect(sc, base, consumed, now, m, f, fifteen, spec, ctx):
    import mexc_entry_v1683 as legacy
    from mexc_direction import signal_event_key
    tick = float(base['tick'])
    if not m or not f or not 0 <= now-m[-1].ts-60000 < 60000 or not contiguous(m, 60000, 3) or not contiguous(f, 300000, 30):
        return []
    if not all(isfinite(v) and v > 0 for v in (tick, base['bid'], base['ask'])) or base['bid'] > base['ask']:
        return []
    out = []
    for side in (1, -1):
        quote = base['ask' if side == 1 else 'bid']
        for bars, step in ((f,300000), (fifteen,900000)):
            hit = pattern(bars, step, side, tick, now)
            if not hit:
                continue
            level, anchor = hit
            bar = bars[-1]
            known = bar.ts + step
            event = signal_event_key(base['symbol'], side, known)
            a = scale(f)
            if (known > base['quote_ts'] or event in consumed or side*(quote-level) <= 0
                    or abs(quote-bar.close) > .65*a or not a
                    or any(side*(b.close-level) <= 0 or side*((b.low if side==1 else b.high)-anchor)<=0
                           for b in m if b.ts >= known)):
                continue
            distance = side*(quote-level)
            stopped = (side*(m[-1].close-m[-1].open) > 0 and side*(f[-1].close-f[-1].open) > 0
                       and side*(m[-1].close-m[-2].close) > 0)
            limit = stopped and 4.999999 <= distance/tick <= 12.000001 and distance+tick <= budget(f,side)
            passive_level = level if limit else nearby_level(m,side,quote,tick,anchor,budget(f,side)) if stopped else None
            trigger = dict(side=side, level=level, anchor=anchor, atr=a, ref=bar.close,
                           known=known, bar_ts=bar.ts, tf='M5' if step==300000 else 'M15')
            g = dict(atr=max(tick,scale(fifteen)),state=ctx['state'])
            for passive in (False,True):
                if passive and passive_level is None:
                    continue
                if not passive and (ctx.get('st_side') != side or ctx.get('st_state') not in ('TREND','TRANSITION')):
                    continue
                trigger = dict(trigger, level=passive_level if passive else level, break_level=level)
                c, _ = legacy._geometry(sc,base,spec,g,trigger,[],[],legacy.STRUCTURE,quote,passive,True)
                if c is None:
                    continue
                ident = f"{base['symbol']}:{side}:{MODEL}:{known}:{c['order_type']}"
                if ident in consumed:
                    continue
                c.update(setup='LOCAL_M5_BOS', family='EARLY_STRUCTURE_SHIFT', signal_id=ident,
                         setup_ua='Пробій і ретест '+trigger['tf'], v1684_deferred_target=True,
                         target_kind='SMC_PLACEHOLDER', trail_atr_m5=a, atlas_wave=trigger,
                         limit_ttl_min=15)
                out.append(c)
            break
    return out


def run_primary(update, ordinary, sc, book, state, *args, **kwargs):
    import mexc_profit_v168 as engine
    use = (ENABLED and ordinary and engine._primary_budget_enabled()
           and engine.cat_a.guards_enabled() and engine.dna.enabled()
           and (state.get('health') or {}).get('source') == 'GITHUB_ACTIONS')
    with primary(book, use):
        return update(sc, book, state, *args, **kwargs)
