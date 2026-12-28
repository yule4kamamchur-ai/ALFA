import time
import unittest
from mexc_lifecycle import advance
from mexc_pending_priority import (
    MAX_EVAL_EVENTS,
    diagnostics_scope,
    UNKNOWN,
    cancel_record,
    capture_placement_snapshot,
    diagnostic_fields,
    record_eval_event,
    record_pending_observation,
    retrospective_post_cancel,
)


class LimitDiagnosticsPR1V3Tests(unittest.TestCase):
    def setUp(self):
        self.scope=diagnostics_scope(True);self.scope.__enter__()
    def tearDown(self):self.scope.__exit__(None,None,None)
    def test_placement_snapshot_and_no_static_freshness_guess(self):
        now=1_800_000_000
        active = {"side": 1, "entry": 42.00, "risk": 0.50, "tick": 0.01, "placed_ts": now, "expires_ts": now+900000}
        old_rec = diagnostic_fields(active, now+900000, "LIMIT_EXPIRED")
        self.assertEqual(old_rec["quote_at_placement"], UNKNOWN)
        self.assertEqual(old_rec["initial_distance_atr_m1"], UNKNOWN)
        self.assertEqual(old_rec["data_source"], UNKNOWN)
        self.assertEqual(old_rec["data_freshness"], UNKNOWN)
        self.assertEqual(old_rec["eval_events"], UNKNOWN)
        pick = {"side": 1, "ask": 42.20, "trail_atr_m5": 0.25}
        item = {
            "ask": 42.20, "quote_source": "MEXC_TICKER_V1", "analysis_fresh": True, "quote_valid": True, "quote_ts": now-100,
            "candles_1m": [{"t": now//1000+i*60, "o":42.2,"h": 42.25, "l": 42.15, "c": 42.20} for i in range(-15, 0)],
        }
        capture_placement_snapshot(active, pick, item, now)
        capture_placement_snapshot(active, pick, {**item,'ask':43.0},now+1)
        rec = diagnostic_fields(active, now+900000, "LIMIT_EXPIRED")
        self.assertEqual(rec["quote_at_placement"], 42.20)
        self.assertEqual(rec["quote_ts_at_placement"],now-100)
        self.assertEqual(rec["initial_distance_atr_m1"], 2.0)
        self.assertEqual(rec["initial_distance_atr_m5"], 0.8)
        self.assertEqual(rec["data_source"], "MEXC_TICKER_V1")
        self.assertEqual(rec["data_freshness"], "FRESH")
        self.assertEqual(rec["eval_events"][0]["step"], "PLACED")
        self.assertEqual(rec["eval_events"][0]["ts"], now)
        self.assertEqual(rec["eval_events"][0]["observed_at_ms"], now)

    def test_timestamped_eval_events_prove_order_and_are_bounded(self):
        active = {
            "symbol": "LTC_USDT", "side": 1, "entry": 42.00, "stop": 41.50, "tp": 43.20,
            "risk": 0.50, "tick": 0.01, "phase": "PENDING_LIMIT", "placed_ts": 0,
            "expires_ts": 900000, "processed_until_ts": 0, "alpha_limit_strict": True,
            "quality": "OBSERVED_M1",
        }
        item = {
            "bid": 42.20, "ask": 42.21,
            "candles_1m": [
                {"t": 60, "o": 42.20, "h": 42.25, "l": 42.08, "c": 42.15},
                {"t": 900, "o": 42.15, "h": 42.16, "l": 41.90, "c": 41.95},
            ],
        }
        record_eval_event(active, "PLACED", 0)
        res = advance(active, item, 960000, round_price=lambda x: x, legacy_cursor=0)
        self.assertEqual(res["reason"], "LIMIT_EXPIRED")
        self.assertAlmostEqual(active["closest_price"], 42.08)
        rec = cancel_record(active, 960000, "LIMIT_EXPIRED")
        self.assertEqual([e["step"] for e in rec["eval_events"]], ["PLACED", "ADVANCE_EXPIRED", "CANCEL:LIMIT_EXPIRED"])
        for i in range(25):
            record_eval_event(active, f"S{i}", i)
        self.assertEqual(len(active["eval_events"]), MAX_EVAL_EVENTS)

    def test_retrospective_post_cancel_isolated_and_non_mutating(self):
        rec = {"side": 1, "entry": 42.00, "sl": 41.50, "tp": 43.20, "tick": 0.01, "ts": 900_000}
        snap = dict(rec)
        bars = [
            {"t": 840, "o":42.1,"h": 42.50, "l": 41.90, "c": 42.10},
            {"t": 960, "o":42.1,"h": 42.15, "l": 41.98, "c": 42.05},
            {"t": 1020, "o":42.1,"h": 43.25, "l": 42.05, "c": 43.20},
        ]
        out = retrospective_post_cancel(rec, bars, horizon_min=3)
        self.assertEqual(rec, snap)
        self.assertEqual(out["status"], "PRICE_PATH_PROXY_NOT_EXECUTION")
        self.assertEqual(out["first_post_cancel_1t_ts"], 960_000)
        self.assertEqual(out["post_cancel_outcome"], "TP_FIRST")
        self.assertEqual(retrospective_post_cancel(rec,bars[2:],horizon_min=3)["status"],UNKNOWN)
        amb=[dict(x) for x in bars];amb[1]["l"]=41.4;amb[1]["h"]=43.3
        self.assertEqual(retrospective_post_cancel(rec,amb,horizon_min=3)["post_cancel_outcome"],"AMBIGUOUS")

    def test_causal_unknown_and_native_sizing_fields(self):
        now=1_800_000_000
        a=dict(side=1,entry=42.,stop=41.5,tp=43.2,risk=.5,tick=.01,placed_ts=now,expires_ts=now+60000,
          sizing={'v168_reserved_margin_usd':75.,'v168_leverage':6,'portfolio_reserved_risk_usd':7.4},v171_entry={'kind':'ORIGIN_MID'})
        pick={'side':1,'reference':42.5}
        capture_placement_snapshot(a,pick,{'ask':42.5,'quote_valid':True,'analysis_fresh':True,'quote_ts':now+1},now)
        d=diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')
        self.assertEqual(d['quote_at_placement'],UNKNOWN)
        self.assertEqual(d['initial_distance_atr_m1'],UNKNOWN)
        self.assertEqual(d['margin_usd'],75.)
        self.assertEqual(d['leverage'],6.)
        self.assertEqual(d['selected_entry_type'],'ORIGIN_MID')
        unknown=diagnostic_fields({'v177_two_step_limit':True,'limit_ttl_min':15},now,'LIMIT_EXPIRED')
        self.assertEqual(unknown['selected_entry_type'],UNKNOWN)
        self.assertEqual(unknown['ttl_seconds'],UNKNOWN)
        self.assertEqual(unknown['nominal_ttl_seconds'],900)

    def test_nonprimary_scope_off_does_not_mutate_or_add_record(self):
        import copy
        a=dict(side=1,entry=42.,risk=.5,tick=.01,placed_ts=0,expires_ts=60000)
        before=copy.deepcopy(a)
        with diagnostics_scope(False):
            capture_placement_snapshot(a,{},None,0)
            record_eval_event(a,'PLACED',0)
            record_pending_observation(a,60000,42.2,42.05,tick=.01,bar_start=0)
            r=cancel_record(a,60000,'LIMIT_EXPIRED')
        self.assertEqual(a,before)
        self.assertNotIn('eval_events',r)
        self.assertNotIn('cancel_reason',r)

    def test_stale_placement_and_pre_reprice_quote_stay_unknown(self):
        now=1_800_000_000
        a=dict(side=1,entry=42.,risk=.5,tick=.01,placed_ts=now,expires_ts=now+60000)
        stale={'ask':42.2,'quote_ts':now-60001,'quote_valid':True,'analysis_fresh':True,
               'candles_1m':[{'t':now//1000-600+i*60,'o':42.1,'h':42.2,'l':42.,'c':42.1} for i in range(-15,0)]}
        capture_placement_snapshot(a,{},stale,now)
        d=diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')
        self.assertEqual(d['quote_at_placement'],UNKNOWN)
        self.assertNotIn('placed_atr_m1',a)
        a.update(v177_repriced_ts=now+30000,last_quote=42.2,last_quote_ts=now+20000,risk=1.)
        self.assertEqual(diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')['last_observed_distance_ticks'],UNKNOWN)

    def test_no_bar_expiry_persists_native_scanner_record(self):
        import mexc_multi_scanner as scanner
        now=1_800_000_000
        active=dict(symbol='LTC_USDT',side=1,entry=42.,stop=41.5,tp=43.2,risk=.5,tick=.01,phase='PENDING_LIMIT',
                    placed_ts=now-60000,expires_ts=now,processed_until_ts=now-60000,
                    alpha_limit_strict=True,quality='OBSERVED_M1',signal_id='TEST',model_schema=scanner.MODEL_SCHEMA)
        record_eval_event(active,'PLACED',now-60000,now-60000)
        memory={'oil_active':active,'_v167_slots':['oil']}
        state={'instruments':[{'symbol':'LTC_USDT','candles_1m':[],'quote_valid':False,'bid':42.2,'ask':42.21}]}
        scanner._advance_single_slot('oil','oil',state,memory,now_ms=now,advance_only=True)
        row=memory['oil_unfilled'][0]
        self.assertEqual(row['reason'],'LIMIT_EXPIRED')
        self.assertEqual(row['ts'],now)
        self.assertEqual(row['cancel_reason'],'LIMIT_EXPIRED')
        self.assertEqual([x['step'] for x in row['eval_events']],['PLACED','ADVANCE_EXPIRED','CANCEL:LIMIT_EXPIRED'])
        self.assertIsNone(memory['oil_active'])

    def test_overhead_under_100ms_per_1000(self):
        active = {"side": 1, "entry": 42.0, "risk": 0.5, "tick": 0.01, "placed_ts": 0, "expires_ts": 900000}
        t0 = time.perf_counter()
        for i in range(1000):
            record_pending_observation(active, 60000, 42.2, 42.05, tick=0.01,bar_start=0)
            diagnostic_fields(active, 900000, "LIMIT_EXPIRED")
        self.assertLess((time.perf_counter() - t0) * 1000.0, 100.0)


class LimitTerminalProjectionTests(unittest.TestCase):
    """Synthetic native transition only; never opens an external or real account."""
    def setUp(self):
        import copy
        self.now = 1798427000000
        self.placed = self.now - 960000
        self.expires = self.now - 60000
        self.slot = 'v168_ltc_usdt'
        self.profile = 'V168_PROFIT_5_7'
        self.session = {'id': 'ALFA_PAPER_CLEAN_START_20261223_V2', 'started_ts': self.now-86400000}
        self.identity = {'instance': 'fixture'}
        a = dict(symbol='LTC_USDT', side=1, entry=42., stop=41.5, tp=43.2,
                 risk=.5, tick=.01, phase='PENDING_LIMIT', placed_ts=self.placed,
                 expires_ts=self.expires, processed_until_ts=self.placed,
                 alpha_limit_strict=True, quality='OBSERVED_M1',
                 signal_id='PRIVATE_SIGNAL', trade_id='PRIVATE_SIGNAL', order_type='LIMIT',
                 alpha_profile=self.profile)
        with diagnostics_scope(True):
            record_eval_event(a, 'PLACED', self.placed, self.placed)
        self.old_book = {'_v167_slots': [self.slot], self.slot+'_active': a,
                         'last_run_ts': self.now-120000,
                         'v172_financial_session': copy.deepcopy(self.session),
                         self.slot+'_unfilled': [], self.slot+'_history': []}
        self.old_memory = self._memory(self.old_book)
        self.old_state = self._state(self.now-120000, [a])
        self.new_book = copy.deepcopy(self.old_book)
        self.new_book['last_run_ts'] = self.now
        self.new_memory = self._memory(self.new_book)
        self.state = self._state(self.now, [])

    def _memory(self, book):
        return {'parallel_v164': {'books': {self.profile: book}}, 'last_run_ts': book['last_run_ts']}

    def _state(self, ts, active):
        from copy import deepcopy
        return {'updated_ts': ts, 'main_profile': self.profile, 'main_status': 'OK',
                'main_summary': {'asof_ts': ts, 'financial_session': deepcopy(self.session)},
                'alfa_runtime': deepcopy(self.identity),
                'oil_slot': {'active_positions': []}, 'cm_slot': {'active_positions': deepcopy(active)},
                'metal_slot': {'active_positions': []}}

    def _expire(self):
        import mexc_multi_scanner as scanner
        self.new_book[self.slot+'_active']['model_schema'] = scanner.MODEL_SCHEMA
        with diagnostics_scope(True):
            scanner._advance_single_slot(self.slot, 'cm', {'instruments': [{
                'symbol': 'LTC_USDT', 'candles_1m': [], 'quote_valid': False,
                'bid': 42.2, 'ask': 42.21}]}, self.new_book, now_ms=self.now, advance_only=True)
        return self.new_book[self.slot+'_unfilled'][-1]

    def _project(self):
        from alfa_limit_terminal_projection import build
        return build(self.old_state, self.old_memory, self.state, self.new_memory, enabled=True)

    def test_native_expiry_display_regression(self):
        from copy import deepcopy
        import alfa_runtime as runtime
        row = self._expire()
        self.assertEqual(row['reason'], 'LIMIT_EXPIRED')
        snapshot = deepcopy((self.old_state,self.old_memory,self.state,self.new_memory))
        # Baseline regression: before the passive projection integration the
        # terminal is absent from the compact display despite the native row.
        getattr(runtime, '_display_limit_terminal', lambda *args:None)(
            self.state, self.old_state, self.old_memory, self.new_memory, True)
        self.assertIn('limit_terminal_receipts', self.state)
        out = self.state.pop('limit_terminal_receipts')
        self.assertEqual((self.old_state,self.old_memory,self.state,self.new_memory),snapshot)
        self.assertEqual(out['status'], 'OBSERVED')
        self.assertEqual(out['rows'], [dict(status='OBSERVED', symbol='LTC_USDT',
            placed_ts=self.placed, terminal_effective_ts=self.expires,
            cancel_processed_ts=self.now, reason='LIMIT_EXPIRED', processing_delay_ms=60000)])
        self.assertNotIn('PRIVATE_SIGNAL', str(out))

    def test_admin_reason_has_no_delay(self):
        a=self.new_book[self.slot+'_active']
        with diagnostics_scope(True):
            rec=cancel_record(a,self.now,'LIMIT_PRICE_MOVED_AWAY',
                              manual_actor='PRIVATE_ACTOR', replacement_signal_id='PRIVATE_SIGNAL_2')
        self.new_book[self.slot+'_unfilled']=[rec]
        self.new_book[self.slot+'_active']=None
        out=self._project()
        self.assertEqual(out['rows'][0]['reason'],'LIMIT_PRICE_MOVED_AWAY')
        self.assertEqual(out['rows'][0]['processing_delay_ms'],0)
        self.assertNotIn('PRIVATE',str(out))

    def test_missing_terminal_is_unknown_not_ttl_guess(self):
        self.new_book[self.slot+'_active']=None
        out=self._project()
        self.assertEqual((out['status'],out['unknown_n'],out['rows']),('INCOMPLETE',1,[]))

    def test_pending_still_present_is_not_terminal(self):
        self.state=self._state(self.now,[self.new_book[self.slot+'_active']])
        self.assertEqual(self._project()['rows'],[])
        self.assertEqual(self._project()['unknown_n'],0)

    def test_native_open_is_not_terminal(self):
        a=self.new_book[self.slot+'_active']
        a.update(phase='OPEN',opened_ts=self.expires-1000)
        self.state=self._state(self.now,[a])
        self.assertEqual(self._project()['rows'],[])
        self.assertEqual(self._project()['unknown_n'],0)

    def test_source_terminal_conflicts_fail_closed(self):
        from copy import deepcopy
        baseline=deepcopy(self._expire())
        def mutate(path,value):
            row=deepcopy(baseline)
            obj=row
            for k in path[:-1]:obj=obj[k]
            if value is None:obj.pop(path[-1],None)
            else:obj[path[-1]]=value
            self.new_book[self.slot+'_unfilled']=[row]
            self.assertEqual((self._project()['rows'],self._project()['unknown_n']),([],1),path)
        for path,value in [
            (('signal_id',),'OTHER'), (('quality',),'ADMIN_CANCEL'),
            (('source',),'SHADOW'), (('order_type',),'MARKET'),
            (('opened_ts',),self.expires), (('cancel_reason',),'LIMIT_MISSED_TARGET'),
            (('eval_events',1,'observed_at_ms'),None),
            (('eval_events',1,'ts'),self.expires-1),
            (('eval_events',1,'step'),'FILL_BAR'),
            (('eval_events',2,'observed_at_ms'),self.now+1),
            (('eval_events',2,'ts'),self.now-1)]:
            mutate(path,value)

    def test_duplicate_and_conflict_are_not_double_counted(self):
        from copy import deepcopy
        row=self._expire()
        self.new_book[self.slot+'_unfilled'] += [deepcopy(row)]
        out=self._project()
        self.assertEqual((len(out['rows']),out['duplicate_n']), (1,1))
        self.new_book[self.slot+'_unfilled'].append({**row,'signal_id':'CONFLICT'})
        out=self._project()
        self.assertEqual((out['rows'],out['unknown_n']),([],1))

    def test_stale_existing_receipt_or_current_open_blocks_projection(self):
        from copy import deepcopy
        row=self._expire()
        self.old_book[self.slot+'_unfilled']=[deepcopy(row)]
        self.assertEqual(self._project()['rows'],[])
        self.old_book[self.slot+'_unfilled']=[]
        a=deepcopy(self.old_book[self.slot+'_active'])
        a.update(phase='OPEN',opened_ts=self.expires-1000)
        self.new_book[self.slot+'_active']=a
        self.state=self._state(self.now,[a])
        out=self._project()
        self.assertEqual((out['rows'],out['unknown_n']),([],1))

    def test_cycle_scope_and_exception_fail_closed(self):
        from copy import deepcopy
        from unittest.mock import patch
        from alfa_limit_terminal_projection import build
        import alfa_runtime as runtime
        self._expire()
        self.assertEqual(build(self.old_state,self.old_memory,self.state,self.new_memory)['status'],'OFF')
        self.assertEqual(build(self.old_state,self.old_memory,self.state,self.new_memory,enabled=1)['status'],'OFF')
        snapshot=deepcopy(self.state)
        runtime._display_limit_terminal(self.state,self.old_state,self.old_memory,self.new_memory,False)
        self.assertEqual(self.state,snapshot)
        with patch('alfa_limit_terminal_projection.build',side_effect=RuntimeError):
            runtime._display_limit_terminal(self.state,self.old_state,self.old_memory,self.new_memory,True)
        self.assertEqual(self.state,snapshot)
        self.state['main_profile']='SHADOW'
        self.assertEqual(self._project()['status'],'UNKNOWN')

    def test_unpublished_prior_does_not_authorize_receipt(self):
        self._expire()
        self.old_state['cm_slot']['active_positions']=[]
        self.assertEqual(self._project()['status'],'UNKNOWN')


    def test_guarded_persisted_native_expiry_parity(self):
        """The real guarded run_one entry point, with only generated fixtures."""
        from copy import deepcopy
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from shutil import copytree
        from threading import Lock
        from unittest.mock import patch
        import json, os
        import alfa_runtime as runtime
        import alfa_public_market_session as market
        import mexc_paper_session_reset as reset
        from mexc_dashboard_events_v1717 import event_index
        from ops.alfa_ledger_guard import validate_pair
        from test_alfa_runtime import fixture, LedgerRecoveryRegressionTests
        from test_atlas_jit_depth_off import RefreshTests
        # Generate a genuine PAPER LIMIT with native admission, including a
        # JIT placement slightly after the nominal generation timestamp.
        native = RefreshTests(methodName='runTest')
        native.setUp()
        try:
            c=native.candidate('LIMIT')
            selected, book, _=native.invoke(c,native.cycle(c))
            self.assertEqual(len(selected),1)
            slot='v168_link_usdt'
            active=deepcopy(book[slot+'_active'])
            prior_when=native.now
        finally:
            native.doCleanups()
        self.assertGreater(active['placed_ts'],prior_when)
        now=active['expires_ts']+60000
        with TemporaryDirectory() as d, patch.dict(os.environ,{},clear=True):
            roots=[Path(d)/tag/'alfa-private'/'.alfa-state' for tag in ('off','on')]
            for root in roots:root.parent.mkdir(parents=True)
            root=roots[0]
            # Build only an isolated synthetic V2 session fixture. No actual
            # ALFA memory, runtime/workflow dispatch or network is used.
            LedgerRecoveryRegressionTests(methodName='runTest').seed(root)
            owner=json.loads((root/'identity.json').read_text())['instance']
            with patch.object(reset,'RESET_INSTANCE',owner):
                first=prior_when-240000
                with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                    runtime.run_one(root,fetcher=fixture)
                second=prior_when-120000
                os.environ.update(ALFA_RESET_PRIOR_RUNTIME_SHA='a'*40,ALFA_OWNER_SESSION_RESET_V2_APPROVED='true')
                with patch('time.time',return_value=second/1000),patch('time.time_ns',return_value=second*1000000):
                    runtime.run_one(root,fetcher=fixture)
                with patch('time.time',return_value=prior_when/1000),patch('time.time_ns',return_value=prior_when*1000000):
                    runtime.run_one(root,fetcher=fixture)
                previous=root/'current'
                before=json.loads((previous/runtime.STATE).read_text())
                mem=json.loads((previous/runtime.MEMORY).read_text())
                primary=mem['parallel_v164']['books'][self.profile]
                self.assertEqual(primary['v172_financial_session']['id'],reset.RESET_ID_V2)
                self.assertEqual(before['main_summary']['open_count'],0)
                primary[slot+'_active']=active
                primary['admissions']=primary.get('admissions',0)+1
                primary.setdefault('consumed_signals',{})[active['signal_id']]=active['placed_ts']
                for summary in (before['main_summary'],primary['last_summary']):
                    summary['open_count']=1
                    summary['admissions']+=1
                before['cm_slot']['active_positions']=[deepcopy(active)]
                validate_pair(before,mem)
                for name,value in ((runtime.STATE,before),(runtime.MEMORY,mem),(runtime.EVENTS,event_index(before))):
                    (previous/name).write_text(json.dumps(value))
                copytree(root,roots[1],symlinks=True)
                outcomes=[];rosters=[];books=[]
                for root,enable in zip(roots,(False,True)):
                    env={'RUNNER_TEMP':str(root.parent.parent),'ALFA_ATLAS_NATIVE_ALLOWED':'true',
                         'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA',
                         'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_REF':'refs/heads/main',
                         'GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                         'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false',
                         'ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false','ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,
                         'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234',
                         'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled',
                         'ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
                    calls=[];lock=Lock()
                    def collect(session,url,timeout=7.):
                        with lock:calls.append(url)
                        response=fixture(url)
                        if '/kline/LINK_USDT?' in url:
                            rows=response['data']
                            # All prices remain safely above the frozen LONG
                            # entry and below its missed-target threshold.
                            price=active['entry']+.05
                            for k,offset in (('open',0),('close',0),('high',.01),('low',-.01)):
                                rows[k]=[price+offset]*len(rows['time'])
                        return response
                    with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.),patch.object(market.MarketSession,'__call__',new=collect),patch.object(market.MarketSession,'fetch_jit_scoped',side_effect=AssertionError('unexpected finalist')),patch.object(runtime,'LIMIT_TERMINAL_DISPLAY_ENABLED',enable):
                        out=runtime.run_one(root,**runtime._ordinary_atlas_cli(root,False),jit_deals_refresh=True,two_phase=True)
                    raw=json.loads((root/'current'/runtime.MEMORY).read_text())
                    bk=raw['parallel_v164']['books'][self.profile]
                    self.assertEqual(bk[slot+'_unfilled'][-1]['reason'],'LIMIT_EXPIRED')
                    self.assertEqual(bk[slot+'_unfilled'][-1]['ts'],active['expires_ts'])
                    self.assertIsNone(bk[slot+'_active'])
                    self.assertEqual(out['main_summary']['two_phase_scan']['stage2']['attempts'],0)
                    outcomes.append(out);rosters.append(sorted(calls));books.append(bk)
                self.assertEqual(rosters[0],rosters[1])
                self.assertEqual(books[0],books[1])
                self.assertNotIn('limit_terminal_receipts',outcomes[0])
                receipt=outcomes[1]['limit_terminal_receipts']
                self.assertEqual(receipt['rows'],[dict(status='OBSERVED',symbol='LINK_USDT',
                    placed_ts=active['placed_ts'],terminal_effective_ts=active['expires_ts'],
                    cancel_processed_ts=now,reason='LIMIT_EXPIRED',processing_delay_ms=60000)])
                self.assertEqual(event_index(outcomes[0]),event_index(outcomes[1]))


    def test_native_missed_target_and_quiet_expiry(self):
        import mexc_multi_scanner as scanner
        a=self.new_book[self.slot+'_active']
        a['model_schema']=scanner.MODEL_SCHEMA
        # A valid closed full M1 beyond 75% of target without entry touch,
        # before expiry. The lifecycle, not the display, supplies the reason.
        t=(self.expires//60000-1)*60
        with diagnostics_scope(True):
            scanner._advance_single_slot(self.slot,'cm',{'instruments':[{
                'symbol':'LTC_USDT','candles_1m':[dict(t=t,o=42.5,h=43.0,l=42.4,c=42.9)],
                'quote_valid':False,'bid':42.9,'ask':42.91}]},self.new_book,now_ms=self.now,advance_only=True)
        native=self.new_book[self.slot+'_unfilled'][-1]
        self.assertEqual(native['reason'],'LIMIT_MISSED_TARGET')
        self.assertEqual(self._project()['rows'][0]['terminal_effective_ts'],native['ts'])
        self.assertEqual(self._project()['rows'][0]['reason'],'LIMIT_MISSED_TARGET')
        # Same native expiry can be reclassified by the existing quiet cutoff.
        self.setUp()
        self.old_book[self.slot+'_active']['alfa_night_expiry_ts']=self.expires
        self.new_book[self.slot+'_active']['alfa_night_expiry_ts']=self.expires
        native=self._expire()
        self.assertEqual(native['reason'],'LIMIT_QUIET_HOURS')
        self.assertEqual(native['quality'],'ADMIN_CANCEL')
        self.assertEqual(self._project()['rows'][0]['reason'],'LIMIT_QUIET_HOURS')

    def test_prior_session_and_malformed_receipt_bound(self):
        self._expire()
        self.old_book['v172_financial_session']['started_ts']=self.placed+1
        self.new_book['v172_financial_session']['started_ts']=self.placed+1
        for state in (self.old_state,self.state):
            state['main_summary']['financial_session']['started_ts']=self.placed+1
        self.assertEqual((self._project()['rows'],self._project()['unknown_n']),([],1))
        self.setUp()
        row=self._expire()
        self.new_book[self.slot+'_unfilled']=[row]*241
        self.assertEqual(self._project()['status'],'UNKNOWN')


    def test_contradictory_expiry_target_and_private_event_key(self):
        from copy import deepcopy
        native=deepcopy(self._expire())
        early=deepcopy(native)
        early['ts']=self.placed+60000
        early['eval_events'][1]['ts']=early['ts']
        self.new_book[self.slot+'_unfilled']=[early]
        self.assertEqual(self._project()['rows'],[], 'cannot invent earlier ordinary expiry')
        early['ttl_seconds']=60
        self.assertEqual(self._project()['rows'],[], 'matching rounded TTL is not a native cap witness')
        for end in (self.now-123,(self.expires//60000+1)*60000):
            target=deepcopy(native)
            target.update(reason='LIMIT_MISSED_TARGET',cancel_reason='LIMIT_MISSED_TARGET',ts=end)
            target['eval_events'][1].update(step='ADVANCE_MISSED_TARGET',ts=end)
            target['eval_events'][2]['step']='CANCEL:LIMIT_MISSED_TARGET'
            self.new_book[self.slot+'_unfilled']=[target]
            self.assertEqual(self._project()['rows'],[], 'missed-target terminal must be pre-expiry minute end')
        self.old_book[self.slot+'_active']['signal_event_key']='PRIVATE_EVENT_A'
        native['signal_event_key']='PRIVATE_EVENT_B'
        self.new_book[self.slot+'_unfilled']=[native]
        self.assertEqual(self._project()['rows'],[], 'conflicting event key')
        native['signal_event_key']='PRIVATE_EVENT_A'
        self.assertEqual(len(self._project()['rows']),1)
        native.pop('signal_event_key')
        self.assertEqual(self._project()['rows'],[])

    def test_native_v176_cap_and_explicit_prior_quiet_cutoff(self):
        import mexc_signal_gate_v176 as gate
        from unittest.mock import patch
        import os
        # ALFA runtime strips inherited BZU overrides, V176 native max is15m.
        old=self.old_book[self.slot+'_active']
        current=self.new_book[self.slot+'_active']
        old['expires_ts']=current['expires_ts']=self.placed+1800000
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(gate.cap_pending_expiry([current],self.now),1)
        self.assertEqual(current['expires_ts'],self.expires)
        row=self._expire()
        self.assertEqual(row['ttl_seconds'],900)
        self.assertEqual(self._project()['rows'][0]['terminal_effective_ts'],self.expires)
        row['ttl_seconds']=899
        self.assertEqual(self._project()['rows'],[])
        self.setUp()
        self.new_book[self.slot+'_active']['alfa_night_expiry_ts']=self.expires
        row=self._expire()
        self.assertEqual(row['reason'],'LIMIT_QUIET_HOURS')
        self.assertEqual(self._project()['rows'],[], 'quiet cutoff must be previously witnessed')
        self.old_book[self.slot+'_active']['alfa_night_expiry_ts']=self.expires
        self.assertEqual(self._project()['rows'][0]['reason'],'LIMIT_QUIET_HOURS')


if __name__ == "__main__":
    unittest.main()
