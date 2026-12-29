"""No archive, network or ACTIVE PAPER state required."""
import os
import unittest
from dataclasses import replace
from research import ict_m15_frozen_calibration as r
from test_alfa_ict_block_entries import bars,mirror,STEP

class FrozenICTCalibration(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.alt_block,cls.alt_rev=r.build_variants()
 def test_confirmed_late_break_not_backdated_both_sides(self):
  xs=bars()
  xs[17]=replace(xs[17],high=105,close=104.5)
  xs[18]=replace(xs[18],open=104.5,high=105,low=103,close=104.2)
  for side in (1,-1):
   for n in (18,19,20):
    with self.subTest(side=side,n=n):
     d=xs[:n] if side==1 else mirror(xs[:n])
     now=d[-1].ts+STEP;q=103 if side==1 else 97
     quote={'bid':q,'ask':q,'quote_ts':now,'quote_valid':True}
     self.assertEqual(r.B0.detect({'M15':d},side,quote,.05,now),[])
     out=self.alt_block.detect({'M15':d},side,quote,.05,now)
     if n==18:self.assertEqual(out,[]);continue
     self.assertTrue(out)
     self.assertTrue(all(p['known_ms']==d[18].ts+STEP<=now for p in out))
     self.assertTrue(all(p['anchor_known_ms']<=p['known_ms'] for p in out))
     future=replace(d[-1],ts=now,high=190,low=10)
     self.assertEqual(out,self.alt_block.detect({'M15':d+[future]},side,quote,.05,now))
 def test_late_first_touch_still_rejected(self):
  xs=bars();xs[17]=replace(xs[17],high=105,close=104.5)
  # The original bar 18 already revisits proximal edge before pivot known.
  now=xs[18].ts+STEP;q={'bid':103,'ask':103,'quote_ts':now,'quote_valid':True}
  self.assertEqual(self.alt_block.detect({'M15':xs[:19]},1,q,.05,now),[])
 def test_exact_scope_and_fixed_thresholds(self):
  self.assertEqual(r.B0.DEPTH,self.alt_block.DEPTH)
  self.assertEqual(r.B0.LIMIT_DISTANCE,self.alt_block.LIMIT_DISTANCE)
  self.assertEqual(r.B0.MAX_AGE,self.alt_block.MAX_AGE)
  self.assertEqual((r.R0.WICK_SHARE,r.R0.WICK_BODY_RATIO),(0.60,2.0))
  self.assertEqual((self.alt_rev.WICK_SHARE,self.alt_rev.WICK_BODY_RATIO),(.50,1.5))
  self.assertEqual((r.R0.IMPULSE_MEDIAN_RANGE,r.R0.FLAG_IMPULSE_RATIO),(1.5,.70))
  self.assertEqual((self.alt_rev.IMPULSE_MEDIAN_RANGE,self.alt_rev.FLAG_IMPULSE_RATIO),(1.25,.85))
  self.assertEqual(r.R0.MAX_REST_GAP,self.alt_rev.MAX_REST_GAP)
  self.assertEqual(r.R0.BREAK_WAIT_BARS,self.alt_rev.BREAK_WAIT_BARS)
 def test_one_tick_fill_and_SL_first(self):
  now=1_800_000_000_000
  n=1141
  rows=[r.B(now+i*60_000,100.2,101.,100.,100.4,1.) for i in range(n)]
  c={'entry':100.,'risk':1.,'stop':99.,'tp':102.,'side':1,'entry_fee_rate':.0002,'exit_fee_rate':.0002,'entry_slip_rate':0.,'exit_slip_rate':.0001,'spread_cost_rate':.0004}
  z={'qty':4.5}
  def outcome(xs):return r.outcome(c,z,([x.ts for x in xs],xs),([],[]),now,.10)
  self.assertEqual(outcome(rows)['result'],'EXPIRED')
  rows[1]=rows[1]._replace(high=103.,low=98.9)
  o=outcome(rows)
  self.assertEqual(o['result'],'SL')
  self.assertEqual(o['fill'],now+2*60_000)
  self.assertLess(o['net'],0)
  rows[1]=rows[1]._replace(low=99.89)
  self.assertEqual(outcome(rows)['result'],'TIMEOUT') # same minute TP alone is not credited
 def test_financial_rules_and_zero_samples(self):
  c={'entry':100.,'risk':1.,'stop':99.,'tp':102.,'side':1,'entry_fee_rate':.0002,'exit_fee_rate':.0002,'entry_slip_rate':0.,'exit_slip_rate':.0001,'spread_cost_rate':.0004}
  z,why=r.money(c,.1,0.)
  self.assertIsNone(why)
  self.assertGreaterEqual(z['net_tp'],10.)
  self.assertLessEqual(z['risk_all'],7.5+1e-9)
  self.assertLessEqual(z['net_rr'],5.)
  self.assertEqual(r.money(dict(c,tp=101.6),.1,0.)[1],'GROSS_RR_BELOW_1_70')
  self.assertEqual(r.money(dict(c,tp=101.75,spread_cost_rate=.01),.1,0.)[1],'COST_R')
  empty=r.mkstats([])
  self.assertEqual(empty['fills'],0)
  self.assertIsNone(empty['WR']);self.assertIsNone(empty['PF']);self.assertIsNone(empty['EV']);self.assertIsNone(empty['MDD'])
 def test_purge(self):
  self.assertEqual(r.PURGE,19*3600000)
  self.assertAlmostEqual(sum(r.SPLIT_DAYS.values()),12.625)
  for (_,a,z),(_,b,_) in zip(r.SPLITS,r.SPLITS[1:]):self.assertEqual(b,z)

 def test_unknown_gap_fill_and_portfolio_do_not_assume_zero(self):
  now=1_800_000_000_000
  c={'entry':100.,'risk':1.,'stop':99.,'tp':102.,'side':1,'entry_fee_rate':.0002,'exit_fee_rate':.0002,'entry_slip_rate':0.,'exit_slip_rate':.0001,'spread_cost_rate':.0004}
  xs=[r.B(now+i*60000,100.2,101.,100.,100.4,1.) for i in range(1141)]
  xs[1]=r.B(xs[1].ts,98.9,100.2,98.7,99.6,1.)
  o=r.outcome(c,{'qty':4.5},([x.ts for x in xs],xs),([],[]),now,.10)
  self.assertEqual(o['result'],'UNKNOWN')
  self.assertNotIn('net',o)
  gap=dict(o,now=now,symbol='A',side=1,known=now,risk_all=6.,notional=100.)
  later=dict(gap,now=now+3600000,end=now+7200000,result='TP',net=10.,symbol='B')
  selected=r.portfolio([gap,later])
  self.assertEqual(selected,[gap])
  stats=r.mkstats(selected)
  self.assertEqual(stats['status'],'UNKNOWN')
  for k in ('fills','WR','PF','EV','net','MDD'):self.assertIsNone(stats[k])
