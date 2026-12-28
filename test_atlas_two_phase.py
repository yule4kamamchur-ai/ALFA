"""Offline end-to-end and final admission fixtures for guarded Two-Phase Scan."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
import json

import alfa_jit_depth_refresh as jit
import alfa_primary_depth_gate as depth_gate
import alfa_runtime as runtime
import alfa_public_market_session as market
import mexc_profit_v168 as profit
import mexc_multi_scanner as sc
import mexc_signal_gate_v176 as gate
import atlas_intraday as pilot
import atlas_roster
from test_alfa_runtime import fixture
import test_atlas_jit_depth_off as fixtures


class Phase2Finalists(TestCase):
    def setUp(self):
        self.fx=fixtures.RefreshTests(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.now=self.fx.now

    def cycle(self,c,*,tape=None,depth=None,authority=lambda *a:True,clock=None):
        calls=[]
        def fetch(url,timeout=2.,**kwargs):
            calls.append(url)
            if 'authorize' in kwargs:self.assertTrue(kwargs['authorize']())
            return (tape if tape is not None else {'success':True,'data':[dict(t=self.now+50,T=1 if c['side']==1 else 2,M=2,p=100.,v=1.)]}) if '/deals/' in url else (depth if depth is not None else self.fx.payload(c))
        class Wire:
            def can_request(self):return True
            fetch_jit_scoped=staticmethod(fetch)
            fetch_jit=staticmethod(fetch)
        return jit.Cycle(Wire(),self.now,clock=clock or (lambda:self.now+300),
                         two_phase=True,phase2_authority=authority),calls

    def test_real_native_market_and_limit_fresh_deals_depth_before_creation(self):
        for order in ('MARKET','LIMIT'):
            for side in (1,-1):
                with self.subTest(order=order,side=side):
                    c=self.fx.candidate(order,side=side)
                    cycle,calls=self.cycle(c)
                    selected,book,reject=self.fx.invoke(c,cycle,old={},clock=self.now+310)
                    self.assertEqual(len(selected),1,(reject,cycle.report(),c))
                    self.assertEqual(len(calls),2)
                    self.assertIn('/deals/',calls[0]);self.assertIn('/depth/',calls[1])
                    self.assertEqual(cycle.report()['jit_attempts'],1)
                    cycle.finish_phase2(book)
                    self.assertEqual(book[gate.KEY]['observed_ts'],self.now+300)
                    self.assertEqual(len(book[gate.KEY]['spread_bps'][c['symbol']]),1)
                    a,=profit.positions(book)
                    self.assertTrue(profit._valid_primary_leverage_record(a,a['sizing']))
                    self.assertEqual(a['placed_ts'],self.now+300)
                    self.assertEqual(a['sizing']['primary_leverage_witness']['verified_ts'],a['placed_ts'])
                    self.assertEqual(a['primary_depth_admission']['source_kind'],jit.SOURCE)
                    self.assertIn('trade_refresh',a['primary_depth_admission'])
                    self.assertLessEqual(a['primary_depth_admission']['age_ms'],2000)
                    if order=='LIMIT':
                        self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
                        self.assertTrue(a['alpha_limit_strict'])

    def test_quality_veto_precedes_jit_and_off_restores_native(self):
        import atlas_entry_quality as quality
        original = profit.admit_ranked
        for release, expected in ((True, 0), (False, 1)):
            c = self.fx.candidate()
            c["v167_route"] = "LOCAL_M5_BOS"
            c["model_schema"] = profit.potential_schema("LOCAL_M5_BOS", "BASE")
            c["primary_target_frozen"] = [c[k] for k in profit.PRIMARY_TARGET_ID_FIELDS]
            cycle, calls = self.cycle(c)
            import atlas_intraday as pilot
            report = {}
            def run(*args, **kwargs):
                return original(*args, **kwargs, alpha_context=([], report))
            scope = dict(nominal_ms=self.now, two_phase=True)
            with patch.object(quality, 'RELEASE', release), patch.dict(os.environ, {quality.FLAG:'ON'}), \
                 patch.object(pilot, '_SCOPE') as context, patch.object(profit, 'admit_ranked', run):
                context.get.return_value = scope
                selected, book, rejected = self.fx.invoke(c, cycle, old={}, clock=self.now+310)
            self.assertEqual(len(selected), expected)
            self.assertEqual(len(calls), 2*expected)
            if release:
                self.assertEqual(report['entry_quality']['rejected'], {'ENTRY_EVIDENCE_UNKNOWN': 1})
                self.assertFalse(list(profit.positions(book)))

    def test_zero_calls_without_preview_or_category_or_authority_or_cooldown(self):
        for flag in ('UNCONFIRMED','CATEGORY','AUTHORITY','COOLDOWN','DUPLICATE','SPREAD'):
            with self.subTest(flag=flag):
                c=self.fx.candidate()
                cycle,calls=self.cycle(c,authority=lambda *_:flag!='AUTHORITY')
                book=deepcopy(self.fx.fx.book)
                if flag=='COOLDOWN':
                    book[profit.slot(c['symbol'])+'_unfilled']=[dict(symbol=c['symbol'],side=c['side'],placed_ts=self.now-1000)]
                if flag=='DUPLICATE':
                    book.setdefault('consumed_signals',{})[c['signal_id']]=self.now-100
                if flag=='SPREAD':
                    c.update(bid=98.,ask=100.)
                    from alfa_primary_liquidation import capture_mark
                    c['liquidation_mark']=capture_mark(dict(symbol=c['symbol'],timestamp=self.now-100,bid1=98.,ask1=100.,fairPrice=99.),self.now-100)
                if flag=='CATEGORY':
                    with patch.object(profit,'_cat_a_admit_check',return_value=(False,{'primary_reason':'BLOCKED'})):
                        sel,b,_=self.fx.invoke(c,cycle,old={},clock=self.now+310,book=book)
                elif flag=='SPREAD':
                    # Pre-phase1 ticker spread can reject without ever touching wire.
                    self.assertFalse(gate.check(c,{},book,self.now,defer_flow=True)['ok'])
                    continue
                else:sel,b,_=self.fx.invoke(c,cycle,old={},clock=self.now+310,book=book,confirmed=flag!='UNCONFIRMED')
                self.assertFalse(sel,cycle.report())
                self.assertEqual(calls,[])

    def test_phase2_unexpected_old_fresh_snapshot_never_admits(self):
        c=self.fx.candidate()
        cycle,calls=self.cycle(c)
        sel,book,_=self.fx.invoke(c,cycle,old=self.fx.old(c,age=100),clock=self.now+310)
        self.assertFalse(sel)
        self.assertEqual(calls,[])
        self.assertFalse(profit.positions(book))
        self.assertFalse(book.get('consumed_signals'))

    def test_tape_429_invalid_and_stale_never_issue_depth_or_admit(self):
        c=self.fx.candidate()
        for tape in ({'success':False,'code':429},{'success':True,'data':[]},
                     {'success':True,'data':[dict(t=self.now-120000,T=1,M=2,p=100.,v=1.)]}):
            with self.subTest(tape=tape):
                cycle,calls=self.cycle(c,tape=tape)
                candidate=deepcopy(c)
                sel,b,_=self.fx.invoke(candidate,cycle,old={},clock=self.now+310)
                self.assertFalse(sel)
                self.assertEqual(len(calls),1)
                self.assertIn('/deals/',calls[0])
                self.assertFalse(profit.positions(b))

    def test_phase1_gate_deferral_does_not_bypass_required_actual_flow(self):
        c=self.fx.candidate()
        with patch.dict(os.environ,{'BZU_V176_FLOW_REQUIRED':'true'}):
            self.assertTrue(gate.check(c,{},self.fx.fx.book,self.now,defer_flow=True)['ok'])
            self.assertFalse(gate.check(c,{},self.fx.fx.book,self.now)['ok'])
            adverse={'success':True,'data':[dict(t=self.now+50-i,T=2,M=2,p=100.,v=1.) for i in range(10)]}
            cycle,calls=self.cycle(c,tape=adverse)
            sel,_,_=self.fx.invoke(c,cycle,old={},clock=self.now+310)
            self.assertFalse(sel)
            self.assertEqual(len(calls),1)

    def test_active_open_stop_and_limit_expiry_parity_without_new_flow(self):
        # Real native placements followed by normal lifecycle processing on
        # identical candles/ticker, new phase2 never polls active orders.
        for order in ('MARKET','LIMIT'):
            with self.subTest(order=order):
                c=self.fx.candidate(order)
                cycle,calls=self.cycle(c)
                selected,prior,_=self.fx.invoke(c,cycle,old={},clock=self.now+310)
                self.assertTrue(selected)
                a,=profit.positions(prior)
                prior.setdefault('started_ts',self.now)
                prior['last_run_ts']=self.now
                now=self.now+(120000 if order=='MARKET' else 960000)
                px=a['stop']-.02 if order=='MARKET' else a['entry']+.05
                candles=[]
                for t in range((self.now//60000+1)*60000,now//60000*60000,60000):
                    candles.append(dict(t=t//1000,o=px,h=px+.01,l=px-.01,c=px,v=100.))
                calls.clear()
                def forbidden(*args,**kw):
                    calls.append('unexpected');raise AssertionError('no finalist')
                env={'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA',
                     'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_RUN_ATTEMPT':'1',
                     'ALFA_PAPER_CAT_A_GUARDS':'true','BZU_V171_ASSET_DNA':'true',
                     'ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
                with patch.dict(os.environ,env),patch('time.time_ns',return_value=now*1000000),patch('time.time',return_value=now/1000):
                    runtime._paper_environment()
                    os.environ.update(env)
                    base=sc.run_scan(fetcher=fixture,now_ms=now,primary_profit=True,apply_locks=False)
                    row=next(x for x in base['instruments'] if x['symbol']==c['symbol'])
                    row.update(quote_valid=True,analysis_fresh=False,trend_tick_valid=True,quote_ts=now,
                               bid=px,ask=px+.01,price=px,candles_1m=candles)
                    base['instruments']=[row];inputs=base.pop('_v164_inputs')
                    outputs=[];books=[]
                    for phase2 in (False,True):
                        book=deepcopy(prior);state=deepcopy(base)
                        state['health'].update(source='GITHUB_ACTIONS',microstructure_schedule='TWO_PHASE' if phase2 else 'DEPTH_LAST')
                        result=pilot.run(profit.update,True,sc,book,state,deepcopy(inputs),allow_new=True,flow={},
                                         opposing_zone=True,jit_depth_fetcher=forbidden,two_phase=phase2)
                        outputs.append(result);books.append(book)
                self.assertEqual(calls,[])
                slot=profit.slot(c['symbol'])
                self.assertEqual(books[0].get(slot+'_active'),books[1].get(slot+'_active'))
                self.assertEqual(books[0].get(slot+'_history'),books[1].get(slot+'_history'))
                self.assertEqual(books[0].get(slot+'_unfilled'),books[1].get(slot+'_unfilled'))
                self.assertFalse(profit.positions(books[1]))
                stream=slot+('_history' if order=='MARKET' else '_unfilled')
                self.assertEqual(books[1][stream][-1]['reason'],'STOP' if order=='MARKET' else 'LIMIT_EXPIRED')
                self.assertEqual(outputs[1]['two_phase_scan']['stage2']['attempts'],0)


class Phase1Collector(TestCase):
    def test_12_pair_scan_defers_no_depth_or_deals_and_keeps_metadata(self):
        now=1798358400000
        calls=[]
        def fetch(url,timeout=7.):
            calls.append(url)
            return fixture(url)
        prior={'universe':{'active_symbols':list(atlas_roster.NAMES)}}
        with patch.dict(os.environ,{'BZU_V164_PAPER':'true','ALFA_PRIMARY_DEPTH_LAST':'true'},clear=True),atlas_roster.cycle(prior,False):
            state=sc.run_scan(fetcher=fetch,now_ms=now,primary_profit=True,two_phase=True,trade_flow_diagnostics=True)
        self.assertEqual(state['health']['expected_assets'],12)
        self.assertEqual(state['health']['microstructure_schedule'],'TWO_PHASE')
        self.assertEqual(state['health']['two_phase_scan']['expected_assets'],12)
        self.assertEqual(state['health']['two_phase_scan']['initial_deals_gets'],0)
        self.assertEqual(state['health']['two_phase_scan']['initial_depth_gets'],0)
        self.assertFalse(any('/depth/' in u or '/deals/' in u for u in calls))
        self.assertTrue(any('/kline/' in u for u in calls))
        self.assertTrue(any('/ticker' in u for u in calls))
        self.assertEqual(state['_v164_flow'],{})

    def test_guarded_native_only_and_off_independent(self):
        with TemporaryDirectory() as d:
            root=Path(d)/'.alfa-state'
            with patch.dict(os.environ,{},clear=True):
                self.assertRaises(ValueError,runtime.run_one,root,two_phase=True)
                self.assertRaises(ValueError,runtime.run_one,root,depth_fallback=True)
                self.assertFalse(root.exists())
        self.assertFalse(pilot.phase_two_authorized({},1,1))
        self.assertFalse(jit.Cycle(lambda *args,**kw:None,1,two_phase=True)._deals_allowed({},1,1))

    def test_cli_independent_switches_and_guard(self):
        import sys
        with patch.object(runtime,'_ordinary_atlas_cli',side_effect=lambda *a,**kw:dict(keep_alive=True,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True)),patch.object(runtime,'run_one',return_value={'updated_ts':1,'health':{'status':'OK','fresh_quotes':7}}) as run:
            for flags,phase2,fallback in (([],False,False),(['--atlas-native'],True,True),
                    (['--atlas-native','--atlas-depth-fallback-off'],True,False),
                    (['--atlas-native','--atlas-two-phase-off'],False,False)):
                with patch.object(sys,'argv',['alfa_runtime.py']+flags):
                    self.assertEqual(runtime.main(),0)
                self.assertEqual(run.call_args.kwargs.get('two_phase',False),phase2)
                self.assertEqual(run.call_args.kwargs.get('depth_fallback',False),fallback)

    def test_guarded_persisted_cycle_defers_actual_wire_and_reconciles_primary(self):
        from shutil import copytree
        from threading import Lock
        from test_atlas_intraday import NOW
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            roots=[Path(d)/tag/'alfa-private'/'.alfa-state' for tag in ('off','on')]
            for root in roots:root.parent.mkdir(parents=True)
            first=NOW-120000
            with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                runtime.run_one(roots[0],bootstrap=True,fetcher=fixture)
            copytree(roots[0],roots[1],symlinks=True)
            outputs=[];rosters=[]
            for i,root in enumerate(roots):
                env={'RUNNER_TEMP':str(root.parent.parent),'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                     'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                     'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                     'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                     'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234',
                     'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
                calls=[];lock=Lock()
                def collect(session,url,timeout=7.):
                    with lock:calls.append(url)
                    return fixture(url)
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=NOW*1000000),patch('time.monotonic',return_value=1.),patch.object(market.MarketSession,'__call__',new=collect),patch.object(market.MarketSession,'fetch_jit_scoped',side_effect=AssertionError('unexpected finalist')):
                    if i:
                        import sys
                        with patch.object(sys,'argv',['alfa_runtime.py','--atlas-native','--atlas-depth-fallback-off','--state-dir',str(root)]),patch('os.umask'):
                            self.assertEqual(runtime.main(),0)
                        state=json.loads((root/'current'/runtime.STATE).read_text())
                        diagnostic=state['main_summary']['decision_audit']['alt_origin_audit']['first_passage_diagnostics']
                        self.assertEqual(diagnostic['status'],'OBSERVED')
                    else:
                        state=runtime.run_one(root,**runtime._ordinary_atlas_cli(root,False),jit_deals_refresh=True)
                outputs.append(state);rosters.append(calls)
            self.assertGreater(sum('/deals/' in u or '/depth/' in u for u in rosters[0]),0)
            self.assertEqual(sum('/deals/' in u or '/depth/' in u for u in rosters[1]),0)
            self.assertEqual(sorted(u for u in rosters[0] if '/deals/' not in u and '/depth/' not in u),sorted(rosters[1]))
            old,new=(x['main_summary'] for x in outputs)
            for key in ('balance_usdt','equity_usdt','admissions','trades','open_count','cycles'):
                self.assertEqual(old[key],new[key])
            self.assertEqual(new['two_phase_scan']['stage2']['attempts'],0)
            self.assertEqual(new['strategy_comparison']['status'],'UNPAIRED_PHASE2_FLOW_UNAVAILABLE')
            self.assertNotIn('depth_target_freshness',new)


class AlphaRankingTests(TestCase):
    def setUp(self):
        import atlas_alpha_rank
        self.rank = atlas_alpha_rank
        self.a = dict(symbol='A', side=1, order_type='LIMIT', entry=100., stop=95.,
                      sizing=dict(v168_net_tp_usd=12., portfolio_reserved_risk_usd=6.))
        self.b = dict(self.a, symbol='B')
        self.report = {}

    def order(self, rows=()):
        return self.rank.order([self.a, self.b], rows, self.report)

    def test_default_off_and_non_mutating_stable_order(self):
        with patch.dict(os.environ, {}, clear=True):
            with patch.object(self.rank, 'ALFA_PAPER_ALPHA_RANKING', False):
                os.environ['ALFA_PAPER_ALPHA_RANKING'] = 'ON'
                self.assertFalse(self.rank.enabled())
            with patch.object(self.rank, 'ALFA_PAPER_ALPHA_RANKING', True):
                self.assertTrue(self.rank.enabled())
                os.environ['ALFA_PAPER_ALPHA_RANKING'] = 'OFF'
                self.assertFalse(self.rank.enabled())
        frozen = deepcopy([self.a, self.b])
        self.assertEqual(self.order(), frozen)
        self.b['sizing'] = dict(self.a['sizing'], v168_net_tp_usd=18.)
        frozen = deepcopy([self.a, self.b])
        ranked = self.order()
        self.assertIs(ranked[0], self.b)
        self.assertIs(ranked[1], self.a)
        self.assertEqual([self.a, self.b], frozen)
        self.assertEqual([3., 2.], [r['net_rr'] for r in self.report['top']])
        self.assertEqual([2, 1], [r['baseline_rank'] for r in self.report['top']])
        self.assertEqual(self.rank.order([self.a], [], {}), [self.a])
        self.assertEqual(self.rank.order([], [], {}), [])

    def test_funding_and_relative_reverse_for_short(self):
        for data in [dict(funding_rate=-.0001),
                     dict(relative_strength=dict(available=True, relative_atr=1.))]:
            rows = [dict(symbol='B', **data)]
            for side, first in [(1, self.b), (-1, self.a)]:
                self.a['side'] = self.b['side'] = side
                self.assertIs(self.order(rows)[0], first)

    def test_zone_h4_nearest_barrier_and_net_tp(self):
        self.b['primary_alt_horizon_proof'] = dict(source=dict(step=14400000, native_level=115.))
        self.a['primary_alt_horizon_proof'] = dict(source=dict(
            source_type='OPPOSING_ZONE', zone=dict(side=-1, low=110., high=111.)))
        self.assertIs(self.order()[0], self.b)
        self.b['v1684_barrier_levels'] = [90., 107., 105.]
        self.assertIs(self.order()[0], self.a)
        self.assertEqual([2., 1.], [r['room_r'] for r in self.report['top']])
        self.b['sizing'] = dict(v168_net_tp_usd=15., portfolio_reserved_risk_usd=7.5)
        self.assertIs(self.order()[0], self.b)

    def test_missing_and_bad_auxiliary_data_neutral(self):
        for bad in (None, True, {}, 'N/A', float('nan'), float('inf'), 10**400):
            self.b.update(primary_alt_horizon_proof=bad, v1684_barrier_levels=bad)
            self.assertIs(self.order([dict(symbol='B', relative_strength=bad, funding_rate=bad)])[0], self.a)
            row = self.report['top'][1]
            self.assertEqual([0., 0., 0.], [row['points'][k] for k in ('relative', 'funding', 'room')])
            json.dumps(self.report, allow_nan=False)

    def test_phase2_order_only_preserves_existing_cooldown(self):
        from types import SimpleNamespace
        self.b['sizing'] = dict(self.a['sizing'], v168_net_tp_usd=18.)
        pool = [self.a, self.b]
        for flag, expected in [('OFF', pool), ('ON', pool[::-1])]:
            report = {}
            with patch.object(self.rank, 'ALFA_PAPER_ALPHA_RANKING', flag == 'ON'), \
                 patch.dict(os.environ, ALFA_PAPER_ALPHA_RANKING='ON'), \
                 patch.object(profit, 'is_quiet_hours', return_value=False), \
                 patch.object(profit, 'ranked_candidates', return_value=pool), \
                 patch.object(profit, '_phase2_cooling', return_value=True) as cooling:
                self.assertEqual([], profit.admit_ranked(
                    None, {}, pool, 123, {}, {}, primary_depth_required=True,
                    primary_depth_refresh=SimpleNamespace(_two_phase=True),
                    alpha_context=([], report)))
                self.assertEqual(expected, [call.args[1] for call in cooling.call_args_list])
                self.assertEqual(bool(report), flag == 'ON')


class EntryQualityTests(TestCase):
    def setUp(self):
        import atlas_entry_quality as quality
        self.q = quality
        self.now = 1800000000000
        self.bars = [sc.Bar(self.now-i*60000, 100., 104., 96., 101., 1.) for i in range(100, 0, -1)]
        self.c = dict(symbol='A', v167_route='LOCAL_M5_BOS', side=1, entry=102.,
                      order_type='MARKET', retest_level=100., signal_known_ts=self.now,
                      tick=1., bid=101., ask=102., quote_ts=self.now)

    def test_default_off_and_immediate_veto(self):
        with patch.dict(os.environ, {self.q.FLAG:'ON'}):
            self.assertFalse(self.q.enabled())
            with patch.object(self.q, 'RELEASE', True):
                self.assertTrue(self.q.enabled())
                os.environ[self.q.FLAG] = 'OFF'
                self.assertFalse(self.q.enabled())

    def test_reclaim_must_close_through_level_and_have_body(self):
        for s in (-1, 1):
            c = dict(self.c, side=s)
            def reason(o, close):
                b = sc.Bar(self.now-60000, o, 104., 96., close, 1.)
                return self.q.veto(c, self.bars[:-1]+[b], self.now)
            self.assertIsNone(reason(100., 100.+s))
            self.assertEqual(reason(100.-s, 100.), 'ENTRY_LEVEL_LOST')
            self.assertEqual(reason(100.+2*s, 100.+s), 'ENTRY_BODY_UNCONFIRMED')
            self.assertEqual(reason(100., 100.-s), 'ENTRY_M5_M15_OPPOSED')

    def test_limit_includes_penetration_and_keeps_adaptive(self):
        for s in (-1, 1):
            c = dict(self.c, side=s, v167_route='R24_FRESH_BASE_CONTINUATION', order_type='LIMIT',
                     bid=99., ask=101., entry=100.-2*s)
            self.assertIsNone(self.q.veto(c, self.bars, self.now))
            c['entry'] -= s
            self.assertEqual(self.q.veto(c, self.bars, self.now), 'ENTRY_LIMIT_OUT_OF_REACH')
            c['atlas_admission_model'] = 'ATLAS_INTRADAY_RECLAIM_1'
            self.assertIsNone(self.q.veto(c, self.bars, self.now))

    def test_causal_gaps_isolation_and_no_mutation(self):
        original = deepcopy(self.c)
        partial = sc.Bar(self.now, 100., 103., 84., 90., 1.)
        self.assertIsNone(self.q.veto(self.c, self.bars+[partial], self.now))
        for rows in (self.bars[1:], self.bars[:-1]+[self.bars[-2]], []):
            self.assertEqual(self.q.veto(self.c, rows, self.now), 'ENTRY_EVIDENCE_UNKNOWN')
        for changes in (dict(v168_market_break_retest={}), dict(v167_route='ST_LIMIT_RETEST'),
                        dict(order_type='LIMIT'), dict(v167_route='LOCAL_M5_CONTINUATION')):
            self.assertIsNone(self.q.veto(dict(self.c, **changes), [], self.now))
        self.assertEqual(original, self.c)

    def test_shared_lookup_keeps_micro_fallback(self):
        entries = profit.entries
        base = dict(self.c, quote_valid=True, analysis_fresh=True, trend_tick_valid=True,
                    contract_spec={'fixture':True})
        with patch.object(entries.st, 'context', return_value=dict(side=1, state='TREND', atr=2.)), \
             patch.object(entries.st, 'micro_pullback', return_value=None) as fallback, \
             patch.object(entries, 'short_pullback', return_value=None) as pull:
            def run(shared):
                return entries.select(sc, base, set(), self.now, m1=self.bars, m5=[], m15=[],
                                      h1=[], spec={}, share_pullback=shared)
            original = run(False)
            self.assertEqual((pull.call_count, fallback.call_count), (6, 3))
            pull.reset_mock()
            fallback.reset_mock()
            self.assertEqual(run(True), original)
            self.assertEqual((pull.call_count, fallback.call_count), (3, 3))

    def test_replay_sl_first_one_tick_expiry_and_costs(self):
        from research import setup_replay as study
        c = dict(self.c, entry=100., stop=95., tp=112., tick=1., order_type='LIMIT')
        tape = {self.now+i*60000:sc.Bar(self.now+i*60000, 101., 102., 100., 101., 1.)
                for i in range(16)}
        tape[self.now+15*60000] = sc.Bar(self.now+15*60000, 101., 113., 94., 100., 1.)
        end = self.now+240*60000
        self.assertEqual(study.settle(c, tape, self.now, end)[2], 'EXPIRED')
        tape[self.now] = sc.Bar(self.now, 101., 113., 94., 100., 1.)
        self.assertEqual(study.settle(c, tape, self.now, end)[1:], (-1., 'SL'))
        self.assertLess(study.pnl(c, 112.), 12.)
        self.assertIsNone(study.settle(c, {}, self.now, end))
        self.assertEqual(study.gate(study.metrics([]), study.metrics([])), 'UNKNOWN')
        before = study.metrics([(1, 2., 'TP'), (2, -1., 'SL')])
        for change in (dict(net_r=.9), dict(pf=1.9), dict(mdd=1.1)):
            self.assertEqual(study.gate(before, dict(before, **change)), 'REJECT')

    def test_inventory_counts_not_model_aliases(self):
        from research.setup_replay import inventory
        routes = inventory()
        self.assertEqual((len(profit.ALL_ROUTES), len(routes), sum(routes.values())), (19, 19, 14))
        self.assertFalse(routes['MEMORY_RETEST'])
        self.assertTrue(routes['SMC_SWEEP_MSS'])

    def test_ranked_native_rows_preserve_identity_and_reject_only_matching_model(self):
        import atlas_alpha_rank as ranking
        import atlas_intraday as pilot
        rows = [dict(t=b.ts//1000, o=b.open, h=b.high, l=b.low, c=b.close) for b in self.bars]
        instruments = [dict(symbol='A', _potential_series={'Min1':rows})]
        failed = dict(self.c, retest_level=102.)
        sibling = dict(failed, v168_market_break_retest={'model':'LOCAL_M5_BREAK_RETEST_MARKET'})
        queue = [self.c, failed, sibling]
        original = deepcopy(queue)
        with patch.object(self.q, 'RELEASE', True), patch.dict(os.environ, {self.q.FLAG:'ON'}):
            self.assertEqual(ranking.order(queue, instruments, {}), queue)
            token = pilot._SCOPE.set(dict(two_phase=True, nominal_ms=self.now))
            try:
                report = {}
                result = ranking.order(queue, instruments, report)
            finally:
                pilot._SCOPE.reset(token)
        self.assertEqual(original, queue)
        self.assertEqual([id(c) for c in result], [id(self.c), id(sibling)])
        self.assertEqual(report['entry_quality']['rejected'], {'ENTRY_LEVEL_LOST':1})
