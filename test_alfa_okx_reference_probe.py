import unittest
from ops.okx_reference_probe import INSTRUMENT,BOOK,SYMBOL,probe,public_get,Unknown

T=1798092000000
def envelope(r):return {"code":"0","data":[r]}
class Fixture:
    def __init__(self,flaw=None):
        self.t=0.;self.count=0;self.urls=[];self.flaw=flaw
    def wall(self):return T+round(1000*self.t)
    def mono(self):return self.t
    def sleep(self,s):self.t+=s
    def fetch(self,url,timeout):
        self.urls.append(url);self.t+=.08
        if self.flaw=="TRANSPORT":raise TimeoutError
        if url==INSTRUMENT:
            meta=dict(instId=SYMBOL,instType="SWAP",ctType="linear",
                      settleCcy="USDT",ctValCcy="BTC" if self.flaw=="UNIT" else "SOL",
                      ctVal=".1",state="live")
            if self.flaw!="MULTIPLIER_MISSING":
                meta["ctMult"]="2" if self.flaw=="MULTIPLIER_NONUNIT" else "not-a-number" if self.flaw=="MULTIPLIER_INVALID" else "1"
            return envelope(meta)
        if url!=BOOK:raise AssertionError("non-allowlisted endpoint")
        self.count+=1
        stamp=self.wall()-30
        seq=self.count
        if self.count==2 and self.flaw=="DUP":
            stamp-=1500
        if self.count==2 and self.flaw=="REVERSE_SEQ":seq=0
        if self.count==2 and self.flaw=="GAP":
            self.t+=2.1;stamp=self.wall()-30
        if self.flaw=="STALE":stamp-=2000
        if self.flaw=="FUTURE":stamp+=31
        if self.flaw=="WRONG_SYMBOL":inst="BTC-USDT-SWAP"
        else:inst=SYMBOL
        return envelope(dict(instId=inst,ts=str(stamp),seqId=seq,
                             bids=[["58.10","40","0","2"]],
                             asks=[["58.20","50","0","3"]]))
    def run(self,enabled=True):
        return probe(self.fetch,enabled=enabled,wall=self.wall,mono=self.mono,sleep=self.sleep)

class OKXReferenceTests(unittest.TestCase):
    def test_three_reference_and_units(self):
        f=Fixture();r=f.run()
        self.assertEqual((r["status"],r["accepted"]),("OKX_REST_REFERENCE_3_OF_3_ONLY",3))
        self.assertEqual((r["ctVal"],r["ctValCcy"],r["ctMult"]),("0.1","SOL","1"))
        s=r["samples"][0]
        self.assertEqual((s["bid_displayed_contracts"],s["bid_base_qty"]),("40","4.0"))
        self.assertEqual((r["executions"],r["matching_engine_clock"],r["stream_continuity"]),("UNKNOWN",)*3)
        self.assertEqual(f.urls,[INSTRUMENT,BOOK,BOOK,BOOK])
    def test_clock_and_sequence_fail_closed(self):
        for flaw,reason,n in (("DUP","DUPLICATE_OR_OBSERVATION_GAP",1),
                              ("REVERSE_SEQ","NONINCREASING_SEQUENCE",1),
                              ("GAP","DUPLICATE_OR_OBSERVATION_GAP",1),
                              ("STALE","STALE_BOOK_GENERATION_CLOCK",0),
                              ("FUTURE","FUTURE_BOOK_GENERATION_CLOCK",0)):
            with self.subTest(flaw=flaw):
                r=Fixture(flaw).run()
                self.assertEqual((r["status"],r["reason"],r["accepted"]),("UNKNOWN",reason,n))
                self.assertIsNotNone(r.get("rejected_evidence"))
    def test_off_and_endpoint_and_metadata(self):
        f=Fixture();self.assertEqual(f.run(False)["status"],"OFF");self.assertEqual(f.urls,[])
        f=Fixture("TRANSPORT");self.assertEqual(f.run()["accepted"],0);self.assertEqual(f.urls,[INSTRUMENT])
        self.assertEqual(Fixture("UNIT").run()["reason"],"CONTRACT_METADATA_UNKNOWN")
        self.assertEqual(Fixture("WRONG_SYMBOL").run()["reason"],"WRONG_BOOK_SYMBOL")
        with self.assertRaises(Unknown):
            public_get("https://openapi.okx.com/api/v5/account/balance",1)

    def test_unit_multiplier_required(self):
        for flaw in ("MULTIPLIER_NONUNIT","MULTIPLIER_MISSING","MULTIPLIER_INVALID"):
            with self.subTest(flaw=flaw):
                f=Fixture(flaw);r=f.run()
                self.assertEqual((r["status"],r["accepted"],r["reason"]),("UNKNOWN",0,"CONTRACT_MULTIPLIER_UNKNOWN"))
                self.assertEqual(f.urls,[INSTRUMENT])
                self.assertNotIn("ctVal",r)
