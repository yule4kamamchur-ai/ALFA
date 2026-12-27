import unittest
from copy import deepcopy
from unittest.mock import patch
import atlas_intraday as pilot
import atlas_requote as rq
import alfa_jit_depth_refresh as jit
import alfa_alt_trend_pilot as trend
import mexc_profit_v168 as p
import test_atlas_coexist_jit_deals as samples
NOW=samples.NOW


class Requote(unittest.TestCase):
    def run_case(self,order='MARKET',side=1,delta=.01,missing=False,change=None):
        fx=samples.LegacyTargetedDeals(methodName='runTest')
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        from test_alfa_alt_trend_pilot import candidate,frame
        from alfa_alt_trend_research import trend_verdict,STEP
        fx.fx.now=fx.fx.fx.NOW=NOW
        fx.fx.fx.book['_v168_asof']=NOW
        c=fx.fx.candidate(order,side=side)
        f=frame(side,side);f['asof']=NOW//STEP*STEP
        ctx=candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context']
        ctx['residual']['asof']=f['asof']
        ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
        c['v178_context']=ctx
        trend.annotate_pass(c,NOW)
        original=deepcopy(c)
        bid,ask=round(c['bid']+side*delta,2),round(c['ask']+side*delta,2)
        tape={'success':True,'data':[dict(t=NOW+50,T=1 if side==1 else 2,M=2,p=100.,v=1.)]}
        depth=fx.fx.payload(c,ts=NOW+100,bid=bid,ask=ask)
        ticker=dict(timestamp=NOW+250,symbol=c['symbol'],bid1=bid,ask1=ask,
                    lastPrice=bid,fairPrice=(bid+ask)/2)
        if change:change(ticker)
        calls=[]
        class Session:
            def can_request(self):return True
            def fetch_jit(self,url,**kwargs):
                calls.append(url)
                if 'ticker' in url:
                    if not kwargs['authorize']():raise PermissionError()
                    return {'success':True,'data':[ticker]}
                return tape if 'deals' in url else depth
            fetch_jit_scoped=fetch_jit
        old=fx.fx.old(c)
        if missing:
            for k in jit.TRADE_FIELDS:old.pop(k,None)
        book=deepcopy(fx.fx.fx.book)
        scope=fx.scope(c,book=book)
        token=pilot._SCOPE.set(scope)
        try:
            cycle=jit.Cycle(rq.Capture(Session()),NOW,clock=lambda:NOW+300,
                            jit_deals_refresh=True,candidate_authority=pilot.legacy_deals_authorized)
            selected,book,rejected=fx.fx.invoke(c,cycle,book=book,old=old,clock=NOW+310)
            return selected,book,original,c,cycle.report(),calls
        finally:
            pilot._SCOPE.reset(token)

    def test_moved_native_quote(self):
        for side in (1,-1):
            for order in ('MARKET','LIMIT'):
                for missing in (False,True):
                    with self.subTest(side=side,order=order,missing=missing):
                        sel,book,old,c,report,calls=self.run_case(order,side,missing=missing)
                        self.assertTrue(sel,report)
                        a,=p.positions(book)
                        self.assertEqual(a['entry'],100+side*.01 if order=='MARKET' else 100)
                        self.assertEqual((a['stop'],a['tp']),(old['stop'],old['tp']))
                        self.assertAlmostEqual(a['risk'],abs(a['stop']-a['entry']))
                        self.assertGreaterEqual(a['rr'],2)
                        z=a['sizing']
                        self.assertGreaterEqual(z['v168_net_tp_usd'],10)
                        self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
                        self.assertLessEqual(z['v168_leverage'],10)
                        self.assertTrue(p._valid_primary_leverage_record(a,z))
                        self.assertEqual(len(calls),2+int(missing))
                        if order=='LIMIT':self.assertEqual(a['expires_ts']-a['placed_ts'],900000)

    def test_refusals_do_not_consume(self):
        for kw in [dict(delta=.7),dict(order='LIMIT',delta=-.02),
                   dict(change=lambda t:t.update(bid1=95.)),
                   dict(change=lambda t:t.update(timestamp=NOW-4000)),
                   dict(change=lambda t:t.pop('fairPrice')),
                   dict(change=lambda t:t.update(timestamp=NOW+10000)),
                   dict(change=lambda t:t.update(fundingRate=.1)),
                   dict(change=lambda t:t.update(symbol='BTC_USDT'))]:
            with self.subTest(kw=kw):
                sel,book,old,c,report,calls=self.run_case(**kw)
                self.assertFalse(sel)
                self.assertEqual(len(calls),2)
                self.assertEqual(old['entry'],c['entry'])
                self.assertFalse(book.get('consumed_signals'))
                self.assertFalse(p.positions(book))

    def test_one_tick_boundary(self):
        for side in (1,-1):
            sel,book,old,c,report,calls=self.run_case('LIMIT',side,delta=-.01)
            self.assertTrue(sel,report)
            a,=p.positions(book)
            self.assertEqual(a['entry'],old['entry'])
            self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
            self.assertTrue(a['alpha_limit_strict'])

    def test_unfunded_and_category_recheck_fail_closed(self):
        with patch.object(p,'_cat_a_admit_check',side_effect=[(True,None),(False,None)]):
            sel,book,old,c,report,calls=self.run_case()
            self.assertFalse(sel)
            self.assertEqual(report['jit_records'][0]['requote_reject'],'CATEGORY_A')
            self.assertFalse(p.positions(book))
        with patch.object(p,'reservations',return_value=(14.99,0.,0.)):
            # An old nominal approval cannot reserve over the live cap.
            self.assertRaises(ValueError,rq._fund,dict(old),{'_v168_asof':NOW,'_v167_slots':[]},
                              p.budget({'_v168_asof':NOW,'_v167_slots':[]}),NOW)

    def test_unchanged_no_new_request(self):
        sel,book,old,c,report,calls=self.run_case(delta=0)
        self.assertTrue(sel,report)
        self.assertEqual(len(calls),1)

class RequoteRiskBoundaries(unittest.TestCase):
    def test_money_limits_before_category(self):
        valid = dict(portfolio_reserved_risk_usd=7.5, v168_net_tp_usd=10.,
                     v168_net_rr_usd=5., v168_leverage=10)
        for key, value in [('portfolio_reserved_risk_usd', 7.5001),
                           ('v168_net_tp_usd', 9.9999),
                           ('v168_net_rr_usd', 5.0001), ('v168_leverage', 11),
                           (None, None)]:
            with self.subTest(key=key), patch.object(p, 'size', return_value={
                    **valid, **({key: value} if key else {})}), patch.object(
                    p, '_primary_funded_preview_money_ok', return_value=True), patch.object(
                    p, 'reservations', return_value=(7.5001 if key is None else 0,)), patch.object(
                    p, '_cat_a_admit_check') as category:
                with self.assertRaisesRegex(ValueError, 'MONEY'):
                    rq._fund({}, {}, {}, NOW)
                category.assert_not_called()
