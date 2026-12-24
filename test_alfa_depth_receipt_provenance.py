"""Focused synthetic fixtures for optional depth receipts, not live MEXC execution."""
import copy
import threading
from concurrent.futures import Future
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import alfa_depth_receipt_provenance as w
import mexc_microstructure_v164 as native

NOW=1798115630000
SYMBOL="SUI_USDT"
BASE="https://api.mexc.com"

class Clock:
    def __init__(self):
        self.counter=0;self.lock=threading.Lock()
    def __call__(self):
        with self.lock:
            self.counter+=1
            return [NOW+self.counter,10_000_000+self.counter]

def payload():
    return {"success":True,"code":0,"data":{"timestamp":NOW-1000,"version":23,
            "asks":[["0.581",5,2],["0.582",7,2]],"bids":[["0.580",6,2],["0.579",8,3]]}}

def fetcher(book):
    def fetch(url):
        return copy.deepcopy(book) if "/depth/" in url else {"data":[]}
    return fetch

def observer():
    o=SimpleNamespace(run=111,build="a"*40,clock=Clock())
    w.enable(o)
    return o

def capture(o,raw):
    calls=[]
    f=fetcher(raw)
    def counted(url):
        calls.append(url)
        return f(url)
    with patch("alfa_depth_receipt_provenance.active",return_value=o._alfa_depth_capture):
        result=native.collect([SYMBOL],BASE,counted,clock=lambda:NOW)
    spec={"contractSize":10,"volUnit":1,"minVol":1,"maxVol":100,"maxLeverage":10}
    stage={"updated_ts":NOW,"health":{"run_id":"111"},"instruments":[{"symbol":SYMBOL,"contract_spec":spec}]}
    sealed=w.seal(o,[(None,stage,{},result)],stage)
    return result,sealed,calls

class PrivateDepthReceiptTests(unittest.TestCase):
    def test_explicit_opt_in_native_result_and_request_count_unchanged(self):
        raw=payload();o=observer()
        result,sealed,calls=capture(o,raw)
        with patch("alfa_depth_receipt_provenance.active",return_value=None):
            off=native.collect([SYMBOL],BASE,fetcher(raw),clock=lambda:NOW)
        self.assertEqual(result,off)
        self.assertEqual(len(calls),2)
        self.assertIsNone(w.seal(o,[],{}))
        r=sealed["rows"][SYMBOL]
        self.assertEqual(r["status"],"OBSERVED_DEPTH_SNAPSHOT")
        self.assertEqual(r["book_version"],23)
        self.assertIsNone(r["exchange_event_ms"])
        self.assertEqual(r["wire_fields"]["asks"][0],["0.581",5,2])
        self.assertEqual(r["contract_size"],10)
        self.assertIsNone(r["contract_spec_known_clock"])
        self.assertEqual(r["wire_fields_sha256"],w.sha(r["wire_fields"]))
        self.assertTrue(w.ordered(r["queued"],r["fetch_call_started"],r["decode_return"],r["parse_complete"],r["apply_complete"]))

    def test_multi_symbol_native_submission_order_preserved(self):
        submissions=[]
        class Sync:
            def __init__(self,**kwargs):pass
            def __enter__(self):return self
            def __exit__(self,*exc):pass
            def submit(self,fn,*args):
                submissions.append(args[:2])
                f=Future();f.set_result(fn(*args));return f
        symbols=["SUI_USDT","LINK_USDT"]
        with patch("alfa_depth_receipt_provenance.active",return_value=None),patch("mexc_microstructure_v164.ThreadPoolExecutor",Sync):
            native.collect(symbols,BASE,fetcher(payload()),clock=lambda:NOW)
        self.assertEqual(submissions,[(s,k) for k in ("depth","deals") for s in symbols])

    def test_private_ambiguous_depth_fails_without_primary_change(self):
        raw=payload();raw["data"]["asks"].append(["0.581",2,1])
        result,sealed,calls=capture(observer(),raw)
        with patch("alfa_depth_receipt_provenance.active",return_value=None):
            off=native.collect([SYMBOL],BASE,fetcher(raw),clock=lambda:NOW)
        self.assertEqual(result,off)
        self.assertEqual(len(calls),2)
        self.assertEqual(sealed["rows"][SYMBOL]["status"],"UNKNOWN")

    def test_strict_stale_and_quantity_model_never_execution(self):
        _,sealed,_=capture(observer(),payload())
        r=sealed["rows"][SYMBOL]
        a=r["apply_complete"];t=[a[0]+1,a[1]+1]
        m=w.snapshot_market_model(r,t,1,8)
        self.assertEqual(m["status"],"MODELED_DISPLAYED_SNAPSHOT_ONLY")
        self.assertEqual(m["execution"],"UNKNOWN")
        self.assertEqual(m["conditional_notional_usdt"],"46.510")
        self.assertIsNone(m["exchange_event_ms"])
        self.assertEqual(w.snapshot_market_model(r,t,1,13)["reason"],"INSUFFICIENT_DISPLAYED_CONTRACTS")
        self.assertEqual(w.snapshot_market_model(r,t,1,None)["status"],"UNKNOWN")
        stale=[r["exchange_system_ms"]+2001,a[1]+10]
        self.assertEqual(w.snapshot_market_model(r,stale,1,8)["reason"],"STALE_OR_UNAPPLIED")
        r["wire_fields"]["asks"][0][1]=99
        self.assertEqual(w.snapshot_market_model(r,t,1,8)["status"],"UNKNOWN")

    def test_private_stage_bridge_explicit_off_and_authenticated_readback(self):
        import alfa_market_receipt_provenance as market
        original_capture=market.capture
        stage_ident={"build":"a"*40,"run":111}
        spec={"contractSize":10,"volUnit":1,"minVol":1,"maxVol":100,"maxLeverage":10}
        market_util=SimpleNamespace(annotate=lambda *a:{"legacy_ticker_fixture":True})
        def one(runner,args,kwargs,ident,market_witness,**options):
            result=runner(*args,**kwargs)
            state={"updated_ts":NOW,"health":{"run_id":"111"},"instruments":[{"symbol":SYMBOL,"contract_spec":spec}]}
            feed=[(None,state,{},result)]
            witness=market_witness.annotate(feed,state)
            return {"ident":ident,"frame":[state,{},result],"market_provenance":witness}
        def runner():
            return native.collect([SYMBOL],BASE,fetcher(payload()),clock=lambda:NOW)
        with patch.object(market,"capture",side_effect=lambda b,r:original_capture(b,r,clock=Clock())):
            off=market.capture_stage(one,runner,(),{},stage_ident,ticker_witness=market_util)
            on=market.capture_stage(one,runner,(),{},stage_ident,ticker_witness=market_util,depth_receipts_enabled=True)
        self.assertEqual(off["frame"],on["frame"])
        self.assertNotIn("depth_receipts_v1",off["market_provenance"])
        self.assertTrue(on["market_provenance"]["legacy_ticker_fixture"])
        self.assertEqual(w.verify_stage_depth(on,stage_ident["build"],111)["observed"],1)
        self.assertIsNone(w.verify_stage_depth(on,stage_ident["build"],112))
        tampered=copy.deepcopy(on)
        tampered["market_provenance"]["depth_receipts_v1"]["rows"][SYMBOL]["wire_fields"]["asks"][0][1]=99
        self.assertIsNone(w.verify_stage_depth(tampered,stage_ident["build"],111))
        bad=tampered["market_provenance"]["depth_receipts_v1"]["rows"][SYMBOL]
        bad["wire_fields_sha256"]=w.sha(bad["wire_fields"])
        self.assertIsNone(w.verify_stage_depth(tampered,stage_ident["build"],111))

    def test_custody_optional_unknown_envelope_strict(self):
        import candidate_staged_source as source
        build="a"*40;run={"build":build,"id":111}
        stage={"ident":{"build":build,"run":111},"market_provenance":{}}
        with patch.object(w,"verify_stage_depth") as verify:
            source.validate_optional_depth(stage,run)
            verify.assert_not_called()
        valid={"version":"ALFA_PRIVATE_MEXC_DEPTH_RECEIPTS_V1","status":"UNKNOWN","reason":"PRIVATE_DEPTH_UNBOUND","source_build":build,"source_run":111}
        stage["market_provenance"]["depth_receipts_v1"]=valid
        source.validate_optional_depth(stage,run)
        for mutation in ({"source_run":112},{"reason":"OTHER"},{"hidden":"x"*w.MAX_BYTES}):
            stage["market_provenance"]["depth_receipts_v1"]={**valid,**mutation}
            self.assertIsNone(w.verify_stage_depth(stage,build,111))
            with self.assertRaises(Exception):source.validate_optional_depth(stage,run)

    def test_exact_depth_pin_nested_inside_existing_market_scope(self):
        import candidate_staged_adapter as ad
        import candidate_bounded_pilot as p
        import alfa_market_receipt_provenance as market
        b="a"*40;r=111;ident={"build":b,"run":r}
        base={ad.CAPTURE:"true",ad.BUILD:b,ad.MARKET_CAPTURE:"true",ad.MARKET_BUILD:b,
              "GITHUB_SHA":b,"GITHUB_WORKFLOW_SHA":b,"GITHUB_ACTIONS":"true","GITHUB_REF_PROTECTED":"true",
              "GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_REF":"refs/heads/main",
              "GITHUB_REPOSITORY_ID":str(p.REPO),"GITHUB_ACTOR_ID":str(p.OWNER),"GITHUB_ACTOR":"owner",
              "GITHUB_TRIGGERING_ACTOR":"owner","GITHUB_RUN_ID":str(r)}
        for extra,wanted in (({},{}),({ad.DEPTH_CAPTURE:"true",ad.DEPTH_BUILD:"b"*40},{}),
                             ({ad.DEPTH_CAPTURE:"true",ad.DEPTH_BUILD:b},{"depth_receipts_enabled":True})):
            with self.subTest(extra=extra),patch.object(market,"capture_native_v2",return_value="market") as call:
                result=ad.capture_market_or_native(None,(),{},ident,{**base,**extra},native_capture=None,native_observer=None)
                self.assertEqual(result,"market")
                call.assert_called_once_with(None,(),{},ident,enabled=True,**wanted)
        with patch.object(market,"capture_native_v2") as call:
            def fallback(*args,**kwargs):return "native"
            result=ad.capture_market_or_native(None,(),{},ident,{**base,ad.MARKET_CAPTURE:"false",ad.DEPTH_CAPTURE:"true",ad.DEPTH_BUILD:b},native_capture=fallback,native_observer=None)
            self.assertEqual(result,"native")
            call.assert_not_called()

if __name__=="__main__":
    unittest.main()
