import unittest,copy
from ops.alfa_mexc_pb_depth_off import Hold
from ops.alfa_mexc_pb_native_binding_off import bind_active
from test_mexc_pb_source_off import source,frame,apply,T
class BindingTests(unittest.TestCase):
    def setUp(self):
        self.s=source();apply(self.s,frame(101,asks=((".5901","7"),)))
        self.r=self.s.observe(decision_ms=T+102);self.now=T+103;self.owner=True;self.witness=True
        self.a={"alpha_profile":"V168_PROFIT_5_7","symbol":"SUI_USDT","phase":"PENDING_LIMIT","side":1,
          "trade_id":"trade","signal_id":"signal","signal_event_key":"event","placed_ts":T-1000,
          "processed_until_ts":T-1000,"order_type":"LIMIT","alpha_limit_strict":True,"opened_ts":None,
          "expires_ts":T+9000,"tick":.0001,"entry":.5900,"stop":.58,"tp":.6120,
          "sizing":{"contracts":8,"contract_size":1,"contract_step":1,"primary_leverage_witness_sha256":"fixture",
             "primary_leverage_witness":{"quantity":{"contracts":8,"contract_size":1,"contract_step":1,"qty":8}}}}
    def bind(self):
        return bind_active(self.s,self.r,active=self.a,runtime_sha="a"*40,lease_generation=2,
          clock_ms=lambda:self.now,verify_fenced_owner=lambda *x:self.owner,verify_native_witness=lambda *x:self.witness)
    def test_bound_native_side_volume_not_fill(self):
        before=copy.deepcopy(self.a)
        with self.bind() as (b,check):
            self.assertEqual((b.action_side,b.displayed_top[1],b.top_has_planned_contracts),("ASK",7,False))
            self.assertEqual(b.watch_status,"HOLD_NATIVE_BBO_EVENT_CLOCK")
            self.assertEqual(b.execution,"UNKNOWN")
            self.assertEqual(b.price_change.observed_cts_ms,T+10)
            self.assertIs(check(),b)
        self.assertEqual(before,self.a)
    def test_short_and_open_exit(self):
        self.a["side"]=-1
        with self.bind() as (b,_):self.assertEqual(b.action_side,"BID")
        self.a["phase"]="OPEN";self.a["opened_ts"]=T-500;self.a["processed_until_ts"]=T-400
        with self.bind() as (b,_):self.assertEqual(b.action_side,"ASK")
    def test_lease_loss_precommit(self):
        with self.bind() as (_,check):
            self.owner=False
            with self.assertRaisesRegex(Hold,"NATIVE_OWNER_OR_STATE_CHANGED"):check()
    def test_geometry_sizing_mutation_precommit(self):
        with self.bind() as (_,check):
            self.a["sizing"]["contracts"]=9
            with self.assertRaisesRegex(Hold,"NATIVE_OWNER_OR_STATE_CHANGED"):check()
    def test_native_witness_required(self):
        self.witness=False
        with self.assertRaisesRegex(Hold,"NATIVE_LEVERAGE_WITNESS"):
            with self.bind():pass
    def test_stale_before_cas(self):
        with self.bind() as (_,check):
            self.now=T+2011
            with self.assertRaises(Hold):check()
    def test_superseded_source_before_cas(self):
        with self.bind() as (_,check):
            apply(self.s,frame(102,cts=T+110),T+120)
            self.now=T+122
            with self.assertRaises(Hold):check()
    def test_exact_units_and_ttl(self):
        self.a["sizing"]["primary_leverage_witness"]["quantity"]["qty"]=9
        with self.assertRaisesRegex(Hold,"NATIVE_CONTRACT_UNITS"):
            with self.bind():pass
        self.a["sizing"]["primary_leverage_witness"]["quantity"]["qty"]=8
        self.a["expires_ts"]=T+104
        with self.bind() as (_,check):
            self.now=T+104
            with self.assertRaisesRegex(Hold,"NATIVE_PENDING_OR_TTL"):check()
    def test_native_order_sensitive_digest(self):
        with self.bind() as (_,check):
            value=self.a.pop("alpha_profile");self.a["alpha_profile"]=value
            with self.assertRaisesRegex(Hold,"NATIVE_OWNER_OR_STATE_CHANGED"):check()
    def test_open_chronology_and_stop(self):
        self.a["phase"]="OPEN";self.a["opened_ts"]=T-500
        with self.assertRaisesRegex(Hold,"NATIVE_OPEN_CHRONOLOGY"):
            with self.bind():pass
        self.a["processed_until_ts"]=T-400
        for bad in (True,0,T-501,T-399):
            self.a["stop_effective_ts"]=bad
            with self.assertRaisesRegex(Hold,"NATIVE_STOP_CHRONOLOGY"):
                with self.bind():pass
        self.a["stop_effective_ts"]=T-500
        with self.bind():pass
    def test_pending_ttl_and_epoch(self):
        self.a["expires_ts"]=self.a["placed_ts"]+900001
        with self.assertRaisesRegex(Hold,"NATIVE_PENDING_OR_TTL"):
            with self.bind():pass
        self.a["expires_ts"]=self.a["placed_ts"]+900000
        with self.bind():pass
        self.a["placed_ts"]=1
        with self.assertRaisesRegex(Hold,"NATIVE_CURSOR"):
            with self.bind():pass
if __name__=="__main__":unittest.main(verbosity=2)
