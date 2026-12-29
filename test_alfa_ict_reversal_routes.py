import unittest
from dataclasses import dataclass

from alfa_ict_reversal_routes import detect, REJECTION, FALSE_FLAG


@dataclass(frozen=True)
class Bar:
    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 1.


STEP = 300_000
START = 1_800_000_000_000
TICK = .01


def bars(raw,step=STEP):
    return [Bar(START+i*step,*v) for i,v in enumerate(raw)]


def mirror(rows):
    return [Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close) for b in rows]


def proposal(rows,side=1,q=99.9,tf='M5',step=STEP,now=None,m1=(),quote_ts=None,quote_valid=True):
    now=rows[-1].ts+step if now is None else now
    if side==-1:
        rows=mirror(rows)
        m1=mirror(m1)
        quote={'bid':200-q,'ask':200-q+.01}
    else:
        quote={'bid':q-.01,'ask':q}
    quote.update(quote_ts=now if quote_ts is None else quote_ts,quote_valid=quote_valid)
    return detect({tf:rows,'M1':m1},side,quote,TICK,now)


def rejections():
    return bars([(101.5,101.6,100.2,100.9),
                 (100.3,100.8,100.0,100.5),
                 (99.4,100.5,99.3,100.3),
                 (99.5,100.1,99.45,99.7),
                 (99.55,100.0,99.5,99.5),
                 (99.55,100.0,99.5,99.6),
                 (99.6,99.9,98.8,99.8)])


def flags():
    return bars([(102.8,102.9,102.1,102.3),
                 (102.3,102.4,101.7,101.8),
                 (101.8,101.9,100.1,100.2),
                 (100.2,100.55,100.0,100.4),
                 (100.4,100.60,100.12,100.15),
                 (100.15,100.5,100.10,100.3),
                 (100.3,100.5,100.10,100.35),
                 (100.4,100.45,99.8,100.2),
                 (100.3,100.8,100.25,100.75)])


class TestRejection(unittest.TestCase):
    def test_long_and_short_exact_raw_geometry(self):
        for side in (-1,1):
            with self.subTest(side=side):
                p=proposal(rejections(),side)[0]
                self.assertEqual(p['route'],REJECTION)
                self.assertEqual(p['order_type'],'LIMIT')
                self.assertAlmostEqual(p['entry'],99.6 if side==1 else 100.4)
                self.assertAlmostEqual(p['invalidation'],98.8 if side==1 else 101.2)
                self.assertAlmostEqual(p['ict_tags']['swept_body_level'],99.4 if side==1 else 100.6)
                self.assertAlmostEqual(p['ict_tags']['target_level'],101.5 if side==1 else 98.5)
                self.assertEqual(p['ict_tags']['target_pad_ticks'],1)
                self.assertEqual(p['known_ms'],rejections()[-1].ts+STEP)
                self.assertEqual(p['anchor_known_ms'],p['known_ms'])
                self.assertTrue(p['ict_tags']['target_ahead_quote'])

    def test_body_target_requires_opposite_polarity_and_nearest_failure_is_final(self):
        for side in (-1,1):
            rows=rejections()
            # Reverse polarity of the sole valid target source: no proof.
            b=rows[0]; bad=[Bar(b.ts,b.close,b.high,b.low,b.open)]+rows[1:]
            self.assertEqual(proposal(bad,side),[])
            # A nearer opposite body above entry but behind current quote
            # cannot be skipped for the old farther target.
            b=rows[3]; nearer=rows[:3]+[Bar(b.ts,99.7,100.1,99.45,99.5)]+rows[4:]
            self.assertEqual(proposal(nearer,side),[])
            # A nearer target ahead of quote but consumed by a later wick
            # also cannot be skipped for the farther body.
            b=rows[2]; consumed=rows[:2]+[Bar(b.ts,100.3,100.5,99.3,99.4)]+rows[3:]
            # Consume nearer selected price by a future-before-confirm candle.
            b=consumed[3]; consumed=consumed[:3]+[Bar(b.ts,99.5,100.35,99.45,99.7)]+consumed[4:]
            self.assertEqual(proposal(consumed,side),[])

    def test_no_sweep_or_long_wick(self):
        rows=rejections()
        for low in (99.4,99.3):
            with self.subTest(low=low):
                bad=rows[:-1]+[Bar(rows[-1].ts,99.6,99.9,low,99.8)]
                self.assertEqual(proposal(bad),[])

    def test_no_fitting_entry_or_tp(self):
        rows=rejections()
        self.assertEqual(proposal(rows,q=100.8),[]) # >1% behind the market
        self.assertEqual(proposal(rows,q=101.5),[]) # target already reached
        self.assertEqual(proposal(rows,q=99.6),[]) # not a resting quote
        huge=rows[:-1]+[Bar(rows[-1].ts,99.6,99.9,95.0,99.8)]
        self.assertEqual(proposal(huge),[]) # raw invalidation >3%; do not clamp

    def test_prefix_and_no_retest_repeat(self):
        rows=rejections()
        now=rows[-1].ts+STEP
        expected=proposal(rows)
        # Unclosed/future bars are not read; same known event is stable inside bucket.
        future=Bar(now,97.0,103.0,96.0,101.0)
        self.assertEqual(proposal(rows+[future],now=now),expected)
        # At +1m a complete untouched M1 is required and explicitly reported.
        self.assertEqual(proposal(rows+[future],now=now+60_000),[])
        untouched=Bar(now,99.85,99.95,99.70,99.9)
        got=proposal(rows+[future],now=now+60_000,m1=[untouched])[0]
        self.assertEqual(got['event_key'],expected[0]['event_key'])
        self.assertEqual(got['ict_tags']['post_confirm_closed_m1_checked'],1)
        self.assertEqual(proposal(rows+[future],now=now+STEP),[])

    def test_gap_duplicate_invalid_stale(self):
        rows=rejections()
        self.assertEqual(proposal(rows[:3]+rows[4:]),[])
        self.assertEqual(proposal(rows[:3]+[rows[2]]+rows[3:]),[])
        self.assertEqual(proposal(rows[:3]+[rows[4],rows[3]]+rows[5:]),[])
        self.assertEqual(proposal(rows[:-1]+[Bar(rows[-1].ts,99.6,99.7,98.8,99.8)]),[])
        self.assertEqual(proposal(rows,now=rows[-1].ts+2*STEP),[])
        self.assertEqual(detect({'M5':rows},True,{'bid':99.8,'ask':99.9},TICK,rows[-1].ts+STEP),[])
        self.assertEqual(detect({'M5':rows},1,{'bid':100,'ask':99.9},TICK,rows[-1].ts+STEP),[])


class TestFalseFlag(unittest.TestCase):
    def test_first_break_mirror_with_source_ob(self):
        for side in (-1,1):
            with self.subTest(side=side):
                p=proposal(flags(),side,q=100.76)[0]
                self.assertEqual(p['route'],FALSE_FLAG)
                self.assertEqual(p['order_type'],'LIMIT')
                self.assertAlmostEqual(p['entry'],100.4 if side==1 else 99.6)
                self.assertAlmostEqual(p['invalidation'],99.8 if side==1 else 100.2)
                self.assertAlmostEqual(p['ict_tags']['flag_opposite_extremum'],100.6 if side==1 else 99.4)
                self.assertEqual(p['ict_tags']['ob_known_ms'],flags()[-2].ts+STEP)
                self.assertEqual(p['known_ms'],flags()[-1].ts+STEP)
                self.assertLess(p['anchor_known_ms'],p['known_ms'])
                self.assertEqual(p['ict_tags']['retest_edge'],'OB_BODY_PROXIMAL')

    def test_impulse_flag_sweep_break_all_required(self):
        rows=flags()
        for pos,v in ((0,(100.3,100.4,100.2,100.3)), # no adverse impulse
                      (5,(100.4,101.5,100.1,100.15)), # flag too wide
                      (7,(100.4,100.45,100.2,100.3)), # no body sweep
                      (8,(100.3,100.59,100.25,100.54))): # no closed opposite break
            with self.subTest(pos=pos):
                bad=rows[:pos]+[Bar(rows[pos].ts,*v)]+rows[pos+1:]
                self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(bad,q=100.76)))

    def test_no_same_bar_opposite_break_or_preexisting_retest(self):
        rows=flags()
        sweep=rows[-2]
        ambiguous=rows[:-2]+[Bar(sweep.ts,100.4,100.9,99.8,100.2), rows[-1]]
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(ambiguous,q=100.76)))
        # Advance beyond confirmation: old setup must not be reissued.
        extra=Bar(rows[-1].ts+STEP,100.75,100.8,100.4,100.6)
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(rows+[extra],q=100.76)))
        # An invalidating lower low on confirmation must fail.
        bad=rows[:-1]+[Bar(rows[-1].ts,100.3,100.8,99.7,100.75)]
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(bad,q=100.76)))

    def test_no_gap_duplicate_or_future_bar_effect(self):
        rows=flags(); now=rows[-1].ts+STEP
        expected=proposal(rows,q=100.76)
        future=Bar(now,100.7,102,99,100.9)
        self.assertEqual(proposal(rows+[future],q=100.76,now=now),expected)
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(rows[:4]+rows[5:],q=100.76)))
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(rows[:4]+[rows[3]]+rows[4:],q=100.76)))
        self.assertFalse(any(p['route']==FALSE_FLAG for p in proposal(rows,q=102.0)))


class TestFirstRetestCausalWitness(unittest.TestCase):
    def test_quote_age_future_and_validity_mirror_both_routes(self):
        for rows,q in ((rejections(),99.9),(flags(),100.76)):
            now=rows[-1].ts+STEP
            for side in (-1,1):
                with self.subTest(route=rows[-1].close,side=side):
                    self.assertTrue(proposal(rows,side,q,now=now))
                    # Exact bool/int only, and newer than confirmation.
                    self.assertEqual(proposal(rows,side,q,now=now,quote_valid=False),[])
                    self.assertEqual(proposal(rows,side,q,now=now,quote_valid=1),[])
                    self.assertEqual(proposal(rows,side,q,now=now,quote_ts=now+1),[])
                    self.assertEqual(proposal(rows,side,q,now=now,quote_ts=now-1),[])
                    self.assertEqual(proposal(rows,side,q,now=now,quote_ts=float(now)),[])
                    self.assertEqual(proposal(rows,side,q,now=now+60_001,quote_ts=now),[])
                    self.assertEqual(detect({'M5':rows},side,{'bid':q-.01,'ask':q},TICK,now),[])

    def test_no_prior_touch_invalidation_gap_duplicate_both_routes(self):
        configs=((rejections(),99.9,99.6,98.8,99.7),
                 (flags(),100.76,100.4,99.8,100.55))
        for rows,q,entry,anchor,lo in configs:
            known=rows[-1].ts+STEP
            ok0=Bar(known,q,q+.02,lo,q)
            ok1=Bar(known+60_000,q,q+.02,lo,q)
            touch=Bar(known+60_000,q,q+.02,entry,q)
            invalid=Bar(known+60_000,q,q+.02,anchor,q)
            # Unclosed/future row is ignored even though it might touch.
            future=Bar(known+120_000,q,q+.02,anchor,q)
            malformed=Bar(known+60_000,q,q-.02,lo,q)
            for side in (-1,1):
                with self.subTest(route=q,side=side):
                    now=known+120_000
                    expected=proposal(rows,side,q,now=now,m1=[ok0,ok1])
                    self.assertTrue(expected)
                    self.assertEqual(expected[0]['ict_tags']['post_confirm_closed_m1_checked'],2)
                    self.assertEqual(expected[0]['ict_tags']['post_confirm_m1_through_ms'],now)
                    self.assertEqual(proposal(rows,side,q,now=now,m1=[ok0,ok1,future]),expected)
                    for bad in ([ok0],[ok1],[ok0,ok0,ok1],[ok1,ok0],
                                [ok0,touch],[ok0,invalid],[ok0,malformed],[]):
                        self.assertEqual(proposal(rows,side,q,now=now,m1=bad),[])
                    # 60s inclusive quote-age boundary with complete suffix.
                    self.assertEqual(proposal(rows,side,q,now=now,m1=[ok0,ok1],quote_ts=now-60_000),expected)
                    self.assertEqual(proposal(rows,side,q,now=now,m1=[ok0,ok1],quote_ts=now-60_001),[])


if __name__=='__main__':
    unittest.main()
