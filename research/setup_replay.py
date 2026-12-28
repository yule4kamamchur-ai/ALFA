"""Offline paired opportunity study. Never opens a book or calls a market API."""
import argparse
import json
import tempfile
from concurrent.futures import ProcessPoolExecutor

import atlas_entry_quality as quality
from collections import Counter, defaultdict
from pathlib import Path

import atlas_intraday as pilot
import mexc_multi_scanner as sc
import mexc_profit_v168 as engine
from mexc_opportunity import rates

MIN = 60000


def inventory():
    legacy = [dict(v167_route=r) for r in engine.ALL_ROUTES]
    allowed, _, _ = engine.weak_route_paper_pool(legacy, private_policy=None)
    return {c['v167_route']: c in allowed and pilot.legacy_allowed(c) for c in legacy}


def read(directory):
    tape, tick, observed = defaultdict(dict), {}, []
    conflicts = set()
    for path in sorted(Path(directory).glob('history*.json')):
        d = json.loads(path.read_text())
        if 'instruments' in d:
            volumes, packed = {}, {}
            for row in d['instruments']:
                step, sym = row.get('tick'), row['symbol']
                rows = row.get('chart_candles_1m')
                if not step or not rows:
                    continue
                volumes[sym] = [b['v'] for b in rows]
                packed[sym] = (step, row.get('bid'), row.get('ask'), row.get('quote_ts'),
                               [[b['t'], *(round(b[k]/step) for k in 'ohlc')] for b in rows])
            d = dict(t=d['updated_ts'], bars=packed)
        else:
            volumes = json.loads(path.with_name('vol%d.json' % d['n']).read_text())
        for symbol, (step, bid, ask, clock, bars) in d['bars'].items():
            if tick.setdefault(symbol, step) != step:
                raise ValueError('tick change')
            for (sec, o, h, l, c), v in zip(bars, volumes[symbol], strict=True):
                t = sec * 1000
                if t + MIN > d['t']:
                    continue
                if t % MIN or not (0 < l <= min(o, c) <= max(o, c) <= h and v >= 0):
                    raise ValueError('invalid M1')
                b = sc.Bar(t, *(round(p*step, 12) for p in (o, h, l, c)), v)
                if tape[symbol].setdefault(t, b) != b:
                    conflicts.add((symbol, t))
        observed.append(dict(t=d['t']))
    if conflicts:
        raise ValueError('conflicting M1 observations require a versioned tape')
    return tape, tick, observed, len(conflicts)


def aggregate(bars, size):
    for i, b in enumerate(bars):
        if b.ts % (size*MIN):
            continue
        part = bars[i:i+size]
        if part[-1].ts == b.ts+(size-1)*MIN and len(part) == size:
            yield sc.Bar(b.ts, b.open, max(x.high for x in part), min(x.low for x in part),
                         part[-1].close, sum(x.volume for x in part))


def signals(symbol, tape, tick, start):
    """Approximate quotes at M1 close, 120s scan. No historical order book."""
    bars = sorted(tape.values(), key=lambda b: b.ts)
    steps = (1, 5, 15, 60, 240)
    series = [bars] + [list(aggregate(bars, step)) for step in steps[1:]]
    cursors = [0]*5
    spec = sc.instrument_spec(symbol)
    zones, last = [], None
    for b in bars:
        now = b.ts + MIN
        if now < start or now % (2*MIN):
            continue
        for i, step in enumerate(steps):
            while cursors[i] < len(series[i]) and series[i][cursors[i]].ts + step*MIN <= now:
                cursors[i] += 1
        history = [rows[max(0, n-count):n] for rows, n, count in
                   zip(series, cursors, (100, 80, 96, 48, 48))]
        m, f, q, h, _ = history
        if len(m) < 100 or m[0].ts != now - 100*MIN or not f:
            continue
        base = dict(symbol=symbol, bid=round(b.close-tick, 12), ask=round(b.close+tick, 12),
                    tick=tick, quote_ts=now, quote_valid=True, analysis_fresh=True,
                    trend_tick_valid=True, contract_spec={'simulation': True})
        kwargs = dict(m1=m, m5=f, m15=q, h1=h, spec=spec)
        st = engine.st.select(sc, base, [], set(), now, 'ST_M15_CONTROL',
                              m1=m, m15=q, h1=h, contract=base['contract_spec'], spec=spec)
        original = engine.entries.select(sc, base, set(), now, **kwargs, defer_target=True)
        shared = engine.entries.select(sc, base, set(), now, **kwargs, defer_target=True,
                                       share_pullback=True)
        if original != shared:
            raise ValueError('detector parity failed')
        new, _ = shared
        early, _, local = engine.early.select(sc, base, set(), now, **kwargs)
        if last != f[-1].ts:
            zones = engine.smc.structure_map(history, now, tick, symbol=symbol)
            last = f[-1].ts
        smc, _ = engine.smc.select(sc, base, history, spec, now, set(), zones, local=local)
        layouts, _ = engine.setups.select(sc, base, history, spec, now, set())
        token = pilot._SCOPE.set(dict(entry_24h=now >= pilot.ENTRY24_START_MS, nominal_ms=now))
        try:
            adaptive = pilot.detect(base, history, now, set(), spec)
        finally:
            pilot._SCOPE.reset(token)
        for c in ([st] if st['status'] == 'READY' else []) + new + early + smc + layouts + adaptive:
            route = engine.route(c)
            if route is None or route in engine.WEAK_ROUTE_PAPER_V1:
                continue
            c['v167_route'] = route
            if c in adaptive:
                c['atlas_admission_model'] = pilot.MODEL
                yield now, c
                continue
            if not pilot.legacy_allowed(c):
                continue
            for option in engine.potential.levels(c, history, now, zones):
                if option.get('target_kind') == 'V1684_CONFIRMED_ZONE':
                    yield now, option


def pnl(c, price):
    e, s = c['entry'], c['side']
    fees = rates(c['symbol'], c['order_type'])
    entry = fees['entry_fee_rate'] + fees['entry_slip_rate'] + .0006
    exit_rate = fees['exit_fee_rate'] + fees['exit_slip_rate'] + .0004 + (c['ask']-c['bid'])/(2*e)
    return s*(price-e) - e*entry - price*exit_rate


def economic(c):
    e, s = c['entry'], c['side']
    risk = s*(e-c['stop'])
    if risk <= 0 or s*(c['tp']-e) < 2*risk-1e-10*c['tick']:
        return False
    loss, win = -pnl(c, c['stop']), pnl(c, c['tp'])
    return loss > 0 and win/loss <= 5 and win*min(7.5/loss, 1000/e) >= 10


def emit(symbol, tape, tick, start, dest):
    seen = set()
    with open(dest, 'w') as out:
        for now, c in signals(symbol, tape, tick, start):
            if not economic(c):
                continue
            key = (c['signal_event_key'], c.get('atlas_admission_model'), c['v167_route'],
                   c.get('entry_model'), c['order_type'])
            if key in seen:
                continue
            seen.add(key)
            compact = {k:c[k] for k in ('symbol','side','v167_route','order_type','signal_event_key',
                       'signal_known_ts','tick','bid','ask','quote_ts','entry','stop','tp',
                       'atlas_admission_model','entry_model','retest_level','structural_stop',
                       'trigger_tf','target_kind') if k in c}
            print(json.dumps([now, compact]), file=out)


def settle(c, tape, now, end):
    """Conservative bar labels. Abort on gaps. No target on a LIMIT fill bar."""
    s, e, tick, sl, tp = (c[k] for k in ('side','entry','tick','stop','tp'))
    resting = c['order_type'] == 'LIMIT'
    fill = None if resting else now
    for i in range(240):
        t = now+i*MIN
        if fill is None and i == 15:
            return t, None, 'EXPIRED'
        if t + MIN > end or t not in tape:
            return None
        b = tape[t]
        low, high = (b.low, b.high) if s == 1 else (b.high, b.low)
        if fill is None:
            if s*(e-low) < tick*.999999:
                if s*(high-tp) >= 0:
                    return t+MIN, None, 'SPENT'
                continue
            fill = t
        if s*(low-sl) <= 0:
            price, reason = (b.open if s*(b.open-sl) < 0 else sl), 'SL'
        elif s*(high-tp) >= 0 and (not resting or fill < t):
            price, reason = tp, 'TP'
        elif i == 239:
            price, reason = b.close, 'MARK'
        else:
            continue
        return t+MIN, pnl(c, price)/-pnl(c, sl), reason


def metrics(results):
    closed = sorted((ts, r) for ts, r, _ in results if r is not None)
    gain = loss = high = total = dd = 0.
    for _, r in closed:
        total += r
        high = max(high, total)
        dd = max(dd, high-total)
        gain += max(r, 0)
        loss += max(-r, 0)
    return dict(orders=len(results), n=len(closed), net_r=total if closed else None,
                pf=gain/loss if loss else None, mdd=dd if closed else None,
                fill=len(closed)/len(results) if results else None, mark=sum(x[2]=='MARK' for x in results))


def panel(paths, tape, start, end, veto, folds=(0, 1, 2)):
    cuts = [start, start+(end-start)*3//5, start+(end-start)*4//5, end]
    groups = defaultdict(list)
    skipped = Counter()
    for path in sorted(paths):
        for line in path.read_text().splitlines():
            now, c = json.loads(line)
            if not start <= now < end:
                continue
            fold = sum(now >= cut for cut in cuts[1:3])
            if fold not in folds:
                continue
            if c['signal_known_ts'] < cuts[fold] or now+240*MIN > cuts[fold+1]:
                skipped['boundary'] += 1
                continue
            bars = tape[c['symbol']]
            label = settle(c, bars, now, cuts[fold+1])
            if label is None:
                skipped['missing'] += 1
                continue
            route = c.get('atlas_admission_model') or c['v167_route']
            reason = veto(c, bars, now)
            groups[fold, route, c['order_type']].append((now, c, label, reason))
    return groups, skipped


def decision(c, bars, now):
    rows = [bars[t] for t in range(now-100*MIN, now, MIN)]
    return quality.veto(c, rows, now)


def gate(before, after):
    if any(x[k] is None for x in (before, after) for k in ('net_r', 'pf', 'mdd')):
        return 'UNKNOWN'
    if (after['net_r'] < before['net_r'] or after['pf'] < before['pf']
            or after['mdd'] > before['mdd']):
        return 'REJECT'
    return 'NON_INFERIOR_IN_SAMPLE'


def report(groups):
    for (fold, route, order), rows in sorted(groups.items()):
        before = metrics([r[2] for r in rows])
        after = metrics([r[2] for r in rows if not r[3]])
        terminal_before = metrics([r[2] for r in rows if r[2][2] != 'MARK'])
        terminal_after = metrics([r[2] for r in rows if not r[3] and r[2][2] != 'MARK'])
        yield dict(fold=fold, terminal_before=terminal_before, terminal_after=terminal_after,
                   terminal_gate=gate(terminal_before, terminal_after), route=route, order=order, before=before, after=after,
                   gate=gate(before, after), vetoed=Counter(r[3] for r in rows if r[3]),
                   removed=Counter(r[2][2] for r in rows if r[3]))


def portfolio(rows, filtered):
    """Contention sensitivity only. Fixed capital, deterministic order, placement cooldown."""
    active, free_at, labels = [], {}, []
    for t, c, label, reason in sorted(rows, key=lambda r: (
            r[0], r[1]['symbol'], r[1]['v167_route'], r[1]['order_type'])):
        if filtered and reason:
            continue
        active = [a for a in active if a[0] > t]
        key = c['symbol'], c['side']
        if len(active) >= 2 or any(a[1] == key[0] for a in active) or free_at.get(key, 0) > t:
            continue
        margin = c['entry']*min(7.5/-pnl(c, c['stop']), 1000/c['entry'])/10
        if sum(a[2] for a in active)+margin > 100:
            continue
        active.append((label[0], key[0], margin))
        free_at[key] = t + 360*MIN
        labels.append(label)
    return metrics(labels)


def contention(groups):
    for fold in range(3):
        rows = [r for key, group in groups.items() if key[0] == fold for r in group]
        before, after = portfolio(rows, False), portfolio(rows, True)
        yield dict(fold=fold, before=before, after=after, gate=gate(before, after))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='local history*.json scanner snapshots')
    parser.add_argument('--start', type=int, required=True, help='session start in ms')
    parser.add_argument('--workers', type=int, default=1)
    args = parser.parse_args()
    tape, tick, obs, conflicts = read(args.directory)
    end = max(d['t'] for d in obs)
    with tempfile.TemporaryDirectory() as scratch:
        with ProcessPoolExecutor(args.workers) as pool:
            jobs = [pool.submit(emit, s, tape[s], tick[s], args.start, Path(scratch)/f'{i}.jsonl')
                    for i, s in enumerate(sorted(tape))]
            for job in jobs:
                job.result()
        groups, skipped = panel(Path(scratch).glob('*.jsonl'), tape, args.start, end, decision)
    print(json.dumps(dict(legacy=inventory(), adaptive=pilot.MODEL, start=args.start, end=end,
                          snapshots=len(obs), bars=sum(map(len, tape.values())), conflicts=conflicts,
                          skipped=skipped, contention=list(contention(groups)),
                          opportunities=list(report(groups))), indent=2))


if __name__ == '__main__':
    main()
