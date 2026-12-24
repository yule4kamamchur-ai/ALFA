"""One synthetic generic-route source fixture: geometry/recovery/BASE only.
No actual order, market download, funded sizing simulation, P&L, or tuning.
"""
import unittest
from copy import deepcopy
from pathlib import Path
from alfa_dna_ordinal3 import compare,summarize_unique,ENGINE_PIN,ROUTE

T=1800000000000
NOW=T+1000
SYM="LINK_USDT"
EVENT=SYM+":1:EVENT:6000000"

def frame(step,n,klass):
    out=[]
    for i in range(n):
        t=T-(n-i)*step
        if klass=="H1":
            lo=98.1 if i==4 else 98.8
            o,h,c=100.,100.4,100.
        elif klass=="M5":
            lo,o,h,c=99.2,99.8,100.2,99.8
        else:
            lo,o,h,c=99.7,99.9,100.1,100.0
        out.append({"ts":t,"known_ms":t+step+100,"open":o,"high":h,"low":lo,"close":c,"volume":1.})
    return out

def fixture():
    c={"symbol":SYM,"side":1,"v167_route":ROUTE,"status":"READY","rejection_codes":[],"order_type":"MARKET",
       "entry":100.1,"stop":98.5,"tp":103.,"risk":1.6,"tick":.1,"bid":100.,"ask":100.02,
       "quote_ts":T+100,"signal_id":"synthetic-DNA-original","signal_event_key":EVENT,"signal_known_ts":T-30000,
       "family":"TREND_PULLBACK","model_schema":"MEXC_V168_ST_M1_SHORT_PULLBACK_2_BASE"}
    # Four structurally predeclared synthetic demand levels; no selection by P&L.
    z=[dict(kind="ORDER_BLOCK",side=1,low=v,high=v+.05,known=T-120000,step=300000,touches=0) for v in (99.8,99.6,99.4,99.2)]
    z.append(dict(kind="ORDER_BLOCK",side=-1,low=102.8,high=103.,known=T-120000,step=900000,touches=0))
    return {"population":"SYNTHETIC_ONLY","source_commit":ENGINE_PIN,"runtime_ref":"1"*40,"source_blob":"2"*40,"run_id":1,"instance":"fixture-only",
        "decision_ms":NOW,"prepared_known_ms":T+500,"prepared":c,
        "quote":{"symbol":SYM,"bid":100.,"ask":100.02,"exchange_ts":T+100,"received_ts":T+200},
        "series":[frame(60000,30,"M1"),frame(300000,30,"M5"),frame(900000,40,"M15"),frame(3600000,20,"H1"),frame(14400000,10,"H4")],
        "zones":z,"zone_actual_known_ms":[T-119000]*len(z),"unfilled":[],"unfilled_complete":True,
        "environment":{"MEXC_LINK_TAKER_FEE_RATE":".0002","MEXC_LINK_MAKER_FEE_RATE":".0002","MEXC_LINK_SLIPPAGE_RATE":".0001",
                       "BZU_V171_ASSET_DNA":"true","BZU_V176_GATE":"true","BZU_V176_TTL":"true","BZU_V176_LIMIT_TTL_MIN":"10","BZU_V176_LIMIT_TTL_MAX":"15"}}

class Ordinal3(unittest.TestCase):
    def setUp(self):
        # Code-only exact pinned slice fixture, verified by module SHA before any exec.
        self.pack=globals().get("PACK_BYTES")
        if self.pack is None:self.pack=Path(__file__).with_name("alfa_dna_ordinal3_pinned_native_slices.json").read_bytes()
    def test_native_cap2_prefix_ordinal3_only_and_natural_BASE(self):
        q=fixture();old=deepcopy(q);r=compare(self.pack,q)
        self.assertEqual(r["status"],"STRUCTURAL_COMPARISON_ONLY",r)
        self.assertEqual(q,old)
        self.assertTrue(r["stock_prefix_equal"])
        self.assertEqual((r["stock_displaced_count"],r["expanded_displaced_count"]),(2,3))
        self.assertEqual(r["B_additional_ordinal"],3)
        self.assertEqual([a["displaced"]["entry"] for a in r["A"]],[99.8,99.6])
        x=r["B_additional"];self.assertEqual(x["displaced"]["entry"],99.4)
        self.assertEqual(x["recovery"],"NATIVE_PASS")
        self.assertIsNotNone(x["natural_base"],r)
        self.assertEqual(x["natural_base"]["primary_target_origin"],"NATIVE_BASE")
        self.assertEqual(x["natural_base"]["tp"],102.8)
        self.assertEqual(x["natural_base"]["limit_ttl_min"],15)
        self.assertEqual(x["natural_base"]["entry"],x["displaced"]["entry"])
        self.assertEqual(x["natural_base"]["stop"],x["displaced"]["stop"])
        self.assertEqual(x["natural_base"]["order_type"],"LIMIT")
        self.assertEqual(r["extra_natural_base_structural_rows"],1)
        self.assertEqual(r["additional_confirmed_funded"],0)
        self.assertIsNone(r["execution"]);self.assertIsNone(r["pnl"])
        agg=summarize_unique([r,deepcopy(r)])
        self.assertEqual(agg["unique_bound_events"],1)
        self.assertEqual(agg["structural_extra_by_population"]["SYNTHETIC_ONLY"],1)
        self.assertEqual(agg["actual_additional_confirmed_funded"],0)

    def test_named_routes_unknown_and_no_third_from_duplicates(self):
        for name,mutate,reason in (
            ("non-allowlisted",lambda s:s["prepared"].update(v167_route="MEMORY_RETEST"),"OUTSIDE_FROZEN_GENERIC_ROUTE"),
            ("named SMC zone",lambda s:s["prepared"].update(v1686_zone={"side":1}),"OUTSIDE_FROZEN_GENERIC_ROUTE"),
            ("future bar receipt",lambda s:s["series"][1][-1].update(known_ms=NOW+1),"SERIES_CAUSAL_OR_GEOMETRY_UNKNOWN"),
            ("missing H1",lambda s:s["series"].__setitem__(3,[]),"NATIVE_H1_M5_STRUCTURE_UNKNOWN"),
            ("actual source without grant",lambda s:s.update(population="PAPER_RECEIPTS"),"ACTUAL_PREPARED_SOURCE_NOT_ATTESTED"),
        ):
            with self.subTest(name=name):
                q=fixture();mutate(q);r=compare(self.pack,q)
                self.assertEqual(r["status"],"UNKNOWN",r)
                self.assertEqual(r["reason"],reason)
        q=fixture()
        # Replace third/fourth candidates with identical already-seen price;
        # no inferred new unique level or recovery rescue.
        for i in (2,3): q["zones"][i].update(low=99.6,high=99.65)
        r=compare(self.pack,q)
        self.assertEqual((r["stock_displaced_count"],r["expanded_displaced_count"]),(2,2),r)
        self.assertIsNone(r["B_additional_ordinal"])
        self.assertEqual(compare(self.pack+b" ",fixture())["reason"],"PINNED_NATIVE_SOURCE_MISMATCH")

    def test_existing_recover_rejects_same_event_without_retrying_fourth(self):
        q=fixture();a=q["prepared"]
        q["unfilled"]=[{"symbol":SYM,"side":1,"family":a["family"],"v167_route":ROUTE,"model_schema":a["model_schema"],
                        "ts":NOW-100,"quality":"OBSERVED_M1","entry":99.4,"risk":1.5,"signal_event_key":EVENT}]
        r=compare(self.pack,q)
        self.assertEqual(r["status"],"STRUCTURAL_COMPARISON_ONLY",r)
        self.assertEqual(r["expanded_displaced_count"],3)
        self.assertEqual(r["B_additional_ordinal"],3)
        self.assertEqual(r["B_additional"]["recovery"],"NATIVE_REJECT")
        self.assertIsNone(r["B_additional"]["natural_base"])
        self.assertEqual(r["extra_natural_base_structural_rows"],0)

    def test_native_lane_disabled_and_unpinned_ATR_fail_closed(self):
        q=fixture();q["environment"]["BZU_V171_ASSET_DNA"]="false"
        r=compare(self.pack,q)
        self.assertEqual(r["status"],"UNKNOWN")
        self.assertEqual(r["reason"],"NATIVE_DNA_LANE_NOT_ENABLED")
        q=fixture();del q["environment"]["BZU_V171_ASSET_DNA"]
        self.assertEqual(compare(self.pack,q)["reason"],"NATIVE_DNA_LANE_NOT_ENABLED")
        # Even an attractive caller-invented ATR cannot affect recovery.
        called=[]
        r=compare(self.pack,fixture(),native_atr=lambda rows:called.append(True) or 1000.)
        self.assertEqual(r["reason"],"NATIVE_SCANNER_ATR_UNPINNED")
        self.assertEqual(called,[])
        q=fixture();a=q["prepared"]
        # Distinct earlier event reaches native recover_ok's ATR branch.
        q["unfilled"]=[{"symbol":SYM,"side":1,"family":a["family"],"v167_route":ROUTE,
                        "model_schema":a["model_schema"],"ts":NOW-40000,"quality":"OBSERVED_M1",
                        "entry":99.4,"risk":1.5,"signal_event_key":SYM+":1:EVENT:5999999"}]
        self.assertEqual(compare(self.pack,q)["reason"],"NATIVE_RECOVER_ATR_REQUIRED")

if __name__=="__main__":unittest.main(verbosity=2)
