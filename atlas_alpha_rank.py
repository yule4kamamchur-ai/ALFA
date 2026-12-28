"""PAPER Phase 2 ranking with optional veto-only screening. No order creation."""
import math
import os


# One-change release flag. Environment can veto, never authorize.
ALFA_PAPER_ALPHA_RANKING = True


def enabled():
    return (ALFA_PAPER_ALPHA_RANKING is True
            and os.getenv('ALFA_PAPER_ALPHA_RANKING', 'ON') == 'ON')


# Heuristic points, not a fitted expectation of realized R. Net RR uses funded
# net TP and loss inclusive of modeled costs. Funding adds a small preference
# for carry, never a second deduction from ledger P&L.
WEIGHTS = dict(net_rr=10., tp_buffer=2., relative=1., funding=.5, room=1.)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    if type(value) in (float, int) and -1e100 < value < 1e100:
        return float(value)
    return None


def _clip(x):
    return min(1., max(-1., x))


def _room(c, side):
    entry, stop = _number(c.get('entry')), _number(c.get('stop'))
    if not side or not entry or not stop or side * (entry - stop) <= 0:
        return None
    levels = c.get('v1684_barrier_levels')
    levels = list(levels) if isinstance(levels, (tuple, list)) else []
    proof = _mapping(c.get('primary_alt_horizon_proof'))
    source = _mapping(proof.get('source'))
    if source.get('source_type') == 'OPPOSING_ZONE':
        zone = _mapping(source.get('zone'))
        if zone.get('side') == -side:
            levels.append(zone.get('low' if side == 1 else 'high'))
    elif source.get('step') == 14400000:
        levels.append(source.get('native_level'))
    distances = [side * (p - entry) for p in map(_number, levels)
                 if p and p > 0 and side * (p - entry) > 0]
    return _number(min(distances) / abs(entry - stop)) if distances else None


def _score(c, row, index):
    z = _mapping(c.get('sizing'))
    tp = _number(z.get('v168_net_tp_usd'))
    risk = _number(z.get('portfolio_reserved_risk_usd'))
    rr = _number(tp / risk) if tp and risk and risk > 0 else None
    side = _number(c.get('side'))
    side = side if side in (-1, 1) else 0
    rel = _mapping(row.get('relative_strength'))
    strength = _number(rel.get('relative_atr')) if rel.get('available') is True else None
    rate = _number(row.get('funding_rate')) if 'funding_rate' in row else _number(c.get('funding_rate'))
    room = _room(c, side)
    # Saturate at +20 USDT, +/- 1 ATR, +/- 1 bp funding, 4R headroom.
    # Upstream also encodes unknown funding as zero. Both are neutral.
    factors = dict(net_rr=rr or 0., tp_buffer=_clip(max(0., (tp or 0.) - 10.) / 10.),
                   relative=_clip(side * (strength or 0.)),
                   funding=_clip(-side * (rate or 0.) * 10000.),
                   room=_clip((room or 0.) / 4.))
    points = {key: round(weight * factors[key], 8) for key, weight in WEIGHTS.items()}
    return dict(symbol=c.get('symbol'), side=side, order_type=c.get('order_type'),
                entry=c.get('entry'), route=c.get('v167_route'), baseline_rank=index,
                net_rr=rr, net_tp=tp, room_r=room, points=points,
                rank_score=round(math.fsum(points.values()), 8))


def order(baseline, instruments, report):
    """Preserve exact candidate objects and existing sort as the tie-break."""
    rows = {r['symbol']: r for r in instruments if isinstance(r, dict)
            and isinstance(r.get('symbol'), str)}
    scored = [(_score(c, rows.get(c.get('symbol'), {}), i), c)
              for i, c in enumerate(baseline, 1)]
    scored.sort(key=lambda pair: -pair[0]['rank_score'])
    import atlas_entry_quality as quality
    now = quality.primary_clock()
    if now is not None:
        scored = quality.screen(scored, rows, report, now)
    report.update(version=1, weights=dict(WEIGHTS), count=len(scored),
                  top=[item for item, _ in scored[:10]])
    return [c for _, c in scored]
