"""Synthetic causal tests of P1 market-time diagnostics."""
from copy import deepcopy
import json
import math
import unittest

from research.p1_clock import clock

T = 1_800_000_000_000
MINUTE = 60_000


def position(side=1):
    return dict(symbol='TEST_USDT', phase='OPEN', side=side, entry=100.,
                initial_stop=100.-side, opened_ts=T)


def bars(n, active=True):
    rows = []
    last = 100.
    for i in range(n):
        close = (99.8 if i % 2 else 100.2) if active else 100.
        rows.append(dict(t=T//1000 + i*60, o=last, h=max(last, close),
                         l=min(last, close), c=close, v=1))
        last = close
    return rows


class ClockTests(unittest.TestCase):
    def test_same_elapsed_time_different_market_time(self):
        end = T+240*MINUTE
        for side in (-1, 1):
            p = position(side)
            flat = clock(p, bars(240, False), end)
            active = clock(p, bars(240), end)
            self.assertEqual(flat['volatility_clock'], 0.)
            self.assertIsNone(flat['progress_efficiency'])
            self.assertFalse(flat['review'])
            self.assertTrue(active['review'])
            self.assertEqual(active['status'], 'OBSERVED')
            self.assertAlmostEqual(active['mfe_r'], .2)
            v = (math.log(100.2/100)**2 + 239*math.log(100.2/99.8)**2) / math.log(p['initial_stop']/100)**2
            self.assertAlmostEqual(active['volatility_clock'], v)
            self.assertAlmostEqual(active['progress_efficiency'], .2 / math.sqrt(v))

    def test_progress_and_half_r(self):
        x = bars(20)
        x[-1]['h'] = 100.3
        self.assertFalse(clock(position(), x, T+20*MINUTE)['review'])
        x[0]['h'] = 100.5
        self.assertFalse(clock(position(), x, T+20*MINUTE)['review'])

    def test_prefix_and_partial_minutes(self):
        p = dict(position(), opened_ts=T+17_000)
        rows = bars(11)
        rows[0]['h'] = rows[10]['h'] = 115.
        original = deepcopy((p, rows))
        end = T+10*MINUTE+59_999
        result = clock(p, rows, end)
        self.assertEqual(result, clock(p, rows[1:-1], end))
        self.assertEqual(result['complete_bars'], 9)
        self.assertTrue(result['partial_entry_excluded'])
        self.assertAlmostEqual(result['mfe_r'], .2)
        self.assertEqual((p, rows), original)
        self.assertIsNone(clock(p, rows, T+MINUTE)['volatility_clock'])

    def test_missing_or_corrupt_path(self):
        x = bars(20)
        end = T+20*MINUTE
        for broken in [None, [], x[1:], x[:-1], x[:5]+x[6:], x+[x[0]],
                       [dict(x[0], h=float('nan'))]+x[1:],
                       [dict(x[0], symbol='BAD')]+x[1:],
                       [dict(x[0], received_ms=end+1)]+x[1:]]:
            result = clock(position(), broken, end)
            self.assertFalse(result['review'])
            self.assertIsNone(result['volatility_clock'])
            self.assertIsNone(result['mfe_r'])
            json.dumps(result, allow_nan=False)

    def test_position_identity_and_original_risk(self):
        p = position()
        rows = bars(20)
        end = T+20*MINUTE
        for change in [dict(phase='PENDING_LIMIT'), dict(side=True), dict(initial_stop=100.),
                       dict(initial_stop=105.), dict(opened_ts=end+1), dict(symbol='')]:
            self.assertIsNone(clock(dict(p, **change), rows, end)['volatility_clock'])
        self.assertEqual(clock(p, rows, end), clock(dict(p, stop=100.3, peak_r=8), rows, end))
