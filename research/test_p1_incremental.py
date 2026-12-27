"""Stateful public clock must agree with the causal offline calculation."""
import json
import unittest
from copy import deepcopy

from research.p1_clock import advance_clock, clock
from research.test_p1_clock import bars, position, T, MINUTE


class IncrementalTests(unittest.TestCase):
    def test_rolling_equivalence_and_size(self):
        for side in (-1, 1):
            p = dict(position(side), opened_ts=T+1000, signal_id='never-export-id')
            rows = bars(350)
            rows[168].update(h=100.34, l=99.65)
            prev = None
            for n in range(2, 351, 2):
                t = T+n*MINUTE
                prefix = rows[:n]
                result = advance_clock(p, prefix[-100:], t, prev)
                offline = clock(p, prefix, t)
                self.assertEqual({k:result[k] for k in offline}, offline)
                encoded = json.dumps(result, allow_nan=False)
                self.assertLess(len(encoded), 3000)
                for private in ('never-export-id', 'TEST_USDT', '"o"', '"h"', '"l"', '"c"'):
                    self.assertNotIn(private, encoded)
                prev = json.loads(encoded)

    def test_repeated_cycle_and_contiguous_tail(self):
        p, x = position(), bars(25, False)
        prev = advance_clock(p, x[:10], T+10*MINUTE)
        before = deepcopy(prev)
        self.assertEqual(advance_clock(p, x, T+10*MINUTE, prev), prev)
        self.assertEqual(advance_clock(p, x[10:], T+25*MINUTE, prev),
                         advance_clock(p, x, T+25*MINUTE))
        self.assertEqual(before, prev)

    def test_gap_duplicate_revision_and_late_receipt(self):
        p, x = position(), bars(160)
        prev = advance_clock(p, x[:120], T+120*MINUTE)
        end = T+160*MINUTE
        for bad in (x[121:], x[80:]+[x[88]], [dict(x[80], h=101)]+x[81:],
                    x[80:-1]+[dict(x[-1], received_ms=end+1)], [dict(x[118], symbol='bad')]+x[119:]):
            result = advance_clock(p, bad, end, prev)
            self.assertEqual(result['status'], 'DATA_UNKNOWN')
            self.assertFalse(result['review'])
        self.assertEqual(advance_clock(p, x[-100:], end)['reason'], 'MISSING_START')
        self.assertEqual(advance_clock(p, x, T+119*MINUTE, prev)['status'], 'DATA_UNKNOWN')

    def test_unknown_start_and_invalid_checkpoint(self):
        p, x = position(), bars(120)
        prev = advance_clock(p, [], T)
        self.assertEqual(advance_clock(p, x, T+120*MINUTE, prev)['status'], 'OBSERVED')
        prev = advance_clock(p, x[:100], T+100*MINUTE)
        prev['accumulator']['last_price'] = float('nan')
        self.assertEqual(advance_clock(p, x[100:], T+120*MINUTE, prev)['status'], 'DATA_UNKNOWN')
