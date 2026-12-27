from copy import deepcopy
import unittest
from research.p1_shadow import report
from research.p1_thesis import thesis
from research.test_p1_shadow import fixture_series
from research.test_p1_thesis import T, M, fixture


def extended(short=False):
    p, five, fifteen = fixture()
    five.pop()
    for i in range(4, 10):
        five.append(dict(t=T//1000+i*300, o=98, h=98.5, l=97, c=98))
    for i in (1, 2):
        fifteen.append(dict(t=T//1000+i*900, o=98, h=99 if i==1 else 98.5, l=97, c=98))
    five[-1].update(h=100,c=99)
    if short:
        p.update(side=-1, initial_stop=104, v1686_zone=dict(side=-1, low=100, high=101, known=T-1000))
        for b in five+fifteen:
            b.update(o=200-b['o'],h=200-b['l'],l=200-b['h'],c=200-b['c'])
    return p,five,fifteen


class Continuity(unittest.TestCase):
    def test_break_outlives_two_m15_until_closed_reclaim_both_sides(self):
        for short in (False,True):
            p,f,g = extended(short)
            x = thesis(p,f,g,T+50*M-1)
            self.assertEqual(x['state'],'INVALIDATED')
            self.assertEqual(x['evidence']['failed_reclaim_ms'],T+20*M)
            self.assertEqual(thesis(p,f,g,T+50*M)['state'],'NORMAL_PULLBACK')

    def test_no_review_when_data_unreliable(self):
        for bad in (dict(data_gap=True),dict(quality='DATA_GAP'),dict(lifecycle_quality='DATA_GAP'),
                    dict(analysis_fresh=False),dict(trend_tick_valid=False)):
            seq=fixture_series()[:2]
            seq[1]['instruments'][0].update(bad)
            r=report(seq)
            self.assertEqual(r['observations'][-1]['review'],'UNKNOWN',bad)
            self.assertFalse(r['episodes'])

    def test_revised_m5_or_m15_never_rewrites_history(self):
        for key in ('candles_5m','candles_15m'):
            seq=fixture_series()[:2]
            seq[1]=deepcopy(seq[1])
            seq[1]['instruments'][0][key][0]['h']+=1
            r=report(seq)
            self.assertEqual(r['observations'][0]['thesis']['state'],'AT_RISK')
            self.assertEqual(r['observations'][1]['review'],'UNKNOWN')
            self.assertFalse(r['episodes'])
