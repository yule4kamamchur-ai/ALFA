"""Detached JIT public urllib broker; no production call site or import-time enable."""
from __future__ import annotations
import http.client, json, math, re, time, urllib.error, urllib.parse, urllib.request
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from threading import Lock

HOST="https://api.mexc.com"
SYMBOLS=frozenset(("LINK_USDT","SOL_USDT","LTC_USDT","SUI_USDT","APT_USDT","ORDI_USDT","NEAR_USDT"))
MAX_BODY=16_000_000
INTERVALS={"Min1","Min5","Min15","Min60","Hour4"}
class Hold(RuntimeError):pass
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def _wall():return time.time_ns()//1_000_000
def _depth(sym):return HOST+"/api/v1/contract/depth/"+sym+"?limit=10"
def _funding(sym):return HOST+"/api/v1/contract/funding_rate/"+sym

def _open(request,timeout,on_wire):
    """Stamp actual low-level HTTP socket-send invocation after DNS/TLS connect.
    No packet-level delivery proof; accepted receipt also requires HTTP 200.
    """
    class WitnessHTTP( http.client.HTTPSConnection):
        def send(self,data):
            if self.sock is None:
                if not self.auto_open:raise Hold("NO_SOCKET")
                self.connect()
            on_wire()
            return super().send(data)
    class WitnessHandler(urllib.request.HTTPSHandler):
        def https_open(self,req):
            return self.do_open(WitnessHTTP,req,context=self._context)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),WitnessHandler())
    return opener.open(request,timeout=timeout)

def _number(value):
    if type(value) not in (int,float,str):raise Hold("BAD_NUMBER")
    try:n=Decimal(str(value))
    except (InvalidOperation,ValueError):raise Hold("BAD_NUMBER") from None
    if not n.is_finite():raise Hold("BAD_NUMBER")
    return n

def _validate(payload,url,receive):
    if type(payload) is not dict or payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"]!=0 or "data" not in payload:raise Hold("BAD_API_ENVELOPE")
    if url in {_depth(s) for s in SYMBOLS}:
        from alfa_jit_depth_off import _book
        sym=urllib.parse.urlsplit(url).path.rsplit("/",1)[1]
        try:ts,_,_=_book(payload,sym)
        except (ValueError,TypeError,OverflowError):raise Hold("BAD_DEPTH_BOOK") from None
        if not 0<ts<=receive:raise Hold("DEPTH_CLOCK_ORDER")
        return ts
    if url in {_funding(s) for s in SYMBOLS}:
        sym=urllib.parse.urlsplit(url).path.rsplit("/",1)[1];d=payload["data"]
        if type(d) is not dict or d.get("symbol")!=sym:raise Hold("BAD_FUNDING_SYMBOL")
        ts,nxt,cycle=d.get("timestamp"),d.get("nextSettleTime"),d.get("collectCycle")
        if type(ts) is not int or not 10**12<=ts<=receive or type(nxt) is not int or not ts<nxt<10**13 or type(cycle) is not int or not 1<=cycle<=24:raise Hold("BAD_FUNDING_CLOCK")
        _number(d.get("fundingRate"))
        if _number(d.get("fairPrice"))<=0:raise Hold("BAD_FAIR_PRICE")
        return ts
    return None # common accepted envelope then endpoint-specific native parser required

def _allow_common(url):
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.netloc!="api.mexc.com" or u.fragment:return False
    prefix="/api/v1/contract/"
    if not u.path.startswith(prefix):return False
    tail=u.path[len(prefix):]
    try:q=urllib.parse.parse_qs(u.query,strict_parsing=True) if u.query else {}
    except ValueError:return False
    if any(len(v)!=1 for v in q.values()):return False
    if tail in ("ticker","detail","detail/country"):return not q
    if tail=="funding_rate/history":return set(q)=={"symbol","page_num","page_size"} and q["symbol"][0] in SYMBOLS and q["page_num"]==["1"] and q["page_size"]==["40"]
    if tail.startswith("deals/"):return tail[6:] in SYMBOLS and q=={"limit":["100"]}
    if tail.startswith("kline/"):
        return ((tail[6:] in SYMBOLS or (tail[6:]=="BTC_USDT" and q.get("interval",[""])[0] in {"Min15","Min60"}))
            and set(q)=={"interval","start","end"} and q["interval"][0] in INTERVALS
            and all(re.fullmatch(r"[0-9]{1,12}",q[k][0]) for k in ("start","end"))
            and int(q["start"][0])<int(q["end"][0]))
    return False

@dataclass(frozen=True)
class RawReceipt:
    arm:str
    url:str
    queue_ms:int
    attempt_ms:int
    wire_ms:int
    receive_ms:int
    source_ms:int|None
    payload_json:str
    http_status:int=200
    attempts:int=1
    redirected:bool=False
    def detached(self,decision_ms=None):
        d={"url":self.url,"queue_ms":self.queue_ms,"attempt_ms":self.attempt_ms,"wire_ms":self.wire_ms,
           "receive_ms":self.receive_ms,"source_ms":self.source_ms,"payload":json.loads(self.payload_json),
           "http_status":self.http_status,"attempts":self.attempts,"redirected":self.redirected}
        if decision_ms is not None:d["decision_ms"]=decision_ms
        return d

_live_guard=Lock()
_live_claimed=False

class Broker:
    """One sealed paired harness must instantiate exactly one broker.

    Full response lock deliberately serializes urllib including API200/code429.
    No production timing equivalence claim; both A/B use same broker.
    """
    def __init__(self,common_urls,optional_urls=()):
        global _live_claimed
        from alfa_runtime import _pace_request
        with _live_guard:
            if _live_claimed:raise Hold("LIVE_BROKER_ALREADY_CLAIMED")
            self._initialize(common_urls,_pace_request,_open,time.monotonic,_wall,optional_urls=optional_urls,fixture=False)
            _live_claimed=True
    @classmethod
    def _fixture_only(cls,common_urls,pace,opener,monotonic,wall,optional_urls=()):
        obj=object.__new__(cls);obj._initialize(common_urls,pace,opener,monotonic,wall,optional_urls=optional_urls,fixture=True);return obj
    def _initialize(self,urls,pace,opener,mono,wall,*,optional_urls,fixture):
        self.common=frozenset(urls)
        if not self.common or len(self.common)>256 or not all(_allow_common(u) for u in self.common):raise Hold("BAD_COMMON_PLAN")
        self.optional=frozenset(optional_urls)
        if not self.optional<=self.common or not self.optional<={HOST+"/api/v1/contract/detail/country"}:raise Hold("BAD_OPTIONAL_COMMON")
        self.fixture_only=fixture
        self.pace,self.open,self.mono,self.wall=pace,opener,mono,wall
        self.lock=Lock();self.priority={};self.ledger=set();self.receipts={};self.bound={}
        self.attempt_log=[];self.stop=None;self.cooldown_until=0.
    def declare_priority(self,arm,symbols):
        if arm not in ("A","B") or type(symbols) not in (tuple,list):raise Hold("BAD_PRIORITY")
        p=tuple(symbols)
        if len(p)>2 or len(p)!=len(set(p)) or not set(p)<=SYMBOLS:raise Hold("BAD_PRIORITY")
        with self.lock:
            if self.stop or arm in self.priority or any(k[0]==arm for k in self.ledger):raise Hold("PRIORITY_ALREADY_FROZEN")
            if not all(("COMMON",u) in self.receipts for u in self.common-self.optional):raise Hold("COMMON_INCOMPLETE")
            other="B" if arm=="A" else "A"
            if other in self.priority and p!=self.priority[other]:raise Hold("NO_PAIR_PRIORITY_MISMATCH")
            self.priority[arm]=p
    def _authorize(self,arm,url):
        if arm=="COMMON":
            if url not in self.common or self.priority:raise Hold("COMMON_OUT_OF_SCOPE")
            return
        if set(self.priority)!={"A","B"} or arm not in self.priority:raise Hold("UNDECLARED_ARM")
        p=self.priority[arm]
        if url in {_funding(s) for s in p}:
            if arm=="B" and not all((arm,_depth(s)) in self.receipts for s in SYMBOLS-set(p)):raise Hold("B_NONPRIORITY_NOT_COMPLETE")
            if any((arm,_depth(s)) in self.ledger for s in p):raise Hold("PRIORITY_DEPTH_ALREADY_STARTED")
            return
        if url not in {_depth(s) for s in SYMBOLS}:raise Hold("OUT_OF_SCOPE")
        if url in {_depth(s) for s in p} and not all((arm,_funding(s)) in self.receipts for s in p):raise Hold("FUNDING_NOT_COMPLETE")
    def _halt(self,reason,headers=None):
        self.stop=self.stop or reason
        raw=(headers or {}).get("Retry-After","")
        try:d=float(raw)
        except (ValueError,TypeError):
            try:d=parsedate_to_datetime(raw).timestamp()-self.wall()/1000
            except (ValueError,TypeError,OverflowError):d=0.
        self.cooldown_until=max(self.cooldown_until,self.mono()+max(15.,d if math.isfinite(d) else 15.))
    def fetch(self,arm,url,timeout=7.):
        if not 0<timeout<=7.:raise Hold("INVALID_TIMEOUT")
        queue=self.wall()
        with self.lock:
            if self.stop or self.mono()<self.cooldown_until:raise Hold("STOPPED_"+str(self.stop))
            self._authorize(arm,url);key=(arm,url)
            if key in self.ledger:raise Hold("DUPLICATE_ATTEMPT")
            self.pace();self.ledger.add(key);attempt=self.wall()
            wire=None;wire_mono=None;recv=None;status=None;result="UNKNOWN"
            def on_wire():
                nonlocal wire,wire_mono
                if wire is not None:raise Hold("MULTIPLE_WIRE_SEND")
                wire=self.wall();wire_mono=self.mono()
                if not 0<queue<=attempt<=wire:raise Hold("WIRE_CLOCK_ORDER")
            request=urllib.request.Request(url,method="GET",headers={"User-Agent":"ALFA-PAPER/1","Accept":"application/json","Connection":"close"})
            try:
                with self.open(request,timeout,on_wire) as resp:
                    status=resp.status
                    if status!=200:
                        self._halt("HTTP_"+str(status),resp.headers);raise Hold("HTTP_"+str(status))
                    headers=resp.headers
                    raw=resp.read(MAX_BODY+1);recv=self.wall()
                if wire is None or recv<wire or len(raw)>MAX_BODY:raise Hold("INVALID_RECEIVE")
                payload=json.loads(raw.decode("utf-8"))
                if type(payload) is dict and type(payload.get("code")) is int and payload["code"]==429:
                    self._halt("API_429",headers);raise Hold("API_429")
                ts=_validate(payload,url,recv)
                immutable=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
                self.receipts[key]=RawReceipt(arm,url,queue,attempt,wire,recv,ts,immutable)
                result="VALID";return json.loads(immutable)
            except urllib.error.HTTPError as exc:
                status=exc.code;self._halt("HTTP_"+str(status),exc.headers);exc.close()
                result=self.stop;raise Hold(result) from None
            except Exception as exc:
                result=exc.args[0] if isinstance(exc,Hold) else type(exc).__name__
                self._halt(result);raise Hold(result) from None
            finally:self.attempt_log.append({"arm":arm,"url":url,"queue_ms":queue,"attempt_ms":attempt,"wire_ms":wire,"wire_mono":wire_mono,"receive_ms":recv,"http_status":status,"result":result})
    def bind(self,arm):
        return BoundFetcher(self,arm)
    def receipt(self,arm,url,decision_ms=None):
        with self.lock:
            key=(arm,url);r=self.receipts.get(key)
            if r is None:raise Hold("MISSING_RECEIPT")
            if decision_ms is not None:
                if type(decision_ms) is not int or not r.receive_ms<=decision_ms<=self.wall():raise Hold("DECISION_CLOCK_ORDER")
                old=self.bound.get(key)
                if old is not None and old!=decision_ms:raise Hold("DECISION_ALREADY_BOUND")
                self.bound[key]=decision_ms
            return r.detached(self.bound.get(key))


@dataclass(frozen=True)
class BoundFetcher:
    broker:Broker
    arm:str
    def __call__(self,url,timeout=7.):return self.broker.fetch(self.arm,url,timeout)
