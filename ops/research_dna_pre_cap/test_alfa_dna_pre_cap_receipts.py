"""New targeted synthetic pre-cap source witness acceptance.
Exact B native observer and ALT witness functions, actual native displaced
slice unchanged; no scanner invocation, real data, sizing, or outcome.
"""
import copy,math,unittest
from types import SimpleNamespace
import alfa_market_receipt_provenance as market
import alfa_alt_target_receipt_provenance as alt
import alfa_dna_pre_cap_receipts as dna_obs
from alfa_dna_ordinal3 import build_native
from test_alfa_dna_ordinal3 import fixture,T,NOW

def clock(t):return [t,10**15+(t-(T-100000))*1000000]
class Clock:
    wall=T-10000
    def __call__(self):return clock(self.wall)

def setup(obs,cl):
    q=fixture();c=copy.deepcopy(q["prepared"])
    series=tuple([SimpleNamespace(ts=b["ts"],open=b["open"],high=b["high"],low=b["low"],close=b["close"],volume=b["volume"]) for b in rows] for rows in q["series"])
    potential={};selected={}
    for tf,bars in zip(dna_obs.TF,series):
        potential[tf]=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in bars]
        payload={k:[getattr(b,v) for b in bars] for k,v in (("open","open"),("high","high"),("low","low"),("close","close"),("vol","volume"))}
        payload["time"]=[b.ts//1000 for b in bars]
        u=f"https://api.mexc.com/api/v1/contract/kline/{c['symbol']}?interval={tf}&start={bars[0].ts//1000}&end={NOW//1000}"
        obs.batch(c["symbol"],tf,u,NOW,{"success":True,"code":0,"data":payload},bars,clock(T+1010),clock(T+1020))
        selected[(c["symbol"],tf)]=bars
    obs.selected(selected)
    frame={"symbol":c["symbol"],"bid":c["bid"],"ask":c["ask"],"_potential_series":potential}
    c["_potential_series"]=copy.deepcopy(potential)
    state={"updated_ts":NOW,"health":{"run_id":str(obs.run),"run_attempt":"1"},
           "alfa_runtime":{"project":"ALFA","mode":"PAPER"},"instruments":[frame]}
    raw=copy.deepcopy(q["prepared"]);sym=c["symbol"];key=f"{NOW}:{sym}:raw:1"
    audit=SimpleNamespace(now=NOW,private={},raw=[{"id":key,"symbol":sym,"route":dna_obs.ROUTE}])
    cl.wall=T+1050;alt.raw_signal(1,raw,sym)
    for z in q["zones"]:
        tf=dna_obs.TF.index(alt.STEPS[z["step"]]);cl.wall+=1
        alt.zone(sym,z,series[tf][-4:])
    cl.wall=T+1200
    return q,c,series,state,raw,audit

def seam(obs,cl,enabled,*,missing=False,mutated=False,duplicate=False,wrong_asof=False):
    obs.dna_pre_cap_enabled=enabled
    q,c,series,state,raw,audit=setup(obs,cl)
    if missing:
        k=next(iter(obs.selection));obs.selection[k]=None
    old=copy.deepcopy((c,series,q["zones"],raw,state))
    actual=build_native(PACK_BYTES,q["environment"]);calls=[]
    def displaced(*args):
        calls.append(1);return actual.stock(*args)
    ctx={"use_dna":True,"dna":SimpleNamespace(asset_class=actual.asset_class,displaced=displaced),
         "sym":c["symbol"],"private_policy":None,"dna_pre_cap":dna_obs,"audit":audit,"audit_id":1,
         "rawc":raw,"c":c,"series":series,"smc_zones":q["zones"],"unfilled":[],"state":state,"now":NOW}
    # Compile the exact first native branch statements from the candidate diff.
    exec(PRE_CAP_SEAM,ctx)
    assert len(calls)==1 and (c,series,q["zones"],raw,state)==old
    if duplicate:dna_obs.record(audit,1,raw,c,series,q["zones"],[],state["instruments"],NOW)
    if mutated:state["instruments"][0]["bid"]=c["bid"]+1
    if wrong_asof:state["updated_ts"]+=1000
    cl.wall=T+1400
    envelope=market.PrivateStageWitness(obs).annotate([(None,state,None,None)],state)
    return ctx["entry_variants"],ctx["why"],envelope,state,c,ctx.get("dna_source_ref")

class NewPreCap(unittest.TestCase):
    def test_OFF_ON_same_native_cap_output_and_exact_prepared_source(self):
        cl=Clock()
        with market.capture("a"*40,1,clock=cl) as off:
            a,why,o,_,_,ptr=seam(off,cl,False)
        self.assertIsNone(ptr);self.assertNotIn("dna_pre_cap_v1",o)
        cl=Clock()
        with market.capture("a"*40,1,clock=cl) as on:
            b,other,p,state,c,ptr=seam(on,cl,True)
        self.assertEqual((a,why),(b,other));self.assertEqual(len(a),2)
        self.assertIsNotNone(ptr);d=p["dna_pre_cap_v1"];self.assertEqual(d["observed_pre_cap_calls"],1)
        row=next(iter(d["rows"].values()))
        self.assertEqual(row["status"],"OBSERVED_PREPARED_SOURCE_FIELDS_ONLY",row["reasons"])
        self.assertEqual(row["raw_id"],ptr["raw_id"])
        self.assertEqual(row["prepared_candidate_sha256"],ptr["prepared_candidate_sha256"])
        self.assertIn("_potential_series",row["prepared_frame_refs"])
        self.assertNotIn("_potential_series",row["prepared_inline"])
        self.assertEqual(dna_obs.materialize_candidate(row,state["instruments"][0]),c)
        self.assertEqual(row["consumed_bar_count"],row["sealed_bar_receipt_count"])
        self.assertEqual(row["consumed_zone_count"],row["sealed_zone_source_count"])
        self.assertIsNone(row["admission"]);self.assertIsNone(row["execution"]);self.assertIsNone(row["pnl"])

    def test_missing_exact_bar_and_changed_frame_not_complete(self):
        for mode in ("missing","changed"):
            with self.subTest(mode=mode):
                cl=Clock()
                with market.capture("a"*40,1,clock=cl) as obs:
                    _,_,p,_,_,_=seam(obs,cl,True,missing=mode=="missing",mutated=mode=="changed")
                d=p["dna_pre_cap_v1"];row=next(iter(d["rows"].values()))
                self.assertEqual(row["status"],"UNKNOWN")
                self.assertEqual(d["source_fields_complete_count"],0)
                self.assertIn("CONSUMED_BAR_RECEIPTS_INCOMPLETE" if mode=="missing" else "PREPARED_FRAME_FIELD_UNKNOWN",row["reasons"])
                self.assertIsNone(row["economic_source"])

    def test_final_stage_clock_mismatch_never_exports_prepared_source(self):
        cl=Clock()
        with market.capture("a"*40,1,clock=cl) as obs:
            a,why,p,_,_,_=seam(obs,cl,True,wrong_asof=True)
        self.assertEqual(len(a),2)
        d=p["dna_pre_cap_v1"];self.assertEqual(d["status"],"UNKNOWN")
        self.assertEqual(d["observed_pre_cap_calls"],1);self.assertEqual(d["rows"],{})

    def test_duplicate_raw_fail_closed_without_native_or_other_receipt_mutation(self):
        cl=Clock()
        with market.capture("a"*40,1,clock=cl) as obs:
            a,why,p,_,_,_=seam(obs,cl,True,duplicate=True)
        self.assertEqual(len(a),2)
        self.assertIsNotNone(p["bar_receipts_v1"])
        d=p["dna_pre_cap_v1"];self.assertEqual(d["status"],"UNKNOWN")
        self.assertEqual(d["observed_pre_cap_calls"],2);self.assertEqual(d["rows"],{})

if __name__=="__main__":unittest.main()
