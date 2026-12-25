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
def _pb_seed(sym):return HOST+"/api/v1/contract/depth/"+sym+"?limit=1000"
def _funding(sym):return HOST+"/api/v1/contract/funding_rate/"+sym

def _open(request,timeout,on_wire,*,send_guard=None):
    """Stamp actual low-level HTTP socket-send invocation after DNS/TLS connect.
    No packet-level delivery proof; accepted receipt also requires HTTP 200.
    """
    class WitnessHTTP( http.client.HTTPSConnection):
        def send(self,data):
            if self.sock is None:
                if not self.auto_open:raise Hold("NO_SOCKET")
                self.connect()
            def invoke():
                on_wire()
                return super(WitnessHTTP,self).send(data)
            return invoke() if send_guard is None else send_guard(invoke)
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
    if url in {_pb_seed(s) for s in SYMBOLS}:
        # Non-decision initializer only. Exact tick, units, count, and full
        # known coverage are authenticated by native PB Source before replay.
        d=payload["data"];sym=urllib.parse.urlsplit(url).path.rsplit("/",1)[1]
        if type(d) is not dict or d.get("symbol",sym)!=sym or type(d.get("version")) is not int or not 0<d["version"]<2**63 or type(d.get("timestamp")) is not int or not 10**12<=d["timestamp"]<=receive<10**13:raise Hold("BAD_PB_INITIALIZER_CLOCK")
        for side in ("bids","asks"):
            if type(d.get(side)) is not list or not 10<=len(d[side])<=1000:raise Hold("BAD_PB_INITIALIZER_DEPTH")
        return d["timestamp"]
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
            if any((arm,u) in self.ledger for s in p for u in (_depth(s),_pb_seed(s))):raise Hold("PRIORITY_DEPTH_ALREADY_STARTED")
            return
        if url not in {_depth(s) for s in SYMBOLS} and not (arm=="B" and url in {_pb_seed(s) for s in p}):raise Hold("OUT_OF_SCOPE")
        if url in {u for s in p for u in (_depth(s),_pb_seed(s))} and not all((arm,_funding(s)) in self.receipts for s in p):raise Hold("FUNDING_NOT_COMPLETE")
    def _halt(self,reason,headers=None):
        self.stop=self.stop or reason
        raw=(headers or {}).get("Retry-After","")
        try:d=float(raw)
        except (ValueError,TypeError):
            try:d=parsedate_to_datetime(raw).timestamp()-self.wall()/1000
            except (ValueError,TypeError,OverflowError):d=0.
        self.cooldown_until=max(self.cooldown_until,self.mono()+max(15.,d if math.isfinite(d) else 15.))
    def fetch(self,arm,url,timeout=7.,*,pb_guard=None):
        if not 0<timeout<=7.:raise Hold("INVALID_TIMEOUT")
        queue=self.wall()
        with self.lock:
            if self.stop or self.mono()<self.cooldown_until:raise Hold("STOPPED_"+str(self.stop))
            self._authorize(arm,url);key=(arm,url)
            if key in self.ledger:raise Hold("DUPLICATE_ATTEMPT")
            sym=urllib.parse.urlsplit(url).path.rsplit("/",1)[1]
            if sym in SYMBOLS and url in (_depth(sym),_pb_seed(sym)):
                if any((arm,u) in self.ledger for u in (_depth(sym),_pb_seed(sym))):raise Hold("DUPLICATE_ATTEMPT")
                if (url==_pb_seed(sym))!=(pb_guard is not None):raise Hold("PB_INITIALIZER_GUARD_SCOPE")
            first_common=not self.fixture_only and arm=="COMMON" and not any(k[0]=="COMMON" for k in self.ledger)
            if first_common:
                from alfa_jit_live_adapter import guard_initial_common_market
                try:guard_initial_common_market(self)
                except Exception as exc:
                    # Fixed safe reason, never raw source/exception data.
                    reason=str(exc) if str(exc) in {"UNSEALED_LIVE_COMMON","STALE_CHECKPOINT","COMMON_BOUNDARY_ALREADY_MOVED","INSUFFICIENT_INITIAL_MINUTE_SLACK"} else "UNSEALED_LIVE_COMMON"
                    self._halt(reason);raise Hold(reason) from None
            if pb_guard is not None:
                if type(pb_guard) is not PBArmCapture or pb_guard.broker is not self or arm!='B':raise Hold('PB_SEED_GUARD_SCOPE')
                pb_guard.before_seed_wire(url)
            self.pace()
            if pb_guard is not None:pb_guard.before_seed_wire(url)
            self.ledger.add(key);attempt=self.wall()
            wire=None;wire_mono=None;recv=None;status=None;result="UNKNOWN";body_bytes=None
            def on_wire():
                nonlocal wire,wire_mono
                if wire is not None:raise Hold("MULTIPLE_WIRE_SEND")
                if first_common:
                    try:guard_initial_common_market(self)
                    except Exception as exc:
                        reason=str(exc) if str(exc) in {"UNSEALED_LIVE_COMMON","STALE_CHECKPOINT","COMMON_BOUNDARY_ALREADY_MOVED","INSUFFICIENT_INITIAL_MINUTE_SLACK"} else "UNSEALED_LIVE_COMMON"
                        raise Hold(reason) from None
                if pb_guard is not None:pb_guard.before_seed_wire(url)
                wire=self.wall();wire_mono=self.mono()
                if not 0<queue<=attempt<=wire:raise Hold("WIRE_CLOCK_ORDER")
            request=urllib.request.Request(url,method="GET",headers={"User-Agent":"ALFA-PAPER/1","Accept":"application/json","Connection":"close"})
            def halt(reason,headers=None):
                if pb_guard is not None:pb_guard.latch_failure(reason)
                self._halt(reason,headers)
            try:
                # Exact live opener supports a short atomic send/latch guard;
                # response body/headers are never held under that guard.
                response=(self.open(request,timeout,on_wire,send_guard=pb_guard.atomic_send)
                          if pb_guard is not None else self.open(request,timeout,on_wire))
                with response as resp:
                    status=resp.status
                    if status!=200:
                        halt("HTTP_"+str(status),resp.headers);raise Hold("HTTP_"+str(status))
                    headers=resp.headers
                    raw=resp.read(MAX_BODY+1);recv=self.wall();body_bytes=len(raw)
                if wire is None or recv<wire or len(raw)>MAX_BODY:raise Hold("INVALID_RECEIVE")
                payload=json.loads(raw.decode("utf-8"))
                if type(payload) is dict and type(payload.get("code")) is int and payload["code"]==429:
                    halt("API_429",headers);raise Hold("API_429")
                ts=_validate(payload,url,recv)
                immutable=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
                self.receipts[key]=RawReceipt(arm,url,queue,attempt,wire,recv,ts,immutable)
                result="VALID";return json.loads(immutable)
            except urllib.error.HTTPError as exc:
                status=exc.code;halt("HTTP_"+str(status),exc.headers);exc.close()
                result=self.stop;raise Hold(result) from None
            except Exception as exc:
                result=exc.args[0] if isinstance(exc,Hold) else type(exc).__name__
                halt(result);raise Hold(result) from None
            finally:self.attempt_log.append({"arm":arm,"url":url,"queue_ms":queue,"attempt_ms":attempt,"wire_ms":wire,"wire_mono":wire_mono,"receive_ms":recv,"http_status":status,"result":result,"body_bytes":body_bytes})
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


# Exact provider PB stream acquisition is limited to a sealed native paired B
# arm with preliminary eligible priority. It reuses the same REST broker seed
# budget and official bounded wire parser, not a second market scanner.
from contextlib import contextmanager
from threading import Thread,Condition,current_thread,main_thread
import signal
from ops.alfa_mexc_pb_depth_off import decode as decode_pb,Hold as PBHold
from ops.alfa_mexc_pb_source_off import Source as PBSource
from ops.alfa_mexc_pb_wire import WS as PBWire
from collections import deque
from copy import deepcopy

_PB_CAPTURE_AUTH=object()
PB_MAX_BUFFER_FRAMES=64
PB_MAX_BUFFER_BYTES=2_097_152
PB_MAX_TOTAL_FRAMES=128


class _AtomicSendLatch:
    """Short physical application-send invocation vs failure latch.

    An invocation already holding the lock may finish its bounded socket
    write. No queued invocation starts after the latch. Never hold this lock
    while reading HTTP/WS responses or while acquiring broker.lock.
    """
    def __init__(self):
        self._lock=Lock();self.reason=None
    def stop(self,reason):
        with self._lock:
            self.reason=self.reason or reason
    def invoke(self,check,send):
        with self._lock:
            if self.reason is not None:raise Hold('PB_ATOMIC_SEND_STOP')
            check()
            return send()


class _BufferedPBStream:
    """One subscriber, exact actual receive clocks, one REST seed, no reconnect."""
    def __init__(self,symbol,candidate,deadline):
        self.symbol=symbol;self.candidate=candidate;self.deadline=deadline
        self.condition=Condition();self.buffer=deque();self.buffer_bytes=0;self.frames=0
        self.source=None;self.error=None;self.closing=False;self.thread=None
        self.wire=PBWire(deadline);self.failure_callback=None

    def start(self):
        self.wire.open()
        payload=json.dumps({'method':'sub.depth','param':{'symbol':self.symbol}},separators=(',',':')).encode('ascii')
        self.wire.send(1,payload)
        self.thread=Thread(target=self._read,name='ALFA-PB-'+self.symbol,daemon=True);self.thread.start()

    def _read(self):
        try:
            while not self.closing and time.monotonic()<self.deadline:
                op,body,receive=self.wire.receive()
                with self.condition:
                    if self.closing:return
                    self.frames+=1
                    if self.frames>PB_MAX_TOTAL_FRAMES:raise Hold('PB_FRAME_BUDGET')
                    if op==1:
                        ctl=json.loads(body)
                        if type(ctl) is not dict or ctl.get('channel') not in ('rs.sub.depth','pong') or ctl.get('data') not in ('success',None):
                            raise Hold('PB_UNEXPECTED_TEXT')
                    elif op==2:
                        self._consume(body,receive)
                    elif op not in (9,10):raise Hold('PB_UNEXPECTED_OPCODE')
                    self.condition.notify_all()
            if not self.closing:raise Hold('PB_SOURCE_DEADLINE')
        except Exception as exc:
            notify=False
            with self.condition:
                if not self.closing:
                    self.error=str(exc) if isinstance(exc,(PBHold,Hold)) else type(exc).__name__;notify=True
                self.condition.notify_all()
            if notify:
                if self.failure_callback is not None:self.failure_callback(self.error)
                if self.source is not None:self.source.invalidate()

    def _consume(self,body,receive):
        # Must be called under condition. No market payload written/logged.
        if self.source is None:
            if len(self.buffer)>=PB_MAX_BUFFER_FRAMES or self.buffer_bytes+len(body)>PB_MAX_BUFFER_BYTES:
                raise Hold('PB_PRESEED_BUFFER_LIMIT')
            self.buffer.append((body,receive));self.buffer_bytes+=len(body)
        else:
            self.source.apply_frame(body,receive_ms=receive,apply_ms=_wall())

    def attach(self,seed):
        from alfa_jit_pb_bridge import native_spec_digest
        c=self.candidate;spec=c['contract_spec']
        with self.condition:
            if self.error or self.closing or self.source is not None:raise Hold('PB_SEED_ATTACH_SCOPE')
            historical=seed.get("url")==_pb_seed(self.symbol)
            if seed.get("url") not in (None,_depth(self.symbol),_pb_seed(self.symbol)):raise Hold("PB_INITIALIZER_URL")
            source=PBSource(symbol=self.symbol,generation='JIT-B-'+str(seed['wire_ms'])+'-'+self.symbol,
                tick=str(c['tick']),contract_size=str(spec['contractSize']),volume_step=str(spec['volUnit']),
                spec_source=native_spec_digest(c),seed_payload=seed['payload'],seed_receive_ms=seed['receive_ms'],
                buffered_seed=True,historical_initializer=historical)
            version=source._book.version;seed_version=version;started=False
            # Subscribed before seed. Discard only complete updates already
            # represented by the seed version; never slice a merged range.
            for body,receive in self.buffer:
                update=decode_pb(body,self.symbol,source._book.tick,receive)
                if not started and update.end<=seed_version:continue
                if update.begin<=version:raise Hold('PB_SEED_OVERLAP_OR_DUPLICATE')
                source.apply_frame(body,receive_ms=receive,apply_ms=_wall())
                version=update.end;started=True
            self.buffer.clear();self.buffer_bytes=0;self.source=source
            self.condition.notify_all()

    def wait_ready(self):
        with self.condition:
            while True:
                if self.error:raise Hold('PB_STREAM_'+self.error)
                if self.closing:raise Hold('PB_STREAM_CLOSED')
                if self.source is not None:
                    with self.source._lock:
                        b=self.source._book
                        if (b.valid and not b.dead and b.last is not None and b.last.receive_ms>self.source._seed_receive
                            and 0<=b.last.receive_ms-b.last.engine_ms<=2000
                            and (not b._historical_initializer or b.last.engine_ms>=b.seed_system_ms)
                            and len([p for p in b.bids if p>=b.bid_boundary])>=10
                            and len([p for p in b.asks if p<=b.ask_boundary])>=10):
                            return
                left=self.deadline-time.monotonic()
                if left<=0:raise Hold('PB_FULL_TOP10_OR_CONTIGUITY_UNKNOWN')
                self.condition.wait(min(left,.25))

    def close(self):
        self.closing=True
        try:
            if self.wire.sock:
                import socket
                self.wire.sock.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        finally:self.wire.close()
        if self.thread is not None:self.thread.join(timeout=.5)
        if self.source is not None:self.source.invalidate()
        if self.thread is not None and self.thread.is_alive():raise Hold('PB_READER_DID_NOT_STOP')


class PBArmCapture:
    def __init__(self,auth,scope,stage,broker,priority,deadline):
        if auth is not _PB_CAPTURE_AUTH:raise Hold('PB_CAPTURE_AUTH')
        from alfa_jit_pb_bridge import native_spec_digest
        self.scope=scope;self.stage=stage;self.broker=broker;self.priority=tuple(priority)
        self.deadline=deadline;self.streams={};self.seed_count=0;self.closed=False;self.started=set();self.failure=None;self.send_latch=_AtomicSendLatch()
        eligible=stage.primary._preflow[1]
        for sym in self.priority:
            candidates=[c for c in eligible if c.get('symbol')==sym]
            if not candidates or len({native_spec_digest(c) for c in candidates})!=1:
                raise Hold('PB_NATIVE_PRIORITY_OR_SPEC_UNKNOWN')
            stream=_BufferedPBStream(sym,deepcopy(candidates[0]),deadline)
            stream.wire.guard=self.check_all_started
            stream.wire.send_guard=self.atomic_send
            stream.failure_callback=self.fail_stream
            self.streams[sym]=stream

    def latch_failure(self,reason):
        self.send_latch.stop(reason)
        self.failure=self.failure or reason

    def fail_stream(self,reason):
        # Reader sets stream.error before requesting this global stop; the
        # actual wire callback can observe failure even while broker lock is held.
        self.latch_failure(reason)
        with self.broker.lock:self.broker._halt('PB_STREAM_'+reason)

    def check_all_started(self):
        if (self.closed or self.failure or self.send_latch.reason is not None or self.broker.stop or time.monotonic()>=self.deadline
            or _wall()//60000!=self.scope.nominal_ms//60000):
            raise Hold('PB_GLOBAL_SOURCE_STOP')
        for sym in tuple(self.started):
            stream=self.streams[sym]
            if stream.error or stream.closing or stream.thread is None or not stream.thread.is_alive():
                raise Hold('PB_GLOBAL_SOURCE_STOP')

    def atomic_send(self,send):
        return self.send_latch.invoke(self.check_all_started,send)

    def before_seed_wire(self,url):
        self.check_all_started()
        match=[s for s in self.priority if url==_pb_seed(s)]
        if (len(match)!=1 or self.closed or self.broker.stop or time.monotonic()>=self.deadline
            or _wall()//60000!=self.scope.nominal_ms//60000):raise Hold('PB_SEED_CLOCK_OR_STOP')
        stream=self.streams[match[0]]
        if stream.error or stream.closing or stream.source is not None or stream.thread is None or not stream.thread.is_alive():
            raise Hold('PB_SEED_STREAM_UNAVAILABLE')

    def collect(self):
        # Subscribe/buffer first, then one broker-owned seed per chosen
        # symbol, after current funding and all nonpriority B requests.
        for sym,stream in self.streams.items():
            self.check_all_started()
            stream.start();self.started.add(sym)
            self.check_all_started()
        for sym,stream in self.streams.items():
            self.check_all_started()
            if self.broker.stop or time.monotonic()>=self.deadline or _wall()//60000!=self.scope.nominal_ms//60000:
                raise Hold('PB_SEED_CLOCK_OR_STOP')
            url=_pb_seed(sym);self.broker.fetch('B',url,timeout=min(7.,max(.001,self.deadline-time.monotonic())),pb_guard=self)
            self.check_all_started()
            self.seed_count+=1;stream.attach(self.broker.receipt('B',url))
        for stream in self.streams.values():
            self.check_all_started();stream.wait_ready()
        self.check_all_started()

    def healthy(self):
        return (not self.closed and not self.failure and not self.broker.stop and self.seed_count==len(self.priority)
            and all(not s.error and not s.closing and s.source is not None and s.thread is not None
                    and s.thread.is_alive() for s in self.streams.values())
            and time.monotonic()<self.deadline)

    def observe(self):
        from contextlib import ExitStack
        if not self.healthy():raise Hold('PB_CAPTURE_NOT_LIVE')
        with ExitStack() as locks:
            for sym in sorted(self.streams):locks.enter_context(self.streams[sym].source._lock)
            actual=_wall()
            if actual//60000!=self.scope.nominal_ms//60000 or not self.healthy():
                raise Hold('PB_DECISION_CLOCK_OR_SOURCE')
            pairs={sym:(s.source,s.source.observe(decision_ms=actual)) for sym,s in self.streams.items()}
            # Existing source receipts are checked again at final native wall.
            return actual,pairs

    def close(self):
        self.closed=True;self.send_latch.stop('PB_CAPTURE_CLOSED');failed=False
        for s in self.streams.values():
            try:s.close()
            except Exception:failed=True
        if failed:raise Hold('PB_CAPTURE_CLOSE_UNVERIFIED')


@contextmanager
def _pb_process_alarm(deadline):
    if current_thread() is not main_thread() or signal.getitimer(signal.ITIMER_REAL)!=(0.0,0.0):
        raise Hold('PB_PROCESS_DEADLINE_SCOPE')
    def interrupt(*_):raise Hold('PB_PROCESS_DEADLINE')
    old_handler=signal.signal(signal.SIGALRM,interrupt)
    def disarm():signal.setitimer(signal.ITIMER_REAL,0)
    try:
        signal.setitimer(signal.ITIMER_REAL,max(.001,deadline-time.monotonic()))
        yield disarm
    finally:
        disarm();signal.signal(signal.SIGALRM,old_handler)


@contextmanager
def capture_pb_priority_arm(scope,stage,broker,priority):
    from alfa_jit_live_adapter import _live_arm_allowed,PB_NATIVE_PAIR_READY
    if (not PB_NATIVE_PAIR_READY or not _live_arm_allowed(scope,scope.nominal_ms)
        or scope.arm!='B' or broker is not scope.broker or broker.fixture_only
        or tuple(priority)!=tuple(stage.checkpoint()['primary']['priority_symbols'])
        or not 1<=len(priority)<=2 or tuple(priority)!=broker.priority.get('B')):
        raise Hold('PB_LIVE_SOURCE_RELEASE_MISSING')
    left_ms=(scope.nominal_ms//60000+1)*60000-_wall()
    if left_ms<500:raise Hold('PB_COMMON_MINUTE_WINDOW')
    deadline=time.monotonic()+min(10.,left_ms/1000.)
    # Exact production-like read-only proof runs only in its isolated main
    # process. A socket timeout alone cannot bound blocking DNS/driver code.
    captured=None
    with _pb_process_alarm(deadline) as disarm:
        try:
            captured=PBArmCapture(_PB_CAPTURE_AUTH,scope,stage,broker,priority,deadline)
            captured.collect();yield captured
        except Exception as exc:
            # No reconnect, no second seed, no fallback REST decision on this arm.
            reason=str(exc) if isinstance(exc,(Hold,PBHold)) else type(exc).__name__
            if captured is not None:captured.latch_failure(reason)
            with broker.lock:broker._halt(reason)
            raise
        finally:
            disarm()
            if captured is not None:captured.close()
