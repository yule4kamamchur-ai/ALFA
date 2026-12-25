"""Generated-only V2 protected owner scope/journal tests; no historic reads."""
import json,unittest,os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import ExitStack
import alfa_native_dna_ab_source as src
import alfa_native_dna_ab_v2_scope as v2
import alfa_dna_native_replay_receipts as nr
import alfa_native_dna_ab_post_persist as replay

def event(i):
    return dict(event_sha256=f'{i:064x}',actual_paper_placement=None,hypothetical_b_placement=None,
        paired_complete=False,terminal_status='NOT_EVALUATED')
def source(i,asof):
    return dict(asof_ts=asof,code_build_sha='a'*40,prior_runtime_sha=f'{i:040x}',frame_sha256=f'{i:064x}',
        prior_book_sha256='b'*64,baseline_receipt_sha256='c'*64,actual_depth_report_sha256='d'*64)
def old_fixture():
    rows=[];head=src.GENESIS
    for i in range(1,13):
        row=v2._signed(dict(sequence=i,previous_sha256=head,event_sha256=event(i)['event_sha256'],
            asof_ts=i,source={},decision=event(i)))
        rows.append(row);head=row['record_sha256']
    return dict(version=src.JOURNAL_VERSION,decisions=rows,head_sha256=head,decision_count=12),rows
class V2OwnerScopeTests(unittest.TestCase):
    def setup_generated_old(self):
        old,rows=old_fixture()
        excluded=[event(99)['event_sha256']]
        proof={**v2.OLD_PROOF,'decision_head_sha256':old['head_sha256'],'first_censored_head_sha256':rows[5]['record_sha256']}
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(v2,'OLD_HEAD',old['head_sha256']))
        stack.enter_context(patch.object(v2,'OLD_PROOF',proof))
        # Generated old rows are only a unit-test provenance substitute; no
        # patching the native delta, exact chain, or owner event checks.
        stack.enter_context(patch.object(v2,'_historical',side_effect=lambda previous:(v2._old_root(previous),rows,excluded)))
        return old,rows,excluded
    def provider(self,tmp,meta,now):
        p=dict(version=v2.VERSION,purpose=v2.PURPOSE,code_build_sha=meta['code_build_sha'],prior_runtime_sha=meta['prior_runtime_sha'],
            issued_ms=now-1000,expires_ms=now+1000,nonce='e'*64,expected_run_number=123,old_proof=deepcopy(v2.OLD_PROOF))
        event_data=dict(repository=dict(id=int(v2.REPO_ID),full_name=v2.REPO,private=False),sender=dict(id=int(v2.OWNER_ID)),
            inputs={v2.INPUT:json.dumps(p),'persist':'true','bootstrap':'false','reset_session_v2':'false','candidate_only_v2':'false'})
        path=Path(tmp)/'event.json';path.write_text(json.dumps(event_data))
        env={v2.REQUEST_FLAG:'true',src.FLAG:'true','GITHUB_EVENT_PATH':str(path),'GITHUB_EVENT_NAME':'workflow_dispatch',
            'GITHUB_REPOSITORY':v2.REPO,'GITHUB_REPOSITORY_ID':v2.REPO_ID,'GITHUB_ACTOR_ID':v2.OWNER_ID,
            'GITHUB_ACTOR':'owner','GITHUB_TRIGGERING_ACTOR':'owner','GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true',
            'GITHUB_WORKFLOW_REF':v2.WORKFLOW,'GITHUB_WORKFLOW_SHA':meta['code_build_sha'],'GITHUB_SHA':meta['code_build_sha'],
            'GITHUB_RUN_ATTEMPT':'1','GITHUB_RUN_ID':'123456','GITHUB_RUN_NUMBER':'123','ALFA_RESET_PRIOR_RUNTIME_SHA':meta['prior_runtime_sha']}
        return p,path,env,event_data
    def legacy_fixture_context(self,previous,permit,env,now):
        # Previously issued receipt compatibility only. The old provider
        # input is closed for new genesis after the actual #3774 refusal.
        p=dict(version=v2.VERSION,purpose=v2.PURPOSE,owner_actor_id=v2.OWNER_ID,repository_id=v2.REPO_ID,
            workflow_ref=v2.WORKFLOW,run_id=env['GITHUB_RUN_ID'],run_number=permit['expected_run_number'],run_attempt=1,
            code_build_sha=permit['code_build_sha'],prior_runtime_sha=permit['prior_runtime_sha'],
            issued_ms=permit['issued_ms'],authorized_ms=now,expires_ms=permit['expires_ms'],
            permit_sha256=src.digest(permit),old_proof=dict(v2.OLD_PROOF),history_sha256=src.digest(v2._old_root(previous)))
        return dict(mode='GENESIS',permit=v2._signed(p,'scope_sha256'))
    def test_provider_owner_once_and_fail_closed(self):
        old,rows,excluded=self.setup_generated_old();now=1800000000000;m=source(50,now)
        old_before=deepcopy(old)
        with TemporaryDirectory() as tmp:
            permit,path,env,payload=self.provider(tmp,m,now)
            self.assertEqual(v2.owner_launch_context(old,env,now)['reason'],'V2_PERMIT_ALREADY_USED')
            ctx=self.legacy_fixture_context(old,permit,env,now)
            self.assertNotIn('nonce',ctx['permit']);self.assertNotIn(permit['nonce'],json.dumps(ctx))
            self.assertIsNone(v2.owner_launch_context(old,{**env,v2.REQUEST_FLAG:'false'},now))
            for key,val in [('GITHUB_ACTOR_ID','1'),('GITHUB_RUN_ATTEMPT','2'),('GITHUB_RUN_NUMBER','124'),('GITHUB_REF_PROTECTED','false'),
                            ('GITHUB_TRIGGERING_ACTOR','different'),('GITHUB_WORKFLOW_SHA','f'*40),
                            ('GITHUB_EVENT_NAME','schedule'),('GITHUB_REPOSITORY_ID','1'),('ALFA_RESET_PRIOR_RUNTIME_SHA','f'*40)]:
                self.assertEqual(v2.owner_launch_context(old,{**env,key:val},now)['mode'],'REFUSED',key)
            self.assertEqual(v2.owner_launch_context(old,env,now+1001)['mode'],'REFUSED')
            bad=deepcopy(payload);bad['sender']['id']=1;path.write_text(json.dumps(bad))
            self.assertEqual(v2.owner_launch_context(old,env,now)['mode'],'REFUSED')
            path.write_text(json.dumps(payload))
            bad=deepcopy(payload);bad['inputs'][v2.INPUT]=json.dumps({**permit,'old_proof':{'decision_count':11}})
            path.write_text(json.dumps(bad));self.assertEqual(v2.owner_launch_context(old,env,now)['mode'],'REFUSED')
            path.write_text(json.dumps(payload))
            failed=v2.force_hold(old,ctx,dict(code_build_sha=m['code_build_sha'],prior_runtime_sha=m['prior_runtime_sha']),'SOURCE_NOT_STORED')
            self.assertEqual(failed[v2.KEY]['status'],'HOLD');self.assertTrue(failed[v2.KEY]['permit_consumed'])
            self.assertFalse(failed[v2.KEY]['new_epoch_started']);self.assertEqual(v2.continuation_context(failed),{'mode':'HOLD'})
            self.assertEqual(v2.owner_launch_context(failed,env,now)['mode'],'REFUSED')
            self.assertEqual(v2._old_root(failed),old_before)
            self.assertEqual(old,old_before)
    def test_missing_journal_failure_marker_permanently_denies_and_cleans(self):
        from test_native_dna_ab_source_replay import SourceReplayTests
        old,_,_=self.setup_generated_old();now=1800000000000;m=source(50,now)
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);SourceReplayTests().cfg(root)
            _,_,env,_=self.provider(tmp,m,now);os.environ.update(env)
            broken={**old,'v2_launch_refusal':dict(status='HOLD_PRIOR_CHAIN',continuity_broken=True)}
            self.assertEqual(v2.owner_launch_context(broken,env,now)['mode'],'REFUSED')
            self.assertEqual(v2.continuation_context(broken),{'mode':'HOLD'})
            for name in (src.SOURCE_NAME,src.META_NAME):(root/'alfa-private'/name).write_text('GENERATED_ONLY')
            os.environ[v2.REQUEST_FLAG]='false'
            state={}
            with patch('subprocess.run',side_effect=AssertionError('must not replay')):
                src.after_stage(None,root/'stage',state,{src.RUNTIME_KEY:broken})
            self.assertEqual(state[src.RUNTIME_KEY],broken)
            self.assertFalse((root/'alfa-private'/src.SOURCE_NAME).exists())
            self.assertFalse((root/'alfa-private'/src.META_NAME).exists())
            os.environ[v2.REQUEST_FLAG]='true'
            self.assertEqual(v2.owner_launch_context(state[src.RUNTIME_KEY],env,now)['mode'],'REFUSED')
    def test_permitted_missing_prior_consumes_and_cleans_without_replay(self):
        from test_native_dna_ab_source_replay import SourceReplayTests
        old,_,_=self.setup_generated_old();now=1800000000000;m=source(50,now)
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);SourceReplayTests().cfg(root)
            permit,_,env,_=self.provider(tmp,m,now);os.environ.update(env)
            ctx=self.legacy_fixture_context(old,permit,env,now)
            for name in (src.SOURCE_NAME,src.META_NAME):(root/'alfa-private'/name).write_text('GENERATED_ONLY')
            meta={**m,'status':'SOURCE_STORED_EPHEMERAL'}
            state={'main_summary':{'decision_audit':{'native_dna_ab_source':meta},'primary_depth_final_gate':{'status':'OBSERVED'}}}
            with patch.object(v2,'owner_launch_context',return_value=ctx),patch('subprocess.run',side_effect=AssertionError('no prior: must not replay')):
                src.after_stage(None,root/'stage',state,{src.RUNTIME_KEY:old})
            failed=state[src.RUNTIME_KEY][v2.KEY]
            self.assertEqual(failed['status'],'HOLD');self.assertTrue(failed['permit_consumed'])
            self.assertFalse(failed['new_epoch_started'])
            self.assertEqual(v2._old_root(state[src.RUNTIME_KEY]),old)
            self.assertFalse((root/'alfa-private'/src.SOURCE_NAME).exists())
            self.assertFalse((root/'alfa-private'/src.META_NAME).exists())
            self.assertEqual(v2.continuation_context(state[src.RUNTIME_KEY]),{'mode':'HOLD'})
    def test_distinct_three_ready_global_dedup_and_permanent_hold(self):
        old,rows,excluded=self.setup_generated_old();now=1800000000000;m=source(50,now)
        old_before=deepcopy(old)
        with TemporaryDirectory() as tmp:
            permit,_,env,_=self.provider(tmp,m,now)
            ctx=self.legacy_fixture_context(old,permit,env,now)
            current=old
            for i in range(3):
                meta=source(50+i,now+120000*i)
                # Exact native V2 bounded helper; generated summary is pinned
                # to that synthetic clock and has the required native scope.
                cache=dict(mode='PAPER_SEPARATE_ACCOUNT',strategy_version='V1712_TWO_RISK_SLOTS',asof_ts=meta['asof_ts'])
                a=dict(cycles=i,last_summary=cache);b=dict(cycles=i+1,last_summary=deepcopy(cache))
                d=nr.make_model_book_delta(a,b,meta['code_build_sha'],meta['prior_runtime_sha'],
                    source_frame_sha256=meta['frame_sha256'],nominal_asof=meta['asof_ts'],cache_contract=nr.PROJECTED_CACHE_CONTRACT)
                self.assertEqual(d['status'],nr.PROJECTED_READY,d)
                r=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=meta['asof_ts'],
                    records=[event(1),event(99),event(20+i)],terminal_updates=[],model_delta=d,
                    depth_a_status='EXACT_ACTUAL_WALL_PROOF',depth_b_status='B_NO_FINAL_ATTEMPT',
                    actual_depth_report_sha256=meta['actual_depth_report_sha256'])
                current=v2.append(current,r,meta,ctx)
                j=current[v2.KEY]
                self.assertEqual(j['consecutive_ready'],i+1);self.assertEqual(j['three_cycle_ready'],i==2)
                self.assertEqual(j['decision_count'],i+1);self.assertEqual(j['duplicate_events_this_cycle'],1)
                self.assertEqual(j['inherited_event_exclusions_this_cycle'],1);self.assertEqual(j['paired_complete'],0)
                self.assertEqual(v2._old_root(current),old_before)
                self.assertEqual(j['decisions'][0]['previous_sha256'],old['head_sha256'])
                ctx=v2.continuation_context(current);self.assertEqual(ctx['mode'],'CONTINUE')
            # A malformed/expired closed legacy request must not overwrite
            # the protected current journal or run a detached replay.
            with patch.dict(os.environ,env),patch('time.time_ns',return_value=(now+1001)*1000000),patch('subprocess.run',side_effect=AssertionError('legacy must not replay')):
                invalid_state={}
                src.after_stage(None,Path(tmp)/'stage',invalid_state,{src.RUNTIME_KEY:current})
                self.assertEqual(invalid_state[src.RUNTIME_KEY],current)
            with self.assertRaises(ValueError):v2.append(current,r,meta,ctx) # repeated same actual source
            next_meta=source(53,now+360000)
            held=v2.append(current,dict(status='HOLD',reason='NATIVE_B_DEPTH_TIMING_UNKNOWN'),next_meta,ctx)
            self.assertEqual(held[v2.KEY]['consecutive_ready'],0);self.assertFalse(held[v2.KEY]['three_cycle_ready'])
            self.assertEqual(held[v2.KEY]['decisions'],current[v2.KEY]['decisions'])
            self.assertEqual(v2.continuation_context(held),{'mode':'HOLD'})
            self.assertEqual(v2._old_root(held),old_before)
    def test_owner_context_native_first_frame_and_parent_stage_no_extra_market(self):
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import test_alfa_runtime as stock
        from test_market_diagnostics import _series
        from test_native_dna_ab_source_replay import SourceReplayTests
        from mexc_storage_v1716 import archival_cycle
        from types import SimpleNamespace
        old,_,_=self.setup_generated_old()
        now=stock.DepthLastScheduleTests.NOW
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);SourceReplayTests().cfg(root)
            permit,_,env,_=self.provider(tmp,source(50,now),now)
            os.environ.update(env);os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),('Min1','Min5','Min15','Min60'),_series(now,100.)):
                rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                row[key]=rs;row.setdefault('_potential_series',{})[tf]=rs
            helper=stock.TwoRiskSlotsTests();helper.p=p;helper.NOW=now
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                signal_id='FIXTURE_READY_MARKET',signal_event_key='LINK_USDT:1:EVENT:999992',
                signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,target_kind='DETECTOR',
                spread_cost_rate=.0004,rank_score=90.,score=90.,bid=99.99,ask=100.,price=100.)
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow');inputs['LINK_USDT']['_alpha_candidates']=[raw]
            prior=dict(_v168_asof=now,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
            prior[p.paper_session.KEY]={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':now-60000,
                'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            original_prior=deepcopy(prior);original_old=deepcopy(old);n_calls=len(calls)
            capture=src.before(state,inputs,flow,[],True)
            self.assertEqual(capture['status'],'PREPARED')
            book=deepcopy(prior)
            @archival_cycle
            def native_a():return p.update(sc,book,state,inputs,[],allow_new=True,flow=flow)
            summary=native_a();src.finish(capture,prior,summary);replay._persist_shape(book)
            meta=summary['decision_audit']['native_dna_ab_source'];actual_depth=summary['primary_depth_final_gate']
            baseline=summary['decision_audit']['native_dna_ab_receipts']
            frame,error=src.load_exact(root/'alfa-private',meta,prior,baseline);self.assertIsNone(error)
            self.assertEqual(v2.owner_launch_context(old,os.environ,now)['reason'],'V2_PERMIT_ALREADY_USED')
            context=self.legacy_fixture_context(old,permit,os.environ,now)
            report=replay.evaluate(frame,prior,book,baseline,meta,old,now,actual_depth,v2_context=context)
            self.assertEqual(report['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',report)
            self.assertEqual(report['model_continuity_status'],nr.PROJECTED_READY)
            self.assertTrue(report['model_genesis']);self.assertEqual(len(calls),n_calls)
            # Real native evaluation above; only subprocess transport is
            # replaced to keep the generated history/provenance fixture local.
            result={**report,'source_prior_runtime_sha':meta['prior_runtime_sha'],'source_frame_sha256':meta['frame_sha256']}
            observed_state={'main_summary':summary};summary_before=deepcopy(summary);book_before=deepcopy(book)
            def transport(args,**kw):
                self.assertEqual(args[-1],'--v2-owner-context')
                self.assertEqual(json.loads(kw['input']),context)
                self.assertEqual(kw['timeout'],8)
                return SimpleNamespace(stdout=json.dumps(result).encode())
            with patch.object(v2,'owner_launch_context',return_value=context),patch('subprocess.run',side_effect=transport):
                src.after_stage(root/'prior',root/'stage',observed_state,{src.RUNTIME_KEY:old})
            self.assertEqual(observed_state[src.RUNTIME_KEY][v2.KEY]['status'],'READY')
            self.assertEqual(observed_state[src.RUNTIME_KEY][v2.KEY]['consecutive_ready'],1)
            self.assertEqual(v2._old_root(observed_state[src.RUNTIME_KEY]),original_old)
            self.assertEqual(observed_state['main_summary'],summary_before);self.assertEqual(book,book_before)
            self.assertEqual(prior,original_prior);self.assertEqual(len(calls),n_calls);self.assertEqual(old,original_old)
            self.assertFalse((root/'alfa-private'/src.SOURCE_NAME).exists())
            self.assertFalse((root/'alfa-private'/src.META_NAME).exists())
    def test_actual_history_scope_not_assumed_from_generated_rows(self):
        old,_=old_fixture()
        with self.assertRaises(ValueError):v2._historical(old)
if __name__=='__main__':unittest.main()
