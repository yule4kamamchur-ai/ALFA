import unittest
from ops.market_probe_2s import DETAIL, DEPTH, TICKER, SYMBOL, probe

T=1798092000000
def envelope(d):return {"success":True,"code":0,"data":d}
class Fixture:
    def __init__(self, flaw=None):
        self.t=0.;self.i=0;self.calls=[];self.flaw=flaw
    def wall(self):return T+round(1000*self.t)
    def mono(self):return self.t
    def sleep(self,s):self.t+=s
    def fetch(self,url,timeout):
        self.calls.append(url)
        self.t+=.08
        if self.flaw=="TRANSPORT":raise TimeoutError
        if url==DETAIL:
            row=dict(symbol=SYMBOL,baseCoin="SOL",quoteCoin="USDT",settleCoin="USDT",futureType=1,contractSize=".1")
            return envelope([row,row] if self.flaw=="DUP_SYMBOL" else [row])
        if url==DEPTH:
            self.i+=1
            stamp=self.wall()-30
            d=dict(timestamp=stamp,version=self.i,bids=[[58.1,40,2]],asks=[[58.2,50,3]])
            if self.flaw=="MISSING_STAMP":d.pop("timestamp")
            if self.flaw=="STALE" and self.i==2:d["timestamp"]-=3000
            if self.flaw=="FUTURE":d["timestamp"]+=5000
            if self.flaw=="CROSSED":d["asks"]=[[58.,50,3]]
            if self.flaw=="SIZE":d["bids"]=[[58.1,0,2]]
            if self.flaw=="VERSION" and self.i==2:d["version"]=1
            if self.flaw=="GAP" and self.i==2:self.t+=2.3;d["timestamp"]=self.wall()-30
            if self.flaw=="WRONG_SYMBOL":d["symbol"]="APT_USDT"
            return envelope(d)
        assert url==TICKER
        row=dict(symbol=SYMBOL,bid1=58.1,ask1=58.2,fairPrice=58.15,volume24=0,timestamp=self.wall()-30)
        if self.flaw=="TICKER_STALE":row["timestamp"]-=3000
        if self.flaw=="TICKER_MISSING":row.pop("timestamp")
        return envelope([row])
    def run(self, enabled=True):
        return probe(self.fetch,enabled=enabled,wall=self.wall,mono=self.mono,sleep=self.sleep)

class DiagnosticsTests(unittest.TestCase):
    def test_off(self):
        f=Fixture();self.assertEqual(f.run(False)["status"],"OFF");self.assertEqual(f.calls,[])
    def test_positive_and_units(self):
        f=Fixture();r=f.run();self.assertEqual((r["status"],r["accepted"]),("REST_SYSTEM_CLOCK_3_OF_3_ONLY",3))
        q=r["samples"][0];self.assertEqual((q["bid_contracts"],q["bid_base_size"],q["bid_orders"]),("40","4.0","2"))
        self.assertEqual(q["ticker"]["volume24_contracts"],"0")
        self.assertEqual(r["stream_continuity"],"UNKNOWN");self.assertEqual(r["execution"],"UNKNOWN")
        self.assertEqual(f.calls,[DETAIL,DEPTH,TICKER,DEPTH,TICKER,DEPTH,TICKER])
    def test_bad_clock(self):
        for flaw in ("MISSING_STAMP","STALE","FUTURE"):
            with self.subTest(flaw=flaw):self.assertEqual(Fixture(flaw).run()["status"],"UNKNOWN")
    def test_invalid_book(self):
        for flaw in ("CROSSED","SIZE","WRONG_SYMBOL"):
            with self.subTest(flaw=flaw):self.assertEqual(Fixture(flaw).run()["status"],"UNKNOWN")
    def test_duplicate_and_gap(self):
        for flaw in ("VERSION","GAP"):
            with self.subTest(flaw=flaw):self.assertEqual(Fixture(flaw).run()["accepted"],1)
    def test_detail_duplicate(self):
        self.assertEqual(Fixture("DUP_SYMBOL").run()["accepted"],0)
    def test_transport_no_retry(self):
        f=Fixture("TRANSPORT");r=f.run();self.assertEqual(r["accepted"],0);self.assertEqual(f.calls,[DETAIL])
    def test_ticker_not_book_clock(self):
        for flaw,status in (("TICKER_STALE","STALE_TRADE_CLOCK"),("TICKER_MISSING","UNKNOWN")):
            with self.subTest(flaw=flaw):
                r=Fixture(flaw).run();self.assertEqual(r["accepted"],3)
                self.assertEqual(r["samples"][0]["ticker"]["status"],status)
