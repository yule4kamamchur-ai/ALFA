"""Exact combined native proof + JIT integration; generated inputs only."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import alfa_primary_alt_horizon as h
import alfa_jit_depth_refresh as jit
import alfa_primary_liquidation as liq
import alfa_primary_depth_gate as dg
import alfa_runtime as runtime
import alfa_market_diagnostics as md
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import test_alfa_runtime as stock
import test_alfa_primary_alt_horizon as horizon_fixtures
import test_atlas_jit_depth_off as jit_fixtures


class Combined(unittest.TestCase):
    def fixture(self,source,side,order,step=h.H4):
        if source=='zone':
            raw,series,zones,_,now,tp=horizon_fixtures.OpposingZoneNativeProof().formation('ORDER_BLOCK',side,step,order)
        else:
            raw,series,now=horizon_fixtures.H4SwingPricePath().fixture(side,order);zones=[];tp=100.+2.*side
        fx=stock.TwoRiskSlotsTests(methodName='runTest');fx.NOW=now;fx.setUp()
        self.addCleanup(fx.doCleanups)
        c={**fx.candidate(raw['symbol'],side,order),**raw,'spread_cost_rate':0.,'funding_rate':0.}
        c['contract_spec'].update(contractSize=.1,maxLeverage=10,maxVol=100000)
        fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        c.update(trigger_tf='M5',alpha_limit_strict=True,limit_ttl_min=15,quote_valid=True,
                 quote_ts=now-10,price=c['entry'])
        tick=c['tick'];entry=c['entry']
        b,a=(entry-tick,entry) if side==1 else (entry,entry+tick)
        if order=='LIMIT':b+=side*2*tick;a+=side*2*tick
        b,a=(round(b,8),round(a,8))
        c.update(bid=b,ask=a,price=(a if side==1 else b),
            liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=now-10,bid1=b,ask1=a,fairPrice=(b+a)/2),now-10))
        c['v178_context']={'alt_trend_v1':{'h1_side':side,'m15_side':side}}
        return fx,c,series,zones,now,tp

    def test_native_zone_and_h4_final_chain_and_history(self):
        import mexc_potential_v1684 as potential
        from test_atlas_jit_depth_off import NativeUpdateTests
        for source,step in [('zone',h.M15),('zone',h.H1),('zone',h.H4),('swing',h.H4)]:
            for side in (1,-1):
                for order in ('MARKET','LIMIT'):
                    with self.subTest(source=source,step=step,side=side,order=order):
                        fx,c,series,zones,now,tp=self.fixture(source,side,order,step)
                        calls=[]
                        def fetch(url,*,timeout):
                            calls.append((url,timeout))
                            return {"data":{"timestamp":now+50,
                                "asks":[[round(c["ask"]+i*c["tick"],8),10,5] for i in range(10)],
                                "bids":[[round(c["bid"]-i*c["tick"],8),10,5] for i in range(10)]}}
                        old=NativeUpdateTests.old(now,c['bid'],c['ask'])
                        book=deepcopy(fx.book)
                        flags={'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false','BZU_QUIET_HOURS_ENABLED':'false','ALFA_PRIMARY_H4_BASE_PROOF':'true'}
                        with patch.dict(os.environ,flags),h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True,opposing_zone=source=='zone'):
                            alt=next(x for x in p.potential_targets(c,series,now,zones) if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
                            self.assertTrue(h.live_verified(alt),h.diagnostic_status(alt,now))
                            # Native candidate source and final gates; no sizing bypass.
                            alt['model_schema']=p.potential_schema(alt['v167_route'],'BASE')
                            prior_hash=alt[h.DIGEST];prior_proof=deepcopy(alt[h.PROOF])
                            preview=p.size(alt,book)
                            self.assertTrue(p._primary_funded_preview_money_ok(alt,preview),alt.get('alpha_execution_reason'))
                            stamps=iter([now+100,now+200,now+250])
                            cycle=jit.Cycle(fetch,now,clock=lambda:next(stamps))
                            cycle.preview_pass(alt)
                            with patch.object(sc.time,'time_ns',return_value=(now+300)*1000000):
                                selected=p.admit_ranked(sc,book,[alt],now,{alt['symbol']:{'entry_routes':{}}},{},None,{},
                                    primary_depth_required=True,primary_depth_snapshots={alt['symbol']:old},primary_depth_refresh=cycle)
                            self.assertEqual(len(calls),1,cycle.report())
                            self.assertEqual(selected,[alt],cycle.report())
                            active=book[p.slot(alt['symbol'])+'_active']
                            self.assertEqual(active['placed_ts'],now+250)
                            w=active['primary_depth_admission']
                            self.assertEqual(w['alt_t0_sha256'],prior_hash)
                            self.assertEqual(w['alt_t1_sha256'],active[h.DIGEST])
                            self.assertNotEqual(prior_hash,active[h.DIGEST])
                            self.assertEqual(alt[h.PROOF],prior_proof);self.assertTrue(h.live_verified(alt))
                            self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                            self.assertEqual(md._native_creation_time(alt,active,now),now+250)
                            self.assertEqual(active['sizing']['primary_leverage_witness']['verified_ts'],now+250)
                            if order=='LIMIT':self.assertEqual(active['expires_ts'],now+250+900000)
                        # Retained history remains valid after switch OFF.
                        self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                        for field,wrong in [('alt_t0_sha256','0'*64),('alt_t1_sha256','0'*64),('source_ts',now-1),('age_ms',2001),('source_kind','REST_SYSTEM')]:
                            bad=deepcopy(active);bad['primary_depth_admission'][field]=wrong
                            self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']),field)
                        bad=deepcopy(active);bad.pop('primary_depth_admission')
                        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
                        bad=deepcopy(active);bad['primary_depth_admission']['checked_ms']+=1;bad['primary_depth_admission']['age_ms']+=1
                        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
                        bad=deepcopy(active);bad['primary_depth_admission']['alt_snapshot'][3]-=c['tick']
                        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))

    def test_refreshed_tape_binds_native_alt_t0_t1_and_retained_receipt(self):
        from test_atlas_jit_depth_off import NativeUpdateTests
        for source,step in [('zone',h.H4),('swing',h.H4)]:
            for side in (-1,1):
                for order in ('MARKET','LIMIT'):
                    with self.subTest(source=source,side=side,order=order):
                        fx,c,series,zones,now,tp=self.fixture(source,side,order,step)
                        calls=[]
                        def fetch(url,*,timeout):
                            calls.append(url)
                            if '/deals/' in url:
                                return {'data':[dict(t=now+150,T=1 if side==1 else 2,M=2,p=c['entry'],v=1.)]}
                            return {"data":{"timestamp":now+250,
                                "asks":[[round(c["ask"]+i*c["tick"],8),10,5] for i in range(10)],
                                "bids":[[round(c["bid"]-i*c["tick"],8),10,5] for i in range(10)]}}
                        old=NativeUpdateTests.old(now,c['bid'],c['ask'])
                        for k in list(old):
                            if k.startswith('trade_'):old.pop(k)
                        book=deepcopy(fx.book)
                        flags={'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled',
                               'ALFA_CAT_A_RELATIVE_OPPOSED':'false','BZU_QUIET_HOURS_ENABLED':'false',
                               'ALFA_PRIMARY_H4_BASE_PROOF':'true'}
                        with patch.dict(os.environ,flags),h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True,opposing_zone=source=='zone'):
                            alt=next(x for x in p.potential_targets(c,series,now,zones) if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
                            alt['model_schema']=p.potential_schema(alt['v167_route'],'BASE')
                            proof0=deepcopy(alt[h.PROOF]);hash0=alt[h.DIGEST]
                            self.assertTrue(p._primary_funded_preview_money_ok(alt,p.size(alt,book)))
                            stamps=iter([now+100,now+110,now+200,now+300,now+350])
                            cycle=jit.Cycle(fetch,now,clock=lambda:next(stamps),jit_deals_refresh=True)
                            cycle.preview_pass(alt)
                            with patch.object(sc.time,'time_ns',return_value=(now+400)*1000000):
                                selected=p.admit_ranked(sc,book,[alt],now,{alt['symbol']:{'entry_routes':{}}},{},None,{},
                                    primary_depth_required=True,primary_depth_snapshots={alt['symbol']:old},primary_depth_refresh=cycle)
                            self.assertEqual(selected,[alt],cycle.report())
                            self.assertEqual(len(calls),2);self.assertIn('/deals/',calls[0])
                            active=book[p.slot(alt['symbol'])+'_active'];w=active['primary_depth_admission']
                            self.assertEqual(w['alt_t0_sha256'],hash0)
                            self.assertEqual(w['alt_t1_sha256'],active[h.DIGEST])
                            self.assertEqual(alt[h.PROOF],proof0)
                            self.assertEqual(active['placed_ts'],now+350)
                            self.assertEqual(w['trade_refresh']['source_ts'],now+150)
                            self.assertEqual(w['trade_refresh']['receive_ts'],now+200)
                            self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                        self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                        bad=deepcopy(active);bad['primary_depth_admission']['trade_refresh']['source_ts']+=1
                        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))

    def test_alt_tape_expiry_after_bound_marker_hash_rejects_before_consume(self):
        from test_atlas_jit_depth_off import NativeUpdateTests
        fx,c,series,zones,now,tp=self.fixture('zone',1,'LIMIT')
        def fetch(url,*,timeout):
            if '/deals/' in url:return {'data':[dict(t=now-29599,T=1,M=2,p=c['entry'],v=1.)]}
            return {"data":{"timestamp":now+250,
                "asks":[[round(c["ask"]+i*c["tick"],8),10,5] for i in range(10)],
                "bids":[[round(c["bid"]-i*c["tick"],8),10,5] for i in range(10)]}}
        old=NativeUpdateTests.old(now,c['bid'],c['ask'])
        for k in list(old):
            if k.startswith('trade_'):old.pop(k)
        book=deepcopy(fx.book)
        flags={'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled',
               'ALFA_CAT_A_RELATIVE_OPPOSED':'false','BZU_QUIET_HOURS_ENABLED':'false','ALFA_PRIMARY_H4_BASE_PROOF':'true'}
        with patch.dict(os.environ,flags),h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True,opposing_zone=True):
            alt=next(x for x in p.potential_targets(c,series,now,zones) if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
            alt['model_schema']=p.potential_schema(alt['v167_route'],'BASE')
            self.assertTrue(p._primary_funded_preview_money_ok(alt,p.size(alt,book)))
            stamps=iter([now+100,now+110,now+200,now+300,now+350])
            cycle=jit.Cycle(fetch,now,clock=lambda:next(stamps),jit_deals_refresh=True)
            cycle.preview_pass(alt)
            walls=iter([now+400,now+400,now+402])
            with patch.object(sc.time,'time_ns',side_effect=lambda:next(walls,now+402)*1000000):
                selected=p.admit_ranked(sc,book,[alt],now,{alt['symbol']:{'entry_routes':{}}},{},None,{},
                    primary_depth_required=True,primary_depth_snapshots={alt['symbol']:old},primary_depth_refresh=cycle)
            self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertFalse(book.get('consumed_signals'))
            self.assertEqual(cycle.report()['jit_records'][0]['reason'],'JIT_TRADE_FLOW_STALE')
            self.assertEqual(cycle.report()['jit_records'][0]['trade_refresh']['creation_checked_ms'],now+402)
            self.assertEqual(cycle.report()['jit_deals_final_pass'],0)

    def test_original_scope_and_clock_not_relabelled(self):
        fx,c,series,zones,now,tp=self.fixture('zone',1,'LIMIT')
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True,opposing_zone=True):
            alt=next(x for x in p.potential_targets(c,series,now,zones) if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
            self.assertTrue(h.jit_eligible(alt,now))
            for edit in ('clock','tp','source','memory','ext','quote'):
                staged=deepcopy(alt);original=deepcopy(alt);decision=now+250
                if edit=='clock':decision=now//h.M1*h.M1+h.M1
                if edit=='tp':original['tp']+=c['tick']
                if edit=='source':original[h.PROOF]['source']['zone']['touches']+=1
                if edit=='memory':original['v167_route']='MEMORY_RETEST'
                if edit=='ext':original['primary_target_origin']='ALTERNATIVE_EXT'
                if edit=='quote':original['ask']+=c['tick']
                with h.jit_reissue(original,staged,now,decision) as valid:self.assertFalse(valid,edit)
        self.assertFalse(h.jit_eligible(alt,now))
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True,opposing_zone=True):
            self.assertFalse(h.jit_eligible(alt,now))  # copy from foreign former registry

    def test_exact_workflow_stop_reference_fail_closed(self):
        import subprocess
        path=Path(__file__).parent/'.github/workflows/alfa-paper.yml'
        text=path.read_text()
        start=text.index('            control_rc=0')
        stop=text.index('          else\n',text.index('            fi\n',start))
        block=text[start:stop]
        # Execute the exact workflow fragment with fixture-only command
        # replacements. No Git/network/runtime writing.
        pre='set -euo pipefail\nargs=()\ntimeout(){ return "$MOCK_RC"; }\nenv(){ case " $* " in *" --atlas-native "*) echo ATLAS_ON;; *) echo ATLAS_OFF;; esac; }\n'
        for rc in (0,1,2,3,124,128):
            res=subprocess.run(['bash','-c',pre+block],env={**os.environ,'MOCK_RC':str(rc)},capture_output=True,text=True,check=True)
            self.assertEqual(res.stdout.strip().splitlines()[-1],'ATLAS_ON' if rc==2 else 'ATLAS_OFF')
        self.assertIn("vars.ALFA_ATLAS_COMBINED_ENABLED != 'false'",text)

    def test_ordinary_cli_guard_explicit_only(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/'alfa-private'/'.alfa-state'
            env={'RUNNER_TEMP':tmp,'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                 'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                 'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                 'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                 'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true'}
            with patch.dict(os.environ,env,clear=True):
                self.assertEqual(runtime._ordinary_atlas_cli(root,False),dict(keep_alive=True,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True))
                for key,value in [('ALFA_ATLAS_NATIVE_ALLOWED','false'),('GITHUB_REF','refs/heads/branch'),
                    ('GITHUB_EVENT_NAME','pull_request'),('GITHUB_RUN_ATTEMPT','2'),('GITHUB_REF_PROTECTED','false'),
                    ('ALFA_NEW_LEDGER','true'),('ALFA_SHADOW_PREPARE','success'),('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE','true'),
                    ('ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED','true'),('ALFA_STAGED_CAPTURE','true')]:
                    with patch.dict(os.environ,{key:value}):
                        with self.assertRaises(ValueError):runtime._ordinary_atlas_cli(root,False)
                with self.assertRaises(ValueError):runtime._ordinary_atlas_cli(root,True)
                with self.assertRaises(ValueError):runtime._ordinary_atlas_cli(root,False,shadow=True)

                # The new passive diagnostic is allowed only on the complete
                # ordinary native path and must fail closed before writing.
                for flags in ({}, {'keep_alive':True,'jit_depth':True},
                              {'keep_alive':True,'opposing_zone':True}):
                    with self.assertRaises(ValueError):
                        runtime.run_one(root,trade_flow_diagnostics=True,**flags)
                self.assertFalse(root.exists())
            with patch.dict(os.environ,{},clear=True):
                with self.assertRaises(ValueError):
                    runtime.run_one(root,keep_alive=True,jit_depth=True,opposing_zone=True,
                                    trade_flow_diagnostics=True)
                self.assertFalse(root.exists())
                with self.assertRaises(ValueError):
                    runtime.run_one(root,keep_alive=True,jit_depth=True,opposing_zone=True,
                                    trade_flow_diagnostics=True,jit_deals_refresh=True)
                self.assertFalse(root.exists())

    def test_default_off_and_explicit_targeted_deals_scope_persisted_no_finalists(self):
        import json,shutil
        from threading import Lock
        from alfa_public_market_session import MarketSession
        now=1800000000000
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True):
            roots=[Path(tmp)/tag/'alfa-private'/'.alfa-state' for tag in ('base','targeted')]
            for root in roots:root.parent.mkdir(parents=True)
            first=now-120000
            with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                runtime.run_one(roots[0],bootstrap=True,fetcher=stock.fixture)
            shutil.copytree(roots[0],roots[1],symlinks=True)
            snapshots=[];rosters=[]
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
                    return stock.fixture(url)
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.),patch.object(MarketSession,'__call__',new=collect):
                    options=runtime._ordinary_atlas_cli(root,False)
                    self.assertNotIn('jit_deals_refresh',options)
                    if i:options['jit_deals_refresh']=True
                    state=runtime.run_one(root,**options)
                self.assertTrue(state['main_summary']['intraday_pilot']['exclusive'])
                report=state['main_summary']['primary_depth_final_gate']
                if i:
                    self.assertEqual(report['jit_deals_attempts'],0)
                    self.assertEqual(report['jit_depth_fetch_calls'],0)
                else:self.assertNotIn('jit_deals_attempts',report)
                self.assertEqual(report['jit_attempts'],0)
                rosters.append(sorted(calls))
                mem=json.loads((root/'current'/runtime.MEMORY).read_text())
                def clean(obj):
                    if type(obj) is dict:
                        return {k:clean(v) for k,v in obj.items() if k not in ('jit_deals_attempts','jit_deals_valid_at_t1','jit_deals_final_pass','jit_depth_fetch_calls')}
                    if type(obj) is list:return [clean(v) for v in obj]
                    return obj
                snapshots.append(clean(mem))
            self.assertEqual(rosters[0],rosters[1]);self.assertEqual(sum('/deals/' in u for u in rosters[0]),7)
            self.assertEqual(snapshots[0],snapshots[1])

    def test_confirmed_cli_trade_flow_observer_persisted_native_parity(self):
        import json
        import shutil
        from threading import Lock
        from alfa_public_market_session import MarketSession
        now=1800000000000
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True):
            protected=Path(tmp)/'alfa-private'/'.alfa-state'
            baseline=Path(tmp)/'other'/'.alfa-state'
            protected.parent.mkdir();baseline.parent.mkdir()
            first=now-120000
            with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                runtime.run_one(protected,bootstrap=True,fetcher=stock.fixture)
            shutil.copytree(protected,baseline,symlinks=True)
            env={'RUNNER_TEMP':tmp,'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                 'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                 'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                 'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                 'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true'}
            results=[];memories=[];rosters=[]
            for root,enable in ((baseline,False),(protected,True)):
                calls=[];lock=Lock()
                def collect(session,url,timeout=7.):
                    with lock:calls.append(url)
                    return stock.fixture(url)
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.),patch.object(MarketSession,'__call__',new=collect):
                    options=runtime._ordinary_atlas_cli(root,False) if enable else dict(keep_alive=True,jit_depth=True,opposing_zone=True)
                    state=runtime.run_one(root,**options)
                witness=state['health'].pop('trade_flow_diagnostics',None)
                if enable:
                    self.assertEqual(witness['version'],'ALFA_TRADE_FLOW_SOURCE_V1')
                    self.assertEqual(len(witness['records']),7)
                    self.assertTrue(all(r['nominal_status']=='RETAINED' for r in witness['records']))
                    archived=json.loads((root/'current'/runtime.STATE).read_text())
                    self.assertEqual(archived['health']['trade_flow_diagnostics'],witness)
                else:self.assertIsNone(witness)
                self.assertEqual(state['main_summary']['primary_depth_final_gate']['jit_attempts'],0)
                results.append(state);rosters.append(sorted(calls))
                memories.append(json.loads((root/'current'/runtime.MEMORY).read_text()))
            self.assertEqual(rosters[0],rosters[1]);self.assertEqual(sum('/deals/' in url for url in rosters[0]),7)
            self.assertEqual(results[0]['main_summary'],results[1]['main_summary'])
            self.assertEqual(results[0]['parallel_v164']['accounts'],results[1]['parallel_v164']['accounts'])
            self.assertEqual(memories[0],memories[1])


class FullNativeUpdate(unittest.TestCase):
    bars=staticmethod(jit_fixtures.NativeUpdateTests.bars)
    old=staticmethod(jit_fixtures.NativeUpdateTests.old)

    def run_model_alt(self,order,allowed,zone=False,enable_zone=True):
        if order=='LIMIT':
            from test_detector_continuation_retest_off import generated_series,synthetic_base,NOW
            now=NOW;series=generated_series();base=synthetic_base();bid,ask=base['bid'],base['ask'];step=.0001
            m,f,m15,h1,h4=series
            for i,x in enumerate(m15):
                level=.435+i*.00245
                m15[i]=sc.Bar(x.ts,level,level+.0015,level-.0012,level+.0002,100.)
            x=h1[-13];h1[-13]=sc.Bar(x.ts,x.open,.6253,x.low,x.close,x.volume)
            x=h1[-18];h1[-18]=sc.Bar(x.ts,x.open,.6337,x.low,x.close,x.volume)
            x=h4[-8];h4[-8]=sc.Bar(x.ts,x.open,.6305,x.low,x.close,x.volume)
        else:
            from test_market_break_retest import fixture,b,T
            base,m,f,m15,h,now=fixture()
            f[-1]=b(T-300000,99.85,100.55,99.8,100.39,200.)
            m[-3]=b(T-60000,100.1,100.55,99.9,100.39,200.)
            m[-2]=b(T,100.39,100.4,99.99,100.02)
            m[-1]=b(T+60000,100.02,100.16,100.,100.12)
            for i in range(65,80):
                x=h[i];level=97.5+(i-65)*.13
                h[i]=b(x.ts,level,level+.20,level-.1,level+.1)
            h[-7]=b(h[-7].ts,98.5,98.8,97.9,98.55)
            for i,x in enumerate(m15):
                level=59+i*.50
                m15[i]=b(x.ts,level,level+.35,level-.30,level+.05,100)
            m15[45]=b(m15[45].ts,m15[45].open,104.3,m15[45].low,m15[45].close,100)
            h4=[b(now//14400000*14400000-(20-i)*14400000,98.,105.4 if i==6 else 101.,97.,99.) for i in range(20)]
            series=(m,f,m15,h,h4)
            bid,ask,step=100.09,100.1,.01
        if zone:
            from test_alfa_primary_alt_horizon import OpposingZoneNativeProof
            import alfa_primary_alt_horizon as h
            raw,frames,z0,basezone,znow,ztp=OpposingZoneNativeProof().formation('FVG',1,h.H4)
            scale=200. if order=='MARKET' else 2.
            level=105.4 if order=='MARKET' else .6305
            end=now//h.H4*h.H4
            shift=end-znow//h.H4*h.H4
            def px(x):return round(level+scale*(x-ztp),2 if order=='MARKET' else 4)
            h4=[sc.Bar(x.ts+shift,px(x.open),px(x.high),px(x.low),px(x.close),100.) for x in frames[4]]
            series=(*series[:4],h4)
        calls=[];pairs=[];probes=[]
        def fetch(url,*,timeout):
            calls.append((url,timeout))
            return {'data':{'timestamp':now+50,'asks':[[round(ask+i*step,7),10,5] for i in range(10)],
                            'bids':[[round(bid-i*step,7),10,5] for i in range(10)]}}
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now+100)*1_000_000):
            runtime._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',
                ALFA_LIMIT_CONTINUATION_NATIVE_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false')
            state=sc.run_scan(fetcher=stock.fixture,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            if order=='LIMIT':
                row.update(base)
            row['_primary_alt_inputs_ready_ms']=now-30
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=bid,ask=ask,price=ask,tick=step)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),series):
                rs=self.bars(bars)
                row[key]=rs;row.setdefault('_potential_series',{})[tf]=rs
            if order=='MARKET':
                fx=stock.TwoRiskSlotsTests(methodName='runTest');fx.NOW=now;fx.setUp()
                witness=fx.candidate('SUI_USDT');witness.update(entry=100.1);fx.liquidation_fixture(witness);fx.doCleanups()
                witness['liquidation_mark'].update(bid=bid,ask=ask)
                row.update({k:witness[k] for k in ('contract_spec','liquidation_metadata','liquidation_mark')})
                inputs['SUI_USDT'].update(tick=step,price=ask);inputs['SUI_USDT']['_alpha_candidates']=[]
            else:
                inputs['SUI_USDT']={**deepcopy(row),'_alpha_candidates':[]}
            if allowed:
                row['v178_relative']={'asof':now//900000*900000,'z30':.3,'z60':.4,'z240':.6,'turn':.1}
                if order=='MARKET':
                    state['btc_macro']={'state':'BULLISH','pressure':{'level':1,'pressure_side':1,'z_15m':1.2,'asof_ts':now}}
                    row['relative_alpha']={'available':True,'label':'LEADER'}
            state['instruments']=[row]
            state['health'].update(source='GITHUB_ACTIONS',microstructure_schedule='DEPTH_LAST')
            flow['SUI_USDT']=self.old(now,bid,ask)
            prior_state={'updated_ts':now-120000,'instruments':[],'health':{'status':'OK'}}
            prior_book={}
            prior_summary=p.update(sc,prior_book,prior_state,{},allow_new=False)
            from mexc_profit_main_v1682 import publish
            from ops.alfa_ledger_guard import validate_transition
            prior_memory={'last_run_ts':now-120000,'parallel_v164':{'books':{p.PROFILE:prior_book}}}
            prior_state['parallel_v164']={'accounts':{p.PROFILE:prior_summary}}
            publish(sc,prior_state,prior_memory)
            book=deepcopy(prior_book)
            old_pair=p.paired.register_candidates;old_probe=p.probe_start
            def pair_spy(b,selected,candidates,t):
                candidates=list(candidates);pairs.extend([*selected,*candidates])
                return old_pair(b,selected,iter(candidates),t)
            def probe_spy(b,c,t):
                probes.append(c);return old_probe(b,c,t)
            with patch.object(p.paired,'register_candidates',side_effect=pair_spy),patch.object(p,'probe_start',side_effect=probe_spy):
                out=p.update(sc,book,state,inputs,allow_new=True,flow=flow,jit_depth_fetcher=fetch,opposing_zone=enable_zone)
            # Real native public/ledger guard validates the later-dated order
            # without relabeling the nominal generation or account state.
            state['parallel_v164']={'accounts':{p.PROFILE:out}}
            memory={'last_run_ts':now,'parallel_v164':{'books':{p.PROFILE:book}}}
            publish(sc,state,memory)
            validate_transition(prior_state,prior_memory,state,memory)
        if allowed and (not zone or enable_zone):
            self.assertEqual(calls,[('https://api.mexc.com/api/v1/contract/depth/SUI_USDT?limit=10',2.)],out['decision_audit'])
            self.assertEqual(len(p.positions(book)),1)
            a=p.positions(book)[0];self.assertEqual(a['placed_ts'],now+100);self.assertEqual(a['order_type'],order)
            self.assertEqual(a['primary_depth_admission']['source_kind'],jit.SOURCE)
            self.assertEqual(a['primary_target_origin'],'ALTERNATIVE_BASE')
            from alfa_primary_alt_horizon import PROOF,ZONE_VERSION,VERSION
            receipt=a['sizing']['primary_leverage_witness']['candidate'][PROOF]
            self.assertEqual(receipt['version'],ZONE_VERSION if zone else VERSION)
            self.assertEqual(receipt['asof_ms'],a['placed_ts'])
            self.assertEqual(receipt['source']['zone']['step'] if zone else receipt['source']['step'],14400000)
            self.assertEqual(out['decision_audit']['alt_origin_audit']['status'],'OBSERVED')
            if enable_zone:
                report=out['decision_audit']['alt_origin_audit']['atlas_source_offers']
                self.assertEqual(report['status'],'OBSERVED')
                expected='OPPOSING_ZONE_H4' if zone else 'SWING_H4'
                self.assertGreaterEqual(report['by_source'][expected]['verified'],1)
                self.assertEqual(report['by_source'][expected]['admitted'],1)
                self.assertTrue(any(r['outcome']=='ADMITTED' and r['source_tf']=='H4' for r in report['records']))
            self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
            self.assertEqual(out['primary_depth_final_gate']['jit_fresh_pass'],1)
            f=out['decision_audit']['market_limit_funnel']['by_raw_and_target_order'][order]
            self.assertGreater(f['funded_preview']['FUNDED_PREVIEW_PASS'],0)
            self.assertEqual(f['native_selected_receipts'],
                             {'MARKET_OPEN_CONFIRMED' if order=='MARKET' else 'LIMIT_PLACED_CONFIRMED':1})
            self.assertFalse(any(jit.refreshed_pass(c) for c in pairs+probes))
            self.assertNotIn(p.adaptive.COHORT,a);self.assertNotIn(p.target10_audit.OBS,a)
        else:
            self.assertEqual(calls,[])
            self.assertEqual(out['primary_depth_final_gate']['jit_attempts'],0)
            self.assertFalse(p.positions(book))
        return out



    def test_full_native_h4_swing_and_opposing_zone_market_limit(self):
        for order in ('MARKET','LIMIT'):
            for zone in (False,True):
                with self.subTest(order=order,zone=zone):
                    self.run_model_alt(order,True,zone)
                    self.run_model_alt(order,False,zone)
            with self.subTest(order=order,zone_off=True):
                self.run_model_alt(order,True,zone=True,enable_zone=False)
