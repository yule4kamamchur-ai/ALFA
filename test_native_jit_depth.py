"""Native scanner OFF parity and bounded detached depth ordering, no network."""
import unittest,os
from copy import deepcopy
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
import alfa_jit_depth_native as native
from mexc_direction import signal_event_key

NOW=1800000000000

def payload():
    return {'success':True,'code':0,'data':{'timestamp':NOW,'version':1,'bids':[[99.99,3,80]],'asks':[[100.01,3,80]]}}


class NativeDepthJITTests(unittest.TestCase):
    def test_atomic_dupe_and_cross_scope_429_floor(self):
        state=native._ProcessLedger();started=Event();release=Event();calls=[]
        def limited(url):
            calls.append(url);started.set()
            if not release.wait(2):raise RuntimeError('test timeout')
            raise HTTPError(url,429,'rate limited',{},None)
        with patch.object(native,'_GLOBAL',state),patch('time.monotonic_ns',return_value=1_000_000_000),patch('time.time_ns',return_value=NOW*1000000):
            cycle=native.DepthCycle(NOW,['SOL_USDT','LINK_USDT'],limited)
            try:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first=pool.submit(cycle.fetch,native.ORIGIN+'/api/v1/contract/depth/SOL_USDT?limit=10')
                    self.assertTrue(started.wait(2))
                    second=pool.submit(cycle.fetch,native.ORIGIN+'/api/v1/contract/depth/LINK_USDT?limit=10')
                    release.set()
                    with self.assertRaises(HTTPError):first.result(timeout=2)
                    with self.assertRaises(ValueError):second.result(timeout=2)
                self.assertEqual(len(calls),1)
                self.assertEqual(cycle.report()['fixture_fetch_attempts'],1)
                self.assertEqual(state.cooldown_until_ns,16_000_000_000)
            finally:cycle.close()
            with self.assertRaises(ValueError):native.DepthCycle(NOW,['SOL_USDT'],limited)
            cycle2=native.DepthCycle(NOW+1,['SOL_USDT'],limited)
            try:
                with self.assertRaises(ValueError):cycle2.fetch(native.ORIGIN+'/api/v1/contract/depth/SOL_USDT?limit=10')
                self.assertEqual(len(calls),1)
            finally:cycle2.close()

    def test_one_get_per_symbol_and_strict_payload(self):
        with patch.object(native,'_GLOBAL',native._ProcessLedger()),patch('time.time_ns',return_value=NOW*1000000):
            calls=[]
            cycle=native.DepthCycle(NOW,['SOL_USDT'],lambda url:(calls.append(url),payload())[1])
            url=native.ORIGIN+'/api/v1/contract/depth/SOL_USDT?limit=10'
            try:
                cycle.fetch(url)
                with self.assertRaises(ValueError):cycle.fetch(url)
                self.assertEqual(len(calls),1)
            finally:cycle.close()
            wrong=payload();wrong['code']=500
            cycle=native.DepthCycle(NOW+1,['SOL_USDT'],lambda url:(calls.append(url),wrong)[1])
            try:
                with self.assertRaises(ValueError):cycle.fetch(url)
                with self.assertRaises(ValueError):cycle.fetch(url)
                self.assertEqual(len(calls),2)
            finally:cycle.close()
            stale=payload();stale['data']['timestamp']=NOW-2001
            cycle=native.DepthCycle(NOW+2,['SOL_USDT'],lambda url:stale)
            try:
                self.assertEqual(cycle.fetch(url),stale)
                self.assertEqual(cycle.report()['receipt_status']['SOL_USDT'],'JIT_STALE_AT_RECEIPT')
                self.assertEqual(cycle.report()['fixture_fetch_attempts'],1)
            finally:cycle.close()

    def test_actual_native_scanner_and_existing_management_evidence_parity(self):
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as p
        from collections import Counter
        now=fx.DepthLastScheduleTests.NOW
        helper=fx.TwoRiskSlotsTests();helper.p=p;helper.NOW=now-60000
        helper.book={'_v168_asof':helper.NOW,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS],'last_run_ts':helper.NOW}
        c=helper.candidate('SOL_USDT',order='LIMIT')
        c.update(entry=98.,stop=96.,tp=103.8,risk=2.,rr=2.9,spread_cost_rate=0.,price=100.)
        helper.native_target(c);helper.put(c,'PENDING_LIMIT')
        witness={'symbol':'LINK_USDT','side':1,'v167_route':'ST_M15_CONTROL','route':'LIMIT',
                 'model_schema':'OLD_FIXTURE','signal_event_key':'LINK_USDT:1:EVENT:999999','signal_id':'fixture-history',
                 'source':'SHADOW','quality':'OBSERVED_M1','cost_status':p.GOOD_FUND,'placed_ts':now-300000,
                 'opened_ts':now-240000,'closed_ts':now-180000,'net_r':.5,'entry':100.,'exit':101.,'risk':2.,'tp':106.,
                 'alpha_exit_policy':'V168_STRUCTURAL'}
        self.assertTrue(p.old_evidence(witness));helper.book['v168_probe_history']=[witness]
        seed={par.KEY:{'books':{p.PROFILE:helper.book}}}
        data=[];reqs=[];baseline_payloads={};all_traces=[]
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch.object(native,'_GLOBAL',native._ProcessLedger()):
            fx.a._paper_environment();os.environ.pop('GITHUB_RUN_ID',None);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            for trial in (False,True):
                calls=[];mem=deepcopy(seed)
                def fetch(url):
                    calls.append(url)
                    row=fx.fixture(url)
                    if '/depth/' in url:
                        row.update(success=True,code=0);row['data']['version']=1
                    baseline_payloads[url]=deepcopy(row)
                    return row
                frozen=native.FrozenFixtureTransport(baseline_payloads) if trial else None
                state=sc.run_scan(fetcher=frozen if trial else fetch,now_ms=now,memory=mem,apply_locks=False,primary_profit=True,jit_depth_trial=trial)
                if trial:calls=frozen.calls
                self.assertEqual(len([u for u in calls if '/depth/' in u]),7)
                self.assertEqual(len(set(u for u in calls if '/depth/' in u)),7)
                if trial:
                    report=state['health'].pop('jit_depth_trial')
                    self.assertEqual(report['fixture_fetch_attempts'],7)
                    self.assertEqual(report['full_native_revalidation'],'HOLD')
                else:self.assertNotIn('jit_depth_trial',state['health'])
                state['health']['timings']={}
                # Actual full native algorithm once per isolated arm, with
                # observers only. No detector injection or forced candidate here.
                root=mem[par.KEY];trace={}
                def identity(pool):
                    return [tuple(c.get(k) for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type','v167_route','model_schema')) for c in pool]
                def observe_gate(name,fn):
                    def call(pool,*args,**kwargs):
                        before=identity(pool)
                        result=fn(pool,*args,**kwargs)
                        trace[name]=(before,identity(result[0]))
                        return result
                    return call
                real_admit=p.admit_ranked
                def observe_admit(scanner,book,eligible,*args,**kwargs):
                    trace['final_ranked']=identity(p.ranked_candidates(eligible))
                    chosen=real_admit(scanner,book,eligible,*args,**kwargs)
                    trace['selected']=identity(chosen)
                    return chosen
                with patch.object(p.gate,'filter_pool',side_effect=observe_gate('V176',p.gate.filter_pool)),                     patch.object(p.v175,'filter_pool',side_effect=observe_gate('BTC',p.v175.filter_pool)),                     patch.object(p.alt_trend_pilot,'filter_pool',side_effect=observe_gate('ALT_PILOT',p.alt_trend_pilot.filter_pool)),                     patch.object(p,'weak_route_paper_pool',side_effect=observe_gate('WEAK',p.weak_route_paper_pool)),                     patch.object(p,'admit_ranked',side_effect=observe_admit):
                    out=par.update(sc,root,state,state.pop('_v164_inputs'),state.pop('_v164_flow'),
                                   allow_new=True,primary_profit=True,allow_new_primary=True)
                self.assertFalse(any(r.get('mode')=='ERROR' for r in out['accounts'].values()))
                self.assertIn('final_ranked',trace);self.assertIn('selected',trace)
                data.append((root,state,out));reqs.append(Counter(calls));all_traces.append(trace)
            self.assertEqual(reqs[0],reqs[1]);self.assertEqual(data[0],data[1]);self.assertEqual(all_traces[0],all_traces[1])
            trace=all_traces[0]
            print('JIT_NATIVE_FIXTURE_PAIR', {name:len(value) if name in ('final_ranked','selected') else [len(x) for x in value] for name,value in trace.items()},
                  'NO_FINAL_ELIGIBLE_NOT_EVALUATED' if not trace['final_ranked'] else 'FIXTURE_FINAL_RANK_ONLY_NOT_LIVE')

    def test_real_or_unbounded_fetcher_rejected_before_any_request(self):
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        calls=[]
        def unsafe(url):calls.append(url);return {}
        with patch.dict(os.environ),patch('time.time_ns',return_value=NOW*1000000):
            fx.a._paper_environment();os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            with self.assertRaises(ValueError):
                sc.run_scan(fetcher=unsafe,now_ms=NOW,memory={},apply_locks=False,primary_profit=True,jit_depth_trial=True)
            with self.assertRaises(ValueError):
                sc.run_scan(fetcher=native.FrozenFixtureTransport({}),now_ms=NOW+1,memory={},apply_locks=False,primary_profit=True,jit_depth_trial=True)
        self.assertEqual(calls,[])

    def test_native_precursor_rank_late_only_no_second_request(self):
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        now=fx.DepthLastScheduleTests.NOW
        actual=sc.analyze_instrument;calls=[];captured={}
        def detector(spec,*args,**kwargs):
            out=actual(spec,*args,**kwargs)
            sym=spec['symbol']
            # Explicit synthetic precursor injected at the native detector
            # output boundary, not claimed to pass actual final admission.
            if kwargs.get('research_candidates') and sym in ('SOL_USDT','LINK_USDT'):
                known=now-1000
                out['_alpha_candidates']=list(out.get('_alpha_candidates',[]))+[dict(symbol=sym,side=1,
                    order_type='MARKET',status='READY',signal_known_ts=known,signal_event_key=signal_event_key(sym,1,known),
                    score=999.,rank_score=999.)]
            return out
        def fetch(url):
            calls.append(url);row=fx.fixture(url)
            if '/depth/' in url:row.update(success=True,code=0);row['data']['version']=1
            captured[url]=deepcopy(row)
            return row
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch.object(native,'_GLOBAL',native._ProcessLedger()),patch.object(sc,'analyze_instrument',side_effect=detector):
            fx.a._paper_environment();os.environ.pop('GITHUB_RUN_ID',None);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            frozen=native.FrozenFixtureTransport(captured)
            state=sc.run_scan(fetcher=frozen,now_ms=now,memory={},apply_locks=False,primary_profit=True,jit_depth_trial=True)
        d=[urlsplit(u).path.split('/')[-1] for u in frozen.calls if '/depth/' in u]
        self.assertEqual(len(d),7);self.assertEqual(len(set(d)),7)
        self.assertEqual(set(d[-2:]),{'SOL_USDT','LINK_USDT'})
        report=state['health']['jit_depth_trial']
        self.assertEqual(report['status'],'PRECURSOR_ONLY_NOT_FINAL_RANK')
        self.assertIsNone(report['eligible_final_count'])
        self.assertEqual(report['fixture_fetch_attempts'],7)

if __name__=='__main__':unittest.main()
