"""Generated H1 only. No scanner, runtime state, or external requests."""
import copy
import json
import subprocess
import sys
import unittest

from hypothesis import given, settings, strategies as st
from research.quality import assert_prefix_invariance
from research.h1_shadow import (BTC, FLAG, A, B, BO, H, MASTER, FLAGS, Bar,
                                features, signal_stream, observe, load_bars)
from research.h1_replay import simulate, compare, Signal, summary

ALL = (FLAG, A, B, BO)
ON = {name: "ON" for name in (MASTER, *FLAGS)}


def bar(i, c=100, o=None, h=None, l=None, v=1):
    o = c if o is None else o
    return Bar(i*H, o, max(c, o)+0.25 if h is None else h,
               min(c, o)-0.25 if l is None else l, c, v)


def series(n=240):
    return [bar(i, 100+i*0.1) for i in range(n)]


def packet(rows):
    return dict(asof=rows[-1].t+H, bars={s: [vars(b).copy() for b in rows]
                                        for s in (BTC, 'X')})


class Signals(unittest.TestCase):
    def test_off_no_read_and_independent(self):
        self.assertEqual(observe(None, {}), {'status': 'OFF'})
        self.assertEqual(observe(None, {**ON, MASTER: 'OFF'}), {'status': 'OFF'})
        self.assertEqual(observe(None, {MASTER: 'ON'}), {'status': 'OFF'})
        self.assertEqual(observe({}, ON)['status'], 'INVALID')
        rows = series()
        rows[-1] = bar(239, 126)
        x = packet(rows)
        before = copy.deepcopy(x)
        self.assertIn(BO, [s['model'] for s in observe(x, ON)['signals']])
        self.assertNotIn(BO, [s['model'] for s in observe(x, {**ON, FLAGS[-1]: 'OFF'})['signals']])
        self.assertEqual(before, x)

    def test_midnight_and_partial_day(self):
        f = features([bar(i, 200 if i < 24 else 100) for i in range(19, 26)])
        self.assertIsNone(f[4].vwap)
        self.assertEqual(f[5].vwap, 100)
        self.assertEqual(f[6].vwap, 100)

    def test_closed_and_aligned(self):
        x = packet(series())
        x['asof'] -= 1
        self.assertEqual(len(load_bars(x)[BTC]), 239)
        for key, value in [('t', 12), ('v', -1), ('c', float('nan')), ('l', 400)]:
            y = copy.deepcopy(x)
            y['bars']['X'][3][key] = value
            self.assertEqual(observe(y, ON)['status'], 'INVALID')
        del x['bars']['X'][88]
        self.assertEqual(observe(x, ON)['status'], 'INVALID')

    @settings(max_examples=12, derandomize=True, deadline=None, database=None)
    @given(st.integers(min_value=50, max_value=237))
    def test_prefix(self, n):
        def decide(rows):
            return signal_stream({BTC: rows, 'X': rows}, ALL)
        rows = [bar(i, 100+i*.4, o=100+i*.4-.2) for i in range(240)]
        self.assertTrue(any(decide(rows)[:220]))
        assert_prefix_invariance(decide, rows, [n, 199, 200, 239])

    def test_flag_both_directions_volume_and_pole(self):
        for side in (1, -1):
            btc = [bar(i, 100+i*.1*side) for i in range(60)]
            rows = [bar(i, 100+(5*side if i >= 54 else 0)) for i in range(59)]

            def flags(vol):
                last = bar(59, 100+6*side, o=100+5*side, v=vol)
                return signal_stream({BTC: btc, 'X': rows+[last]}, (FLAG,))[-1]
            self.assertEqual(flags(2)[0].side, side)
            self.assertFalse(flags(1.5))  # SMA20 includes current volume
            rows[-1] = bar(58, 105, l=99, h=107)
            self.assertFalse(flags(2))

    def test_vwap_priority_hour_filter_and_b_filter(self):
        for side in (1, -1):
            btc = [bar(i, 100+i*.1*side) for i in range(52)]

            def pull(delta):
                return ([bar(i) for i in range(49)] +
                        [bar(i, 100+side*delta, o=100) for i in range(49, 52)])
            data = {BTC: btc, 'Z': pull(.2), 'X': pull(.8)}
            signals = signal_stream(data, (A, B))
            self.assertFalse(any(signals[48:51]))
            self.assertEqual([(x.model, x.symbol, x.side) for x in signals[-1]],
                             [(m, sym, side) for m in (A, B) for sym in ('Z', 'X')])
            data[BTC] = [bar(i, 100-i*.1*side) for i in range(48)]+[bar(i, 100+(i-96)*.1*side) for i in range(48, 52)]
            self.assertEqual({x.model for x in signal_stream(data, (A, B))[-1]}, {A})

    def test_breakout_excludes_current_and_requires_200_both_sides(self):
        for side in (1, -1):
            rows = [bar(i, 100+i*.4*side) for i in range(200)]
            result = signal_stream({BTC: rows, 'X': rows}, (BO,))
            self.assertFalse(any(result[:-1]))
            self.assertEqual(result[-1][0].side, side)
            rows[-1] = bar(199, rows[-2].c)
            self.assertFalse(signal_stream({BTC: rows, 'X': rows}, (BO,))[-1])

    def test_kline_and_scanner_shapes(self):
        from types import SimpleNamespace
        rows = series()
        x = packet(rows)
        x['bars'][BTC] = {k: [getattr(b, field) for b in rows] for k, field in
                          zip(('time', 'open', 'high', 'low', 'close', 'vol'), 'tohlcv')}
        x['bars']['X'] = [SimpleNamespace(ts=b.t*1000, open=b.o, high=b.h, low=b.l,
                                          close=b.c, volume=b.v) for b in rows]
        self.assertEqual(load_bars(x), {BTC: rows, 'X': rows})


def quote(t):
    return dict(known_at_ms=t*1000, bid=99.99, ask=100.01, slip_rt=.0001,
                reserve=.0002, qty_step=.001, settlement=None)


def run_case(model=FLAG, side=1, n=12, symbols=('X',), cash=500, atr=1,
             changes=None, settlement=None, schedule=(1,), stop=None):
    from research.h1_replay import costs
    data = {sym: [bar(i) for i in range(n)] for sym in (BTC, *symbols)}
    for i, b in (changes or {}).items():
        data['X'][i] = b
    tape = {sym: [costs(dict(quote(i*H), settlement=(settlement or {}).get(i)), i*H)
                  for i in range(n)] for sym in symbols}
    stream = [[Signal((i+1)*H, sym, model, side, atr) for sym in symbols]
              if i+1 in schedule else [] for i in range(n)]
    return simulate(data, tape, stream, (model,), cash, 0, stop or n)


class Replay(unittest.TestCase):
    def test_next_open_sl_first_both_sides_and_gap(self):
        for side in (1, -1):
            result = run_case(side=side, changes={1: bar(1, 102, h=110, l=95)})
            trade, = result['trades']
            self.assertEqual((trade['entry'], trade['price'], trade['reason'], trade['hours']),
                             (102, 102-side*1.5, 'SL', 1))
            self.assertAlmostEqual(trade['friction'], trade['qty']*102*.0011)
            gap = run_case(side=side, changes={2: bar(2, 100-5*side)})['trades'][0]
            self.assertTrue(gap['over_risk'])
            self.assertEqual(gap['price'], 100-5*side)

    def test_settlements_only_carried_once_no_future_selection(self):
        events = {i: dict(t=i*H, rate=.001, mark=105, kind='settled') for i in (1, 2, 4)}
        for side in (1, -1):
            x = run_case(side=side, changes={3: bar(3, 100+4*side)}, settlement=events)
            self.assertEqual(x['entries'], run_case(side=side)['entries'])
            p, = x['trades']
            self.assertEqual(p['reason'], 'TP')
            self.assertAlmostEqual(p['funding'], side*p['qty']*.105)
            self.assertAlmostEqual(p['net'], p['qty']*3-p['friction']-p['funding'])

    def test_ttl_and_geometry(self):
        for m, hours in [(FLAG, 48), (A, 24), (B, 48), (BO, 168)]:
            t, = run_case(m, n=175, atr=.1)['trades']
            d = 1.5 if m == BO else .5
            self.assertEqual((t['hours'], t['reason'], t['sl'], t['tp']),
                             (hours, 'TIME', 100-d, 100+2*d))
        self.assertEqual(run_case(BO)['entries'][0]['tp'], 106)

    def test_slots_margin_and_target(self):
        for cash in (90, 500):
            r = run_case(symbols=('X', 'Y', 'Z'), cash=cash)
            self.assertLessEqual(len(r['entries']), 2)
            self.assertLessEqual(sum(x['risk'] for x in r['entries']), 15)
            self.assertLessEqual(sum(x['entry']*x['qty'] for x in r['entries']), cash*10)
            for p in r['entries']:
                self.assertGreaterEqual(p['net_tp'], 10)
                self.assertLessEqual(p['risk'], 7.50)
            self.assertEqual(len(r['entries']), 2)
        self.assertEqual(run_case(cash=90, atr=.1)['rejected'], {'NET_TP': 1})

    def test_cooldown_and_censor(self):
        r = run_case(changes={1: bar(1, 104, o=100)}, schedule=(1, 2, 7, 8))
        self.assertEqual([p['signal']['t'] for p in r['entries']], [H, 8*H])
        self.assertEqual(r['rejected'], {'COOLDOWN': 2})
        r = run_case(changes={4: bar(4, 104)}, stop=4)
        self.assertEqual(r['censored'], 1)
        self.assertEqual(r['trades'], [])
        self.assertIsNone(r['metrics']['pf'])

    def test_replay_grid_and_bad_receipts(self):
        from research.h1_replay import RANGE_START
        rows = [bar(i+RANGE_START//H, 100+i*.4) for i in range(250)]
        x = packet(rows)
        tape = {str(b.t): quote(b.t) for b in rows}
        x['execution'] = {'X': tape}
        before = copy.deepcopy(x)
        r = compare(x, ALL)
        self.assertEqual(before, x)
        self.assertEqual(len(r['cases']), 12)
        self.assertEqual([(b-a)//H for a, b in r['periods'].values()],
                         [150, 50, 50, 250, 250])
        self.assertTrue(r['cases']['500/portfolio_A']['holdout']['entries'])
        row = tape[str(RANGE_START)]
        for bad in [dict(known_at_ms=RANGE_START*1000+1), dict(known_at_ms=RANGE_START*1000-2001),
                    dict(settlement={'kind': 'proxy', 't': RANGE_START, 'mark': 5, 'rate': 0}),
                    dict(ask=0), dict(slip_rt=-1)]:
            tape[str(RANGE_START)] = {**row, **bad}
            with self.assertRaises(ValueError):
                compare(x, ALL)
        tape[str(RANGE_START)] = row
        del row['settlement']
        with self.assertRaises(KeyError):
            compare(x, ALL)

    def test_metrics(self):
        r = summary([dict(net=x, r=x/5, hours=2) for x in (10, -5, -2, 1)])
        self.assertAlmostEqual(r['mdd_r'], 1.4)
        self.assertAlmostEqual(r['net_r'], .8)
        self.assertEqual((r['pf'], r['wr_pct'], r['avg_hold_h']), (11/7, 50., 2))

    def test_cli_off_and_failure_boundary(self):
        for env, expected, code in [({}, 'OFF', 0), (ON, 'INVALID', 1)]:
            p = subprocess.run([sys.executable, '-m', 'research.h1_replay', 'replay'],
                               input=b'{', capture_output=True, env=env, timeout=10)
            self.assertEqual(p.returncode, code)
            self.assertEqual(json.loads(p.stdout)['status'], expected)

    def test_warmup_is_context_only_and_cli_reproducible(self):
        x = packet([bar(i, 100+i*.4) for i in range(220)])
        x['start'] = 200*H
        x['execution'] = {'X': {str(i*H): quote(i*H) for i in range(200, 220)}}
        raw = json.dumps(x).encode()
        cmd = [sys.executable, '-m', 'research.h1_replay', 'replay']
        r = subprocess.run(cmd, input=raw, capture_output=True, env=ON, check=True, timeout=10)
        y = json.loads(r.stdout)
        self.assertEqual((y['hours'], y['warmup_hours']), (20, 200))
        self.assertEqual(y['periods']['train'], [200*H, 212*H])
        self.assertEqual(y['decisions'][0]['t'], 200*H)
        self.assertEqual(y['cases']['500/'+BO]['all']['entries'][0]['signal']['t'], 200*H)
        self.assertEqual(r.stdout, subprocess.check_output(cmd, input=raw, env=ON, timeout=10))

    def test_more_cost_cannot_raise_admission_size(self):
        from research.h1_replay import plan, costs
        s = Signal(H, 'X', FLAG, 1, 1)
        base, _ = plan(s, 100, costs(quote(H), H), 500, 15)
        worse, _ = plan(s, 100, costs(dict(quote(H), slip_rt=.001), H), 500, 15)
        self.assertLess(worse.qty, base.qty)
        self.assertLess(worse.net_tp, base.net_tp)
        self.assertEqual(plan(s, 100, costs(dict(quote(H), reserve=.02), H), 500, 15)[1],
                         'NET_TP')
