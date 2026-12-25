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
        limit_ttl_min=15,sizing={'v168_net_tp_usd':13.22,'portfolio_reserved_risk_usd':7.49})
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
