import copy
import os
import unittest
from unittest.mock import patch
from alfa_evidence_cohort_audit import audit,classify,cohort_key,FLAG,HF,ICT,ADAPTIVE,LEGACY,UNKNOWN

NOW=1000000
def row(trade="id",profile=HF,net=1.,**kw):
    r={"symbol":"SOL_USDT","trade_id":trade,"signal_id":trade,"signal_event_key":trade,
       "side":1,"v167_route":"SMC_ORDER_BLOCK","route":"LIMIT","placed_ts":1000,
       "closed_ts":2000,"initial_stop":98.,"entry":100.,"net_usd":net,"net_r":net/5,
       "entry_profile":profile,"atlas_admission_model":"LEGACY_PAPER",
       "v171_entry":{"anchor_tf":"M15","anchor_price":98.2,"anchor_known":900},
       "clean_profile":"ALFA_CLEAN_PROFILE_V1","geometry_policy":"STRUCTURAL",
       "alpha_exit_policy":"PROFIT_LOCK","model_schema":"V171_ALT_SMC_OB_BASE",
       "evidence_cohort_version":"HF_GEOMETRY_COST_TTL_V1",
       "cost_status":"FUNDING_SETTLED_RATE_MARK_PROXY","quality":"OBSERVED_M1",
       "close_origin":"BOT"}
    r.update(kw);return r

def summary(out,profile,source="PAPER"):
    return next(r for r in out["by_profile"] if r["profile"]==profile and r["source"]==source)

class Cohorts(unittest.TestCase):
    def test_default_off_and_explicit_passive(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(audit([row()],[],NOW)["mode"],"OFF")
        with patch.dict(os.environ,{FLAG:"true"},clear=True):
            a=audit([row()],[],NOW)
            self.assertEqual(a["mode"],"PASSIVE_AUDIT")
            self.assertFalse(a["active_authority"])
            self.assertFalse(a["history_mutated"])
    def test_profiles_strict(self):
        x=row();self.assertEqual(classify(x)["profile"],HF)
        ict=row("ict",ICT,v171_entry=None,v167_route="ICT_BREAKER_BLOCK",route_name="ICT_BREAKER_BLOCK",
                ict_tags={"target":{"target_authority":"ICT_NATIVE_DETECTOR_SOURCE_V1"}})
        self.assertEqual(classify(ict)["profile"],ICT)
        ad=row("ad",ADAPTIVE,atlas_admission_model="ATLAS_INTRADAY_RECLAIM_1",v171_entry=None)
        self.assertEqual(classify(ad)["profile"],ADAPTIVE)
        old=row("old",None,v171_entry={"h1_anchor":98.2,"h1_known":900})
        self.assertEqual(classify(old)["profile"],LEGACY)
        self.assertFalse(classify(old)["learning_identity"])
        self.assertEqual(classify(row("unknown",None,v171_entry=None))["profile"],UNKNOWN)
        self.assertEqual(classify(row("unmarked",None))["profile"],UNKNOWN)
    def test_conflicting_or_unknown_version_no_fallback(self):
        self.assertEqual(classify(row("bad",HF,atlas_admission_model="ATLAS_INTRADAY_RECLAIM_1"))["profile"],UNKNOWN)
        self.assertEqual(classify(row("future","HF_V999",v171_entry={"h1_anchor":98.2,"h1_known":900}))["profile"],UNKNOWN)
        self.assertEqual(classify(row("wrong",HF,v167_route="ICT_BREAKER_BLOCK"))["profile"],UNKNOWN)
        self.assertEqual(classify(row("wrong2",ICT,v167_route="SMC_ORDER_BLOCK"))["profile"],UNKNOWN)
    def test_missing_anchor_explicit_profile_descriptive_only(self):
        r=row(v171_entry=None)
        self.assertEqual(classify(r)["profile"],HF)
        self.assertFalse(classify(r)["learning_identity"])
        a=audit([r],[],NOW,force=True);x=summary(a,HF)
        self.assertEqual((x["closed"],x["learning_preview_n"]),(1,0))
    def test_receipt_only_must_be_bound(self):
        r=row(profile=None,v171_entry=None)
        proof={"version":HF,"symbol":r["symbol"],"side":r["side"],"entry":r["entry"],"stop":r["initial_stop"],
               "signal_event_key":r["signal_event_key"],"order_type":"LIMIT","anchor_tf":"M15","anchor":98.2,"anchor_known":900}
        r["alfa_high_freq_geometry"]=proof
        self.assertEqual(classify(r)["profile"],HF)
        bad={**r,"alfa_high_freq_geometry":{**proof,"entry":101}}
        self.assertEqual(classify(bad)["profile"],UNKNOWN)
    def test_shadow_paper_no_mix(self):
        p=row("p",net=10);s=row("s",net=-5,source="SHADOW");wrong=row("wrong",net=100,source="SHADOW")
        a=audit([p,wrong],[s],NOW,force=True)
        self.assertEqual(summary(a,HF)["net_usd"],10)
        self.assertEqual(summary(a,HF,"SHADOW")["net_usd"],-5)
        self.assertTrue(any(x["reason"]=="SOURCE_MISMATCH" for x in a["unavailable"]))
    def test_batch_mdd_and_pf(self):
        # Same-ms +10/-5 net batch, then -8. Peak $5, drawdown $8.
        a=audit([row("a",net=10,closed_ts=3000),row("b",net=-5,closed_ts=3000),
                 row("c",net=-8,closed_ts=4000)],[],NOW,force=True)
        q=summary(a,HF)
        self.assertEqual((q["closed"],q["wins"],q["net_usd"],q["realized_mdd_usd"]),(3,1,-3,8))
        self.assertAlmostEqual(q["pf"],10/13)
        self.assertIsNone(summary(audit([row()],[],NOW,force=True),HF)["pf"])
    def test_first_event_learning_and_ledger_all(self):
        r1=row("a",net=-1,signal_event_key="same",placed_ts=1000)
        r2=row("b",net=9,signal_event_key="same",placed_ts=1100,closed_ts=2100)
        a=audit([r2,r1],[],NOW,force=True);q=summary(a,HF)
        self.assertEqual((q["closed"],q["net_usd"],q["learning_preview_n"]),(2,8,1))
    def test_conflicting_duplicate_trade_id_not_reassigned(self):
        a=row("same",net=1);b=row("same",net=2)
        out=audit([a,b],[],NOW,force=True)
        self.assertEqual(summary(out,HF)["closed"],0)
        self.assertTrue(any(r["reason"]=="CONFLICTING_TRADE_ID" for r in out["unavailable"]))
    def test_versioned_keys_no_cross_policy(self):
        a=row("a",signal_event_key="same")
        b=row("b",signal_event_key="same",evidence_cohort_version="HF_GEOMETRY_COST_TTL_V2")
        self.assertNotEqual(cohort_key(a,"PAPER"),cohort_key(b,"PAPER"))
        self.assertEqual(summary(audit([a,b],[],NOW,force=True),HF)["learning_preview_n"],2)
    def test_manual_cost_missing_or_unknown_vintage_descriptive(self):
        a=row("manual",close_origin="MANUAL");b=row("cost",cost_status="UNKNOWN")
        c=row("old",evidence_cohort_version=None)
        q=summary(audit([a,b,c],[],NOW,force=True),HF)
        self.assertEqual((q["closed"],q["manual"],q["learning_preview_n"]),(3,1,0))
    def test_unknown_history_and_input_preserved(self):
        unknown=row("unknown",None,v171_entry=None);old=row("old",None,v171_entry={"h1_anchor":98.2,"h1_known":900})
        x=[unknown,old];before=copy.deepcopy(x)
        a=audit(x,[],NOW,force=True)
        self.assertEqual(x,before)
        self.assertEqual(summary(a,UNKNOWN)["closed"],1)
        self.assertEqual(summary(a,LEGACY)["closed"],1)
        self.assertEqual(summary(a,UNKNOWN)["learning_preview_n"],0)
    def test_unfilled_distinct_placements_and_future_ignored(self):
        a=row("m",ts=2000);b=row("m",ts=2100,placed_ts=1100)
        future=row("future",closed_ts=NOW+1)
        q=audit([future],[],NOW,paper_unfilled=[a,a,b],force=True)
        self.assertEqual(summary(q,HF)["unfilled"],2)
        self.assertEqual(summary(q,HF)["closed"],0)
        self.assertTrue(any(r["reason"]=="LEDGER_METRIC_UNAVAILABLE" for r in q["unavailable"]))
    def test_native_shadow_r_only_closures_not_zero_usd(self):
        a=row("s1",net=4,source="SHADOW");b=row("s2",net=-2,source="SHADOW")
        for r in (a,b):r.pop("net_usd");r.pop("close_origin")
        q=summary(audit([], [a,b],NOW,force=True),HF,"SHADOW")
        self.assertEqual((q["closed"],q["wins"],q["usd_observed_n"],q["r_observed_n"]),(2,1,0,2))
        self.assertAlmostEqual(q["net_r"],.4)
        self.assertAlmostEqual(q["pf_r"],2.)
        self.assertIsNone(q["net_usd"]);self.assertIsNone(q["pf"]);self.assertIsNone(q["realized_mdd_usd"])
    def test_partial_usd_cannot_be_cohort_total(self):
        a=row("s1",net=4,source="SHADOW");b=row("s2",net=-2,source="SHADOW")
        b.pop("net_usd")
        q=summary(audit([], [a,b],NOW,force=True),HF,"SHADOW")
        self.assertEqual(q["closed"],2);self.assertEqual(q["usd_observed_n"],1)
        self.assertIsNone(q["net_usd"]);self.assertIsNone(q["realized_mdd_usd"])
    def test_unknown_or_conflicting_outcome_not_win(self):
        a=row("a",net=4,net_r=-1);b=row("b")
        b.pop("net_usd");b.pop("net_r")
        q=summary(audit([a,b],[],NOW,force=True),HF)
        self.assertEqual((q["closed"],q["known_outcome_n"]),(2,0))
        self.assertIsNone(q["wins"]);self.assertIsNone(q["win_rate"])
        self.assertEqual(q["learning_preview_n"],0)
    def test_ambiguous_quality_descriptive_never_strict_learning(self):
        rows=[row(str(i),quality=q) for i,q in enumerate(("AMBIGUOUS_LIMIT_FILL","PARTIAL_ENTRY_BAR","QUOTE_EXIT_UNOBSERVED_INTRABAR"))]
        q=summary(audit(rows,[],NOW,force=True),HF)
        self.assertEqual((q["closed"],q["learning_preview_n"]),(3,0))
    def test_duplicate_policy_or_quality_conflict_not_learning(self):
        a=row("same")
        for key,value in (("quality","AMBIGUOUS_OHLC"),("reason","MANUAL_CLOSE"),
                          ("cost_status","UNKNOWN"),("evidence_cohort_version","OTHER"),
                          ("geometry_policy","OTHER"),("signal_event_key","OTHER")):
            b={**a,key:value}
            q=summary(audit([a,b],[],NOW,force=True),HF)
            self.assertEqual((q["closed"],q["learning_preview_n"]),(0,0),key)
if __name__=="__main__":unittest.main()
