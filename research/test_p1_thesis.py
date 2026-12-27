"""Frozen-entry, closed-candle fixtures, no runtime book or account."""
from copy import deepcopy
import unittest

from research.p1_thesis import thesis

T = 1800000000000
M = 60000


def fixture():
    p = dict(symbol='X_USDT', signal_id='X_USDT:1:TEST', phase='OPEN', opened_ts=T,
             placed_ts=T-500, side=1, entry=100., initial_stop=96., tick=.1,
             v167_route='SMC_FVG', v1686_zone=dict(side=1, low=99., high=100., known=T-1000))
    def bar(i, op, h, l, cl):
        return dict(t=T//1000+i*300, o=op, h=h, l=l, c=cl)
    five = [bar(0,100,101,99,100), bar(1,100,100,98,99),
            bar(2,99,99,98,98), bar(3,98,99,97,98), bar(4,98,101,98,100)]
    return p, five, [bar(0,100,101,98,98)]


class Thesis(unittest.TestCase):
    def test_confirmation_and_recovery(self):
        p, five, fifteen = fixture()
        original = deepcopy((p, five, fifteen))
        self.assertEqual(thesis(p, five, fifteen, T+15*M)['state'], 'AT_RISK')
        self.assertEqual(thesis(p, five, fifteen, T+20*M-1)['state'], 'AT_RISK')
        result = thesis(p, five, fifteen, T+20*M)
        self.assertEqual(result['state'], 'INVALIDATED')
        self.assertEqual(result['evidence']['failed_reclaim_ms'], T+20*M)
        self.assertEqual(result, thesis(p, five[:-1], fifteen, T+20*M))
        self.assertEqual(thesis(p, five, fifteen, T+25*M)['state'], 'NORMAL_PULLBACK')
        self.assertEqual(original, (p, five, fifteen))

    def test_short_and_no_attempt(self):
        p, five, fifteen = fixture()
        p.update(side=-1, initial_stop=104., signal_id='X_USDT:-1:TEST',
                 v1686_zone=dict(side=-1, low=100., high=101., known=T-1000))
        for b in five+fifteen:
            b.update(o=200-b['o'], h=200-b['l'], l=200-b['h'], c=200-b['c'])
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'INVALIDATED')
        five[3]['l'] = 102.
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'AT_RISK')

    def test_wick_and_partial(self):
        p, five, fifteen = fixture()
        fifteen[0]['c'] = five[2]['c'] = five[2]['h'] = 100.
        self.assertEqual(thesis(p, five, fifteen, T+15*M)['state'], 'NORMAL_PULLBACK')
        p['opened_ts'] += 1
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'DATA_UNKNOWN')

    def test_gaps_untrusted_inputs_and_stale(self):
        p, five, fifteen = fixture()
        for bars in (five[1:], five+five[2:3], five[:3], [dict(five[0], h=float('nan'))]+five[1:]):
            self.assertEqual(thesis(p, bars, fifteen, T+20*M)['state'], 'DATA_UNKNOWN')
        for change in (dict(v1686_zone=None), dict(v1686_zone=dict(p['v1686_zone'], known=T-100)),
                       dict(v1686_zone=dict(p['v1686_zone'], side=-1)),
                       dict(phase='PENDING_LIMIT'), dict(initial_stop=99.1), dict(side=True)):
            self.assertEqual(thesis(dict(p, **change), five, fifteen, T+20*M)['state'], 'DATA_UNKNOWN')

    def test_alternate_anchors(self):
        p, five, fifteen = fixture()
        p.update(v1686_zone=None, v167_route='LOCAL_M1_IGNITION',
                 v171_entry=dict(h1_anchor=99., h1_known=T-1000))
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'INVALIDATED')
        p['v171_entry'] = dict(kind='ATLAS_INTRADAY_RECLAIM_1', level=99., known=T-1000, anchor=98.)
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'INVALIDATED')
        p['v171_entry']['known'] = T+M
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'DATA_UNKNOWN')

    def test_intact_vs_m5_warning(self):
        p, five, fifteen = fixture()
        for b in five[:3]+fifteen:
            b.update(o=100., c=100., h=101., l=99.)
        self.assertEqual(thesis(p, five, fifteen, T+15*M)['state'], 'HEALTHY')
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'WEAKENING')
        fifteen[0]['c'] = 99.
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'], 'DATA_UNKNOWN')

    def test_future_receipt_or_mismatched_symbol(self):
        p, five, fifteen = fixture()
        five[3]['received_ms'] = T+20*M+1
        self.assertEqual(thesis(p, five, fifteen, T+20*M)['state'],'DATA_UNKNOWN')
        self.assertEqual(thesis(p, five, fifteen, T+20*M+1)['state'],'INVALIDATED')
        fifteen[0]['symbol'] = 'OTHER'
        self.assertEqual(thesis(p, five, fifteen, T+20*M+1)['state'],'DATA_UNKNOWN')
