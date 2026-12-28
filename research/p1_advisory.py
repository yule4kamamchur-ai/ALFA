"""Read-only PAPER display after native decisions. Never returns an order."""
import json
from hashlib import sha256

from research.p1_clock import advance_clock, MINUTE
from research.p1_thesis import thesis, _closed, M5, M15

PROFILE = 'V168_PROFIT_5_7'
IDENTITY = ('symbol', 'signal_id', 'opened_ts')
# This is display-only bounded vocabulary, never a raw exception or source row.
DETAIL_REASONS = frozenset((
    'PRIOR_RECEIPT_INVALID','ORIGIN_IDENTITY_CHANGED','SOURCE_IDENTITY_MISMATCH',
    'SOURCE_NOT_OPEN','SOURCE_TICK_UNKNOWN','SOURCE_ANALYSIS_STALE','SOURCE_DATA_GAP',
    'SOURCE_LIFECYCLE_QUALITY','SOURCE_GEOMETRY_MISMATCH','SOURCE_CURSOR_STALE',
    'SOURCE_OPENED_FUTURE','CROSS_FRAME_OHLC_CONFLICT','SOURCE_BAR_REVISION','INPUT_INVALID',
    'INVALID_POSITION','BAR_REVISION','CLOCK_REWIND','INVALID_CHECKPOINT','NO_CLOSED_M1',
    'INVALID_BAR_TIME','INVALID_RECEIPT_TIME','BAR_IDENTITY','INVALID_OHLC','MISSING_START',
    'STALE_END','GAP','INVALID_RISK','NUMERIC_ERROR','INVALID_OR_MISSING_INPUT',
    'BAD_SWEEP','BAD_ZONE','MISSING_ORIGIN_ZONE','ORIGIN_NOT_KNOWN','INVALID_ORIGIN_GEOMETRY',
    'BAR_CLOCK','BAR_RECEIPT','WRONG_SYMBOL','DUPLICATE_OR_MISALIGNED','BAD_OHLC',
    'GAP_OR_STALE','BAD_CLOCK','BAD_POSITION','BAD_CURSOR','BAD_BREAK','BAD_RETEST',
    'AWAIT_FULL_POST_FILL_M15','CONFLICTING_CLOSE','INCOMPLETE_RECORD',
    'M15_BREAK_THEN_FAILED_M5_RECLAIM','M15_BREAK_UNCONFIRMED','M5_BELOW_SIGNED_ORIGIN',
    'ORIGIN_RECLAIMED','ORIGIN_INTACT','ORIGIN_HELD',
))


def _detail(out, reason):
    out['detail_reason'] = reason if type(reason) is str and reason in DETAIL_REASONS else 'INPUT_INVALID'


def _confirmed_closes(x, old, now, out):
    # Independently confirm the most recent fully closed native M5/M15 bars
    # against the corresponding M1 prefix. An absent/conflicting frame has no
    # timestamp here. Failure in this supplemental display must not affect the
    # original advisory's decision.
    for key, step, field in (('candles_5m', M5, 'last_m5_close_ms'),
                             ('candles_15m', M15, 'last_m15_close_ms')):
        try:
            end=now//step*step
            start=end-step
            bar=_closed(x[key],step,start,end,x['symbol'],now)[start]
            minute=_closed(x['chart_candles_1m'],MINUTE,start,end,x['symbol'],now)
            part=[minute[t] for t in range(start,end,MINUTE)]
            if (bar['o']!=part[0]['o'] or bar['c']!=part[-1]['c']
                    or bar['h']!=max(b['h'] for b in part) or bar['l']!=min(b['l'] for b in part)):
                continue
            # Where a preceding snapshot overlaps, do not claim a revised
            # closed bar or any of its revised minute constituents as confirmed.
            revisions=False
            for old_key,old_step,current in ((key,step,{start:bar}),
                                               ('chart_candles_1m',MINUTE,minute)):
                for b in old.get(old_key,[]):
                    t=b['t']*1000
                    if t in current and t+old_step<=old['asof'] and any(b[k]!=current[t][k] for k in 'ohlc'):
                        revisions=True
            if not revisions:out[field]=end
        except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError,IndexError):
            continue


def _fingerprint(p):
    fields = IDENTITY + ('side','entry','initial_stop','tick','placed_ts','v167_route',
                         'v1686_zone','v171_entry','order_type','signal_event_key')
    return sha256(json.dumps([p.get(k) for k in fields], sort_keys=True,
                             allow_nan=False).encode()).hexdigest()


def _matching(rows, p):
    return [x for x in rows if all(x.get(k) == p[k] for k in IDENTITY)]


def _recent_ok(x, old, start, now, out):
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
                _detail(out,'CROSS_FRAME_OHLC_CONFLICT')
                return False
        for b in old.get(key, []):
            t = b['t']*1000
            if t in bars and t+step <= old['asof'] and any(b[k] != bars[t][k] for k in 'ohlc'):
                _detail(out,'SOURCE_BAR_REVISION')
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
            _detail(out,'PRIOR_RECEIPT_INVALID')
            return
        prev = rows[0]
        out['anchor'] = prev['anchor']
        if sig != prev['anchor']:
            _detail(out,'ORIGIN_IDENTITY_CHANGED')
            return
        for k in ('structure','clock'):
            if k in prev:
                out[k] = prev[k]
        matches = _matching(previous['instruments'],p)
        if len(matches)==1:
            old = dict(matches[0],asof=previous['updated_ts'])
    items = [x for x in state['instruments'] if x.get('symbol')==p['symbol']]
    if len(items)!=1 or not _matching(items,p):
        _detail(out,'SOURCE_IDENTITY_MISMATCH')
        return
    x = items[0]
    # Preserve the original short-circuit order exactly; only explain the
    # first predicate that rejected this already existing display assessment.
    if x.get('phase')!='OPEN':
        _detail(out,'SOURCE_NOT_OPEN');return
    if x.get('trend_tick_valid') is not True:
        _detail(out,'SOURCE_TICK_UNKNOWN');return
    if x.get('analysis_fresh') is not True:
        _detail(out,'SOURCE_ANALYSIS_STALE');return
    if x.get('data_gap') or p.get('data_gap'):
        _detail(out,'SOURCE_DATA_GAP');return
    if p.get('quality') not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR','AMBIGUOUS_LIMIT_FILL') or x.get('lifecycle_quality')=='DATA_GAP':
        _detail(out,'SOURCE_LIFECYCLE_QUALITY');return
    if any(p[k]!=x[k] for k in ('tick','side','entry','initial_stop')):
        _detail(out,'SOURCE_GEOMETRY_MISMATCH');return
    if p['processed_until_ts'] < now//MINUTE*MINUTE:
        _detail(out,'SOURCE_CURSOR_STALE');return
    if p['opened_ts']>now:
        _detail(out,'SOURCE_OPENED_FUTURE');return
    result = advance_clock(p,x['chart_candles_1m'],now,out.get('clock'))
    if result['status']=='OBSERVED' or result['reason']=='BAR_REVISION':
        out['clock'] = result
    out['clock_status'] = result['status']
    # These are actual observed close boundaries, not a prediction that future
    # structural data will be available. For the first full M15 publish only
    # the mathematically required close time of a confirmed open identity.
    opened=p.get('opened_ts')
    if type(opened) is int and 0<opened<=now:
        out['first_full_post_fill_m15_ms']=((opened+M15-1)//M15+1)*M15
    if result['status']=='OBSERVED':
        last=result.get('last_close_ms')
        if type(last) is int and 0<last<=now and last%MINUTE==0:
            out['last_m1_close_ms']=last
    _confirmed_closes(x,old,now,out)
    # A late attachment may assess complete recent structure only.
    if result['status']!='OBSERVED':
        if result['reason']!='MISSING_START' or now-p['opened_ts'] <= 100*MINUTE:
            _detail(out,result['reason'])
            return
    check = thesis(p,x['candles_5m'],x['candles_15m'],now,
                   checkpoint=out.get('structure'),recent=True)
    kind, ev = check['state'], check['evidence']
    if kind=='DATA_UNKNOWN':
        _detail(out,check['reason'])
        return
    if not _recent_ok(x,old,ev['from_ms'],now,out):
        return
    _detail(out,check['reason'])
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
                       clock_status='DATA_UNKNOWN', detail_reason='INPUT_INVALID', **{k:p.get(k) for k in IDENTITY})
            try:
                _assess(p,state,previous,row)
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError) as exc:
                # Only the fixed source vocabulary may leave the native
                # diagnostic; unknown exceptions cannot leak raw details.
                _detail(row,str(exc) if type(exc) is ValueError else 'INPUT_INVALID')
                row.update(status='UNKNOWN',reason='DATA_UNKNOWN')
            payload['positions'].append(row)
    return payload
