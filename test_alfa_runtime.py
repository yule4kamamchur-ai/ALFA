"""ALFA-only isolated checks using generated synthetic market data."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import alfa_runtime as a
from test_alfa_target10_adaptive import AdaptiveTests  # every existing offline CI/runtime check
from test_alfa_alt_trend_pilot import PilotTests  # include in every existing offline CI/runtime check

SYMBOLS = ('BTC_USDT', 'SOL_USDT', 'LINK_USDT', 'LTC_USDT', 'APT_USDT',
           'ORDI_USDT', 'SUI_USDT', 'NEAR_USDT')
INTERVAL = {'Min1': 60, 'Min5': 300, 'Min15': 900, 'Min30': 1800,
            'Min60': 3600, 'Hour4': 14400, 'Hour8': 28800, 'Day1': 86400}


def fixture(url):
    a._market_url(url)
    u = urlsplit(url)
    q = parse_qs(u.query)
    now = int(time.time() * 1000)
    if u.path.endswith('/detail'):
        return {'success': True, 'data': [
            {'symbol': s, 'priceUnit': .001, 'contractSize': .1,
             'volUnit': 1, 'minVol': 1, 'maxVol': 10000, 'maxLeverage': 5}
            for s in SYMBOLS]}
    if u.path.endswith('/ticker'):
        return {'success': True, 'data': [
            {'symbol': s, 'lastPrice': 100, 'bid1': 99.99, 'ask1': 100.01,
             'holdVol': 50000, 'fundingRate': 0, 'timestamp': now}
            for s in SYMBOLS]}
    if '/depth/' in u.path:
        return {'data': {'timestamp': now, 'asks': [[100.01, 3, 80]],
                         'bids': [[99.99, 3, 80]]}}
    if '/deals/' in u.path:
        return {'data': [{'t': now, 'T': 1, 'M': 2, 'p': 100, 'v': .1}]}
    if u.path.endswith('/funding_rate/history'):
        return {'data': {'resultList': [], 'totalCount': 0}}
    step = INTERVAL[q['interval'][0]]
    end = int(q['end'][0]) // step * step
    times = list(range(end - 180 * step, end, step))
    close = [99.9 + .001 * i for i in range(len(times))]
    return {'success': True, 'data': {'time': times, 'open': close, 'close': close,
            'high': [p+.02 for p in close], 'low': [p-.02 for p in close],
            'vol': [1_000] * len(times)}}


class MarketBoundaryTests(unittest.TestCase):
    def test_only_public_get_paths_and_queries(self):
        domain = a.PUBLIC_ORIGIN
        good = ['/api/v1/contract/ticker', '/api/v1/contract/detail',
                '/api/v1/contract/kline/SOL_USDT?interval=Min1&start=0&end=120',
                '/api/v1/contract/depth/SOL_USDT?limit=10',
                '/api/v1/contract/deals/SOL_USDT?limit=100',
                '/api/v1/contract/funding_rate/history?symbol=SOL_USDT&page_num=1&page_size=40']
        for path in good:
            self.assertEqual(a._market_url(domain + path), domain + path)
        bad = [domain + '/api/v1/private/order/submit',
               domain + '/api/v1/contract/ticker?token=none',
               domain + '/api/v1/contract/deals/SOL_USDT?limit=10&limit=100',
               domain + '/api/v1/contract/kline/SOL_USDT?interval=Min1&start=-1&end=120',
               domain + '/api/v1/contract/ticker#anchor',
               'https://api.mexc.com.evil.invalid/api/v1/contract/ticker',
               'http://api.mexc.com/api/v1/contract/detail']
        for url in bad:
            with self.subTest(url=url), self.assertRaises(ValueError):
                a._market_url(url)

    def test_inherited_profile_and_credentials_removed(self):
        with patch.dict(os.environ, {
                'BZU_PAPER_FINANCIAL_RESET':'true', 'BZU_ALLOW_NEW_ENTRIES':'false',
                'MEXC_FUTURES_BASE':'https://wrong.invalid', 'TELEGRAM_TOKEN':'fake',
                'GH_TOKEN':'fake', 'GITHUB_TOKEN':'fake'}):
            a._paper_environment()
            self.assertEqual(os.environ['MEXC_FUTURES_BASE'], a.PUBLIC_ORIGIN)
            self.assertEqual(os.environ['BZU_PAPER_FINANCIAL_RESET'], 'false')
            self.assertEqual(os.environ['BZU_DEPOSIT_USDT'], '100')
            self.assertTrue(all(k not in os.environ for k in
                ('TELEGRAM_TOKEN','GH_TOKEN','GITHUB_TOKEN','BZU_ALLOW_NEW_ENTRIES')))


class TargetOriginDiagnosticTests(unittest.TestCase):
    def candidate(self,origin='ALTERNATIVE_BASE',tp=104.,event='LINK_USDT:1:EVENT:123'):
        c=dict(symbol='LINK_USDT',signal_event_key=event,signal_id='PRIVATE_SIGNAL',v167_route='SMC_ORDER_BLOCK',
            model_schema='TEST_NATIVE',side=1,entry=100.,stop=98.,tp=tp,order_type='LIMIT',signal_known_ts=1000,
            target_kind='V1684_CONFIRMED_ZONE',primary_target_origin=origin)
        c['primary_target_frozen']=[c[k] for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')]
        return c

    def test_actual_audit_outcome_counts_dedup_and_no_private_export(self):
        from alfa_decision_audit import CycleAudit
        from alfa_target_origin_diagnostics import ALT_REASON
        self.assertNotIn('alt_origin_audit',CycleAudit(2000).finish({},[],[],[],[],[]))
        incomplete=CycleAudit(2000,origin_diagnostics=True);incomplete.errors=1
        self.assertEqual(incomplete.finish({},[],[],[],[],[])['alt_origin_audit']['status'],'INCOMPLETE')
        import alfa_primary_alt_horizon as horizon
        audit=CycleAudit(2000,origin_diagnostics=True)
        c=self.candidate();d=self.candidate(tp=105.);unknown=self.candidate(origin=None,event=None)
        unknown.pop('primary_target_frozen')
        native=self.candidate(origin='NATIVE_BASE')
        with horizon.cycle(2000,[{'symbol':c['symbol'],horizon.READY:1900}],True):
            horizon.note_diagnostic(c,2000,'NOT_ATTEMPTED_SOURCE_MISSING')
            horizon.note_diagnostic(d,2000,'NO_TP_FIRST')
            for x,reason in ((c,ALT_REASON),(dict(c),ALT_REASON),(d,ALT_REASON),(unknown,ALT_REASON),(native,'V171_PROBATION_NEEDS_EXPANSION')):
                audit.target(0,x,{'reason':reason})
            out=audit.finish({},[],[],[],[],[],final_rejections={})
        diag=out['alt_origin_audit']
        self.assertEqual(out['target_outcomes'][ALT_REASON],4)
        self.assertEqual(diag['alt_refusal_observations'],4)
        self.assertEqual(diag['target_observations'],5)
        self.assertEqual(diag['refused_origins']['ALTERNATIVE_BASE'],3)
        self.assertEqual(diag['refused_origins']['MISSING'],1)
        self.assertEqual(diag['refused_frozen']['MISSING'],1)
        self.assertEqual(diag['known_unique_refused_events'],1)
        self.assertEqual(diag['known_unique_refused_variants'],2)
        self.assertEqual(diag['unknown_event_identity_observations'],1)
        self.assertEqual(diag['unknown_variant_identity_observations'],1)
        self.assertEqual(diag['source_witness_status']['NOT_PUBLICLY_VERIFIED'],4)
        self.assertEqual(diag['history_status'],{'NOT_ATTEMPTED_SOURCE_MISSING':2,'NO_TP_FIRST':1,'NOT_EVALUATED_INVALID_ORIGIN':1})
        self.assertEqual(diag['known_unique_base_events'],1)
        self.assertEqual(diag['known_unique_base_variants'],2)
        self.assertEqual(diag['base_horizon_status']['NOT_ATTEMPTED_SOURCE_MISSING'],2)
        self.assertEqual(diag['base_unique_events_by_status']['NO_TP_FIRST'],1)
        self.assertNotIn('PRIVATE_SIGNAL',json.dumps(diag));self.assertNotIn('LINK_USDT:1:EVENT:123',json.dumps(diag))

    def test_source_witness_is_unsealed_and_clocks_fail_closed(self):
        import alfa_target_origin_diagnostics as diag
        import alfa_market_receipt_provenance as market
        from types import SimpleNamespace
        from copy import deepcopy
        c=self.candidate();s=diag.snapshot(c)
        source=dict(symbol=c['symbol'],confirmed_ms=1000,input_decode_receipt_clock=[1010,10],
            input_known_clock=[1011,11],observed_clock=[1020,20])
        source['source_id']=market.sha(source)
        row=dict(origin=c['primary_target_origin'],event_id=c['signal_event_key'],
            variant_id=market.sha(list(s[5])),frozen=c['primary_target_frozen'],
            raw_signal=dict(event_id=c['signal_event_key'],signal_known_ts=1000,actual_raw_observed=[1030,30]),
            target_assembly=[1040,40],target_source=source)
        def result(r):
            obs=SimpleNamespace(_alfa_alt_receipts={'failed':False,'targets':{'2000:LINK_USDT:target:1':r}})
            with patch.object(market,'current',return_value=obs) as private:
                normal=diag.summarize([s],[diag.ALT_REASON],2000)
                private.assert_not_called()
                self.assertEqual(normal['source_witness_status']['NOT_PUBLICLY_VERIFIED'],1)
            return diag.summarize([s],[diag.ALT_REASON],2000,include_unsealed=True,source_observer=obs)
        observed=result(row)
        self.assertEqual(observed['source_witness_status']['SOURCE_OBSERVED_UNSEALED'],1)
        self.assertEqual(observed['history_status']['BASE_DIAGNOSTIC_NOT_OBSERVED'],1)
        late=deepcopy(row);late['raw_signal']['actual_raw_observed']=[1041,41]
        self.assertEqual(result(late)['source_witness_status']['SOURCE_CLOCK_UNKNOWN'],1)
        missing=deepcopy(row);missing['target_source']=None
        self.assertEqual(result(missing)['source_witness_status']['SOURCE_MISSING'],1)
        unbound=deepcopy(row);unbound['variant_id']='bad'
        self.assertEqual(result(unbound)['source_witness_status']['SOURCE_UNBOUND'],1)
        self.assertEqual(diag.summarize([None],[diag.ALT_REASON],2000)['status'],'INCOMPLETE')


class DepthLastScheduleTests(unittest.TestCase):
    """Fixed identical source values and clocks; no internet or extra requests."""
    NOW=1800000000000

    def test_same_input_full_native_and_primary_parallel_parity(self):
        from collections import Counter
        from copy import deepcopy
        from threading import Lock
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        now=self.NOW
        # Existing primary/parallel funding populations differ in the first
        # open clock: the same raw response must not share completeness flags.
        positions=[{'symbol':s,'phase':'OPEN','opened_ts':now-120000,'placed_ts':now-120000,
                    'processed_until_ts':now-60000} for s in SYMBOLS if s!='BTC_USDT']
        mem={'oil_active':{'symbol':'LINK_USDT','phase':'OPEN','opened_ts':now-86400000,
                           'placed_ts':now-86400000,'processed_until_ts':now-60000,'model_schema':sc.MODEL_SCHEMA}}
        totals=[]; snapshots=[]; books=[]; outputs=[]
        for late in ('false','true'):
            calls=[];lock=Lock()
            def fetch(url):
                with lock:calls.append(url)
                if '/funding_rate/history' in url:
                    # Includes exact quote cutoff; future events excluded.
                    sym=parse_qs(urlsplit(url).query)['symbol'][0]
                    return {'data':{'totalCount':40,'resultList':[
                        {'symbol':sym,'settleTime':now-14400000,'fundingRate':.001},
                        {'symbol':sym,'settleTime':now,'fundingRate':.002},
                        {'symbol':sym,'settleTime':now+1,'fundingRate':.004}]}}
                return fixture(url)
            with patch.dict(os.environ), patch("time.time",return_value=now/1000), patch("time.time_ns",return_value=(now-1)*1000000), patch.object(par,'positions',return_value=positions):
                a._paper_environment()
                os.environ.pop('GITHUB_RUN_ID',None)
                os.environ['ALFA_PRIMARY_DEPTH_LAST']=late
                state=sc.run_scan(fetcher=fetch,now_ms=now,memory=deepcopy(mem),apply_locks=False,primary_profit=True)
                self.assertEqual(state['health']['microstructure_schedule'],'DEPTH_LAST' if late=='true' else 'ORIGINAL')
                funding=state['_v164_inputs']['LINK_USDT']['_v164_funding_fields']
                self.assertFalse(funding['funding_history_incomplete'])
                self.assertEqual([e['settleTime'] for e in funding['funding_events']],[now-14400000,now])
                link=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
                self.assertTrue(link['funding_history_incomplete'])
                self.assertEqual(link['funding_events'],funding['funding_events'])
                fs=[i for i,u in enumerate(calls) if '/funding_rate/history' in u]
                ds=[i for i,u in enumerate(calls) if '/depth/' in u]
                self.assertEqual((len(fs),len(ds)),(7,7))
                if late=='true':self.assertGreater(min(ds),max(fs))
                else:self.assertLess(max(ds),min(fs))
                self.assertEqual(sum('/deals/' in u for u in calls),7)
                totals.append(Counter(calls))
                # Only diagnostic latency is deliberately different; all
                # candidate/flow/funding/quote data and clocks must be exact.
                state['health'].pop('microstructure_schedule')
                state['health']['timings']={}
                snapshots.append(deepcopy(state))
                root={};out=par.update(sc,root,state,state.pop('_v164_inputs'),state.pop('_v164_flow'),
                    allow_new=True,primary_profit=True,allow_new_primary=True)
                self.assertEqual(out['accounts']['V168_PROFIT_5_7']['mode'],'PAPER_SEPARATE_ACCOUNT')
                books.append(root);outputs.append(out)
        self.assertEqual(totals[0],totals[1])
        self.assertEqual(snapshots[0],snapshots[1])
        self.assertEqual(books[0],books[1])
        self.assertEqual(outputs[0],outputs[1])

    def test_denial_and_per_request_error_no_extra_microstructure(self):
        from collections import Counter
        import mexc_multi_scanner as sc
        now=self.NOW
        def run(late,deny=False,off=False):
            calls=[]
            def fetch(url):
                calls.append(url)
                if deny:raise HTTPError(url,403,'Forbidden',None,None)
                if '/depth/LINK_USDT' in url or '/deals/SOL_USDT' in url:raise TimeoutError()
                return fixture(url)
            with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now-1)*1000000):
                a._paper_environment();os.environ['ALFA_PRIMARY_DEPTH_LAST']=late
                if off:os.environ['BZU_V164_FLOW']='false'
                state=sc.run_scan(fetcher=fetch,now_ms=now,primary_profit=True)
            return Counter(calls),state
        for deny,off in ((True,False),(False,True),(False,False)):
            a0,s0=run('false',deny,off);a1,s1=run('true',deny,off)
            self.assertEqual(a0,a1)
            self.assertEqual(s0.get('_v164_flow'),s1.get('_v164_flow'))
            if deny or off:self.assertFalse(any('/depth/' in u or '/deals/' in u for u in a1))
            else:
                self.assertEqual(s1['_v164_flow']['LINK_USDT']['depth_error'],'TimeoutError')
                self.assertEqual(s1['_v164_flow']['SOL_USDT']['deals_error'],'TimeoutError')


class RuntimeTests(unittest.TestCase):
    def test_foreign_state_is_not_bootstrapped(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            root.mkdir()
            (root / a.STATE).write_text('{}')
            with self.assertRaisesRegex(ValueError, 'empty independent ALFA state'):
                a.run_one(root, bootstrap=True, fetcher=fixture)
            self.assertFalse((root / 'current').exists())

    def test_actual_paper_entry_point_fixture_failure_and_resume(self):
        def denied(url):
            raise HTTPError(url, 403, 'Forbidden', None, None)

        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            root = Path(tmp) / '.alfa-state'
            from alfa_decision_audit import capture_private
            with capture_private() as trace:
                first = a.run_one(root, bootstrap=True, fetcher=fixture)
            coverage=first['main_summary']['decision_audit']
            self.assertEqual(coverage['status'],'OBSERVED')
            self.assertEqual(coverage['symbols'],7)
            self.assertEqual(coverage['fresh_quotes'],7)
            self.assertEqual(coverage['executable_size_unavailable'],7)
            self.assertEqual(coverage['private_persistence'],'NOT_OBSERVED_BY_SCANNER')
            self.assertEqual(coverage['private_persistence_scope'],'EXTERNAL_POST_PERSIST_DELIVERY')
            self.assertEqual(coverage['executable_size_status'],'NOT_COLLECTED_AS_EXECUTABLE_SIZE')
            self.assertEqual(first['main_summary']['relative_research']['mode'],'OBSERVATION_ONLY')
            self.assertIn('prepared',first['main_summary']['relative_research'])
            observed=first['main_summary']['alt_trend_research']
            self.assertEqual(observed['mode'],'OBSERVATION_ONLY')
            pilot=first['main_summary']['alt_trend_paper_pilot']
            self.assertEqual(pilot['mode'],'PAPER_ENTRY_FILTER')
            self.assertEqual(pilot['checked'],pilot['passed']+pilot['blocked_conflict']+pilot['blocked_unknown'])
            self.assertLessEqual(pilot['admitted'],pilot['passed'])
            self.assertEqual(pilot['actual_paper']['closed'],0)
            self.assertEqual(len(observed['symbols']),7)
            self.assertFalse(observed['prospective']['automatic_promotion'])
            self.assertTrue(all(set(v)=={'LONG','SHORT'} for v in observed['symbols'].values()))
            self.assertTrue(all('absolute_label' in row['relative_alpha'] for row in first['instruments'] if row.get('relative_alpha',{}).get('available')))
            self.assertEqual(len(trace),1)
            self.assertEqual(len(trace[0]['market']),7)
            self.assertNotIn('market',coverage)
            self.assertNotIn('targets',coverage)
            self.assertNotIn('raw_candidates',trace[0]['market'])
            before = (root / 'current').resolve()
            self.assertEqual(first['alfa_runtime']['project'], 'ALFA')
            self.assertEqual(first['alfa_runtime']['mode'], 'PAPER')
            adaptive=first['main_summary']['alfa_target10_adaptive']
            self.assertEqual(adaptive['mode'],'PASSIVE_FINAL_ELIGIBLE_POOL')
            self.assertNotIn(adaptive['status'],('OBSERVER_ERROR','RECEIPT_ERROR','DISABLED'))
            self.assertFalse(adaptive['promotion_evidence'])
            self.assertEqual(adaptive['cohorts']['closed'],0)
            self.assertEqual(first['main_summary']['initial_deposit'], 100)
            self.assertEqual(first['main_summary']['trades'], 0)
            self.assertEqual(first['manual_control']['mode'], 'DISABLED')
            self.assertEqual(first['health']['fresh_quotes'], 7)
            self.assertEqual(first['health']['fresh_analysis_count'], 7)
            self.assertEqual(first['closed_history'], [])
            self.assertTrue((before / a.EVENTS).is_file())
            with self.assertRaisesRegex(ValueError, 'Market data not ready'):
                a.run_one(root, fetcher=denied)
            self.assertEqual((root / 'current').resolve(), before)
            self.assertEqual(json.loads((before / a.STATE).read_text())['updated_ts'],
                             first['updated_ts'])
            second = a.run_one(root, fetcher=fixture)
            self.assertEqual(first['alfa_runtime'], second['alfa_runtime'])
            self.assertGreater(second['updated_ts'], first['updated_ts'])
            self.assertEqual(second['main_summary']['initial_deposit'], 100)

    def test_owner_only_local_private_trace_matches_committed_cycle(self):
        from alfa_private_audit import persist_committed_trace, run_private_cycle
        from alfa_decision_audit import capture_private
        from stat import S_IMODE
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state';dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            state,status=run_private_cycle(root,dest,bootstrap=True,fetcher=fixture)
            self.assertEqual(status,'COMMITTED_PRIVATE_TRACE_SAVED')
            files=list(dest.iterdir());self.assertEqual(len(files),1)
            self.assertEqual(S_IMODE(files[0].stat().st_mode),0o600)
            private=json.loads(files[0].read_text())
            self.assertEqual(private['asof_ts'],state['updated_ts'])
            self.assertIn('market',private['trace'])
            self.assertNotIn('market',state['main_summary']['decision_audit'])
            with self.assertRaises(FileExistsError):
                persist_committed_trace([private['trace']],root,state,dest)
            dest.chmod(0o755)
            with self.assertRaisesRegex(ValueError,'0700'):
                run_private_cycle(root,dest,fetcher=lambda _:self.fail('Must validate directory before scan'))
            with patch.dict(os.environ,{'GITHUB_ACTIONS':'true'}):
                with self.assertRaisesRegex(ValueError,'disabled in GitHub'):
                    run_private_cycle(root,dest,fetcher=lambda _:self.fail('Must not run in public workflow'))

    def test_private_close_outbox_deduplicates(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = {'closed_history': [{'trade_id':'SOL:fixture', 'closed_ts': 123,
                                         'symbol':'SOL_USDT', 'net_usd':2}]}
            a._reconcile_closures(root, state)
            a._reconcile_closures(root, state)
            entries = list((root / 'closure_events').glob('*.json'))
            self.assertEqual(len(entries), 1)
            self.assertEqual(json.loads(entries[0].read_text())['source'], 'ALFA_PAPER')


class LedgerRecoveryRegressionTests(unittest.TestCase):
    START = 1_797_752_700_000
    PROFILE = 'V168_PROFIT_5_7'

    def generation(self, when, cycles, *, close=False):
        closed = ([{'symbol': 'SOL_USDT', 'side': -1, 'trade_id': 'SOL:recovery-fixture',
                    'opened_ts': self.START - 120_000, 'closed_ts': self.START - 60_000,
                    'net_usd': -12.0}] if close else [])
        cash = 88.0 if close else 100.0
        summary = {'mode': 'PAPER_SEPARATE_ACCOUNT', 'started_ts': self.START - 180_000,
                   'asof_ts': when, 'initial_deposit': 100, 'cycles': cycles,
                   'balance_usdt': cash, 'equity_usdt': cash, 'trades': len(closed),
                   'wins': 0, 'realised_usdt': cash - 100.0, 'open_count': 0}
        state = {'main_profile': self.PROFILE, 'main_status': 'OK', 'main_summary': dict(summary),
                 'updated_ts': when, 'last_attempt_ts': when, 'instruments': [],
                 'manual_control': {'mode': 'DISABLED'},
                 'health': {'status': 'OK', 'fresh_quotes': 1, 'fresh_analysis_count': 1},
                 'closed_history': closed,
                 **{key: {'active_positions': []} for key in ('oil_slot', 'cm_slot', 'metal_slot')}}
        memory = {'last_run_ts': when, 'parallel_v164': {'books': {self.PROFILE: {
            'last_run_ts': when, 'started_ts': summary['started_ts'], 'cycles': cycles,
            'last_summary': dict(summary), '_v167_slots': ['v168_sol_usdt'],
            'v168_sol_usdt_history': closed,
        }}}}
        return state, memory

    def seed(self, root, *, orphan=False):
        from mexc_dashboard_events_v1717 import event_index

        root.mkdir()
        (root / '.lock').write_bytes(b'')
        identity = a._identity(root, True)
        state, memory = self.generation(self.START, 2, close=True)
        state['alfa_runtime'] = identity
        snapshots = root / 'snapshots'
        snapshots.mkdir()
        a._reconcile_closures(root, state)
        if orphan:
            return None
        previous = snapshots / f'{self.START}-000000000000'
        previous.mkdir()
        for name, value in ((a.STATE, state), (a.MEMORY, memory), (a.EVENTS, event_index(state))):
            (previous / name).write_text(json.dumps(value), encoding='utf-8')
        (root / 'current').symlink_to(Path('snapshots') / previous.name, target_is_directory=True)
        return previous

    def bytes_at(self, root, previous=None):
        paths = [root / 'identity.json', root / '.lock', *(root / 'closure_events').iterdir()]
        if previous is not None:
            paths.extend(previous / name for name in (a.STATE, a.MEMORY, a.EVENTS))
        return {path: path.read_bytes() for path in paths}

    def assert_retained(self, root, previous, before):
        self.assertEqual(self.bytes_at(root, previous), before)
        self.assertEqual(list((root / 'snapshots').iterdir()), [previous])
        self.assertEqual((root / 'current').resolve(), previous)

    def test_existing_valid_empty_memory_fails_before_scanner_or_outbox(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            previous = self.seed(root)
            (previous / a.MEMORY).write_bytes(b'{}')
            before = self.bytes_at(root, previous)
            with patch.object(a, '_reconcile_closures') as reconcile, patch.object(a, '_write_json') as publish:
                engine = unittest.mock.Mock()
                with self.assertRaisesRegex(ValueError, 'parallel PAPER container'):
                    a.run_one(root, run=engine, fetcher=fixture)
                engine.assert_not_called()
                reconcile.assert_not_called()
                publish.assert_not_called()
            self.assert_retained(root, previous, before)

    def test_consistent_staged_zero_ledger_cannot_overwrite_established_ledger(self):
        from ops.alfa_ledger_guard import validate_pair

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            previous = self.seed(root)
            before = self.bytes_at(root, previous)
            state, memory = self.generation(self.START + 120_000, 3)
            validate_pair(state, memory)
            staged = []

            def engine(output, memory_path, **kwargs):
                staged.append(output.parent)
                output.write_text(json.dumps(state), encoding='utf-8')
                memory_path.write_text(json.dumps(memory), encoding='utf-8')

            with patch.object(a, '_write_json', wraps=a._write_json) as publish:
                with self.assertRaisesRegex(ValueError, 'trade counts or cash policy reset'):
                    a.run_one(root, run=engine, fetcher=fixture)
                publish.assert_not_called()
            self.assertEqual(len(staged), 1)
            self.assertFalse(staged[0].exists())
            self.assert_retained(root, previous, before)

    def test_owner_clean_start_preserves_ledger_and_next_cycle(self):
        import mexc_paper_session_reset as reset
        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            root=Path(tmp)/'.alfa-state'
            self.seed(root)
            owner=json.loads((root/'identity.json').read_text())['instance']
            with patch.object(reset,'RESET_INSTANCE',owner):
                state=a.run_one(root,fetcher=fixture)
                summary=state['main_summary']
                self.assertEqual(summary['financial_session']['id'],reset.RESET_ID)
                self.assertEqual((summary['balance_usdt'],summary['trades'],summary['cycles'],summary['open_count']),(100,0,0,0))
                self.assertEqual(state['closed_history'],[])
                mem=json.loads((root/'current'/a.MEMORY).read_text())
                book=mem['parallel_v164']['books'][self.PROFILE]
                self.assertEqual(book['v168_sol_usdt_history'][0]['net_usd'],-12)
                self.assertEqual(len(list((root/'closure_events').iterdir())),1)
                again=a.run_one(root,fetcher=fixture)
                self.assertEqual(again['main_summary']['financial_session'],summary['financial_session'])
                self.assertEqual(again['main_summary']['cycles'],1)

    def test_owner_v2_flat_reset_preserves_archive_and_is_one_shot(self):
        import mexc_paper_session_reset as reset
        from copy import deepcopy
        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            root=Path(tmp)/'.alfa-state'
            self.seed(root)
            owner=json.loads((root/'identity.json').read_text())['instance']
            with patch.object(reset,'RESET_INSTANCE',owner):
                old=a.run_one(root,fetcher=fixture)
                oldmem=json.loads((root/'current'/a.MEMORY).read_text())
                prior=oldmem['parallel_v164']['books'][self.PROFILE]
                os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA']='a'*40
                expected=reset.archive_v1(prior,'a'*40)
                for name,value in [('reserved_usdt',None),('free_slots',1),('margin_used_usdt',1)]:
                    bad=deepcopy(prior);bad['last_summary'][name]=value;saved=deepcopy(bad)
                    self.assertEqual(reset.attempt_v2(bad,old['updated_ts']+1)['status'],'WAITING_CONFIRMED_FLAT')
                    self.assertEqual(bad,saved)
                for phase in ('OPEN','PENDING_LIMIT'):
                    bad=deepcopy(prior);bad['v168_sol_usdt_active']={'phase':phase};saved=deepcopy(bad)
                    self.assertEqual(reset.attempt_v2(bad,old['updated_ts']+1)['status'],'WAITING_CONFIRMED_FLAT')
                    self.assertEqual(bad,saved)
                import fcntl
                with (root/'.lock').open('a+') as held:
                    fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    os.environ['ALFA_OWNER_SESSION_RESET_V2_APPROVED']='true'
                    with self.assertRaises(BlockingIOError):a.run_one(root,fetcher=fixture)
                    self.assertEqual(json.loads((root/'current'/a.MEMORY).read_text()),oldmem)
                state=a.run_one(root,fetcher=fixture);summary=state['main_summary']
                self.assertEqual(summary['financial_session']['id'],reset.RESET_ID_V2)
                self.assertEqual((summary['balance_usdt'],summary['equity_usdt'],summary['trades'],summary['cycles'],summary['open_count']),(100,100,0,0,0))
                self.assertEqual(state['closed_history'],[])
                mem=json.loads((root/'current'/a.MEMORY).read_text())
                book=mem['parallel_v164']['books'][self.PROFILE]
                self.assertEqual(book[reset.ARCHIVE_V1],expected)
                from ops.alfa_ledger_guard import validate_transition
                with self.assertRaisesRegex(ValueError,'archive mismatch'):
                    validate_transition(old,oldmem,state,mem,prior_runtime_sha='b'*40)
                self.assertEqual(book['v168_sol_usdt_history'],prior['v168_sol_usdt_history'])
                self.assertEqual(len(list((root/'closure_events').iterdir())),1)
                os.environ['ALFA_OWNER_SESSION_RESET_V2_APPROVED']='true'
                again=a.run_one(root,fetcher=fixture)
                self.assertEqual(again['main_summary']['financial_session'],summary['financial_session'])
                self.assertEqual(again['main_summary']['cycles'],1)

    def test_orphaned_outbox_blocks_bootstrap_without_ledger_or_outbox_writes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            self.seed(root, orphan=True)
            self.assertTrue(list((root / 'closure_events').iterdir()))
            before = self.bytes_at(root)
            with patch.object(a, '_reconcile_closures') as reconcile, patch.object(a, '_write_json') as publish:
                engine = unittest.mock.Mock()
                with self.assertRaisesRegex(ValueError, 'Restore it; do not reset ALFA'):
                    a.run_one(root, bootstrap=True, run=engine, fetcher=fixture)
                engine.assert_not_called()
                reconcile.assert_not_called()
                publish.assert_not_called()
            self.assertEqual(self.bytes_at(root), before)
            self.assertEqual(list((root / 'snapshots').iterdir()), [])
            self.assertFalse((root / 'current').exists())
            self.assertFalse((root / 'current').is_symlink())



class TwoRiskSlotsTests(unittest.TestCase):
    NOW = 1800000000000

    def setUp(self):
        import mexc_profit_v168 as policy
        self.p = policy
        self.book = {'_v168_asof': self.NOW,
                     '_v167_slots': [policy.slot(sym) for sym in policy.universe.ACTIVE_SYMBOLS]}
        self.env = patch.dict(os.environ, {'BZU_SIDE_HEAT': 'true', 'BZU_SIDE_HEAT_STEPS': '1,0.5'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def candidate(self, symbol, side=1, order='MARKET', score=1):
        return dict(symbol=symbol, side=side, entry=100., stop=100.-side*2.,
                    tp=100.+side*6., risk=2., tick=.01, rr=3., order_type=order,
                    contract_spec=dict(contractSize=.01, volUnit=1, minVol=1, maxVol=10000, maxLeverage=5),
                    fee_rate=.0005, slippage_rate=.0002, v168=True, status='READY',
                    cluster='CRYPTO', cluster_ua='Крипто', short=symbol, label=symbol,
                    fee_tag='PAPER', mexc_url='', side_ua=str(side), setup='TEST',
                    setup_ua='TEST', price=100., score=score, alpha_profile=self.p.PROFILE,
                    signal_id='sig:'+symbol, v167_route='TEST', v167_expected={'expected_usd': score})

    def liquidation_fixture(self,c):
        import alfa_primary_liquidation as liq
        spec=c['contract_spec']
        raw={**spec,'symbol':c['symbol'],'minLeverage':1,'countryConfigContractMaxLeverage':0,
             'limitMaxVol':spec['maxVol'],'riskLimitType':'BY_VOLUME','riskLimitMode':'CUSTOM',
             'riskLongShortSwitch':0,'liquidationFeeRate':.0004,
             'riskLimitCustom':[dict(level=1,maxVol=spec['maxVol'],mmr=.01,imr=.10,maxLeverage=5)]}
        c.update(bid=c['entry'],ask=c['entry'],liquidation_metadata=liq.capture_detail(raw,self.NOW,liq.DETAIL_SOURCE),
                 liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=self.NOW,bid1=c['entry'],ask1=c['entry'],fairPrice=c['entry']),self.NOW))
        return c

    def native_target(self,c):
        self.liquidation_fixture(c)
        c[self.p.PRIMARY_TARGET_ORIGIN]='NATIVE_DETECTOR'
        c[self.p.PRIMARY_TARGET_FROZEN]=[c.get(k) for k in self.p.PRIMARY_TARGET_ID_FIELDS]
        return c

    def floor_candidate(self,*args,**kw):
        c=self.candidate(*args,**kw)
        c.update(tp=c['entry']+c['side']*c['risk']*2.90,rr=2.90,spread_cost_rate=0.)
        return self.native_target(c)

    def second_floor_candidate(self,symbol,side=-1,order='LIMIT',score=8):
        # Same portfolio test; larger natural stop/target distances in this
        # synthetic second candidate keeps the TP floor feasible with native geometry.
        c=self.candidate(symbol,side,order,score)
        c.update(stop=c['entry']-side*3.,risk=3.,tp=c['entry']+side*3.*2.75,rr=2.75,spread_cost_rate=0.)
        return self.native_target(c)

    def put(self, c, phase='OPEN', sizing=None):
        z = sizing if sizing is not None else self.p.size(c, self.book, target10_override=False)
        self.assertIsNotNone(z, c.get('alpha_execution_reason'))
        a = dict(c, sizing=z, phase=phase, initial_stop=c['stop'],
                 opened_ts=self.NOW-180000 if phase=='OPEN' else None,
                 placed_ts=self.NOW-180000, expires_ts=self.NOW+120000,
                 stop_effective_ts=self.NOW-60000, processed_until_ts=self.NOW,
                 quality='OBSERVED_M1', funding_status=self.p.GOOD_FUND, funding_r=0.,
                 v168_checked_ts=self.NOW, v168_checked_quote_ts=self.NOW,
                 v168_checked_quote=105. if c['side']==1 else 95., pnl_usd=0.)
        self.book[self.p.slot(c['symbol'])+'_active'] = a
        return a

    def test_clean_start_manual_open_settlement_and_stale_rejection(self):
        from copy import deepcopy
        import mexc_paper_session_reset as reset
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        active=self.put(self.candidate('LINK_USDT'))
        b['started_ts']=self.NOW-300000
        row={'symbol':active['symbol'],'cluster':'CRYPTO','bid':100.9,'ask':101.0,'quote_ts':self.NOW-1,'quote_valid':True,'analysis_fresh':True}
        before=deepcopy(b)
        self.assertEqual(reset.attempt(sc,b,{active['symbol']:(row,)},self.NOW)['status'],'WAITING_FRESH_QUOTE')
        self.assertEqual(b,before)
        row['quote_ts']=self.NOW
        with patch.object(sc,'advance',return_value=None):
            receipt=reset.attempt(sc,b,{active['symbol']:(row,)},self.NOW)
        self.assertEqual(receipt['status'],'RESET_DONE')
        self.assertEqual(p.positions(b),[])
        closed=b[p.slot(active['symbol'])+'_history'][0]
        self.assertEqual(closed['exit'],row['bid'])
        self.assertEqual(closed['financial_reset_id'],reset.RESET_ID)
        self.assertEqual(p.account_equity(b),(100,100))
        self.assertEqual(reset.attempt(sc,b,{},self.NOW)['status'],'ALREADY_RESET')

    def test_two_slots_and_aggregate_cap(self):
        p, b = self.p, self.book
        self.assertEqual(p.risk_slots(b,self.NOW)['free_slots'],2)
        first = self.put(self.candidate('LINK_USDT'))
        second = self.put(self.candidate('SOL_USDT',-1), 'PENDING_LIMIT')
        for a in (first, second):
            self.assertLessEqual(a['sizing']['deposit_usdt'],100./3)
            self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
            self.assertTrue(p.compatible_reservation(a))
        r,n,m = p.reservations(b,self.NOW)
        self.assertLessEqual(r,15.)
        self.assertLessEqual(n,500.)
        self.assertLessEqual(m,100.)
        self.assertEqual(p.risk_slots(b,self.NOW)['unprotected_count'],2)
        self.assertIsNone(p.size(self.candidate('SUI_USDT'),b))

    def test_protection_releases_only_risk_and_requires_fresh_net_profit(self):
        p,b = self.p,self.book
        first = self.put(self.candidate('LINK_USDT'))
        self.put(self.candidate('SOL_USDT',-1))
        initial = p.reservations(b,self.NOW)
        first.update(stop=100.,be_armed=True)
        self.assertIsNone(p.locked_profit(first,self.NOW))
        first.update(stop=102.,v168_checked_ts=self.NOW-120000)
        self.assertIsNone(p.locked_profit(first,self.NOW))
        first.update(v168_checked_ts=self.NOW)
        self.assertGreater(p.locked_profit(first,self.NOW),0)
        after = p.reservations(b,self.NOW)
        self.assertLess(after[0],initial[0])
        self.assertEqual(after[1:],initial[1:])
        self.assertEqual(p.risk_slots(b,self.NOW)['free_slots'],1)
        # Third collateral slice permits a fresh risk after verified protection.
        extra = self.put(self.candidate('SUI_USDT',-1))
        self.assertEqual(len(p.positions(b)),3)
        self.assertLessEqual(p.reservations(b,self.NOW)[2],100.)
        self.assertEqual(p.risk_slots(b,self.NOW)['unprotected_count'],2)
        self.assertIsNone(p.size(self.candidate('LTC_USDT'),b))
        # A stale lock can never grant more capacity; existing fills survive.
        first['v168_checked_ts']=self.NOW-120000
        self.assertEqual(p.risk_slots(b,self.NOW)['unprotected_count'],3)
        self.assertEqual(p.risk_slots(b,self.NOW)['free_slots'],0)

    def test_legacy_margin_and_reference_gates(self):
        p,b = self.p,self.book
        c=self.candidate('LINK_USDT')
        z=p.size(c,b,research=True)
        self.assertIsNotNone(z)
        a=self.put(c,sizing=z)
        before=dict(a['sizing'])
        a.update(be_armed=True,stop=102.)
        self.assertIsNone(p.size(self.candidate('SOL_USDT',-1),b))
        self.assertEqual(a['sizing'],before)

    def test_actual_same_cycle_admission_and_no_duplicate(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        candidates=[self.floor_candidate('LINK_USDT',score=10),
                    self.floor_candidate('LINK_USDT',score=9),
                    self.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8),
                    self.floor_candidate('NEAR_USDT',score=7)]
        from copy import deepcopy
        # Preserve the original fixed-5 scenario, then document the changed
        # capital consequence: equal best quantity chooses lower L=4, which
        # uses more collateral. Never force a second reservation to exist.
        original=deepcopy(candidates);old_book=deepcopy(b)
        def fixed5(c,book,cap=None,**kw):
            return p._size_at_leverage(c,book,cap,selected_leverage=5,**kw)
        with patch.object(p,'size',side_effect=fixed5):
            for c in original:c['sizing']=p.size(c,old_book)
            old_diag={c['symbol']:{'entry_routes':{}} for c in original}
            old_selected=p.admit_ranked(sc,old_book,original,self.NOW,old_diag,{},None)
        self.assertEqual([c['symbol'] for c in old_selected],['LINK_USDT','SOL_USDT'])
        self.assertEqual(old_book['admissions'],2)
        for c in candidates:c['sizing']=p.size(c,b)
        diag={c['symbol']:{'entry_routes':{}} for c in candidates}
        rejected={}
        selected=p.admit_ranked(sc,b,candidates,self.NOW,diag,{},None,rejected)
        self.assertEqual([c['symbol'] for c in selected],['LINK_USDT'])
        self.assertEqual(selected[0]['sizing']['contracts'],old_selected[0]['sizing']['contracts'])
        self.assertEqual(selected[0]['sizing']['v168_leverage'],4)
        self.assertGreater(selected[0]['sizing']['v168_reserved_margin_usd'],old_selected[0]['sizing']['v168_reserved_margin_usd'])
        self.assertEqual(rejected[id(candidates[2])],'ALFA_PRIMARY_NET_TP_LT_10')
        self.assertEqual(b['admissions'],1)
        self.assertEqual(p.risk_slots(b,self.NOW)['free_slots'],1)
        self.assertEqual(len(p.positions(b)),1)

    def test_supported_ten_two_risk_slots_no_duplicate(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        candidates=[self.floor_candidate('LINK_USDT',score=10),
                    self.floor_candidate('LINK_USDT',score=9),
                    self.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8),
                    self.floor_candidate('NEAR_USDT',score=7)]
        second=candidates[2]
        second['contract_spec']['maxLeverage']=10
        fields=second['liquidation_metadata']['fields']
        fields['maxLeverage']=10;fields['riskLimitCustom'][0]['maxLeverage']=10
        for c in candidates:c['sizing']=p.size(c,b)
        diag={c['symbol']:{'entry_routes':{}} for c in candidates}
        selected=p.admit_ranked(sc,b,candidates,self.NOW,diag,{},None)
        self.assertEqual([c['symbol'] for c in selected],['LINK_USDT','SOL_USDT'])
        self.assertEqual(selected[0]['sizing']['v168_leverage'],4)
        self.assertEqual(selected[1]['sizing']['v168_leverage'],10)
        self.assertEqual(b['admissions'],2)
        self.assertEqual(p.risk_slots(b,self.NOW)['free_slots'],0)
        self.assertEqual(b[p.slot('SOL_USDT')+'_active']['phase'],'PENDING_LIMIT')
        self.assertEqual(len(p.positions(b)),2)
        self.assertLessEqual(p.reservations(b,self.NOW)[0],15)
        self.assertLessEqual(p.reservations(b,self.NOW)[2],100)

    def test_night_guard_primary_market_and_limit(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        def ts(hour,minute=0):
            return int(datetime(2026,12,22,hour,minute,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)
        a._paper_environment()
        self.assertTrue(p.is_quiet_hours(ts(0)))
        self.assertTrue(p.is_quiet_hours(ts(6,59)))
        self.assertFalse(p.is_quiet_hours(ts(7)))
        self.assertFalse(p.is_quiet_hours(ts(23,59)))
        # Fresh proof and placement must use the same book clock after 07:00.
        # A second low-collateral order is possible with a venue-supported L10.
        self.NOW=ts(7);b['_v168_asof']=self.NOW
        candidates=[self.floor_candidate('LINK_USDT',score=10), self.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8)]
        second=candidates[1];second['contract_spec']['maxLeverage']=10
        fields=second['liquidation_metadata']['fields']
        fields['maxLeverage']=10;fields['riskLimitCustom'][0]['maxLeverage']=10
        diag={c['symbol']:{'entry_routes':{}} for c in candidates}
        self.assertEqual(p.admit_ranked(sc,b,candidates,ts(0),diag,{}),[])
        self.assertFalse(p.positions(b))
        self.assertEqual(len(p.admit_ranked(sc,b,candidates,ts(7),diag,{})),2)

    def test_night_cutoff_preserves_confirmed_pre_midnight_fill_and_other_expiry(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from copy import deepcopy
        import mexc_multi_scanner as sc
        p=self.p
        a._paper_environment()
        for month in (1,7):  # EET and EEST
            with self.subTest(month=month):
                midnight=int(datetime(2027,month,2,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)
                self.NOW=midnight-180000
                self.book['_v168_asof']=self.NOW
                c=self.floor_candidate('LINK_USDT',order='LIMIT')
                diag={c['symbol']:{'entry_routes':{}}}
                selected=p.admit_ranked(sc,self.book,[c],self.NOW,diag,{})
                self.assertEqual(len(selected),1)
                pending=self.book[p.slot(c['symbol'])+'_active']
                self.assertEqual(pending['expires_ts'],midnight-1)
                pending['alpha_limit_strict']=True
                row={'symbol':c['symbol'],'tick':.01,'quote_valid':False,
                     'candles_1m':[{'t':(midnight-120000)//1000,'o':100.2,'h':100.3,'l':99.97,'c':99.98}]}
                before=deepcopy(pending)
                result=sc.advance(pending,row,midnight+60000,round_price=sc.round_price)
                self.assertIsNone(result)
                self.assertEqual(pending['opened_ts'],midnight-60000)
                self.assertEqual(pending['phase'],'OPEN')
                row['candles_1m'][0]['t']=(midnight-60000)//1000
                result=sc.advance(before,row,midnight+60000,round_price=sc.round_price)
                self.assertEqual(result['reason'],'LIMIT_EXPIRED')
                self.assertIsNone(before['opened_ts'])
                short=deepcopy(before)
                short['expires_ts']=midnight-120000
                short.pop('alfa_night_expiry_ts',None)
                p.cap_night_limit(short)
                self.assertEqual(short['expires_ts'],midnight-120000)
                self.assertNotIn('alfa_night_expiry_ts',short)
                self.book[p.slot(c['symbol'])+'_active']=None
                self.book['consumed_signals']={}

    def test_resting_limit_night_cutoff_and_open_management(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        midnight=int(datetime(2026,12,22,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)
        self.NOW=midnight-60000
        a._paper_environment()
        c=self.candidate('LINK_USDT',order='LIMIT')
        resting=self.put(c,'PENDING_LIMIT')
        existing=self.put(self.candidate('SOL_USDT',-1))
        existing.update(alpha_exit_policy='V167_TREND')
        now=midnight+60000
        rows=[{'symbol':c['symbol'],'cluster':'CRYPTO','quote_valid':True,
               'quote_ts':now,'trend_tick_valid':True,'tick':.01,
               'bid':99.97,'ask':99.98,'price':99.98,
               'candles_1m':[{'t':midnight//1000,'o':100.2,'h':100.3,'l':99.97,'c':99.98,'v':12.}]} ,
              {'symbol':existing['symbol'],'cluster':'CRYPTO','quote_valid':True,
               'quote_ts':now,'trend_tick_valid':True,'tick':.01,
               'bid':93.9,'ask':94.,'price':94.,
               'candles_1m':[{'t':midnight//1000,'o':100.,'h':100.,'l':94.,'c':94.,'v':12.}]}]
        with patch.object(p,'update_reversal_risk'):
            summary=p.update(sc,b,{'updated_ts':now,'instruments':rows},{},allow_new=False)
        self.assertIsNone(b[p.slot(c['symbol'])+'_active'])
        self.assertIsNone(resting['opened_ts'])
        self.assertEqual(b[p.slot(c['symbol'])+'_unfilled'][-1]['quality'],'ADMIN_CANCEL')
        self.assertEqual(b[p.slot(c['symbol'])+'_unfilled'][-1]['reason'],'LIMIT_QUIET_HOURS')
        self.assertEqual(b[p.slot(existing['symbol'])+'_history'][-1]['reason'],'TAKE_PROFIT')
        self.assertTrue(summary['quiet_hours_active'])

    def test_same_side_heat_and_protected_extra_entry(self):
        p,b=self.p,self.book
        c=self.candidate('LINK_USDT')
        first=self.put(c)
        second=self.put(self.candidate('SOL_USDT'))
        self.assertLess(second['sizing']['position_usdt'],first['sizing']['position_usdt'])
        self.assertEqual(second['sizing']['side_heat_mult'],.5)
        self.assertIsNone(p.size(self.candidate('NEAR_USDT',-1),b))
        first.update(stop=102.,be_armed=True)
        extra=p.size(self.candidate('NEAR_USDT',-1),b)
        self.assertIsNotNone(extra)
        self.put(self.candidate('NEAR_USDT',-1),sizing=extra)
        self.assertEqual(len(p.positions(b)),3)
        self.assertEqual(p.risk_slots(b,self.NOW)['unprotected_count'],2)
        self.assertLessEqual(p.reservations(b,self.NOW)[2],100.)

    def test_two_resting_limits_survive_next_cycle_missing_market_data(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        first=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        second=self.put(self.candidate('SOL_USDT',-1,order='LIMIT'),'PENDING_LIMIT')
        b['last_run_ts']=self.NOW
        summary=p.update(sc,b,{'updated_ts':self.NOW+120000,'instruments':[]},{},allow_new=False)
        self.assertEqual(summary['max_unprotected'],2)
        self.assertEqual(summary['unprotected_count'],2)
        self.assertIs(b[p.slot('LINK_USDT')+'_active'],first)
        self.assertIs(b[p.slot('SOL_USDT')+'_active'],second)
        self.assertEqual(summary['trades'],0)

    def test_pending_policy_cancellation_waits_for_chronological_fill(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        a=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        a['sizing']['v168_net_tp_usd']=0.
        now=self.NOW+60000
        row={'symbol':a['symbol'],'cluster':'CRYPTO'}
        def fill(k, group, state, book, **kw):
            self.assertIs(book[k+'_active'],a)
            a.update(phase='OPEN',opened_ts=now)
        with patch.object(sc,'_advance_single_slot',side_effect=fill) as advance, patch.object(p,'update_reversal_risk'):
            p.update(sc,b,{'updated_ts':now,'instruments':[row]},{},allow_new=False)
        advance.assert_called_once()
        self.assertIs(b[p.slot(a['symbol'])+'_active'],a)
        self.assertEqual(a['phase'],'OPEN')
        self.assertFalse(b.get(p.slot(a['symbol'])+'_unfilled'))

    def test_invalid_pending_with_missing_fill_evidence_is_preserved(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        a=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        a['sizing']['v168_net_tp_usd']=0.
        row={'symbol':a['symbol'],'cluster':'CRYPTO'}
        with patch.object(sc,'_advance_single_slot'), patch.object(p.pending_priority,'safe_pending',return_value=False):
            p.update(sc,b,{'updated_ts':self.NOW+60000,'instruments':[row]},{},allow_new=False)
        self.assertIs(b[p.slot(a['symbol'])+'_active'],a)
        self.assertEqual(p.risk_slots(b,self.NOW+60000)['unprotected_count'],1)

    def test_existing_valid_challenger_pending_not_legacy_evidence(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        a=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        a['v171_runner']=True
        z=a['sizing']
        activation=dict(version=p.rehab.VERSION,key='test-context|B',arm='B',
                        identity='test-independent',original_order_type='LIMIT',
                        trained_before=a['placed_ts']-60000,confirmed_ts=a['placed_ts'],
                        train_n=p.optimizer.MIN_TRAIN,holdout_n=p.optimizer.MIN_VALID,
                        contracts=z['contracts'],contract_size=z['contract_size'],
                        risk_usd=z['risk_usd'],expires_ts=a['expires_ts'])
        a['v167_expected']['v180_activation']=activation
        self.assertFalse(p.old_evidence(a))
        row={'symbol':a['symbol'],'cluster':'CRYPTO'}
        with patch.object(sc,'_advance_single_slot'), patch.object(p.rehab,'enabled',return_value=True), patch.object(p.dna,'minimum_tp',return_value=p.REFERENCE_MIN_TP), patch.object(p.pending_priority,'safe_pending',return_value=True), patch.object(p.pending_priority,'departure',return_value=None):
            p.update(sc,b,{'updated_ts':self.NOW+60000,'instruments':[row]},{},allow_new=False)
        self.assertIs(b[p.slot(a['symbol'])+'_active'],a)
        self.assertFalse(b.get(p.slot(a['symbol'])+'_unfilled'))

    def test_pending_policy_preserves_real_chronological_quote_fill(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        a=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        a.update(alpha_limit_strict=True)
        a['sizing']['v168_net_tp_usd']=0.
        now=self.NOW+60000
        row={'symbol':a['symbol'],'cluster':'CRYPTO','quote_valid':True,
             'quote_ts':now,'trend_tick_valid':True,'tick':.01,
             'bid':99.98,'ask':99.99,'price':99.99,
             'candles_1m':[{'t':self.NOW//1000,'o':100.2,'h':100.3,'l':100.1,'c':100.2,'v':12.}]}
        with patch.object(p,'update_reversal_risk'):
            p.update(sc,b,{'updated_ts':now,'instruments':[row]},{},allow_new=False)
        self.assertEqual(a['phase'],'OPEN')
        self.assertEqual(a['opened_ts'],now)
        self.assertIs(b[p.slot(a['symbol'])+'_active'],a)
        self.assertFalse(b.get(p.slot(a['symbol'])+'_unfilled'))

    def test_invalid_challenger_pending_cancelled_only_when_safe(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        a=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        a['v167_expected']['v180_activation']={'version':'unknown'}
        row={'symbol':a['symbol'],'cluster':'CRYPTO'}
        with patch.object(sc,'_advance_single_slot'), patch.object(p.pending_priority,'safe_pending',return_value=True):
            p.update(sc,b,{'updated_ts':self.NOW+60000,'instruments':[row]},{},allow_new=False)
        self.assertIsNone(b[p.slot(a['symbol'])+'_active'])
        self.assertEqual(b[p.slot(a['symbol'])+'_unfilled'][-1]['quality'],'ADMIN_CANCEL')

    def test_reference_gate_unchanged_and_sub_reference_size_compatible(self):
        p,b=self.p,self.book
        weak=self.candidate('LINK_USDT');weak['tp']=103.6;weak['rr']=1.8;weak['fee_rate']=.005
        self.assertIsNone(p.size(weak,b))
        self.put(self.candidate('SOL_USDT'))
        c=self.candidate('LINK_USDT')
        z=p.size(c,b)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertLess(z['risk_scale'],1.)
        self.assertAlmostEqual(p.reference_sizing(z)['deposit_usdt'],100.)
        self.assertGreaterEqual(p.reference_sizing(z)['v168_net_tp_usd'],7.)
        self.assertTrue(p.compatible_reservation({'sizing':z}))


    def target10_apt(self):
        # Public 18:02 snapshot: entry geometry, recorded costs and contract
        # step. Remaining min/max contract-volume metadata is a fixture.
        c=self.candidate('APT_USDT',-1,order='LIMIT')
        c.update(entry=.3569,stop=.3636,tp=.3440,risk=.0067,tick=.0001,
                 rr=.0129/.0067, v171_runner=True, fee_rate=.0002,slippage_rate=.00005,
                 entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=0.,
                 exit_slip_rate=.0001,spread_cost_rate=.0005400952647801128,
                 funding_rate=.000067, contract_spec=dict(contractSize=.1,
                 volUnit=1,minVol=1,maxVol=100000,maxLeverage=5))
        return c

    def test_target10_free_collateral_apt(self):
        p,b=self.p,self.book
        c=self.target10_apt()
        old=p.size(c,b,target10_override=False)
        self.assertIsNotNone(old)
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            z=p.size(c,b)
        self.assertIsNotNone(z,c.get('alpha_execution_reason'))
        self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
        self.assertGreater(z['position_usdt'],old['position_usdt'])
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
        self.assertLessEqual(z['v168_margin_usd']+z['portfolio_reserved_risk_usd']-z['risk_usd'],65.)
        self.assertAlmostEqual(z['reference_net_tp_usd'],old['reference_net_tp_usd'])
        self.assertTrue(p.compatible_reservation({'sizing':z}))

    def test_target10_same_side_is_not_bypassed(self):
        self.put(self.candidate('SOL_USDT',-1))
        c=self.target10_apt()
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            z=self.p.size(c,self.book)
        self.assertIsNone(z)
        self.assertEqual(c.get('alpha_execution_reason'),'ALFA_TARGET10_NET_TP_UNAVAILABLE')
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false'}):
            old=self.p.size(c,self.book,target10_override=False)
        self.assertEqual(old['contracts'],2310.)
        self.assertAlmostEqual(old['v168_net_tp_usd'],2.8142099898795183)
        self.assertAlmostEqual(old['portfolio_reserved_risk_usd'],1.7178127054413053)

    def test_target10_single_slot_and_cash_caps(self):
        p,b=self.p,self.book
        first=self.put(self.candidate('SOL_USDT'))
        from copy import deepcopy
        before=deepcopy(b)
        c=self.target10_apt()
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            z=p.size(c,b)
            self.assertIsNotNone(z,c.get('alpha_execution_reason'))
            self.assertEqual(b,before)
            self.put(c,'PENDING_LIMIT',sizing=z)
            self.assertIsNone(p.size(self.candidate('LINK_USDT'),b))
            r,n,m=p.reservations(b,self.NOW)
            self.assertLessEqual(r,15.)
            self.assertLessEqual(n,500.)
            self.assertLessEqual(m,100.)

    def test_target10_research_and_disabled_policy_unchanged(self):
        p,b=self.p,self.book
        c=self.target10_apt()
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false'}):
            old=p.size(c,b); ref=p.size(c,b,research=True)
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            self.assertEqual(p.size(c,b,research=True),ref)
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false'}):
            self.assertEqual(p.size(c,b),old)

    def test_target10_rejects_insufficient_contract_volume(self):
        c=self.target10_apt()
        c['contract_spec']['maxVol']=7000
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            self.assertIsNone(self.p.size(c,self.book))
        self.assertEqual(c.get('alpha_execution_reason'),'ALFA_TARGET10_NET_TP_UNAVAILABLE')

    def test_target10_attribution_excludes_baseline_not_pending_integrity(self):
        p,b=self.p,self.book
        c=self.target10_apt()
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            z=p.size(c,b)
        a=self.put(c,'PENDING_LIMIT',sizing=z)
        self.assertFalse(p.old_evidence(a))
        self.assertFalse(p.old_evidence({'alfa_target10_policy':'PAPER_TARGET10_V1'}))
        self.assertTrue(p.old_evidence({}))
        self.assertIsNone(p.pending_policy_reason(a))
        self.assertEqual(p.pending_priority.cancel_record(a,self.NOW,'LIMIT_TEST')['alfa_target10_policy'],'PAPER_TARGET10_V1')

    def test_target10_terminal_receipts_market_and_expiry(self):
        import mexc_multi_scanner as sc
        for phase,reason in [('OPEN','STOP_LOSS'),('PENDING_LIMIT','LIMIT_EXPIRED')]:
            with self.subTest(phase=phase):
                p,b=self.p,self.book
                c=self.target10_apt()
                with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
                    z=p.size(c,b)
                a=self.put(c,phase,sizing=z)
                result={'reason':reason,'quality':'OBSERVED_M1','closed_ts':self.NOW,'exit':c['stop']}
                with patch.object(sc,'advance',return_value=result):
                    sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[{'symbol':c['symbol']}]},b,now_ms=self.NOW,advance_only=True)
                suffix='_history' if phase=='OPEN' else '_unfilled'
                h=b[p.slot(c['symbol'])+suffix][-1]
                self.assertEqual(h['alfa_target10_policy'],'PAPER_TARGET10_V1')
                self.assertFalse(p.old_evidence(h))

    def test_adaptive_actual_admission_receipt_isolation_and_terminal(self):
        from copy import deepcopy
        import mexc_multi_scanner as sc
        import alfa_target10_adaptive as ad
        import alfa_target10 as t
        p=self.p;c=self.target10_apt();c['order_type']='MARKET'
        # This observer-isolation fixture requires an admissible funded primary plan.
        c.update(tp=c['entry']-2.85*c['risk'],rr=2.85);self.native_target(c)
        c['sizing']=p.size(c,self.book);self.assertIsNotNone(c['sizing'])
        results=[]
        for mode in ('false','true'):
            b=deepcopy(self.book);pick=deepcopy(c)
            with patch.dict(os.environ,{'ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE':mode,'ALFA_PAPER_TARGET10':'false'}):
                sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[pick]},b,now_ms=self.NOW,budget=p.budget(b))
                a=b[p.slot(c['symbol'])+'_active'];self.assertEqual(a['phase'],'OPEN')
                if mode=='true':
                    self.assertEqual(a[ad.COHORT]['contracts'],c['sizing']['contracts'])
                    self.assertFalse(t.marked(a))
                else:self.assertNotIn(ad.COHORT,a)
                result={'reason':'STOP','quality':'OBSERVED_M1','closed_ts':self.NOW+60000,'exit':c['stop']}
                with patch.object(sc,'advance',return_value=result), patch.object(sc,'funding_accrual',return_value=(0.,p.GOOD_FUND)):
                    sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[{'symbol':c['symbol']}]},b,now_ms=self.NOW+60000,advance_only=True)
                h=b[p.slot(c['symbol'])+'_history'][-1]
                if mode=='true':
                    self.assertEqual(h[ad.TERMINAL]['label_known_ts'],self.NOW+60000)
                    self.assertEqual(h[ad.COHORT]['policy'],h[ad.TERMINAL]['policy'])
                    self.assertEqual(ad.cohort_summary([h],[],[])['closed'],1)
                h.pop(ad.COHORT,None);h.pop(ad.TERMINAL,None)
                results.append(b)
        self.assertEqual(results[0],results[1])

    def test_target10_passive_observation_is_isolated(self):
        from copy import deepcopy
        import alfa_target10 as t
        p,b=self.p,self.book
        c=self.target10_apt();c['sizing']=p.size(c,b)
        before=deepcopy((c,b))
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false','ALFA_PAPER_TARGET10_OBSERVE':'true'}):
            o=t.observe(c,b,p.budget(b))
        self.assertEqual((c,b),before)
        self.assertEqual(o['decision'],'ELIGIBLE')
        self.assertGreaterEqual(o['planned_net_tp_usd'],10.)
        self.assertFalse(t.marked({'alfa_target10_observation':o}))
        self.assertFalse(p.target10_enabled())
        record={'alfa_target10_observation':o,'net_usd':2.,'net_r':1.,'quality':'OBSERVED_M1','cost_status':p.GOOD_FUND,'entry':c['entry'],'initial_stop':c['stop'],'tp':c['tp'],'contracts':c['sizing']['contracts']}
        report=t.summary([record],[])
        self.assertEqual(report['comparable_closed'],1)
        self.assertGreater(report['hypothetical_same_path_net_usdt'],2.)

    def test_primary_final_floor_uses_actual_not_reference_and_keeps_shadow(self):
        p,b=self.p,self.book
        for order in ('MARKET','LIMIT'):
            c=self.candidate('LINK_USDT',order=order);c['spread_cost_rate']=0.;self.native_target(c)
            # Existing reservation leaves little funded room without altering reference.
            with patch.object(p,'reservations',return_value=(0.,0.,66.67)):
                baseline=p.size(c,b)
                self.assertIsNotNone(baseline)
                self.assertGreaterEqual(baseline['reference_net_tp_usd'],10.)
                self.assertLess(baseline['v168_net_tp_usd'],10.)
                self.assertIsNone(p.size(c,b,primary_final=True))
                self.assertEqual(c['alpha_execution_reason'],'ALFA_PRIMARY_NET_TP_LT_10')
                with patch.object(p.independent_shadow,'current_policy',return_value='A'):
                    self.assertIsNotNone(p.size(c,b,primary_final=True))
        good=self.floor_candidate('LINK_USDT',order='LIMIT')
        self.assertGreaterEqual(p.size(good,b,primary_final=True)['v168_net_tp_usd'],10.)
        missing=dict(good);missing.pop('spread_cost_rate')
        self.assertIsNone(p.size(missing,b,primary_final=True));self.assertEqual(missing['alpha_execution_reason'],'ALFA_PRIMARY_NET_TP_UNKNOWN')
        dynamic=dict(good,v177_two_step_limit=True)
        self.assertIsNone(p.size(dynamic,b,primary_final=True));self.assertEqual(dynamic['alpha_execution_reason'],'ALFA_PRIMARY_DYNAMIC_LIMIT_NET_TP_UNVERIFIED')
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'true'}):
            self.assertIsNone(p.size(good,b,primary_final=True))
            self.assertEqual(good['alpha_execution_reason'],'ALFA_PRIMARY_EXPERIMENTAL_MARGIN_CONFLICT')

    def test_primary_floor_exact_bound_and_native_scanner_cap(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        c=self.floor_candidate('LINK_USDT')
        for val,reason in [(9.99999,'ALFA_PRIMARY_NET_TP_LT_10'),(10.,None),(None,'ALFA_PRIMARY_NET_TP_UNKNOWN'),(float('nan'),'ALFA_PRIMARY_NET_TP_UNKNOWN'),(True,'ALFA_PRIMARY_NET_TP_UNKNOWN')]:
            self.assertEqual(p._primary_final_floor_reason(c,val),reason)
        bad=self.candidate('LINK_USDT');bad['spread_cost_rate']=0.;self.native_target(bad)
        with patch.object(p,'reservations',return_value=(0.,0.,66.67)):
            self.assertIsNone(sc._cap_sizing(bad,b,p.budget(b)))
        self.assertEqual(bad['alpha_execution_reason'],'ALFA_PRIMARY_NET_TP_LT_10')

    def test_primary_final_floor_blocks_replacement_before_cancellation(self):
        from copy import deepcopy
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        pending=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        c=self.candidate('SOL_USDT',-1,order='MARKET',score=99);c['spread_cost_rate']=0.
        c['contract_spec']['maxVol']=160  # actual venue quantity cap makes final TP < 10
        self.native_target(c)
        before=deepcopy(b)
        with patch.object(p,'market_beats_pending',return_value=True),patch.object(p,'is_quiet_hours',return_value=False),patch.object(sc,'_advance_single_slot') as advance:
            self.assertIsNone(p.admit_market_replacement(sc,b,pending,c,self.NOW,p.budget(b)))
            advance.assert_not_called()
        self.assertEqual(b,before);self.assertIs(b[p.slot('LINK_USDT')+'_active'],pending)

    def test_primary_adaptive_full_funded_collateral_and_actual_scanner(self):
        from copy import deepcopy
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        for side in (1,-1):
            for order in ('MARKET','LIMIT'):
                c=self.floor_candidate('LINK_USDT',side,order)
                native=deepcopy(c)
                z=p.size(c,b,primary_final=True)
                self.assertGreater(z['v168_reserved_margin_usd'],33.33)
                self.assertLessEqual(z['v168_reserved_margin_usd'],100.)
                self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
                self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
                self.assertGreaterEqual(z['v168_net_rr_usd'],1.93)
                self.assertGreater(z['primary_liquidation_proof']['cushion_usdt'],0.)
                # This venue still caps at L5; adaptive selection keeps the
                # native fixed-L5 quantity while using the lowest tied leverage.
                fixed=p._size_at_leverage(deepcopy(c),b,primary_final=True,selected_leverage=5)
                self.assertEqual(z['contracts'],fixed['contracts'])
                self.assertEqual(z['v168_leverage'],4.)
                self.assertEqual(z,sc._cap_sizing(c,b,p.budget(b)))
                self.assertEqual(c,native)
                with patch.object(p.independent_shadow,'current_policy',return_value='A'):
                    isolated=p.size(deepcopy(c),b,primary_final=True)
                legacy=p.size(deepcopy(c),b,target10_override=False)
                self.assertEqual(isolated,legacy)
                self.assertLessEqual(legacy['v168_margin_usd'],33.33)
                self.assertNotIn('primary_allocation_mode',legacy)

    def test_primary_adaptive_cash_equity_reserved_margin_causal(self):
        from copy import deepcopy
        p,b=self.p,self.book;c=self.floor_candidate('LINK_USDT')
        with patch.object(p,'account_equity',return_value=(100.,80.)):
            with patch.object(p,'reservations',return_value=(0.,0.,20.)):
                z=p.size(c,b,primary_final=True)
                self.assertEqual(z['primary_funded_free_collateral_usdt'],60.)
                self.assertLessEqual(z['v168_reserved_margin_usd'],60.)
        with patch.object(p,'account_equity',return_value=(80.,120.)):
            with patch.object(p,'reservations',return_value=(0.,0.,20.)):
                w=p.size(c,b,primary_final=True)
                self.assertEqual(w,z)
        # Above initial funded balance still bounded by the owner ceiling.
        with patch.object(p,'account_equity',return_value=(150.,160.)):
            q=p.size(c,b,primary_final=True)
            self.assertLessEqual(q['deposit_usdt'],100.)
        existing=self.put(self.candidate('SOL_USDT',-1),'PENDING_LIMIT')
        prior=deepcopy(b)
        q=p.size(c,b,primary_final=True)
        self.assertLessEqual(q['v168_reserved_margin_usd']+p.reservations(b,self.NOW)[2],100.)
        self.assertEqual(b,prior)
        self.assertIs(b[p.slot(existing['symbol'])+'_active'],existing)

    def test_primary_adaptive_no_fixed_min_and_dynamic_hold(self):
        p,b=self.p,self.book
        c=self.candidate('LINK_USDT');c.update(tp=104.2,rr=2.1,spread_cost_rate=.001);self.native_target(c)
        preliminary=p.size(c,b)
        self.assertIsNotNone(preliminary)
        self.assertGreaterEqual(preliminary['v168_net_tp_usd'],10.)
        self.assertLess(preliminary['v168_net_rr_usd'],1.93)
        funded=p.size(c,b,primary_final=True)
        self.assertIsNotNone(funded,c.get('alpha_execution_reason'))
        self.assertLess(funded['v168_net_rr_usd'],1.93)
        self.assertGreaterEqual(funded['v168_net_tp_usd'],10.)
        self.assertLessEqual(funded['v168_net_rr_usd'],5.00)
        high=self.candidate('LINK_USDT');high.update(tp=108.,rr=4.,spread_cost_rate=0.);self.native_target(high)
        higher=p.size(high,b,primary_final=True)
        self.assertIsNotNone(higher,high.get('alpha_execution_reason'))
        self.assertGreater(higher['v168_net_rr_usd'],2.50)
        self.assertLessEqual(higher['v168_net_rr_usd'],5.00)
        self.assertGreaterEqual(higher['v168_net_tp_usd'],10.)
        self.assertLessEqual(higher['portfolio_reserved_risk_usd'],7.5)
        for order in ('MARKET','LIMIT'):
            excess=self.candidate('LINK_USDT',order=order)
            excess.update(tp=116.,rr=8.,spread_cost_rate=0.,target_kind='V1684_CONFIRMED_ZONE',
                model_schema=p.potential_schema('SMC_ORDER_BLOCK','EXT_80'))
            self.native_target(excess)
            self.assertIsNone(p.size(excess,b,primary_final=True))
            self.assertEqual(excess['alpha_execution_reason'],'ALFA_PRIMARY_NET_RR_GT_5_00')
        c=self.floor_candidate('LINK_USDT',order='LIMIT');c['v177_two_step_limit']=True
        self.assertIsNone(p.size(c,b,primary_final=True))
        self.assertEqual(c['alpha_execution_reason'],'ALFA_PRIMARY_DYNAMIC_LIMIT_NET_TP_UNVERIFIED')

    def test_primary_net_rr_cap_exact_unrounded_and_unknown(self):
        p=self.p
        for loss,gain,reason in [(7.5,10.,None),(7.5,11.9,None),(5.,12.5,None),(5.,12.5000001,None),(5.,25.,None),
                                 (5.,25.0000001,'ALFA_PRIMARY_NET_RR_GT_5_00'),
                                 (0.,12.,'ALFA_PRIMARY_NET_RR_UNKNOWN'),
                                 (True,10.,'ALFA_PRIMARY_NET_RR_UNKNOWN'),
                                 (4.,float('nan'),'ALFA_PRIMARY_NET_RR_UNKNOWN')]:
            with self.subTest(loss=loss,gain=gain):
                self.assertEqual(p._primary_final_rr_reason(loss,gain),reason)

    def test_primary_gross_rr_exact_unrounded_geometry(self):
        p=self.p
        for side in (-1,1):
            self.assertIsNone(p._primary_final_gross_reason(100.,100.-side*2.,100.+side*4.,side))
            self.assertEqual(p._primary_final_gross_reason(100.,100.-side*2.,100.+side*3.999998,side),'ALFA_PRIMARY_GROSS_RR_LT_2_00')
        self.assertEqual(p._primary_final_gross_reason(100,100,105,1),'ALFA_PRIMARY_GROSS_RR_UNKNOWN')

    def test_depth_target_age_count_exact(self):
        p=self.p;counts={'threshold_ms':2000,'targets':0,'fresh':0,'stale':0,'unknown':0,'max_age_ms':None}
        p._observe_depth_target(counts,{'depth_ts':1000,'depth_received_ts':1100},3000)
        p._observe_depth_target(counts,{'depth_ts':1000,'depth_received_ts':1100},3001)
        p._observe_depth_target(counts,{'depth_ts':1000,'depth_received_ts':4000},3000)
        p._observe_depth_target(counts,{},3000)
        self.assertEqual(counts,{'threshold_ms':2000,'targets':4,'fresh':1,'stale':1,'unknown':2,'max_age_ms':2001})
        phase={'threshold_ms':2000,'targets':0,'fresh':0,'stale':0,'unknown':0,'max_age_ms':None}
        p._observe_depth_target(phase,{'depth_ts':1000,'depth_received_ts':1100},3000,symbol='LTC_USDT',nominal_ms=1800)
        p._observe_depth_target(phase,{'depth_ts':1000,'depth_received_ts':1100},3001,symbol='LTC_USDT',nominal_ms=1800)
        p._observe_depth_target(phase,{'depth_ts':1000,'depth_received_ts':2500},3000,symbol='LINK_USDT',nominal_ms=2000)
        p._observe_depth_target(phase,{},3000,symbol='LINK_USDT',nominal_ms=2000)
        self.assertEqual(phase['by_symbol']['LTC_USDT']['fresh'],1)
        self.assertEqual(phase['by_symbol']['LTC_USDT']['stale'],1)
        self.assertEqual(phase['by_symbol']['LTC_USDT']['worst_age_breakdown'],{'age_ms':2001,
            'source_to_receive_ms':100,'receive_to_target_ms':1901,'age_at_nominal_ms':800,'target_minus_nominal_ms':1201})
        self.assertEqual(phase['by_symbol']['LINK_USDT']['phase_unknown'],2)
        self.assertIsNone(phase['by_symbol']['LINK_USDT']['worst_age_breakdown']['target_minus_nominal_ms'])

    def test_native_target_provenance_no_money_driven_extension(self):
        from copy import deepcopy
        p,b=self.p,self.book
        base=self.candidate('LINK_USDT');base.update(tp=105.,rr=2.5,spread_cost_rate=0.,target_kind='DETECTOR');self.liquidation_fixture(base)
        ext={**base,'tp':112.,'target_kind':'V1684_CONFIRMED_ZONE'}
        with patch.object(p.potential,'levels',return_value=[base,ext]):
            native,alternative=p.potential_targets(base,(),self.NOW)
        self.assertEqual(native[p.PRIMARY_TARGET_ORIGIN],'NATIVE_DETECTOR')
        self.assertEqual(alternative[p.PRIMARY_TARGET_ORIGIN],'ALTERNATIVE_EXT')
        self.assertEqual((native['entry'],native['stop'],native['tp']),(100.,98.,105.))
        self.assertIsNotNone(p.size(native,b,primary_final=True))
        # The base misses $10 when an existing reserve leaves a smaller free budget;
        # the exact farther geometry cannot substitute even if its reference TP is >10.
        with patch.object(p,'reservations',return_value=(0.,0.,66.67)):
            self.assertIsNone(p.size(native,b,primary_final=True))
            self.assertIsNone(p.size(alternative,b,primary_final=True))
            self.assertEqual(alternative['alpha_execution_reason'],'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
        with patch.object(p.independent_shadow,'current_policy',return_value='A'):
            self.assertIsNone(p._primary_target_origin_reason(alternative,required=True))
        changed=deepcopy(native);changed['tp']+=.01
        self.assertIsNone(p.size(changed,b,primary_final=True))
        self.assertEqual(changed['alpha_execution_reason'],'ALFA_PRIMARY_TARGET_IDENTITY_CHANGED')
        self.assertIsNone(p._primary_final_floor_reason(self.native_target(dict(native,tp=122.)),100.))
        no_marker=dict(native);no_marker.pop(p.PRIMARY_TARGET_ORIGIN)
        self.assertIsNotNone(p._primary_final_floor_reason(no_marker,100.))

    def test_placeholder_chooses_nearest_native_base_before_sizing(self):
        p,b=self.p,self.book
        raw=self.candidate('LINK_USDT',order='LIMIT');raw.update(tp=102.,target_kind='SMC_PLACEHOLDER',spread_cost_rate=0.);self.liquidation_fixture(raw)
        near={**raw,'tp':104.8,'target_kind':'V1684_CONFIRMED_ZONE'}
        far={**raw,'tp':105.,'target_kind':'V1684_CONFIRMED_ZONE'}
        ext={**raw,'tp':112.,'target_kind':'V1684_CONFIRMED_ZONE'}
        with patch.object(p.potential,'levels',return_value=[ext,far,near]):
            targets=p.potential_targets(raw,(),self.NOW)
        self.assertEqual([x['tp'] for x in targets if x[p.PRIMARY_TARGET_ORIGIN]=='NATIVE_BASE'],[104.8])
        with patch.object(p.potential,'levels',return_value=[ext]):
            targets=p.potential_targets(raw,(),self.NOW)
        self.assertEqual(targets[0][p.PRIMARY_TARGET_ORIGIN],'ALTERNATIVE_EXT')
        self.assertIsNone(p.size(targets[0],b,primary_final=True))

    def test_liquidation_unknown_and_tier_crossing_blocks_before_reservation(self):
        from copy import deepcopy
        import mexc_multi_scanner as sc
        import alfa_primary_liquidation as liq
        p,b=self.p,self.book;c=self.floor_candidate('LINK_USDT',order='LIMIT')
        before=deepcopy(b)
        q=p.size(c,b,primary_final=True)
        self.assertIsNotNone(q,c.get('alpha_execution_reason'))
        self.assertGreater(q['contracts'],100)
        for change in ('missing','stale','tier'):
            x=deepcopy(c)
            if change=='missing':x['liquidation_metadata']['fields'].pop('liquidationFeeRate')
            elif change=='stale':x['liquidation_mark']['exchange_ts']=self.NOW-liq.MARK_MAX_AGE-1
            else:
                x['liquidation_metadata']['fields']['riskLimitCustom']=[
                    dict(level=1,maxVol=100,mmr=.02,imr=.10,maxLeverage=5),
                    dict(level=2,maxVol=10000,mmr=.12,imr=.25,maxLeverage=4)]
            result=sc._cap_sizing(x,b,p.budget(b))
            if change=='tier':
                # The old fixed L5 rejected this tier. The owner now permits
                # selecting the supported L4 with the same native quantity.
                self.assertIsNotNone(result,x.get('alpha_execution_reason'))
                self.assertEqual(result['v168_leverage'],4)
                self.assertEqual(result['primary_liquidation_proof']['tier'],2)
                self.assertGreater(result['primary_liquidation_proof']['cushion_usdt'],0)
            else:
                self.assertIsNone(result)
                self.assertEqual(x['alpha_execution_reason'],liq.UNKNOWN)
            self.assertEqual(b,before)
            with patch.object(p.independent_shadow,'current_policy',return_value='A'):
                self.assertIsNotNone(p.size(x,b,primary_final=True))
        self.assertEqual(b,before)

    def test_final_admission_rejection_exact_candidate_identity(self):
        from alfa_decision_audit import CycleAudit, capture_private
        from mexc_profit_main_v1682 import _displayed_option_reason
        from copy import deepcopy
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        # Actual two variants sharing symbol/route. Only the first was passed
        # into final admission; second remains a preview (unattempted).
        c=self.floor_candidate('LINK_USDT');c['contract_spec']['maxVol']=150  # reference >=7, final <10 under the new synthetic geometry
        self.native_target(c)
        sibling=self.floor_candidate('LINK_USDT');sibling['signal_id']='other';sibling['tp']+=.01
        self.native_target(sibling)
        diag={'LINK_USDT':{'entry_routes':{}}};decisions={};before=deepcopy(b)
        with patch.object(p,'is_quiet_hours',return_value=False):
            picked=p.admit_ranked(sc,b,[c],self.NOW,diag,{},None,decisions)
        self.assertEqual(picked,[]);self.assertEqual(b,before)
        self.assertEqual(decisions,{id(c):'ALFA_PRIMARY_NET_TP_LT_10'})
        o1={'eligible':True,'money_ok':True};o2={'eligible':True,'money_ok':True}
        with capture_private() as trace:
            audit=CycleAudit(self.NOW);audit.target(0,c,o1);audit.target(0,sibling,o2)
            pool=[c,sibling]
            res=audit.finish(diag,pool,pool,pool,pool,[],after_pilot=pool,final_rejections=decisions)
        self.assertEqual(res['target_outcomes'],{'ALFA_PRIMARY_NET_TP_LT_10':1,'NOT_SELECTED':1})
        self.assertEqual(trace[0]['targets'][0]['outcome'],'ALFA_PRIMARY_NET_TP_LT_10')
        self.assertEqual(trace[0]['targets'][1]['outcome'],'NOT_SELECTED')
        self.assertTrue(o1['preview_eligible']);self.assertFalse(o1['final_eligible'])
        self.assertEqual(o1['final_admission_status'],'REJECTED')
        self.assertEqual(_displayed_option_reason(o1),'ALFA_PRIMARY_NET_TP_LT_10')
        self.assertIsNone(o2['final_eligible']);self.assertEqual(o2['final_admission_status'],'NOT_SELECTED')
        self.assertEqual(_displayed_option_reason(o2),'V168_NOT_SELECTED')
        self.assertEqual(diag['LINK_USDT']['entry_routes']['TEST'],'ALFA_PRIMARY_NET_TP_LT_10')

    def test_final_replacement_rejection_exact_original_not_staged(self):
        from copy import deepcopy
        import mexc_multi_scanner as sc
        p,b=self.p,self.book
        pending=self.put(self.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        c=self.candidate('SOL_USDT',-1,order='MARKET',score=99);c['spread_cost_rate']=0.
        c['contract_spec']['maxVol']=160;self.native_target(c)
        before=deepcopy(b);decisions={}
        with patch.object(p,'market_beats_pending',return_value=True),patch.object(p,'is_quiet_hours',return_value=False),patch.object(sc,'_advance_single_slot') as advance:
            self.assertIsNone(p.admit_market_replacement(sc,b,pending,c,self.NOW,p.budget(b),final_rejections=decisions))
            advance.assert_not_called()
        self.assertEqual(decisions,{id(c):'ALFA_PRIMARY_NET_TP_LT_10'})
        self.assertEqual(b,before);self.assertIs(b[p.slot('LINK_USDT')+'_active'],pending)

    def test_explicit_floor_rejection_recorded_not_preview(self):
        import mexc_multi_scanner as sc
        p,b=self.p,self.book;c=self.floor_candidate('LINK_USDT');decisions={}
        diag={'LINK_USDT':{'entry_routes':{}}}
        # Force explicit final-floor check after an independently admitted
        # sizing preview, verifying that exact branch's observability.
        with patch.object(p,'is_quiet_hours',return_value=False),patch.object(p,'size',return_value={'v168_net_tp_usd':9.99}),patch.object(p,'_cat_a_admit_check',return_value=(True,None)),patch.object(sc,'_advance_single_slot') as advance:
            selected=p.admit_ranked(sc,b,[c],self.NOW,diag,{},None,decisions)
            self.assertEqual(selected,[]);advance.assert_not_called()
        self.assertEqual(decisions,{id(c):'ALFA_PRIMARY_NET_TP_LT_10'})
        self.assertNotIn('admissions',b)

    def test_owner_sui_exact_pending_only_after_native_safe_point(self):
        from copy import deepcopy
        p,b=self.p,self.book
        now=p.OWNER_CANCEL_SUI_REQUESTED+1000
        c=self.floor_candidate('SUI_USDT',order='LIMIT')
        a=self.put(c,'PENDING_LIMIT');a.update(trade_id=p.OWNER_CANCEL_SUI_ID,signal_id=p.OWNER_CANCEL_SUI_ID,placed_ts=p.OWNER_CANCEL_SUI_PLACED)
        b['consumed_signals']={p.OWNER_CANCEL_SUI_ID:a['placed_ts']}
        data={'SUI_USDT':({},None,None)}
        for changes,safe in [({'phase':'OPEN','opened_ts':now},True),({'signal_id':'other'},True),({'placed_ts':p.OWNER_CANCEL_SUI_PLACED+1},True),({},False)]:
            alt=deepcopy(a);alt.update(changes);b[p.slot('SUI_USDT')+'_active']=alt
            with patch.object(p.pending_priority,'safe_pending',return_value=safe):
                self.assertIsNone(p.owner_cancel_exact_sui(b,data,now))
            self.assertIs(b[p.slot('SUI_USDT')+'_active'],alt)
        b[p.slot('SUI_USDT')+'_active']=a
        with patch.object(p.pending_priority,'safe_pending',return_value=True):
            self.assertIsNone(p.owner_cancel_exact_sui(b,data,p.OWNER_CANCEL_SUI_REQUESTED-1))
            got=p.owner_cancel_exact_sui(b,data,now)
            self.assertIsNotNone(got)
            self.assertEqual(got['reason'],'LIMIT_OWNER_CANCEL_NET_TP_LT_10')
            self.assertEqual(got['quality'],'ADMIN_CANCEL')
            self.assertIsNone(p.owner_cancel_exact_sui(b,data,now+1000))
        self.assertIsNone(b[p.slot('SUI_USDT')+'_active'])
        self.assertIn(p.OWNER_CANCEL_SUI_ID,b['consumed_signals'])
        self.assertEqual(len(b[p.slot('SUI_USDT')+'_unfilled']),1)
        self.assertFalse(b.get(p.slot('SUI_USDT')+'_history'))


class LiquidationTierTests(unittest.TestCase):
    NOW=1800000000000
    def evidence(self,side=1,mode='CUSTOM'):
        import alfa_primary_liquidation as l
        f=dict(symbol='LINK_USDT',countryConfigContractMaxLeverage=0,minLeverage=1,maxLeverage=10,
               contractSize=1,volUnit=1,minVol=1,maxVol=200,limitMaxVol=200,
               riskLimitType='BY_VOLUME',riskLimitMode=mode,riskLongShortSwitch=0,liquidationFeeRate=.0004,
               riskLimitCustom=[dict(level=1,maxVol=100,mmr=.02,imr=.10,maxLeverage=10),
                                dict(level=2,maxVol=200,mmr=.12,imr=.25,maxLeverage=4)],
               maintenanceMarginRate=.02,initialMarginRate=.10,
               riskBaseVol=100,riskIncrVol=100,riskIncrMmr=.10,riskIncrImr=.15,riskLevelLimit=2)
        c=dict(symbol='LINK_USDT',entry=100.,stop=97. if side==1 else 103.,side=side,order_type='LIMIT',
               bid=100.,ask=100.,liquidation_metadata=l.capture_detail(f,self.NOW,l.COUNTRY_SOURCE),
               liquidation_mark=l.capture_mark(dict(symbol='LINK_USDT',timestamp=self.NOW,bid1=100,ask1=100,fairPrice=100),self.NOW))
        return c
    def check(self,c,q=1,lev=5):
        import alfa_primary_liquidation as l
        return l.verify(c,dict(contracts=q,qty=q,contract_size=1,contract_step=1),lev,self.NOW,lambda *a:.3,0.)
    def test_custom_boundary_exact_and_adverse_mark(self):
        import alfa_primary_liquidation as l
        self.assertIsNone(self.check(self.evidence(),100)[0])
        self.assertEqual(self.check(self.evidence(),101)[0],l.RISK)
        self.assertEqual(self.check(self.evidence(),201)[0],l.RISK)
        for side,mark in ((1,84.),(-1,116.)):
            c=self.evidence(side);c['liquidation_mark']['fair_price']=mark
            self.assertEqual(self.check(c)[0],l.RISK)
        reason,proof=self.check(self.evidence())
        self.assertIsNone(reason);self.assertEqual(proof['tier'],1)
        self.assertEqual(proof['mmr'],.02);self.assertGreater(proof['cushion_usdt'],0)
    def test_unknown_metadata_fail_closed(self):
        import alfa_primary_liquidation as l
        for field,value in [('riskLimitType','BY_VALUE'),('liquidationFeeRate',None),('riskLongShortSwitch',1),
                            ('riskLimitCustom',[dict(level=2,maxVol=100,mmr=.02,imr=.10,maxLeverage=10)])]:
            c=self.evidence();c['liquidation_metadata']['fields'][field]=value
            self.assertEqual(self.check(c)[0],l.UNKNOWN)
        c=self.evidence();c['liquidation_mark']['exchange_ts']=self.NOW-60001
        self.assertEqual(self.check(c)[0],l.UNKNOWN)
        c=self.evidence();c['liquidation_mark']['symbol']='SOL_USDT'
        self.assertEqual(self.check(c)[0],l.UNKNOWN)
    def test_increment_boundary_country_cap(self):
        import alfa_primary_liquidation as l
        self.assertIsNone(self.check(self.evidence(mode='INCREASE'),100)[0])
        self.assertEqual(self.check(self.evidence(mode='INCREASE'),101)[0],l.RISK)
        c=self.evidence(mode='INCREASE');c['liquidation_metadata']['fields']['countryConfigContractMaxLeverage']=4
        self.assertEqual(self.check(c)[0],l.RISK)
        c=self.evidence(mode='INCREASE');c['liquidation_metadata']['fields']['riskLongShortSwitch']=1
        self.assertEqual(self.check(c)[0],l.UNKNOWN)
    def test_capture_mark_requires_real_provider_timestamp(self):
        import alfa_primary_liquidation as l
        row=dict(symbol='LINK_USDT',bid1=100,ask1=101,fairPrice=100)
        self.assertIsNone(l.capture_mark(row,self.NOW))
        row['timestamp']=self.NOW-60001
        self.assertIsNone(l.capture_mark(row,self.NOW))
        row['timestamp']=self.NOW+1
        self.assertIsNone(l.capture_mark(row,self.NOW))
        row['timestamp']=self.NOW
        self.assertEqual(l.capture_mark(row,self.NOW)['exchange_ts'],self.NOW)
    def test_independent_market_and_limit_quantity_caps(self):
        import alfa_primary_liquidation as l
        # Native LTC shape b10dd376: limitMaxVol exceeds regular maxVol.
        # The focused fixture uses observed cap ordering and synthetic tier/price.
        c=self.evidence();f=c['liquidation_metadata']['fields']
        f.update(maxVol=3200000,limitMaxVol=3700000)
        self.assertIsNone(self.check(c,99)[0])
        # Test reverse order separately with unchanged native tier/stress.
        f.update(maxVol=80,limitMaxVol=60)
        self.assertEqual(self.check(c,70)[0],l.RISK)
        c['order_type']='MARKET';self.assertIsNone(self.check(c,70)[0])
        self.assertEqual(self.check(c,81)[0],l.RISK)
        f.update(maxVol=60,limitMaxVol=80)
        c['order_type']='LIMIT'
        self.assertIsNone(self.check(c,60)[0])
        self.assertEqual(self.check(c,61)[0],l.RISK)
        f.update(minVol=2,limitMaxVol=1)
        self.assertEqual(self.check(c,2)[0],l.UNKNOWN)

    def test_one_tier_zero_increment_and_above_base(self):
        import alfa_primary_liquidation as l
        # Actual native b10dd376 sole volume tiers for APT/ORDI/NEAR.
        # Preserve observed base/caps/MMR/IMR/increment; quote fixture synthetic.
        for symbol,bound in [('APT_USDT',14684200),('ORDI_USDT',242000),('NEAR_USDT',520000)]:
            with self.subTest(symbol=symbol):
                c=self.evidence(mode='INCREASE');f=c['liquidation_metadata']['fields']
                c['symbol']=symbol;c['liquidation_mark']['symbol']=symbol;f['symbol']=symbol
                f.update(maxVol=bound,limitMaxVol=bound,riskBaseVol=bound,riskIncrVol=0,riskLevelLimit=1,
                         maintenanceMarginRate=.004,initialMarginRate=.005,riskLongShortSwitch=0)
                self.assertIsNone(self.check(c,bound)[0])
                self.assertEqual(self.check(c,bound+1)[0],l.RISK)
                # Also test beyond declared sole base below general order caps.
                f.update(maxVol=bound+100,limitMaxVol=bound+100)
                self.assertEqual(self.check(c,bound+1)[0],l.RISK)
                # Multi-tier zero cannot be interpreted as an unlimited tier.
                f['riskLevelLimit']=2
                self.assertEqual(self.check(c,1)[0],l.UNKNOWN)

    def test_pinned_b10dd376_native_metadata_synthetic_quantity_not_trade(self):
        import alfa_primary_liquidation as l
        # All public venue metadata/fair quote values below are immutable
        # b10dd376 observations. Quantity, entry/SL and stress cost are explicit
        # synthetic fixtures, NOT actual ALFA orders or profitability evidence.
        now=1798018903887;detail_ts=1798018894112;mark_recv=1798018901988
        common=dict(countryConfigContractMaxLeverage=0,minLeverage=1,maxLeverage=200,volUnit=1,minVol=1,
                    riskLimitType='BY_VOLUME',maintenanceMarginRate=.004,initialMarginRate=.005,
                    riskIncrVol=0,riskLevelLimit=1,riskLongShortSwitch=0)
        native=[
            ('LTC_USDT',.01,3200000,3700000,4500000,'CUSTOM',0.,0.,.0002,42.09,42.08,42.09,1798018900518),
            ('APT_USDT',.1,14684200,14684200,14684200,'INCREASE',.056,.095,.0002,.343,.3429,.343,1798018900579),
            ('ORDI_USDT',.1,242000,242000,242000,'INCREASE',.056,.095,0.,2.229,2.23,2.231,1798018900689),
            ('NEAR_USDT',1.,520000,520000,520000,'INCREASE',.004,.004,.0002,2.167,2.167,2.168,1798018900489),
        ]
        for sym,cs,maxq,limitq,base,mode,mm,im,fee,fair,bid,ask,mark_ts in native:
            with self.subTest(symbol=sym):
                f={**common,'symbol':sym,'contractSize':cs,'maxVol':maxq,'limitMaxVol':limitq,'riskBaseVol':base,
                   'riskLimitMode':mode,'riskIncrMmr':mm,'riskIncrImr':im,'liquidationFeeRate':fee}
                if mode=='CUSTOM':
                    f['riskLimitCustom']=[dict(level=1,maxVol=3200000,mmr=.004,imr=.005,maxLeverage=200),
                                          dict(level=2,maxVol=4500000,mmr=.01,imr=.02,maxLeverage=50)]
                c=dict(symbol=sym,side=1,entry=ask,stop=ask*.97,order_type='LIMIT',bid=bid,ask=ask,
                       liquidation_metadata=l.capture_detail(f,detail_ts,l.DETAIL_SOURCE),
                       liquidation_mark=l.capture_mark(dict(symbol=sym,timestamp=mark_ts,bid1=bid,ask1=ask,fairPrice=fair),mark_recv))
                z=dict(contracts=10,qty=10*cs,contract_size=cs,contract_step=1)
                reason,proof=l.verify(c,z,5,now,lambda *x:ask*.002,0.)
                self.assertIsNone(reason,(sym,reason))
                self.assertEqual(proof['tier'],1);self.assertGreater(proof['cushion_usdt'],0)

    def test_public_country_endpoint_allowed_not_account(self):
        self.assertEqual(a._market_url(a.PUBLIC_ORIGIN+'/api/v1/contract/detail/country'),
                         a.PUBLIC_ORIGIN+'/api/v1/contract/detail/country')
        with self.assertRaises(ValueError):a._market_url(a.PUBLIC_ORIGIN+'/api/v1/private/account/risk_limit')

class DecisionCoverageTests(unittest.TestCase):
    def test_stage_counts_and_private_trace_no_mutations(self):
        from alfa_decision_audit import CycleAudit, capture_private
        from copy import deepcopy
        now=1800000000000
        candidates=[{'symbol':'LINK_USDT','signal_id':f'private-{i}','entry':100+i} for i in range(5)]
        opts=[{'eligible':True} for _ in range(4)]+[{'reason':'INSUFFICIENT_DATA'}]
        before=deepcopy((candidates,opts))
        with capture_private() as trace:
            audit=CycleAudit(now)
            audit.symbol('LINK_USDT',{'quote_valid':True,'quote_ts':now,'bid':99.,'ask':101.},[[],[],[],[],[]],{})
            for candidate,opt in zip(candidates,opts):
                raw=audit.candidate('LINK_USDT','R',candidate)
                audit.raw_result(raw,'TARGET_VARIANTS')
                audit.target(raw,candidate,opt)
            result=audit.finish({'LINK_USDT':{'entry_routes':{'R':'ELIGIBLE'}}},
                candidates[:4],candidates[:3],candidates[:2],candidates[:1],candidates[:1])
        self.assertEqual(result['target_outcomes'],{'ADMITTED':1,'BTC_PRESSURE_FILTER':1,
            'SIGNAL_GATE_FILTER':1,'ADMISSION_UNAVAILABLE':1,'INSUFFICIENT_DATA':1})
        self.assertNotIn('private-',json.dumps(result))
        self.assertEqual(trace[0]['targets'][0]['geometry']['signal_id'],'private-0')
        self.assertIsNone(trace[0]['market']['LINK_USDT']['executable_size'])
        self.assertEqual((candidates,opts),before)
        self.assertEqual(result['trade_count_missing'],1)
        self.assertEqual(result['trade_count_missing_reasons'],{'NO_FRESH_VALID_TRADE_WINDOW':1})

    def test_trade_count_missing_reasons_and_valid_zero(self):
        from alfa_decision_audit import CycleAudit
        audit=CycleAudit(100)
        for sym,flow in [('A',{'deals_error':'HTTPError'}),('B',{}),('C',{'trade_count':0})]:
            audit.symbol(sym,{},[[],[],[],[],[]],flow)
        result=audit.finish({},[],[],[],[],[])
        self.assertEqual(result['trade_count_missing_reasons'],
                         {'DEALS_REQUEST_OR_PARSE_ERROR':1,'NO_FRESH_VALID_TRADE_WINDOW':1})
        self.assertEqual(result['trade_count_observed'],1)
        self.assertEqual(result['trade_count_missing'],2)
        self.assertEqual(result['private_persistence'],'NOT_OBSERVED_BY_SCANNER')

    def test_observation_failure_does_not_change_trade_decisions(self):
        from alfa_decision_audit import CycleAudit
        audit=CycleAudit(100)
        audit.symbol('X',{},[],{})
        result=audit.finish({},[],[],[],[],[])
        self.assertEqual(result['status'],'INCOMPLETE')
        self.assertEqual(result['observer_errors'],1)

# Include the isolated runner regression cases in the existing offline job.
from test_atlas_structural_lock import StructuralLockTests

if __name__ == '__main__':
    unittest.main()
