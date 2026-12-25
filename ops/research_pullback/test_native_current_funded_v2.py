"""Five targeted SYNTHETIC current-funded OFF checks; no market evidence."""
import copy, json, unittest
from datetime import datetime, timezone
import alfa_native_abcd_prospective as a
import alfa_native_funded_reprice as r
import alfa_primary_liquidation as liq

NOW=int(datetime(2026,12,24,7,30,tzinfo=timezone.utc).timestamp()*1000)
TICK=.01
def cost(c,f,x):
    e=c["entry"]; reserve=max(.0006,18*max(0.,c["side"]*f["funding_rate"]))
    return (f["entry_fee"]+f["entry_slip"])*e+(f["exit_fee"]+f["exit_slip"]+f["spread"])*x+.0004*max(e,x)+reserve*e

def candidate(e,t,qt):
    c=dict(symbol="SOL_USDT",event_id="SOL_USDT:1:EVENT:2468",signal_id="synthetic",route="SMC_ACCUMULATION",schema="SYNTHETIC",side=1,order_type="MARKET",entry=e,stop=9.92,tp=10.2)
    c.update(candidate_id=a.uid(c),decision_ts=t,quote_ts=qt,signal_known_ts=NOW-2000,origin="NATIVE_BASE",frozen=[c[k] for k in a.IDENTITY],dynamic_limit=False,gates=dict.fromkeys(a.GATES,"PASS"),cat_a_reasons=[])
    f=dict(phase="ACTUAL_FINAL",asof=t,cash=100.,reserved_margin=0.,reserved_risk=0.,reserved_notional=0.,notional_cap=1000.,contracts=75.,step=1.,contract_size=1.,qty=75.,tick=TICK,leverage=8,entry_fee=.0002,exit_fee=.0002,entry_slip=.0001,exit_slip=.0001,spread=.0002,funding_rate=0.,funding_reserve=.0006,contract_min=1.,contract_max=75.,contract_leverage_max=10.,funded_balance=100.,funded_equity=100.,portfolio_risk_cap=15.,used_slots=0,cost_provenance="NATIVE_STRESSED_COST",funding_provenance="NATIVE_STRESSED_RESERVE")
    f.update(loss_cost_per_unit=cost(c,f,c["stop"]),gain_cost_per_unit=cost(c,f,c["tp"]))
    f.update(planned_loss=75*(e-c["stop"]+f["loss_cost_per_unit"]),net_tp=75*(c["tp"]-e-f["gain_cost_per_unit"]),reserved_new_margin=75*e/8+75*f["loss_cost_per_unit"])
    c["funded"]=f
    return c

def quote(c,receive):
    return dict(symbol=c["symbol"],exchange_ts=c["quote_ts"],received_ts=receive,bid=round(c["entry"]-.01,2),ask=c["entry"],available_contracts=75,size_source="NATIVE_EXECUTABLE_CONTRACTS")

def native_fixture(c,q):
    f=c["funded"]
    m=dict(source=liq.DETAIL_SOURCE,received_ts=c["decision_ts"]-100,fields=dict(symbol=c["symbol"],countryConfigContractMaxLeverage=0,minLeverage=1,maxLeverage=10,contractSize=1,volUnit=1,minVol=1,maxVol=75,limitMaxVol=75,riskLimitType="BY_VOLUME",riskLimitMode="CUSTOM",riskLongShortSwitch=0,liquidationFeeRate=.001,riskLimitCustom=[dict(level=1,maxVol=75,mmr=.005,imr=.1,maxLeverage=10)]))
    mark=dict(source=liq.MARK_SOURCE,symbol=c["symbol"],exchange_ts=q["exchange_ts"],received_ts=q["received_ts"],fair_price=q["ask"],bid=q["bid"],ask=q["ask"])
    nz=dict(contracts=f["contracts"],qty=f["qty"],contract_size=f["contract_size"],contract_step=f["step"])
    n={k:c[k] for k in ("symbol","side","entry","stop","order_type")}
    n.update(bid=q["bid"],ask=q["ask"],liquidation_metadata=m,liquidation_mark=mark)
    why,proof=liq.verify(n,nz,f["leverage"],c["decision_ts"],lambda _,x,__ : cost(c,f,x),f["funding_reserve"],primary_leverage_cap=10)
    assert why is None
    # Fixture attestation, not independent evaluation of the native planner.
    # Lower levels are deliberately constrained by funded collateral; selected
    # exact 75 native contracts at the first fitting L=8. Real source adapter
    # must reproduce ALL exact native sizing attempts before returning this.
    trials=[]
    for L in range(1,11):
        k=min(75,int(100/(c["entry"]/L+f["loss_cost_per_unit"])),int(7.5/(c["entry"]-c["stop"]+f["loss_cost_per_unit"])))
        trials.append(dict(leverage=L,status="SAFE_NATIVE",contracts=k,reason=None))
    return dict(candidate_id=c["candidate_id"],decision_ts=c["decision_ts"],funded=copy.deepcopy(f),policy=a.NATIVE_V2_POLICY,quote=copy.deepcopy(q),liquidation_metadata=m,liquidation_mark=mark,liquidation_proof=proof,trials=trials)

def fixtures():
    first=NOW+60000; end=first+60000; qt=end+1000; rt=qt+100; now=rt+100
    c=candidate(10.,NOW,NOW-200); b=candidate(9.97,now,qt)
    q=quote(b,rt)
    i=dict(candidate=c,native_expiry_ts=NOW+5*60000,native_final_reason="ALFA_PRIMARY_NET_RR_LT_1_93",all_nonmonetary_gates_verified=True)
    f=dict(asof=now,bars=[dict(ts=first,known_ts=end,open=9.94,high=9.99,low=9.93,close=9.96)],quote=q,reprice_candidate=b,coverage="COMPLETE_RECEIPTS",first_quote_after_confirmation=dict(status="FIRST_USABLE_QUOTE",after_ts=end),invalidation=dict(from_ts=NOW,through_ts=rt,status="NO_TOUCH"))
    receipts={c["candidate_id"]:native_fixture(c,quote(c,NOW-100)),b["candidate_id"]:native_fixture(b,q)}
    return i,f,receipts

def run(i,f,receipts,native=True):
    c=i["candidate"]; b=f["reprice_candidate"]
    src={("INITIAL",c["candidate_id"],c["decision_ts"]):copy.deepcopy(i),("FOLLOWUP",c["candidate_id"],f["asof"]):copy.deepcopy(f)}
    funds={(x["candidate_id"],x["decision_ts"]):dict(candidate_id=x["candidate_id"],decision_ts=x["decision_ts"],funded=copy.deepcopy(x["funded"])) for x in (c,b)}
    evidence={(v["candidate_id"],v["decision_ts"]):copy.deepcopy(v) for v in receipts.values()}
    return r.observe_native_pullback_current_funded_v2(i,f,verify_source=lambda *k:src.get(k),verify_funded=lambda *k:funds.get(k),verify_native_v2=(lambda *k:evidence.get(k)) if native else None)

class Focus(unittest.TestCase):
    def test_native_l8_natural_pullback(self):
        i,f,receipts=fixtures(); original=copy.deepcopy((i,f,receipts)); z=run(i,f,receipts)
        self.assertEqual(z["A"]["reason"],"NET_RR_LT_1_93",z)
        self.assertEqual(z["B"]["status"],"ELIGIBLE",z)
        self.assertEqual(z["B"]["funded_plan"]["selected_leverage"],8)
        self.assertEqual(z["B"]["funded_plan"]["desired_tp_supported"],[10,15])
        self.assertEqual((i,f,receipts),original)
        self.assertIsNone(z["execution"]);self.assertIsNone(z["pnl"])
        print("SYNTHETIC B",z["B"]["funded_plan"])
    def test_missing_v2_source(self):
        i,f,receipts=fixtures();z=run(i,f,receipts,native=False);self.assertEqual(z["B"]["status"],"UNKNOWN")
    def test_unverified_displayed_size(self):
        i,f,receipts=fixtures();f["quote"]["available_contracts"]=None;z=run(i,f,receipts);self.assertEqual(z["B"]["reason"],"EXECUTABLE_SIZE_UNKNOWN")
    def test_missing_tier(self):
        i,f,receipts=fixtures();b=f["reprice_candidate"];del receipts[b["candidate_id"]]["liquidation_metadata"]["fields"]["riskLimitCustom"];z=run(i,f,receipts);self.assertEqual(z["B"]["status"],"UNKNOWN")
    def test_selection_unknown(self):
        i,f,receipts=fixtures();b=f["reprice_candidate"];receipts[b["candidate_id"]]["trials"][8]["status"]="UNKNOWN";z=run(i,f,receipts);self.assertEqual(z["B"]["reason"],"NATIVE_V2_SELECTION_UNKNOWN")

if __name__=="__main__": unittest.main()
