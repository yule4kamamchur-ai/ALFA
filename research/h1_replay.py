"""Offline only. Run as a detached process with a local snapshot on stdin."""
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from math import floor
import os
import sys

from research.h1_shadow import (A, B, BO, BTC, FLAG, H, Signal, enabled,
                                load_bars, number, observe, signal_stream)

HOLD = {FLAG: 48, A: 24, B: 48, BO: 168}
ROUND_TRIP = .0008
RANGE_START = int(datetime(2026, 12, 12, tzinfo=timezone.utc).timestamp())
RANGE_END = int(datetime(2026, 12, 29, tzinfo=timezone.utc).timestamp())


@dataclass(frozen=True)
class Costs:
    friction: float  # round trip excluding commission
    reserve: float   # known at admission, never computed from future settlements
    step: float
    settlement: tuple | None


def costs(row, t):
    if type(row['known_at_ms']) is not int or not 0 <= t*1000-row['known_at_ms'] <= 2000:
        raise ValueError('missing, stale or future opening depth')
    bid, ask, slip, reserve, step = (number(row[k]) for k in
                                     ('bid', 'ask', 'slip_rt', 'reserve', 'qty_step'))
    if not (0 < bid <= ask and slip >= 0 and reserve >= 0 and step > 0):
        raise ValueError('invalid execution costs')
    event = row['settlement']  # explicit null certifies no settlement at this boundary
    if event is not None:
        if (type(event['t']) is not int or event['t'] != t or number(event['mark']) <= 0
                or event['kind'] != 'settled'):
            raise ValueError('actual settlement and mark required')
        event = (number(event['rate']), event['mark'])
    return Costs(2*(ask-bid)/(ask+bid)+slip, reserve, step, event)


@dataclass
class Position:
    signal: Signal
    entry: float
    qty: float
    sl: float
    tp: float
    risk: float
    margin: float
    net_tp: float
    friction: float
    funding: float = 0.


def plan(s, entry, cost, free, risk_left):
    multiple, minimum = (3., .015) if s.model == BO else (1.5, .005)
    d = max(multiple*s.atr, minimum*entry)
    sl, tp = entry-s.side*d, entry+s.side*2*d
    if min(sl, tp) <= 0:
        return None, 'GEOMETRY'
    friction = entry*(ROUND_TRIP+cost.friction)
    burden = friction + entry*cost.reserve
    unit_risk = d+burden
    unit_margin = entry/10 + burden
    cap = min(7.50, risk_left)/unit_risk
    qty = floor(min(cap, max(0., free)/unit_margin)/cost.step)*cost.step
    if qty <= 0:
        return None, 'CAPACITY'
    net_tp = qty*(2*d-burden)
    if net_tp < 10:
        return None, 'NET_TP'
    return Position(s, entry, qty, sl, tp, qty*unit_risk, qty*unit_margin,
                    net_tp, qty*friction), None


def exit_fill(p, b):
    long = p.signal.side == 1
    stop_hit = b.l <= p.sl if long else b.h >= p.sl
    target_hit = b.h >= p.tp if long else b.l <= p.tp
    if stop_hit:
        return 'SL', min(b.o, p.sl) if long else max(b.o, p.sl)
    if target_hit:
        return 'TP', p.tp
    if b.t+H-p.signal.t >= HOLD[p.signal.model]*H:
        return 'TIME', b.c
    return None


def summary(trades):
    if not trades:
        return dict(n=0, wr_pct=None, pf=None, net_r=None, mdd_r=None,
                    avg_hold_h=None, net_usdt=None)
    cash = [x['net'] for x in trades]
    loss = -sum(x for x in cash if x < 0)
    equity = peak = mdd = 0.
    for x in trades:
        equity += x['r']
        peak = max(peak, equity)
        mdd = max(mdd, peak-equity)
    return dict(n=len(cash), wr_pct=100*sum(x > 0 for x in cash)/len(cash),
                pf=sum(x for x in cash if x > 0)/loss if loss else None,
                net_r=equity, mdd_r=mdd, net_usdt=sum(cash),
                avg_hold_h=sum(x['hours'] for x in trades)/len(cash))


def simulate(data, tape, stream, models, balance, start, stop):
    """Decide at t from bar ending at t, then open, then resolve H/L and close."""
    active, cooldown, trades, entries = {}, {}, [], []
    rejected = Counter()
    curve_peak = balance
    mtm_dd = 0.
    for i in range(max(1, start), stop):
        t = data[BTC][i].t
        for sym, p in active.items():
            settlement = tape[sym][i].settlement
            if settlement is not None:
                rate, mark = settlement
                p.funding += p.signal.side*p.qty*mark*rate

        # New orders cannot reuse a slot from an exit later in this candle.
        for s in stream[i-1]:
            if s.model not in models:
                continue
            if s.t != t:
                raise ValueError('entry not at next open')
            sym = s.symbol
            if sym in active or len(active) >= 2:
                rejected['SLOTS'] += 1
                continue
            if t < cooldown.get(sym, 0):
                rejected['COOLDOWN'] += 1
                continue
            free, risk_left = balance, 15.
            for other, p in active.items():
                running = p.signal.side*p.qty*(data[other][i].o-p.entry)-p.funding
                free -= p.margin + max(0., -running)
                risk_left -= p.risk
            pos, reason = plan(s, data[sym][i].o, tape[sym][i], free, risk_left)
            if reason:
                rejected[reason] += 1
                continue
            active[sym] = pos
            entries.append(asdict(pos))

        mtm = 0.
        for sym, p in list(active.items()):
            b = data[sym][i]
            hit = exit_fill(p, b)
            s = p.signal
            if not hit:
                mtm += s.side*p.qty*(b.c-p.entry)-p.friction-p.funding
                continue
            reason, price = hit
            net = s.side*p.qty*(price-p.entry)-p.friction-p.funding
            balance += net
            trades.append(dict(**asdict(p), reason=reason, price=price, exit=t+H,
                               hours=(t+H-s.t)//H, net=net, r=net/p.risk,
                               over_risk=net < -p.risk-1e-8,
                               tp_below_10=reason == 'TP' and net < 10-1e-8))
            del active[sym]
            cooldown[sym] = t+7*H  # six full hours after close
        curve_peak = max(curve_peak, balance+mtm)
        mtm_dd = max(mtm_dd, curve_peak-balance-mtm)
    return dict(metrics=summary(trades), mtm_mdd_usdt=mtm_dd, trades=trades,
                entries=entries, rejected=dict(rejected), censored=len(active))


def compare(packet, models):
    data = load_bars(packet)
    clock = data[BTC]
    n = len(clock)
    if n < 5 or any(len(rows) != n for rows in data.values()):
        raise ValueError('common complete H1 grid required')
    start = packet.get('start', clock[0].t)
    if type(start) is not int or start % H or not clock[0].t <= start <= clock[-5].t:
        raise ValueError('invalid evaluation start')
    warmup = (start-clock[0].t)//H
    tape = {sym: [None]*warmup + [costs(packet['execution'][sym][str(b.t)], b.t)
                                   for b in clock[warmup:]]
            for sym in data if sym != BTC}
    stream = signal_stream(data, models)
    edges = [warmup+(n-warmup)*k//5 for k in (0, 3, 4, 5)]
    periods = dict(zip(('train', 'validation', 'holdout'), zip(edges, edges[1:])))
    periods['all'] = (warmup, n)
    lo = max(warmup, (RANGE_START-clock[0].t)//H)
    hi = min(n, (RANGE_END-clock[0].t)//H)
    if lo < hi:
        periods['dec12_28'] = (lo, hi)
    groups = {m: (m,) for m in models}
    for v in (A, B):
        group = tuple(m for m in (FLAG, v, BO) if m in models)
        if len(group) > 1:
            groups['portfolio_'+(v[-1] if v in group else 'no_vwap')] = group
    cases = {}
    for cash in (500, 90):
        for name, group in groups.items():
            cases[f'{cash}/{name}'] = {
                k: simulate(data, tape, stream, group, cash, a, b)
                for k, (a, b) in periods.items()}
    return dict(status='SHADOW_REPLAY', hours=n-warmup, warmup_hours=warmup,
                symbols=sorted(data),
                periods={k: (clock[a].t, clock[b-1].t+H) for k, (a, b) in periods.items()},
                decisions=[asdict(s) for batch in stream for s in batch if s.t >= start], cases=cases)


def main():
    models = enabled(os.environ)
    if not models:
        print('{"status":"OFF"}')
        return 0
    try:
        raw = sys.stdin.buffer.read()
        packet = json.loads(raw)
        if sys.argv[1:] == ['replay']:
            result = compare(packet, models)
        elif sys.argv[1:] == ['observe']:
            result = observe(packet)
        else:
            raise ValueError('expected observe or replay')
        result['input_sha256'] = sha256(raw).hexdigest()
        print(json.dumps(result, allow_nan=False))
        return int(result['status'] == 'INVALID')
    except Exception as exc:
        print(json.dumps({'status': 'INVALID', 'error': type(exc).__name__}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
