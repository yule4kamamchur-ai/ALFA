"""Generated-fixture integration for native clean PAPER profile; no market calls."""
import unittest, os, json
from pathlib import Path
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest.mock import patch
import alfa_clean_profile as clean
import alfa_evaluation_epoch as epoch
import alfa_runtime as runtime
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import test_alfa_runtime as fixture
import test_alfa_primary_leverage as lev

class CleanIntegration(unittest.TestCase):
    def setUp(self):
        self.fx=lev.PrimaryAdaptiveLeverageTests(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.now=self.fx.now
    def candidate(self,cs,gain=4.,distance=2.,order='LIMIT'):
        c=self.fx.funded_reference_fixture(order,distance=distance,gain=gain)
        c.update(setup='SMC_ORDER_BLOCK',v167_route='SMC_ORDER_BLOCK',alpha_exit_policy='V171_PROFIT_LOCK_RUNNER')
        c['contract_spec']['contractSize']=cs
        self.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        return c
    def test_prefer_target_and_minimal_escalation_receipt_after_off(self):
        for gain in (4.,7.):
            for order in ('MARKET','LIMIT'):
                c=self.candidate(.1,gain,order=order)
                original=deepcopy(c);b=self.fx.book
                with clean.cycle(True):
                    z=p.size(c,b,primary_final=True)
                    self.assertIsNotNone(z,c.get('alpha_execution_reason'))
                    preview=p.size(c,b)
                    self.assertEqual(z,preview)
                self.assertEqual(original,c)
                self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
                self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
                self.assertLessEqual(z['v168_net_rr_usd'],5.)
                self.assertEqual(z['primary_leverage_witness']['min_funded_risk'],0.)
                if gain==7.:
                    self.assertLessEqual(z['portfolio_reserved_risk_usd'],4.5)
                    self.assertEqual(z['primary_leverage_witness']['admission']['risk_limit'],4.5)
                else:
                    self.assertGreater(z['portfolio_reserved_risk_usd'],4.5)
                    self.assertLess(z['v168_net_tp_usd']-z['v168_net_tp_usd']/z['contracts']*z['contract_step'],10.)
                a=self.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=self.now,clean_profile=clean.PROFILE)
                self.assertTrue(p._valid_primary_leverage_record(a,z))
                self.assertIsNone(p.pending_policy_reason(a))
                bad=deepcopy(a);bad.pop('clean_profile')
                self.assertFalse(p._valid_primary_leverage_record(bad,z))
                b[p.slot(c['symbol'])+'_active']=None
    def test_old_policy_receipt_and_reference_unchanged(self):
        c=self.candidate(.1,7.)
        z=p.size(c,self.fx.book,primary_final=True)
        self.assertEqual(z['primary_leverage_witness']['funded_economics_policy'],p.PRIMARY_FUNDED_ECONOMICS_POLICY)
        old=self.fx.fx.put(c,'PENDING_LIMIT',sizing=z);old['placed_ts']=self.now
        with clean.cycle(True):
            self.assertTrue(p._valid_primary_leverage_record(old,z))
            self.assertIsNone(p.pending_policy_reason(old))
            a=p.size(deepcopy(c),{'_v168_asof':self.now,'_v167_slots':[]},research=True)
        b=p.size(deepcopy(c),{'_v168_asof':self.now,'_v167_slots':[]},research=True)
        self.assertEqual(a,b)
    def test_route_and_h1_distance_reject_before_native_funding(self):
        for c in (self.candidate(.1,distance=1.1),self.candidate(.1,distance=3.1),self.candidate(.1)):
            if c['risk']==2.:c['setup']='MEMORY_RETEST'
            with clean.cycle(True), patch.object(p.liquidation,'verify',side_effect=AssertionError('must not size blocked route')):
                self.assertIsNone(p.size(c,self.fx.book,primary_final=True))
                self.assertIn(c['alpha_execution_reason'],(clean.ROUTE_BLOCKED,clean.STOP_RANGE))
    def cutover(self,actual,now=None):
        now=now or self.now
        env={'ALFA_CLEAN_PROFILE_OWNER_APPROVED':'true','GITHUB_ACTOR_ID':'286479969',
             'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'GITHUB_RUN_ID':'12345'}
        blob=json.dumps(dict(prior_runtime_sha='a'*40,positions=[dict(symbol=a['symbol'],opened_ts=a['opened_ts'],trade_id=a.get('trade_id') or a.get('signal_id')) for a in actual]))
        return clean.cutover_request(blob,{},dict(updated_ts=now-10),actual,env,now),blob,env
    def test_guard_exact_parent_identity_pending_and_owner(self):
        a=dict(symbol='APT_USDT',phase='OPEN',opened_ts=self.now-60000,trade_id='a')
        op,raw,env=self.cutover([a])
        self.assertEqual(op['requests'][0]['trade_id'],'a')
        for changed in ({**a,'trade_id':'b'},{**a,'phase':'PENDING_LIMIT'}):
            with self.assertRaises(ValueError):clean.cutover_request(raw,{},dict(updated_ts=self.now-10),[changed],env,self.now)
        for change in ({'ALFA_RESET_PRIOR_RUNTIME_SHA':'b'*40},{'ALFA_CLEAN_PROFILE_OWNER_APPROVED':'false'},{'GITHUB_ACTOR_ID':'999'}):
            with self.assertRaises(ValueError):clean.cutover_request(raw,{},dict(updated_ts=self.now-10),[a],{**env,**change},self.now)
        with self.assertRaises(ValueError):clean.cutover_request(raw,{epoch.KEY:{}},dict(updated_ts=self.now-10),[a],env,self.now)
    def test_manual_native_closes_preserve_old_rows_and_new_display(self):
        # Ordinary native accounting + manual_result; generated ticker only.
        # No actual exchange or simulated account state accessed.
        b=self.fx.book
        a=self.fx.fx.put(self.fx.fx.candidate('LINK_USDT'),'OPEN')
        a.update(phase='OPEN',opened_ts=self.now-180000,processed_until_ts=self.now-60000)
        bookstart=self.now-300000;b['started_ts']=bookstart
        prior=deepcopy(b)
        now=self.now+60000
        op,_,_=self.cutover([a],now)
        row={'symbol':a['symbol'],'cluster':'CRYPTO','quote_valid':True,'quote_ts':now,
             'trend_tick_valid':True,'tick':.01,'bid':100.90,'ask':101.0,'price':101.0,
             'candles_1m':[]}
        with clean.cycle(False,op),patch.object(sc,'advance',return_value=None),patch.object(p,'update_reversal_risk'):
            summary=p.update(sc,b,{'updated_ts':now,'instruments':[row]},{},
                  allow_new=True,manual_requests=op['requests'])
        self.assertEqual(p.positions(b),[])
        history=b[p.slot(a['symbol'])+'_history'];self.assertEqual(len(history),1)
        self.assertEqual(history[0]['close_origin'],'MANUAL')
        self.assertEqual(history[0]['exit'],row['bid'])
        self.assertEqual(summary['manual_results'][0]['status'],'EXECUTED')
        self.assertEqual(summary['trades'],1);self.assertEqual(summary['started_ts'],bookstart)
        view=summary['evaluation_epoch']
        self.assertEqual(view['status'],'OBSERVED');self.assertEqual(view['trades'],0)
        self.assertEqual(view['starting_balance_usdt'],summary['balance_usdt'])
        self.assertNotEqual(view['starting_balance_usdt'],100.)
        self.assertEqual(view['scan_mdd_usdt'],0.)
        self.assertEqual(view['cycles'],0)
        self.assertEqual(summary['allow_new'],False)
        self.assertEqual(prior.get('v172_capital'),b.get('v172_capital'))
    def test_manual_native_quote_before_request_is_not_executed(self):
        b=self.fx.book
        a=self.fx.fx.put(self.fx.fx.candidate('LINK_USDT'),'OPEN')
        a.update(phase='OPEN',opened_ts=self.now-180000,processed_until_ts=self.now-60000)
        b['started_ts']=self.now-300000
        now=self.now+60000;op,_,_=self.cutover([a],now)
        row={'symbol':a['symbol'],'cluster':'CRYPTO','quote_valid':True,'quote_ts':now-1,
             'trend_tick_valid':True,'tick':.01,'bid':100.90,'ask':101.,'price':101.,'candles_1m':[]}
        trial=deepcopy(b)
        with clean.cycle(False,op),patch.object(sc,'advance',return_value=None),patch.object(p,'update_reversal_risk'):
            with self.assertRaisesRegex(ValueError,'exact terminal native closures'):
                p.update(sc,trial,{'updated_ts':now,'instruments':[row]},{},
                    allow_new=True,manual_requests=op['requests'])
        self.assertNotIn(epoch.KEY,trial)
        self.assertEqual(p.positions(b),[a])
        self.assertNotIn(epoch.KEY,b)

    def test_active_manual_cutover_preserves_funding_get_and_quote_without_extra_micro(self):
        import atlas_roster
        import alfa_public_market_session as market
        from mexc_storage_v17181 import pack_memory,load_memory
        from test_atlas_intraday import NOW
        from threading import Lock
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True),patch.object(fixture,'SYMBOLS',fixture.SYMBOLS+tuple(atlas_roster.NAMES)):
            runtime._paper_environment()
            book={'_v167_slots':[p.slot(sym) for sym in clean.SYMBOLS], '_v168_asof':NOW,
                  'started_ts':NOW-600000,'cycles':1,'last_run_ts':NOW-120000}
            active=self.fx.fx.put(self.fx.fx.candidate('LINK_USDT'),'OPEN')
            active.update(opened_ts=NOW-180000,placed_ts=NOW-180000,
                          processed_until_ts=NOW-120000,stop_effective_ts=NOW-180000)
            book[p.slot(active['symbol'])+'_active']=active
            base={'parallel_v164':{'books':{p.PROFILE:book}},'last_run_ts':NOW-120000}
            op,_,_=self.cutover([active],NOW)
            rosters=[]
            for mode in ('ordinary','cutover'):
                folder=Path(d)/mode;folder.mkdir();mem=folder/'memory.json';state_file=folder/'state.json'
                mem.write_text(json.dumps(pack_memory(deepcopy(base))))
                calls=[];lock=Lock()
                def collect(url,timeout=7.):
                    with lock:calls.append(url)
                    return fixture.fixture(url)
                with atlas_roster.cycle({'universe':{'active_symbols':list(atlas_roster.NAMES)}},False),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=NOW*1000000),patch('time.monotonic',return_value=1.),patch.object(market.MarketSession,'__call__',new=lambda session,url,timeout=7.:collect(url,timeout)),patch.object(market.MarketSession,'fetch_jit_scoped',side_effect=AssertionError('unexpected finalist')):
                    if mode=='ordinary':
                        with runtime._market_session() as session:
                            sc.run_cycle(state_file,mem,fetcher=session,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True,two_phase=True)
                    else:
                        with clean.cycle(False,op):
                            sc.run_cycle(state_file,mem,fetcher=collect,manual_requests=op['requests'],allow_new=False,clean_drain_market=True)
                        written=load_memory(mem)['parallel_v164']['books'][p.PROFILE]
                        h=written[p.slot(active['symbol'])+'_history'][-1]
                        self.assertEqual(h['close_origin'],'MANUAL')
                        self.assertEqual(h['exit'],99.99)
                        self.assertEqual(written[epoch.KEY]['started_ts'],NOW)
                        self.assertEqual(written['last_summary']['evaluation_epoch']['trades'],0)
                self.assertFalse(any('/depth/' in u or '/deals/' in u for u in calls))
                self.assertTrue(any('/funding_rate/history' in u for u in calls))
                rosters.append(sorted(calls))
            self.assertEqual(rosters[0],rosters[1])
            print('CLEAN_ACTIVE_MANUAL_ROSTER_12PAIR',len(rosters[0]),len(rosters[1]),'equal bid proxy and funding',flush=True)

    def test_guarded_two_phase_roster_matches_cutover_and_authority_drain(self):
        # Same generated 12-pair source history, timestamp, context and
        # metadata. Ordinary native Phase1 vs owner cutover vs stale-authority
        # drain must have byte-identical URL rosters, zero initial/JIT micro GET.
        import atlas_roster
        import alfa_public_market_session as market
        from shutil import copytree
        from threading import Lock
        from test_atlas_intraday import NOW
        with TemporaryDirectory() as d, patch.dict(os.environ,{},clear=True),patch.object(fixture,'SYMBOLS',fixture.SYMBOLS+tuple(atlas_roster.NAMES)):
            roots=[Path(d)/tag/'alfa-private'/'.alfa-state' for tag in ('ordinary','cutover','drain')]
            for r in roots:r.parent.mkdir(parents=True)
            first=NOW-120000
            with atlas_roster.cycle({'universe':{'active_symbols':list(atlas_roster.NAMES)}},False),patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                runtime.run_one(roots[0],bootstrap=True,fetcher=fixture.fixture)
            copytree(roots[0],roots[1],symlinks=True)
            rosters=[]
            for i,root in enumerate(roots[:2]):
                calls=[];lock=Lock()
                def collect(url,timeout=7.):
                    with lock:calls.append(url)
                    return fixture.fixture(url)
                env={'RUNNER_TEMP':str(root.parent.parent),
                     'ALFA_ATLAS_NATIVE_ALLOWED':'true' if i==0 else 'false',
                     'ALFA_CLEAN_PROFILE_NATIVE_ALLOWED':'true','ALFA_CLEAN_PROFILE_ENABLED':'true',
                     'ALFA_CLEAN_PROFILE_OWNER_APPROVED':'true','ALFA_CLEAN_PROFILE_CUTOVER':json.dumps({'prior_runtime_sha':'a'*40,'positions':[]}) if i else '',
                     'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                     'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                     'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                     'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234','GITHUB_ACTOR_ID':'286479969'}
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=NOW*1000000),patch('time.monotonic',return_value=1.),patch.object(market.MarketSession,'__call__',new=lambda session,url,timeout=7.:collect(url,timeout)),patch.object(market.MarketSession,'fetch_jit_scoped',side_effect=AssertionError('unexpected finalist')):
                    if i==0:
                        state=runtime.run_one(root,**runtime._ordinary_atlas_cli(root,False),jit_deals_refresh=True,two_phase=True,depth_fallback=True)
                    else:
                        state=runtime.run_one(root,fetcher=collect)
                        self.assertFalse(state['main_summary']['allow_new'])
                        self.assertEqual(state['main_summary']['evaluation_epoch']['trades'],0)
                    self.assertEqual(state['health']['expected_assets'],12)
                    self.assertEqual(state['health']['microstructure_schedule'],'TWO_PHASE')
                    self.assertEqual(state['health']['two_phase_scan']['initial_deals_gets'],0)
                    self.assertEqual(state['health']['two_phase_scan']['initial_depth_gets'],0)
                self.assertTrue(any('/ticker' in u for u in calls))
                self.assertFalse(any('/depth/' in u or '/deals/' in u for u in calls))
                rosters.append(sorted(calls))
            self.assertEqual(rosters[0],rosters[1])
            print('CLEAN_DRAIN_ROSTER_12PAIR',len(rosters[0]),len(rosters[1]),'equal',flush=True)
            # Copy only synthetic test state to compare full next generation;
            # no actual PAPER state or backup is involved.
            copytree(roots[1],roots[2],symlinks=True)
            calls=[];now=NOW+120000
            with patch.dict(os.environ,{**env,'RUNNER_TEMP':str(roots[2].parent.parent),'ALFA_CLEAN_PROFILE_CUTOVER':'','GITHUB_RUN_ATTEMPT':'2'},clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.):
                drain=runtime.run_one(roots[2],fetcher=collect)
            self.assertFalse(drain['main_summary']['allow_new'])
            self.assertEqual(drain['health']['expected_assets'],12)
            self.assertEqual(drain['health']['microstructure_schedule'],'TWO_PHASE')
            self.assertFalse(any('/depth/' in u or '/deals/' in u for u in calls))
            # Current candle timestamps differ by generation; no new endpoint.
            from urllib.parse import urlsplit,parse_qs
            signature=lambda u:(urlsplit(u).path,tuple(sorted((k,tuple(v)) for k,v in parse_qs(urlsplit(u).query).items() if k not in ('start','end'))))
            self.assertEqual(sorted(map(signature,calls)),sorted(map(signature,rosters[0])))
            print('CLEAN_STALE_DRAIN_ROSTER_12PAIR',len(calls),'same endpoint/parameters, zero micro',flush=True)

    def test_guarded_flat_runtime_cutover_actual_atomic_entrypoint(self):
        # Use the existing offline bootstrap fixture and exact protected
        # workflow environment; no real account or public request.
        with TemporaryDirectory() as temp,patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(temp)/'alfa-private'/'.alfa-state';root.parent.mkdir()
            first=runtime.run_one(root,bootstrap=True,fetcher=fixture.fixture)
            previous=(root/'current').resolve()
            payload=json.dumps({'prior_runtime_sha':'a'*40,'positions':[]})
            env={'RUNNER_TEMP':temp,'ALFA_CLEAN_PROFILE_NATIVE_ALLOWED':'true',
                 'ALFA_CLEAN_PROFILE_OWNER_APPROVED':'true','ALFA_CLEAN_PROFILE_ENABLED':'true',
                 'ALFA_CLEAN_PROFILE_CUTOVER':payload,'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,
                 'ALFA_NEW_LEDGER':'false','GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA',
                 'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true',
                 'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':'286479969',
                 'GITHUB_RUN_ID':'123'}
            with patch.dict(os.environ,env):
                second=runtime.run_one(root,fetcher=fixture.fixture)
                self.assertNotEqual((root/'current').resolve(),previous)
                self.assertEqual(second['main_summary']['evaluation_epoch']['trades'],0)
                self.assertEqual(second['main_summary']['evaluation_epoch']['starting_balance_usdt'],first['main_summary']['balance_usdt'])
                self.assertEqual(first['alfa_runtime'],second['alfa_runtime'])
                with self.assertRaises(ValueError):runtime.run_one(root,fetcher=fixture.fixture)
                env['ALFA_CLEAN_PROFILE_CUTOVER']=''
                with patch.dict(os.environ,env):
                    third=runtime.run_one(root,fetcher=fixture.fixture)
                    self.assertEqual(third['main_summary']['clean_profile']['version'],clean.PROFILE)
                with patch.dict(os.environ,{**env,'ALFA_CLEAN_PROFILE_ENABLED':'false'}):
                    fourth=runtime.run_one(root,fetcher=fixture.fixture)
                    self.assertNotIn('clean_profile',fourth['main_summary'])
                    self.assertEqual(fourth['main_summary']['evaluation_epoch']['id'],second['main_summary']['evaluation_epoch']['id'])
                # Running with stale authority must never silently restore old
                # routes. Native lifecycle still advances in drain-only.
                for denied in ({'GITHUB_RUN_ATTEMPT':'2'},
                               {'ALFA_CLEAN_PROFILE_NATIVE_ALLOWED':'false'},
                               {'GITHUB_REF_PROTECTED':'false'},
                               {'ALFA_CLEAN_PROFILE_ENABLED':'malformed'}):
                    with patch.dict(os.environ,{**env,**denied}):
                        held=runtime.run_one(root,fetcher=fixture.fixture)
                        self.assertFalse(held['main_summary']['allow_new'])
                        self.assertNotIn('clean_profile',held['main_summary'])
                        self.assertEqual(held['main_summary']['evaluation_epoch']['id'],second['main_summary']['evaluation_epoch']['id'])


if __name__=='__main__':unittest.main()
