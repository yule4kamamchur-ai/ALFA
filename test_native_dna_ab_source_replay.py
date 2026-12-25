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
            report=replay.evaluate(frame,prior,book,summary['decision_audit']['native_dna_ab_receipts'],meta)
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
                r2=replay.evaluate(frame2,prior2,a2,s2['decision_audit']['native_dna_ab_receipts'],meta2,journal,now)
                self.assertEqual(r2['status'],'OBSERVED_NATIVE_PAIRED_DECISIONS',r2.get('reason'))
                self.assertFalse(r2['model_genesis'])
                self.assertEqual(r2['model_continuity_status'],'READY_EXACT_MODEL_DELTA',(r2.get('model_delta') or {}).get('reason'))
                self.assertEqual(len(calls),n2)
                j2=src.append_decisions(journal,r2,meta2)
                self.assertEqual(j2['previous_model_delta_sha256'],journal['model_delta']['delta_sha256'])
                self.assertEqual(j2['paired_complete'],0)
                print(f"AB_SOURCE_SUCCESSIVE_NATIVE model_genesis={r2['model_genesis']} status={r2['model_continuity_status']} delta_ops={r2['model_delta']['op_count']}; generated fixture only")
if __name__=='__main__':
    unittest.main()
