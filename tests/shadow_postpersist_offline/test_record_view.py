import json,unittest
from dataclasses import replace
from types import SimpleNamespace
from packet import canonical,digest
from record_view import Evidence,ParentObjects,Rejected,git_oid,project

NOW=1797834067242
PRIOR=NOW-120000
INSTANCE="4"*32
SYM="SOL_USDT"
OPEN=NOW-60000
CLOSE=NOW-1

def parent_bundle(*, at=PRIOR, name=b"multi_scanner_state.json", mode=b"100644", instance=INSTANCE,
                  dir_name=b"state", dir_mode=b"40000", root_only=False):
    prior=canonical({"updated_ts":at,"main_summary":{"asof_ts":at},"alfa_runtime":{"instance":instance}})
    state_tree=mode+b" "+name+b"\0"+bytes.fromhex(git_oid(b"blob",prior))
    tree=state_tree if root_only else dir_mode+b" "+dir_name+b"\0"+bytes.fromhex(git_oid(b"tree",state_tree))
    commit=b"tree "+git_oid(b"tree",tree).encode()+b"\nauthor Offline Example <offline@example.invalid> 1700000000 +0000\ncommitter Offline Example <offline@example.invalid> 1700000000 +0000\n\nfixture-only\n"
    return git_oid(b"commit",commit),ParentObjects(commit,tree,state_tree,prior)

def model(funding_status):
    state={"updated_ts":NOW,"scan_started_ts":NOW-5000,"main_summary":{"asof_ts":NOW,"cycles":400},"irrelevant":"STATE_NOT_IN_PROJECTION"}
    op={"trade_id":"TEST-ID","symbol":SYM,"opened_ts":OPEN}
    cl={**op,"closed_ts":CLOSE,"reason":"STOP","net_usd":-1.01}
    old={"trade_id":"OLD-ID","symbol":SYM,"opened_ts":PRIOR-100,"closed_ts":PRIOR,"net_usd":0}
    h={**cl,"gross_r":-.9,"net_r":-1.0,"net_usd":-1.01,"funding_r":0.,"cost_r_estimate":.1,"exit":99.2,
       "cost_status":funding_status,"quality":"OBSERVED_M1","arbitrary":"NO_RAW_MEMORY"}
    e={"updated_ts":NOW,"active":[op],"closed":[cl,cl,old],"extra":"NO_RAW_EVENT"}
    m={"last_run_ts":NOW,"parallel_v164":{"books":{"V168_PROFIT_5_7":{
        "last_run_ts":NOW,"_v167_slots":["v168_sol_usdt"],"v168_sol_usdt_history":[h]}}}}
    data=(canonical(state),canonical(e),canonical(m))
    parent,objects=parent_bundle()
    s=SimpleNamespace(instance=INSTANCE,generation_ms=NOW,parent=parent,tree="5"*40,sealed_packet_sha256="6"*64,
        state_sha256=digest(data[0]),events_sha256=digest(data[1]),memory_sha256=digest(data[2]))
    return s,Evidence("DETACHED_BOUND_EVENT_FIXTURE",parent,PRIOR,*data,objects)

def trace():
    raw_id=f"{NOW}:{SYM}:raw:1";target_id=f"{NOW}:{SYM}:target:1"
    bad={"ts":NOW+60000,"open":100,"high":105,"low":99,"close":102,"volume":9}
    good={"ts":NOW-60000,"open":100,"high":105,"low":99,"close":102,"volume":None,"secret":"NEVER_COPY"}
    return {"source":{"fixture_run":"trusted-implied-source"}, "trace":{
        "market":{SYM:{"quote_fresh":True,"quote":{"quote_ts":NOW-10,"bid":100.1,"ask":100.2,"quote_valid":True,
            "irrelevant":"NEVER_COPY"},"closed_bars":{"M1":[good,bad]},"flow":{"trade_count":None,"qty":999},
            "executable_size":1831}},
        "route_results":{SYM:{"LOCAL":"OBSERVED","NO":"NOT_EVALUATED","arbitrary":"invalid reason text e.g. NEVER_COPY"}},
        "raw_candidates":[{"id":raw_id,"symbol":SYM,"route":"LOCAL","result":"UNRESOLVED","debug":"NEVER_COPY","geometry":{"side":1}}],
        "targets":[{"id":target_id,"raw_id":raw_id,"symbol":SYM,"route":"LOCAL","outcome":"ADMITTED",
            "geometry":{"entry":100,"stop":90,"tp":120,"api_key":"NEVER_COPY"},
            "costs":{"entry_fee_rate":.0002,"funding_account":"NEVER_COPY"},
            "sizing":{"contracts":1,"secret":"NEVER_COPY"}}]}}

class ViewTests(unittest.TestCase):
    def test_private_allowlist_never_serializes_unrecognized_raw_and_preserves_missingness(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        d=trace();raw=project(s,d,e);v=json.loads(raw)
        for marker in (b"NEVER_COPY",b"NO_RAW_MEMORY",b"NO_RAW_EVENT",b"STATE_NOT_IN_PROJECTION"):
            self.assertNotIn(marker,raw)
        q=v["market"][SYM]
        self.assertEqual(q["quote_clock"],"TICKER_CLOCK_UNRESOLVED");self.assertIsNone(q["executable_size"])
        self.assertEqual(q["closed_bars"]["M1"]["status"],"PARTIAL")
        self.assertEqual(q["closed_bars"]["M1"]["missing_volume_count"],1)
        self.assertEqual(len(q["closed_bars"]["M1"]["rows"]),1)
        self.assertEqual(v["market"]["LTC_USDT"]["status"],"NOT_EVALUATED_OR_MISSING")
        x=v["decisions"]
        self.assertEqual(x["raw_candidates"][0]["decision_status"],"NOT_EVALUATED_OR_UNKNOWN")
        self.assertIsNone(x["targets"][0]["signal_known_ts"])
        self.assertEqual(x["targets"][0]["outcome"],"ADMITTED")
        self.assertEqual(x["targets"][0]["expected_cost_inputs"]["entry_fee_rate"],.0002)
        self.assertIsNone(x["targets"][0]["expected_cost_inputs"]["exit_fee_rate"])
        self.assertEqual(v["paper_events"]["cycle"],400)
        self.assertEqual(v["paper_events"]["scan_started_ms"],NOW-5000)
    def test_no_fake_fill_cost_or_history_duplicate_when_real_per_cycle_scope_absent(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        d=trace();v=json.loads(project(s,d,None))
        self.assertEqual(v["paper_events"]["status"],"UNKNOWN_NO_VERIFIED_EVENT_WINDOW")
        self.assertEqual(v["paper_events"]["rows"],[])
        events=json.loads(project(s,d,e))["paper_events"]
        self.assertEqual(events["real_exchange_fill_status"],"NOT_APPLICABLE_PAPER")
        self.assertEqual(len(events["rows"]),2) # open + close, duplicate/old row not repeated
        a,b=events["rows"]
        self.assertEqual(a["kind"],"PAPER_MODELED_OPEN");self.assertIsNone(a["execution_price"])
        self.assertEqual(a["cost_status"],"UNKNOWN_NO_MATCHED_LEDGER_COST")
        self.assertEqual(b["kind"],"PAPER_MODELED_CLOSE");self.assertEqual(b["execution_price"],99.2)
        self.assertEqual(b["cost"]["funding_r"],0.0)
        self.assertIsNone(b["venue_receipt"]);self.assertEqual(b["cost"]["net_usd"],-1.01)
    def test_incomplete_funding_zero_is_unknown_not_settled_and_no_net_claim(self):
        s,e=model("FUNDING_HISTORY_UNAVAILABLE")
        closed=json.loads(project(s,trace(),e))["paper_events"]["rows"][-1]
        self.assertEqual(closed["cost_status"],"PARTIAL_PAPER_COST_ESTIMATE")
        self.assertEqual(closed["cost"]["cost_r_estimate"],.1)
        for k in ("funding_r","net_r","net_usd"): self.assertIsNone(closed["cost"][k])
    def test_stale_bbo_is_not_executable_and_exact_evidence_binding_never_substitutes(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        d=trace();d["trace"]["market"][SYM]["quote"]["quote_ts"]=NOW-99999
        q=json.loads(project(s,d,e))["market"][SYM]
        self.assertEqual(q["quote_status"],"UNKNOWN_OR_STALE")
        self.assertIsNone(q["quote"]["bid"]);self.assertIsNone(q["spread"])
        for field,value in (("verified_parent","f"*40),("events_bytes",e.events_bytes+b" "),
                            ("paper_memory_bytes",e.paper_memory_bytes+b" "),("local_state_bytes",e.local_state_bytes+b" "),
                            ("previous_generation_ms",NOW)):
            with self.subTest(field=field),self.assertRaises(Rejected):
                project(s,d,replace(e,**{field:value}))

    def test_unknown_not_evaluated_and_positive_typed_statuses(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        for result,outcome,expected in (("UNKNOWN","NOT_EVALUATED",("UNKNOWN","NOT_EVALUATED")),
            ("ABSTAIN","REJECTED",("OBSERVED","OBSERVED")),("UNKNOWN_NOT_OBSERVED","NOT_EVALUATED_NO_VIEW",("UNKNOWN","NOT_EVALUATED")),
            (True,120,("UNKNOWN","UNKNOWN"))):
            with self.subTest(result=result,outcome=outcome):
                d=trace();d["trace"]["raw_candidates"][0]["result"]=result;d["trace"]["targets"][0]["outcome"]=outcome
                got=json.loads(project(s,d,e))["decisions"];r=got["raw_candidates"][0];t=got["targets"][0]
                self.assertEqual((r["decision_status"],t["decision_status"]),expected)
                self.assertEqual(r["result"],result if type(result) is str else None)
                self.assertEqual(t["outcome"],outcome if type(outcome) is str else None)

    def test_depth_and_trade_clocks_counts_and_explicit_missingness(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        def flow_view(flow):
            d=trace();d["trace"]["market"][SYM]["flow"]=flow
            return json.loads(project(s,d,e))["market"][SYM]
        valid=dict(depth_ts=NOW-9,depth_received_ts=NOW-8,depth_qty_imbalance=.3,
                   trade_ts=NOW-6,trade_received_ts=NOW-2,trade_count=7,trade_imbalance=-.2)
        v=flow_view(valid)
        self.assertEqual(v["flow_status"],dict(depth="OBSERVED",trades="OBSERVED"))
        self.assertFalse(v["flow_missing"]);self.assertEqual(v["flow"]["trade_count"],7)
        for bad in (
            dict(depth_ts=NOW+1,depth_received_ts=NOW-10,trade_ts=NOW+2,trade_received_ts=NOW+3,trade_count=-1),
            dict(depth_ts=NOW-2,depth_received_ts=NOW-3,trade_ts=NOW-2,trade_received_ts=NOW-3,trade_count=7),
            dict(depth_ts=True,trade_count=True),
            dict(depth_ts=NOW-30001,depth_received_ts=NOW-30000,trade_ts=NOW-30001,trade_received_ts=NOW-30000),
        ):
            with self.subTest(bad=bad):
                v=flow_view({**valid,**bad})
                self.assertEqual(v["flow_status"],dict(depth="UNKNOWN",trades="UNKNOWN"))
                self.assertEqual(set(v["flow_missing"]),set(v["flow"]))
        v=flow_view({**valid,"trade_count":0,"trade_ts":None})
        self.assertEqual(v["flow_status"]["trades"],"OBSERVED_EMPTY")
        self.assertEqual(v["flow"]["trade_count"],0);self.assertIsNone(v["flow"]["trade_imbalance"])
        for bad in (101,1.0,"1",10**400):
            with self.subTest(count=type(bad)):
                self.assertEqual(flow_view({**valid,"trade_count":bad})["flow_status"]["trades"],"UNKNOWN")

    def test_parent_window_derives_time_from_immutable_tree_not_claim(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        self.assertEqual(json.loads(project(s,trace(),e))["paper_events"]["previous_generation_ms"],PRIOR)
        # Independent dimensions, including correctly computed object IDs with disallowed leaf name/mode.
        with self.assertRaises(Rejected):project(s,trace(),replace(e,previous_generation_ms=NOW-2))
        with self.assertRaises(Rejected):project(s,trace(),replace(e,parent_objects=None))
        for change in (dict(commit=e.parent_objects.commit+b" "),dict(tree=e.parent_objects.tree+b" "),dict(state_tree=e.parent_objects.state_tree+b" "),
                       dict(state=parent_bundle(at=NOW-2)[1].state)):
            with self.subTest(which=tuple(change)),self.assertRaises(Rejected):
                project(s,trace(),replace(e,parent_objects=replace(e.parent_objects,**change)))
        for pair in (dict(name=b"other.json"),dict(mode=b"120000"),dict(instance="1"*32),dict(root_only=True),
                     dict(dir_name=b"elsewhere"),dict(dir_mode=b"160000")):
            with self.subTest(pair=pair),self.assertRaises(Rejected):
                pin,objects=parent_bundle(**pair)
                project(replace_ns(s,parent=pin),trace(),replace(e,verified_parent=pin,parent_objects=objects))

    def test_causality_bad_close_produces_neither_phony_open_nor_close(self):
        s,e=model("FUNDING_SETTLED_RATE_MARK_PROXY")
        d=json.loads(e.events_bytes)
        for value in (OPEN-1,True,NOW+1,"1797834060000"):
            with self.subTest(value=value):
                row={**d["closed"][0],"closed_ts":value}
                bad=canonical({**d,"active":[],"closed":[row]})
                r=json.loads(project(replace_ns(s,events_sha256=digest(bad)),trace(),replace(e,events_bytes=bad)))
                self.assertEqual(r["paper_events"]["rows"],[])
                self.assertEqual(r["paper_events"]["unusable_event_rows"],1)

def replace_ns(obj,**kw):return SimpleNamespace(**{**vars(obj),**kw})

if __name__=="__main__":unittest.main()
