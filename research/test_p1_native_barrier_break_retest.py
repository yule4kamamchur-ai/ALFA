import unittest,os,copy,hashlib,json
from unittest.mock import patch
from dataclasses import replace
import alfa_native_barrier_break_retest as b
import mexc_multi_scanner as sc
from test_market_break_retest import fixture,T,mirror
SPEC={"min_stop_pct":.003,"max_stop_pct":.03}

def witness(side=1):
    return dict(symbol="SUI_USDT",side=side,scope="ALLOWED",snapshot_sha="a"*40,event_sha256="b"*64,signal_sha256="c"*64,
         observed_ms=T-360000,prior_quote=100-.2*side,identity_status="EVENT_OBSERVED",route="SMC_FVG",
         nearest=dict(band=None,gross_rr=1.05,tp_price=100.,source_status="OBSERVED",source_trace_omitted=0,
            representative=dict(source_type="SWING",timeframe="M15",source_price=100.,confirmed_ms=T-1800000,
              pivot_center_ms=T-3600000,native_crossed=False,native_untouched=True)))

def run(side=1,receipt=None,consumed=(),**opts):
    base,m,f,z,h,now=fixture(side);args=dict(m1=m,m5=f,m15=z,h1=h,spec=SPEC,force=True)
    args.update(opts);base=args.pop("base",base);now=args.pop("now",now)
    return b.propose(sc,base,witness(side) if receipt is None else receipt,now,consumed=consumed,**args)

class BarrierModels(unittest.TestCase):
    def test_default_off(self):
        with patch.dict(os.environ,{},clear=True):self.assertEqual(run(force=False),(None,"OFF"))
    def test_actual_native_bos_first_retest_both_directions(self):
        for side in (1,-1):
            with self.subTest(side=side):
                q,r=run(side);self.assertEqual(r,"RESEARCH_PROPOSAL");self.assertFalse(q["active_authority"])
                self.assertEqual(q["break_ms"],T);self.assertEqual(q["first_retest_known_ms"],T+120000)
                self.assertEqual(q["side"],side);self.assertIsNone(q["target"]);self.assertTrue(q["requires_native_nearest_target"])
                self.assertGreater(side*(q["entry"]-q["original_structural_invalidation"]),0)
                self.assertGreater(side*(q["original_structural_invalidation"]-q["raw_detector_stop"]),0)
    def test_prefix_invariance_and_immutable_input(self):
        base,m,f,z,h,now=fixture();receipt=witness();before=copy.deepcopy(receipt);q,r=run(receipt=receipt)
        future=sc.Bar(now-now%60000,100.,1000.,.01,100.,1000.)
        future5=sc.Bar(now-now%300000,100.,1000.,.01,100.,1000.)
        self.assertEqual(run(receipt=receipt,m1=m+[future],m5=f+[future5]),(q,r))
        self.assertEqual(receipt,before)
    def test_exact_prior_proof(self):
        for key,value in [("side",True),("observed_ms",T+180000),("snapshot_sha","bad"),("scope","BLOCKED"),("prior_quote",100.1)]:
            r=witness();r[key]=value;self.assertIsNone(run(receipt=r)[0],key)
        for key,value in [("native_crossed",True),("native_untouched",False),("timeframe","H4"),("confirmed_ms",T+180000)]:
            r=witness();r["nearest"]["representative"][key]=value;self.assertIsNone(run(receipt=r)[0],key)
        r=witness();r["nearest"]["tp_price"]=100.2;self.assertEqual(run(receipt=r)[1],"PRIOR_BARRIER_UNPROVEN")
        for key in ("band","source_trace_omitted"):
            r=witness();r["nearest"].pop(key);self.assertEqual(run(receipt=r)[1],"PRIOR_BARRIER_UNPROVEN")
        r=witness();r["nearest"]["representative"]["pivot_center_ms"]+=60000
        self.assertEqual(run(receipt=r)[1],"PRIOR_BARRIER_UNPROVEN")
    def test_zone_requires_exact_distal(self):
        r=witness();p=r["nearest"]["representative"];p.update(source_type="OPPOSING_ZONE",zone_kind="FVG",zone_touch_count=0,native_crossed=None,zone_low=100.,zone_high=101.)
        self.assertEqual(run(receipt=r)[1],"PRIOR_BARRIER_UNPROVEN")
        r["exact_zone"]=dict(source_kind="FVG",timeframe="M15",confirmed_ms=p["confirmed_ms"],low=100.,high=101.,receipt_snapshot_sha=r["snapshot_sha"],source_price=100.,source_match_count=1,
                              witness_kind="NATIVE_EXACT_ZONE_RECEIPT",source_identity_sha256=hashlib.sha256(json.dumps(p,sort_keys=True,separators=(",",":")).encode()).hexdigest())
        self.assertEqual(run(receipt=r)[1],"NO_CLOSED_BARRIER_BREAK")
        # A proximal touch alone cannot prove distal cross.
        p.update(source_price=99.98,zone_low=99.98,zone_high=100.);r["nearest"]["tp_price"]=99.98;r["exact_zone"].update(low=99.98,high=100.,source_price=99.98,source_identity_sha256=hashlib.sha256(json.dumps(p,sort_keys=True,separators=(",",":")).encode()).hexdigest())
        q,reason=run(receipt=r);self.assertEqual(reason,"RESEARCH_PROPOSAL");self.assertEqual(q["break_level"],100.)
        for key,value in (("source_match_count",2),("receipt_snapshot_sha","e"*40),("source_identity_sha256","bad")):
            bad=copy.deepcopy(r);bad["exact_zone"][key]=value
            self.assertEqual(run(receipt=bad)[1],"PRIOR_BARRIER_UNPROVEN")
    def test_first_cross_cannot_reuse_or_equal_receipt_clock(self):
        r=witness();r["observed_ms"]=T-300000;self.assertEqual(run(receipt=r)[1],"CROSS_DURING_RECEIPT_BAR")
        base,m,f,z,h,now=fixture();f[-2]=replace(f[-2],high=100.55,close=100.2)
        r=witness();self.assertEqual(run(receipt=r,m5=f)[1],"CROSS_DURING_RECEIPT_BAR")
        r=witness();r["observed_ms"]=T-2400000; r["nearest"]["representative"]["confirmed_ms"]=T-3000000; r["nearest"]["representative"]["pivot_center_ms"]=T-4800000
        self.assertEqual(run(receipt=r)[1],"PRIOR_BARRIER_EXPIRED")
    def test_consumed_and_no_chase(self):
        q,_=run();self.assertEqual(run(consumed=[q["prior"]["receipt_id"]])[1],"PRIOR_RECEIPT_CONSUMED")
        self.assertEqual(run(consumed=[q["native_break_event_key"]])[1],"NEW_EVENT_CONSUMED")
        r=witness();r["snapshot_sha"]="d"*40
        other,_=run(receipt=r);self.assertEqual(other["event_id"],q["event_id"])
        self.assertNotEqual(other["prior"]["receipt_id"],q["prior"]["receipt_id"])
        self.assertEqual(run(consumed=[q["event_id"]])[1],"NEW_EVENT_CONSUMED")
        base,m,f,z,h,now=fixture(); base.update(bid=100.9,ask=100.91)
        self.assertEqual(run(base=base)[1],"CHASE_OR_RETEST_INVALIDATED")
    def test_gap_invalidation_and_htf(self):
        base,m,f,z,h,now=fixture()
        self.assertIsNone(run(m1=m[:-2]+m[-1:])[0])
        self.assertIsNone(run(m5=f[:-2]+f[-1:])[0])
        self.assertEqual(run(h1=mirror(h))[1],"HTF_DIRECTION_UNCONFIRMED")
        self.assertIsNone(run(m1=m[:-2]+[replace(m[-2],low=99.),m[-1]])[0])
    def test_strict_first_actual_touch_cannot_rescue_later(self):
        q,r=run();self.assertEqual(r,"RESEARCH_PROPOSAL");self.assertEqual(q["retest_policy"],"FIRST_CONFIRMED_RETEST")
        self.assertEqual(run(first_touch_strict=True)[1],"FIRST_ACTUAL_TOUCH_UNCONFIRMED")
        base,m,f,z,h,now=fixture();m=m[:-2]+[sc.Bar(T,100.02,100.48,99.99,100.42,100.)]
        now=T+60000+500;base.update(quote_ts=now,bid=100.41,ask=100.42)
        q,r=run(first_touch_strict=True,now=now,base=base,m1=m)
        self.assertEqual(r,"RESEARCH_PROPOSAL");self.assertEqual(q["retest_policy"],"FIRST_ACTUAL_TOUCH_STRICT")
        self.assertEqual(q["first_retest_known_ms"],T+60000)
    def test_first_retest_stale_and_later_wick_rejected(self):
        base,m,f,z,h,now=fixture()
        later=sc.Bar(T+120000,100.25,100.35,99.99,100.25,100.)
        n=T+180000+500;base["quote_ts"]=n
        self.assertEqual(run(base=base,now=n,m1=m+[later])[1],"CHASE_OR_RETEST_INVALIDATED")
        
if __name__=="__main__":unittest.main()
