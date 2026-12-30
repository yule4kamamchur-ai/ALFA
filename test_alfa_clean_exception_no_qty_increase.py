"""New admissions only: the all-in cost exception must not increase quantity."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch
import alfa_clean_profile as clean
import alfa_high_freq_paper as hf
import alfa_hf_funded_margin as margin
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import atlas_requote as rq
import test_alfa_clean_rr_policy as fixtures
import test_alfa_hf_funded_margin_native as hf_fixtures

FLAG='ALFA_CLEAN_NO_EXCEPTION_QTY_INCREASE'
ENV={'ALFA_CLEAN_ECONOMICS_V2':'true',FLAG:'false'}

class ExceptionNoIncrease(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.CleanRRPolicy(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.book=self.fx.book;self.now=self.fx.now

    def test_strict_qty_shortfall_new_admission_and_direct_tier(self):
        for side in (1,-1):
            for order in ('LIMIT','MARKET'):
                c=self.fx.candidate(side)
                c['order_type']=order
                self.fx.fx.fx.fx.native_target(c)
                c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
                with clean.cycle(True),patch.dict(os.environ,ENV):
                    old=p.size(deepcopy(c),self.book,primary_final=True)
                    self.assertIsNotNone(old,(side,order))
                    proof=old['primary_leverage_witness']['risk_exception']
                    self.assertLess(proof['strict_contracts'],old['contracts'])
                    self.assertLess(proof['strict_net_tp_usd'],10.)
                    self.assertGreater(old['portfolio_reserved_risk_usd'],7.5)
                    with patch.dict(os.environ,{FLAG:'true'}):
                        for final in (False,True):
                            candidate=deepcopy(c)
                            self.assertIsNone(p.size(candidate,self.book,primary_final=final))
                            self.assertEqual(candidate['alpha_execution_reason'],'ALFA_PRIMARY_NET_TP_LT_10')
                        candidate=deepcopy(c)
                        self.assertIsNone(p._size_at_leverage(candidate,self.book,primary_final=True,
                            selected_leverage=old['v168_leverage'],clean_tier='EXCEPTION'))
                        self.assertEqual(candidate['alpha_execution_reason'],'ALFA_CLEAN_EXCEPTION_QTY_INCREASE_FORBIDDEN')
                        self.assertIsNone(sc._cap_sizing(deepcopy(c),self.book,p.budget(self.book)))
                    self.assertEqual(old,p.size(deepcopy(c),self.book,primary_final=True))

    def test_ordinary_strict_success_and_retained_witness(self):
        with clean.cycle(True),patch.dict(os.environ,ENV):
            good=self.fx.candidate(gain=3.0)
            old=p.size(deepcopy(good),self.book,primary_final=True)
            self.assertIsNotNone(old)
            self.assertLessEqual(old['portfolio_reserved_risk_usd'],7.5)
            c=self.fx.candidate()
            z=p.size(c,self.book,primary_final=True)
            a=self.fx.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z)
            a.update(placed_ts=self.now,clean_profile=clean.PROFILE)
            saved=deepcopy(a)
            exposure=p.reservations(self.book,self.now)
            with patch.dict(os.environ,{FLAG:'true'}):
                self.assertTrue(p._valid_primary_leverage_record(a,z))
                self.assertIsNone(p.pending_policy_reason(a))
                self.assertEqual(exposure,p.reservations(self.book,self.now))
                self.assertEqual(saved,a)
                self.assertFalse(p._primary_funded_preview_money_ok(c,z))
                self.book[p.slot(c['symbol'])+'_active']=None
                self.assertEqual(old,p.size(deepcopy(good),self.book,primary_final=True))

    def test_refreshed_final_shared_by_standard_and_plan_b(self):
        c=self.fx.candidate()
        c.update(order_type='LIMIT',alpha_limit_strict=True,limit_ttl_min=15,
                 quote_ts=self.now,v168_tp_band='BASE',signal_event_key='fixture-event')
        self.fx.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        snap={'best_bid':100.01,'best_ask':100.02}
        ticker=dict(timestamp=self.now+1,symbol=c['symbol'],bid1=100.01,ask1=100.02,
                    lastPrice=100.01,fairPrice=100.02)
        with clean.cycle(True),patch.dict(os.environ,ENV),patch.object(rq.jit,'_fresh_quote',return_value=True):
            fresh=rq._geometry(c,snap,ticker,self.now+1)
            with patch.object(p,'_cat_a_admit_check',return_value=(True,None)) as category,patch.object(p,'is_quiet_hours',return_value=False):
                z=rq._fund(deepcopy(fresh),self.book,p.budget(self.book),self.now+1)
                self.assertGreater(z['portfolio_reserved_risk_usd'],7.5)
                category.reset_mock()
                with patch.dict(os.environ,{FLAG:'true'}):
                    with self.assertRaisesRegex(ValueError,'SIZING'):
                        rq._fund(deepcopy(fresh),self.book,p.budget(self.book),self.now+1)
                    category.assert_not_called()

    def test_native_registered_hf_full_margin_retry_is_blocked(self):
        f=hf_fixtures.FundedMarginNativeTests(methodName='runTest');f.setUp()
        self.addCleanup(f.doCleanups)
        env={**ENV,'HIGH_FREQ_PAPER':'true',margin.FLAG:'true'}
        for side in (1,-1):
            with patch.dict(os.environ,env),clean.cycle(True),hf.cycle(True):
                c=f.candidate(side)
                z=p.size(deepcopy(c),f.book,primary_final=True)
                self.assertIsNotNone(z)
                self.assertGreater(z['portfolio_reserved_risk_usd'],7.5)
                with patch.dict(os.environ,{FLAG:'true'}):
                    candidate=deepcopy(c)
                    self.assertIsNone(sc._cap_sizing(candidate,f.book,p.budget(f.book)))
                    self.assertEqual(candidate['alpha_execution_reason'],'ALFA_PRIMARY_NET_TP_LT_10')

if __name__=='__main__':unittest.main()
