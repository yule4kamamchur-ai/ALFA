"""Targeted synthetic dry-run plumbing. Real pinned pure contract and tier
functions; native full primary size() is a fixture here, never claim live parity.
"""
from __future__ import annotations
import copy,hashlib,os,types,unittest
import alfa_native_economic_dryrun as q
import alfa_native_abcd_prospective as a
import alfa_primary_liquidation as liq
from mexc_portfolio_intelligence import size as contract_size
from alfa_native_authoritative_recompute import ENV_KEYS,canonical

NOW=1798105666268
BUILD="a"*40
SOURCE="b"*40

class Engine:
    REFERENCE_BALANCE=100.;REFERENCE_MAX_RISK=5.;MAX_LEVERAGE=5
    REFERENCE_MIN_TP=7.;TRADE_RISK=7.5;PRIMARY_ADAPTIVE_MARGIN=100.;MAX_RR=4.0;SCHEMAS=()
    PRIMARY_TARGET_ORIGIN="primary_target_origin";PRIMARY_TARGET_FROZEN="primary_target_frozen"
    PRIMARY_TARGET_ID_FIELDS=("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")
    dna=types.SimpleNamespace(minimum_tp=lambda c:8.,asset_class=lambda s:"ALT",full_risk_required=lambda c:True,RISK_TARGET=4.5,SCHEMA_PREFIX="MEXC_V1711_")
    candidate_v2=types.SimpleNamespace(enabled=lambda:False)
    liquidation=liq
    contract_size=staticmethod(contract_size)
    def __init__(self):self.calls=[]
    def _primary_budget_enabled(self):return True
    def _primary_target_origin_reason(self,n,required):
        return "ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN" if n["primary_target_origin"].startswith("ALTERNATIVE_") else None
    def _primary_native_cost_known(self,n):
        return all(isinstance(n.get(k),(int,float)) for k in ("entry_fee_rate","exit_fee_rate","entry_slip_rate","exit_slip_rate","spread_cost_rate"))
    def budget(self,b,primary):return dict(deposit_usdt=100.,balance_usdt=100.,equity_usdt=100.,risk_usd=15.,notional_usd=1000.,risk_scale=3.)
    def reservations(self,b,now):return (0.,0.,0.)
    def risk_slots(self,b,now,cap):return dict(unprotected_count=0,free_slots=2)
    def side_heat(self,n,b):return (0,1.)
    def positions(self,b):return []
    def stop_floor(self,n):return .0045
    def funding_rate_reserve(self,n):return max(.0006,18*max(0,n["side"]*n["funding_rate"]))
    def price_cost(self,n,x,f):
        e=n["entry"];return (n["entry_fee_rate"]+n["entry_slip_rate"])*e+(n["exit_fee_rate"]+n["exit_slip_rate"]+n["spread_cost_rate"])*x+.0004*max(e,x)+f*e
    def _bind_leverage_proof(self,p,n,z,L,now):
        return {**p,"selected_leverage":L,"symbol":n["symbol"],"verified_ts":now,"entry":n["entry"],"contracts":z["contracts"]}
    def size(self,c,b,*,cap,research,primary_final):
        self.calls.append((c["primary_target_origin"],research,primary_final))
        assert primary_final is True and research is False
        c["scratch"]=1;b["scratch"]=2
        if c["primary_target_origin"].startswith("ALTERNATIVE_"):
            c["alpha_execution_reason"]="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN";return None
        # Synthetic size seam, not a substitute for actual primary native code.
        e,sl,tp=c["entry"],c["stop"],c["tp"];f=self.funding_rate_reserve(c);cs=self.price_cost(c,sl,f);ct=self.price_cost(c,tp,f);spec=c["contract_spec"]
        ref=contract_size(e,sl,5,min(500,100/(.2+cs/e)),cs/(e+sl),spec,require_contract=True,min_risk_budget=0.)[0]
        z=contract_size(e,sl,7.5,100/(.2+cs/e),cs/(e+sl),{**spec,"maxVol":min(spec["maxVol"],ref["contracts"]*3)},require_contract=True,min_risk_budget=0.)[0]
        err,p=liq.verify(c,z,5,NOW,self.price_cost,f,primary_leverage_cap=10)
        assert err is None
        return dict(reference_contracts=ref["contracts"],reference_net_tp_usd=ref["qty"]*(tp-e-ct),reference_planned_loss_usd=ref["reserve_usd"],reference_leverage=5,contracts=z["contracts"],position_usdt=z["notional"],v168_leverage=5,portfolio_reserved_risk_usd=z["reserve_usd"],v168_net_tp_usd=z["qty"]*(tp-e-ct),v168_reserved_margin_usd=z["notional"]/5+z["qty"]*cs,primary_liquidation_proof=self._bind_leverage_proof(p,c,z,5,NOW),primary_leverage_witness=dict(quantity=z))

def source(origin="NATIVE_BASE",derived=False):
    n=dict(symbol="LINK_USDT",signal_event_key="LINK_USDT:1:EVENT:1234",signal_id="SYNTHETIC_ONLY",v167_route="ST_M1_SHORT_PULLBACK",model_schema="SYNTHETIC",side=1,order_type="LIMIT",entry=10.,stop=9.85,tp=10.35,risk=.15,tick=.01,primary_target_origin=origin,target_kind="V1684_CONFIRMED_ZONE",v171_runner=True,bid=10.1,ask=10.11,quote_ts=NOW-1000,signal_known_ts=NOW-2000,entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=.0001,exit_slip_rate=.0001,spread_cost_rate=.0001,funding_rate=0.)
    n["primary_target_frozen"]=[n[k] for k in Engine.PRIMARY_TARGET_ID_FIELDS]
    n["contract_spec"]=dict(contractSize=1.,volUnit=1.,minVol=1.,maxVol=1000.,maxLeverage=10.)
    n["liquidation_metadata"]=dict(source=liq.DETAIL_SOURCE,received_ts=NOW-5000,fields={**n["contract_spec"],"symbol":n["symbol"],"countryConfigContractMaxLeverage":0,"minLeverage":1,"limitMaxVol":1000,"riskLimitType":"BY_VOLUME","riskLimitMode":"CUSTOM","riskLongShortSwitch":0,"liquidationFeeRate":.001,"riskLimitCustom":[dict(level=1,maxVol=1000,mmr=.005,imr=.1,maxLeverage=10)]})
    n["liquidation_mark"]=dict(source=liq.MARK_SOURCE,symbol=n["symbol"],exchange_ts=NOW-1000,received_ts=NOW-500,fair_price=10.1,bid=10.1,ask=10.11)
    c=dict(symbol=n["symbol"],event_id=n["signal_event_key"],signal_id=n["signal_id"],route=n["v167_route"],schema=n["model_schema"],side=n["side"],order_type=n["order_type"],entry=n["entry"],stop=n["stop"],tp=n["tp"],origin=origin,decision_ts=NOW,quote_ts=n["quote_ts"],signal_known_ts=n["signal_known_ts"])
    c["candidate_id"]=a.uid(c)
    d=dict(prepared_scope_sha256="c"*64,ordinal=3,tagged_full_candidate_sha256=hashlib.sha256(canonical(n).encode()).hexdigest()) if derived else None
    cid="DNA3:"+hashlib.sha256(canonical(d).encode()).hexdigest() if derived else c["candidate_id"]
    return dict(build_sha=BUILD,source_sha=SOURCE,scope="OFF_DNA3_NATURAL" if derived else "ACTUAL_NATIVE_RECEIPT",lookup_id=cid,derivation=d,normalized=c,native_candidate=n,book={"_v168_asof":NOW},quote=dict(symbol=n["symbol"],exchange_ts=NOW-1000,received_ts=NOW-500,bid=n["bid"],ask=n["ask"],available_contracts=None,size_source="UNAVAILABLE"),native_env={k:os.getenv(k) for k in ENV_KEYS})

class Tests(unittest.TestCase):
    def test_native_limit_normal_size_clone(self):
        eng=Engine();s=source(derived=True);old=copy.deepcopy(s)
        z=q.evaluate_source(eng,s,s["lookup_id"],NOW,BUILD)
        self.assertEqual(z["native"]["status"],"NATIVE_DRYRUN_PLAN_ONLY",z)
        self.assertEqual(eng.calls,[("NATIVE_BASE",False,True)])
        self.assertEqual(z["market_status"],"LIMIT_QUEUE_AND_FUTURE_FILL_UNKNOWN")
        self.assertEqual(s,old);self.assertIsNone(z["admission"]);self.assertIsNone(z["execution"]);self.assertIsNone(z["pnl"])
    def test_alt_guard_preserved_conditional_envelope(self):
        eng=Engine();s=source("ALTERNATIVE_BASE");old=copy.deepcopy(s)
        z=q.evaluate_source(eng,s,s["lookup_id"],NOW,BUILD)
        self.assertEqual(z["native"]["reason"],"ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",z)
        self.assertEqual(eng.calls,[("ALTERNATIVE_BASE",False,True)])
        self.assertEqual(z["conditional"]["status"],"CONDITIONAL_ONLY_NOT_ADMISSION")
        self.assertTrue(any(p.get("monetary_floor_met") and p["status"]=="CONDITIONAL_CEILING_TIER_PASS" for p in z["conditional"]["plans"]),z)
        self.assertEqual(s,old);self.assertIsNone(z["admission"]);self.assertIsNone(z["execution"]);self.assertIsNone(z["pnl"])
    def test_unknown_tier_no_size(self):
        eng=Engine();s=source();del s["native_candidate"]["liquidation_metadata"]
        z=q.evaluate_source(eng,s,s["lookup_id"],NOW,BUILD)
        self.assertEqual(z["status"],"UNKNOWN");self.assertEqual(eng.calls,[])
    def test_derived_identity_rejects_tampering(self):
        eng=Engine();s=source(derived=True);s["native_candidate"]["entry_fee_rate"]=.0
        z=q.evaluate_source(eng,s,s["lookup_id"],NOW,BUILD)
        self.assertEqual(z["reason"],"DERIVED_IDENTITY_MISMATCH");self.assertEqual(eng.calls,[])

if __name__=="__main__":unittest.main()
