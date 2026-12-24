"""Offline primary-only adaptive leverage acceptance; no exchange calls/fills."""
import copy
import math
import unittest
from unittest.mock import patch

import test_alfa_runtime as fixtures
import mexc_profit_v168 as p
import mexc_multi_scanner as sc


class PrimaryAdaptiveLeverageTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.TwoRiskSlotsTests(methodName='runTest')
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.book=self.fx.book
        self.now=self.fx.NOW

    def candidate(self,sym='LINK_USDT',side=1,order='LIMIT',maxlev=10):
        c=self.fx.candidate(sym,side,order=order)
        c.update(stop=100.-side*.7,risk=.7,tp=100.+side*2.35,rr=2.35/.7,
            spread_cost_rate=0.)
        c['contract_spec']['maxLeverage']=maxlev
        self.fx.native_target(c)
        fields=c['liquidation_metadata']['fields']
        fields['riskLimitCustom'][0]['maxLeverage']=maxlev
        return c

    def test_new_primary_quantity_and_lowest_tied_leverage(self):
        c=self.candidate()
        before=copy.deepcopy(c)
        z=p.size(c,self.book,primary_final=True)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertGreater(z['v168_leverage'],5)
        self.assertLessEqual(z['v168_leverage'],10)
        self.assertGreaterEqual(z['v168_net_tp_usd'],10)
        self.assertGreaterEqual(z['v168_net_rr_usd'],1.93)
        self.assertLessEqual(z['v168_net_rr_usd'],5.)
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
        self.assertLessEqual(z['v168_reserved_margin_usd'],100)
        self.assertGreater(z['primary_liquidation_proof']['cushion_usdt'],0)
        variants=[p._size_at_leverage(copy.deepcopy(c),self.book,primary_final=True,selected_leverage=L)
                  for L in range(1,11)]
        eligible=[v for v in variants if v is not None]
        maximum=max(v['contracts'] for v in eligible)
        lowest=min(v['v168_leverage'] for v in eligible if v['contracts']==maximum)
        self.assertEqual((z['contracts'],z['v168_leverage']),(maximum,lowest))
        self.assertEqual(z,sc._cap_sizing(c,self.book,p.budget(self.book)))
        self.assertEqual(c,before)
        self.assertEqual(p.budget(self.book)['max_leverage'],10)
        self.assertEqual(p.reference_sizing(z)['v168_leverage'],5)
        self.assertEqual(p.reference_sizing(z)['max_leverage'],5)

    def test_shadow_legacy_and_reference_unchanged(self):
        c=self.candidate()
        legacy=p.size(copy.deepcopy(c),self.book,target10_override=False)
        with patch.object(p.independent_shadow,'current_policy',return_value='A'):
            shadow=p.size(copy.deepcopy(c),self.book,primary_final=True)
            self.assertEqual(p.budget(self.book)['max_leverage'],5)
        self.assertEqual(legacy,shadow)
        self.assertEqual(legacy['v168_leverage'],5)
        self.assertNotIn('primary_leverage_policy',legacy)
        research=p.size(copy.deepcopy(c),self.book,research=True)
        self.assertEqual(research['v168_leverage'],5)
        self.assertNotIn('primary_leverage_policy',research)

    def test_receipt_persists_and_bad_or_missing_proof_never_releases_slot(self):
        c=self.candidate()
        z=p.size(c,self.book,primary_final=True)
        a=self.fx.put(c,'PENDING_LIMIT',sizing=z)
        a['placed_ts']=self.now
        before=copy.deepcopy(self.book)
        risk,nom,margin=p.reservations(self.book,self.now)
        self.assertAlmostEqual(risk,z['portfolio_reserved_risk_usd'])
        self.assertAlmostEqual(nom,z['position_usdt'])
        self.assertAlmostEqual(margin,z['v168_reserved_margin_usd'])
        self.assertEqual(p.risk_slots(self.book,self.now)['free_slots'],1)
        # An opposite candidate's budget sees the real reserved margin and risk.
        second=self.candidate('SOL_USDT',-1)
        y=p.size(second,self.book,primary_final=True)
        if y is not None:
            self.assertLessEqual(y['v168_reserved_margin_usd']+margin,100.+1e-8)
            self.assertLessEqual(y['portfolio_reserved_risk_usd']+risk,15.+1e-8)
        self.assertEqual(self.book,before)
        # Same persisted proof remains valid on a later scanner cycle.
        self.assertEqual(p.exposure(a,self.now+120000),(risk,nom,margin))
        for bad in ('primary_liquidation_proof','primary_leverage_policy','v168_reserved_margin_usd','contracts'):
            broken=copy.deepcopy(a)
            broken['sizing'].pop(bad)
            self.assertEqual(p.exposure(broken,self.now),(math.inf,)*3)
        broken=copy.deepcopy(a)
        broken['sizing']['v168_leverage']=11
        self.assertEqual(p.exposure(broken,self.now),(math.inf,)*3)

    def test_historical_receipt_rejects_coordinated_partial_mutations(self):
        import json
        c=self.candidate();z=p.size(c,self.book,primary_final=True)
        a=self.fx.put(c,'PENDING_LIMIT',sizing=z);a['placed_ts']=self.now
        a=json.loads(json.dumps(a))
        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
        self.assertGreater(a['sizing']['v168_leverage'],5)
        def tamper_leverage(s):
            # #6 counterexample: adjust selected L, proof, reserve together.
            s['v168_leverage']=10 if s['v168_leverage']!=10 else 9
            s['primary_liquidation_proof']['selected_leverage']=s['v168_leverage']
            s['v168_reserved_margin_usd']=s['position_usdt']/s['v168_leverage']+s['v168_planned_loss_cost_usd']
        def tamper_imr(s):s['primary_liquidation_proof']['imr']=.9
        def inflate(s):
            s['primary_liquidation_proof']['stressed_equity_usdt']+=999
            s['primary_liquidation_proof']['cushion_usdt']+=999
        def tamper_witness(s):
            w=s['primary_leverage_witness'];w['candidate']['liquidation_mark']['fair_price']+=.5
            s['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        def missing_witness(s):s.pop('primary_leverage_witness')
        def altered_bare_margin(s):s['v168_margin_usd']*=.5
        def altered_q(s):s['contracts']+=1
        def bool_tier(s):s['primary_liquidation_proof']['tier']=True
        def float_clock(s):s['primary_liquidation_proof']['mark_ts']=float(s['primary_liquidation_proof']['mark_ts'])
        for change in (tamper_leverage,tamper_imr,inflate,tamper_witness,missing_witness,altered_bare_margin,altered_q,bool_tier,float_clock):
            with self.subTest(change=change.__name__):
                bad=copy.deepcopy(a);change(bad['sizing'])
                self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
                self.assertEqual(p.exposure(bad,self.now+120000),(math.inf,)*3)
        # A stale current market does not invalidate the original valid receipt.
        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
        self.assertAlmostEqual(p.exposure(a,self.now+86400000)[0],z['portfolio_reserved_risk_usd'])

    def test_rr_policy_bound_to_historical_receipt_not_current_cap(self):
        # New immutable receipt above old cap; no change to entry or TP.
        c=self.candidate()
        c.update(tp=c['entry']+2.7,rr=2.7/.7)
        self.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        z=p.size(c,self.book,primary_final=True)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertGreater(z['v168_net_rr_usd'],2.5)
        self.assertLessEqual(z['v168_net_rr_usd'],5.)
        a=self.fx.put(c,'PENDING_LIMIT',sizing=z);a['placed_ts']=self.now
        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
        self.assertEqual(a['sizing']['primary_leverage_witness']['max_net_rr'],5.)
        self.assertEqual(a['sizing']['primary_leverage_witness']['min_gross_rr'],2.)
        # A previous cap2.50 receipt cannot be reinterpreted under cap5.
        old=copy.deepcopy(a);w=old['sizing']['primary_leverage_witness'];w['max_net_rr']=2.5
        w.pop('funded_economics_policy');w.pop('min_funded_risk');w['candidate'].pop('v171_runner')
        old['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertFalse(p._valid_primary_leverage_record(old,old['sizing']))
        # Earlier no-cap legacy receipt retained its original minimum.
        legacy=copy.deepcopy(a);w=legacy['sizing']['primary_leverage_witness']
        w.pop('max_net_rr');w.pop('min_gross_rr')
        w.pop('funded_economics_policy');w.pop('min_funded_risk');w['candidate'].pop('v171_runner')
        legacy['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertTrue(p._valid_primary_leverage_record(legacy,legacy['sizing']))
        for bad in (1.93,2.5000001,5.0000001,True,'5.00'):
            x=copy.deepcopy(a);w=x['sizing']['primary_leverage_witness'];w['max_net_rr']=bad
            x['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
            self.assertFalse(p._valid_primary_leverage_record(x,x['sizing']))
        # Recreate a prior cap2.50 valid receipt with unchanged geometry and hash.
        book={'_v168_asof':self.now,'_v167_slots':self.book['_v167_slots']}
        c2=self.candidate('SOL_USDT')
        z2=p.size(c2,book,primary_final=True)
        self.assertIsNotNone(z2,c2.get('alpha_execution_reason'))
        self.assertLessEqual(z2['v168_net_rr_usd'],2.5)
        previous=self.fx.put(c2,'PENDING_LIMIT',sizing=z2);previous['placed_ts']=self.now
        w2=previous['sizing']['primary_leverage_witness'];w2['max_net_rr']=2.5
        w2.pop('funded_economics_policy');w2.pop('min_funded_risk');w2['candidate'].pop('v171_runner')
        previous['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w2)
        before=copy.deepcopy(previous)
        self.assertTrue(p._valid_primary_leverage_record(previous,previous['sizing']))
        self.assertEqual(previous,before)

    def funded_reference_fixture(self,order='LIMIT',*,distance=2.,gain=4.,maxvol=10000):
        # Mathematically exact synthetic native geometry/costs, never a market fill.
        c=self.fx.candidate('LINK_USDT',order=order)
        c.update(stop=100.-distance,risk=distance,tp=100.+gain,rr=gain/distance,
                 spread_cost_rate=.0001,entry_fee_rate=.0005,entry_slip_rate=.0005,
                 exit_fee_rate=.0005,exit_slip_rate=.0005,funding_rate=0.,v171_runner=True)
        c['contract_spec'].update(contractSize=1.,maxLeverage=10,maxVol=maxvol)
        if gain/distance>4.:
            c.update(target_kind='V1684_CONFIRMED_ZONE',model_schema=p.potential_schema('SMC_ORDER_BLOCK','EXT_80'))
        self.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        return c

    def test_primary_actual_economics_bypasses_only_reference_dollars(self):
        for order in ('MARKET','LIMIT'):
            with self.subTest(order=order):
                c=self.funded_reference_fixture(order)
                reference=copy.deepcopy(c)
                self.assertIsNone(p.size(reference,self.book,target10_override=False))
                self.assertEqual(reference['alpha_execution_reason'],'V171_NET_TP_LT_8')
                before=copy.deepcopy(c)
                preview=p.size(c,self.book)
                self.assertIsNotNone(preview,c.get('alpha_execution_reason'))
                self.assertTrue(p._primary_funded_preview_money_ok(c,preview))
                actual=p.size(c,self.book,primary_final=True)
                self.assertEqual(actual,preview)
                self.assertEqual(c,before)
                self.assertEqual(actual['reference_contracts'],2)
                self.assertAlmostEqual(actual['reference_planned_loss_usd'],4.6156)
                self.assertAlmostEqual(actual['reference_net_tp_usd'],7.368)
                self.assertEqual(actual['contracts'],3)
                self.assertAlmostEqual(actual['portfolio_reserved_risk_usd'],6.9234)
                self.assertAlmostEqual(actual['v168_net_tp_usd'],11.052)
                self.assertLessEqual(actual['v168_reserved_margin_usd'],100.)
                self.assertLessEqual(actual['v168_net_rr_usd'],5.)
                self.assertEqual(actual['primary_leverage_witness']['funded_economics_policy'],p.PRIMARY_FUNDED_ECONOMICS_POLICY)
                self.assertEqual(actual['primary_leverage_witness']['min_funded_risk'],4.5)
        c=self.funded_reference_fixture('LIMIT')
        z=p.size(c,self.book,primary_final=True)
        a=self.fx.put(c,'PENDING_LIMIT',sizing=z);a['placed_ts']=self.now
        self.assertLess(z['v168_net_tp_usd'],p.dna.minimum_tp(c)*p.recorded_scale(z))
        before=copy.deepcopy(a)
        self.assertIsNone(p.pending_policy_reason(a))
        self.assertTrue(p._valid_primary_leverage_record(a,z))
        self.assertEqual(a,before)
        old=copy.deepcopy(a);w=old['sizing']['primary_leverage_witness']
        w.pop('funded_economics_policy');w.pop('min_funded_risk');w['candidate'].pop('v171_runner')
        old['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertEqual(p.pending_policy_reason(old),'LIMIT_V168_POLICY_CHANGE')
        bad=copy.deepcopy(a);w=bad['sizing']['primary_leverage_witness'];w['min_funded_risk']=0.
        bad['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
        self.assertEqual(p.pending_policy_reason(bad),'LIMIT_V168_POLICY_CHANGE')

    def test_primary_actual_full_risk_and_liquidation_shrink_remain_binding(self):
        c=self.funded_reference_fixture(distance=.7,gain=2.35)
        old=copy.deepcopy(c)
        self.assertIsNone(p.size(old,self.book,target10_override=False))
        # The old reference full-risk may reject before the native funded size.
        self.assertIn(old['alpha_execution_reason'],('V171_FULL_RISK_UNAVAILABLE','V171_NET_TP_LT_8'))
        z=p.size(c,self.book,primary_final=True)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertLess(z['reference_planned_loss_usd'],4.5)
        self.assertGreaterEqual(z['portfolio_reserved_risk_usd'],4.5)
        self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
        low=self.funded_reference_fixture(distance=1.,gain=6.,maxvol=2)
        self.assertIsNone(p.size(low,self.book,primary_final=True))
        self.assertEqual(low['alpha_execution_reason'],'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE')
        # Recheck after a known venue quantity reduction: even if TP≥10, the
        # actual strict-risk requirement cannot be satisfied at the smaller qty.
        shrink=self.funded_reference_fixture(distance=1.3,gain=6.2)
        real_verify=p.liquidation.verify
        def capped(c,z,*args,**kw):
            if z['contracts']>2:return p.liquidation.RISK,None
            return real_verify(c,z,*args,**kw)
        with patch.object(p.liquidation,'verify',side_effect=capped):
            self.assertIsNone(p.size(shrink,self.book,primary_final=True))
        self.assertEqual(shrink['alpha_execution_reason'],'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE')

    def test_protected_high_leverage_releases_risk_not_margin_and_loss_of_confirmation(self):
        c=self.candidate()
        z=p.size(c,self.book,primary_final=True)
        a=self.fx.put(c,'PENDING_LIMIT',sizing=z);a['placed_ts']=self.now
        now=self.now+180000
        a.update(phase='OPEN',opened_ts=self.now+60000,stop_effective_ts=self.now+120000,
            processed_until_ts=now,stop=c['entry']+1.,be_armed=True,
            v168_checked_ts=now,v168_checked_quote_ts=now,v168_checked_quote=c['entry']+2.,
            funding_status=p.GOOD_FUND,funding_r=0.,quality='OBSERVED_M1')
        self.assertIsNotNone(p.locked_profit(a,now))
        risk,nom,margin=p.exposure(a,now)
        self.assertEqual(risk,0.)
        self.assertAlmostEqual(nom,z['position_usdt'])
        self.assertAlmostEqual(margin,z['v168_reserved_margin_usd'])
        a['v168_checked_ts']=now-120000
        risk2,nom2,margin2=p.exposure(a,now)
        self.assertGreaterEqual(risk2,z['portfolio_reserved_risk_usd'])
        self.assertEqual((nom2,margin2),(nom,margin))
        # Invalid persisted proof cannot claim protected status despite a fresh
        # otherwise-profitable stop; risk slots remain blocked.
        a['v168_checked_ts']=now
        a['sizing']['primary_liquidation_proof']['imr']=.9
        self.assertIsNone(p.locked_profit(a,now))
        self.assertEqual(p.risk_slots(self.book,now)['protected_count'],0)
        self.assertEqual(p.risk_slots(self.book,now)['unprotected_count'],1)
        self.assertEqual(p.risk_slots(self.book,now)['free_slots'],0)

    def test_venue_and_stale_proof_hold_before_native_admission(self):
        c=self.candidate(maxlev=7)
        z=p.size(c,self.book,primary_final=True)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertLessEqual(z['v168_leverage'],7)
        for kind in ('stale','missing','wrong_symbol'):
            c=self.candidate()
            if kind=='stale':c['liquidation_mark']['exchange_ts']=self.now-60001
            elif kind=='missing':c['liquidation_metadata']['fields'].pop('liquidationFeeRate')
            else:c['liquidation_mark']['symbol']='SOL_USDT'
            self.assertIsNone(p.size(c,self.book,primary_final=True))
            self.assertEqual(c.get('alpha_execution_reason'),'ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN')
        self.assertEqual(p.positions(self.book),[])

    def test_limit_volume_bound_never_applies_to_market(self):
        c=self.candidate(order='LIMIT');c['liquidation_metadata']['fields']['limitMaxVol']=500
        z=p.size(c,self.book,primary_final=True)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertEqual(z['contracts'],500)
        self.assertGreaterEqual(z['v168_net_tp_usd'],10)
        market=self.candidate(order='MARKET');market['liquidation_metadata']['fields']['limitMaxVol']=500
        w=p.size(market,self.book,primary_final=True)
        self.assertGreater(w['contracts'],500)
        self.assertGreaterEqual(w['v168_net_rr_usd'],1.93)
        self.assertLessEqual(w['v168_net_rr_usd'],5.)

    def test_frozen_ordi_legacy_reservation_unchanged(self):
        # Persisted 16:57, 3d5614ca..., immutable PAPER pending math; fixture only.
        a=dict(symbol='ORDI_USDT',phase='PENDING_LIMIT',side=-1,entry=2.198,
               initial_stop=2.245,stop=2.245,tp=2.086,risk=.04700000000000015,
               fee_rate=.0002,slippage_rate=.00005,entry_fee_rate=.0002,
               exit_fee_rate=.0002,entry_slip_rate=0.,exit_slip_rate=.0001,
               spread_cost_rate=.0006274795268426602,
               sizing=dict(v168_leverage=5,position_usdt=318.4902,
                           portfolio_reserved_risk_usd=7.496921913821681,
                           v168_funding_reserve_rate=.0006))
        self.book[p.slot('ORDI_USDT')+'_active']=a
        before=copy.deepcopy(a)
        with patch.object(p,'account_equity',return_value=(91.67,91.67)):
            risk,notional,margin=p.reservations(self.book,self.now)
            self.assertAlmostEqual(risk,7.496921913821681)
            self.assertAlmostEqual(notional,318.4902)
            self.assertAlmostEqual(margin,64.38466191382169)
            self.assertEqual(p.risk_slots(self.book,self.now)['free_slots'],1)
            c=self.candidate('LINK_USDT',1)
            z=p.size(c,self.book,primary_final=True)
            if z is not None:
                self.assertLessEqual(margin+z['v168_reserved_margin_usd'],91.67+1e-8)
                self.assertLessEqual(risk+z['portfolio_reserved_risk_usd'],15.+1e-8)
        self.assertEqual(a,before)


if __name__=='__main__':
    unittest.main()
