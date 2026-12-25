"""0004 v3 corrected. OFF-only, exact native public Depth GET; no fallback."""
from __future__ import annotations
import http.client as hc
import json, math, os, re, socket, threading, time
import urllib.error as ue
import urllib.request as ur
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

BASE="https://api.mexc.com"
SYMBOLS=("LINK_USDT","SOL_USDT","LTC_USDT","SUI_USDT","APT_USDT","ORDI_USDT","NEAR_USDT")
URLS=frozenset(BASE+"/api/v1/contract/depth/"+s+"?limit=10" for s in SYMBOLS)
HEADERS={"User-Agent":"BZU-MultiScanner/15.4","Accept":"application/json"}
MAX_BODY=8*1024*1024
class Hold(RuntimeError): pass
def enabled():
    return os.getenv("ALFA_HTTP_KEEPALIVE_ENABLED","0").strip().lower() in ("1","true","yes")
def is_depth(url):return url in URLS
def wall_ms():return time.time_ns()//1_000_000

def _retry_after(headers):
    raw=headers.get("Retry-After","")
    try: delay=float(raw)
    except (TypeError,ValueError):
        try:delay=parsedate_to_datetime(raw).timestamp()-time.time()
        except (TypeError,ValueError,OverflowError):delay=0.
    return max(15.,delay if math.isfinite(delay) else 15.)

def _number(v):
    if type(v) not in (int,float,str):raise Hold("BAD_LEVEL")
    try: n=Decimal(str(v))
    except InvalidOperation:raise Hold("BAD_LEVEL") from None
    if not n.is_finite() or n<=0:raise Hold("BAD_LEVEL")
    return n

def validate(payload,url,receive):
    if type(payload) is not dict or payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"]!=0:raise Hold("INVALID_ENVELOPE")
    d=payload.get("data"); sym=urlsplit(url).path.rsplit("/",1)[1]
    if type(d) is not dict or d.get("symbol",sym)!=sym or type(d.get("timestamp")) is not int or not 10**12<=d["timestamp"]<=receive or type(d.get("version")) is not int or d["version"]<=0:raise Hold("BAD_METADATA")
    best={}
    for side in ("bids","asks"):
        rows=d.get(side)
        if type(rows) is not list or not 0<len(rows)<=10:raise Hold("BAD_DEPTH_SIDE")
        px=[]
        for r in rows:
            if type(r) is not list or len(r)!=3:raise Hold("BAD_LEVEL")
            p,q,n=map(_number,r)
            if n!=n.to_integral_value():raise Hold("BAD_ORDER_COUNT")
            px.append(p)
        if len(set(px))!=len(px):raise Hold("DUPLICATE_PRICE")
        best[side]=(max if side=="bids" else min)(px)
    if best["bids"]>=best["asks"]:raise Hold("CROSSED_BOOK")
    return d["timestamp"]

class NoRedirect(ur.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None

class CountHTTPS(hc.HTTPSConnection):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw);self.connected=0
    def connect(self):
        super().connect();self.connected+=1
        if self.sock is not None:self.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)

class CountHandler(ur.HTTPSHandler):
    def __init__(self, connections):
        super().__init__();self.connections=connections
    def https_open(self,req):
        def connect(*a,**kw):
            c=CountHTTPS(*a,**kw);self.connections.append(c);return c
        return self.do_open(connect,req,context=self._context)

class Gate:
    """Full-response lock intentionally serializes physical network calls.
    Required to ensure no queued send after HTTP/API429 is known with opaque urllib.
    Native concurrency is not demonstrated; both experimental arms use same gate.
    No real account/state access. Experiment stop is permanent; production depth
    variant supports cooldown and bounded recovery in later distinct calls only.
    """
    def __init__(self, pace_native, *, stop_forever):
        self.lock=threading.Lock();self.pace=pace_native;self.stop_forever=stop_forever
        self.until=0.;self.reason=None;self.local=threading.local();self.connections=[]
        self.attempted=set();self.rows=[];self.next=0.
    def _blocked(self):
        return self.reason is not None and (self.stop_forever or time.monotonic()<self.until)
    def _stop(self,reason,headers):
        self.reason=reason;self.until=max(self.until,time.monotonic()+_retry_after(headers))
    def _close(self):
        c=getattr(self.local,"conn",None)
        if c is not None:c.close();self.local.conn=None
    def fetch(self,mode,url,timeout=7.,*,bounded=False):
        if url not in URLS or mode not in ("A","B") or not 0<timeout<=7.:raise Hold("OUTSIDE_DEPTH_SCOPE")
        queued=time.monotonic()
        with self.lock:
            if self._blocked():raise Hold("STOPPED_"+self.reason)
            key=(mode,url)
            if bounded and key in self.attempted:raise Hold("DUPLICATE")
            # Conservative benchmark pacing and native shared limiter both run
            # while holding gate; actual attempted open starts after reservation.
            if bounded:time.sleep(max(0.,self.next-time.monotonic()))
            self.pace()
            self.next=time.monotonic()+.25
            if bounded:self.attempted.add(key)
            start=time.monotonic();started=wall_ms()
            row={"mode":mode,"url":url,"attempted":True,"received":False,"source_ms":None,
                 "receive_ms":None,"latency_ms":None,"queue_ms":(start-queued)*1000,
                 "connects":0,"reuse":False,"status":None,"result":"UNKNOWN"}
            resp=None; c=None; before=0; prior_sock=None; use_conn=None
            try:
                if mode=="A":
                    current=[]
                    opener=ur.build_opener(ur.ProxyHandler({}),NoRedirect(),CountHandler(current))
                    resp=opener.open(ur.Request(url,headers=HEADERS,method="GET"),timeout=timeout)
                    row["connects"]=sum(x.connected for x in current)
                else:
                    c=getattr(self.local,"conn",None)
                    if c is None or c.sock is None:
                        if c is not None:self._close()
                        c=CountHTTPS("api.mexc.com",timeout=timeout);self.local.conn=c
                        if bounded:self.connections.append(c)
                    c.timeout=timeout
                    if c.sock is not None:c.sock.settimeout(timeout)
                    before=c.connected;prior_sock=c.sock;use_conn=c
                    u=urlsplit(url);c.request("GET",u.path+"?"+u.query,headers={**HEADERS,"Connection":"keep-alive"})
                    resp=c.getresponse()
                    row["connects"]=c.connected-before
                    row["reuse"]=prior_sock is not None and c.sock is prior_sock and c.connected==before
                status=resp.status;row["status"]=status
                if status!=200:
                    if status in (403,429) or self.stop_forever:self._stop("HTTP_"+str(status),resp.headers)
                    raise Hold("HTTP_"+str(status))
                raw=resp.read(MAX_BODY+1);receive=wall_ms()
                row.update(received=True,receive_ms=receive,latency_ms=(time.monotonic()-start)*1000)
                if receive<started or len(raw)>MAX_BODY:raise Hold("INVALID_BODY")
                payload=json.loads(raw.decode("utf-8"))
                if isinstance(payload,dict) and type(payload.get("code")) is int and payload["code"]==429:
                    self._stop("API_429",resp.headers);raise Hold("API_429")
                row["source_ms"]=validate(payload,url,receive);row["result"]="VALID"
                if mode=="B" and (resp.will_close or "close" in (resp.getheader("Connection") or "").lower()):self._close()
                return payload
            except ue.HTTPError as exc:
                row["status"]=exc.code;row["result"]="HTTP_"+str(exc.code);exc.close()
                if exc.code in (403,429) or self.stop_forever:self._stop(row["result"],exc.headers)
                if mode=="B":self._close()
                raise Hold(row["result"]) from None
            except Exception as exc:
                row["result"]=exc.args[0] if isinstance(exc,Hold) else type(exc).__name__
                if mode=="B":self._close()
                raise
            finally:
                if use_conn is not None:row["connects"]=use_conn.connected-before
                if mode=="A" and "current" in locals():row["connects"]=sum(x.connected for x in current)
                if resp is not None:resp.close()
                if bounded:self.rows.append(row)
    def close_all(self):
        with self.lock:
            for c in self.connections:c.close()
            self.connections.clear()

# Actual scanner interface, initialized only with explicitly enabled Depth.
_gate=None
_init=threading.Lock()
def fetch_json_keepalive(url,timeout=7.,*,pace_native):
    if not enabled() or not is_depth(url):raise Hold("OFF_OR_OUT_OF_SCOPE")
    global _gate
    with _init:
        if _gate is None:
            _gate=Gate(pace_native,stop_forever=False)
        elif _gate.pace is not pace_native:raise Hold("PACING_IDENTITY_MISMATCH")
    return _gate.fetch("B",url,timeout)
