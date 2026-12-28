"""Synthetic cross-link checks, no native scanner calls."""
import copy
import unittest
import alfa_candidate_receipts_v2 as v2
import alfa_market_receipt_provenance as market
from research import prospective_receipt_link as pr
NOW=1798026104645
SYM="NEAR_USDT"
ID=f"{NOW}:{SYM}:target:1"
B="b"*40
D="d"*64
Q="c"*64

def fixture(admitted=True):
    c=dict(symbol=SYM,signal_event_key=SYM+":1:EVENT:432",signal_id="synthetic",
           v167_route="SMC_ORDER_BLOCK",model_schema="MEXC_V171_SMC",side=1,order_type="LIMIT",
           entry=2.164,stop=2.124,tp=2.248,primary_target_origin="NATIVE_BASE",
           signal_known_ts=NOW-1000,quote_ts=NOW-500,target_kind="DETECTOR",tick=.001)
    c["primary_target_frozen"]=[c[k] for k in ("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")]
    outcome="ADMITTED" if admitted else "ALFA_PRIMARY_NET_TP_LT_10"
    trace=[]
    with v2.capture():
        v2.target(c,NOW,1)
        v2.begin(c,NOW)
        v2.fields(c,net_tp=15.,planned_loss=7.5,net_rr=2.,leverage=4.)
        if admitted:
            v2.placed(c,dict(trade_id="synthetic",signal_id="synthetic",signal_event_key=c["signal_event_key"],
                             entry=c["entry"],initial_stop=c["stop"],tp=c["tp"],placed_ts=NOW,opened_ts=None,
                             phase="PENDING_LIMIT"))
        pools=[{id(c)}]*5+[{id(c)} if admitted else set()]
        v2.finish([(1,c,dict(preview_eligible=True,money_ok=True,net_tp_usd=30.,planned_loss_usd=7.5))],
                  [dict(id=ID,outcome=outcome)],trace,pools)
    target=dict(id=ID,outcome=outcome,symbol=SYM,route=c["v167_route"],
                geometry={k:c[k] for k in ("signal_event_key","signal_id","side","order_type","entry","stop","tp")},
                raw_id=f"{NOW}:{SYM}:raw:1")
    d=dict(version="ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2",ordinary_run=123,asof_ts=NOW,
           candidate_receipts=trace[0],targets=[target])
    r=trace[0]["rows"][0];var=r["variant_id"]
    record=dict(symbol=SYM,tf="Min5",open_ms=NOW//300000*300000-300000,
                bar_sha256=D,batch_id=Q,child_ids=[],known=[NOW+10,25])
    rid=market.sha(record)
    source=dict(source_kind="CONFIRMED_SWING",symbol=SYM,step=300000,confirmed_ms=NOW-10000,
                native_level=c["tp"],observed_clock=[NOW+20,30],input_known_clock=[NOW+10,25],
                input_decode_receipt_clock=[NOW+5,22],input_receipt_ids=[rid])
    source["source_id"]=market.sha(source);sid=market.sha(source)
    tr=dict(actual_target_id=ID,actual_variant_id=var,actual_binding_status="BOUND_ACTUAL_NATIVE_TARGET",
            native_identity=r["identity"],frozen=r["frozen"],native_asof=NOW,
            pre_reference_clock=[NOW+50,50],actual_target_clock=[NOW+100,100],
            native_anchor_fields={"v1686_zone":dict(side=1,low=2.140,high=2.160,known=NOW-1000)},
            target_source_status="OBSERVED_SOURCE_FIELDS_ONLY",target_source_id=sid)
    tr["row_sha256"]=market.sha(tr)
    m={"bar_receipts_v1":dict(version=market.VERSION,source_build=B,source_run=123,native_asof=NOW,
                 capture_started=[NOW,10],capture_finished=[NOW+1000,1000],
                 targets={ID:dict(symbol=SYM,target_known=[NOW+125,125])},records={rid:record}),
       "target_pre_ref_v1":dict(version="ALFA_PRIVATE_TARGET_PRE_REF_V1",status="OBSERVED_TARGET_SOURCE_OBJECTS",
                                source_build=B,source_run=123,rows={ID:tr},origins={sid:source})}
    p=dict(version="ALFA_PRIMARY_FINAL_DEPTH_2000_V1",source_kind="REST_SYSTEM",variant_sha256=var,
           status="PASS",reason=None,source_ts=NOW-200,receive_ts=NOW-150,checked_ms=NOW+200,age_ms=400,
           snapshot_sha256=D,nominal_ms=NOW,selected=True)
    depth=dict(version="ALFA_PRIMARY_FINAL_DEPTH_2000_V1",status="OBSERVED",selected_without_pass=0,records=[p])
    ref=dict(repository_id=1503999681,scope="NATIVE_PAPER_PRIVATE",venue="MEXC_FUTURES",source_build=B,
             source_commit="e"*40,source_run=123,run_attempt=1,session_id="TEST_ONLY",stage_sha256=D,
             source_verifier_id="SYNTHETIC_NOT_AUTHENTICATED")
    hash_refs(d,m,depth,ref)
    return d,m,depth,ref
def hash_refs(d,m,p,r):
    r.update(decisions_sha256=v2.hashval(d),market_provenance_sha256=v2.hashval(m),public_depth_report_sha256=v2.hashval(p))

class ReceiptLink(unittest.TestCase):
    def test_structural_link_not_authority_or_label(self):
        d,m,p,r=fixture()
        original=copy.deepcopy((d,m,p,r))
        o=pr.link(d,m,p,r,ID)
        self.assertEqual(o["status"],"STRUCTURAL_LINK_ONLY")
        self.assertTrue(o["external_source_verification_required"])
        self.assertFalse(o["eligibility_for_probability"])
        self.assertIsNone(o["probability_label"])
        self.assertEqual(o["origin"]["nominal_origin"]["level"],2.14)
        self.assertIsNone(o["origin"]["actual_known_ms"])
        self.assertEqual(o["origin"]["target_source_status"],"LINKED_SOURCE_FIELDS_ONLY")
        self.assertEqual(o["depth_gate"]["status"],"RECORDED_SELECTED_DEPTH_GATE_ONLY")
        self.assertEqual(o["execution"]["status"],"RECORDED_NATIVE_PLACEMENT_NOT_FILL")
        self.assertEqual(o["planned_economics"]["status"],"RECORDED_PARTIAL_PLANNED_ECONOMICS")
        self.assertEqual((d,m,p,r),original)
    def test_bad_hash_or_wrong_venue_holds(self):
        d,m,p,r=fixture();r["decisions_sha256"]="z"*64
        self.assertEqual(pr.link(d,m,p,r,ID)["status"],"UNKNOWN")
        d,m,p,r=fixture();r["venue"]="BINANCE_USDM"
        self.assertEqual(pr.link(d,m,p,r,ID)["status"],"UNKNOWN")
    def test_existing_validator_rejects_conflicting_identity(self):
        d,m,p,r=fixture();d["candidate_receipts"]["rows"][0]["event_id"]="other";hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["status"],"UNKNOWN")
    def test_preview_not_final(self):
        d,m,p,r=fixture(admitted=False)
        o=pr.link(d,m,p,r,ID)
        self.assertEqual(o["execution"]["status"],"NOT_EVALUATED")
        self.assertEqual(o["planned_economics"]["net_tp"],15.)
        self.assertFalse(o["eligibility_for_probability"])
    def test_no_origin_from_target(self):
        d,m,p,r=fixture()
        tr=m["target_pre_ref_v1"]["rows"][ID]
        tr["native_anchor_fields"]={}
        tr["row_sha256"]=market.sha({k:v for k,v in tr.items() if k!="row_sha256"})
        hash_refs(d,m,p,r)
        o=pr.link(d,m,p,r,ID)
        self.assertIsNone(o["origin"]["nominal_origin"])
        self.assertEqual(o["origin"]["target_source_status"],"LINKED_SOURCE_FIELDS_ONLY")
    def test_bad_pre_ref_clock_does_not_prove_origin(self):
        d,m,p,r=fixture()
        tr=m["target_pre_ref_v1"]["rows"][ID]
        tr["actual_target_clock"]=[NOW+126,126]
        tr["row_sha256"]=market.sha({k:v for k,v in tr.items() if k!="row_sha256"})
        hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["origin"]["status"],"UNKNOWN")
    def test_missing_depth_bbo_and_creation_are_unknown(self):
        d,m,p,r=fixture()
        o=pr.link(d,m,p,r,ID)
        self.assertIsNone(o["depth_gate"]["actual_creation_checked_ms"])
        self.assertIsNone(o["depth_gate"]["executable_bbo"])
        self.assertIn("FINAL_DISPLAYED_BBO",o["missing_fields"])
    def test_jit_final_creation_clock_only_from_linked_receipt(self):
        d,m,p,r=fixture();v=p["records"][0]
        v.update(version="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1",source_kind="REST_SYSTEM_JIT",receive_ts=NOW+140,jit_decision_ms=NOW+145,
                 source_ts=NOW-100,age_ms=300,depth_policy_tag="DEPTH_STANDARD_2000",trade_refresh={"snapshot_sha256":Q})
        t=dict(final_status="PASS",decision_ms=NOW+145,checked_ms=NOW+200,creation_checked_ms=NOW+201,creation_depth_age_ms=301,snapshot_sha256=Q)
        p["jit_records"]=[dict(variant_sha256=v["variant_sha256"],selected=True,status="PASS",order_type="LIMIT",depth_policy_tag="DEPTH_STANDARD_2000",trade_refresh=t)]
        hash_refs(d,m,p,r)
        o=pr.link(d,m,p,r,ID)
        self.assertEqual(o["depth_gate"]["actual_creation_checked_ms"],NOW+201)
        self.assertIsNone(o["depth_gate"]["executable_bbo"])
        t["snapshot_sha256"]="1"*64;hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
    def test_jit_creation_requires_common_tape_digest(self):
        d,m,p,r=fixture();v=p["records"][0]
        v.update(version="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1",source_kind="REST_SYSTEM_JIT",receive_ts=NOW+140,
                 jit_decision_ms=NOW+145,source_ts=NOW-100,age_ms=300,depth_policy_tag="DEPTH_STANDARD_2000")
        p["jit_records"]=[dict(variant_sha256=v["variant_sha256"],selected=True,status="PASS",order_type="LIMIT",depth_policy_tag="DEPTH_STANDARD_2000",
                               trade_refresh=dict(final_status="PASS",decision_ms=NOW+145,checked_ms=NOW+200,creation_checked_ms=NOW+201,creation_depth_age_ms=301))]
        hash_refs(d,m,p,r)
        self.assertIsNone(pr.link(d,m,p,r,ID)["depth_gate"]["actual_creation_checked_ms"])
    def test_target_source_receipt_clock_cannot_be_future(self):
        d,m,p,r=fixture();env=m["target_pre_ref_v1"];tr=env["rows"][ID]
        old=tr["target_source_id"];x=env["origins"].pop(old)
        x["input_known_clock"]=[NOW+9999,9999]
        x["source_id"]=market.sha({k:v for k,v in x.items() if k!="source_id"})
        sid=market.sha(x);env["origins"][sid]=x;tr["target_source_id"]=sid
        tr["row_sha256"]=market.sha({k:v for k,v in tr.items() if k!="row_sha256"})
        hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["origin"]["target_source_status"],"UNKNOWN")
    def test_fallback_empty_receipt_and_exact_shape(self):
        d,m,p,r=fixture();v=p["records"][0]
        v.update(version="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1",source_kind="REST_SYSTEM_JIT",
                 receive_ts=NOW+140,jit_decision_ms=NOW+145,source_ts=NOW-3000,age_ms=3200,
                 depth_policy_tag="DEPTH_FALLBACK_LIMIT_3500",fresh_bbo_recheck={})
        hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
        v["fresh_bbo_recheck"]=dict(version="ALFA_PR150_FRESH_BBO_RECHECK_V1",variant_sha256=v["variant_sha256"],
             original_variant_sha256=D,source_ts=v["source_ts"],receive_ts=v["receive_ts"],
             decision_ms=v["jit_decision_ms"],ticker_source_ts=NOW+100,snapshot_sha256=D,mark_sha256=Q)
        hash_refs(d,m,p,r)
        o=pr.link(d,m,p,r,ID)["depth_gate"]
        self.assertEqual(o["status"],"RECORDED_SELECTED_DEPTH_GATE_ONLY")
        self.assertEqual(o["fallback_recheck_status"],"STRUCTURALLY_LINKED_MARK_NOT_INDEPENDENTLY_VERIFIED")
        self.assertFalse(o["execution_confirmed"])
        v["fresh_bbo_recheck"]["ticker_source_ts"]=NOW-4000
        hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
    def test_no_creation_from_jit_gate_only(self):
        d,m,p,r=fixture();v=p["records"][0]
        v.update(version="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1",source_kind="REST_SYSTEM_JIT",receive_ts=NOW+140,
                 jit_decision_ms=NOW+145,source_ts=NOW-100,age_ms=300,depth_policy_tag="DEPTH_STANDARD_2000")
        hash_refs(d,m,p,r)
        self.assertIsNone(pr.link(d,m,p,r,ID)["depth_gate"]["actual_creation_checked_ms"])
    def test_malformed_future_and_incomplete_gate_unknown(self):
        d,m,p,r=fixture();p["records"][0]["checked_ms"]=NOW-250
        hash_refs(d,m,p,r);self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
        d,m,p,r=fixture();p["status"]="INCOMPLETE";hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
    def test_big_source_number_fail_closed(self):
        d,m,p,r=fixture();p["records"][0]["checked_ms"]=10**1000;hash_refs(d,m,p,r)
        self.assertEqual(pr.link(d,m,p,r,ID)["depth_gate"]["status"],"UNKNOWN")
