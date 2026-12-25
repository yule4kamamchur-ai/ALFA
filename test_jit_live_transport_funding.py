"""Offline tests for exact JIT funding broker, no exchange calls."""
import copy, io, json, threading, unittest, http.client, urllib.request
from unittest.mock import patch
from types import SimpleNamespace
import alfa_jit_live_transport as m
T=1800000000000
COMMON=m.HOST+"/api/v1/contract/ticker"
LTC="LTC_USDT";SOL="SOL_USDT"
def api(d):return {"success":True,"code":0,"data":d}
def funding(sym):return api({"symbol":sym,"timestamp":T-100,"nextSettleTime":T+3600000,"collectCycle":8,"fundingRate":"0.0001","fairPrice":"42.07"})
def depth(sym):return api({"symbol":sym,"timestamp":T-100,"version":1,"bids":[[42,1,1]],"asks":[[43,1,1]]})
class Response(io.BytesIO):
    status=200;headers={"Retry-After":"22"}
class Fake:
    def __init__(self):self.calls=[];self.override={};self.entered=None;self.release=None
    def __call__(self,request,timeout,on_wire,*,send_guard=None):
        url=request.full_url
        def send():on_wire();self.calls.append(url)
        if send_guard is None:send()
        else:send_guard(send)
        if self.entered is not None and url in self.override:self.entered.set();assert self.release.wait(2)
        sym=url.split("/")[-1].split("?")[0]
        p=self.override.get(url,api([]) if url==COMMON else depth(sym) if "/depth/" in url else funding(sym))
        return Response(json.dumps(p).encode())
class TransportTests(unittest.TestCase):
    def setup_broker(self):
        f=Fake();pace=[]
        b=m.Broker._fixture_only([COMMON],lambda:pace.append(1),f,lambda:10.,lambda:T)
        b.fetch("COMMON",COMMON);b.declare_priority("A",(LTC,SOL));b.declare_priority("B",(LTC,SOL))
        return b,f,pace
    def test_funding_bounds_order_and_immutable_receipt(self):
        b,f,pace=self.setup_broker()
        with self.assertRaisesRegex(m.Hold,"FUNDING_NOT_COMPLETE"):b.fetch("A",m._depth(LTC))
        with self.assertRaisesRegex(m.Hold,"OUT_OF_SCOPE"):b.fetch("A",m._funding("APT_USDT"))
        with self.assertRaisesRegex(m.Hold,"COMMON_OUT_OF_SCOPE"):b.fetch("COMMON",m._funding(LTC))
        p=b.fetch("A",m._funding(LTC));p["data"]["fairPrice"]="forged"
        b.fetch("A",m._funding(SOL))
        with self.assertRaisesRegex(m.Hold,"DUPLICATE_ATTEMPT"):b.fetch("A",m._funding(SOL))
        b.fetch("A",m._depth(LTC))
        r=b.receipt("A",m._funding(LTC),decision_ms=T)
        self.assertEqual(r["payload"]["data"]["fairPrice"],"42.07")
        self.assertEqual((r["queue_ms"],r["wire_ms"],r["receive_ms"],r["decision_ms"]),(T,T,T,T))
        r["payload"]["data"]["fairPrice"]="forged2"
        self.assertEqual(b.receipt("A",m._funding(LTC))["payload"]["data"]["fairPrice"],"42.07")
        with self.assertRaisesRegex(m.Hold,"DUPLICATE_ATTEMPT"):b.fetch("A",m._depth(LTC))
        with self.assertRaisesRegex(m.Hold,"PRIORITY_DEPTH_ALREADY_STARTED"):b.fetch("A",m._funding(LTC))
        with self.assertRaisesRegex(m.Hold,"DECISION_CLOCK_ORDER"):b.receipt("A",m._depth(LTC),T+1)
        self.assertEqual(len(f.calls),len(pace));self.assertEqual(len(f.calls),4)
    def test_json429_blocks_other_arm_and_funding_ledger(self):
        b,f,pace=self.setup_broker()
        f.override[m._funding(LTC)]={"success":False,"code":429}
        f.entered=threading.Event();f.release=threading.Event();out=[]
        def work(arm,url):
            try:b.fetch(arm,url)
            except m.Hold as e:out.append(str(e))
        t=threading.Thread(target=work,args=("A",m._funding(LTC)));t.start();self.assertTrue(f.entered.wait(2))
        q=threading.Thread(target=work,args=("B",m._funding(SOL)));q.start();f.release.set();t.join();q.join()
        self.assertEqual(sorted(out),["API_429","STOPPED_API_429"]);self.assertEqual(b.cooldown_until,32.)
        self.assertEqual(f.calls,[COMMON,m._funding(LTC)])
        self.assertEqual(len(pace),2)
    def test_optional_country_not_forced(self):
        extra=m.HOST+"/api/v1/contract/detail/country"
        f=Fake();b=m.Broker._fixture_only([COMMON,extra],lambda:None,f,lambda:10.,lambda:T,optional_urls=[extra])
        b.bind("COMMON")(COMMON);b.declare_priority("A",())
        self.assertEqual(f.calls,[COMMON]);self.assertIs(type(b.bind("COMMON")),m.BoundFetcher)
        with self.assertRaises(m.Hold):b.fetch("COMMON",extra)
    def test_B_actual_late_order_and_one_depth_per_symbol(self):
        b,f,pace=self.setup_broker()
        with self.assertRaisesRegex(m.Hold,"B_NONPRIORITY_NOT_COMPLETE"):b.fetch("B",m._funding(LTC))
        nonpriority=sorted(m.SYMBOLS-{LTC,SOL})
        for sym in nonpriority:b.fetch("B",m._depth(sym))
        for sym in (LTC,SOL):b.fetch("B",m._funding(sym))
        for sym in (LTC,SOL):b.fetch("B",m._depth(sym))
        self.assertEqual(f.calls,[COMMON]+[m._depth(x) for x in nonpriority]+[m._funding(LTC),m._funding(SOL),m._depth(LTC),m._depth(SOL)])
        self.assertEqual(len([x for x in b.ledger if x[0]=="B" and "/depth/" in x[1]]),7)
        self.assertEqual(len(f.calls),len(pace))

    def test_actual_native_pacing_and_socket_witness_offline(self):
        import alfa_runtime as a
        with patch.object(a,"_next_request",10.14),patch("time.monotonic",side_effect=[10.,10.14]),patch("time.sleep") as sleep:
            a._pace_request()
            self.assertAlmostEqual(sleep.call_args.args[0],.14)
            self.assertAlmostEqual(a._next_request,10.28)
        trace=[]
        def do_open(handler,connection,req,**kwargs):
            client=connection("api.mexc.com",timeout=1)
            def connect():trace.append("connect");client.sock=SimpleNamespace(close=lambda:None)
            client.connect=connect
            with patch.object(http.client.HTTPSConnection,"send",lambda self,data:trace.append("send")):
                client.send(b"GET / HTTP/1.1\r\n\r\n")
            return "mocked"
        def build(*handlers):
            witness=handlers[-1]
            return SimpleNamespace(open=lambda req,timeout:witness.https_open(req))
        with patch.object(urllib.request,"build_opener",side_effect=build),patch.object(urllib.request.AbstractHTTPHandler,"do_open",do_open):
            result=m._open(urllib.request.Request(COMMON),1,lambda:trace.append("wire"))
        self.assertEqual(result,"mocked");self.assertEqual(trace,["connect","wire","send"])
        trace.clear();latch=m._AtomicSendLatch()
        with patch.object(urllib.request,"build_opener",side_effect=build),patch.object(urllib.request.AbstractHTTPHandler,"do_open",do_open):
            result=m._open(urllib.request.Request(COMMON),1,lambda:trace.append("wire"),
                send_guard=lambda send:latch.invoke(lambda:trace.append("guard"),send))
        self.assertEqual(result,"mocked");self.assertEqual(trace,["connect","guard","wire","send"])
    def test_source_validation(self):
        p=funding(LTC)
        for k,v in (("symbol","SOL_USDT"),("collectCycle",0),("timestamp",T+1),("nextSettleTime",T-500),("fairPrice","NaN"),("fundingRate","inf")):
            d=copy.deepcopy(p);d["data"][k]=v
            with self.assertRaises(m.Hold):m._validate(d,m._funding(LTC),T)
        self.assertFalse(m._allow_common(m._funding(LTC)))
        self.assertFalse(m._allow_common(m._depth(LTC)))
        self.assertTrue(m._allow_common(m.HOST+"/api/v1/contract/kline/BTC_USDT?interval=Min15&start=1&end=2"))
        self.assertIsNone(m.NoRedirect().redirect_request(None,None,302,None,None,None))
if __name__=="__main__":unittest.main()
