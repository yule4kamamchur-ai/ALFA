"""Offline NO_SWEEP aggregate parity check from local Git scanner snapshots.

python -B -m research.sweep_audit ab465169692a5915a88cc499c89719daacde8e63 --count 580

Observations are instrument-cycles. No inference about trades or profit.
"""
import argparse
from collections import Counter
import json
from math import isfinite
import subprocess


def prefix(bars, step, size, now):
    closed = [b for b in bars if (b['t'] + step)*1000 <= now][-size:]
    if len(closed) < size or now >= (closed[-1]['t'] + 2*step)*1000:
        raise ValueError("short or stale")
    for i, b in enumerate(closed):
        if (type(b['t']) is not int or b['t'] % step or
                (i and b['t']-closed[i-1]['t'] != step) or
                not all(type(b[k]) in (int, float) and isfinite(b[k]) and b[k] > 0
                        for k in ('o', 'h', 'l', 'c')) or
                not b['l'] <= min(b['o'], b['c']) <= max(b['o'], b['c']) <= b['h']):
            raise ValueError("gap or malformed candle")
    return closed


def no_sweep(x, now):
    m = prefix(x['chart_candles_1m'], 60, 15, now)
    f = prefix(x['candles_5m'], 300, 30, now)
    tick = x['tick']
    if type(tick) not in (int, float) or not isfinite(tick) or tick <= 0:
        raise ValueError('tick')
    up = m[-1]['c'] > m[-1]['o']
    edge, extreme = ('l', min) if up else ('h', max)
    anchor = extreme(m[-6:-1], key=lambda b: b[edge])
    prior = [b for b in f if b['t']+300 <= anchor['t']][-6:]
    if len(prior) != 6:
        raise ValueError('short pre-sweep history')
    level = extreme(b[edge] for b in prior)
    distance = level-anchor[edge] if up else anchor[edge]-level
    return distance < .999*tick


def summarize(snapshots):
    seen, excluded, outcomes, distribution = set(), Counter(), Counter(), Counter()
    matched = mismatched = observed = 0
    first = last = None
    by_pair = Counter()
    for snapshot in snapshots:
        ts = snapshot['updated_ts']
        if ts in seen:
            excluded['duplicate'] += 1
            continue
        seen.add(ts)
        a = (snapshot.get('main_summary') or {}).get('intraday_pilot') or {}
        diag = a.get('diagnostics') or {}
        rows = snapshot.get('instruments') or []
        if (a.get('exclusive') is not True or diag.get('status') != 'OBSERVED'
                or len(rows) != 12 or len({x['symbol'] for x in rows}) != 12):
            excluded['outside_observed_exclusive_12'] += 1
            continue
        observed += 1
        first = ts if first is None else min(ts, first)
        last = ts if last is None else max(ts, last)
        stage = diag['by_stage'].get('DETECTION', {})
        outcomes.update(stage)
        if sum(stage.values()) != 12:
            excluded['incomplete_detection'] += 1
            continue
        if any(stage.get(k) for k in ('M1_GAP_OR_SHORT', 'M5_GAP_OR_SHORT',
                'QUOTE_CLOCK_INVALID', 'M1_STALE', 'M5_STALE', 'SESSION_END',
                'QUOTE_INVALID', 'ATR_UNAVAILABLE', 'PRIOR_M5_UNAVAILABLE', 'QUIET_HOURS')):
            excluded['prior_gate'] += 1
            continue
        try:
            hits = [x['symbol'] for x in rows if no_sweep(x, ts)]
        except (KeyError, TypeError, ValueError, OverflowError):
            excluded['invalid_input'] += 1
            continue
        distribution[len(hits)] += 1
        by_pair.update(hits)
        if len(hits) == stage.get('NO_SWEEP', 0):
            matched += 1
        else:
            mismatched += 1
    return dict(unique_snapshots=len(seen), observed_cycles=observed,
                first_ms=first, last_ms=last, detection=outcomes, excluded=excluded,
                matched_cycles=matched, mismatched_cycles=mismatched,
                reconstructed_no_sweep_by_symbol=by_pair,
                reconstructed_no_sweep_histogram=distribution)


def history(ref, count):
    if count <= 0:
        raise ValueError('count')
    tip = subprocess.check_output(['git', 'rev-parse', '--verify', '--end-of-options',
                                   ref+'^{commit}']).strip().decode()
    commits = subprocess.check_output(['git', 'rev-list', '--reverse',
                                       f'--max-count={count}', tip]).splitlines()
    if len(commits) < count:
        raise ValueError('fetch enough history first')
    with subprocess.Popen(['git', 'cat-file', '--batch'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        for sha in commits:
            proc.stdin.write(sha+b':state/multi_scanner_state.json\n')
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if len(header) != 3 or header[1] != b'blob':
                raise ValueError('missing state')
            data = proc.stdout.read(int(header[2]))
            if proc.stdout.read(1) != b'\n':
                raise ValueError('incomplete batch')
            yield json.loads(data)
        proc.stdin.close()
        if proc.wait():
            raise ValueError('git cat-file failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('ref')
    parser.add_argument('--count', type=int, default=580)
    args = parser.parse_args()
    print(json.dumps(summarize(history(args.ref, args.count)), sort_keys=True))
