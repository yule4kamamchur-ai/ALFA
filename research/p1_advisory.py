"""Read-only PAPER display after native decisions. Never returns an order."""
import json
from hashlib import sha256

from research.p1_clock import advance_clock, MINUTE
from research.p1_thesis import thesis, _closed, M5, M15

PROFILE = 'V168_PROFIT_5_7'
IDENTITY = ('symbol', 'signal_id', 'opened_ts')


def _fingerprint(p):
    fields = IDENTITY + ('side','entry','initial_stop','tick','placed_ts','v167_route',
                         'v1686_zone','v171_entry','order_type','signal_event_key')
    return sha256(json.dumps([p.get(k) for k in fields], sort_keys=True,
                             allow_nan=False).encode()).hexdigest()


def _matching(rows, p):
    return [x for x in rows if all(x.get(k) == p[k] for k in IDENTITY)]


def _recent_ok(x, old, start, now):
    minute = _closed(x['chart_candles_1m'], MINUTE, start, now//MINUTE*MINUTE,
                     x['symbol'], now)
    for key, step in (('chart_candles_1m', MINUTE), ('candles_5m', M5), ('candles_15m', M15)):
        bars = _closed(x[key], step, start, now//step*step, x['symbol'], now)
        # The failed retest depends on the wick. Matching closes alone
        # cannot establish that the market touched the original level.
        for t,b in bars.items():
            part = [minute[u] for u in range(t,t+step,MINUTE)]
            if (b['o'] != part[0]['o'] or b['c'] != part[-1]['c']
                    or b['h'] != max(v['h'] for v in part)
                    or b['l'] != min(v['l'] for v in part)):
                return False
        for b in old.get(key, []):
            t = b['t']*1000
            if t in bars and t+step <= old['asof'] and any(b[k] != bars[t][k] for k in 'ohlc'):
                return False
    return True


def _assess(p, state, previous, out):
    now = state['updated_ts']
    sig = _fingerprint(p)
    out['anchor'] = sig
    prior = (previous or {}).get('p1_advisory') or {}
    rows = _matching(prior.get('positions', []), p)
    old = {}
    if rows:
        if (len(rows) != 1 or prior.get('version') != 1 or
                not rows[0].get('asof_ms') == prior.get('asof_ms') == previous['updated_ts'] < now):
            return
        prev = rows[0]
        out['anchor'] = prev['anchor']
        if sig != prev['anchor']:
            return
        for k in ('structure','clock'):
            if k in prev:
                out[k] = prev[k]
        matches = _matching(previous['instruments'],p)
        if len(matches)==1:
            old = dict(matches[0],asof=previous['updated_ts'])
    items = [x for x in state['instruments'] if x.get('symbol')==p['symbol']]
    if len(items)!=1 or not _matching(items,p):
        return
    x = items[0]
    if (x.get('phase')!='OPEN' or x.get('trend_tick_valid') is not True
            or x.get('analysis_fresh') is not True or x.get('data_gap') or p.get('data_gap')
            or p.get('quality') not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR','AMBIGUOUS_LIMIT_FILL')
            or x.get('lifecycle_quality')=='DATA_GAP'
            or any(p[k]!=x[k] for k in ('tick','side','entry','initial_stop'))
            or p['processed_until_ts'] < now//MINUTE*MINUTE or p['opened_ts']>now):
        return
    result = advance_clock(p,x['chart_candles_1m'],now,out.get('clock'))
    if result['status']=='OBSERVED' or result['reason']=='BAR_REVISION':
        out['clock'] = result
    out['clock_status'] = result['status']
    # A late attachment may assess complete recent structure only.
    if result['status']!='OBSERVED':
        if result['reason']!='MISSING_START' or now-p['opened_ts'] <= 100*MINUTE:
            return
    check = thesis(p,x['candles_5m'],x['candles_15m'],now,
                   checkpoint=out.get('structure'),recent=True)
    kind, ev = check['state'], check['evidence']
    if kind=='DATA_UNKNOWN' or not _recent_ok(x,old,ev['from_ms'],now):
        return
    out['structure'] = {key:ev[key] for key in
                        ('origin','m5_known_ms','break_ms','failed_reclaim_ms')}
    if kind=='INVALIDATED':
        out.update(status='EXIT_RECOMMENDED',reason='CONFIRMED_BREAK')
    elif kind in ('WEAKENING','AT_RISK'):
        out.update(status='WATCH',reason='STALLED' if result['review'] else kind)
    elif kind=='NORMAL_PULLBACK':
        out.update(status='PULLBACK',reason=kind)
    elif kind=='HEALTHY':
        out.update(status='CURRENT',reason='ORIGIN_HELD')


def build(state, previous):
    now = state['updated_ts']
    payload = dict(version=1,asof_ms=now,positions=[])
    if (state.get('main_profile')!=PROFILE or state.get('main_status')!='OK'
            or state.get('main_summary',{}).get('mode')!='PAPER_SEPARATE_ACCOUNT'
            or state.get('health',{}).get('status') not in ('OK','DEGRADED')):
        return payload
    for slot in ('cm_slot','oil_slot','metal_slot'):
        for p in (state.get(slot) or {}).get('active_positions',[]):
            if p.get('phase')!='OPEN':
                continue
            row = dict(asof_ms=now,status='UNKNOWN',reason='DATA_UNKNOWN',
                       clock_status='DATA_UNKNOWN', **{k:p.get(k) for k in IDENTITY})
            try:
                _assess(p,state,previous,row)
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
                row.update(status='UNKNOWN',reason='DATA_UNKNOWN')
            payload['positions'].append(row)
    return payload
