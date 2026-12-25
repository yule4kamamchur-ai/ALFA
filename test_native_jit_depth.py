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
                    inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
                    if trial:stock_t1_source=deepcopy((root,state,inputs,flow))
                    import mexc_storage_v1716 as archive
                    @archive.archival_cycle
                    def execute():
                        if not trial:
                            return root,par.update(sc,root,state,inputs,flow,allow_new=True,primary_profit=True,allow_new_primary=True),state
                        deals={sym:{k:v for k,v in snap.items() if not k.startswith('depth_') and k not in ('best_bid','best_ask')} for sym,snap in flow.items()}
                        before=deepcopy((root,state,inputs,deals))
                        with native.open_parallel_fixture(sc,root,state,inputs,deals,fixture_transport=frozen,allow_new=True,allow_new_primary=True) as stage:
                            cp=stage.checkpoint()
                            self.assertTrue(cp['st_control_staged'])
                            self.assertEqual(cp['stage'],'NATIVE_CONTROL_PRIMARY_PRE_FLOW_FIXED_FIXTURE')
                            self.assertEqual(cp['new_control_closures'],0)
                            self.assertEqual(cp['new_control_closure_status'],'NOT_EVALUATED_NO_NEW_CLOSURE')
                            result=stage.resume(flow)
                            with self.assertRaises(ValueError):stage.resume(flow)
                            print('NATIVE_PARALLEL_RESUMABLE_CHECKPOINT',{'control_staged':cp['st_control_staged'],'transfer_count':cp['native_control_transfer_count'],'new_control_closures':cp['new_control_closures'],'primary_preflow':len(cp['primary']['eligible']),'closure_status':cp['new_control_closure_status']})
                        self.assertEqual((root,state,inputs,deals),before)
                        return result
                    root,out,state=execute()
                self.assertFalse(any(r.get('mode')=='ERROR' for r in out['accounts'].values()))
                self.assertIn('final_ranked',trace);self.assertIn('selected',trace)
                data.append((sc._json_bytes(root),sc._json_bytes(state),sc._json_bytes(out)));reqs.append(Counter(calls));all_traces.append(trace)
            self.assertEqual(reqs[0],reqs[1]);self.assertEqual(data[0],data[1]);self.assertEqual(all_traces[0],all_traces[1])
            trace=all_traces[0]
            print('JIT_NATIVE_FIXTURE_PAIR', {name:len(value) if name in ('final_ranked','selected') else [len(x) for x in value] for name,value in trace.items()},
                  'NO_FINAL_ELIGIBLE_NOT_EVALUATED' if not trace['final_ranked'] else 'FIXTURE_FINAL_RANK_ONLY_NOT_LIVE')
            # Same already-acquired native stock frame, actual distinct t1
            # no-admit continuation; no additional scan/request.
            import alfa_jit_live_adapter as live
            rr,x,ii,ff=deepcopy(stock_t1_source)
            tape={sym:native._native_tape_fields(snap) for sym,snap in ff.items()}
            receipts={sym:{'url':native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10',
                'payload':baseline_payloads[native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'],
                'receive_ms':snap['depth_received_ts'],'decision_ms':now+100} for sym,snap in ff.items()}
            @archive.archival_cycle
            def prepared_parallel():
                before=deepcopy((rr,x,ii,tape))
                with native.open_parallel_fixture(sc,rr,x,ii,tape,fixture_transport=frozen,allow_new=True,allow_new_primary=True,actual_t1=True) as stage:
                    cp=stage.checkpoint()
                    self.assertEqual(cp['stage'],'ORDINARY_ACTIVE_MANAGEMENT_FALLBACK')
                    self.assertEqual(cp['native_management']['clock_sensitive_active'],{p.PROFILE:1})
                    self.assertFalse(cp['jit_eligible'])
                    self.assertFalse(hasattr(stage,'primary'))
                    self.assertEqual((rr,x,ii,tape),before)
                    with patch('time.time',return_value=(now+100)/1000),patch('time.time_ns',return_value=(now+100)*1000000):
                        result=stage.resume_prepared_t1(ff,now+100)
                        with self.assertRaises(ValueError):stage.resume_prepared_t1(ff,now+100)
                    return result
            rb,ob,sb=prepared_parallel()
            self.assertFalse(any(v.get('mode')=='ERROR' for v in ob['accounts'].values()))
            self.assertEqual(sb['updated_ts'],now+100)
            self.assertEqual(rb['books'][p.PROFILE]['last_run_ts'],now+100)
            ra,xa,ia,fa=deepcopy(stock_t1_source);xa['updated_ts']=now+100
            from datetime import datetime,timezone
            xa['updated_kyiv']=datetime.fromtimestamp((now+100)/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
            with patch('time.time',return_value=(now+100)/1000),patch('time.time_ns',return_value=(now+100)*1000000):
                oa=archive.archival_cycle(par.update)(sc,ra,xa,ia,fa,allow_new=True,primary_profit=True,allow_new_primary=True)
            self.assertFalse(any(v.get('mode')=='ERROR' for v in oa['accounts'].values()))
            keys=('symbol','phase','entry','stop','tp','placed_ts','opened_ts')
            self.assertEqual([[v.get(k) for k in keys] for v in p.positions(ra['books'][p.PROFILE])],
                             [[v.get(k) for k in keys] for v in p.positions(rb['books'][p.PROFILE])])
            self.assertEqual(ra['books'][p.PROFILE].get('admissions',0),rb['books'][p.PROFILE].get('admissions',0))
            self.assertEqual(p.rows(ra['books'][p.PROFILE],'_history'),p.rows(rb['books'][p.PROFILE],'_history'))
            self.assertEqual(live._parallel_final_lifecycle(ra),live._parallel_final_lifecycle(rb))
            self.assertEqual(sc._json_bytes(ra),sc._json_bytes(rb))
            self.assertEqual(sc._json_bytes(xa),sc._json_bytes(sb))
            self.assertEqual(sc._json_bytes(oa),sc._json_bytes(ob))
            cancellation=rb['books'][p.PROFILE][p.slot('SOL_USDT')+'_unfilled'][0]
            self.assertEqual(cancellation['ts'],now+100)
            self.assertEqual(cancellation['eval_events'][0]['ts'],now+100)
            self.assertEqual(cancellation['eval_events'][0]['observed_at_ms'],now+100)
            print('NATIVE_T1_ORDINARY_FALLBACK_PARITY',{'accounts':len(ob['accounts']),'actual_t1':sb['updated_ts'],
                'final_lifecycle_exact':True,'native_admission':None,'status':'ORDINARY_ACTIVE_MANAGEMENT_NO_JIT',
                'cancellation_reason':cancellation.get('reason'),'events':len(cancellation['eval_events'])})

            # Reuse the identical captured native frame for the clock-sensitive
            # ST control case, with a synthetic existing native OPEN and no primary
            # reservation. No new native scan or candidate injection.
            rc,xc,ic,fc=deepcopy(stock_t1_source)
            primary=rc['books'][p.PROFILE]
            pending=primary.pop(p.slot('SOL_USDT')+'_active')
            control=deepcopy(pending)
            control.update(phase='OPEN',opened_ts=now-180000,placed_ts=now-240000,
                model_schema=sc.MODEL_SCHEMA,trade_id='fixture-control-open',
                entry=98.,stop=96.,initial_stop=96.,risk=2.,tp=103.8,
                sizing=sc.compute_sizing(98.,96.,103.8,deposit=100.,risk_pct=3.,max_leverage=5.))
            self.assertIsNotNone(control['sizing'])
            rc['books']['ST_M15_CONTROL']={'cm_active':control,'last_run_ts':now-60000,'started_ts':now-300000}
            rc_before=deepcopy(rc)
            @archive.archival_cycle
            def actual_st_t1():
                with native.open_parallel_fixture(sc,rc,xc,ic,tape,fixture_transport=frozen,
                    allow_new=True,allow_new_primary=True,actual_t1=True) as stage:
                    cp=stage.checkpoint()
                    self.assertFalse(cp['st_control_staged'])
                    self.assertEqual(cp['st_control_clock'],'ORDINARY_T1')
                    self.assertEqual(stage.transfers,p.transfer_rows(rc['books'],()))
                    self.assertEqual(rc,rc_before)
                    with patch('time.time',return_value=(now+100)/1000),patch('time.time_ns',return_value=(now+100)*1000000):
                        control_proof=stage.prepare_control_t1(fc,now+100)
                        self.assertEqual(control_proof['status'],'CONTROL_TRANSFER_EXACT')
                        pre=stage.primary.evaluate_priority_batch_v2(fc,now+100,depth_receipts=receipts)
                        self.assertEqual(pre['native_postflow_ranked_count'],0)
                        result=stage.resume_prepared_t1(fc,now+100)
                        return result
            rd,od,sd=actual_st_t1()
            self.assertFalse(any(v.get('mode')=='ERROR' for v in od['accounts'].values()))
            self.assertEqual(rc,rc_before)
            re,xe,ie,fe=deepcopy((rc,xc,ic,fc));xe['updated_ts']=now+100
            xe['updated_kyiv']=datetime.fromtimestamp((now+100)/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
            with patch('time.time',return_value=(now+100)/1000),patch('time.time_ns',return_value=(now+100)*1000000):
                oe=archive.archival_cycle(par.update)(sc,re,xe,ie,fe,allow_new=True,primary_profit=True,allow_new_primary=True)
            self.assertFalse(any(v.get('mode')=='ERROR' for v in oe['accounts'].values()))
            self.assertEqual(p.transfer_rows(rd['books'],()),p.transfer_rows(re['books'],()))
            self.assertEqual(rd['books']['ST_M15_CONTROL'],re['books']['ST_M15_CONTROL'])
            self.assertEqual(live._parallel_final_lifecycle(rd),live._parallel_final_lifecycle(re))
            self.assertEqual(od['accounts']['ST_M15_CONTROL']['open_count'],1)
            rejected_book=deepcopy(rc['books'][p.PROFILE]);untouched=deepcopy(rejected_book)
            with self.assertRaisesRegex(ValueError,'Detached sequential native admission scope'):
                p.admit_ranked(sc,rejected_book,[],now+100,{},{},_detached_t1_batch=object())
            self.assertEqual(rejected_book,untouched)
            print('NATIVE_T1_ACTIVE_ST_CONTROL_PARITY',{'accounts':len(od['accounts']),
                'control_open_count':od['accounts']['ST_M15_CONTROL']['open_count'],
                'control_transfer_count':len(p.transfer_rows(rd['books'],())),
                'final_lifecycle_exact':True,'native_admission':None})

    def test_nonempty_native_primary_candidate_full_stage_receipts(self):
        self._seeded_native_fixture(False)

    def test_existing_preferred_market_with_native_venue_witness(self):
        self._seeded_native_fixture(True)

    def test_existing_preferred_market_pb_native_t1_recheck(self):
        self._seeded_native_fixture(True,pb_source=True)

    def _seeded_native_fixture(self,complete_preferred,pb_source=False):
        # Existing PR84 nonempty native MARKET fixture or existing preferred SMC
        # MARKET + existing successful native venue witness inputs. No gate is mocked to
        # pass; each native function executes once at its normal algorithm stage.
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        import mexc_profit_v168 as p
        from test_market_diagnostics import _series
        from collections import Counter
        now=fx.DepthLastScheduleTests.NOW
        captured={};results=[]
        helper=fx.TwoRiskSlotsTests();helper.p=p;helper.NOW=now-60000
        helper.book={'_v168_asof':helper.NOW,'_v167_slots':[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS],'last_run_ts':helper.NOW}
        raw_symbol='SOL_USDT' if complete_preferred else 'LINK_USDT'
        pending=helper.candidate('LINK_USDT' if complete_preferred else 'SOL_USDT',order='LIMIT')
        pending.update(entry=98.,stop=96.,tp=103.8,risk=2.,rr=2.9,spread_cost_rate=0.,price=100.)
        helper.native_target(pending);helper.put(pending,'PENDING_LIMIT')['alpha_limit_strict']=True
        witness={'symbol':'LINK_USDT','side':1,'v167_route':'ST_M15_CONTROL','route':'LIMIT',
                 'model_schema':'OLD_FROZEN_FIXTURE','signal_event_key':'LINK_USDT:1:EVENT:999991',
                 'signal_id':'fixture-history','source':'SHADOW','quality':'OBSERVED_M1','cost_status':p.GOOD_FUND,
                 'placed_ts':now-300000,'opened_ts':now-240000,'closed_ts':now-180000,'net_r':.5,
                 'entry':100.,'exit':101.,'risk':2.,'tp':106.,'alpha_exit_policy':'V168_STRUCTURAL'}
        self.assertTrue(p.old_evidence(witness));helper.book['v168_probe_history']=[witness]
        bases=[]
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch.object(native,'_GLOBAL',native._ProcessLedger()):
            fx.a._paper_environment();os.environ.pop('GITHUB_RUN_ID',None);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            # Reuse the existing native liquidity witness builder, not mock
            # verify or size. API fixtures supply its exact contract metadata
            # and preferred-market test BBO as the scanner's own inputs.
            venue=helper.floor_candidate('SOL_USDT')['liquidation_metadata']['fields'] if complete_preferred else None
            def fetch(url):
                row=fx.fixture(url)
                if '/depth/' in url:
                    row.update(success=True,code=0);row['data']['version']=1
                    if complete_preferred and '/depth/SOL_USDT' in url:row['data']['asks'][0][0]=100.0
                    if pb_source and '/depth/SOL_USDT' in url:
                        from test_native_jit_pb_bridge import seed_payload
                        row=seed_payload('SOL_USDT',99.99,100.,.01,now)
                if complete_preferred and urlsplit(url).path.endswith('/detail'):
                    row['data']=[{**venue,'priceUnit':.01} if x['symbol']=='SOL_USDT' else x for x in row['data']]
                if complete_preferred and urlsplit(url).path.endswith('/ticker'):
                    for x in row['data']:
                        if x['symbol']=='SOL_USDT':x.update(ask1=100.,bid1=99.99,lastPrice=100.,fairPrice=100.)
                captured[url]=deepcopy(row)
                return row
            base_a=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            frozen=native.FrozenFixtureTransport(captured)
            base_b=sc.run_scan(fetcher=frozen,now_ms=now,memory={},apply_locks=False,primary_profit=True,jit_depth_trial=True)
            base_b['health'].pop('jit_depth_trial')
            self.assertEqual(len([u for u in frozen.calls if '/depth/' in u]),7)
            for state in (base_a,base_b):
                state['health']['timings']={}
                row=next(r for r in state['instruments'] if r['symbol']==raw_symbol)
                row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
                series=_series(now,100.)
                for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),('Min1','Min5','Min15','Min60'),series):
                    rows=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                    row[key]=rows;row.setdefault('_potential_series',{})[tf]=rows
                raw=helper.candidate(raw_symbol,side=1,order='MARKET')
                raw.update(setup='SMC_ORDER_BLOCK' if complete_preferred else 'SUPERTREND_M15_M1_PULLBACK',family='BREAKOUT_RETEST' if complete_preferred else 'TREND_PULLBACK',regime='TRANSITION' if complete_preferred else 'TREND',
                           signal_id='FIXTURE_READY_MARKET',signal_event_key=signal_event_key(raw_symbol,1,now-1000),
                           signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                           entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,
                           target_kind='V1684_CONFIRMED_ZONE' if complete_preferred else 'DETECTOR',spread_cost_rate=.0004,rank_score=90.,score=90.,bid=99.99,ask=100.,price=100.)
                if complete_preferred:
                    self.assertIsNotNone(row.get('liquidation_metadata'))
                    self.assertIsNotNone(row.get('liquidation_mark'))
                    self.assertEqual(row['liquidation_mark']['ask'],100.)
                variant,why=p.dna.market_variant_reason(raw,series,now)
                self.assertIsNotNone(variant,why);self.assertEqual(why,'OK')
                data=state['_v164_inputs'][raw_symbol];data['_alpha_candidates']=list(data.get('_alpha_candidates',[]))+[raw]
                bases.append(state)
            self.assertEqual(bases[0],bases[1])
            for arm,state in enumerate(bases):
                x=deepcopy(state);book=deepcopy(helper.book);trace={};audits=[];dna_rows=[];funded=[];cats=[];liqs=[];evidence=[];checkpoint=None
                def identity(pool):
                    return [tuple(c.get(k) for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type','v167_route','model_schema')) for c in pool]
                def observe_gate(name,fn):
                    def call(pool,*args,**kwargs):
                        before=identity(pool);out=fn(pool,*args,**kwargs)
                        trace[name]=(before,identity(out[0]))
                        return out
                    return call
                real_admit=p.admit_ranked;real_dna=p.dna.admission;real_size=p.size
                real_cat=p._cat_a_admit_check;real_liq=p.liquidation.verify;real_cache=p.dna.EvidenceCache;real_audit=p.CycleAudit
                def observe_admit(scanner,b,eligible,*args,**kwargs):
                    trace['final_ranked']=identity(p.ranked_candidates(eligible))
                    chosen=real_admit(scanner,b,eligible,*args,**kwargs);trace['selected']=identity(chosen);return chosen
                def observe_dna(c,*args,**kwargs):
                    out=real_dna(c,*args,**kwargs)
                    if c.get('signal_id')=='FIXTURE_READY_MARKET':dna_rows.append((identity([c])[0],out.get('status'),out.get('eligible')))
                    return out
                def observe_size(c,*args,**kwargs):
                    z=real_size(c,*args,**kwargs)
                    if kwargs.get('primary_final') and c.get('signal_id')=='FIXTURE_READY_MARKET':
                        funded.append((identity([c])[0],None if z is None else tuple(z.get(k) for k in ('contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage')),c.get('alpha_execution_reason')))
                    return z
                def observe_cat(b,c,*args,**kwargs):
                    result=real_cat(b,c,*args,**kwargs)
                    if c.get('signal_id')=='FIXTURE_READY_MARKET':cats.append((identity([c])[0],result[0],(result[1] or {}).get('primary_reason')))
                    return result
                def observe_liq(c,*args,**kwargs):
                    result=real_liq(c,*args,**kwargs)
                    if c.get('signal_id')=='FIXTURE_READY_MARKET':liqs.append((identity([c])[0],result[0],(result[1] or {}).get('status')))
                    return result
                def observe_cache(rows,asof):
                    evidence.append(deepcopy((rows,asof)));return real_cache(rows,asof)
                def observe_audit(*args,**kwargs):
                    obj=real_audit(*args,**kwargs);audits.append(obj);return obj
                with patch.object(p.gate,'filter_pool',side_effect=observe_gate('V176',p.gate.filter_pool)), patch.object(p.v175,'filter_pool',side_effect=observe_gate('BTC',p.v175.filter_pool)), patch.object(p.alt_trend_pilot,'filter_pool',side_effect=observe_gate('ALT_PILOT',p.alt_trend_pilot.filter_pool)), patch.object(p,'weak_route_paper_pool',side_effect=observe_gate('WEAK',p.weak_route_paper_pool)), patch.object(p,'admit_ranked',side_effect=observe_admit), patch.object(p.dna,'admission',side_effect=observe_dna), patch.object(p,'size',side_effect=observe_size), patch.object(p,'_cat_a_admit_check',side_effect=observe_cat), patch.object(p.liquidation,'verify',side_effect=observe_liq), patch.object(p.dna,'EvidenceCache',side_effect=observe_cache),patch.object(p,'CycleAudit',side_effect=observe_audit):
                    inputs=x.pop('_v164_inputs');flow=x.pop('_v164_flow')
                    if complete_preferred and arm==1:
                        before=deepcopy((book,x,inputs,flow))
                        tape={sym:native._native_tape_fields(snap) for sym,snap in flow.items()}
                        receipts={sym:{'url':native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10',
                            'payload':captured[native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'],
                            'receive_ms':snap['depth_received_ts'],'decision_ms':now+100} for sym,snap in flow.items()}
                        # Same actual native parser, mismatched imbalance and malformed receipt fail closed.
                        sym='SOL_USDT';bad_flow={**flow[sym],'depth_qty_imbalance':.987654}
                        self.assertFalse(native._native_depth_flow_receipt_matches(receipts[sym],bad_flow,sym,now+100))
                        self.assertFalse(native._native_depth_flow_receipt_matches({'url':receipts[sym]['url']},flow[sym],sym,now+100))
                        with native.open_primary_fixture(sc,book,x,inputs,fixture_transport=frozen,allow_new=True,t0_deals=tape) as continuation:
                            checkpoint=continuation.checkpoint()
                            self.assertEqual(checkpoint['stage'],'NATIVE_PRE_FLOW_FIXED_FIXTURE')
                            self.assertIsNone(checkpoint['final_eligible'])
                            self.assertEqual(checkpoint['priority_symbols'],['SOL_USDT'])
                            self.assertEqual(len(checkpoint['eligible']),1)
                            # Same existing native preflow candidate, exact original flow,
                            # distinct fixture wall clock. No new candidate/forced gate.
                            before_preview=deepcopy(continuation._preflow)
                            # Isolate the t1 observer receipts from the t0 parity trace.
                            before_dna=len(dna_rows);before_evidence=len(evidence)
                            with patch('time.time_ns',return_value=(now+100)*1000000):
                                if pb_source:
                                    from test_native_jit_pb_bridge import source_pair
                                    raw_seed=receipts[sym]
                                    raw_seed.update(redirected=False,attempts=1,http_status=200,queue_ms=now-2,wire_ms=now-1)
                                    candidate=continuation._preflow[1][0]
                                    pb=source_pair(candidate,raw_seed,now+100)
                                    preview=continuation.evaluate_priority_batch_v2(flow,now+100,depth_receipts=receipts,pb_sources={sym:pb})
                                    self.assertEqual(preview['pb_engine_priority_count'],1)
                                    self.assertEqual(preview['actual_market_source'],'NOT_EVALUATED_LIVE_PB')
                                    self.assertIsNone(continuation._prepared_t1)
                                else:
                                    preview=continuation.evaluate_priority_batch_v2(flow,now+100,depth_receipts=receipts)
                                self.assertEqual(preview['status'],'HOLD_T1_NATIVE_FILTERS_ONLY')
                                self.assertEqual(preview['stage_counts']['preflow'],1)
                                self.assertEqual(preview['stage_counts']['after_V171'],1)
                                self.assertEqual(preview['native_depth_parse_bound_count'],7)
                                self.assertEqual(preview['frozen_tape_bound_count'],7)
                                self.assertEqual(preview['V171_recheck'],[{'status':'V1711_ASSET_DNA_PAPER','eligible':True,'same_t0_status':True,'same_t0_rank':True,'same_t0_evidence':True,'same_t0_native_metadata':True}])
                                self.assertIsNone(preview['native_admission'])
                                self.assertIsNone(preview['native_final_eligible'])
                                self.assertIn('actual_funding_boundary',preview['unverified'])
                                with self.assertRaises(ValueError):continuation.preview_t1(flow,now+100)
                            self.assertEqual(len(dna_rows),before_dna+1)
                            self.assertEqual(len(evidence),before_evidence+1)
                            del dna_rows[before_dna:];del evidence[before_evidence:]
                            self.assertEqual(continuation._preflow,before_preview)
                            print('NATIVE_T1_POSTFLOW_PREVIEW',preview)
                            staged_book,out,staged_state=continuation.resume(flow)
                            with self.assertRaises(ValueError):continuation.resume(flow)
                        self.assertEqual((book,x,inputs,flow),before)
                        book,x=staged_book,staged_state
                    elif complete_preferred:
                        import alfa_jit_live_adapter as live
                        with live.ordinary_A_fixture_observer(flow,now,frozen) as observed:
                            out=p.update(sc,book,x,inputs,allow_new=True,flow=flow)
                        self.assertEqual(set(observed.records),{'preflow','ranked','selected'})
                        self.assertEqual(observed.records['preflow']['count'],1)
                        self.assertEqual(observed.records['ranked']['count'],0)
                        self.assertEqual(observed.records['selected']['would_admit_count'],0)
                    else:out=p.update(sc,book,x,inputs,allow_new=True,flow=flow)
                self.assertEqual(out['mode'],'PAPER_SEPARATE_ACCOUNT')
                if checkpoint is not None:
                    self.assertEqual([tuple(v) for v in checkpoint['eligible']],trace['V176'][0])
                    print('NATIVE_RESUMABLE_CHECKPOINT',{'stage':checkpoint['stage'],'preflow':len(checkpoint['eligible']),'priority':checkpoint['priority_symbols'],'final_eligible':checkpoint['final_eligible']})
                self.assertTrue(dna_rows,'named actual native V171 decision required')
                self.assertTrue(evidence and any(h.get('signal_event_key')==witness['signal_event_key'] for rows,asof in evidence for h in rows))
                target_rows=[(identity([c])[0],o.get('reason'),o.get('final_admission_status'),o.get('final_admission_reason')) for a in audits for _,c,o in a.targets if c.get('signal_id')=='FIXTURE_READY_MARKET']
                self.assertTrue(target_rows,'actual native target receipt required')
                results.append((sc._json_bytes(book),sc._json_bytes(out),sc._json_bytes(x),trace,dna_rows,funded,cats,liqs,evidence,target_rows))
            self.assertEqual(results[0],results[1])
            _,_,_,trace,dna_rows,funded,cats,liqs,_,target_rows=results[0]
            print('JIT_PREFERRED_NATIVE_FIXTURE_PAIR' if complete_preferred else 'JIT_SEEDED_NATIVE_FIXTURE_PAIR',{'stages':{name:len(val) if name in ('final_ranked','selected') else [len(z) for z in val] for name,val in trace.items()},
                  'dna':[(row[1],row[2]) for row in dna_rows],'targets':[(row[1],row[2],row[3]) for row in target_rows],
                  'final_funded':len(funded),'final_category_a':len(cats),'liquidation_trials':len(liqs),
                  'status':'FIXTURE_FINAL_RANK_ONLY_NOT_LIVE' if trace.get('final_ranked') else 'NO_FINAL_ELIGIBLE_NOT_EVALUATED'})
            if complete_preferred:
                # Same observed native candidate, t1 actual no-admit suffix.
                xb=deepcopy(bases[1]);ib=xb.pop('_v164_inputs');fb=xb.pop('_v164_flow')
                bb=deepcopy(helper.book);tape={sym:native._native_tape_fields(snap) for sym,snap in fb.items()}
                receipts={sym:{'url':native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10',
                    'payload':captured[native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'],
                    'receive_ms':snap['depth_received_ts'],'decision_ms':now+100} for sym,snap in fb.items()}
                with native.open_primary_fixture(sc,bb,xb,ib,fixture_transport=frozen,allow_new=True,t0_deals=tape) as continuation:
                    with patch('time.time',return_value=(now+100)/1000),patch('time.time_ns',return_value=(now+100)*1000000):
                        pre=continuation.evaluate_priority_batch_v2(fb,now+100,depth_receipts=receipts)
                        self.assertEqual(pre['stage_counts']['after_V171'],1)
                        self.assertEqual(pre['native_postflow_ranked_count'],0)
                        packet=continuation._prepared_t1
                        self.assertIsNotNone(packet)
                        packet.report['native_admission']='SPOOF'
                        with self.assertRaisesRegex(ValueError,'Prepared native t1 output'):
                            continuation.resume_prepared_t1(fb,now+100)
                        packet.report['native_admission']=None
                        actual_book,actual_summary,actual_state=continuation.resume_prepared_t1(fb,now+100)
                self.assertEqual(actual_book['last_run_ts'],now+100)
                self.assertEqual(actual_state['updated_ts'],now+100)
                self.assertEqual(actual_book.get('admissions',0),bb.get('admissions',0))
                self.assertIsNone(actual_summary['detached_t1_prepared_no_admit']['native_gate_receipt']['native_admission'])
                print('NATIVE_PREPARED_T1_ACTUAL_CANDIDATE',{'V171':pre['stage_counts']['after_V171'],
                    'final_rank':pre['native_postflow_ranked_count'],'native_admission':None,'status':'ACTUAL_NATIVE_NO_ADMIT_SUFFIX'})


    def test_checkpoint_v2_display_projection_exact_actual_counter_values(self):
        import alfa_jit_live_adapter as live
        import mexc_paper_session_reset as session
        started=NOW-86400000;updated=NOW
        financial={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':started,
            'starting_balance_usdt':100.,'prior_history_preserved':True}
        summary={'cycles':1113,'admissions':4,'started_ts':started,'financial_session':financial,'initial_deposit':100.}
        book={'cycles':3681,'admissions':79,'_v167_slots':[],'last_summary':deepcopy(summary),
            session.KEY:{'id':financial['id'],'started_ts':started,'prior_cycles':2568,'prior_admissions':75,
                'baseline':{'trades':0,'wins':0,'net_usd':0.,'gross_profit':0.,'gross_loss':0.},
                'asset_baseline':{},'origin_baseline':{}}}
        before=deepcopy((book,summary))
        self.assertTrue(live._native_v2_session_counter_projection(book,summary,updated))
        self.assertEqual((book,summary),before)
        for target,key,value in [('public','cycles',3681),('public','admissions',79),('last','cycles',1112),
                ('session','prior_cycles',2567),('session','prior_admissions',True),('session','id','OTHER')]:
            b,s=deepcopy((book,summary)); obj=s if target=='public' else b['last_summary'] if target=='last' else b[session.KEY]
            obj[key]=value
            self.assertFalse(live._native_v2_session_counter_projection(b,s,updated))
        names=('CONTROL','RETEST_SWING','ALPHA_CROSS_PRIOR','REGIME_ADAPTIVE','REGIME_FLOW',
            'ST_M15_CONTROL','ST_M15_ADAPTIVE','ST_M15_HYBRID','V168_PROFIT_5_7')
        accounts={k:{'cycles':1113 if k==names[-1] else 3681,'asof_ts':updated,'mode':'PAPER_SEPARATE_ACCOUNT'} for k in names}
        books={k:{'last_run_ts':updated,'cycles':3681,'last_summary':deepcopy(v)} for k,v in accounts.items()}
        pm={'parallel_v164':{'books':books}};ps={'parallel_v164':{'accounts':accounts}}
        self.assertTrue(live._native_parallel_checkpoint_matches(pm,ps,updated))
        bad=deepcopy(ps);bad['parallel_v164']['accounts']['ST_M15_CONTROL']['cycles']+=1
        self.assertFalse(live._native_parallel_checkpoint_matches(pm,bad,updated))
        print('NATIVE_V2_COUNTER_MAPPING',{'lifetime':[3681,79],'baseline':[2568,75],
            'projected':[1113,4],'negative_rejected':6,'book_unchanged':True})

    def test_native_sequential_financial_mechanics_only(self):
        import test_alfa_runtime as fx
        import mexc_profit_v168 as p
        import mexc_microstructure_v164 as micro
        import alfa_primary_liquidation as liq
        import alfa_primary_alt_horizon as h
        nominal=NOW;actual=NOW+500
        helper=fx.TwoRiskSlotsTests();helper.NOW=nominal;helper.p=p
        book={'_v168_asof':nominal,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS]}
        helper.book=book
        # Reuse the exact existing native risk test geometry/route/size
        # candidates. The following quote/clocks/receipts are explicitly
        # synthetic unit mechanics, not actual V171 or market evidence.
        candidates=[helper.floor_candidate('LINK_USDT',score=10),
                    helper.floor_candidate('LINK_USDT',score=9),
                    helper.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8)]
        second=candidates[2];second['contract_spec']['maxLeverage']=10
        fields=second['liquidation_metadata']['fields']
        fields['maxLeverage']=10;fields['riskLimitCustom'][0]['maxLeverage']=10
        for c in candidates:
            sym=c['symbol']
            c.update(bid=99.99,ask=100.,quote_ts=nominal,signal_known_ts=nominal-1000,
                signal_event_key=sym+':'+str(c['side'])+':MECHANICS:1',funding_rate=0.,model_schema=p.schema_for(c['v167_route'],'BASE'),
                liquidation_mark=liq.capture_mark({'symbol':sym,'timestamp':nominal,'bid1':99.99,
                    'ask1':100.,'fairPrice':100.},nominal))
            c['primary_target_frozen']=[c.get(k) for k in h.FIELDS]
        depths={};funds={}
        for sym in ('LINK_USDT','SOL_USDT'):
            durl=native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'
            furl=native.ORIGIN+'/api/v1/contract/funding_rate/'+sym
            depths[sym]={'url':durl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+110,'wire_ms':nominal+120,'receive_ms':nominal+200,'decision_ms':actual,
                'payload':{'success':True,'code':0,'data':{'symbol':sym,'timestamp':nominal+150,
                    'version':1,'bids':[[99.99,10000,80]],'asks':[[100.,10000,80]]}}}
            funds[sym]={'url':furl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+10,'wire_ms':nominal+20,'receive_ms':nominal+100,
                'payload':{'success':True,'code':0,'data':{'symbol':sym,'fundingRate':0.,
                    'fairPrice':100.,'collectCycle':8,'nextSettleTime':nominal+4*3600000,'timestamp':nominal+50}}}
        def trial(ds,fs):
            transport=native.FrozenFixtureTransport({v['url']:v['payload'] for v in list(ds.values())+list(fs.values())})
            flow={sym:micro.parse_depth(r['payload'],r['receive_ms']) for sym,r in ds.items()}
            before=deepcopy((book,candidates,ds,fs,flow))
            try:
                return native.run_t1_native_financial_mechanics_fixture(book,candidates,flow,ds,fs,actual,fixture_transport=transport)
            finally:
                self.assertEqual((book,candidates,ds,fs,flow),before)
                self.assertEqual(transport.calls,[])
        with patch.dict(os.environ,{'BZU_SIDE_HEAT':'true','BZU_SIDE_HEAT_STEPS':'1,0.5'}), \
            patch('time.time_ns',return_value=actual*1000000),patch('time.time',return_value=actual/1000):
            for c in candidates:c['sizing']=p.size(c,book)
            out=trial(depths,funds)
            self.assertEqual(out['status'],'SYNTHETIC_FINANCIAL_MECHANICS_ONLY')
            self.assertEqual([c['symbol'] for c in out['selected']],['LINK_USDT','SOL_USDT'])
            self.assertIsNone(out['native_admission'])
            self.assertEqual(out['actual_market_eligibility'],'NOT_EVALUATED')
            self.assertEqual(len(out['receipts']),2)
            first,second=out['receipts']
            self.assertEqual(first['reservations_before'],(0,0,0))
            self.assertEqual(second['reservations_before'],first['reservations_after'])
            self.assertGreater(second['reservations_before'][0],0)
            self.assertGreater(second['reservations_before'][2],0)
            self.assertEqual((first['slots_before']['free_slots'],second['slots_before']['free_slots'],second['slots_after']['free_slots']),(2,1,0))
            for r in out['receipts']:
                self.assertTrue(r['would_reserve'])
                self.assertEqual(r['boundary']['status'],'DETACHED_NATIVE_WOULD_CREATE')
                self.assertEqual(r['boundary']['placement_clock_ms'],actual)
                self.assertEqual(r['native_final_depth_receipt']['status'],'PASS')
                self.assertEqual(r['native_final_depth_receipt']['checked_ms'],actual)
                self.assertEqual(r['boundary']['native_primary_depth_gate']['checked_ms'],actual)
                self.assertEqual(r['native_final_depth_receipt']['age_ms'],350)
            self.assertEqual(out['book'][p.slot('SOL_USDT')+'_active']['phase'],'PENDING_LIMIT')
            self.assertLessEqual(p.reservations(out['book'],actual)[0],15.)
            self.assertLessEqual(p.reservations(out['book'],actual)[2],100.)
            bad=deepcopy(depths);bad['LINK_USDT']['payload']['data']['timestamp']=nominal-2200
            with self.assertRaises(native._NativePrimaryDepthBatchHold) as stale:trial(bad,funds)
            self.assertEqual(stale.exception.receipt['reason'],'ALFA_PRIMARY_DEPTH_STALE_2000')
            bad=deepcopy(funds);bad['LINK_USDT']['payload']['data']['fundingRate']=.0001
            with self.assertRaises(ValueError):trial(depths,bad)
            bad=deepcopy(depths);bad['LINK_USDT']['http_status']=429
            with self.assertRaises(ValueError):trial(bad,funds)
            print('SYNTHETIC_NATIVE_SEQUENTIAL_FINANCIAL_MECHANICS',{'would_reserve':len(out['selected']),
                'first_reserved':first['reservations_after'],'second_before':second['reservations_before'],
                'second_reserved':second['reservations_after'],'free_slots':[2,1,0],
                'negative_stale_funding_429':3,'actual_market_eligibility':'NOT_EVALUATED','real_orders':0})

    def test_current_funding_source_requires_exact_interval_rate_mark_and_clock(self):
        import alfa_primary_liquidation as liq
        nominal=NOW+60000;actual=nominal+500;sym='SOL_USDT'
        c={'symbol':sym,'bid':99.99,'ask':100.,'funding_rate':.0001,
            'liquidation_mark':liq.capture_mark({'symbol':sym,'timestamp':nominal,
                 'bid1':99.99,'ask1':100.,'fairPrice':100.},nominal)}
        receipt={'url':native.ORIGIN+'/api/v1/contract/funding_rate/'+sym,'redirected':False,
            'attempts':1,'http_status':200,'queue_ms':nominal+10,'wire_ms':nominal+20,
            'receive_ms':nominal+100,'payload':{'success':True,'code':0,'data':{
                'symbol':sym,'fundingRate':.0001,'fairPrice':100.,'collectCycle':8,
                'nextSettleTime':NOW+8*3600000,'timestamp':nominal+50}}}
        depth={'wire_ms':nominal+250}
        out=native._native_funding_witness(c,receipt,depth,nominal,actual)
        self.assertEqual(out['status'],'FUNDING_SOURCE_PARITY_ONLY')
        self.assertEqual(out['collect_cycle_hours'],8)
        for field,value,status in (
            ('nextSettleTime',actual+100,'FUNDING_SETTLEMENT_BOUNDARY_HOLD'),
            ('fundingRate',.0002,'FUNDING_OR_MARK_REBUILD_REQUIRED'),
            ('fairPrice',101.,'FUNDING_OR_MARK_REBUILD_REQUIRED'),
            ('timestamp',actual+100,'FUNDING_SOURCE_UNKNOWN'),
            ('collectCycle',None,'FUNDING_SOURCE_UNKNOWN')):
            bad=deepcopy(receipt);bad['payload']['data'][field]=value
            self.assertEqual(native._native_funding_witness(c,bad,depth,nominal,actual)['status'],status)
        self.assertEqual(native._native_funding_witness(c,receipt,{'wire_ms':nominal+50},nominal,actual)['status'],'FUNDING_SOURCE_UNKNOWN')
        self.assertEqual(native._native_funding_witness(c,{},depth,nominal,actual)['status'],'FUNDING_SOURCE_UNKNOWN')

    def test_t1_ALT_sibling_keeps_t0_proof_and_audit(self):
        import test_alfa_primary_alt_horizon as existing
        import alfa_primary_alt_horizon as h
        c,m,hr,nominal=existing.PricePath().fixture()
        actual=nominal+100
        b={'_v168_asof':nominal}
        with h.cycle(nominal,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            h.issue(c,m,hr,nominal,c[h.SOURCE])
            self.assertTrue(h.live_verified(c))
            original=deepcopy(c)
            # Two distinct frozen candidate identities on the SAME existing
            # causal price-path fixture, not two market events or new data.
            c2=deepcopy(c);c2.update(signal_id='second-fixture',signal_event_key='second-event')
            c2['primary_target_frozen']=[c2[k] for k in h.FIELDS]
            h.issue(c2,m,hr,nominal,c2[h.SOURCE]);self.assertTrue(h.live_verified(c2))
            with patch('time.time_ns',return_value=actual*1000000):
                with native._open_t1_target_siblings([c,c2],nominal,actual) as two:
                    self.assertEqual(len(two),2)
                    self.assertTrue(all(h.live_verified(v) for v in two))
                    self.assertNotEqual(two[0][h.DIGEST],two[1][h.DIGEST])
                    self.assertEqual([v[h.PROOF]['source'] for v in two],[c[h.PROOF]['source'],c2[h.PROOF]['source']])
                self.assertTrue(h.live_verified(c));self.assertTrue(h.live_verified(c2))
                with self.assertRaises(ValueError):
                    with native._open_t1_target_siblings([c,{**c2,'tp':102.01}],nominal,actual):pass
                with native.open_t1_size_fixture(b,c,actual,fixture_transport=native.FrozenFixtureTransport({})) as (c1,b1,r):
                    self.assertTrue(h.live_verified(c1))
                    self.assertEqual(c1[h.PROOF]['asof_ms'],actual)
                    self.assertEqual(c1[h.PROOF]['source'],original[h.PROOF]['source'])
                    self.assertEqual(c1[h.PROOF]['frozen'],original[h.PROOF]['frozen'])
                    self.assertNotEqual(c1[h.DIGEST],original[h.DIGEST])
                    self.assertEqual(b1['_v168_asof'],nominal)
                    self.assertIsNone(r['native_admission'])
                    self.assertFalse(r['t1_sizing_clock_known']) # no executable quote in proof fixture
            self.assertEqual(c,original)
            self.assertTrue(h.live_verified(c))
        self.assertEqual(b,{'_v168_asof':nominal})

    def test_native_predepth_export_exact_common_frame_no_depth_or_mutation(self):
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as p
        from collections import Counter
        now=fx.DepthLastScheduleTests.NOW
        helper=fx.TwoRiskSlotsTests();helper.p=p;helper.NOW=now-60000
        helper.book={'_v168_asof':helper.NOW,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS],
                     'last_run_ts':helper.NOW}
        c=helper.candidate('SOL_USDT',order='LIMIT')
        c.update(entry=98.,stop=96.,tp=103.8,risk=2.,rr=2.9,spread_cost_rate=0.,price=100.)
        helper.native_target(c);helper.put(c,'PENDING_LIMIT')
        prior={par.KEY:{'books':{p.PROFILE:helper.book}}}
        snapshot=deepcopy(prior);captured={};calls=[]
        symbols,planned=sc.native_common_request_plan(prior,now)
        self.assertEqual(set(symbols),set(p.universe.ACTIVE_SYMBOLS))
        def fetch(url):
            calls.append(url);row=fx.fixture(url)
            if '/depth/' in url:row.update(success=True,code=0);row['data']['version']=1
            captured[url]=deepcopy(row)
            return row
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            fx.a._paper_environment();os.environ.pop('GITHUB_RUN_ID',None);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            baseline=sc.run_scan(fetcher=fetch,now_ms=now,memory=prior,apply_locks=False,primary_profit=True)
            common=native.FrozenFixtureTransport({k:v for k,v in captured.items() if '/depth/' not in k})
            frame=sc.run_scan(fetcher=common,now_ms=now,memory=prior,apply_locks=False,primary_profit=True,jit_predepth_export=True)
        self.assertEqual(prior,snapshot)
        self.assertEqual(Counter(common.calls),Counter(u for u in calls if '/depth/' not in u))
        optional={sc.MEXC_BASE+'/api/v1/contract/detail/country'}
        self.assertEqual(set(common.calls)-optional,set(planned)-optional)
        self.assertFalse(any('/depth/' in u for u in common.calls))
        f=frame.checkout();self.assertEqual(f['prior_ledger'],snapshot)
        self.assertEqual(f['source_clocks']['nominal_decision_ms'],None)
        self.assertEqual(f['source_clocks']['quote_received_ms'],now)
        self.assertEqual(set(f['depth_roster']),set(p.universe.ACTIVE_SYMBOLS))
        self.assertTrue(f['closed_bar_sources']['BTC_USDT']['Min15'])
        self.assertTrue(f['tickers']['SOL_USDT'])
        # Native common frame exact, excluding only the final decision clock,
        # timing metrics and the Depth fields not yet acquired.
        seed=f['native_state_seed']
        self.assertNotIn('updated_ts',seed);self.assertNotIn('updated_kyiv',seed)
        baseline.pop('updated_ts');baseline.pop('updated_kyiv')
        for row in baseline['_v164_flow'].values():
            for k in list(row):
                if k.startswith('depth_') or k in ('best_bid','best_ask'):row.pop(k)
        baseline['health']['timings']={};seed['health']['timings']={}
        self.assertEqual(seed,baseline)
        f['prior_ledger'].clear()
        self.assertEqual(frame.checkout()['prior_ledger'],snapshot)
        with self.assertRaises(AttributeError):frame.sha256='bad'
        readiness=native.inspect_predepth(frame)
        self.assertEqual(readiness['status'],'HOLD_NATIVE_PREFLOW_CONTINUATION')
        self.assertEqual(readiness['active_slots'],1)
        self.assertEqual(readiness['priority_symbols'],[])
        self.assertIn('ACTIVE_OR_RESEARCH_LIFECYCLE_MUST_ADVANCE_ONCE',readiness['blockers'])
        self.assertIsNone(readiness['final_eligible'])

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
                sc.run_scan(fetcher=unsafe,now_ms=NOW,memory={},apply_locks=False,primary_profit=True,jit_predepth_export=True)
            with self.assertRaises(ValueError):
                sc.run_scan(fetcher=unsafe,memory={},apply_locks=False,primary_profit=True,jit_predepth_export=True,_jit_live_common=object())
            with self.assertRaises(ValueError):
                sc.run_scan(fetcher=native.FrozenFixtureTransport({}),now_ms=NOW+1,memory={},apply_locks=False,primary_profit=True,jit_depth_trial=True)
        self.assertEqual(calls,[])
        import alfa_jit_live_adapter as live
        self.assertFalse(live.FULL_NATIVE_PAIR_READY)
        self.assertFalse(live._live_arm_allowed(object(),NOW))
        with self.assertRaisesRegex(live.Hold,'UNSEALED_POLICY'):
            with live.sealed_entrypoint(object()):pass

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
