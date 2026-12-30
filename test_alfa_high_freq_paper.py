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


    def test_passive_hf_terminal_receipt_uses_retained_native_expiry(self):
        """A funded HF placement survives rollback; receipt cannot invent TTL."""
        from copy import deepcopy
        from alfa_limit_terminal_projection import _terminal
        from test_alfa_clean_rr_policy import CleanRRPolicy
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        from alfa_primary_liquidation import capture_mark
        fx=CleanRRPolicy(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        c=fx.candidate(gain=2.5,distance=.8);placed=fx.now
        c.update(order_type='LIMIT',alpha_limit_strict=True,limit_ttl_min=60,
                 stop=99.2,risk=.8,tp=102.5,tick=.01,structural_stop=99.5,
                 signal_event_key='fixture-hf-event',bid=100.01,ask=100.02)
        fx.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        c.update(bid=100.01,ask=100.02)
        c['liquidation_mark']=capture_mark(dict(symbol=c['symbol'],timestamp=placed-100,
            bid1=c['bid'],ask1=c['ask'],fairPrice=100.02),placed-100)
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(True),hf.cycle(True):
            hf.issue(c,99.3,placed-900000,.1,99.5,placed)
            self.assertIsNone(clean.final_reason(c))
            z=p.size(c,fx.book,primary_final=True)
            self.assertIsNotNone(z,c.get('alpha_execution_reason'))
            a=fx.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z)
            a.update(placed_ts=placed,expires_ts=placed+hf.TTL_MS,clean_profile=clean.PROFILE)
        # The prior persisted funded geometry must remain valid with current HF OFF.
        self.assertTrue(hf.retained_limit(a))
        a['eval_events']=[dict(step='PLACED',ts=placed,observed_at_ms=placed)]
        def row(active,why,end,observed,ttl):
            advance='ADVANCE_EXPIRED' if why=='LIMIT_EXPIRED' else 'ADVANCE_MISSED_TARGET'
            return dict(symbol=active['symbol'],signal_id=active['signal_id'],
                  signal_event_key=active['signal_event_key'],placed_ts=placed,
                  order_type='LIMIT',source='PAPER',opened_ts=None,ts=end,
                  reason=why,cancel_reason=why,quality='OBSERVED_M1',ttl_seconds=ttl,
                  eval_events=active['eval_events']+[
                      dict(step=advance,ts=end,observed_at_ms=observed),
                      dict(step='CANCEL:'+why,ts=observed,observed_at_ms=observed)])
        expires=placed+hf.TTL_MS;now=expires+60000
        r=row(a,'LIMIT_EXPIRED',expires,now,3600)
        before=deepcopy((a,r))
        projected=_terminal(r,a,now)
        self.assertIsNotNone(projected)
        self.assertEqual(projected['terminal_effective_ts'],expires)
        self.assertEqual(projected['processing_delay_ms'],60000)
        self.assertEqual((a,r),before)
        self.assertIsNone(_terminal(dict(r,ttl_seconds=900),a,now))
        # A confirmed earlier miss after 15 minutes is also legitimate under the frozen TTL.
        missed=(placed//60000+31)*60000
        miss=row(a,'LIMIT_MISSED_TARGET',missed,missed+60000,3600)
        self.assertEqual(_terminal(miss,a,missed+60000)['reason'],'LIMIT_MISSED_TARGET')
        # Expiry cannot be manufactured from the receipt or a feature label.
        bad=deepcopy(a);bad[hf.KEY]['anchor_tf']='H1'
        self.assertFalse(hf.retained_limit(bad))
        self.assertIsNone(_terminal(r,bad,now))
        self.assertIsNone(_terminal(miss,bad,missed+60000))
        missing=deepcopy(a);missing['sizing'].pop('primary_leverage_witness')
        self.assertFalse(hf.retained_limit(missing))
        self.assertIsNone(_terminal(r,missing,now))
        over=deepcopy(a);over['expires_ts']=expires+60000
        self.assertFalse(hf.retained_limit(over))
        self.assertIsNone(_terminal(r,over,now))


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


class NextStructuralRRTests(unittest.TestCase):
    def test_next_structural_rr_source_scope_and_first_selection(self):
        import alfa_high_freq_paper as hf
        import alfa_hf_next_structural_tp as nt
        import mexc_profit_v168 as p
        now=1800000000000
        for side in (1,-1):
            with self.subTest(side=side),patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',nt.FLAG:'true'}),clean.cycle(True),hf.cycle(True):
                c=candidate(side)
                c.update(signal_id='native-test',signal_event_key='native-event',signal_known_ts=now-60000)
                hf.issue(c,100.-side*1.9,now-1800000,.1,100.-side,now)
                self.assertTrue(hf.registered(c))
                def z(distance,known=now-900000):
                    x=round(100.+side*distance,2)
                    return dict(side=-side,low=x if side==1 else x-.1,high=x+.1 if side==1 else x,
                                kind='FVG',step=900000,known=known,touches=0)
                series=([],[],[],[],[])
                zones=[z(1.),z(2.),z(3.4),z(4.),z(5.),z(3.0,now+900000)]
                orig=deepcopy((c,zones))
                with patch.dict(os.environ,{nt.FLAG:'false'}):
                    self.assertEqual(p.potential_targets(c,series,now,zones,clean_primary=True,high_freq=True),[])
                picked,=p.potential_targets(c,series,now,zones,clean_primary=True,high_freq=True)
                self.assertEqual(picked['tp'],100.+side*3.4)
                self.assertEqual(picked['primary_target_origin'],'NATIVE_BASE')
                self.assertEqual(picked['tp_mode'],nt.MODE)
                self.assertEqual([x['tp'] for x in picked[nt.KEY]['skipped']],[100.+side,100.+side*2])
                self.assertEqual(picked[nt.KEY]['chosen']['source']['price'],picked['tp'])
                self.assertEqual(picked['v1684_barriers'],2)
                self.assertTrue(nt.valid(picked))
                self.assertIsNone(p._primary_target_origin_reason(picked,required=True))
                for key,value in [('tp',100.+side*4),('entry',100.+side*.01),('primary_target_origin','ALTERNATIVE_EXT')]:
                    bad=deepcopy(picked);bad[key]=value
                    self.assertIsNotNone(p._primary_target_origin_reason(bad,required=True))
                bad=deepcopy(picked);bad[nt.KEY]['chosen']['source']['known']+=900000
                self.assertFalse(nt.valid(bad))
                stripped=deepcopy(picked);stripped.pop(nt.KEY);stripped.pop('tp_mode')
                self.assertIsNotNone(p._primary_target_origin_reason(stripped,required=True))
                with patch.dict(os.environ,{nt.FLAG:'false'}):
                    self.assertFalse(nt.valid(picked));self.assertTrue(nt.valid(picked,historical=True))
                # Cost denial at first RR-qualified price never selects later TP.
                costly=dict(c,spread_cost_rate=.005)
                low,=p.potential_targets(costly,series,now,zones,clean_primary=True,high_freq=True)
                self.assertEqual(low['tp'],picked['tp'])
                self.assertEqual(clean.gross_reason(low),'ALFA_CLEAN_COST_R_GT_0_12')
                # If the closest level is already sufficient, behavior is unchanged.
                # Use a distinct event, since this cycle has already issued the
                # prior exact next-target identity above.
                other=deepcopy(c);other.update(signal_id='nearest-test',signal_event_key='nearest-event')
                hf.issue(other,100.-side*1.9,now-1800000,.1,100.-side,now)
                nearest,=p.potential_targets(other,series,now,[z(3.4),z(4.)],clean_primary=True,high_freq=True)
                self.assertEqual(nearest['tp'],picked['tp']);self.assertNotIn(nt.KEY,nearest)
                self.assertEqual((c,zones),orig)

    def test_next_structural_rr_never_makes_alternative_native_or_ext(self):
        import alfa_high_freq_paper as hf
        import alfa_hf_next_structural_tp as nt
        import mexc_profit_v168 as p
        now=1800000000000
        for side in (1,-1):
            with self.subTest(side=side),patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',nt.FLAG:'true'}),clean.cycle(True),hf.cycle(True):
                c=candidate(side)
                c.update(signal_id='native-test',signal_event_key='native-event',signal_known_ts=now-60000)
                hf.issue(c,100.-side*1.9,now-1800000,.1,100.-side,now)
                def z(distance):
                    x=round(100.+side*distance,2)
                    return dict(side=-side,low=x if side==1 else x-.1,high=x+.1 if side==1 else x,
                                kind='FVG',step=900000,known=now-900000,touches=0)
                series=([],[],[],[],[])
                # First successor is > BASE: neither it nor an even farther
                # structural source is given new origin authority.
                self.assertEqual(p.potential_targets(c,series,now,[z(1.),z(5.2),z(6.)],clean_primary=True,high_freq=True),[])
                # A detector-owned original price is not silently converted
                # into new NATIVE_BASE authority after choosing another level.
                detector=dict(c,tp=100.+side,target_kind='CONFIRMED_LIQUIDITY')
                with patch.object(p.alt_horizon,'active',return_value=False):
                    self.assertEqual(p.potential_targets(detector,series,now,[z(4.)],clean_primary=True,high_freq=True),[])
                    hf.issue(detector,100.-side*1.9,now-1800000,.1,100.-side,now)
                    alt,=p.potential_targets(detector,series,now,[z(4.)],clean_primary=True,high_freq=True)
                self.assertEqual(alt['primary_target_origin'],'ALTERNATIVE_BASE')
                self.assertTrue(nt.valid(alt))
                self.assertEqual(p._primary_target_origin_reason(alt,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
                # A post-issuance target-kind mutation must not grant the
                # placeholder's new native BASE authority.
                only=deepcopy(detector);only.update(signal_id='det-only',signal_event_key='det-only-event')
                hf.issue(only,100.-side*1.9,now-1800000,.1,100.-side,now)
                forged=dict(only,tp=100.+side*2,target_kind='SMC_PLACEHOLDER')
                self.assertTrue(hf.registered(forged));self.assertFalse(nt.selection_scope(forged))
                self.assertEqual(p.potential_targets(forged,series,now,[z(1.),z(4.)],clean_primary=True,high_freq=True),[])
        # Outside the protected ordinary HF scope the new flag cannot grant a target.
        with patch.dict(os.environ,{nt.FLAG:'true','HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(False),hf.cycle(False):
            self.assertFalse(nt.scope(c))


class OwnerScopedGateTests(unittest.TestCase):
    NOW=1800000000000
    ENV={'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',
         'ALFA_HF_NEXT_STRUCTURAL_TP_ENABLED':'true','ALFA_PAPER_CAT_A_GUARDS':'true',
         'ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false',
         'ALFA_PAPER_TARGET10':'false','ALFA_HF_RELAX_V168_TARGET_R_RANGE':'false',
         'ALFA_HF_ALLOW_V171_QUARANTINE':'false','ALFA_HF_ALLOW_CAT_A_NEUTRAL':'false'}

    def pick(self,side=1,rr=1.75,expensive=False,order='MARKET',route='SMC_ORDER_BLOCK'):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        c=candidate(side)
        if route=='SMC_ORDER_BLOCK':c.update(v167_route=route,setup=route)
        c.update(signal_id='owner-signal',signal_event_key='owner-event',signal_known_ts=self.NOW-60000,
                 v171_runner=True,alpha_exit_policy='V171_PROFIT_LOCK_RUNNER',order_type=order)
        if order=='LIMIT':c.update(limit_ttl_min=60)
        if expensive:c.update(spread_cost_rate=.005)
        hf.issue(c,100.-side*1.9,self.NOW-1800000,.1,100.-side,self.NOW)
        def z(gain):
            x=round(100.+side*gain,2)
            return dict(side=-side,low=x if side==1 else x-.1,high=x+.1 if side==1 else x,
                        kind='FVG',step=900000,known=self.NOW-900000,touches=0)
        pick,=p.potential_targets(c,([],[],[],[],[]),self.NOW,[z(1.),z(rr*2)],clean_primary=True,high_freq=True)
        return pick

    def test_real_low_rr_rejection_exposes_cost_not_legacy_range(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        with patch.dict(os.environ,self.ENV),clean.cycle(True),hf.cycle(True):
            c=self.pick(expensive=True)
            self.assertEqual(c['tp_mode'],'NEXT_STRUCTURAL_RR')
            self.assertEqual(clean.gross_reason(c),'ALFA_CLEAN_COST_R_GT_0_12')
            book={'_v168_asof':self.NOW,'_v167_slots':[]}
            self.assertIsNone(p._size_at_leverage(deepcopy(c),book,research=True,clean_reference=True))
            with patch.dict(os.environ,{'ALFA_HF_RELAX_V168_TARGET_R_RANGE':'true'}):
                self.assertIsNone(p._size_at_leverage(c,book,research=True,clean_reference=True))
                self.assertEqual(c.get('alpha_execution_reason'),'ALFA_CLEAN_COST_R_GT_0_12')

    def test_category_only_authorized_reasons_become_passive(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        with patch.dict(os.environ,self.ENV),clean.cycle(True),hf.cycle(True):
            c=self.pick()
            c.update(v178_context={'htf_state':'TRANSITION','alt_trend_v1':{'h1_side':0,'m15_side':0,'confirmation':'BREAK_ONLY'},'local_move_atr':1.},
                     sizing={'v168_net_tp_usd':10.,'portfolio_reserved_risk_usd':6.},quote_ts=self.NOW)
            old,result=p._cat_a_admit_check({},deepcopy(c),self.NOW)
            self.assertFalse(old);self.assertIn('CAT_A_HTF_NEUTRAL_BOTH_ZERO',result['triggered_guards'])
            with patch.dict(os.environ,{'ALFA_HF_ALLOW_CAT_A_NEUTRAL':'true'}):
                ok,res=p._cat_a_admit_check({},c,self.NOW)
                self.assertTrue(ok,res)
                self.assertFalse(res['triggered_guards'])
                self.assertIn('cat_a_status',c)
                mixed=deepcopy(c);mixed['v178_context']['local_move_atr']=3.
                self.assertFalse(p._cat_a_admit_check({},mixed,self.NOW)[0])
                forged={**c,'tp':c['tp']+1.}
                self.assertFalse(p._cat_a_admit_check({},forged,self.NOW)[0])
                self.assertFalse(p._cat_a_admit_check({'consumed_signals':{c['signal_id']:self.NOW}},c,self.NOW)[0])
            self.assertFalse(p._cat_a_admit_check({},c,self.NOW)[0])
            # Rollback prevents a preexisting fake or stale passive tag on a
            # new candidate; stored historical position records are untouched.
            self.assertNotIn('cat_a_status',c)
            c['cat_a_status']={'passive_guards':['FORGED']}
            c['v178_context']={'htf_state':'TREND','alt_trend_v1':{'h1_side':1,'m15_side':1},'local_move_atr':1.}
            self.assertTrue(p._cat_a_admit_check({},c,self.NOW)[0]);self.assertNotIn('cat_a_status',c)

    def test_upper_original_native_only_with_exact_next_receipt(self):
        import alfa_high_freq_paper as hf
        import alfa_hf_next_structural_tp as nt
        import mexc_profit_v168 as p
        for side in (1,-1):
            with patch.dict(os.environ,self.ENV),clean.cycle(True),hf.cycle(True):
                c=candidate(side,'CONFIRMED_LIQUIDITY')
                c.update(tp=100.+side*9.,signal_id='high-r-native',signal_event_key='high-r-event',
                         signal_known_ts=self.NOW-60000,v171_runner=True,
                         alpha_exit_policy='V171_PROFIT_LOCK_RUNNER')
                hf.issue(c,100.-side*1.9,self.NOW-1800000,.1,100.-side,self.NOW)
                x=100.+side
                zone=dict(side=-side,low=x if side==1 else x-.1,high=x+.1 if side==1 else x,
                          kind='FVG',step=900000,known=self.NOW-900000,touches=0)
                build=lambda q:p.potential_targets(q,([],[],[],[],[]),self.NOW,[zone],clean_primary=True,high_freq=True)
                self.assertEqual(build(c),[])
                with patch.dict(os.environ,{'ALFA_HF_RELAX_V168_TARGET_R_RANGE':'true'}):
                    selected,=build(c)
                    self.assertEqual(selected['primary_target_origin'],'NATIVE_DETECTOR')
                    self.assertEqual(selected['rr'],4.5)
                    self.assertTrue(nt.valid(selected))
                    self.assertIsNone(p._primary_target_origin_reason(selected,required=True))
                    high_spread=dict(c,spread_cost_rate=.005)
                    self.assertEqual(build(high_spread),[])
                    forged={**selected,'primary_target_origin':'ALTERNATIVE_EXT'}
                    self.assertIsNotNone(p._primary_target_origin_reason(forged,required=True))

    def test_passive_quality_exceptions_require_cost_at_any_gross_rr(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        import alfa_hf_owner_gates as gates
        env={**self.ENV,'ALFA_HF_ALLOW_CAT_A_NEUTRAL':'true','ALFA_HF_ALLOW_V171_QUARANTINE':'true'}
        with patch.dict(os.environ,env),clean.cycle(True),hf.cycle(True):
            c=self.pick(rr=2.25)
            self.assertTrue(gates.enabled(c,gates.CAT_FLAG))
            self.assertTrue(gates.enabled(c,gates.QUARANTINE_FLAG))
            for bad in ({**c,'spread_cost_rate':.005},{k:v for k,v in c.items() if k!='spread_cost_rate'}):
                self.assertFalse(gates.enabled(bad,gates.CAT_FLAG))
                self.assertFalse(gates.enabled(bad,gates.QUARANTINE_FLAG))
                bad.update(v178_context={'htf_state':'TRANSITION','alt_trend_v1':{'h1_side':0,'m15_side':0,'confirmation':'BREAK_ONLY'},'local_move_atr':1.},
                           sizing={'v168_net_tp_usd':10.,'portfolio_reserved_risk_usd':6.},quote_ts=self.NOW)
                self.assertFalse(p._cat_a_admit_check({},bad,self.NOW)[0])

    def test_after_quality_exception_final_quote_cost_rechecked(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        import alfa_hf_owner_gates as gates
        env={**self.ENV,'ALFA_HF_ALLOW_CAT_A_NEUTRAL':'true','ALFA_HF_ALLOW_V171_QUARANTINE':'true'}
        with patch.dict(os.environ,env),clean.cycle(True),hf.cycle(True):
            c=self.pick(rr=2.25)
            for tag in ({'cat_a_status':{'policy':gates.VERSION,'passive_guards':['CAT_A_HTF_NEUTRAL_BOTH_ZERO']}},
                        {'v171_quarantine_status':{'policy':gates.VERSION,'bypassed':True}},
                        {'v167_expected':{'v171_quarantine_status':{'policy':gates.VERSION,'bypassed':True}}}):
                pick={**c,**tag}
                self.assertIsNone(p._primary_final_floor_reason(pick,10.))
                priced={**pick,'spread_cost_rate':.005}
                self.assertEqual(p._primary_final_floor_reason(priced,10.),'ALFA_CLEAN_COST_R_GT_0_12')
                priced.pop('spread_cost_rate')
                self.assertEqual(p._primary_final_floor_reason(priced,10.),'ALFA_CLEAN_COST_R_UNKNOWN')
            self.assertIsNone(p._primary_final_floor_reason({**c,'spread_cost_rate':.005},10.))

    def test_quarantine_passive_rechecks_remaining_vetoes(self):
        import alfa_high_freq_paper as hf
        with patch.dict(os.environ,self.ENV),clean.cycle(True),hf.cycle(True):
            c=self.pick()
            z={'v168_net_tp_usd':10.,'portfolio_reserved_risk_usd':6.}
            # Real route health from three losses in a different symbol, not
            # fabricated candidate-exact losses. Preserve negative-exact veto.
            history=[dict(symbol='LTC_USDT',side=1,v167_route=c['v167_route'],route='MARKET',
                          model_schema=dna.schema(c,'BASE'),alpha_exit_policy=dna.POLICY,
                          placed_ts=self.NOW-600000+i,closed_ts=self.NOW-300000+i,
                          signal_event_key='other-'+str(i),net_r=-1.,
                          quality='OBSERVED_M1',cost_status='FUNDING_SETTLED_RATE_MARK_PROXY') for i in range(3)]
            ctx={'state':'TREND','side':1};local={'side':1,'er':.7,'move_atr':1.4}
            self.assertEqual(dna.admission(c,z,history,self.NOW,ctx,local)['status'],'V171_SHADOW_QUARANTINE')
            with patch.dict(os.environ,{'ALFA_HF_ALLOW_V171_QUARANTINE':'true'}):
                meta=dna.admission(c,z,history,self.NOW,ctx,local)
                self.assertTrue(meta['eligible'],meta)
                self.assertIn('v171_quarantine_status',meta)
                flat=dna.admission(c,z,history,self.NOW,{'state':'FLAT'},{})
                self.assertFalse(flat['eligible'])
                exact=[{**x,'symbol':c['symbol']} for x in history]
                self.assertEqual(dna.admission(c,z,exact,self.NOW,ctx,local)['status'],'V171_NEGATIVE_EXACT_POLICY')
                forged={**c,'tp':c['tp']+1.}
                self.assertEqual(dna.admission(forged,z,history,self.NOW,ctx,local)['status'],'V171_SHADOW_QUARANTINE')
