import unittest
from copy import deepcopy
from research.weak_route_challenger import CUTOFF_MS, decide, evaluate

def row(n=1, route='EARLY_TREND_M1', net=-1.0, **overrides):
    t=CUTOFF_MS+n*60000
    r=dict(identity=f'event-{n}', route=route, source='INDEPENDENT', placed_ts=t, end_ts=t+60000,
           risk_usd=7.5, arms={'A':dict(status='closed',quality='OBSERVED_M1',net_r=net,end_ts=t+60000)})
    r.update(overrides)
    return r

class TestWeakRoute(unittest.TestCase):
    def test_fixed_decision_only_route_and_time(self):
        a=row(); b=deepcopy(a);b['arms']['A']['net_r']=100
        self.assertEqual(decide(a),decide(b))
        self.assertEqual(decide(a),'SHADOW_SKIP')
        self.assertEqual(decide(row(route='ST_M15_CONTROL')),'SHADOW_KEEP')
        self.assertEqual(decide(row(placed_ts=CUTOFF_MS-1)),'OUTSIDE_COHORT')
    def test_paired_comparison_preserves_quantity(self):
        a=evaluate([row(),row(2,'ST_M15_CONTROL',2)],asof_ms=CUTOFF_MS+180000)
        self.assertEqual(a['strict_closed'],2)
        self.assertEqual(a['baseline']['net_r'],1)
        self.assertEqual(a['challenger']['net_r'],2)
        self.assertEqual(a['challenger']['net_usdt_proxy'],15)
        self.assertEqual(a['status'],'RESEARCH_ONLY')
    def test_future_invalid_and_unknown_not_zero(self):
        a=row(); a['arms']['A']['quality']='PARTIAL_ENTRY_BAR'
        b=row(2); b['arms']['A']['net_r']=float('nan')
        c=row(9)
        o=evaluate([a,b,c],asof_ms=CUTOFF_MS+180000)
        self.assertEqual(o['strict_closed'],0)
        self.assertEqual(o['excluded']['unknown_quality'],1)
        self.assertEqual(o['excluded']['invalid_cost_or_result'],1)
        self.assertEqual(o['excluded']['unmatured'],1)
        self.assertIsNone(o['baseline']['pf'])
    def test_duplicate_conflict_not_cherry_picked(self):
        a=row(); b=deepcopy(a);b['arms']['A']['net_r']=2
        with self.assertRaises(ValueError):
            evaluate([a,b],asof_ms=CUTOFF_MS+180000)
        self.assertEqual(evaluate([a,a],asof_ms=CUTOFF_MS+180000)['strict_closed'],1)
    def test_old_rows_only_discovery(self):
        a=row(0,placed_ts=CUTOFF_MS-1000)
        self.assertEqual(evaluate([a],asof_ms=CUTOFF_MS+180000)['strict_closed'],0)
        self.assertEqual(evaluate([a],asof_ms=CUTOFF_MS+180000,discovery=True)['strict_closed'],1)
    def test_prefix_invariance(self):
        a=[row(1),row(2,'ST_M15_CONTROL'),row(3,'RETEST_12')]
        self.assertEqual([decide(x) for x in a[:2]],[decide(x) for x in a][:2])

if __name__=='__main__':unittest.main()
