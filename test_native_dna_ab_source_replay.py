"""Source/replay tests on existing generated native market fixture, no network."""
from copy import deepcopy
import json,os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import alfa_native_dna_ab_source as src
import alfa_native_dna_ab_post_persist as replay

class SourceReplayTests(unittest.TestCase):
    def cfg(self,root):
        import alfa_runtime
        alfa_runtime._paper_environment()
        os.environ.update(RUNNER_TEMP=str(root),GITHUB_SHA='a'*40,ALFA_RESET_PRIOR_RUNTIME_SHA='b'*40)
        os.environ[src.FLAG]='true'
        (root/'alfa-private').mkdir()

    def test_exact_ephemeral_source_and_chain(self):
        with TemporaryDirectory() as tmp,patch.dict(os.environ):
            root=Path(tmp);self.cfg(root)
            state={'updated_ts':1798182972160,'instruments':[{'symbol':'APT_USDT','price':.35}]}
            inputs={'APT_USDT':{'raw':[1,2]}};flow={};prior={'existing_order':{'phase':'PENDING_LIMIT'}}
            original=deepcopy(prior)
            capture=src.before(state,inputs,flow,[],True)
            self.assertEqual(capture['status'],'PREPARED')
            inputs['APT_USDT']['raw'].append(99)
            receipt={'asof_ts':state['updated_ts'],'records':[]}
            summary={'decision_audit':{'native_dna_ab_receipts':receipt}}
            src.finish(capture,prior,summary)
            self.assertEqual(prior,original)
            meta=summary['decision_audit']['native_dna_ab_source']
            self.assertEqual(meta['status'],'SOURCE_STORED_EPHEMERAL')
            local=root/'alfa-private'
            frame,error=src.load_exact(local,meta,prior,receipt)
            self.assertIsNone(error);self.assertEqual(frame['inputs']['APT_USDT']['raw'],[1,2])
            self.assertNotIn('existing_order', (local/src.SOURCE_NAME).read_text())
            self.assertEqual(src.load_exact(local,meta,{'changed':True},receipt)[1],'PRIOR_BOOK_DIGEST_MISMATCH')
            self.assertEqual(src.load_exact(local,meta,prior,{'changed':True})[1],'BASELINE_DIGEST_MISMATCH')
            event={'event_sha256':'c'*64,'paired_complete':False,'terminal_status':'NOT_EVALUATED'}
            result={'status':'OBSERVED_NATIVE_PAIRED_DECISIONS','asof_ts':state['updated_ts'],'records':[event]}
            j=src.append_decisions(None,result,meta)
            self.assertEqual(j['decision_count'],1);self.assertEqual(j['paired_complete'],0)
            j2=src.append_decisions(j,result,meta)
            self.assertEqual(j2['head_sha256'],j['head_sha256']);self.assertEqual(j2['duplicate_events_this_cycle'],1)
            corrupt=deepcopy(j);corrupt['decisions'][0]['decision']['paired_complete']=True
            with self.assertRaisesRegex(ValueError,'DIGEST'):src.append_decisions(corrupt,result,meta)
    def test_failed_epoch_diagnostic_is_not_continuation(self):
        meta=dict(asof_ts=100,frame_sha256='a'*64,prior_book_sha256='b'*64,baseline_receipt_sha256='c'*64,code_build_sha='d'*40,prior_runtime_sha='e'*40)
        event=dict(event_sha256='f'*64,paired_complete=False,terminal_status='NOT_EVALUATED')
        first=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=100,records=[event],
            model_epoch_started=True,model_delta=dict(status='UNKNOWN',reason='DELTA_RAW_SOURCE_SHAPE'))
        old=src.append_decisions(None,first,meta)
        self.assertEqual(old['decision_count'],1);self.assertIsNone(old['model_delta'])
        meta2={**meta,'asof_ts':200}
        diag=dict(version='DNA_DELTA_PRIVACY_DIAG_V1',status='READY_EXACT_MODEL_DELTA',reason=None,
            privacy_diagnostic=None,asof_ts=200,frame_sha256=meta2['frame_sha256'],
            code_build_sha=meta2['code_build_sha'],prior_runtime_sha=meta2['prior_runtime_sha'],
            historic_continuity_restored=False)
        result=dict(status='HOLD',reason='ORIGINAL_B_CONTINUITY_UNRECOVERABLE',continuity_privacy_diagnostic=diag)
        nextj=src.append_decisions(old,result,meta2)
        self.assertEqual(nextj['continuity_privacy_diagnostic'],diag)
        self.assertEqual(nextj['head_sha256'],old['head_sha256'])
        self.assertEqual(nextj['decisions'],old['decisions'])
        self.assertEqual(nextj['model_failure'],'DELTA_RAW_SOURCE_SHAPE')
        self.assertEqual(nextj['paired_complete'],0);self.assertIsNone(nextj['model_delta'])
        self.assertEqual(nextj['model_continuity_status'],'MODEL_CONTINUITY_HOLD')
        j3=src.append_decisions(nextj,dict(status='HOLD',reason='MODEL_CONTINUITY_HOLD'),{**meta2,'asof_ts':300})
        self.assertEqual(j3['continuity_privacy_diagnostic'],diag)

    def test_cap_diagnostic_preserves_failed_epoch_and_original_receipt(self):
        meta=dict(asof_ts=100,frame_sha256='a'*64,prior_book_sha256='b'*64,baseline_receipt_sha256='c'*64,code_build_sha='d'*40,prior_runtime_sha='e'*40)
        first=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=100,records=[
            dict(event_sha256='f'*64,paired_complete=False,terminal_status='NOT_EVALUATED')],
            model_epoch_started=True,model_delta=dict(status='UNKNOWN',reason='DELTA_RAW_SOURCE_SHAPE'))
        old=src.append_decisions(None,first,meta)
        meta2={**meta,'asof_ts':200}
        privacy=dict(version='DNA_DELTA_PRIVACY_DIAG_V1',status='UNKNOWN',reason='DELTA_OP_CAP',
            privacy_diagnostic=None,asof_ts=200,frame_sha256=meta2['frame_sha256'],code_build_sha=meta2['code_build_sha'],
            prior_runtime_sha=meta2['prior_runtime_sha'],historic_continuity_restored=False)
        blocked=src.append_decisions(old,dict(status='HOLD',continuity_privacy_diagnostic=privacy),meta2)
        meta3={**meta,'asof_ts':300}
        cap=dict(version='DNA_DELTA_CAP_DIAG_V1',status='READY_EXACT_MODEL_DELTA',reason=None,
            privacy_diagnostic=None,asof_ts=300,frame_sha256=meta3['frame_sha256'],code_build_sha=meta3['code_build_sha'],
            prior_runtime_sha=meta3['prior_runtime_sha'],historic_continuity_restored=False,
            operation_diagnostic=dict(observed_operations=24,histogram={'DISPLAY_NATIVE_RECEIPTS':24},cap_class=None,
                compacted_display_rows=24,prefix_only=False))
        result=dict(status='HOLD',reason='ORIGINAL_B_CONTINUITY_UNRECOVERABLE',continuity_cap_diagnostic=cap)
        got=src.append_decisions(blocked,result,meta3)
        self.assertEqual(got['continuity_privacy_diagnostic'],privacy)
        self.assertEqual(got['continuity_cap_diagnostic'],cap)
        self.assertEqual(got['head_sha256'],old['head_sha256'])
        self.assertEqual(got['decisions'],old['decisions'])
        self.assertEqual(got['model_failure'],'DELTA_RAW_SOURCE_SHAPE')
        self.assertIsNone(got['model_delta']);self.assertEqual(got['paired_complete'],0)
        malformed=deepcopy(cap);malformed['operation_diagnostic']['histogram']={'RAW_PRIVATE_PATH':24}
        self.assertIsNone(src.append_decisions(blocked,dict(status='HOLD',continuity_cap_diagnostic=malformed),meta3)['continuity_cap_diagnostic'])
        self.assertEqual(src.append_decisions(got,dict(status='HOLD',continuity_cap_diagnostic=malformed),meta3)['continuity_cap_diagnostic'],cap)

    def test_strict_actual_wall_proof_and_b_divergence_unknown(self):
        import alfa_primary_depth_gate as gate
        import test_native_dna_ab_receipts as rf
        from mexc_microstructure_v164 import REST_DEPTH_LAYOUT
        c=rf.candidate();now=rf.NOW
        snapshot=dict(symbol=c['symbol'],depth_ts=now-1500,depth_received_ts=now-500,
            depth_layout=REST_DEPTH_LAYOUT,best_bid=.3532,best_ask=.3533)
        proof=gate.check(c,snapshot,now,now+500)
        self.assertEqual(proof['status'],'PASS');self.assertEqual(proof['age_ms'],2000)
        def report_for(proof):
            p={**c,'primary_depth_admission':{**proof,'attempt_ordinal':1}}
            return gate.report([p],[p] if proof['status']=='PASS' else [])
        report=report_for(proof)
        a=replay._DepthWallReplay(report,False,{},None,None,[])
        # Frozen replay actual_ms is nominal, but proof is exact real check.
        self.assertEqual(a.check(c,snapshot,now,now)['checked_ms'],now+500)
        a.finish({'primary_depth_final_gate':report})
        stale=gate.check(c,snapshot,now,now+501)
        self.assertEqual(stale['status'],'STALE')
        st=report_for(stale)
        aa=replay._DepthWallReplay(st,False,{},None,None,[])
        self.assertEqual(aa.check(c,snapshot,now,now)['status'],'STALE')
        aa.finish({'primary_depth_final_gate':st})
        before=[dict(depth_input_sha256='a'*64,depth_output_sha256='b'*64,depth_after_sha256='c'*64,event_sha256='d'*64)]
        b=replay._DepthWallReplay(report,True,{'cycles':1},{'cycles':1},before,before)
        self.assertEqual(b.check(c,snapshot,now,now)['age_ms'],2000)
        b.finish({'primary_depth_final_gate':report})
        novel=rf.candidate(event=5993943)
        for prior,screens,variant in (({'cycles':2},before,c),({'cycles':1},[],c),({'cycles':1},before,novel)):
            bad=replay._DepthWallReplay(report,True,prior,{'cycles':1},before,screens)
            self.assertEqual(bad.check(variant,snapshot,now,now)['status'],'UNKNOWN')
            with self.assertRaisesRegex(ValueError,'NATIVE_B_DEPTH_TIMING_UNKNOWN'):
                bad.finish({'primary_depth_final_gate':report})
        no_attempt=replay._DepthWallReplay(report,True,{'cycles':2},{'cycles':1},before,[])
        no_attempt.finish({'primary_depth_final_gate':gate.report([],[])})
        incomplete={**report,'status':'INCOMPLETE'}
        with self.assertRaisesRegex(ValueError,'NATIVE_A_DEPTH_RECEIPT_INCOMPLETE'):
            replay._DepthWallReplay(incomplete,False,{},None,None,[])
        wrong=replay._DepthWallReplay(report,False,{},None,None,[])
        self.assertEqual(wrong.check(c,{**snapshot,'depth_ts':now-1501},now,now)['status'],'UNKNOWN')
        with self.assertRaisesRegex(ValueError,'NATIVE_A_DEPTH_PROOF_MISMATCH'):
            wrong.finish({'primary_depth_final_gate':report})

    def test_explicit_prospective_epoch_old_chain_global_dedup_three_ready(self):
        import alfa_dna_native_replay_receipts as native
        meta=dict(asof_ts=100,frame_sha256='a'*64,prior_book_sha256='b'*64,baseline_receipt_sha256='c'*64,
                  code_build_sha='d'*40,prior_runtime_sha='e'*40,actual_depth_report_sha256='f'*64)
        old_event={'event_sha256':'1'*64,'actual_paper_placement':None,'hypothetical_b_placement':None,
                   'paired_complete':False,'terminal_status':'NOT_EVALUATED'}
        old=src.append_decisions(None,dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=100,records=[old_event],
            model_epoch_started=True,model_delta=dict(status='UNKNOWN',reason='DELTA_RAW_SOURCE_SHAPE')),meta)
        meta2={**meta,'asof_ts':200}
        privacy=dict(version='DNA_DELTA_PRIVACY_DIAG_V1',status='UNKNOWN',reason='DELTA_OP_CAP',privacy_diagnostic=None,
            asof_ts=200,frame_sha256=meta2['frame_sha256'],code_build_sha=meta2['code_build_sha'],
            prior_runtime_sha=meta2['prior_runtime_sha'],historic_continuity_restored=False)
        old=src.append_decisions(old,dict(status='HOLD',continuity_privacy_diagnostic=privacy),meta2)
        meta3={**meta,'asof_ts':300}
        cap=dict(version='DNA_DELTA_CAP_DIAG_V1',status='READY_EXACT_MODEL_DELTA',reason=None,privacy_diagnostic=None,
            asof_ts=300,frame_sha256=meta3['frame_sha256'],code_build_sha=meta3['code_build_sha'],
            prior_runtime_sha=meta3['prior_runtime_sha'],historic_continuity_restored=False,
            operation_diagnostic=dict(observed_operations=39,histogram={'DISPLAY_OTHER':39},cap_class=None,compacted_display_rows=1,prefix_only=False))
        old=src.append_decisions(old,dict(status='HOLD',continuity_cap_diagnostic=cap),meta3)
        old_copy=deepcopy(old)
        opts={k:cap[k] for k in ('asof_ts','frame_sha256','code_build_sha','prior_runtime_sha')}
        with patch.object(src,'CENSOR_OLD_HEAD',old['head_sha256']),patch.object(src,'CENSOR_OLD_COUNT',1),patch.object(src,'CENSOR_CAP_PROOF',opts):
            # A sealed fresh attempt whose A proof fails before transition is
            # explicitly retained and cannot silently start on next cycle.
            import alfa_primary_depth_gate as depth_gate
            from types import SimpleNamespace
            with TemporaryDirectory() as tmp,patch.dict(os.environ):
                root=Path(tmp);self.cfg(root)
                am={**meta,'asof_ts':350,'status':'SOURCE_STORED_EPHEMERAL'}
                state={'main_summary':{'decision_audit':{'native_dna_ab_source':am},'primary_depth_final_gate':depth_gate.report([],[])}}
                output=dict(version=replay.VERSION,status='HOLD',reason='NATIVE_A_DEPTH_PROOF_MISMATCH',
                    source_prior_runtime_sha=am['prior_runtime_sha'],source_frame_sha256=am['frame_sha256'])
                with patch('subprocess.run',return_value=SimpleNamespace(stdout=json.dumps(output).encode())):
                    src.after_stage(root/'prior',root/'stage',state,{src.RUNTIME_KEY:old})
                attempted=state[src.RUNTIME_KEY]
                self.assertEqual(attempted['head_sha256'],old['head_sha256'])
                self.assertEqual(attempted['prospective_epoch_attempt']['reason'],'PROSPECTIVE_EPOCH_DEPTH_UNKNOWN')
                self.assertIsNone(src.prospective_epoch_transition(attempted,{**meta,'asof_ts':400},0,'9'*64,[]))
            current=old
            inherited_event={**old_event,'event_sha256':'9'*64}
            for i in range(3):
                m={**meta,'asof_ts':400+100*i,'frame_sha256':str(i+3)*64,'prior_runtime_sha':str(i+5)*40}
                marker=src.prospective_epoch_transition(current,m,1,'9'*64,['9'*64]) if i==0 else None
                if i==0:self.assertIsNotNone(marker)
                event={**old_event,'event_sha256':str(i+4)*64}
                d=native.make_model_book_delta({'cycles':i},{'cycles':i+1},m['code_build_sha'],m['prior_runtime_sha'],
                    source_frame_sha256=m['frame_sha256'],nominal_asof=m['asof_ts'])
                result=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=m['asof_ts'],records=[old_event,inherited_event,event],
                    model_epoch_started=True,model_genesis=i==0,model_delta=d,depth_a_status='EXACT_ACTUAL_WALL_PROOF',
                    depth_b_status='B_NO_FINAL_ATTEMPT',actual_depth_report_sha256=m['actual_depth_report_sha256'])
                if marker is not None:result['model_epoch_transition']=marker
                current=src.append_decisions(current,result,m)
                self.assertEqual(current['decisions'][0],old_copy['decisions'][0])
                self.assertEqual(current['decision_count'],i+2)
                self.assertEqual(current['censored_old_decision_count'],1)
                self.assertEqual(current['prospective_decision_count'],i+1)
                self.assertEqual(current['duplicate_events_this_cycle'],1)
                self.assertEqual(current['inherited_event_exclusions_this_cycle'],1)
                self.assertEqual(current['paired_complete'],0)
                self.assertEqual(current['prospective_consecutive_ready'],i+1)
                self.assertEqual(current['prospective_three_cycle_ready'],i==2)
                self.assertEqual(len(src.active_epoch_rows(current)),i+1)
                self.assertIsNone(src.prospective_epoch_transition(current,m,0,'9'*64,[]))
            self.assertEqual(old,old_copy)
            # Old censored ID cannot become a future no-admission outcome.
            m={**meta,'asof_ts':800,'frame_sha256':'8'*64,'prior_runtime_sha':'8'*40}
            d=native.make_model_book_delta({'cycles':3},{'cycles':4},m['code_build_sha'],m['prior_runtime_sha'],
                source_frame_sha256=m['frame_sha256'],nominal_asof=m['asof_ts'])
            bad=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=800,records=[],model_epoch_started=True,model_delta=d,
                depth_a_status='EXACT_ACTUAL_WALL_PROOF',depth_b_status='B_NO_FINAL_ATTEMPT',
                actual_depth_report_sha256=m['actual_depth_report_sha256'],terminal_updates=[
                    dict(event_sha256=old_event['event_sha256'],arm='A',observed_asof_ts=800,
                        outcome=dict(status='NO_ADMISSION_AT_FROZEN_DECISION',terminal=True,cost_complete=True,net_usdt=None,opportunity_net_usdt=0.))])
            with self.assertRaisesRegex(ValueError,'CENSORED_TERMINAL_ATTEMPT'):src.append_decisions(current,bad,m)
            self.assertEqual(src.append_decisions(current,dict(status='HOLD',reason='MODEL_CONTINUITY_HOLD'),m)['prospective_consecutive_ready'],0)
            # Normal active-epoch delta failure retains its actual bounded
            # count/class evidence, unlike the lost historical third frame.
            operation=dict(observed_operations=301,histogram={'DISPLAY_OTHER':270,'NATIVE_ACTIVE':31},
                cap_class='DISPLAY_OTHER',compacted_display_rows=2,prefix_only=False)
            failed=dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=800,records=[{**old_event,'event_sha256':'a'*64}],
                model_epoch_started=True,model_delta=dict(status='UNKNOWN',reason='DELTA_OP_CAP',
                    operation_diagnostic=operation))
            broken=src.append_decisions(current,failed,m)
            self.assertEqual(broken['prospective_consecutive_ready'],0)
            self.assertEqual(broken['decisions'],current['decisions'])
            self.assertEqual(broken['model_delta'],current['model_delta'])
            rec=broken['model_failure_receipts'][-1]
            self.assertEqual(broken['model_failure_receipts'][:-1],current['model_failure_receipts'])
            self.assertEqual(rec['operation_diagnostic'],operation)
            self.assertEqual(rec['observed_minimum_operations'],301)
            self.assertEqual(rec['diagnostic_status'],'OBSERVED_SANITIZED')
            self.assertFalse(rec['failed_model_state_available'])
            held=src.append_decisions(broken,dict(status='HOLD',reason='MODEL_CONTINUITY_HOLD'),{**m,'asof_ts':900})
            self.assertEqual(held['model_failure_receipts'],broken['model_failure_receipts'])
            hostile=deepcopy(failed)
            hostile['model_delta']['operation_diagnostic']['histogram']={'RAW_SECRET_PATH':301}
            sanitized=src.append_decisions(current,hostile,m)['model_failure_receipts'][-1]
            self.assertIsNone(sanitized['operation_diagnostic'])
            self.assertEqual(sanitized['observed_minimum_operations'],257)
            self.assertNotIn('RAW_SECRET_PATH',str(sanitized))


    def test_v2_nonzero_successive_native_preexisting_limit_lifecycle(self):
        """Existing generated native LIMIT, never a new dry-run admission.

        Owned B starts with pre-existing fixture order from native admission.
        Actual source A is flat, allow_new=False for all three controlled
        frames; native B management and V1/V2 reconstruction are compared
        byte-exactly. This is a nonzero state-restore test, not an experiment
        result, actual trade, new epoch or forced current admission.
        """
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import alfa_dna_native_replay_receipts as nr
        import test_alfa_runtime as stock
        from test_dna_native_replay_receipts import NativeReplayReceiptTests
        from mexc_storage_v1716 import archival_cycle
        seed=NativeReplayReceiptTests(methodName='runTest')
        with TemporaryDirectory() as tmp,patch.dict(os.environ):
            root=Path(tmp);self.cfg(root)
            # One common actual native flat warm-up, then exact ordered
            # clone BEFORE constructing the pre-existing native fixture LIMIT.
            import alfa_runtime
            warm_now=stock.TwoRiskSlotsTests.NOW-120000
            common={'_v168_asof':warm_now,'_v167_slots':[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS],
                'last_run_ts':warm_now-120000}
            common[p.paper_session.KEY]={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':warm_now-60000,
                'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            calls=[]
            def fetch(url):calls.append(url);return stock.fixture(url)
            with patch('time.time',return_value=warm_now/1000),patch('time.time_ns',return_value=warm_now*1000000):
                warm=sc.run_scan(fetcher=fetch,now_ms=warm_now,memory={},apply_locks=False,primary_profit=True)
                inp=warm.pop('_v164_inputs');fl=warm.pop('_v164_flow')
                @archival_cycle
                def initialize():return p.update(sc,common,warm,inp,[],allow_new=False,flow=fl)
                warm_summary=initialize();replay._persist_shape(common)
            self.assertEqual(p.positions(common),[])
            self.assertIn('v180_failure_cutoffs',common)
            common_hash=nr._ordered_hash(common)
            seed.setUp()
            try:
                seed.book=deepcopy(common);seed.fx.book=seed.book
                seed.book['_v168_asof']=seed.now
                prior_a,admission=seed.native_admission('LIMIT')
                prior_b=deepcopy(seed.book)
                placed=admission['identity']['placed_ts'];expires=admission['expires_ts']
            finally:seed.doCleanups()
            self.assertEqual(nr._ordered_hash(common),common_hash)
            self.assertEqual(admission['phase'],'PENDING_LIMIT')
            self.assertGreater(expires,placed)
            self.assertEqual(len(p.positions(prior_a)),0)
            self.assertEqual(len(p.positions(prior_b)),1)
            slot=p.slot(admission['identity']['symbol'])
            self.assertEqual(prior_b[slot+'_active']['expires_ts'],expires)
            self.assertEqual([k for k in prior_a if k in prior_b],[k for k in prior_b if k in prior_a])
            alfa_runtime._paper_environment()
            os.environ.update(RUNNER_TEMP=str(root),GITHUB_SHA='a'*40,ALFA_PRIMARY_DEPTH_LAST='true')
            os.environ[src.FLAG]='true'
            os.environ.pop('GITHUB_RUN_ID',None)
            previous_projected=None;ops=[];states=[]
            # Two real native management steps before native TTL expiry,
            # third after expiry. Existing generated stock M1 prices supply
            # chronological bar evidence; no fabricated fill/PnL.
            times=(placed+120000,placed+240000,expires+60000)
            for i,now in enumerate(times):
                if i:
                    for name in (src.SOURCE_NAME,src.META_NAME):(root/'alfa-private'/name).unlink()
                os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA']=str(i+2)*40
                with patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
                    state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
                    inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
                    n_calls=len(calls);actual=deepcopy(prior_a)
                    cap=src.before(state,inputs,flow,[],False);self.assertEqual(cap['status'],'PREPARED')
                    @archival_cycle
                    def advance_a():return p.update(sc,actual,state,inputs,[],allow_new=False,flow=flow)
                    summary=advance_a();src.finish(cap,prior_a,summary);replay._persist_shape(actual)
                    meta=summary['decision_audit']['native_dna_ab_source']
                    frame,error=src.load_exact(root/'alfa-private',meta,prior_a,summary['decision_audit']['native_dna_ab_receipts'])
                    self.assertIsNone(error);self.assertEqual(summary['primary_depth_final_gate']['attempts'],0)
                    whole=replay._arm(frame,prior_b,True,summary['primary_depth_final_gate'],prior_a,[])
                    replay._persist_shape(whole['book'])
                    self.assertEqual(whole['depth_status'],'B_NO_FINAL_ATTEMPT')
                    self.assertEqual(whole['placements']['placements'],[])
                    if previous_projected is not None:
                        restored=replay._arm(frame,previous_projected,True,summary['primary_depth_final_gate'],prior_a,[],True)
                        replay._persist_shape(restored['book'])
                        self.assertEqual(nr._json_bytes(whole['book']),nr._json_bytes(restored['book']))
                        self.assertEqual(whole['gate_rows'],restored['gate_rows'])
                        self.assertEqual(whole['placements'],restored['placements'])
                    opts=dict(source_frame_sha256=meta['frame_sha256'],nominal_asof=now)
                    # Exact native root insertion order, including every
                    # out-of-scope root, must be preserved from common warm-up.
                    def denied(k):
                        try:nr._check_key(k);nr._check_root(k)
                        except ValueError:return True
                        return False
                    x=nr._normalized_book(actual);y=nr._normalized_book(whole['book'])
                    da={k for k in x if denied(k)};db={k for k in y if denied(k)}
                    self.assertEqual(da,db)
                    self.assertTrue(all(nr._json_bytes(x[k])==nr._json_bytes(y[k]) for k in da))
                    post=[k for k in x if k in y]+[k for k in y if k not in x]
                    self.assertEqual(post,list(y))
                    self.assertTrue(all(post.index(k)==list(y).index(k) for k in da))
                    v1=nr.make_model_book_delta(actual,whole['book'],meta['code_build_sha'],meta['prior_runtime_sha'],**opts)
                    v2=nr.make_model_book_delta(actual,whole['book'],meta['code_build_sha'],meta['prior_runtime_sha'],
                        cache_contract=nr.PROJECTED_CACHE_CONTRACT,**opts)
                    self.assertEqual(v1['status'],'READY_EXACT_MODEL_DELTA',v1.get('reason'))
                    self.assertEqual(v2['status'],nr.PROJECTED_READY,v2.get('reason'))
                    self.assertGreater(v2['op_count'],0)
                    ops.append(v2['op_count'])
                    next_b=nr.restore_model_book_delta(actual,v1,meta['code_build_sha'],meta['prior_runtime_sha'],**opts)
                    previous_projected=nr.restore_model_book_delta(actual,v2,meta['code_build_sha'],meta['prior_runtime_sha'],
                        cache_contract=nr.PROJECTED_CACHE_CONTRACT,**opts)
                    self.assertEqual(nr._json_bytes(next_b),nr._json_bytes(whole['book']))
                    self.assertEqual(nr._json_bytes(previous_projected),nr._json_bytes(nr._project_regenerated_display(next_b,now)[0]))
                    self.assertEqual(v2['model_cache']['summary_sha256'],nr._ordered_hash(next_b['last_summary']))
                    active=next_b.get(slot+'_active')
                    ident=admission['identity']
                    missed=[r for r in next_b.get(slot+'_unfilled',[]) if r.get('signal_event_key')==ident['signal_event_key'] and r.get('signal_id')==ident['signal_id']]
                    closed=[r for r in next_b.get(slot+'_history',[]) if r.get('signal_event_key')==ident['signal_event_key']]
                    row=missed[0] if len(missed)==1 else None
                    exact_missed=(row is not None and all(row.get(k)==ident[k] for k in
                        ('symbol','side','placed_ts','order_type','signal_event_key','signal_id','v167_route','entry')))
                    events=[]
                    if row is not None and isinstance(row.get('eval_events'),list):
                        events=[{k:v.get(k) for k in ('step','ts','observed_at_ms')} for v in row['eval_events'] if type(v) is dict]
                    term=nr.terminal_receipt(admission,next_b,now)
                    state_rec=dict(phase=active.get('phase') if active else 'NONE',
                        processed=active.get('processed_until_ts') if active else None,
                        unfilled_count=len(missed),closed_count=len(closed),identity_matches=exact_missed,
                        reason=row.get('reason') if row else None,quality=row.get('quality') if row else None,
                        terminal_ts=row.get('ts') if row else None,placed_ts=placed,native_expiry_ts=expires,observed_ms=now,
                        terminal_record_sha256=nr._ordered_hash(row) if row else None,native_terminal_receipt_status=term.get('status'),
                        first_touch_time=row.get('first_touch_time') if row else None,first_trade_through_time=row.get('first_trade_through_time') if row else None,
                        eval_events=events,op_count_V1=v1['op_count'],op_count_V2=v2['op_count'])
                    states.append(state_rec)
                    print("V2_NATIVE_FIXTURE_OBSERVED_CHECKPOINT "+json.dumps(state_rec,separators=(',',':')))
                    self.assertEqual(len(calls),n_calls)
                    prior_a=json.loads(json.dumps(actual,ensure_ascii=False,allow_nan=False))
                    prior_b=json.loads(json.dumps(next_b,ensure_ascii=False,allow_nan=False))
            # Assert documented native outcome, not an invented TTL schedule.
            # The actual first checkpoint is the pre-existing order's native
            # cancellation; the same immutable record must survive later sources.
            first=states[0]
            self.assertEqual(first['phase'],'NONE')
            self.assertEqual(first['unfilled_count'],1)
            self.assertTrue(first['identity_matches'])
            self.assertEqual(first['closed_count'],0)
            # Exact policy termination independently observed on this unchanged
            # generated input; it is not a TTL expiry, fill or economic loss.
            self.assertEqual(first['reason'],'LIMIT_V168_POLICY_CHANGE')
            self.assertEqual(first['quality'],'ADMIN_CANCEL')
            self.assertEqual(first['terminal_ts'],placed+120000)
            self.assertEqual(first['terminal_ts'],first['observed_ms'])
            self.assertLess(first['terminal_ts'],expires)
            self.assertEqual(first['native_terminal_receipt_status'],'NATIVE_LIMIT_UNFILLED')
            self.assertEqual([e['step'] for e in first['eval_events']],['PLACED','CANCEL:LIMIT_V168_POLICY_CHANGE'])
            self.assertEqual([e['ts'] for e in first['eval_events']],[placed,first['terminal_ts']])
            self.assertTrue(first['terminal_record_sha256'])
            for x in states[1:]:
                self.assertEqual(x['phase'],'NONE');self.assertEqual(x['unfilled_count'],1)
                self.assertEqual(x['closed_count'],0);self.assertTrue(x['identity_matches'])
                self.assertEqual(x['terminal_record_sha256'],first['terminal_record_sha256'])
                self.assertEqual(x['reason'],first['reason']);self.assertEqual(x['terminal_ts'],first['terminal_ts'])
                self.assertEqual(x['native_terminal_receipt_status'],'NATIVE_LIMIT_UNFILLED')
                self.assertEqual(x['eval_events'],first['eval_events'])
            self.assertEqual(nr.DELTA_MAX_OPS,256);self.assertEqual(nr.DELTA_MAX_BYTES,65536)
            print("V2_NONZERO_NATIVE_SUCCESSIVE ops="+str(ops)+" lifecycle="+str([x['phase'] for x in states])+
                " native_terminal_reason="+str(states[-1]['reason'])+
                " exact_v1_and_v2_restored_full_bytes=true actual_placements=0 terminal_pairs=0 generated_preexisting_fixture_only")

    def test_off_no_extra_file_and_capture_cap(self):
        with TemporaryDirectory() as tmp,patch.dict(os.environ):
            root=Path(tmp);self.cfg(root)
            os.environ[src.FLAG]='false'
            self.assertIsNone(src.before({}, {},{},[],True))
            self.assertEqual(list((root/'alfa-private').iterdir()),[])
            os.environ[src.FLAG]='true'
            with patch.object(src,'MAX_FRAME_BYTES',1):
                c=src.before({'updated_ts':1},{},{},[],True)
            self.assertEqual(c['reason'],'FRAME_CAP')

    def test_stage_timeout_fail_open_preserves_native_state(self):
        import subprocess
        with TemporaryDirectory() as tmp,patch.dict(os.environ):
            top=Path(tmp);self.cfg(top);local=top/'alfa-private'
            meta={'status':'SOURCE_STORED_EPHEMERAL'}
            state={'main_summary':{'trades':2,'realised_usdt':1.0,'decision_audit':{'native_dna_ab_source':meta}},'closed_history':[{'trade_id':'fixture-only'}]}
            before=deepcopy(state)
            for name in (src.SOURCE_NAME,src.META_NAME):(local/name).write_text('ephemeral')
            with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('fixture',8)):
                src.after_stage(top/'prior',top/'stage',state,{})
            journal=state.pop(src.RUNTIME_KEY)
            self.assertEqual(state,before)
            self.assertEqual(journal['last']['reason'],'DETACHED_REPLAY_TIMEOUT')
            self.assertEqual(journal['paired_complete'],0)
            self.assertFalse((local/src.SOURCE_NAME).exists());self.assertFalse((local/src.META_NAME).exists())

    def test_ordinary_run_one_staged_replay_primary_preserved(self):
        import alfa_runtime as runtime
        import mexc_paper_session_reset as reset
        import test_alfa_runtime as stock
        from ops.alfa_ledger_guard import validate_pair
        with TemporaryDirectory() as tmp,patch.dict(os.environ):
            top=Path(tmp);self.cfg(top)
            root=top/'alfa-private'/'.alfa-state'
            old=stock.LedgerRecoveryRegressionTests()
            old.seed(root)
            owner=json.loads((root/'identity.json').read_text())['instance']
            os.environ[src.FLAG]='false'
            with patch.object(reset,'RESET_INSTANCE',owner):
                runtime.run_one(root,fetcher=stock.fixture)
                os.environ['ALFA_OWNER_SESSION_RESET_V2_APPROVED']='true'
                runtime.run_one(root,fetcher=stock.fixture)
                prev=(root/'current').resolve()
                prior_state=json.loads((prev/runtime.STATE).read_text())
                prior_mem=json.loads((prev/runtime.MEMORY).read_text())
                self.assertEqual(prior_state['main_summary']['financial_session']['id'],reset.RESET_ID_V2)
                os.environ[src.FLAG]='true'
                counts=[]
                def fetch(url):
                    counts.append(url);return stock.fixture(url)
                state=runtime.run_one(root,fetcher=fetch)
            current=(root/'current').resolve()
            self.assertNotEqual(current,prev)
            self.assertTrue(prev.exists())
            self.assertEqual(json.loads((prev/runtime.STATE).read_text()),prior_state)
            self.assertEqual(json.loads((prev/runtime.MEMORY).read_text()),prior_mem)
            current_mem=json.loads((current/runtime.MEMORY).read_text())
            with patch.object(reset,'RESET_INSTANCE',owner):validate_pair(state,current_mem)
            self.assertIn('native_dna_ab_source',state['main_summary']['decision_audit'])
            self.assertEqual(state['main_summary']['decision_audit']['native_dna_ab_source']['status'],'SOURCE_STORED_EPHEMERAL')
            replay_journal=state[src.RUNTIME_KEY]
            print(f"AB_STAGE_RESULT status={replay_journal.get('status')} model={replay_journal.get('model_continuity_status')} reason={(replay_journal.get('last') or {}).get('reason')} delta_reason={replay_journal.get('model_failure')} stage_ms={replay_journal.get('stage_replay_ms')}")
            self.assertEqual(replay_journal['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',replay_journal.get('last'))
            self.assertEqual(replay_journal['model_continuity_status'],'READY_EXACT_MODEL_DELTA')
            self.assertEqual(replay_journal['paired_complete'],0)
            self.assertEqual(state['main_summary']['trades'],0)
            self.assertEqual(state['main_summary']['realised_usdt'],0)
            self.assertEqual(len(list((root/'snapshots').iterdir())),2)
            self.assertFalse((top/'alfa-private'/src.SOURCE_NAME).exists())
            self.assertFalse((top/'alfa-private'/src.META_NAME).exists())
            print(f"AB_STAGE_NATIVE status={replay_journal['status']} market_requests={len(counts)} capture_ms={state['main_summary']['decision_audit']['native_dna_ab_source']['capture_ms']}; generated fixture only")

    def test_native_stored_frame_and_detached_source_parity(self):
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import test_alfa_runtime as stock
        from test_market_diagnostics import _series
        from mexc_storage_v1716 import archival_cycle
        now=stock.DepthLastScheduleTests.NOW
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);self.cfg(root);os.environ.pop('GITHUB_RUN_ID',None)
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
                       signal_id='FIXTURE_READY_MARKET',signal_event_key='LINK_USDT:1:EVENT:999992',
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
            capture=src.before(state,inputs,flow,[],True);self.assertEqual(capture['status'],'PREPARED',capture)
            book=deepcopy(prior)
            @archival_cycle
            def native_a():
                return p.update(sc,book,state,inputs,[],allow_new=True,flow=flow)
            summary=native_a()
            self.assertGreater(summary['decision_audit']['target_count'],0)
            src.finish(capture,prior,summary)
            meta=summary['decision_audit']['native_dna_ab_source']
            frame,error=src.load_exact(root/'alfa-private',meta,prior,summary['decision_audit']['native_dna_ab_receipts'])
            self.assertIsNone(error)
            replay._persist_shape(book)
            report=replay.evaluate(frame,prior,book,summary['decision_audit']['native_dna_ab_receipts'],meta,actual_depth_report=summary['primary_depth_final_gate'])
            self.assertEqual(prior,before);self.assertEqual(len(calls),n_calls)
            self.assertEqual(report['paired_complete'],0)
            self.assertFalse(report['actual_realised_from_counterfactual'])
            # Exact native trace may be incomplete in a generated fixture;
            # HOLD is not a fabricated paired event. A real source pilot
            # must demonstrate OBSERVED before activation.
            self.assertEqual(report['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',report.get('reason'))
            self.assertEqual(report['model_continuity_status'],'READY_EXACT_MODEL_DELTA',(report.get('model_delta') or {}).get('reason'))
            journal=src.append_decisions(None,report,meta)
            self.assertEqual(journal['model_continuity_status'],'READY_EXACT_MODEL_DELTA')
            print(f"AB_SOURCE_OFFLINE bytes={meta['frame_bytes']} ms={meta['capture_ms']} replay_status={report['status']} known={report.get('common_events')} delta_ops={report['model_delta']['op_count']}; generated fixture only")
            import alfa_dna_native_replay_receipts as nr
            proposal=replay.projected_prospective_proposal()
            self.assertEqual(proposal['status'],'SEPARATE_OWNER_APPROVAL_REQUIRED')
            self.assertEqual(proposal['old_history']['decision_count'],12)
            self.assertFalse(proposal['new_epoch_started']);self.assertFalse(proposal['failed_third_source_recovered'])
            proposal_before=deepcopy(proposal)
            scope=replay.projected_dry_run_scope(frame,prior,summary['decision_audit']['native_dna_ab_receipts'],meta,summary['primary_depth_final_gate'])
            first=replay.evaluate_projected_dry_run(frame,prior,book,summary['decision_audit']['native_dna_ab_receipts'],meta,
                summary['primary_depth_final_gate'],scope=scope,actual_after_runtime_sha='c'*40)
            self.assertEqual(first['status'],replay.PROJECTED_DRY_READY,first.get('reason'))
            self.assertEqual(first['sequence'],1);self.assertFalse(first['new_epoch_started']);self.assertEqual(first['terminal_pairs_counted'],0)
            def exact_v2_against_v1(actual,regular,dry,source_meta,when):
                opts=dict(source_frame_sha256=source_meta['frame_sha256'],nominal_asof=when)
                full=nr.restore_model_book_delta(actual,regular['model_delta'],source_meta['code_build_sha'],source_meta['prior_runtime_sha'],**opts)
                model=nr.restore_model_book_delta(actual,dry['model_delta'],source_meta['code_build_sha'],source_meta['prior_runtime_sha'],
                    cache_contract=nr.PROJECTED_CACHE_CONTRACT,**opts)
                self.assertIsNotNone(full);self.assertIsNotNone(model)
                projected,cache=nr._project_regenerated_display(full,when)
                self.assertEqual(nr._json_bytes(model),nr._json_bytes(projected))
                self.assertEqual(dry['model_delta']['model_cache'],cache)
                self.assertEqual(dry['model_summary_sha256'],nr._ordered_hash(full['last_summary']))
                self.assertIsNone(model['last_summary'])
            exact_v2_against_v1(book,report,first,meta,now)

            # Second distinct causal scanner fixture, same build and exact
            # previous persisted baseline book. B is recovered from the
            # bounded model delta, rather than re-seeded from current A.
            for name in (src.SOURCE_NAME,src.META_NAME):(root/'alfa-private'/name).unlink()
            now2=now+120000
            prior2=json.loads(json.dumps(book,ensure_ascii=False,allow_nan=False))
            os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA']='c'*40
            with patch('time.time',return_value=now2/1000),patch('time.time_ns',return_value=(now2-1)*1000000):
                second=sc.run_scan(fetcher=fetch,now_ms=now2,memory={},apply_locks=False,primary_profit=True)
                inp2=second.pop('_v164_inputs');fl2=second.pop('_v164_flow');n2=len(calls)
                cap2=src.before(second,inp2,fl2,[],True);self.assertEqual(cap2['status'],'PREPARED')
                a2=deepcopy(prior2)
                @archival_cycle
                def advance_a():return p.update(sc,a2,second,inp2,[],allow_new=True,flow=fl2)
                s2=advance_a();src.finish(cap2,prior2,s2);replay._persist_shape(a2)
                meta2=s2['decision_audit']['native_dna_ab_source']
                frame2,error=src.load_exact(root/'alfa-private',meta2,prior2,s2['decision_audit']['native_dna_ab_receipts']);self.assertIsNone(error)
                r2=replay.evaluate(frame2,prior2,a2,s2['decision_audit']['native_dna_ab_receipts'],meta2,journal,now,s2['primary_depth_final_gate'])
                self.assertEqual(r2['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',r2.get('reason'))
                self.assertFalse(r2['model_genesis'])
                self.assertEqual(r2['model_continuity_status'],'READY_EXACT_MODEL_DELTA',(r2.get('model_delta') or {}).get('reason'))
                self.assertEqual(len(calls),n2)
                j2=src.append_decisions(journal,r2,meta2)
                self.assertEqual(j2['previous_model_delta_sha256'],journal['model_delta']['delta_sha256'])
                self.assertEqual(j2['paired_complete'],0)
                print(f"AB_SOURCE_SUCCESSIVE_NATIVE model_genesis={r2['model_genesis']} status={r2['model_continuity_status']} delta_ops={r2['model_delta']['op_count']}; generated fixture only")
                second_dry=replay.evaluate_projected_dry_run(frame2,prior2,a2,s2['decision_audit']['native_dna_ab_receipts'],meta2,
                    s2['primary_depth_final_gate'],scope=scope,actual_after_runtime_sha='d'*40,previous=[first])
                self.assertEqual(second_dry['status'],replay.PROJECTED_DRY_READY,second_dry.get('reason'))
                self.assertEqual(second_dry['sequence'],2);self.assertEqual(second_dry['previous_record_sha256'],first['record_sha256'])
                exact_v2_against_v1(a2,r2,second_dry,meta2,now2)
                self.assertEqual(len(calls),n2)
            # Third distinct controlled native source, no real market query.
            # Exact full V1 reference and explicit V2 decision-state restore
            # both consume the same stored frame, with fresh observed fixture
            # Depth wall report (no nominal-time substitution).
            for name in (src.SOURCE_NAME,src.META_NAME):(root/'alfa-private'/name).unlink()
            now3=now2+120000
            prior3=json.loads(json.dumps(a2,ensure_ascii=False,allow_nan=False))
            os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA']='d'*40
            with patch('time.time',return_value=now3/1000),patch('time.time_ns',return_value=now3*1000000):
                third=sc.run_scan(fetcher=fetch,now_ms=now3,memory={},apply_locks=False,primary_profit=True)
                inp3=third.pop('_v164_inputs');fl3=third.pop('_v164_flow');n3=len(calls)
                cap3=src.before(third,inp3,fl3,[],True);self.assertEqual(cap3['status'],'PREPARED')
                a3=deepcopy(prior3)
                @archival_cycle
                def advance_a3():return p.update(sc,a3,third,inp3,[],allow_new=True,flow=fl3)
                s3=advance_a3();src.finish(cap3,prior3,s3);replay._persist_shape(a3)
                meta3=s3['decision_audit']['native_dna_ab_source']
                frame3,error=src.load_exact(root/'alfa-private',meta3,prior3,s3['decision_audit']['native_dna_ab_receipts']);self.assertIsNone(error)
                r3=replay.evaluate(frame3,prior3,a3,s3['decision_audit']['native_dna_ab_receipts'],meta3,j2,now2,s3['primary_depth_final_gate'])
                self.assertEqual(r3['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',r3.get('reason'))
                third_dry=replay.evaluate_projected_dry_run(frame3,prior3,a3,s3['decision_audit']['native_dna_ab_receipts'],meta3,
                    s3['primary_depth_final_gate'],scope=scope,actual_after_runtime_sha='e'*40,previous=[first,second_dry])
                self.assertEqual(third_dry['status'],replay.PROJECTED_DRY_READY,third_dry.get('reason'))
                self.assertEqual(third_dry['sequence'],3);self.assertEqual(third_dry['previous_record_sha256'],second_dry['record_sha256'])
                exact_v2_against_v1(a3,r3,third_dry,meta3,now3)
                self.assertEqual(len(calls),n3)
                chain=[first,second_dry,third_dry]
                self.assertTrue(all(not q['new_epoch_started'] and not q['production_activation']
                    and not q['historical_continuity_restored'] and q['terminal_pairs_counted']==0 for q in chain))
                self.assertEqual(len({q['source']['frame_sha256'] for q in chain}),3)
                self.assertEqual(len({q['model_delta']['delta_sha256'] for q in chain}),3)
                # Repeated source, exhausted scope, broken history chain, or
                # fake activation authorization fails before a modeled pass.
                exhausted=replay.evaluate_projected_dry_run(frame3,prior3,a3,s3['decision_audit']['native_dna_ab_receipts'],meta3,
                    s3['primary_depth_final_gate'],scope=scope,actual_after_runtime_sha='f'*40,previous=chain)
                self.assertEqual(exhausted['status'],'DRY_RUN_HOLD')
                corrupt=deepcopy(first);corrupt['actual_after_runtime_sha']='f'*40
                corrupt['record_sha256']=src.digest({k:v for k,v in corrupt.items() if k!='record_sha256'})
                broken=replay.evaluate_projected_dry_run(frame3,prior3,a3,s3['decision_audit']['native_dna_ab_receipts'],meta3,
                    s3['primary_depth_final_gate'],scope=scope,actual_after_runtime_sha='e'*40,previous=[corrupt,second_dry])
                self.assertEqual(broken['status'],'DRY_RUN_HOLD')
                fake=deepcopy(scope);fake['new_epoch_authorized']=True
                fake['scope_sha256']=src.digest({k:v for k,v in fake.items() if k!='scope_sha256'})
                denied=replay.evaluate_projected_dry_run(frame,prior,book,summary['decision_audit']['native_dna_ab_receipts'],meta,
                    summary['primary_depth_final_gate'],scope=fake,actual_after_runtime_sha='c'*40)
                self.assertEqual(denied['reason'],'V2_DRY_SCOPE')
                self.assertEqual(len(calls),n3);self.assertEqual(replay.projected_prospective_proposal(),proposal_before)
                print("V2_EXPLICIT_NATIVE_DRY_RUN distinct_ready=3 exact_v1_projection_and_regenerated_summary=true "
                    +"counts="+str([q['model_delta']['op_count'] for q in chain])+" terminal_pairs=0 new_epoch=false production_activation=false generated_fixture_only")

if __name__=='__main__':
    unittest.main()
