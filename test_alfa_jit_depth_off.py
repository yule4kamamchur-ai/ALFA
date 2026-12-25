"""Offline JIT Depth contract tests: deterministic fixture, no actual request."""
import unittest
from copy import deepcopy
from unittest.mock import patch
import alfa_jit_depth_off as j

T=1800000000000

def receipt(symbol='SOL_USDT',side=1):
    c=dict(symbol=symbol,side=side,order_type='MARKET',entry=100,stop=100-side,tp=100+2*side,
           signal_id='fixture-'+symbol,signal_event_key='synthetic-'+symbol,bid=99.99,ask=100.)
    return dict(candidate=c,stage='FINAL_PREFLIGHT',replacement=False,gates=dict.fromkeys(j.REQUIRED_GATES,True),
                nominal_ms=T,depth_ts=T-1800,depth_received_ts=T-900,decision_ms=T+700,
                liquidation_mark=dict(symbol=symbol,asof_ms=T-100,bid=99.99,ask=100.))

def depth(symbol='SOL_USDT',delta=0):
    return dict(url=j.BASE+symbol+'?limit=10',redirected=False,attempts=1,http_status=200,
        queue_ms=T+800+delta,wire_ms=T+940+delta,receive_ms=T+1150+delta,decision_ms=T+1300+delta,
        payload=dict(success=True,code=0,data=dict(symbol=symbol,timestamp=T+1050+delta,version=1,
                     bids=[['99.99',10,2]],asks=[[100,11,3]])))

class JITDepthOFF(unittest.TestCase):
    def test_off_and_empty_and_bounded_native_rank(self):
        rows=[receipt(),receipt(),receipt('LINK_USDT'),receipt('APT_USDT')]
        snapshots=deepcopy(rows)
        with patch.dict('os.environ',{'ALFA_JIT_DEPTH':'true'}):
            self.assertFalse(j.enabled())
        self.assertEqual(j.evaluate(rows,[depth()])['status'],'OFF')
        self.assertEqual(j.evaluate([],[],offline=True)['status'],'NOT_EVALUATED_NO_FINAL_PREFLIGHT')
        self.assertEqual([r['candidate']['symbol'] for r in j.plan(rows)],['SOL_USDT','LINK_USDT'])
        self.assertEqual(rows,snapshots)
        rows[0]['replacement']=True;rows[1]['gates']['slots']=False
        self.assertEqual([r['candidate']['symbol'] for r in j.plan(rows)],['LINK_USDT','APT_USDT'])

    def test_same_bbo_age_comparison_never_admission(self):
        rows=[receipt(),receipt('LINK_USDT',-1)]
        late=[depth(),depth('LINK_USDT',300)]
        before=deepcopy((rows,late))
        report=j.evaluate(rows,late,last_baseline_wire_ms=T+100,offline=True)
        self.assertEqual(report['status'],'OFFLINE_MEASUREMENT_ONLY')
        self.assertEqual(report['planned'],2)
        self.assertEqual(report['native_admissions'],None)
        self.assertEqual(report['actual_performance'],'NOT_EVALUATED')
        for r in report['rows']:
            self.assertEqual(r['baseline']['source_to_decision_ms'],2500)
            self.assertEqual(r['late']['source_to_decision_ms'],250)
            self.assertEqual(r['status'],'NATIVE_REVALIDATION_REQUIRED')
            self.assertEqual(r['missing_native_revalidation'],list(j.REBUILD_REQUIRED))
        self.assertEqual((rows,late),before)

    def test_reject_mismatch_stale_future_mark_or_invalid(self):
        for edit,want in (
            (lambda d:d['payload']['data']['asks'][0].__setitem__(0,100.01),'NEED_NATIVE_REBUILD_BBO'),
            (lambda d:d['payload']['data']['bids'][0].__setitem__(0,99.98),'NEED_NATIVE_REBUILD_BBO'),
            (lambda d:d['payload']['data'].__setitem__('timestamp',T-701),'STALE_DEPTH'),
            (lambda d:d['payload']['data'].__setitem__('timestamp',T+1151),'UNKNOWN_DEPTH_CLOCK'),
            (lambda d:d['payload']['data']['asks'][0].__setitem__(0,99.98),'UNKNOWN_DEPTH_OR_MARK'),
            (lambda d:d['payload']['data']['asks'][0].__setitem__(1,0),'UNKNOWN_DEPTH_OR_MARK'),
            (lambda d:d['payload'].__setitem__('code',False),'UNKNOWN_DEPTH_OR_MARK'),
            (lambda d:d.__setitem__('wire_ms',T+801),'UNKNOWN_REQUEST_CLOCK_OR_LIMITER'),
            (lambda d:d.__setitem__('redirected',True),'UNKNOWN_TRANSPORT'),
            (lambda d:d.__setitem__('attempts',2),'UNKNOWN_TRANSPORT')):
            with self.subTest(want=want):
                d=depth();edit(d)
                r=j.evaluate([receipt()],[d],last_baseline_wire_ms=T+750,offline=True)
                self.assertEqual(r['rows'][0]['status'],want)
        row=receipt();row['liquidation_mark']['asof_ms']=T-120000
        self.assertEqual(j.evaluate([row],[depth()],last_baseline_wire_ms=T,offline=True)['rows'][0]['status'],'UNKNOWN_MARK')
        row=receipt();row['liquidation_mark']['ask']=100.01
        self.assertEqual(j.evaluate([row],[depth()],last_baseline_wire_ms=T,offline=True)['rows'][0]['status'],'NEED_NATIVE_REBUILD_MARK')

    def test_baseline_pair_clock_missing_or_future(self):
        for field,value in (('depth_ts',None),('depth_received_ts',T+1),('decision_ms',T+801)):
            with self.subTest(field=field,value=value):
                row=receipt();row[field]=value
                self.assertEqual(j.evaluate([row],[depth()],last_baseline_wire_ms=T,offline=True)['rows'][0]['status'],'UNKNOWN_BASELINE_CLOCK')

    def test_429_terminates_and_reports_invalid_extra(self):
        d=depth();d['http_status']=429
        rows=[receipt(),receipt('LINK_USDT')]
        res=j.evaluate(rows,[d,depth('LINK_USDT',300)],last_baseline_wire_ms=T,offline=True)
        self.assertEqual(res['status'],'INVALID_RECEIPTS_AFTER_429')
        self.assertEqual(res['receipts'],1)
        self.assertEqual(res['rows'][0]['status'],'HTTP_429_STOP_NO_RETRY')
        self.assertIsNone(res['native_admissions'])
        self.assertEqual(j.evaluate(rows,[d,d,d],last_baseline_wire_ms=T,offline=True)['status'],'UNKNOWN_REQUEST_BUDGET_OR_CLOCK')
    
    def test_native_partial_offline_financial_replay(self):
        # Existing current repository fixture, not a fabricated exchange order.
        import test_alfa_runtime as runtime
        import alfa_primary_liquidation as liq
        fx=runtime.TwoRiskSlotsTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        c=fx.floor_candidate('SOL_USDT')
        c.update(bid=99.99,ask=100.,signal_event_key='synthetic-native',signal_known_ts=T-1000,quote_ts=T,model_schema=fx.p.schema_for(c['v167_route'],'BASE'),
                 context={'htf_state':'BULL','local_move_atr':1.,'alt_trend_v1':{'h1_side':1,'m15_side':1,'confirmation':'RETEST'}})
        c['liquidation_mark']=liq.capture_mark(dict(symbol=c['symbol'],timestamp=T,bid1=c['bid'],ask1=c['ask'],fairPrice=100.),T)
        c[fx.p.PRIMARY_TARGET_FROZEN]=[c.get(k) for k in fx.p.PRIMARY_TARGET_ID_FIELDS]
        spec=receipt()
        spec.update(candidate=c,liquidation_mark=dict(symbol=c['symbol'],asof_ms=T,bid=c['bid'],ask=c['ask']))
        late=depth()
        flow=dict(depth_ts=T-1800,depth_received_ts=T-900,best_bid=99.99,best_ask=100.,
                  depth_count_imbalance=0.,depth_qty_imbalance=0.,trade_ts=T-100,trade_received_ts=T-50,trade_count=10,trade_imbalance=0.1)
        inputs=deepcopy((spec,fx.book,flow,late))
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled',
                    'ALFA_CAT_A_RELATIVE_OPPOSED':'false','BZU_V176_GATE':'true','BZU_V176_FRESHNESS':'true','BZU_V176_FLOW_FILTER':'true'}):
            out=j.native_partial_recheck(spec,fx.book,flow,late,last_baseline_wire_ms=T,offline=True)
            bad=j.native_partial_recheck(spec,fx.book,{**flow,'depth_ts':T-1799},late,last_baseline_wire_ms=T,offline=True)
            self.assertEqual(bad['status'],'UNKNOWN_BASELINE_PAIR')
        self.assertEqual((spec,fx.book,flow,late),inputs)
        self.assertEqual(out['status'],'NATIVE_REVALIDATION_REQUIRED',out)
        self.assertIsNone(out['admission'])
        self.assertTrue(out['nominal_financial_parity'],out)
        self.assertEqual(out['native_checks']['baseline']['sizing'],out['native_checks']['jit']['sizing'])
        self.assertEqual(out['native_checks']['jit']['status'],'NATIVE_PARTIAL_PASS')
        # Same existing financial fixture, now exercise the native explicit t1 sizing asof.
        import alfa_jit_depth_native as native
        actual=late['decision_ms'];frozen=native.FrozenFixtureTransport({})
        with patch('time.time_ns',return_value=actual*1000000):
            with self.assertRaises(ValueError):fx.p.size(c,fx.book,primary_final=True,decision_asof_ms=actual)
            with native.open_t1_size_fixture(fx.book,c,actual,fixture_transport=frozen) as (c1,b1,r):
                self.assertTrue(r['t1_sizing_clock_known']);self.assertIsNone(r['native_admission'])
                for bad in ({**c1,'target_kind':'SMC_PLACEHOLDER'},{**c1,'v167_route':'OTHER_ROUTE'}):
                    with self.assertRaises(ValueError):fx.p.size(bad,b1,primary_final=True,decision_asof_ms=actual)
                with self.assertRaises(ValueError):fx.p.size(c1,deepcopy(b1),primary_final=True,decision_asof_ms=actual)
                b1['tamper_fixture']=True
                with self.assertRaises(ValueError):fx.p.size(c1,b1,primary_final=True,decision_asof_ms=actual)
                b1.pop('tamper_fixture')
                with self.assertRaises(ValueError):fx.p.size(c1,b1,fx.p.budget(b1),primary_final=True,decision_asof_ms=actual)
                with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}):
                    checked=native.evaluate_native_creation_boundary_fixture(c1,b1,actual,late)
                z=checked['funded']
                self.assertIsNotNone(z,c1.get('alpha_execution_reason'))
                self.assertEqual(checked['status'],'HOLD_T1_NATIVE_CREATION_BOUNDARY')
                self.assertIsNone(checked['native_admission'])
                self.assertEqual(checked['native_result'],'DETACHED_T1_HOLD')
                boundary=checked['boundary']
                self.assertEqual(boundary['status'],'HOLD_T1_CREATION_INSUFFICIENT_KNOWN_TOP_VOLUME')
                self.assertTrue(boundary['native_second_size_matches'])
                self.assertEqual(boundary['depth_age_ms']['source_to_decision_ms'],250)
                self.assertEqual(boundary['native_primary_depth_gate']['checked_ms'],actual)
                self.assertEqual(boundary['native_primary_depth_gate']['age_ms'],250)
                self.assertEqual(boundary['known_top_contracts'],11.)
                self.assertGreater(boundary['planned_contracts'],boundary['known_top_contracts'])
                self.assertFalse(fx.p.positions(b1))
                print('NATIVE_T1_CREATION_BOUNDARY',boundary)
                for key in ('contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage'):
                    self.assertEqual(z[key],out['native_checks']['baseline']['sizing'][key])
                self.assertEqual(z['primary_liquidation_proof']['verified_ts'],actual)
                self.assertEqual(b1['_v168_asof'],T)
        self.assertEqual((spec,fx.book,flow,late),inputs)

if __name__=='__main__':unittest.main()
