"""P1 snapshot replay. Local files in, diagnostics on stdout. No scanner imports."""
import argparse
import json
from pathlib import Path
from collections import Counter

from research.p1_clock import clock
from research.p1_thesis import thesis
from research.p1_opportunity import review, compare, aggregate


def _key(p):
    return (p['symbol'], p['signal_id'], p['opened_ts'])


def _frozen(row):
    return tuple(row.get(k) for k in ('entry','initial_stop','tick','side','v167_route',
                                      'v171_entry','v1686_zone','order_type','signal_event_key'))


def unreliable(row):
    return (bool(row.get('data_gap')) or row.get('quality') == 'DATA_GAP'
            or row.get('lifecycle_quality') == 'DATA_GAP'
            or row.get('analysis_fresh', True) is not True
            or row.get('trend_tick_valid', True) is not True)


def _update(series, row, now, field, step):
    seen = set()
    for b in row.get(field) or []:
        t = b['t']
        if type(t) is not int:
            raise ValueError('Malformed M1 timestamp')
        if (t+step)*1000 > now or b.get('received_ms', now) > now:
            continue
        if t in seen or b.get('symbol',row['symbol']) != row['symbol']:
            series[t] = None
        seen.add(t)
        if t in series:
            prior = series[t]
            if not prior or any(prior.get(k) != b.get(k) for k in 'ohlc'):
                series[t] = None
        else:
            series[t] = b


def report(snapshots, evidence=()):
    """One capture per as-of. Never reconstruct an earlier decision with later data."""
    if isinstance(snapshots, dict):
        snapshots = [snapshots]
    if not snapshots:
        raise ValueError('Need snapshot data')
    initial, history, first, blocked = {}, {}, {}, set()
    now, observations = 0, []
    for snapshot in snapshots:
        t = snapshot['updated_ts']
        if type(t) is not int or t <= now:
            raise ValueError('Require unique increasing snapshot clocks')
        now = t
        opened = [p for p in snapshot['instruments'] if p.get('phase') == 'OPEN']
        ids = Counter(x['symbol'] for x in opened)
        for row in opened:
            key = _key(row)
            if ids[key[0]] != 1:
                raise ValueError('Duplicate open symbol')
            if type(key[2]) is not int or key[2] > now:
                continue
            p = initial.setdefault(key, row)
            if _frozen(p) != _frozen(row):
                blocked.add(key)
            series = history.setdefault(key, {60:{}, 300:{}, 900:{}})
            for field, step in (('chart_candles_1m',60), ('candles_5m',300), ('candles_15m',900)):
                _update(series[step], row, now, field, step)
            bars = {step:[b for b in group.values() if b is not None]
                    for step, group in series.items()}
            obs = dict(key=list(key), asof_ms=now, revision=snapshot.get('revision'))
            if key in blocked or unreliable(row):
                obs.update(thesis=dict(state='DATA_UNKNOWN',reason='ENTRY_CHANGED' if key in blocked else 'DATA_GAP'),
                           clock=dict(status='DATA_UNKNOWN',review=False))
            else:
                obs.update(thesis=thesis(p,bars[300],bars[900],now),
                           clock=clock(p,bars[60],now))
            obs['review'] = review(obs)
            observations.append(obs)
            if obs['review'] in ('STRUCTURAL_REVIEW','STALLED_REVIEW'):
                first.setdefault(key, obs)

    # Join outcomes only after all observation-time decisions are frozen.
    receipts = {}
    for e in evidence:
        k = _key(e)
        if k in receipts or k not in first or e['decision_ms'] != first[k]['asof_ms']:
            raise ValueError('Duplicate, unmatched or non-first review')
        receipts[k] = e
    episodes = [compare(initial[k],o,receipts.get(k),now) for k,o in first.items()]
    return dict(mode='OFFLINE_SHADOW', asof_ms=now, positions=len(initial),
                observations=observations, episodes=episodes, summary=aggregate(episodes),
                status_counts=dict(Counter(r['status'] for r in episodes)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshots', type=Path)
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    data = json.loads(args.snapshots.read_bytes())
    evidence = json.loads(args.evidence.read_bytes()) if args.evidence else []
    print(json.dumps(report(data, evidence), sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main()
