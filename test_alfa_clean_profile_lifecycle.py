"""Clean-profile runner: causal, funded protection; historical OFF parity."""
import unittest
from copy import deepcopy
import mexc_lifecycle as lc
from mexc_opportunity import cost_r

STEP=60000
START=1200000
E=100.0
D=2.0
TICK=.01

def active(side=1,clean=True):
    a=dict(symbol='APT_USDT',phase='OPEN',order_type='MARKET',side=side,entry=E,
        stop=E-side*D,initial_stop=E-side*D,risk=D,tp=E+side*3*D,
        opened_ts=START,processed_until_ts=START,stop_effective_ts=START,
        tick=TICK,peak_r=0.,v171_runner=True,quality='OBSERVED_M1',
        fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0002,
        v168_funding_reserve_rate=.0006,be_armed=False,tp1_enabled=False)
    if clean:a['clean_profile']='ALFA_CLEAN_PROFILE_V1'
    return a

def bar(ts,side,o,h,l,c):
    ps=[E+side*i for i in (o,h,l,c)]
    return dict(t=ts//1000,o=ps[0],h=max(ps[1],ps[2]),l=min(ps[1],ps[2]),c=ps[3])

def item(side,bars,events=(),**kw):
    return dict(symbol='APT_USDT',tick=TICK,candles_1m=bars,
                quote_valid=False,funding_events=list(events),**kw)

def run(a,item,now):
    return lc.advance(a,item,now,round_price=lambda p,t:round(p/t)*t)

def costs(a,price,funding_r):
    return cost_r(a,price,partial=False)*D+.0004*max(E,price)+.0006*E+max(0,funding_r)*D

class CleanProfileProtection(unittest.TestCase):
    def test_causal_clean_be_both_sides(self):
        for s in (1,-1):
            a=active(s); i=item(s,[bar(START,s,0,2.2,-.3,2.1)],
                [{'settleTime':START+STEP,'fundingRate':s*.004}])
            self.assertIsNone(run(a,i,START+STEP))
            d=s*(a['stop']-E)
            self.assertGreaterEqual(d+.000000001,costs(a,a['stop'],s*(s*.004)*(E+s*2.1)/D))
            self.assertEqual(a['trail_reason'],'V171_BE_1R')
            self.assertFalse(a.get('v171_locked',False))
            self.assertEqual(a['be_trigger_reasons'],['V171_BE_1R'])
            # Next bar adverse gap counts actual gap and genuine BE, not a profit lock.
            stop=a['stop']; p=stop-s*.2
            j=item(s,[bar(START+STEP,s,s*(p-E),s*(p-E)+.1,s*(p-E)-.2,s*(p-E))])
            out=run(a,j,START+2*STEP)
            self.assertEqual(out['reason'],'BE_STOP')
            self.assertAlmostEqual(out['exit'],p)
    def test_future_settlement_and_cached_future_never_affect_earlier_move(self):
        for s in (1,-1):
            a=active(s); b=deepcopy(a)
            future=START+3*STEP
            a['funding_settlements']={str(future):5.}
            a['funding_r']=5.
            bars=[bar(START,s,0,2.2,-.3,2.1)]
            self.assertIsNone(run(a,item(s,bars,[{'settleTime':future,'fundingRate':s*.1}]),START+STEP))
            self.assertIsNone(run(b,item(s,bars),START+STEP))
            self.assertEqual(a['stop'],b['stop'])
            self.assertEqual(a['funding_settlements'],{str(future):5.})
    def test_missing_funding_preserves_prior_stop(self):
        for s in (1,-1):
            a=active(s)
            i=item(s,[bar(START,s,0,2.2,-.3,2.1)],funding_history_incomplete=True)
            self.assertIsNone(run(a,i,START+STEP))
            self.assertEqual(a['stop'],a['initial_stop'])
            self.assertFalse(a['be_armed'])
    def test_real_profit_lock_and_old_label_parity(self):
        for s in (1,-1):
            a=active(s); b=active(s,False)
            first=item(s,[bar(START,s,0,3.4,-.2,3.2)])
            self.assertIsNone(run(a,first,START+STEP))
            self.assertTrue(a['v171_locked'])
            self.assertIn('V171_PROFIT_LOCK_RUNNER',a['be_trigger_reasons'])
            # Crossing only on next closed bar must be tagged as actual lock.
            p=a['stop']-s*.01
            out=run(a,item(s,[bar(START+STEP,s,s*(p-E),s*(p-E)+.1,s*(p-E)-.1,s*(p-E))]),START+2*STEP)
            self.assertEqual(out['reason'],'PROFIT_LOCK_STOP')
            self.assertIsNone(run(b,item(s,[bar(START,s,0,2.2,-.2,2.1)]),START+STEP))
            p=b['stop']-s*.01
            out=run(b,item(s,[bar(START+STEP,s,s*(p-E),s*(p-E)+.1,s*(p-E)-.1,s*(p-E))]),START+2*STEP)
            self.assertEqual(out['reason'],'PROFIT_LOCK_STOP') # frozen legacy
    def test_wick_lock_falls_back_to_clean_be_then_locks(self):
        for s in (1,-1):
            a=active(s)
            # The +1.5R wick retraces under the +0.4R lock, but there is
            # still executable room for a clean BE stop. No retroactive fill.
            self.assertIsNone(run(a,item(s,[bar(START,s,0,3.4,-.2,.6)]),START+STEP))
            self.assertEqual(a['trail_reason'],'V171_BE_1R')
            self.assertFalse(a.get('v171_locked',False))
            self.assertEqual(a['be_trigger_reasons'],['V171_BE_1R'])
            self.assertIsNone(run(a,item(s,[bar(START+STEP,s,.6,3.5,.5,3.2)]),START+2*STEP))
            self.assertTrue(a['v171_locked'])
            self.assertEqual(a['be_trigger_reasons'],['V171_BE_1R','V171_PROFIT_LOCK_RUNNER'])
            # Repeated observations do not duplicate reasons or change stops retroactively.
            stop=a['stop']
            self.assertIsNone(run(a,item(s,[bar(START+STEP,s,.6,3.5,.5,3.2)]),START+2*STEP))
            self.assertEqual(a['stop'],stop)
            self.assertEqual(a['be_trigger_reasons'],['V171_BE_1R','V171_PROFIT_LOCK_RUNNER'])
