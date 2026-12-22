"""Detached observer of ALFA's existing public MEXC REST fetch results (OFF).
No networking, I/O, hooks, scheduling, mutable module state, or order logic.
Return bounded JSON bytes to the caller; never persist them here.
"""
from decimal import Decimal
import json
import math
import re

SYMBOLS = frozenset(('APT_USDT', 'LINK_USDT', 'LTC_USDT', 'NEAR_USDT',
                     'ORDI_USDT', 'SOL_USDT', 'SUI_USDT'))
BASE = 'https://api.mexc.com/api/v1/contract/'
MAX_PACKET = 32768
MAX_AGE_MS = 30000
MAX_INT = 2**53 - 1
NUMBER = re.compile(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,2})?\Z')


class Rejected(ValueError):
    pass


def must(ok, reason):
    if not ok:
        raise Rejected(reason)


def integer(x, lo=0, hi=MAX_INT):
    must(type(x) is int and lo <= x <= hi, 'INVALID_INTEGER')
    return x


def stamp(x):
    return integer(x, 10**12, 10**13 - 1)


def number(x):
    if type(x) is int:
        must(0 < x <= MAX_INT, 'INVALID_VALUE')
    elif type(x) is float:
        must(math.isfinite(x) and x > 0, 'INVALID_VALUE')
    else:
        must(type(x) is str and 0 < len(x) <= 40, 'INVALID_VALUE')
    v = str(x)
    must(len(v) <= 40 and NUMBER.fullmatch(v) is not None, 'INVALID_NUMBER')
    n = Decimal(v)
    must(0 < n <= Decimal('1e30') and n >= Decimal('1e-30'), 'NUMBER_RANGE')
    return v  # canonical public projection; no precision beyond the scanner's parsed JSON


def body(env, sym, endpoint, now):
    must(type(env) is tuple and len(env) == 3, 'MISSING_INPUT')
    url, received, packet = env
    must(type(url) is str and url == BASE + endpoint + '/' + sym +
         ('?limit=10' if endpoint == 'depth' else '?limit=100'), 'WRONG_ROUTE')
    received = stamp(received)
    must(0 <= now - received <= MAX_AGE_MS, 'STALE_OR_FUTURE_RECEIPT')
    must(type(packet) is dict and packet.get('success') is True
         and type(packet.get('code')) is int and packet['code'] == 0
         and 'data' in packet, 'PROVIDER_OR_SCHEMA_ERROR')
    if 'symbol' in packet:
        must(packet['symbol'] == sym, 'SYMBOL_MISMATCH')
    return packet['data'], received


def depth(env, sym, now, previous):
    d, rx = body(env, sym, 'depth', now)
    must(type(d) is dict, 'INVALID_DEPTH')
    if 'symbol' in d:
        must(d['symbol'] == sym, 'SYMBOL_MISMATCH')
    ts = stamp(d.get('timestamp'))
    must(0 <= rx - ts <= MAX_AGE_MS, 'DEPTH_CLOCK')
    ver = None if 'version' not in d else integer(d['version'])
    out = {}
    for side in ('asks', 'bids'):
        ar = d.get(side)
        must(type(ar) is list and 0 < len(ar) <= 10, 'LEVEL_COUNT')
        levels = []
        last = None
        for x in ar:
            must(type(x) is list and len(x) in (2, 3), 'DEPTH_SCHEMA')
            p, q = number(x[0]), number(x[1])
            n = Decimal(p)
            must(last is None or (n > last if side == 'asks' else n < last), 'BOOK_ORDER')
            last = n
            levels.append([p, q, integer(x[2], 1) if len(x) == 3 else None])
        out[side] = levels
    must(Decimal(out['bids'][0][0]) < Decimal(out['asks'][0][0]), 'CROSSED_BOOK')
    seq = 'NO_COMPARABLE_PREVIOUS'
    if (type(previous) is tuple and len(previous) == 3 and previous[0] == sym
            and type(previous[1]) is int and 0 <= previous[1] <= MAX_INT
            and type(previous[2]) is int and 10**12 <= previous[2] <= ts and ver is not None):
        diff = ver - previous[1]
        seq = ('VERSION_REGRESSION' if diff < 0 else 'SAME_VERSION' if diff == 0 else
               'NEXT_VERSION_SNAPSHOT_ONLY' if diff == 1 else 'INTERMEDIATE_VERSIONS_UNOBSERVED')
    return dict(status='SNAPSHOT_ONLY', exchange_ms=ts, receive_ms=rx, version=ver,
                sequence_relation=seq, deltas_observed=False, **out)


def tape(env, sym, now):
    d, rx = body(env, sym, 'deals', now)
    must(type(d) is list and len(d) <= 100, 'DEAL_COUNT')
    out = []
    for i, x in enumerate(d):
        must(type(x) is dict, 'DEAL_SCHEMA')
        if 'symbol' in x:
            must(x['symbol'] == sym, 'SYMBOL_MISMATCH')
        ts = stamp(x.get('t'))
        must(ts <= rx, 'FUTURE_DEAL_CLOCK')
        m = integer(x['M'], 1, 2) if 'M' in x else None
        o = x.get('O')
        must('O' not in x or (type(o) is int and o in (1, 2, 3)), 'INVALID_OPEN_CLOSE_FLAG')
        side = x.get('T')
        must(type(side) is int and side in (1, 2), 'INVALID_TRADE_SIDE')
        out.append([i, ts, number(x.get('p')), number(x.get('v')), side,
                    m, o, 'FRESH_AT_RECEIPT' if rx - ts <= MAX_AGE_MS else 'HISTORICAL'])
    return dict(status='RECENT_TRADES_WINDOW' if out else 'EMPTY_RETURNED_WINDOW',
                receive_ms=rx, earliest_exchange_ms=min((r[1] for r in out), default=None),
                latest_exchange_ms=max((r[1] for r in out), default=None), rows=out,
                complete_tape=None, cross_window_dedup='UNPROVEN_NO_NATIVE_ID')


def capture_pair(*, enabled=False, symbol=None, now_ms=None,
                 depth_result=None, deals_result=None, previous_depth=None):
    """Inputs: (exact already-requested official URL, receipt milliseconds, parsed response).
    previous_depth is optional (same symbol, previously observed version, exchange_ms).
    The caller owns provenance; URL strings/metadata here are validation, not attestation.
    No real credentials, trading states or position identifiers are accepted.
    """
    if enabled is not True:
        return None
    must(type(symbol) is str and symbol in SYMBOLS, 'INVALID_SYMBOL')
    stamp(now_ms)
    result = dict(schema='ALFA_MEXC_REST_BOUNDED_OBSERVER_1', symbol=symbol,
                  venue='MEXC_FUTURES', observed_ms=now_ms, observation='REST_SNAPSHOT_WINDOWS_ONLY',
                  usable_as_live_chart=False, full_footprint=False, transport_attested=False,
                  depth_columns=['price', 'displayed_contracts', 'order_count_or_null'],
                  tape_columns=['response_index', 'exchange_ms', 'price', 'contracts',
                                'side_T', 'self_trade_M', 'open_O', 'age_class'])
    for name, fn, args in [('depth', depth, (depth_result, symbol, now_ms, previous_depth)),
                           ('tape', tape, (deals_result, symbol, now_ms))]:
        try:
            result[name] = fn(*args)
        except Rejected as exc:
            result[name] = dict(status='UNKNOWN', reason=str(exc))
    t, b = result['tape'], result['depth']
    ts, last = b.get('exchange_ms'), t.get('latest_exchange_ms')
    result['latest_print_minus_book_ms'] = last - ts if ts is not None and last is not None else None
    result['tape_receive_minus_depth_receive_ms'] = (t['receive_ms'] - b['receive_ms']
        if 'receive_ms' in t and 'receive_ms' in b else None)
    encoded = json.dumps(result, separators=(',', ':'), ensure_ascii=True, allow_nan=False).encode('ascii')
    must(len(encoded) <= MAX_PACKET, 'PACKET_LIMIT')
    return encoded
