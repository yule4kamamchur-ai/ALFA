import math
import unittest
from copy import deepcopy
from research import profit_lock_research as r

START=1798100400000

def trade(side=1):
    return {"id":"synthetic","symbol":"TEST_USDT","side":side,"opened_ts":START,
       "entry":100.,"initial_stop":98. if side==1 else 102.,"tp":104. if side==1 else 96.,
       "tick":.01,"runner":True,"tp1_enabled":False,"modeled_costs":{
       "entry_fee_rate":.0002,"entry_slip_rate":.0001,"exit_fee_rate":.0002,
       "exit_slip_rate":.0001,"spread_cost_rate":.0004,"funding_reserve_rate":.0006,
       "known_funding_debit_r":0.}}
def witness(tick=.01):
    return dict(symbol="TEST_USDT",tick=tick,trend_tick_valid=True,observed_ms=START,
                source_ref="a"*40,source_blob="b"*40)
def bars(values, start=START):
    out=[]
    for i,(o,h,l,c) in enumerate(values):
        out.append(dict(t=(start+i*r.MINUTE)//1000,o=o,h=h,l=l,c=c))
    return out


class ProfitLock(unittest.TestCase):
    def test_missing_bad_tick_fail_closed(self):
        b=bars([(100,103,99,102),(102,103,101,102)])
        for x in (None,{},witness(0),witness(False),witness(float("nan")),witness(float("inf")),witness(.1),dict(witness(),trend_tick_valid=False),dict(witness(),source_ref="bad"),dict(witness(),symbol="OTHER")):
            z=r.replay(trade(),b,x,START+2*r.MINUTE)
            self.assertNotEqual(z["status"],"CHART_PROXY_ONLY")
            self.assertTrue(all(a["net_r"] is None for a in z["arms"].values()))
    def test_verified_rounding_direction_and_grid(self):
        l=trade(1);s=trade(-1)
        self.assertEqual(r.round_stop(101.234,l,witness(),START),101.23)
        self.assertEqual(r.round_stop(98.766,s,witness(),START),98.77)
        self.assertEqual(r.round_stop(101.234,l,witness(),START,favorable=True),101.24)
        self.assertEqual(r.round_stop(98.766,s,witness(),START,favorable=True),98.76)
        with self.assertRaises(r.Unknown):r.round_stop(101.234,l,dict(witness(),observed_ms=START+1),START)
    def test_fix_protects_only_after_closed_bar(self):
        b=bars([(100,103.5,99.,103.2),(103.2,103.7,101.0,101.1),(101.1,101.4,100.0,100.2)])
        z=r.replay(trade(),b,witness(),START+3*r.MINUTE)
        self.assertEqual(z["status"],"CHART_PROXY_ONLY")
        a=z["arms"]["FIXED"]
        self.assertEqual(a["first_update"][0],START+r.MINUTE)
        self.assertEqual(a["exit_ts"],START+2*r.MINUTE)
        self.assertGreater(a["gross_r_proxy"],0)
        self.assertIsNone(a["net_r"])
    def test_adverse_gap_and_same_bar_target_no_credit(self):
        b=bars([(100,105,97,100),(100,101,99,100)])
        z=r.replay(trade(),b,witness(),START+2*r.MINUTE)
        a=z["arms"]["FIXED"]
        self.assertEqual(a["exit_price_proxy"],98.)
        self.assertTrue(a["same_bar_target_order_unknown"])
        self.assertEqual(a["mfe_before_exit_proxy"],0.)
        self.assertEqual(a["stop_updates"],0)
    def test_later_tick_no_backdate(self):
        b=bars([(100,103.5,99,103.2),(103.2,103.7,101.0,103.1),(103.1,104,100.9,103)])
        z=r.replay(trade(),b,dict(witness(),observed_ms=START+2*r.MINUTE),START+3*r.MINUTE)
        a=z["arms"]["FIXED"]
        self.assertEqual(a["first_update"][0],START+2*r.MINUTE)
    def test_gap_and_conflict_unknown(self):
        b=bars([(100,101,99,100),(100,101,99,100),(100,101,99,100)])
        self.assertEqual(r.replay(trade(),[b[0],b[2]],witness(),START+3*r.MINUTE)["status"],"PATH_GAP")
        c=deepcopy(b[0]);c["c"]=100.5
        self.assertEqual(r.replay(trade(),b+[c],witness(),START+3*r.MINUTE)["status"],"CONFLICTING_BAR")
    def test_costs_missing_and_offgrid_barriers(self):
        t=trade();del t["modeled_costs"]
        b=bars([(100,101,99,100)])
        self.assertEqual(r.replay(t,b,witness(),START+r.MINUTE)["status"],"UNKNOWN_MODELED_COSTS")
        t=trade();t["initial_stop"]=98.001
        self.assertEqual(r.replay(t,b,witness(),START+r.MINUTE)["status"],"OFF_GRID_BARRIER")
    def test_no_partial_and_input_immutable(self):
        t=trade();b=bars([(100,103.5,99,103.2),(103.2,103.7,100,101)])
        original=deepcopy((t,b))
        z=r.replay(t,b,witness(),START+2*r.MINUTE)
        self.assertEqual((t,b),original);self.assertEqual(set(z["arms"]),set(r.ARMS))
        t["tp1_enabled"]=True
        self.assertEqual(r.replay(t,b,witness(),START+2*r.MINUTE)["status"],"UNSUPPORTED_LIFECYCLE")
    def test_future_suffix_does_not_change_earlier_exit(self):
        b=bars([(100,103.5,99,103.2),(103.2,103.7,101.0,101.1),(101.1,101.4,100,100.2)])
        a=r.replay(trade(),b,witness(),START+3*r.MINUTE)
        future=bars([(100.2,110,100,109)],START+3*r.MINUTE)
        z=r.replay(trade(),b+future,witness(),START+3*r.MINUTE)
        self.assertEqual(a,z)
    def test_pivot_uses_fully_closed_15_frames_and_postfill(self):
        t=trade();span=5*r.MINUTE;end=START+15*span
        b=[]
        for i in range(15):
            low=102 if i!=6 else 101
            b.append((START+i*span,103,105,low,104,START+(i+1)*span))
        f={5:b,15:[]}
        self.assertEqual(len(r.pivot_stops(t,witness(),f,end,104,atr_buffer=True)),1)
        self.assertEqual(r.pivot_stops(t,witness(),f,end-span,104,atr_buffer=True),[])
    def test_partial_entry_excluded_and_late_bar_refusal(self):
        t=trade();t['opened_ts']=START+15000
        b=bars([(100,150,80,100),(100,101,99,100),(100,101,99,100)])
        self.assertEqual(r.replay(t,b,witness(),START+3*r.MINUTE)['status'],'UNKNOWN_PARTIAL_ENTRY_ORDER')
        b[0].update(h=101,l=99)
        z=r.replay(t,b,witness(),START+3*r.MINUTE)
        self.assertTrue(z['partial_entry_excluded']);self.assertEqual(z['bar_count'],2)
        self.assertEqual(z['full_path_mfe_proxy'],.5)
        self.assertEqual(r.replay(t,b[1:],witness(),START+3*r.MINUTE)['status'],'PARTIAL_ENTRY_UNOBSERVED')
        b[1]['received_ms']=START+2*r.MINUTE+1
        self.assertEqual(r.replay(t,b,witness(),START+3*r.MINUTE)['status'],'MISSING_CAUSAL_RECEIPT')
    def test_gap_executes_adverse_open_not_stop(self):
        b=bars([(100,101,99,100),(97,98,96,97)])
        z=r.replay(trade(),b,witness(),START+2*r.MINUTE)
        self.assertEqual(z['arms']['FIXED']['exit_price_proxy'],97.)
    def test_after_fixed_is_not_only_peak_threshold(self):
        t=trade();ts=START+15*5*r.MINUTE
        # A peak crossed 1.5R, but close has already retraced below the fixed
        # lock. Even if a structural pivot would fit the quote, only BE.
        b=[]
        for i in range(15):
            low=100.5 if i!=6 else 100.35
            b.append((START+i*5*r.MINUTE,100.7,101.,low,100.8,START+(i+1)*5*r.MINUTE))
        f={5:b,15:[]};be=r.fixed_floor(t,witness(),ts,0.)
        self.assertEqual(r.proposals('STRUCTURAL_AFTER_FIXED',t,witness(),f,ts,1.6,100.80,98.),be)
    def test_after_target_only_and_short_symmetry(self):
        t=trade(-1);b=bars([(100,101,95,95.5),(95.5,97,94,96)])
        z=r.replay(t,b,witness(),START+2*r.MINUTE)
        self.assertEqual(z["status"],"CHART_PROXY_ONLY")
        self.assertLess(z["arms"]["AFTER_NATIVE_TP"]["last_stop"],100.)
        self.assertIsNone(z["arms"]["AFTER_NATIVE_TP"]["net_r"])
    def test_known_future_malformed_payload_cannot_change_prefix(self):
        b=bars([(100,101,99,100),(100,101,99,100)])
        a=r.replay(trade(),b,witness(),START+2*r.MINUTE)
        injected=dict(b[0],o='malformed',received_ms=START+3*r.MINUTE)
        self.assertEqual(a,r.replay(trade(),b+[injected],witness(),START+2*r.MINUTE))
    def test_identical_and_conflicting_trade_dedup(self):
        b=bars([(100,103.5,99,103.2),(103.2,104,100,100.1)])
        a=r.replay(trade(),b,witness(),START+2*r.MINUTE)
        z=r.aggregate([a,a])
        self.assertEqual(z['n'],1);self.assertEqual(z['duplicate_n'],1)
        q=deepcopy(a);q['arms']['FIXED']['gross_r_proxy']=123
        z=r.aggregate([a,q]);self.assertEqual(z['n'],0);self.assertEqual(z['conflict_identity_n'],1)
    def test_aggregate_financial_unknown(self):
        b=bars([(100,103.5,99,103.2),(103.2,104,100,100.1)])
        z=r.aggregate([r.replay(trade(),b,witness(),START+2*r.MINUTE)])
        self.assertEqual(z["execution_pairs"],0)
        self.assertTrue(all(a["net_r"] is None and a["pf"] is None for a in z["arms"].values()))

if __name__=="__main__":unittest.main()
