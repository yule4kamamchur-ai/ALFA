"""Isolated prospective observer for rejected MARKET candidates (OFF by default).

Does NOT open positions, alter PAPER decisions, feed V171 admission,
activate Shadow, or issue any network requests. Hard OFF even if a runtime
environment variable is set. Explicit force_enable is offline fixture only.
Barrier observations are gross price-path proxies: no confirmed execution,
net costs, gap handling or profitability. Not approved for activation.
"""
from __future__ import annotations

import math

KEY = 'alfa_market_v171_research'
POLICY_VERSION = 'ALFA_MARKET_V171_PROSPECTIVE_V1'
MAX_OPEN = 128
MAX_CLOSED = 500
MAX_BUCKETS = 64


def enabled() -> bool:
    return False  # hard OFF; no environment can arm this module


def _store(book: dict) -> dict:
    return book.setdefault(KEY, {
        'version': POLICY_VERSION,
        'seen_keys': {},
        'open': {},
        'closed': [],
        'buckets': {},
    })


def _event_id(c: dict) -> str | None:
    sym = c.get('symbol')
    side = c.get('side')
    route = c.get('v167_route') or c.get('route')
    ev = c.get('signal_event_key')
    if not sym or side not in (-1, 1) or not route or not ev:
        return None
    return f'{sym}|{side}|{route}|{ev}'


def _bucket_key(rec: dict) -> str:
    s_lbl = 'LONG' if rec['side'] == 1 else 'SHORT'
    return f"{rec['policy_version']}|{rec['symbol']}|{rec['route']}|MARKET|{s_lbl}|{rec['regime']}"


def observe_rejected_market(book: dict, c: dict, now_ms: int, *, reason: str, regime: str = 'UNKNOWN', force_enable: bool = False) -> bool:
    """Register a rejected MARKET candidate for prospective bar-by-bar tracking.

    Returns True only when a new unique event was registered.
    No-op returning False when disabled (default).
    """
    if force_enable is not True: # explicit offline fixture; never used in PAPER
        return False
    if not isinstance(book, dict) or not isinstance(c, dict):
        return False
    if c.get('order_type') != 'MARKET':
        return False
    ev_id = _event_id(c)
    if ev_id is None:
        return False
    try:
        entry = float(c['entry'])
        stop = float(c['stop'])
        tp = float(c['tp'])
        side = int(c['side'])
        risk = side * (entry - stop)
        if not all(math.isfinite(x) and x > 0 for x in (entry, stop, tp, risk)):
            return False
    except (KeyError, TypeError, ValueError):
        return False

    st = _store(book)
    if ev_id in st['seen_keys'] or ev_id in st['open']:
        return False
    if len(st['open']) >= MAX_OPEN:
        return False

    rec = {
        'id': ev_id,
        'policy_version': POLICY_VERSION,
        'symbol': str(c['symbol']),
        'route': str(c.get('v167_route') or c.get('route')),
        'order_type': 'MARKET',
        'side': side,
        'regime': str(regime or 'UNKNOWN'),
        'reason': str(reason or 'UNKNOWN'),
        'placed_ts': int(now_ms),
        'entry': entry,
        'stop': stop,
        'tp': tp,
        'risk': risk,
        'mfe_r': 0.0,
        'mae_r': 0.0,
        'bars_seen': 0,
    }
    st['open'][ev_id] = rec
    st['seen_keys'][ev_id] = int(now_ms)
    # Keep seen_keys bounded
    if len(st['seen_keys']) > MAX_CLOSED * 2:
        oldest = sorted(st['seen_keys'].items(), key=lambda kv: kv[1])[:len(st['seen_keys']) - MAX_CLOSED]
        for k, _ in oldest:
            st['seen_keys'].pop(k, None)
    return True


def resolve_closed_bar(book: dict, symbol: str, bar_ts: int, high: float, low: float, close: float, *, force_enable: bool = False) -> int:
    """Advance prospective MARKET observations using strictly subsequent closed bars.

    Enforces zero look-ahead bias: bars with bar_ts <= placed_ts are ignored.
    Conservative same-bar ordering: STOP wins if both SL and TP are touched.
    """
    if force_enable is not True: # explicit offline fixture; never used in PAPER
        return 0
    if not isinstance(book, dict) or KEY not in book:
        return 0
    st = book[KEY]
    closed_now = 0
    for ev_id in list(st['open'].keys()):
        rec = st['open'][ev_id]
        if rec['symbol'] != symbol or int(bar_ts) <= rec['placed_ts']:
            continue
        s = rec['side']
        e, sl, tp, risk = rec['entry'], rec['stop'], rec['tp'], rec['risk']
        fav = s * ((high if s == 1 else low) - e) / risk
        adv = -s * ((low if s == 1 else high) - e) / risk
        rec['mfe_r'] = max(rec['mfe_r'], fav)
        rec['mae_r'] = max(rec['mae_r'], adv)
        rec['bars_seen'] += 1

        sl_hit = (low <= sl) if s == 1 else (high >= sl)
        tp_hit = (high >= tp) if s == 1 else (low <= tp)
        outcome = None
        realized_r = 0.0
        if sl_hit:
            outcome = 'SL'
            realized_r = -1.0
        elif tp_hit:
            outcome = 'TP'
            realized_r = s * (tp - e) / risk
        if outcome is None:
            continue

        rec['proxy_outcome'] = outcome
        rec['gross_barrier_proxy_r'] = round(realized_r, 4)
        rec['net_r'] = None
        rec['execution_status'] = 'UNVERIFIED'
        rec['evidence_kind'] = 'OFFLINE_GROSS_PRICE_PATH_PROXY'
        rec['closed_ts'] = int(bar_ts)
        del st['open'][ev_id]
        st['closed'].append(rec)
        if len(st['closed']) > MAX_CLOSED:
            del st['closed'][:-MAX_CLOSED]

        bk = _bucket_key(rec)
        buckets = st['buckets']
        if bk in buckets or len(buckets) < MAX_BUCKETS:
            b = buckets.setdefault(bk, {'n': 0, 'tp': 0, 'sl': 0, 'sum_gross_barrier_proxy_r': 0.0})
            b['n'] += 1
            b['tp'] += int(outcome == 'TP')
            b['sl'] += int(outcome == 'SL')
            b['sum_gross_barrier_proxy_r'] = round(b['sum_gross_barrier_proxy_r'] + realized_r, 4)
        closed_now += 1
    return closed_now


def summary(book: dict) -> dict:
    if not isinstance(book, dict) or KEY not in book:
        return {'version': POLICY_VERSION, 'enabled': False, 'open': 0, 'closed': 0, 'buckets': {}, 'evidence_kind': 'OFFLINE_GROSS_PRICE_PATH_PROXY', 'activation': 'NOT_APPROVED'}
    st = book[KEY]
    return {
        'version': st['version'],
        'enabled': False,
        'evidence_kind': 'OFFLINE_GROSS_PRICE_PATH_PROXY',
        'activation': 'NOT_APPROVED',
        'open': len(st['open']),
        'closed': len(st['closed']),
        'buckets': dict(st['buckets']),
    }
