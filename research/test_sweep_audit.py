"""Offline regression fixtures, with prices in ticks and timestamps in seconds."""
import unittest
from copy import deepcopy

from research.sweep_audit import no_sweep, summarize


def fixture():
    def candles(seconds, n):
        return [dict(t=t, o=100, c=101, l=98, h=102)
                for t in range(10800-n*seconds, 10800, seconds)]
    return dict(symbol="SOL_USDT", tick=1, chart_candles_1m=candles(60, 30),
                candles_5m=candles(300, 30))


class SweepAudit(unittest.TestCase):
    def test_boundary_and_direction(self):
        for direction, edge, value in [(1, 'l', 97), (-1, 'h', 103)]:
            x = fixture()
            bars = x['chart_candles_1m']
            bars[-1]['c'] = 100 + direction
            self.assertTrue(no_sweep(x, 10800000))
            bars[-2][edge] = value
            self.assertFalse(no_sweep(x, 10800000))

    def test_no_lookahead(self):
        x = fixture()
        x['chart_candles_1m'][-2]['l'] = 97
        x['candles_5m'][-1]['l'] = 95  # M5 not closed at sweep
        x['chart_candles_1m'].append(dict(t=10800, l=99, h=102, o=101, c=100))
        self.assertFalse(no_sweep(x, 10800000))

    def test_incomplete(self):
        for key in ['chart_candles_1m', 'candles_5m']:
            x = fixture()
            del x[key][-4]
            with self.assertRaises(ValueError):
                no_sweep(x, 10800000)

    def test_cycles(self):
        diag = dict(status='OBSERVED', by_stage=dict(DETECTION={'NO_SWEEP': 12}))
        x = dict(updated_ts=10800000,
                 main_summary=dict(intraday_pilot=dict(exclusive=True, diagnostics=diag)),
                 instruments=[dict(fixture(), symbol=str(i)) for i in range(12)])
        y = deepcopy(x)
        y['updated_ts'] += 1
        y['main_summary']['intraday_pilot']['diagnostics']['by_stage']['DETECTION'] = {'QUOTE_CLOCK_INVALID': 12}
        z = deepcopy(x)
        z['updated_ts'] += 2
        z['instruments'][0]['chart_candles_1m'][-2]['l'] = 96
        output = summarize([x, x, y, z])
        self.assertEqual(output['matched_cycles'], 1)
        self.assertEqual(output['mismatched_cycles'], 1)
        self.assertEqual(output['excluded']['prior_gate'], 1)
        self.assertEqual(output['excluded']['duplicate'], 1)
