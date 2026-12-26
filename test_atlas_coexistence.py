"""Fixed owner-authorized coexistence and retained model attribution fixtures."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import atlas_intraday as pilot
import atlas_comparison as comparison
import alfa_alt_trend_pilot as trend

START=1798304242000
END=1798321500000
NOW=1798304400000

class Coexistence(unittest.TestCase):
    def test_exact_once_window(self):
        for ts,want in ((START-1,False),(START,True),(END-1,True),(END,False),
                        (END+86400000,False),(True,False),(None,False)):
            self.assertIs(pilot.coexistence_window(ts),want)

    def test_existing_native_routes_only(self):
        self.assertTrue(pilot.legacy_allowed(dict(v167_route='SMC_FVG',primary_target_origin='NATIVE_BASE')))
        for row in (dict(v167_route='MEMORY_RETEST'),dict(v167_route='NOT_NATIVE'),
                    dict(v167_route='SMC_FVG',primary_target_origin='ALTERNATIVE_EXT'),
                    dict(v167_route='SMC_FVG',v171_entry={'kind':pilot.MODEL})):
            self.assertFalse(pilot.legacy_allowed(row))

    def test_gate_separation_and_exact_time(self):
        from test_alfa_alt_trend_pilot import candidate,frame
        legacy=candidate(side=1)
        f=frame()
        from alfa_alt_trend_research import trend_verdict
        f['asof']=NOW//900000*900000
        legacy['v178_context']['residual']['asof']=f['asof']
        legacy['v178_context']['alt_trend_v1']=trend_verdict(f,1,legacy['v178_context'],NOW)
        adaptive=deepcopy(legacy)
        adaptive.update(v171_entry={'kind':pilot.MODEL},signal_id='forged',v167_route='SMC_SWEEP_MSS')
        token=pilot._SCOPE.set({'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':NOW})
        try:
            kept,blocked,_=trend.filter_pool([legacy,adaptive],{'LTC_USDT':f},NOW,active=True)
            self.assertEqual(kept,[legacy])
            self.assertIn(id(adaptive),blocked)
            trend.annotate_pass(legacy,NOW)
            self.assertEqual(pilot.final_coexistence_model(legacy,NOW,NOW,NOW+1),pilot.LEGACY_PAPER)
            self.assertIsNone(pilot.final_coexistence_model(legacy,NOW,NOW,END))
            self.assertIsNone(pilot.final_coexistence_model(legacy,NOW,NOW,NOW-1))
            self.assertEqual(trend.filter_pool([legacy],{},NOW,active=False)[0],[])
        finally:
            pilot._SCOPE.reset(token)

    def test_mixed_retained_groups_and_conflict(self):
        a=dict(symbol='SUI_USDT',side=1,trade_id='SUI_USDT:1:'+pilot.MODEL+':1',
            placed_ts=NOW,opened_ts=NOW,closed_ts=NOW+1,route='MARKET',
            v167_route='SMC_SWEEP_MSS',net_usd=10.,net_r=2.)
        l=dict(symbol='LTC_USDT',side=-1,signal_id='legacy-1',placed_ts=NOW+1,ts=NOW+2,
            order_type='LIMIT',v167_route='SMC_FVG',atlas_admission_model='LEGACY_PAPER')
        book={'_v167_slots':['x','y'],'x_history':[a,dict(a)],
              'x_unfilled':[l,dict(l)],'y_history':[dict(a,placed_ts=START-1)]}
        original=deepcopy(book)
        reports=comparison.primary_reports(book,START,NOW+3)
        self.assertEqual(reports['adaptive_paper']['MARKET']['closed'],1)
        self.assertEqual(reports['legacy_paper']['LIMIT']['unfilled'],1)
        self.assertEqual(reports['adaptive_paper']['LIMIT']['orders'],0)
        self.assertEqual(reports['legacy_paper']['MARKET']['orders'],0)
        self.assertEqual(reports['legacy_paper']['LIMIT']['by_route']['SMC_FVG']['orders'],1)
        self.assertEqual(book,original)
        book['y_unfilled']=[dict(l,atlas_admission_model=pilot.MODEL)]
        reports=comparison.primary_reports(book,START,NOW+3)
        self.assertEqual(reports['legacy_paper']['LIMIT']['status'],'UNKNOWN')
        self.assertEqual(reports['adaptive_paper']['LIMIT']['status'],'UNKNOWN')

class NativeAdmissions(unittest.TestCase):
    def setUp(self):
        from test_primary_final_depth import PrimaryFinalDepthTests
        self.fx=PrimaryFinalDepthTests(methodName='runTest')
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def fixtures(self,now,order='MARKET'):
        import mexc_profit_v168 as p
        self.fx.now=self.fx.fx.NOW=now
        self.fx.book['_v168_asof']=now
        a=self.fx.fx.floor_candidate('LINK_USDT',score=10,order=order)
        a.update(signal_id='LINK_USDT:1:'+pilot.MODEL+':'+str(now-1000),
            signal_event_key='LINK_USDT:1:EVENT:12346',v167_route='SMC_SWEEP_MSS',
            model_schema=p.potential_schema('SMC_SWEEP_MSS','BASE'),
            v171_entry={'kind':pilot.MODEL},v178_context={'intraday_filter':pilot.MODEL},
            alpha_limit_strict=True,limit_ttl_min=15,tp1_enabled=False)
        self.fx.fx.native_target(a)
        b=self.fx.fx.second_floor_candidate('SOL_USDT',side=-1,score=8,order='LIMIT')
        b.update(signal_event_key='SOL_USDT:-1:EVENT:12347',v167_route='SMC_FVG',
            model_schema=p.potential_schema('SMC_FVG','BASE'),
            v178_context={'alt_trend_v1':{'joint_retest':'PASS'}},
            alpha_limit_strict=True,limit_ttl_min=15,tp1_enabled=False)
        b['contract_spec']['maxLeverage']=10
        self.fx.fx.native_target(b)
        fields=b['liquidation_metadata']['fields'];fields['maxLeverage']=10
        fields['riskLimitCustom'][0]['maxLeverage']=10
        trend.annotate_pass(b,now)
        return a,b

    def test_mixed_same_native_allocator_and_terminal_provenance(self):
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import mexc_pending_priority as pending
        import mexc_lifecycle as life
        a,b=self.fixtures(NOW)
        scope={'issued':{a['signal_id']:(NOW,pilot.identity(a))},'coexistence':True,'exclusive':False,'nominal_ms':NOW}
        token=pilot._SCOPE.set(scope)
        try:
            both=[a,b]
            diag={c['symbol']:{'entry_routes':{}} for c in both}
            book=self.fx.book
            with patch.object(sc.time,'time_ns',return_value=NOW*1000000):
                selected=p.admit_ranked(sc,book,both,NOW,diag,{},
                  primary_depth_required=True,primary_depth_snapshots={c['symbol']:self.fx.snapshot(symbol=c['symbol']) for c in both})
            self.assertEqual([c['symbol'] for c in selected],['LINK_USDT','SOL_USDT'],diag)
            actual=p.positions(book)
            self.assertEqual({z['atlas_admission_model'] for z in actual},{pilot.MODEL,pilot.LEGACY_PAPER})
            self.assertLessEqual(p.reservations(book,NOW)[0],15)
            self.assertLessEqual(p.reservations(book,NOW)[2],100)
            for z in actual:
                self.assertLessEqual(z['sizing']['v168_leverage'],10)
                self.assertGreaterEqual(z['sizing']['v168_net_tp_usd'],10)
                self.assertLessEqual(z['sizing']['portfolio_reserved_risk_usd'],7.5)
                self.assertFalse(z['tp1_enabled'])
            l=next(z for z in actual if z['atlas_admission_model']==pilot.LEGACY_PAPER)
            self.assertNotIn('atlas_session_end_ms',l)
            self.assertEqual(pending.cancel_record(l,NOW+1,'LIMIT_EXPIRED')['atlas_admission_model'],pilot.LEGACY_PAPER)
            report=comparison.primary_reports(book,START,NOW)
            self.assertEqual(report['adaptive_paper']['MARKET']['filled'],1)
            self.assertEqual(report['legacy_paper']['LIMIT']['orders'],1)
        finally:
            pilot._SCOPE.reset(token)

    def test_actual_wall_cutoff_and_depth_cross_boundary(self):
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import alfa_primary_depth_gate as dg
        for now,wall,reason in ((END-500,END,"ATLAS_COEXISTENCE_ADMISSION_BLOCKED"),
                                (NOW,NOW+1,dg.STALE)):
            with self.subTest(reason=reason):
                _,b=self.fixtures(now)
                book=deepcopy(self.fx.book)
                token=pilot._SCOPE.set({'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':now})
                try:
                    calls=iter((now,now,wall))
                    diag={b['symbol']:{'entry_routes':{}}};rejected={}
                    depth=self.fx.snapshot(age=1500 if now!=NOW else 2000,symbol=b['symbol'])
                    with patch.object(sc.time,'time_ns',side_effect=lambda:next(calls,wall)*1000000):
                        selected=p.admit_ranked(sc,book,[b],now,diag,{},final_rejections=rejected,
                            primary_depth_required=True,primary_depth_snapshots={b['symbol']:depth})
                    self.assertFalse(selected,diag)
                    self.assertFalse(p.positions(book))
                    self.assertFalse(book.get('consumed_signals'))
                    self.assertEqual(rejected[id(b)],reason)
                finally:
                    pilot._SCOPE.reset(token)

    def test_scope_clock_guard_and_no_legacy_intraday_exit(self):
        import os
        import alfa_runtime as runtime
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import mexc_lifecycle as life
        with patch.dict(os.environ):
            runtime._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')
            for nominal,wall,want in ((NOW,NOW,True),(NOW,NOW+60000,False),(END,END,False),
                                        (END-1,END,False),(END+86400000,END+86400000,False)):
                def probe(sc,book,state,**kw):
                    self.assertIs(pilot.coexistence_active(),want)
                    if nominal>=END-1 and nominal<=END:
                        self.assertFalse(kw.get('allow_new'))
                    return {}
                with patch('time.time_ns',return_value=wall*1000000):
                    out=pilot.run(probe,True,sc,{},dict(updated_ts=nominal,health={'source':'GITHUB_ACTIONS'}),allow_new=True)
                self.assertEqual(out['intraday_pilot']['exclusive'],not want)
        l=dict(entry=100.,stop=99.,tp=102.,risk=1.,side=1,phase='OPEN',opened_ts=NOW,
               v171_runner=True,processed_until_ts=END-1000,atlas_admission_model=pilot.LEGACY_PAPER)
        quote=dict(bid=100.1,ask=100.2,quote_valid=True,quote_ts=END,candles_1m=[])
        self.assertIsNone(life.advance(l,quote,END,round_price=sc.round_price))

class SharedCooldown(unittest.TestCase):
    def test_cross_model_cooldown(self):
        from test_alfa_alt_trend_pilot import candidate
        c = candidate(side=1)
        row = dict(symbol=c['symbol'], side=1, placed_ts=NOW-21600000,
                   closed_ts=NOW-1, order_type='LIMIT')
        book = {'_v167_slots':['x'], 'x_unfilled':[row]}
        self.assertFalse(pilot.cooling(book,c,NOW))
        row['placed_ts'] += 1
        self.assertFalse(pilot.cooling(book,dict(c,side=-1),NOW))
        self.assertFalse(pilot.cooling(book,dict(c,symbol='OTHER'),NOW))
        token = pilot._SCOPE.set(dict(book=book,coexistence=True,nominal_ms=NOW))
        try:
            kept, blocked, report = trend.filter_pool([c],{},NOW,active=True)
            self.assertEqual(kept,[])
            self.assertEqual(blocked[id(c)],'ATLAS_SYMBOL_SIDE_COOLDOWN_6H')
            self.assertEqual(report['blocked_cooldown'],1)
        finally:
            pilot._SCOPE.reset(token)
        book['x_history'] = book.pop('x_unfilled')
        self.assertTrue(pilot.cooling(book,c,NOW))
        book['v168_probe_history'] = book.pop('x_history')
        self.assertFalse(pilot.cooling(book,c,NOW))

# Included in the existing offline CI suite.
from test_atlas_radar import Radar as AtlasRadarTests, PrimaryScheduling
