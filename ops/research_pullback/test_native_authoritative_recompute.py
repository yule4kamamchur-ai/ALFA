"""Targeted SYNTHETIC adapter plumbing, not native economic validation."""
import copy, types, unittest
from unittest.mock import Mock
from alfa_native_authoritative_recompute import _recompute_trials, _receipt_matches, NATIVE_V2_POLICY

class Engine:
    def __init__(self,unknown=False):
        self.calls=[];self.unknown=unknown
        self.candidate_v2=types.SimpleNamespace(enabled=lambda:False)
    def _primary_budget_enabled(self):return True
    def _primary_target_origin_reason(self,c,required):return None
    def _primary_native_cost_known(self,c):return True
    def _size_at_leverage(self,c,b,*,research,primary_final,selected_leverage):
        assert research is False and primary_final is False
        L=selected_leverage;self.calls.append(L)
        c["local_scratch"]=L;b["local_scratch"]=L
        if self.unknown and L==3:
            c["alpha_execution_reason"]="ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN";return None
        q=min(75,L*13);return dict(primary_leverage_policy=NATIVE_V2_POLICY,v168_leverage=L,contracts=q,
            primary_liquidation_proof=dict(status="CONSERVATIVE_TIER_STRESS_PASS_PAPER"),
            primary_leverage_witness=dict(verified_ts=b["_v168_asof"],selected_leverage=L,quantity=dict(contracts=q,qty=q)),
            contract_step=1,contract_size=1,portfolio_reserved_risk_usd=5,v168_net_tp_usd=15,
            v168_reserved_margin_usd=90,v168_funding_reserve_rate=.0006)
    def budget(self,b,primary):return dict(deposit_usdt=100,balance_usdt=100,equity_usdt=100,risk_usd=15,notional_usd=1000)
    def reservations(self,b,now):return (0,0,0)
    def risk_slots(self,b,now,cap):return dict(unprotected_count=0,free_slots=2)

def fixtures():
    return dict(order_type="MARKET",contract_spec=dict(maxLeverage=10)),dict(_v168_asof=12345)

class Tests(unittest.TestCase):
    def test_recompute_every_l_and_lowest_tie(self):
        eng=Engine();c,b=fixtures();original=copy.deepcopy((c,b))
        trials,z=_recompute_trials(eng,c,b,12345)
        self.assertEqual(eng.calls,list(range(1,11)));self.assertEqual(len(trials),10)
        self.assertEqual(z["contracts"],75);self.assertEqual(z["v168_leverage"],6)
        self.assertEqual((c,b),original)
    def test_claim_l8_cannot_conceal_native_l6(self):
        eng=Engine();c,b=fixtures();t,z=_recompute_trials(eng,c,b,12345)
        f=dict(cash=100,funded_balance=100,funded_equity=100,portfolio_risk_cap=15,notional_cap=1000,reserved_margin=0,reserved_risk=0,reserved_notional=0,used_slots=0,contracts=75,step=1,contract_size=1,qty=75,leverage=8,planned_loss=5,net_tp=15,reserved_new_margin=90,funding_reserve=.0006)
        self.assertIsNone(_receipt_matches(eng,dict(funded=f,decision_ts=12345),dict(native_candidate=c,quote={},book=b),t,z))
    def test_unknown_trial_cannot_be_known_rejection(self):
        eng=Engine(unknown=True);c,b=fixtures();self.assertIsNone(_recompute_trials(eng,c,b,12345));self.assertEqual(eng.calls,[1,2,3])

if __name__=="__main__": unittest.main()
