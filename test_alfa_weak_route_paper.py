"""Frozen owner-authorized four-route PAPER veto; no simulated profit claim."""
import unittest
from copy import deepcopy
from mexc_profit_v168 import weak_route_paper_pool, WEAK_ROUTE_PAPER_REASON
from alfa_decision_audit import CycleAudit

class WeakRoutePaperTests(unittest.TestCase):
    def setUp(self):
        self.rows=[dict(symbol='LTC_USDT',v167_route=route,order_type=order,
                        entry=40,stop=39,tp=43,sizing={'risk':7.5})
                   for route in ('EARLY_TREND_M1','LOCAL_M1_IGNITION','SMC_ACCUMULATION',
                                 'RETEST_12','R24_PULLBACK_CONTINUATION')
                   for order in ('MARKET','LIMIT')]
    def test_exact_four_routes_both_order_types_only(self):
        before=deepcopy(self.rows)
        kept,blocked,report=weak_route_paper_pool(self.rows,private_policy=None)
        self.assertEqual(kept,self.rows[-2:])
        self.assertIs(kept[0],self.rows[-2])
        self.assertEqual(blocked,{id(c):WEAK_ROUTE_PAPER_REASON for c in self.rows[:-2]})
        self.assertEqual(report['blocked'],8)
        self.assertEqual(self.rows,before)
    def test_isolated_arms_unchanged(self):
        for arm in ('A','B','C','D'):
            kept,blocked,report=weak_route_paper_pool(self.rows,private_policy=arm)
            self.assertEqual(kept,self.rows)
            self.assertEqual(blocked,{})
            self.assertEqual(report['mode'],'DISABLED_IN_SHADOW')
    def test_empty_pool_and_explicit_audit(self):
        _,_,report=weak_route_paper_pool([],private_policy=None)
        self.assertEqual(report['blocked'],0)
        c=self.rows[0]
        a=CycleAudit(1800000000000)
        a.target(None,c,{'eligible':True})
        kept,blocked,_=weak_route_paper_pool([c],private_policy=None)
        result=a.finish({},[c],[c],[c],[c],[],after_pilot=kept,pilot_reasons=blocked)
        self.assertEqual(result['target_outcomes'],{WEAK_ROUTE_PAPER_REASON:1})
