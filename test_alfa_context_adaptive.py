import math
import unittest
from dataclasses import dataclass, replace
from copy import deepcopy

from alfa_context_adaptive import (context_features, prepare_context, atr_buffer_multiplier,
    H1_MS, ATR_REQUIRED, ATR_REFERENCE, ATR_PERIOD, CONTEXT_VERSION)


@dataclass(frozen=True)
class Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 1.0


END=1_800_000_000_000//H1_MS*H1_MS
NOW=END+123_456


def h1(widths):
    return [Bar(END-(len(widths)-i)*H1_MS,100.,100.+w,100.-w,100.) for i,w in enumerate(widths)]


def series(rows):
    return ([],[],[],rows,[])


class ContextAdaptiveTest(unittest.TestCase):
    def test_pd_edges_direction_and_midpoint(self):
        bars=series(h1([10.]*ATR_REQUIRED))
        for entry,expected in [(90.,0.),(100.,50.),(110.,100.)]:
            long=context_features({'entry':entry,'side':1},bars,NOW)
            short=context_features({'entry':entry,'side':-1},bars,NOW)
            self.assertEqual(long['pd_pos'],expected)
            self.assertEqual(short['pd_pos'],expected)
            self.assertAlmostEqual(long['pd_rank_factor'],1.+.05*(1.-expected/50.))
            self.assertAlmostEqual(short['pd_rank_factor'],1.-.05*(1.-expected/50.))
            self.assertEqual(long['context_score'],long['pd_rank_factor'])
            self.assertEqual(long['atr_pct'],50.)
            self.assertEqual(long['atr_buffer_multiplier'],1.)

    def test_outside_range_saturates_location_neutral_rank(self):
        bars=series(h1([10.]*ATR_REQUIRED))
        for entry,expected in [(80.,0.),(120.,100.)]:
            for side in (-1,1):
                got=context_features({'entry':entry,'side':side},bars,NOW)
                self.assertEqual(got['pd_pos'],expected)
                self.assertEqual(got['pd_status'],'OUTSIDE_RANGE')
                self.assertEqual(got['pd_rank_factor'],1.)
        self.assertEqual(context_features({'entry':90.,'side':True},bars,NOW)['context_score'],1.)

    def test_atr_percentile_strict_prior_windows_and_ties(self):
        # Initial 110 widths constant. Last width alters only current ATR14;
        # current is not included in its own 96-value reference.
        for last,expected,mult in [(1.,0.,.8),(2.,50.,1.),(4.,100.,1.2)]:
            got=context_features({'entry':100.,'side':1},series(h1([2.]*(ATR_REQUIRED-1)+[last])),NOW)
            self.assertEqual(got['atr_pct'],expected)
            self.assertEqual(got['atr_buffer_multiplier'],mult)
            self.assertEqual(got['pd_rank_factor'],1.)
        self.assertEqual(ATR_REQUIRED,ATR_REFERENCE+ATR_PERIOD+1)

    def test_mixed_percentile_reference_exact(self):
        # Width increases only for one prior observation, which persists in
        # the final 14 rolling TR windows. Compute exact reference independently.
        widths=[1.]*(ATR_REQUIRED-2)+[3.,2.]
        rows=h1(widths)
        vals=[sum(2*w for w in widths[i-13:i+1])/14/100 for i in range(14,len(widths))]
        current=vals[-1]
        expected=100*(sum(v<current for v in vals[:-1])+.5*sum(v==current for v in vals[:-1]))/96
        self.assertAlmostEqual(context_features({'entry':100.,'side':1},series(rows),NOW)['atr_pct'],expected)

    def test_atr_never_changes_rank_on_identical_pd_range(self):
        a=h1([2.]*(ATR_REQUIRED-1)+[1.]); b=h1([1.]*(ATR_REQUIRED-1)+[2.])
        ca=context_features({'entry':99.,'side':1},series(a),NOW)
        cb=context_features({'entry':99.,'side':1},series(b),NOW)
        self.assertNotEqual(ca['atr_pct'],cb['atr_pct'])
        self.assertEqual(ca['pd_pos'],cb['pd_pos'])
        self.assertEqual(ca['context_score'],cb['context_score'])

    def test_future_and_unclosed_append_prefix_invariant(self):
        rows=h1([2.]*(ATR_REQUIRED-1)+[4.])
        cand={'side':-1,'entry':101.}
        expected=context_features(cand,series(rows),NOW)
        future=[Bar(END,100.,2000.,1.,100.),Bar(END+H1_MS,math.nan,math.nan,math.nan,math.nan)]
        self.assertEqual(context_features(cand,series(rows+future),NOW),expected)
        self.assertEqual(context_features(cand,series(list(reversed(rows+future))),NOW),expected)
        self.assertEqual(context_features(cand,series([Bar(rows[0].ts-H1_MS,math.nan,0.,0.,0.)]+rows),NOW),expected)

    def test_missing_stale_duplicate_bad_ohlc_are_unknown(self):
        rows=h1([2.]*ATR_REQUIRED)
        for bad in [rows[:-1],rows[:-5]+rows[-4:],rows+[rows[-1]],rows[:-1]+[replace(rows[-1],high=80.)],
                    rows[:-1]+[replace(rows[-1],ts=rows[-1].ts+1000)],rows[:-1]+[replace(rows[-1],close=math.nan)]]:
            got=context_features({'entry':99.,'side':1},series(bad),NOW)
            self.assertIsNone(got['pd_pos']);self.assertIsNone(got['atr_pct'])
            self.assertEqual(got['context_score'],1.);self.assertEqual(got['atr_buffer_multiplier'],1.)
        for incomplete in [rows[-24:],rows[1:],rows[:3]+rows[4:]]:
            got=context_features({'entry':99.,'side':1},series(incomplete),NOW)
            self.assertEqual(got['pd_status'],'OBSERVED')
            self.assertIsNone(got['atr_pct']);self.assertEqual(got['atr_buffer_multiplier'],1.)

    def test_prepared_context_frozen_same_clock_only_and_no_mutation(self):
        rows=h1([2.]*ATR_REQUIRED); bars=series(rows);cand={'entry':99.,'side':1,'stop':97.,'tp':105.}
        original=(deepcopy(bars),deepcopy(cand)); prepared=prepare_context(bars,NOW)
        direct=context_features(cand,bars,NOW)
        self.assertEqual(context_features(cand,prepared,NOW),direct)
        self.assertEqual(direct['context_source'],CONTEXT_VERSION)
        self.assertEqual(direct['context_asof_ms'],NOW)
        self.assertEqual(direct['context_h1_close_ms'],END)
        self.assertEqual(direct['pd_window_start_ms'],END-24*H1_MS)
        self.assertEqual(direct['atr_window_start_ms'],END-ATR_REQUIRED*H1_MS)
        stale=context_features(cand,prepared,NOW+1)
        self.assertEqual(stale['context_source'],'UNKNOWN')
        self.assertIsNone(stale['context_h1_close_ms'])
        self.assertEqual(stale['context_score'],1.);self.assertEqual(stale['atr_buffer_multiplier'],1.)
        self.assertEqual((bars,cand),original)
        with self.assertRaises(AttributeError): prepared.asof_ms=NOW+1

    def test_multipliers_bounds_and_unknown_neutral(self):
        for p,e in [(0,.8),(20,.8),(20.001,1.),(79.999,1.),(80,1.2),(100,1.2),(None,1.),(True,1.),
                    (float('nan'),1.),(float('inf'),1.),(-1,1.),(101,1.),('80',1.)]:
            self.assertEqual(atr_buffer_multiplier(p),e)
        for bad in [None,{},[],(1,2,3,4),series(None)]:
            got=context_features(None,bad,NOW)
            self.assertEqual(got['context_source'],'UNKNOWN')
            self.assertEqual(got['context_score'],1.);self.assertEqual(got['atr_buffer_multiplier'],1.)


if __name__ == '__main__':
    unittest.main()
