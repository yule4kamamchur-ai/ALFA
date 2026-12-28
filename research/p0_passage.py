"""P0.2 offline price-path diagnostics, never a forecast, fill or admission.

History: native M15 matching on the available prefix, not source validation.
Disjoint windows *within* each horizon. Cross-horizon and cross-variant
samples overlap. Only paired[] uses the same anchors for all three horizons.
Forward: separate retrospective labels from an externally confirmed fill.
"""
from collections import Counter
import re

import alfa_primary_alt_horizon as native


HORIZONS = (60, 240, 720)
M1, M15 = native.M1, native.M15


def _geometry(row):
    s = row.get('side')
    return (type(s) is int and s in (-1, 1)
            and all(native._num(row.get(k)) and row[k] > 0 for k in ('entry', 'stop', 'tp'))
            and s*(row['tp']-row['entry']) > 0 and s*(row['entry']-row['stop']) > 0)


def _windows(m, minutes, side, atr, risk, gain):
    n = minutes//15
    paths, ties = [], 0
    if not m or not atr:
        return dict(status='FRAME_UNKNOWN', windows=[], counts=None)
    if len(m) < n+16:
        return dict(status='INSUFFICIENT_HISTORY', windows=[], counts=None)
    current, er = m[-1][4]-m[-9][4], native._er(m)
    # Match the baseline range, scaling, ER and trend exactly, including
    # the strict lower anchor bound. Ties count as STOP only in this replica.
    for i in range(len(m)-n-1, 14, -n):
        pre = m[i-14:i+1]
        v = native._atr(pre)
        if not v or not .4 <= v/atr <= 2.5 or abs(er-native._er(pre)) > .25:
            continue
        ref = m[i][4]
        if abs(current) > .5*atr and current*(ref-m[i-8][4]) < 0:
            continue
        end = m[i+n][0]+M15
        outcome, event = 'TIMEOUT', end
        for b in m[i+1:i+n+1]:
            tp = side*(b[2 if side == 1 else 3]-ref)/v >= gain/atr
            sl = -side*(b[3 if side == 1 else 2]-ref)/v >= risk/atr
            if tp or sl:
                ties += int(tp and sl)
                outcome, event = ('STOP' if sl else 'TP'), b[0]+M15
                break
        paths.append([m[i][0]+M15, end, event, outcome])
    tally = Counter(p[-1] for p in paths)
    counts = {k:tally[k] for k in ('TP','STOP','TIMEOUT')}
    return dict(status='OBSERVED' if paths else 'NO_COMPATIBLE_WINDOWS',
                windows=paths, ambiguous=ties, counts=counts,
                fractions={k:v/len(paths) for k,v in counts.items()} if paths else None)


def history(record, m15):
    """Rows [open_ms, open, high, low, close]. Decision-known bars only."""
    cutoff = record.get('signal_known_ts')
    if not (_geometry(record) and native._time(cutoff)):
        raise ValueError('Missing frozen geometry or signal timestamp')
    if 'asof_ts' in record and not (native._time(record['asof_ts']) and cutoff <= record['asof_ts']):
        raise ValueError('Missing frozen geometry or signal timestamp')
    try:
        m = native._frame(m15, M15, cutoff)
    except (KeyError, AttributeError, TypeError, ValueError):
        m = None
    atr = native._atr(m) if m else None
    s = record['side']
    risk = s*(record['entry']-record['stop'])
    gain = s*(record['tp']-record['entry'])
    result = {str(h):_windows(m,h,s,atr,risk,gain) for h in HORIZONS}
    # Native horizons use different sample populations. For paired comparisons,
    # truncate the same eligible longest path at each shorter vertical barrier.
    common = [dict(start_ms=start, outcomes={str(h):outcome if event <= start+h*M1
                  else 'TIMEOUT' for h in HORIZONS})
              for start, _, event, outcome in result['720']['windows']]
    return dict(result, paired=common, bars=len(m or []), cutoff_ms=cutoff,
                target_atr=gain/atr if atr else None, stop_atr=risk/atr if atr else None)


def passage(state):
    """Extract only BASE contexts. Keep native and ALT origins distinguishable."""
    diag = state.get('main_summary', {}).get('decision_audit', {}).get('base_context_diag', {})
    snapshot = state.get('updated_ts')
    rows = diag.get('records')
    if not isinstance(rows, list) or not native._time(snapshot):
        return dict(status='UNAVAILABLE', unique_events=None, unique_variants=None, events=[])
    instruments = {}
    for asset in state.get('instruments', []):
        sym = asset.get('symbol')
        try:
            candles = [[b['t']*1000, b['o'], b['h'], b['l'], b['c']] for b in asset['candles_15m']]
        except (KeyError, TypeError):
            candles = []
        instruments[sym] = candles if sym not in instruments else []
    groups, seen, conflicting = {}, {}, set()
    excluded = duplicates = 0
    for row in rows:
        if not isinstance(row, dict):
            excluded += 1
            continue
        known, now = row.get('signal_known_ts'), row.get('asof_ts')
        symbol, event = row.get('symbol'), row.get('signal_event_key')
        if not (_geometry(row) and native._time(known) and native._time(now)
                and known <= now <= snapshot and row.get('identity_status') == 'OBSERVED'
                and all(type(row.get(k)) is str and row[k] for k in ('symbol','route','signal_id_sha256'))
                and re.fullmatch(r'[0-9a-f]{64}', row['signal_id_sha256']) is not None
                and event == f"{symbol}:{row['side']}:EVENT:{(known-1)//300000}"
                and row['route'] != 'MEMORY_RETEST' and row.get('order_type') in ('LIMIT','MARKET')
                and row.get('target_origin') in ('NATIVE_BASE','ALTERNATIVE_BASE','NATIVE_DETECTOR')):
            excluded += 1
            continue
        variant = {k:row.get(k) for k in ('signal_id_sha256','side','entry','stop','tp','order_type')}
        key = (event, *variant.values())
        if key in conflicting:
            continue
        if key in seen:
            if seen[key] == row:
                duplicates += 1
            else:
                del seen[key]
                conflicting.add(key)
            continue
        seen[key] = row

    for key, row in seen.items():
        event, symbol, now = key[0], row['symbol'], row['asof_ts']
        variant = {k:row.get(k) for k in ('signal_id_sha256','side','entry','stop','tp','order_type')}
        gross = (row['tp'] - row['entry']) / (row['entry'] - row['stop'])
        variant.update(route=row['route'], origin=row['target_origin'],
                       gross_rr=gross, gross_floor_met=gross >= 2.-1e-10,
                       native_status=row.get('horizon_status'), asof_ms=now,
                       history=history(row, instruments.get(symbol, [])))
        groups.setdefault(event, dict(symbol=symbol, signal_event_key=event, variants=[]))['variants'].append(variant)
    missing_frames = sum(v['history']['240']['status'] == 'FRAME_UNKNOWN'
                         for group in groups.values() for v in group['variants'])
    variants = [v for group in groups.values() for v in group['variants']]
    coverage = {}
    for h in HORIZONS:
        statuses = Counter(v['history'][str(h)]['status'] for v in variants)
        coverage[str(h)] = dict(minimum_m15_bars=h//15+16,
            sufficient_m15_variants=sum(v['history']['bars'] >= h//15+16 for v in variants),
            status_counts=dict(statuses),
            eligible_windows=sum(len(v['history'][str(h)]['windows']) for v in variants),
            paired_windows=sum(len(v['history']['paired']) for v in variants),
            observed_variants=statuses['OBSERVED'])
    return dict(status='OBSERVED' if diag.get('status') == 'OBSERVED' and not diag.get('truncated')
                and not excluded and not missing_frames and not conflicting else 'INCOMPLETE',
                missing_frames=missing_frames, scope='HISTORICAL_BASE_PATHS_ONLY',
                omitted=diag.get('omitted'), unique_events=len(groups), unique_variants=len(seen),
                excluded=excluded, duplicates=duplicates, conflicts=len(conflicting),
                history_coverage=coverage, events=list(groups.values()))


def forward(record, fill_ms, m1, asof_ms):
    """Retrospective fixed barriers, never used in history(). No inferred fills.

    Input rows [open_ms,o,h,l,c] must be from the confirmed symbol and available
    by asof_ms. Label time is the closing boundary, not a simulated trade time.
    A partial boundary candle can prove safety only if neither barrier is touched;
    otherwise its execution ordering is unknown.
    """
    def unknown(status):
        return {str(h):dict(status=status, label_available_ms=None) for h in HORIZONS}

    decision = record.get('asof_ts')
    signal = record.get('signal_known_ts')
    if not (_geometry(record) and all(native._time(t) for t in (signal, decision, fill_ms, asof_ms))
            and signal <= decision <= fill_ms <= asof_ms):
        return unknown('INVALID')
    # A sub-minute fill/horizon is only resolvable if the full enclosing
    # bar cannot touch either barrier. Never place a barrier hit inside that
    # partial segment. If the full partial bar is safe, subsequent complete
    # bars are admissible, while a TIMEOUT waits for the enclosing close.
    first = fill_ms - fill_ms % M1
    terminal = fill_ms + max(HORIZONS)*M1
    end = min(asof_ms, ((terminal+M1-1)//M1)*M1)
    observed = {}
    for bar in m1:
        if not isinstance(bar, (list,tuple)) or not bar or not native._time(bar[0]):
            return unknown('GAP')
        t = bar[0]
        if first <= t and t+M1 <= end:
            if t % M1:
                return unknown('GAP')
            observed[t] = bar if t not in observed else None
    s = record['side']
    labels = unknown('PENDING')
    for h in HORIZONS:
        boundary = fill_ms+h*M1
        for t in range(first, boundary, M1):
            close = t+M1
            if close > end:
                break
            b = observed.get(t)
            if not b or len(b) != 5 or not native._valid_prices(b):
                status = 'GAP'
            else:
                tp = s*(b[2 if s == 1 else 3]-record['tp']) >= 0
                sl = s*(b[3 if s == 1 else 2]-record['stop']) <= 0
                if not (tp or sl):
                    if close >= boundary:
                        labels[str(h)] = dict(status='TIMEOUT', label_available_ms=close)
                    continue
                if t < fill_ms:
                    status = 'PARTIAL_START'
                elif close > boundary:
                    status = 'PARTIAL_END'
                else:
                    status = 'AMBIGUOUS' if tp and sl else 'TP' if tp else 'STOP'
            labels[str(h)] = dict(status=status,
                                  label_available_ms=close if status in ('TP','STOP') else None)
            break
    return labels
