"""Passive read-only diagnostics for MARKET entry routing and drops.

Does NOT modify any trading decision, order type, sizing, SL/TP, RR,
Category A, Depth freshness, or execution path. Bounded counters only.
"""
from __future__ import annotations

KEY = 'alfa_market_diagnostics'
VERSION = 'ALFA_MARKET_DIAGNOSTICS_PASSIVE_V1'


def _bucket(book):
    st = book.setdefault(KEY, {
        'version': VERSION,
        'raw_market_seen': 0,
        'market_retained': 0,
        'market_substituted_to_limit': 0,
        'market_dropped_total': 0,
        'variant_drop_reasons': {},
        'admission_blocks': {},
        'sides': {'LONG': 0, 'SHORT': 0, 'UNKNOWN': 0},
        'by_route': {},
    })
    return st


def record_variant(book, *, symbol, route, side, raw_order_type, had_limit, had_market, drop_reason):
    """Record how a raw MARKET candidate fared across dna.displaced / market_variant."""
    if raw_order_type != 'MARKET' or not isinstance(book, dict):
        return
    st = _bucket(book)
    st['raw_market_seen'] += 1
    s_lbl = 'LONG' if side == 1 else ('SHORT' if side == -1 else 'UNKNOWN')
    st['sides'][s_lbl] = st['sides'].get(s_lbl, 0) + 1
    rt = str(route or 'UNKNOWN')
    r_row = st['by_route'].setdefault(rt, {'seen': 0, 'retained': 0, 'to_limit': 0, 'dropped': 0})
    r_row['seen'] += 1
    if had_market:
        st['market_retained'] += 1
        r_row['retained'] += 1
    elif had_limit:
        st['market_substituted_to_limit'] += 1
        r_row['to_limit'] += 1
    else:
        st['market_dropped_total'] += 1
        r_row['dropped'] += 1
    if drop_reason and drop_reason != 'OK':
        dr = st['variant_drop_reasons']
        dr[drop_reason] = dr.get(drop_reason, 0) + 1


def record_admission_block(book, *, side, route, reason):
    """Record passive count of a MARKET candidate blocked in DNA/admission gates."""
    if not isinstance(book, dict) or not reason:
        return
    st = _bucket(book)
    ab = st['admission_blocks']
    ab[str(reason)] = ab.get(str(reason), 0) + 1


def summary(book):
    """Return a JSON-safe snapshot of passive MARKET diagnostics."""
    if not isinstance(book, dict) or KEY not in book:
        return {
            'version': VERSION,
            'raw_market_seen': 0,
            'market_retained': 0,
            'market_substituted_to_limit': 0,
            'market_dropped_total': 0,
            'variant_drop_reasons': {},
            'admission_blocks': {},
            'sides': {'LONG': 0, 'SHORT': 0, 'UNKNOWN': 0},
            'by_route': {},
        }
    return book[KEY]
