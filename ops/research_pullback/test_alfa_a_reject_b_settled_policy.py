"""Two new targeted synthetic contract tests only; no old suites are run."""
from copy import deepcopy
import unittest
from alfa_a_reject_b_settled_policy import (
    summarize_policy, frame_coverage, VERSION, A_POLICY, B_POLICY, NATIVE_POLICY, B_REPORT,
)
from alfa_paired_pullback_terminal_summary import digest
from test_alfa_paired_pullback_terminal_summary import fixture,grant,T,ASOF
from alfa_native_abcd_prospective import uid

def policy_fixture(n=1):
    r=fixture(n);s=r["selection"];a=s["A"];b=s["B"];B=r["B"]
    s["source"]="1"*40
    for x in (a,b):
        x["stop"]=98.5;x["tp"]=102.5;x["candidate_id"]=uid(x)
    t=T+130000;b["decision_ts"]=t
    native={"version":B_REPORT,"A":{"status":"REJECT","reason":"NET_TP_LT_10"},
            "B":{"status":"ELIGIBLE","funded_plan":{"qty":4,"contracts":8,"notional":396,
                "selected_leverage":5,"planned_loss":2.4,"net_tp":13.6,"net_rr":13.6/2.4,"reserved_margin":79.6,"desired_tp_supported":[10]}},
            "execution":None,"pnl":None}
    r["A"]={"candidate_id":a["candidate_id"],"decision_ts":T,"native_report":native,
            "state":"GATE_REJECT","placement":None,"fill":None,"settlement":None}
    B.update(candidate_id=b["candidate_id"],decision_ts=t,native_report=native)
    B["funded"].update(candidate_id=b["candidate_id"],decision_ts=t,qty=4,contracts=8)
    B["funded"]["quote"].update(exchange_ts=t-20,received_ts=t-10,available_contracts=8)
    B["placement"].update(placed_ts=t+100,expiry_ts=t+180000)
    B["fill"].update(fill_ts=t+2000,known_ts=t+2010,qty=4,contracts=8)
    z=B["settlement"];z.update(original_stop=98.5,original_tp=102.5,price=102.5,qty=4)
    B["excursion"].update(start_ms=t+2000,high=102.5,low=98.9)
    e={k:s[k] for k in ("instance","source","D0","A","population","basis_usdt","cost_policy","exit_policy")}
    e.update(version=VERSION,A_policy=A_POLICY,B_policy=B_POLICY,native_funded_policy=NATIVE_POLICY,
             A_status="REJECT",A_reason="NET_TP_LT_10",all_nonmonetary_gates_pass=True,
             source_blob="2"*40,frozen_ms=T+1000,native_expiry_ts=T+300000,
             frozen_size=dict(qty=4,contracts=8,contract_size=.5,step=1,tick=.5))
    r["enrollment"]=e
    r["A_no_entry"]=dict(status="VERIFIED_FINAL_NO_ENTRY",candidate_id=a["candidate_id"],event_id=a["event_id"],
         reason="NET_TP_LT_10",decision_ts=T,coverage_start_ms=T,ledger_scope="COMPLETE_NATIVE_EVENT",
         ledger_ref="3"*40,ledger_blob="4"*40,placements=0,fills=0,settlements=0,
         coverage_end_ms=z["closed_ts"],known_ms=z["closed_ts"]+100)
    r["B_policy_receipt"]=dict(version=B_POLICY,native_report_version=B_REPORT,native_funded_policy=NATIVE_POLICY,candidate_id=b["candidate_id"],
         decision_ts=t,event_id=b["event_id"],side=b["side"],funded_digest=digest(B["funded"]),
         fill_digest=digest(B["fill"]),settlement_digest=digest(z),native_report_digest=digest(native),
         admission_guard="VERIFIED_NATIVE_SLOT_MARGIN_RISK_COST",exit_ordering="VERIFIED_NATIVE_TERMINAL_ORDER",
         closure_reason="TP",closed_ts=z["closed_ts"],terminal_ref="5"*40,terminal_blob="6"*40,
         order_id=B["placement"]["order_id"],settlement_id=z["settlement_id"],known_ms=z["closed_ts"]+100)
    return r

def proofs(*rows,skip=frozenset()):
    g=set(grant(*rows))
    for r in rows:
        g.add(("D0_POLICY_ENROLLMENT",digest(r["enrollment"])))
        g.add(("A_FINAL_NO_ENTRY",digest({"enrollment":r["enrollment"],"A":r["A"],"receipt":r["A_no_entry"]})))
        g.add(("B_NATIVE_POLICY_TERMINAL",digest({"enrollment":r["enrollment"],"selection":r["selection"],"receipt":r["B_policy_receipt"]})))
    return frozenset(x for x in g if x[0] not in skip)

class Policy(unittest.TestCase):
    def test_confirmed_A_final_no_entry_is_zero_policy_contribution_not_trade_metrics(self):
        r=policy_fixture()
        z=summarize_policy([r,deepcopy(r)],ASOF,proofs(r))
        q=z["results_by_population"]["SYNTHETIC_ONLY"]
        self.assertEqual(z["unique_D0_events"],1)
        self.assertEqual(z["matched_policy_events"],1)
        self.assertEqual(q["A_policy_contribution_usdt"],0)
        self.assertIsNone(q["A_trade_metrics"])
        self.assertAlmostEqual(q["B_settled_trade"]["net"],13.6)
        self.assertAlmostEqual(q["B_minus_A_policy_contribution_usdt"],13.6)
        self.assertIsNone(q["B_settled_trade"]["pf"])
        self.assertIsNone(z["results_by_population"]["PAPER_RECEIPTS"]["B_minus_A_policy_contribution_usdt"])
        # A native terminal no-entry even with B pending gives no comparison;
        # receipt must have matured and record B's independently verified close.
        r2=policy_fixture(2);r2["B"]["state"]="FILL_OBSERVED";r2["B"]["settlement"]=None
        z=summarize_policy([r2],ASOF,proofs(r2))
        self.assertEqual(z["A_coverage"]["VERIFIED_NO_ENTRY"],1)
        self.assertEqual(z["B_coverage"]["FILL_OBSERVED"],1)
        self.assertEqual(z["matched_policy_events"],0)
        self.assertIsNone(z["results_by_population"]["SYNTHETIC_ONLY"]["A_policy_contribution_usdt"])

    def test_unknown_or_incomplete_no_entry_never_zero_and_receipt_boundaries(self):
        r=policy_fixture();z=summarize_policy([r],ASOF,proofs(r,skip=frozenset({"A_FINAL_NO_ENTRY"})))
        self.assertEqual(z["A_coverage"]["UNKNOWN"],1)
        self.assertEqual(z["B_coverage"]["SETTLED"],1)
        self.assertEqual(z["matched_policy_events"],0)
        self.assertIsNone(z["results_by_population"]["SYNTHETIC_ONLY"]["A_policy_contribution_usdt"])
        for name,mutate in (
            ("clock_cut_before_B_close",lambda x:x["A_no_entry"].update(coverage_end_ms=x["B"]["settlement"]["closed_ts"]-1)),
            ("A_placement_present",lambda x:x["A"].update(placement={"order_id":"known-order"})),
            ("A_unknown",lambda x:x["A"].update(state="UNKNOWN")),
            ("B_no_terminal_order_proof",lambda x:x["B_policy_receipt"].update(exit_ordering="UNKNOWN")),
            ("late_B_receipt",lambda x:x["B_policy_receipt"].update(known_ms=ASOF+1)),
            ("late_freeze",lambda x:x["enrollment"].update(frozen_ms=x["selection"]["B"]["decision_ts"])),
            ("B_touch_only",lambda x:x["B"].update(state="TOUCH_ONLY",fill=None)),
            ("frozen_size_mismatch",lambda x:x["enrollment"]["frozen_size"].update(qty=5,contracts=10)),
        ):
            with self.subTest(name=name):
                p=policy_fixture(3);mutate(p);z=summarize_policy([p],ASOF,proofs(p))
                self.assertEqual(z["matched_policy_events"],0)
                self.assertIsNone(z["results_by_population"]["SYNTHETIC_ONLY"]["B_minus_A_policy_contribution_usdt"])
        # Old signal-only version cannot masquerade as the current-funded V2 report.
        p=policy_fixture(4);p["B"]["native_report"]["version"]=B_POLICY
        self.assertEqual(summarize_policy([p],ASOF,proofs(p))["matched_policy_events"],0)

    def test_native_expiry_requires_complete_A_no_entry_even_if_B_closes_earlier(self):
        r=policy_fixture(5);z=r["B"]["settlement"];closed=T+200000;expiry=r["enrollment"]["native_expiry_ts"]
        self.assertLess(closed,expiry)
        z.update(closed_ts=closed,label_available_ts=closed+50)
        r["B"]["excursion"].update(end_ms=closed,known_ts=closed+80)
        r["B_policy_receipt"].update(closed_ts=closed,known_ms=closed+100,settlement_digest=digest(z))
        # Positive but prematurely cut A ledger: NO_ENTRY cannot be verified.
        r["A_no_entry"].update(coverage_end_ms=closed,known_ms=closed+100)
        p=summarize_policy([r],ASOF,proofs(r))
        self.assertEqual(p["B_coverage"]["SETTLED"],1)
        self.assertEqual(p["A_coverage"]["UNKNOWN"],1)
        self.assertEqual(p["matched_policy_events"],0)
        self.assertIsNone(p["results_by_population"]["SYNTHETIC_ONLY"]["A_policy_contribution_usdt"])
        # Exact native expiry counts only once receipt is available.
        r["A_no_entry"].update(coverage_end_ms=expiry,known_ms=expiry+100)
        p=summarize_policy([r],expiry-1,proofs(r))
        self.assertEqual(p["A_coverage"]["UNKNOWN"],1)
        self.assertEqual(p["matched_policy_events"],0)
        p=summarize_policy([r],ASOF,proofs(r))
        self.assertEqual(p["A_coverage"]["VERIFIED_NO_ENTRY"],1)
        self.assertEqual(p["matched_policy_events"],1)
        self.assertAlmostEqual(p["results_by_population"]["SYNTHETIC_ONLY"]["B_minus_A_policy_contribution_usdt"],13.6)

if __name__=="__main__":unittest.main(verbosity=2)
