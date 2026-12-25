import copy
import unittest

from alfa_decision_audit import CycleAudit
from alfa_native_dna_ab_receipts import NativeABReceipts, MAX_ROWS, NOT_EVALUATED

NOW=1798182972160
SESSION='ALFA_PAPER_CLEAN_START_20261223_V2'

def candidate(event=5993942, entry=.3531):
    signal_event=f'APT_USDT:1:EVENT:{event}'
    c=dict(symbol='APT_USDT',side=1,signal_event_key=signal_event,
        signal_id=f'APT_USDT:1:ST_M1_SHORT_PULLBACK:1798182840000:MARKET:DNA:{entry}',
        v167_route='ST_M1_SHORT_PULLBACK',model_schema='MEXC_V1711_ALT_ST_M1_SHORT_PULLBACK_BASE',
        signal_known_ts=NOW-60_000,order_type='LIMIT',entry=entry,stop=.3459,tp=.3678,tick=.0001,
        v168_tp_band='BASE',primary_target_origin='NATIVE_BASE',v171_entry={'kind':'OB_DISTAL'},
        limit_ttl_min=15,sizing={'v168_net_tp_usd':13.22,'portfolio_reserved_risk_usd':7.49,
            'contracts':10,'contract_size':.1,'contract_step':1,'v168_reserved_margin_usd':84.3,
            'v168_net_rr_usd':1.76,'v168_leverage':4,'primary_leverage_witness_sha256':'a'*64})
    c['primary_target_frozen']=[c[k] for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')]
    return c

def active(c):
    return {**copy.deepcopy(c),'initial_stop':c['stop'],'phase':'PENDING_LIMIT','opened_ts':None,
        'placed_ts':NOW,'expires_ts':NOW+900_000,'trade_id':'native-primary-order'}

def pools(c,selected=False):
    i={id(c)}
    return [i,i,i,i,i,i if selected else set()]

class TestNativeDNAABReceipts(unittest.TestCase):
    def test_native_selection_exact_active_status_not_fill(self):
        c=candidate();a=active(c);old=copy.deepcopy((c,a))
        x=NativeABReceipts(NOW,SESSION,'a'*40)
        x.record(c,{},'ADMITTED',pools(c,True),{},[a])
        report=x.report();r=report['records'][0]
        self.assertEqual((c,a),old)
        self.assertEqual(r['baseline']['execution']['status'],'NATIVE_LIMIT_PLACED')
        self.assertEqual(r['baseline']['execution']['actual_ttl_ms'],900000)
        self.assertEqual(r['baseline']['execution']['terminal_status'],'PENDING')
        self.assertEqual(r['alternative']['status'],NOT_EVALUATED)
        self.assertEqual(report['paired_complete'],0)
        self.assertIsNone(r['decision_state_sha256'])
        self.assertIsNone(r['prepared_input_sha256'])

    def test_identity_event_stable_variant_distinct_observation(self):
        c=candidate();r=[]
        for n,cc in [(NOW,c),(NOW+1000,copy.deepcopy(c)),(NOW,candidate(entry=.3532))]:
            x=NativeABReceipts(n,SESSION);x.record(cc,{},'NOT_SELECTED',pools(cc),{},[])
            r.append(x.report()['records'][0])
        self.assertEqual(r[0]['event_sha256'],r[1]['event_sha256'])
        self.assertEqual(r[0]['variant_sha256'],r[1]['variant_sha256'])
        self.assertNotEqual(r[0]['observation_sha256'],r[1]['observation_sha256'])
        self.assertEqual(r[0]['event_sha256'],r[2]['event_sha256'])
        self.assertNotEqual(r[0]['variant_sha256'],r[2]['variant_sha256'])
        self.assertEqual(r[0]['baseline']['final_gate_status'],NOT_EVALUATED)

    def test_rejected_and_wrong_active_no_fabricated_execution(self):
        c=candidate();x=NativeABReceipts(NOW,SESSION)
        x.record(c,{},'CAT_A_BLOCKED',pools(c),{id(c):'CAT_A_BLOCKED'},[])
        r=x.report()['records'][0]
        self.assertEqual(r['baseline']['final_gate_status'],'REJECTED')
        self.assertEqual(r['baseline']['sizing_status'],'UNVERIFIED_FINAL_OR_PREVIEW')
        c=candidate();x=NativeABReceipts(NOW,SESSION)
        a=active(c);a['placed_ts']-=1000
        x.record(c,{},'ADMITTED',pools(c,True),{},[a])
        self.assertEqual(x.report()['records'][0]['baseline']['execution']['status'],'UNKNOWN')
        c=candidate();x=NativeABReceipts(NOW,SESSION);a=active(c)
        a['sizing']['v168_net_tp_usd']+=.01
        x.record(c,{},'ADMITTED',pools(c,True),{},[a])
        r=x.report()['records'][0]['baseline']
        self.assertEqual(r['execution']['status'],'UNKNOWN')
        self.assertEqual(r['sizing_status'],'UNVERIFIED_FINAL_OR_PREVIEW')

    def test_incomplete_frozen_and_future_source(self):
        x=NativeABReceipts(NOW,SESSION)
        for mutate in (lambda c:c.update(primary_target_frozen=[]),lambda c:c.update(signal_known_ts=NOW+1),lambda c:c.pop('signal_event_key')):
            c=candidate();mutate(c);x.record(c,{},'NOT_SELECTED',pools(c),{},[])
        r=x.report()
        self.assertEqual(r['unknown_identity'],3)
        self.assertEqual(r['recorded'],0)
        self.assertEqual(r['status'],'INCOMPLETE')

    def test_cap_preserves_selected_and_dedup_not_silenced(self):
        x=NativeABReceipts(NOW,SESSION)
        c=candidate();x.record(c,{},'NOT_SELECTED',pools(c),{},[])
        x.record(c,{},'NOT_SELECTED',pools(c),{},[])
        for k in range(100):
            c=candidate(event=6000000+k);x.record(c,{},'NOT_SELECTED',pools(c),{},[])
        c=candidate(event=6100001);a=active(c);x.record(c,{},'ADMITTED',pools(c,True),{},[a])
        r=x.report()
        self.assertLessEqual(r['recorded'],MAX_ROWS)
        self.assertGreater(r['omitted'],0)
        self.assertEqual(r['duplicate_variant_observations'],1)
        self.assertEqual(r['records'][0]['baseline']['execution']['status'],'NATIVE_LIMIT_PLACED')
        self.assertEqual(r['status'],'INCOMPLETE')

    def test_real_native_admission_receipt_and_cycleaudit_parity(self):
        # Existing native funded fixture, with a synthetic known BASE geometry;
        # no mocking native sizing, admission, append or execution.
        import os
        from unittest.mock import patch
        import mexc_multi_scanner as sc
        import test_alfa_runtime as fixture
        helper=fixture.TwoRiskSlotsTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        p=helper.p
        before=copy.deepcopy(helper.book)
        source=helper.floor_candidate('LINK_USDT',order='LIMIT')
        source.update(v167_route='SMC_ORDER_BLOCK',
            model_schema=p.potential_schema('SMC_ORDER_BLOCK','BASE'),
            signal_id='LINK_FIXTURE_DNA_LIMIT',signal_event_key='LINK_USDT:1:EVENT:999992',
            signal_known_ts=helper.NOW-60000,v168_tp_band='BASE',
            v171_entry={'kind':'OB_DISTAL'},limit_ttl_min=15)
        helper.native_target(source)
        source['primary_target_origin']='NATIVE_BASE'
        results=[]
        for enabled in (False,True):
            b=copy.deepcopy(before);c=copy.deepcopy(source)
            q=CycleAudit(helper.NOW,native_ab_session=SESSION if enabled else None,native_ab_build='a'*40)
            o={'eligible':True};q.target(1,c,o)
            c['sizing']=p.size(c,b)
            self.assertIsNotNone(c['sizing'],c.get('alpha_execution_reason'))
            d={'LINK_USDT':{'entry_routes':{}}};rejected={}
            selected=p.admit_ranked(sc,b,[c],helper.NOW,d,{},None,rejected)
            self.assertEqual(selected,[c],rejected)
            active=p.positions(b)
            self.assertEqual(len(active),1)
            actual=c['sizing'];persisted=active[0]['sizing']
            self.assertEqual(actual.get('primary_leverage_witness_sha256'),persisted.get('primary_leverage_witness_sha256'))
            report=q.finish(d,[c],[c],[c],[c],selected,after_pilot=[c],final_rejections=rejected,native_active=active)
            receipt=report.pop('native_dna_ab_receipts',None)
            if enabled:
                self.assertEqual(receipt['recorded'],1)
                self.assertEqual(receipt['source_build_sha'],'a'*40)
                self.assertEqual(receipt['records'][0]['baseline']['execution']['status'],'NATIVE_LIMIT_PLACED')
                self.assertEqual(receipt['records'][0]['baseline']['sizing']['primary_leverage_witness_sha256'],persisted['primary_leverage_witness_sha256'])
            else:
                self.assertIsNone(receipt)
            results.append((b,report,o))
        self.assertEqual(results[0],results[1])

    def test_native_update_nonempty_target_pipeline_with_session(self):
        # Existing offline native fixture only; do not force any admission.
        import os,time
        from unittest.mock import patch
        import mexc_multi_scanner as sc
        import mexc_profit_v168 as p
        import test_alfa_runtime as stock
        from test_market_diagnostics import _series
        now=stock.DepthLastScheduleTests.NOW
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now-1)*1000000):
            stock.a._paper_environment()
            os.environ.pop('GITHUB_RUN_ID',None)
            os.environ['GITHUB_SHA']='a'*40
            os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            calls=[]
            def fetch(url):
                calls.append(url)
                return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
            series=_series(now,100.)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),
                                    ('Min1','Min5','Min15','Min60'),series):
                rows=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                row[key]=rows;row.setdefault('_potential_series',{})[tf]=rows
            helper=stock.TwoRiskSlotsTests()
            helper.p=p;helper.NOW=now
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                       signal_id='FIXTURE_READY_MARKET',signal_event_key='LINK_USDT:1:EVENT:999992',
                       signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                       entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,
                       target_kind='DETECTOR',spread_cost_rate=.0004,rank_score=90.,score=90.,
                       bid=99.99,ask=100.,price=100.)
            state['_v164_inputs']['LINK_USDT']['_alpha_candidates']=[raw]
            seed=dict(_v168_asof=now,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
            seed[p.paper_session.KEY]={'id':SESSION,'started_ts':now-60000,
                'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            native_cls=p.CycleAudit
            results=[];timings=[];before_calls=len(calls)
            for enabled in (False,True):
                x=copy.deepcopy(state);b=copy.deepcopy(seed)
                def constructor(*args,**kwargs):
                    if not enabled:kwargs['native_ab_session']=None
                    return native_cls(*args,**kwargs)
                t0=time.perf_counter()
                with patch.object(p,'CycleAudit',side_effect=constructor):
                    out=p.update(sc,b,x,x.pop('_v164_inputs'),allow_new=True,flow=x.pop('_v164_flow'))
                timings.append((time.perf_counter()-t0)*1000)
                self.assertGreater(out['decision_audit']['target_count'],0)
                receipt=out['decision_audit'].pop('native_dna_ab_receipts',None)
                if enabled:
                    self.assertIsNotNone(receipt)
                    self.assertEqual(receipt['session_id'],SESSION)
                    self.assertEqual(receipt['source_build_sha'],'a'*40)
                    self.assertEqual(receipt['paired_complete'],0)
                    self.assertEqual(receipt['paired_status'],NOT_EVALUATED)
                else:self.assertIsNone(receipt)
                results.append((b,out,x))
            self.assertEqual(results[0],results[1])
            self.assertEqual(len(calls),before_calls)
            print(f'NATIVE_AB_OFFLINE_UPDATE_MS baseline={timings[0]:.3f} observed={timings[1]:.3f}; synthetic fixture, not live latency')

    def test_cycleaudit_hook_observational_parity(self):
        def run(enabled):
            c=candidate();a=active(c);o={'eligible':True}
            old=copy.deepcopy((c,a))
            q=CycleAudit(NOW,native_ab_session=SESSION if enabled else None)
            q.target(1,c,o)
            result=q.finish({},[c],[c],[c],[c],[c],after_pilot=[c],final_rejections={},native_active=[a])
            self.assertEqual((c,a),old)
            return result,o
        before,bo=run(False);after,ao=run(True)
        receipt=after.pop('native_dna_ab_receipts')
        self.assertEqual(after,before)
        self.assertEqual(ao,bo)
        self.assertEqual(receipt['records'][0]['baseline']['stage'],'NATIVE_SELECTED')

if __name__=='__main__':
    unittest.main()
