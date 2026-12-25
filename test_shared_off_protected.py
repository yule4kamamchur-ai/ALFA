"""Scoped one-shot custody and explicit provider result guard; all local fixtures."""
import copy,json,os,subprocess,tempfile,time,unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import alfa_shared_off_scope as shared
import alfa_native_dna_ab_source as source
import alfa_native_dna_ab_v2_scope as v2
from ops import alfa_shared_off_replay as replay

BUILD='1'*40

def fixture_env(t,prior,now):
    permit=dict(version=shared.VERSION,build_sha=BUILD,prior_runtime_sha=prior,run_number=12,expires_ms=now+180000)
    event={'repository':{'id':shared.REPO_ID,'full_name':shared.REPO,'private':False,
        'owner':{'id':shared.OWNER_ID,'login':shared.OWNER}},'sender':{'id':shared.OWNER_ID,'login':shared.OWNER},
        'ref':'refs/heads/main','inputs':{'bootstrap':'false','reset_session_v2':'false','candidate_only_v2':'false',
        'dna_v2_prospective_permit':'','dna_v2_successor_permit':'','persist':'true','shared_off_permit':json.dumps(permit)}}
    eventfile=t/'event.json';eventfile.write_text(json.dumps(event))
    env={'RUNNER_TEMP':str(t),'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':shared.REPO,'GITHUB_REPOSITORY_ID':str(shared.REPO_ID),
        'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true',
        'GITHUB_ACTOR':shared.OWNER,'GITHUB_ACTOR_ID':str(shared.OWNER_ID),'GITHUB_TRIGGERING_ACTOR':shared.OWNER,
        'GITHUB_RUN_ATTEMPT':'1','GITHUB_WORKFLOW_REF':shared.WORKFLOW,'GITHUB_WORKFLOW_SHA':BUILD,'GITHUB_SHA':BUILD,
        'GITHUB_RUN_NUMBER':'12','GITHUB_RUN_ID':'99','ALFA_RESET_PRIOR_RUNTIME_SHA':prior,'GITHUB_EVENT_PATH':str(eventfile),
        source.FLAG:'true'}
    return event,env

def _git(path,*args):
    return subprocess.check_output(['git','-C',str(path),*args],stderr=subprocess.DEVNULL).decode().strip()

def _commit(path,state):
    f=path/'state'/'multi_scanner_state.json';f.parent.mkdir(exist_ok=True);f.write_text(json.dumps(state,separators=(',',':')))
    _git(path,'add','state/multi_scanner_state.json');_git(path,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
        'commit','--quiet','-m','fixture')
    return _git(path,'rev-parse','HEAD')

class SharedOffTests(unittest.TestCase):
    def test_owner_run_permit_scope_and_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            t=Path(td);now=shared.clock();prior='2'*40;event,env=fixture_env(t,prior,now)
            self.assertEqual(shared.authorize(event,env,prior,now)['run_id'],'99')
            for k,value in [('GITHUB_RUN_ATTEMPT','2'),('GITHUB_SHA','3'*40),('GITHUB_RUN_NUMBER','13'),
                            ('GITHUB_REF_PROTECTED','false'),('GITHUB_ACTOR_ID','1')]:
                with self.assertRaises(shared.Hold):shared.authorize(event,{**env,k:value},prior,now)
            with self.assertRaises(shared.Hold):shared.authorize(event,env,'3'*40,now)
            with self.assertRaises(shared.Hold):shared.authorize(event,env,prior,now+180001)
            for value in ('','malformed'):
                wrong=copy.deepcopy(event);wrong['inputs']['shared_off_permit']=value
                with self.assertRaises((shared.Hold,ValueError)):shared.authorize(wrong,env,prior,now)
            dup=copy.deepcopy(event);dup['inputs']['shared_off_permit']=dup['inputs']['shared_off_permit'].replace('{','{"version":"duplicate",',1)
            with self.assertRaisesRegex(ValueError,'V2_JSON_DUPLICATE'):shared.authorize(dup,env,prior,now)
            wrong=copy.deepcopy(event);wrong['inputs']['dna_v2_successor_permit']='x'
            with self.assertRaises(shared.Hold):shared.authorize(wrong,env,prior,now)

    def test_ordinary_typed_scope_default_empty_parity(self):
        from ops import alfa_v2_ordinary_proof as proof
        with tempfile.TemporaryDirectory() as td:
            t=Path(td);event,env=fixture_env(t,'2'*40,shared.clock())
            env['GITHUB_WORKFLOW_REF']=proof.old.WORKFLOW
            env['GITHUB_ACTOR_ID']=str(shared.OWNER_ID)
            original=copy.deepcopy(event);original['inputs'].pop('shared_off_permit')
            with patch.object(proof.old,'_workflow_event',return_value=original):
                x=proof.ordinary_event(env)
            empty=copy.deepcopy(event);empty['inputs']['shared_off_permit']=''
            with patch.object(proof.old,'_workflow_event',return_value=empty):
                self.assertEqual(proof.ordinary_event(env),x)
            with patch.object(proof.old,'_workflow_event',return_value=event):
                with self.assertRaisesRegex(ValueError,'V2_NOT_ORDINARY'):proof.ordinary_event(env)

    def test_native_hold_cleanup_move_and_exact_provider_parent_once(self):
        with tempfile.TemporaryDirectory() as td:
            t=Path(td);root=t/'alfa-private';root.mkdir(mode=0o700)
            transport=t/'alfa-transport';transport.mkdir(mode=0o700);_git(transport,'init','--quiet')
            _git(transport,'remote','add','origin','https://github.com/'+shared.REPO+'.git')
            now=shared.clock()
            previous={v2.KEY:v2._signed({'status':'HOLD','reason':'DELTA_VALUE_CAP'}),'untouched':[1,2,3]}
            from ops.alfa_persist_receipt import IDENT
            prior_state={source.RUNTIME_KEY:previous,'updated_ts':now-1000,'main_status':'OK','health':{'status':'OK','source':'GITHUB_ACTIONS'},'alfa_runtime':IDENT}
            prior=_commit(transport,prior_state);event,env=fixture_env(t,prior,now)
            baseline={'asof_ts':now,'status':'OBSERVED'}
            raw=source._json_bytes({'frame':'bounded fixture','asof_ts':now})
            meta=dict(status='SOURCE_STORED_EPHEMERAL',code_build_sha=BUILD,prior_runtime_sha=prior,asof_ts=now,
                frame_bytes=len(raw),frame_sha256=source.hashlib.sha256(raw).hexdigest(),prior_book_sha256='0'*64,
                baseline_receipt_sha256=source.digest(baseline))
            from ops.alfa_persist_receipt import IDENT
            state={'updated_ts':now,'main_status':'OK','health':{'status':'OK','run_id':'99','run_attempt':'1','source':'GITHUB_ACTIONS'},'alfa_runtime':IDENT,
                'main_summary':{'decision_audit':{'native_dna_ab_source':meta,'native_dna_ab_receipts':baseline},
                    'primary_depth_final_gate':{'status':'OBSERVED'}}}
            def put():
                source._exclusive_write(root/source.SOURCE_NAME,raw)
                source._exclusive_write(root/source.META_NAME,source._json_bytes(meta))
            with patch.dict(os.environ,env,clear=True),patch.object(v2,'owner_launch_context',return_value=None):
                # Default OFF old HOLD state exact and source removed normally.
                put();normal=copy.deepcopy(state)
                source.after_stage(None,None,normal,prior_state)
                self.assertEqual(normal[source.RUNTIME_KEY],previous)
                self.assertFalse((root/source.SOURCE_NAME).exists())
                # Owner-bound scope retains same source only; no native ledger change.
                shared.prepare();put();observed=copy.deepcopy(state)
                source.after_stage(None,None,observed,prior_state)
                self.assertEqual(normal,observed)
                p=shared.spool();self.assertTrue(shared.owned(p/source.SOURCE_NAME))
                self.assertFalse((root/source.SOURCE_NAME).exists())
                actual=_commit(transport,observed)
                with patch.dict(os.environ,{'ACTUAL_PUBLIC_PERSIST_OUTCOME':'failure'}):
                    with self.assertRaisesRegex(shared.Hold,'PROVIDER_PERSIST_NOT_CONFIRMED'):shared.consume_after_push()
                with patch.dict(os.environ,{'ACTUAL_PUBLIC_PERSIST_OUTCOME':'success'}),patch.object(shared,'provider_runtime_head',return_value=prior):
                    with self.assertRaisesRegex(shared.Hold,'PROVIDER_REF_MISMATCH'):shared.consume_after_push()
                with patch.dict(os.environ,{'ACTUAL_PUBLIC_PERSIST_OUTCOME':'success'}),patch.object(shared,'provider_runtime_head',return_value=actual) as provider:
                    q,permit,head,parent=shared.consume_after_push()
                    self.assertEqual(provider.call_count,1)
                    self.assertEqual((q,head,parent),(p,actual,prior))
                    with self.assertRaisesRegex(shared.Hold,'ALREADY_CONSUMED'):shared.consume_after_push()
                # Actual provider fail/success output only after safe consume, cleanup always.
                shared.clean();self.assertFalse(p.exists())

    def test_shared_native_one_a_exact_bridge(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from time import perf_counter_ns
        from unittest.mock import patch
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import test_alfa_runtime as stock
        from test_market_diagnostics import _series
        from test_native_dna_ab_source_replay import SourceReplayTests,src,replay
        from mexc_storage_v1716 import archival_cycle
        import alfa_h1_opposing_zone_frame_off as adapter
        now=stock.DepthLastScheduleTests.NOW
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);SourceReplayTests().cfg(root);os.environ.pop('GITHUB_RUN_ID',None)
            os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
            series=_series(now,100.)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),('Min1','Min5','Min15','Min60'),series):
                rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                row[key]=rs;row.setdefault('_potential_series',{})[tf]=rs
            helper=stock.TwoRiskSlotsTests();helper.p=p;helper.NOW=now
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                       signal_id='FIXTURE_REUSE_A',signal_event_key='LINK_USDT:1:EVENT:999992',
                       signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                       entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,target_kind='DETECTOR',
                       spread_cost_rate=.0004,rank_score=90.,score=90.,bid=99.99,ask=100.,price=100.)
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            inputs['LINK_USDT']['_alpha_candidates']=[raw]
            prior=dict(_v168_asof=now,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
            prior[p.paper_session.KEY]={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':now-60000,
                 'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                 'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            before=deepcopy(prior);n_calls=len(calls)
            cap=src.before(state,inputs,flow,[],True);self.assertEqual(cap['status'],'PREPARED')
            book=deepcopy(prior)
            @archival_cycle
            def actual():
                return p.update(sc,book,state,inputs,[],allow_new=True,flow=flow)
            summary=actual();src.finish(cap,prior,summary);replay._persist_shape(book)
            da=summary['decision_audit'];meta=da['native_dna_ab_source']
            frame,error=src.load_exact(root/'alfa-private',meta,prior,da['native_dna_ab_receipts'])
            self.assertIsNone(error)
            actual_state={'updated_ts':now,'main_summary':summary}
            from ops import alfa_shared_off_replay as shared_replay
            before_native=perf_counter_ns()
            with patch.object(replay,'_arm',wraps=replay._arm) as one:
                observed,arms=shared_replay.evaluate_one(frame,prior,book,actual_state,deadline_ns=perf_counter_ns()+5_000_000_000)
                self.assertEqual(one.call_count,1)
            self.assertEqual(prior,before)
            self.assertEqual(len(calls),n_calls)
            self.assertEqual(observed['status'],'OBSERVED_NATIVE_PLACEMENTS')
            self.assertEqual(set(arms),set(shared_replay.ARMS))
            self.assertTrue(all(x['execution_evaluated'] is False and x['terminal_evaluated'] is False for x in arms.values()))
            print('SHARED_OFF_ONE_A_GENERATED_FIXTURE elapsed_ms=',round((perf_counter_ns()-before_native)/1e6,3),'market_gets=0 detached_A=1')

    def test_shared_pr102_generated_same_frame_native_b(self):
        # Existing purely generated SMC geometry fixture; no actual market
        # data, target/finance/gate mocks or forced native admission.
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import test_alfa_runtime as stock
        from test_native_dna_ab_source_replay import SourceReplayTests,src,replay as native_replay
        from mexc_storage_v1716 import archival_cycle
        from time import perf_counter_ns
        now=1798200000000
        def rows(n,step,ohlc):
            return [sc.Bar(now-n*step+i*step,*ohlc,1000.) for i in range(n)]
        one=rows(40,60000,(.6000,.6002,.5998,.6000))
        five=rows(30,300000,(.5904,.5952,.5856,.5904))
        five[-3]=sc.Bar(five[-3].ts,.5904,.6012,.5898,.6000,1000.)
        five[-2]=sc.Bar(five[-2].ts,.6000,.6030,.5982,.6000,1000.)
        five[-1]=sc.Bar(five[-1].ts,.6000,.6024,.5988,.6000,1000.)
        fifteen=rows(30,900000,(.6000,.6050,.5960,.6000))
        hour=rows(30,3600000,(.6000,.6072,.5904,.6000))
        hour[-8]=sc.Bar(hour[-8].ts,.6000,.6072,.5832,.6000,1000.)
        hour[-18]=sc.Bar(hour[-18].ts,.6200,.6380,.6150,.6250,1000.)
        four=rows(20,14400000,(.6000,.6300,.5850,.6000))
        series=(one,five,fifteen,hour,four)
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            root=Path(td);SourceReplayTests().cfg(root);os.environ.pop('GITHUB_RUN_ID',None);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
            helper=stock.TwoRiskSlotsTests();helper.p=p;helper.NOW=now
            base={**row,**helper.candidate('SUI_USDT',side=1,order='LIMIT')}
            base.update(symbol='SUI_USDT',price=.6000,bid=.5999,ask=.6000,quote_ts=now-1000,tick=.0001,
                quote_valid=True,analysis_fresh=True,trend_tick_valid=True,valid=True,rejection_codes=[],
                contract_spec=dict(contractSize=1,volUnit=1,minVol=1,maxVol=600000,maxLeverage=10),
                funding_rate=0.,funding_pct=0.,funding_regime='NEUTRAL',volume_24h=1000000.,rvol=1.,range_pos=.5)
            helper.liquidation_fixture(base)
            base.update(price=.6000,bid=.5999,ask=.6000,quote_ts=now-1000)
            if isinstance(base.get('liquidation_metadata'),dict):base['liquidation_metadata']['received_ts']=now-2000
            if isinstance(base.get('liquidation_mark'),dict):base['liquidation_mark'].update(exchange_ts=now-1000,received_ts=now-500,fair_price=.6000,bid=.5999,ask=.6000)
            for field,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),series):
                rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in bars]
                base[field]=rs;base.setdefault('_potential_series',{})[tf]=rs
            state['instruments']=[base]
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            inputs['SUI_USDT']={**copy.deepcopy(base),'_alpha_candidates':[]}
            prior=dict(_v168_asof=now,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
            prior[p.paper_session.KEY]={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':now-60000,
                'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            before=copy.deepcopy(prior);n_calls=len(calls)
            cap=src.before(state,inputs,flow,[],True);self.assertEqual(cap['status'],'PREPARED')
            book=copy.deepcopy(prior)
            @archival_cycle
            def actual():return p.update(sc,book,state,inputs,[],allow_new=True,flow=flow)
            summary=actual();src.finish(cap,prior,summary);native_replay._persist_shape(book)
            da=summary['decision_audit'];meta=da['native_dna_ab_source']
            frame,error=src.load_exact(root/'alfa-private',meta,prior,da['native_dna_ab_receipts'])
            self.assertIsNone(error)
            start=perf_counter_ns()
            with patch.object(native_replay,'_arm',wraps=native_replay._arm) as native:
                observed,arms=replay.evaluate_one(frame,prior,book,{'updated_ts':now,'main_summary':summary},deadline_ns=start+5_000_000_000)
                self.assertEqual(native.call_count,2,arms['PR102'])
                self.assertFalse(native.call_args_list[0].args[2])
                self.assertTrue(native.call_args_list[1].args[2])
                self.assertEqual(arms['PR102']['counts'].get('proposal_matches'),1,arms['PR102'])
            self.assertEqual(prior,before);self.assertEqual(len(calls),n_calls)
            self.assertFalse(arms['PR102']['execution_evaluated'])
            print('SHARED_OFF_PR102_GENERATED_NATIVE_B',{'calls':native.call_count,'status':arms['PR102']['status'],'counts':arms['PR102']['counts'],'elapsed_ms':round((perf_counter_ns()-start)/1e6,3),'market_gets':0})

    def test_public_output_shape_rejects_raw_or_fake_execution(self):
        a='1'*40;b='2'*40;h='3'*64
        result=dict(version=replay.VERSION,status='OBSERVED_DETACHED_A_PARITY',actual_runtime_sha=a,prior_runtime_sha=b,
            scope_sha256=h,source_frame_sha256=h,a_receipt_sha256=h,actual_order_count=0,a_exact_native_parity=True,
            arms={k:replay.arm('UNKNOWN') for k in replay.ARMS},combined_status='UNKNOWN_NO_FULL_NATIVE_EQUIVALENCE',child_elapsed_ms=1,production_activation=False,b_continuity_changed=False,
            new_orders=0,market_gets=0,terminal_pairs_counted=0)
        self.assertTrue(replay.validate_public(result,a,b,h))
        for key,value in [('raw',{'prices':[1]}),('new_orders',1),('b_continuity_changed',True),('market_gets',1)]:
            self.assertFalse(replay.validate_public({**result,key:value},a,b,h))
        forged=copy.deepcopy(result);forged['arms']['H1_M15']['counts']['private_event_id']=1
        self.assertFalse(replay.validate_public(forged,a,b,h))

if __name__=='__main__':unittest.main()
