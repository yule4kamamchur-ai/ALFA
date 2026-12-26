"""Frozen, detached H1-continuation research fixtures (never live orders)."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import mexc_multi_scanner as sc
import atlas_intraday_trend_off as trend

NOW=1798106400000//900000*900000

def fixture(side=1, distance=.12):
    def bar(ts,o,h,l,c):
        return sc.Bar(ts,o,h,l,c,100.) if side==1 else sc.Bar(ts,200-o,200-l,200-h,200-c,100.)
    m5=[bar(NOW-(72-i)*300000,99.97,100.,99.65,99.90) for i in range(72)]
    m5[-20]=bar(m5[-20].ts,99.85,102.60,99.70,99.90)
    m5[-2]=bar(m5[-2].ts,99.90,100.30,99.88,100.22)
    m5[-1]=bar(m5[-1].ts,100.22,100.30,99.98,100.18)
    m1=[bar(NOW-(30-i)*60000,100.06,100.12,100.03,100.08) for i in range(30)]
    m1[-3]=bar(m1[-3].ts,100.08,100.12,99.99,100.04)
    m1[-2]=bar(m1[-2].ts,100.04,100.11,100.02,100.08)
    m1[-1]=bar(m1[-1].ts,100.08,100.22,100.05,100.18)
    m15=[bar(NOW-(80-i)*900000,90+i*.1,90.2+i*.1,89.9+i*.1,90.15+i*.1) for i in range(80)]
    q=100+side*distance
    base=dict(symbol='SUI_USDT',tick=.01,quote_ts=NOW,quote_valid=True,
              bid=round(q-(.01 if side==1 else 0),2),ask=round(q+(.01 if side==-1 else 0),2))
    residual=dict(asof=NOW,z30=.2*side,z60=.3*side,z240=.4*side,turn=.1*side)
    return base,(m1,m5,m15),dict(residual=residual),sc.instrument_spec('SUI_USDT')

class H1TrendOFF(unittest.TestCase):
    def invoke(self,side=1,distance=.12,**kw):
        b,s,c,sp=fixture(side,distance)
        return trend.nominate(b,s,c,NOW,{},sp,**kw)

    def test_off_and_explicit_mark(self):
        self.assertEqual(self.invoke(),[])
        for flag in (1,'true',None):
            self.assertEqual(self.invoke(enabled=flag),[])
        self.assertEqual(len(self.invoke(enabled=True)),1)

    def test_long_short_market_limit_and_unchanged_rules(self):
        for side in (1,-1):
            for distance,order in ((.12,'MARKET'),(.25,'LIMIT')):
                with self.subTest(side=side,order=order):
                    b,s,c,sp=fixture(side,distance)
                    before=deepcopy((b,s,c,sp))
                    x=trend.nominate(b,s,c,NOW,{},sp,enabled=True)[0]
                    self.assertEqual((x['side'],x['order_type'],x['mode']),(side,order,'RESEARCH_ONLY'))
                    self.assertEqual(x['model'],trend.MODEL)
                    self.assertEqual(x['status'],'RESEARCH_ONLY')
                    self.assertGreaterEqual(x['rr'],2)
                    self.assertLessEqual(x['rr'],3.5)
                    self.assertGreaterEqual(x['risk'],x['entry']*.008-1e-9)
                    self.assertLessEqual(x['risk'],x['entry']*.016+1e-9)
                    self.assertEqual(x['tp'],102.6 if side==1 else 97.4)
                    self.assertFalse(x['tp1_enabled'])
                    self.assertEqual(x['partial_pct'],0.)
                    self.assertEqual(x['limit_ttl_min'],15)
                    self.assertTrue(x['alpha_limit_strict'])
                    self.assertEqual(x['entry'],100. if order=='LIMIT' else b['ask' if side==1 else 'bid'])
                    self.assertTrue(trend.verify(x,b,s,c,NOW,{},sp,enabled=True))
                    self.assertEqual((b,s,c,sp),before)
                    import atlas_intraday as active
                    self.assertFalse(active.marked(x))
                    self.assertFalse(active.verified(x,NOW))

    def test_no_lookahead_and_receipt_tamper(self):
        b,s,c,sp=fixture()
        x=trend.nominate(b,s,c,NOW,{},sp,enabled=True)[0]
        s[0].append(sc.Bar(NOW,100,1000,1,1000,100))
        s[1].append(sc.Bar(NOW,100,1000,1,1000,100))
        s[2].append(sc.Bar(NOW,100,1000,1,1000,100))
        self.assertEqual([x],trend.nominate(b,s,c,NOW,{},sp,enabled=True))
        for field,value in [('entry',100.01),('tp',105.),('stop',98.),('receipt_digest','x'),
                            ('signal_event_key','foreign'),('status','READY')]:
            self.assertFalse(trend.verify(dict(x,**{field:value}),b,s,c,NOW,{},sp,enabled=True))
        self.assertFalse(trend.verify(x,b,s,c,NOW,{},sp))
        self.assertEqual([],trend.nominate(b,s,c,NOW,{x['signal_id']:NOW},sp,enabled=True))
        self.assertEqual([],trend.nominate(b,s,c,NOW,{x['signal_event_key']:NOW},sp,enabled=True))

    def test_trend_neutral_opposite_missing_residual(self):
        b,s,c,sp=fixture()
        # Native market_frame M15 unavailable, neutral or opposite fails closed.
        self.assertEqual([],trend.nominate(b,s[:2]+([],),c,NOW,{},sp,enabled=True))
        neutral=[sc.Bar(r.ts,100,100.1,99.9,100,100) for r in s[2]]
        self.assertEqual([],trend.nominate(b,s[:2]+(neutral,),c,NOW,{},sp,enabled=True))
        opp=fixture(-1)[1][2]
        self.assertEqual([],trend.nominate(b,s[:2]+(opp,),c,NOW,{},sp,enabled=True))
        self.assertEqual([],trend.nominate(b,s,{},NOW,{},sp,enabled=True))
        conflict=dict(c['residual'],z60=-1,z240=-1)
        self.assertEqual([],trend.nominate(b,s,dict(residual=conflict),NOW,{},sp,enabled=True))

    def test_causal_breakout_retest_gaps_and_quote(self):
        b,s,c,sp=fixture()
        for k in ('future','stale','invalid'):
            q=dict(b,quote_ts=NOW+1 if k=='future' else NOW-60001 if k=='stale' else NOW,
                   quote_valid=k!='invalid')
            self.assertEqual([],trend.nominate(q,s,c,NOW,{},sp,enabled=True))
        for frame in (0,1):
            alt=deepcopy(s)
            del alt[frame][-3]
            self.assertEqual([],trend.nominate(b,alt,c,NOW,{},sp,enabled=True))
        no_break=deepcopy(s)
        br=no_break[1][-2]
        no_break[1][-2]=sc.Bar(br.ts,99.9,100,99.8,99.9,100)
        self.assertEqual([],trend.nominate(b,no_break,c,NOW,{},sp,enabled=True))
        no_retest=deepcopy(s)
        for i in (-4,-3,-2):
            r=no_retest[0][i]
            no_retest[0][i]=sc.Bar(r.ts,100.15,100.2,100.14,100.18,100)
        self.assertEqual([],trend.nominate(b,no_retest,c,NOW,{},sp,enabled=True))

    def test_native_sizing_fixture_no_admission(self):
        # The existing synthetic witness helper provides *fixture* target provenance
        # and native costs/liquidation inputs only for an isolated size() call.
        import alfa_runtime as runtime
        import test_alfa_runtime as stock
        import mexc_profit_v168 as engine
        import os
        with patch.dict(os.environ):
            runtime._paper_environment()
            b,s,c,sp=fixture(1,.12)
            row=trend.nominate(b,s,c,NOW,{},sp,enabled=True)[0]
            fx=stock.TwoRiskSlotsTests(methodName='runTest')
            fx.NOW=NOW
            fx.setUp()
            try:
                native=fx.candidate('SUI_USDT')
                native.update({k:row[k] for k in ('entry','stop','tp','risk','rr','tick','side','order_type','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','fee_rate','slippage_rate','spread_cost_rate')})
                native['funding_rate']=0.
                fx.native_target(native)
                book_before=deepcopy(fx.book)
                result=engine.size(native,fx.book,primary_final=True)
                self.assertIsNotNone(result,native.get('alpha_execution_reason'))
                self.assertLessEqual(result['portfolio_reserved_risk_usd'],7.5)
                self.assertLessEqual(result['v168_leverage'],10)
                self.assertGreaterEqual(result['v168_net_tp_usd'],10)
                self.assertEqual(fx.book,book_before)
                self.assertEqual(row['status'],'RESEARCH_ONLY')
            finally:
                fx.doCleanups()

if __name__=='__main__':
    unittest.main()

