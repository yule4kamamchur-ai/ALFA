from copy import deepcopy
import unittest
from alfa_paired_pullback_terminal_summary import summarize,digest
from alfa_native_abcd_prospective import uid
from alfa_native_funded_reprice import report as prior_decision_report

T=1800000000000
ASOF=T+700000

def fixture(n=1, reverse=False):
    def plan(entry,ts):
        p=dict(symbol="SOL_USDT",event_id=f"SOL_USDT:1:EVENT:{n}",signal_id=f"raw:{n}",route="MEMORY_RETEST",
            schema="frozen",side=1,order_type="MARKET",entry=entry,stop=98,tp=103,decision_ts=ts)
        p["candidate_id"]=uid(p);return p
    a,b=(plan(100,T),plan(99,T+60000))
    sel=dict(instance="synthetic-fixture",source="test-only-pinned",D0=T,basis_usdt=100,
        population="SYNTHETIC_ONLY",cost_policy="cost-v1",exit_policy="protected-native-v1",A=a,B=b)
    native=prior_decision_report({"status":"ELIGIBLE"},{"status":"ELIGIBLE"})
    def row(arm,p,price,stop=False):
        ts=p["decision_ts"];oid=f"order:{n}:{arm}";fid=f"fill:{n}:{arm}"
        entry=p["entry"];opened=ts+2000;closed=T+360000+(1000 if arm=="B" else 0)
        return dict(candidate_id=p["candidate_id"],decision_ts=ts,native_report=native,state="SETTLED",
           funded=dict(status="ELIGIBLE",scope="FINAL",candidate_id=p["candidate_id"],decision_ts=ts,qty=1,
                       contracts=2,contract_size=.5,step=1,quote={"symbol":p["symbol"],"exchange_ts":ts-20,
                         "received_ts":ts-10,"size_source":"NATIVE_EXECUTABLE_CONTRACTS","available_contracts":2}),
           placement=dict(order_id=oid,placed_ts=ts+100,expiry_ts=ts+180000),
           fill=dict(order_id=oid,evidence="ATTESTED_EXECUTION",fill_ts=opened,known_ts=opened+10,fill_id=fid,
                  qty=1,contracts=2,contract_size=.5,step=1,price=entry),
           settlement=dict(fill_id=fid,settlement_id=f"settle:{n}:{arm}",complete=True,closed_ts=closed,label_available_ts=closed+50,
                  qty=1,original_stop=98,original_tp=103,population=sel["population"],cost_policy=sel["cost_policy"],exit_policy=sel["exit_policy"],full_close=True,partial_exit_count=0,
                  funding_complete=True,cost_complete=True,price=98 if stop else 103,fee_usdt=.2,
                  nonembedded_spread_usdt=.1,nonembedded_slip_usdt=.1,signed_funding_debit_usdt=0,
                  spread_treatment="SEPARATE_EXPLICIT",slip_treatment="SEPARATE_EXPLICIT"),
           excursion=dict(coverage="COMPLETE_FILL_TO_EXIT",start_ms=opened,end_ms=closed,known_ts=closed+80,
                          low=98 if stop else entry-.5,high=entry+.5 if stop else 103))
    x,y=row("A",a,100,not reverse),row("B",b,99,reverse)
    return dict(selection=sel,A=x,B=y)

def grant(*rows):
    out=set()
    for item in rows:
        s=item["selection"];out.add(("FROZEN_SELECTION",digest(s)))
        for arm in ("A","B"):
            r=item.get(arm)
            if not isinstance(r,dict):continue
            out.add(("LIFECYCLE",digest({"selection":s,"arm":arm,"record":r})))
            out.add(("DECISION",digest({"selection":s,"arm":arm,"native_report":r["native_report"]})))
            if isinstance(r.get("funded"),dict):out.add(("FUNDED",digest({"selection":s,"arm":arm,"receipt":r["funded"]})))
    return frozenset(out)

class Review(unittest.TestCase):
    def test_paired_realized_receipt_costs_and_excursion(self):
        a,b=fixture(1),fixture(2,True)
        # Explicit signed funding credit for B first; adverse debit for second A.
        a["B"]["settlement"]["signed_funding_debit_usdt"]=-.1
        b["A"]["settlement"]["signed_funding_debit_usdt"]=.1
        out=summarize([a,b],ASOF,grant(a,b))
        z=out["results"]["SYNTHETIC_ONLY"]
        self.assertEqual(out["unique_events"],2)
        self.assertEqual(out["paired_settled"],2)
        self.assertAlmostEqual(z["A"]["net"],.1)
        self.assertAlmostEqual(z["B"]["net"],2.3)
        self.assertAlmostEqual(z["paired_delta_usdt"],2.2)
        self.assertAlmostEqual(z["A"]["pf"],2.5/2.4)
        self.assertAlmostEqual(z["B"]["pf"],3.7/1.4)
        self.assertAlmostEqual(z["B"]["ev"],1.15)
        self.assertEqual(z["A"]["wr"],.5)
        self.assertEqual(z["A"]["excursion_N"],2)
        self.assertIsNone(out["results"]["PAPER_RECEIPTS"]["A"]["net"])
    def test_touch_unknown_reject_and_no_fill_are_not_zero(self):
        a,b,c=fixture(1),fixture(2),fixture(3)
        # Use the exact existing V2 decision report semantics A monetary refusal/B candidate.
        native=prior_decision_report({"status":"REJECT","reason":"NET_TP_LT_10"},{"status":"ELIGIBLE"})
        a["A"].update(state="GATE_REJECT",native_report=native,fill=None)
        a["B"].update(state="TOUCH_ONLY",native_report=native,fill=None)
        b["B"].update(state="FILL_OBSERVED",settlement=None)
        c["B"].update(state="PROVEN_NO_FILL",fill=None,no_fill_terminal_ts=T+300000,
                      label_available_ts=T+300100,no_fill_complete=True)
        g=grant(a,b,c)
        z=summarize([a,b,c],ASOF,g)
        self.assertEqual(z["coverage"]["A"]["GATE_REJECT"],1)
        self.assertEqual(z["coverage"]["B"]["TOUCH_ONLY"],1)
        self.assertEqual(z["coverage"]["B"]["FILL_OBSERVED"],1)
        self.assertEqual(z["coverage"]["B"]["PROVEN_NO_FILL"],1)
        self.assertEqual(z["paired_settled"],0)
        self.assertIsNone(z["results"]["SYNTHETIC_ONLY"]["A"]["net"])
        self.assertIsNone(z["results"]["SYNTHETIC_ONLY"]["B"]["pf"])
        empty=summarize([],ASOF)
        self.assertEqual(empty["paired_settled"],0)
        self.assertIsNone(empty["results"]["PAPER_RECEIPTS"]["A"]["net"])
    def test_funding_and_clocks_fail_closed(self):
        a,b,c=fixture(1),fixture(2),fixture(3)
        a["B"]["settlement"]["funding_complete"]=False
        b["A"]["settlement"]["label_available_ts"]=ASOF+1
        c["B"]["settlement"]["spread_treatment"]="IN_FILL_PRICES" # nonzero double counting
        z=summarize([a,b,c],ASOF,grant(a,b,c))
        self.assertEqual(z["paired_settled"],0)
        self.assertEqual(z["coverage"]["B"]["UNKNOWN"],2)
        self.assertEqual(z["coverage"]["A"]["UNKNOWN"],1)
        x=fixture(9)
        x["B"]["excursion"]["low"]=None
        o=summarize([x],ASOF,grant(x))
        self.assertEqual(o["paired_settled"],1)
        self.assertIsNone(o["results"]["SYNTHETIC_ONLY"]["B"]["mfe_usdt"])
        # Missing separate decision proof cannot be replaced by lifecycle proof alone.
        missing=frozenset(i for i in grant(x) if i[0]!="DECISION")
        self.assertEqual(summarize([x],ASOF,missing)["paired_settled"],0)
    def test_no_selection_alias_or_unequal_funded_size(self):
        a=fixture(1);repeat=deepcopy(a);diff=deepcopy(a)
        diff["B"]["settlement"]["fee_usdt"]=.99
        z=summarize([a,repeat,diff],ASOF,grant(a,repeat,diff))
        self.assertEqual(z["unique_events"],1);self.assertEqual(z["conflicting_events"],1)
        self.assertEqual(z["paired_settled"],0)
        b,c=fixture(2),fixture(3)
        c["B"]["fill"]["fill_id"]=b["A"]["fill"]["fill_id"];c["B"]["settlement"]["fill_id"]=c["B"]["fill"]["fill_id"]
        z=summarize([b,c],ASOF,grant(b,c))
        self.assertEqual(z["alias_excluded"],2);self.assertEqual(z["paired_settled"],0)
        p=fixture(9)
        for field in ("funded","fill"):
            p["B"][field]["contracts"]=4;p["B"][field]["qty"]=2
        p["B"]["funded"]["quote"]["available_contracts"]=4;p["B"]["settlement"]["qty"]=2
        z=summarize([p],ASOF,grant(p))
        self.assertEqual(z["mismatched_size_or_identity"],1)
        self.assertEqual(z["paired_settled"],0)
        self.assertEqual(summarize([p],ASOF)["unbound_input_rows"],1)
        # A settlement reused in a second event that is NOT a matched pair also excludes the first.
        a,b=fixture(1),fixture(2)
        b["A"]["state"]="TOUCH_ONLY";b["A"]["fill"]=None
        b["B"]["settlement"]["settlement_id"]=a["B"]["settlement"]["settlement_id"]
        self.assertEqual(summarize([a,b],ASOF,grant(a,b))["alias_excluded"],1)
        x=fixture(5);x["A"]["settlement"]["partial_exit_count"]=1
        self.assertEqual(summarize([x],ASOF,grant(x))["paired_settled"],0)

if __name__=="__main__":unittest.main(verbosity=2)
