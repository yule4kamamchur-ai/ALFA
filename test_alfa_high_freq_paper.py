import os
import unittest
from copy import deepcopy
from unittest.mock import patch
import alfa_clean_profile as clean
import mexc_asset_dna_v171 as dna
import mexc_potential_v1684 as potential
import mexc_signal_gate_v176 as gate
from test_alfa_clean_structural import candidate
from test_dna_limit_reachability import fixture,bar

class HighFreqTests(unittest.TestCase):
    def test_micro_before_merge_both_sides(self):
        n=1800000000000
        for side in (-1,1):
            c=candidate(side)
            def z(p):
                return dict(side=-side,low=p if side==1 else p-.1,high=p+.1 if side==1 else p,step=900000,known=n-900000,kind='FVG',touches=0)
            zones=[z(100+side*.3),z(100+side*.4),z(100+side*2)]
            original=deepcopy((c,zones))
            self.assertEqual(potential.levels(c,([],[],[],[],[]),n,zones,clean_primary=True,high_freq=True)[0]['tp'],100+side*.4)
            self.assertEqual((c,zones),original)
            self.assertEqual(potential.levels(c,([],[],[],[],[]),n,zones,clean_primary=True)[0]['tp'],100+side*.3)

    def test_market_never_displaces(self):
        c,series,z,n=fixture(side=1,zone=True)
        c.update(order_type='MARKET',status='READY',rejection_codes=[])
        self.assertEqual(dna.displaced(c,series,z,n,clean_primary=True,high_freq=True)[0],[])

    def test_scope_requires_authorized_cycle(self):
        import alfa_high_freq_paper as hf
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}):
            self.assertFalse(hf.active())
            with clean.cycle(True):
                self.assertFalse(hf.active())
                with hf.cycle(True):self.assertTrue(hf.active())
                self.assertFalse(hf.active())
            with clean.cycle(True,drain=True),hf.cycle(True):self.assertFalse(hf.active())
        self.assertFalse(hf.active())

    def test_limit_distance_exact(self):
        import alfa_high_freq_paper as hf
        for s in (-1,1):
            c=dict(side=s,order_type='LIMIT',tick=.01,bid=100.,ask=100.,entry=100.-s)
            self.assertTrue(hf.resting(c))
            c['entry']=100.-s*1.01
            self.assertFalse(hf.resting(c))
            c['entry']=100.
            self.assertFalse(hf.resting(c))

    def test_m15_native_market_prefix_and_order(self):
        import alfa_high_freq_paper as hf
        now=1800000000000
        for side in (-1,1):
            c=candidate(side)
            c.update(status='READY',rejection_codes=[],entry=100.,stop=100.-side*.5,
                     structural_stop=100.-side*.5,ask=100. if side==1 else 100.01,
                     bid=99.99 if side==1 else 100.,signal_id='fixture',signal_event_key='fixture-event')
            five=[bar(now-(20-i)*300000,100.,100.1,99.9,100.) for i in range(20)]
            m15=[bar(now-(20-i)*900000,100.,100.7 if side==-1 and i==10 else 100.1,
                     99.3 if side==1 and i==10 else 99.9,100.) for i in range(20)]
            series=([],five,m15,[],[])
            saved=deepcopy((c,series))
            self.assertIsNone(dna.market_variant_reason(c,series,now,clean_primary=True)[0])
            x,why=dna.market_variant_reason(c,series,now,clean_primary=True,high_freq=True)
            self.assertIsNotNone(x,why)
            self.assertEqual(x['order_type'],'MARKET')
            self.assertTrue(.006<=x['risk']/x['entry']<.012)
            self.assertEqual(x[hf.KEY]['anchor_tf'],'M15')
            self.assertEqual(x[hf.KEY]['anchor_known'],m15[10].ts+2700000)
            future=bar(now,100.,101.,99.,100.)
            self.assertEqual(x,dna.market_variant_reason(c,([],five,m15+[future],[],[]),now,clean_primary=True,high_freq=True)[0])
            self.assertEqual((c,series),saved)
            self.assertFalse(hf.registered(x))
            broken=m15[:-1]
            self.assertIsNone(dna.market_variant_reason(c,([],five,broken,[],[]),now,clean_primary=True,high_freq=True)[0])

    def test_m15_gap_after_pivot_before_recent_tail(self):
        now=1800000000000
        for side in (-1,1):
            c=candidate(side)
            c.update(status='READY',rejection_codes=[],entry=100.,stop=100.-side*.5,
                     structural_stop=100.-side*.5,ask=100. if side==1 else 100.01,
                     bid=99.99 if side==1 else 100.,signal_id='fixture',signal_event_key='fixture-event')
            five=[bar(now-(20-i)*300000,100.,100.1,99.9,100.) for i in range(20)]
            m15=[bar(now-(30-i)*900000,100.,100.9 if side==-1 and i==6 else 100.1,
                     99.1 if side==1 and i==6 else 99.9,100.) for i in range(30)]
            full=([],five,m15,[],[]);gap=([],five,m15[:12]+m15[13:],[],[])
            self.assertIsNotNone(dna.market_variant_reason(c,full,now,clean_primary=True,high_freq=True)[0])
            self.assertEqual(dna.market_variant_reason(c,gap,now,clean_primary=True,high_freq=True),(None,'HIGH_FREQ_M15_HISTORY_GAP'))
            z=dict(side=side,low=99.8 if side==1 else 100.1,high=99.9 if side==1 else 100.2,
                   known=now-900000,kind='FVG')
            c.update(order_type='LIMIT',v1686_zone=z)
            self.assertTrue(dna.displaced(c,full,[z],now,clean_primary=True,high_freq=True)[0])
            self.assertEqual(dna.displaced(c,gap,[z],now,clean_primary=True,high_freq=True),([], 'HIGH_FREQ_M15_HISTORY_GAP'))

    def test_barrier_calculation_is_observation_free(self):
        n=1800000000000;c=candidate(1)
        zones=[dict(side=-1,low=v,high=v+.1,step=900000,known=n-900000,kind='FVG',touches=0)
               for v in (100.3,100.4,102.)]
        with patch.object(potential.alt_receipts,'zone_level') as observed,patch.object(potential.clean_diag,'target_source_zone') as diag:
            rows=potential.levels(c,([],[],[],[],[]),n,zones,clean_primary=True,high_freq=True)
        self.assertEqual(rows[0]['tp'],100.4)
        self.assertEqual(observed.call_count,2);self.assertEqual(diag.call_count,2)

    def test_cancel_profile_attribution_does_not_modify_existing_active(self):
        import mexc_pending_priority as pending
        a=dict(symbol='LINK_USDT',side=1,entry_profile='HIGH_FREQ_PAPER_V1')
        before=deepcopy(a)
        self.assertEqual(pending.cancel_record(a,1800000000000,'LIMIT_EXPIRED')['entry_profile'],'HIGH_FREQ_PAPER_V1')
        self.assertEqual(a,before)
        old=dict(symbol='LINK_USDT',side=1)
        self.assertNotIn('entry_profile',pending.cancel_record(old,1800000000000,'LIMIT_EXPIRED'))

    def test_retained_funded_receipt_ttl_rollback_and_cooldown(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        import atlas_cooldown
        from test_alfa_clean_rr_policy import CleanRRPolicy
        fx=CleanRRPolicy(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        c=fx.candidate(gain=2.5,distance=.8);now=fx.now
        c.update(order_type='LIMIT',alpha_limit_strict=True,limit_ttl_min=60,stop=99.2,risk=.8,tp=102.5,
                 tick=.01,structural_stop=99.5,signal_event_key='fixture-hf-event',bid=100.01,ask=100.02)
        from alfa_primary_liquidation import capture_mark
        # Fixture supplies the real native quote & liquidation metadata.
        fx.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        c.update(bid=100.01,ask=100.02)
        c['liquidation_mark']=capture_mark(dict(symbol=c['symbol'],timestamp=now-100,bid1=c['bid'],ask1=c['ask'],fairPrice=100.02),now-100)
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(True),hf.cycle(True):
            self.assertIsNotNone(clean.final_reason(c))
            hf.issue(c,99.3,now-900000,.1,99.5,now)
            self.assertIsNone(clean.final_reason(c))
            z=p.size(c,fx.book,primary_final=True)
            self.assertIsNotNone(z,c.get('alpha_execution_reason'))
            self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
            self.assertLessEqual(z['portfolio_reserved_risk_usd'],8.25)
            a=fx.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=now,expires_ts=now+hf.TTL_MS,clean_profile=clean.PROFILE)
            self.assertTrue(p._valid_primary_leverage_record(a,z))
            old={'phase':'PENDING_LIMIT','opened_ts':None,'placed_ts':now,'expires_ts':now+900000}
            self.assertEqual(gate.cap_pending_expiry([a,old],now+120000),0)
            k=fx.book['_v167_slots'][0]
            history={'_v167_slots':[k],k+'_history':[dict(symbol=c['symbol'],side=c['side'],placed_ts=now)]}
            self.assertTrue(atlas_cooldown.cooling(history,c,now+3599999))
            self.assertFalse(atlas_cooldown.cooling(history,c,now+3600000))
        self.assertTrue(p._valid_primary_leverage_record(a,z))
        self.assertIsNone(p.pending_policy_reason(a))
        self.assertTrue(atlas_cooldown.cooling(history,c,now+3600000))
        self.assertEqual(gate.cap_pending_expiry([a,old],now+240000),0)
        self.assertEqual(a['expires_ts'],now+3600000)
        self.assertIsNotNone(clean.final_reason(c))
        bad=deepcopy(a);bad[hf.KEY]['anchor_tf']='H1'
        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
        self.assertEqual(gate.cap_pending_expiry([bad],now+240000),1)
        self.assertEqual(bad['expires_ts'],now+900000)

"""Independent generated source to native JIT admission: no exchange I/O."""
from copy import deepcopy
from unittest.mock import patch
from decimal import Decimal
import os
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean,mexc_profit_v168 as p,mexc_asset_dna_v171 as dna,mexc_multi_scanner as sc
import alfa_primary_liquidation as liq,alfa_alt_trend_pilot as trend
import atlas_intraday as pilot
import test_atlas_two_phase as phase2_fixtures
from test_atlas_coexist_jit_deals import NOW
from test_alfa_alt_trend_pilot import candidate as trend_candidate,frame
from alfa_alt_trend_research import trend_verdict,STEP
import unittest

class HighFreqNativeJIT(unittest.TestCase):
 def test_high_freq_native_market_and_limit(self):
  for order in ('MARKET','LIMIT'):
   for side in (1,-1):
    fx=phase2_fixtures.Phase2Finalists(methodName='runTest');fx.setUp()
    fx.now=fx.fx.now=fx.fx.fx.NOW=NOW;fx.fx.fx.book['_v168_asof']=NOW
    c=fx.fx.candidate(order,side=side);c.update(setup='SMC_ORDER_BLOCK',family='BREAKOUT_RETEST',stop=100.-side*.8,risk=.8,tp=100.+side*.8,structural_stop=100.-side*.5,target_kind='SMC_PLACEHOLDER',entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=0.,exit_slip_rate=.0001,spread_cost_rate=.0002,funding_rate=0.)
    c.pop(p.PRIMARY_TARGET_ORIGIN,None);c.pop(p.PRIMARY_TARGET_FROZEN,None)
    c['contract_spec'].update(contractSize=1.,maxLeverage=10)
    bid,ask=c['bid'],c['ask'];fx.fx.fx.liquidation_fixture(c);c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
    c.update(bid=bid,ask=ask,liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=NOW-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),NOW-100))
    f=frame(side,side);f['asof']=NOW//STEP*STEP
    ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context'];ctx['residual']['asof']=f['asof'];ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
    c['v178_context']=ctx
    # Real closed M15 pivot, confirmed by one closed neighbour on each side.
    step=900000;first=(NOW//step-7)*step;tp=float(Decimal('100')+Decimal(side)*Decimal('1.80'))
    bars=[]
    for i in range(5):
     hi=tp if i==2 and side==1 else 100.4
     lo=tp if i==2 and side==-1 else 99.6
     bars.append(sc.Bar(first+i*step,100.,hi,lo,100.,1000.))
    # Source price at TP is unambiguously behind current decision timestamp.
    series=([],[],bars,[],[])
    b=deepcopy(fx.fx.fx.book)
    scope={'book':b,'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':NOW,'two_phase':True,'jit_deals_refresh':True}
    token=pilot._SCOPE.set(scope)
    try:
     with clean.cycle(True),patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}),hf.cycle(True):
      if order=='LIMIT':c['limit_ttl_min']=60
      anchor=100.-side*.7
      hf.issue(c,anchor,NOW-900000,.1,100.-side*.5,NOW)
      assert hf.registered(c)
      targets=p.potential_targets(c,series,NOW,clean_primary=True,high_freq=True); print('targets',order,side,[(q.get('tp'),q.get('rr'),q.get('primary_target_origin')) for q in targets])
      assert len(targets)==1 and targets[0]['tp']==tp and targets[0]['primary_target_origin']=='NATIVE_BASE'
      cand=dna.tag(targets[0]);trend.annotate_pass(cand,NOW)
      assert clean.gross_reason(cand) is None and pilot.phase_two_authorized(cand,NOW,NOW+300)
      cyc,calls=fx.cycle(cand,authority=pilot.phase_two_authorized)
      sel,b,rej=fx.fx.invoke(cand,cyc,old={},clock=NOW+310,book=b)
      print('selected',len(sel),'calls',len(calls),'reject',rej)
      assert len(sel)==1 and len(calls)==2
      a,=p.positions(b);assert p._valid_primary_leverage_record(a,a['sizing']); assert a.get(hf.KEY)==cand[hf.KEY]; assert a['structural_anchor']==cand[hf.KEY]['anchor']; assert a['entry_profile']==hf.VERSION
      if order=='LIMIT':assert a['expires_ts']-a['placed_ts']==3600000
      print('PASS',a['order_type'],a['side'],a['entry'],a['stop'],a['tp'],a['sizing']['v168_net_tp_usd'],a['sizing']['portfolio_reserved_risk_usd'])
    finally:pilot._SCOPE.reset(token);fx.doCleanups()

class HighFreqPlanB(unittest.TestCase):
    def test_registered_hf_limit_requote_both_sides_with_exact_1pct_cap(self):
        from test_atlas_requote import Requote
        from test_atlas_jit_depth_off import RefreshTests
        from alfa_depth_fallback import LIMIT
        orig=RefreshTests.candidate
        def candidate(self,order='MARKET',symbol='LINK_USDT',side=1):
            c=orig(self,order,symbol,side)
            c.update(setup='SMC_ORDER_BLOCK',family='BREAKOUT_RETEST',stop=100.-side*.8,risk=.8,tp=100.+side*1.8,
                     target_kind='V1684_CONFIRMED_ZONE',entry_fee_rate=.0002,exit_fee_rate=.0002,
                     entry_slip_rate=0.,exit_slip_rate=.0001,spread_cost_rate=.0002,funding_rate=0.,
                     structural_stop=100.-side*.5,limit_ttl_min=60 if order=='LIMIT' else 8,signal_event_key='hf-requote')
            c['contract_spec'].update(contractSize=1.,maxLeverage=10)
            bid,ask=c['bid'],c['ask'];self.fx.native_target(c)
            c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
            c.update(bid=bid,ask=ask,liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=NOW-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),NOW-100),rr=2.25,net_rr=2.15)
            c.update(v171_runner=True,alpha_exit_policy='V171_PROFIT_LOCK_RUNNER',v168_tp_band='BASE')
            hf.issue(c,100.-side*.7,NOW-900000,.1,100.-side*.5,NOW)
            return c
        fx=Requote(methodName='runTest');self.addCleanup(fx.doCleanups)
        for side in (-1,1):
            for delta in (0,.01,1.1):
                with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}),clean.cycle(True),hf.cycle(True),patch.object(RefreshTests,'candidate',candidate):
                    sel,b,old,c,report,calls=fx.run_case('LIMIT',side,delta=delta,missing=True,depth_age=3500,fallback=True)
                    self.assertEqual(len(calls),3)
                    if delta>1:
                        self.assertFalse(sel);self.assertFalse(p.positions(b));self.assertFalse(b.get('consumed_signals'))
                        self.assertEqual(report['jit_records'][0]['requote_reject'],'HIGH_FREQ_FRESH_GEOMETRY')
                    else:
                        self.assertEqual(len(sel),1,report)
                        a,=p.positions(b)
                        self.assertEqual(a['primary_depth_admission']['depth_policy_tag'],LIMIT)
                        self.assertEqual(a['primary_depth_admission']['age_ms'],3500)
                        self.assertEqual(a['expires_ts']-a['placed_ts'],3600000)
                        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                        self.assertTrue(hf.retained_limit(a))

if __name__=='__main__':unittest.main()
