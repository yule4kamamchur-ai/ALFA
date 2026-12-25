"""One authorized native PB source proof only; no trading/state mutation."""
from __future__ import annotations
import base64, hashlib, json, os, re, signal, socket, ssl, struct, subprocess, time
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
from alfa_mexc_pb_depth_off import Book, decode, Hold

REPO="yule4kamamchur-ai/ALFA"
# Replaced only when a new actual active order is explicitly approved.
# The entire module + immutable manifest must be pinned and independently audited.
PERMIT={"branch":"research/pb-engine-source-proof-sui-usdt-5993969-20261225","entry":"0.5933","event":"SUI_USDT:1:EVENT:5993969","expiry_ts":1798192371840,"frozen_sha":"ee3b4dd8443fbe32c10259df5ae14782599ea4856182c759ddeca00bcc064c06","placed_ts":1798191471840,"placement_blob":"bf928336630fb45d506a0ed41e05188203ea3593","placement_ref":"81985b39876d6116dba3f2ea5c9e795d0330a06f","side":1,"signal":"SUI_USDT:1:SMC_ORDER_BLOCK:900000:1798191000000:LIMIT:DNA:0.5933","sizing_sha":"43f36d84fd0a514c6ed52439b3b29cd5d4dcb2c91a7f1dd45b0e909af9c4ae81","slot":"cm_slot","stop":"0.5805","symbol":"SUI_USDT","tick":"0.0001","tp":"0.6197","trade_id":"SUI_USDT:1:SMC_ORDER_BLOCK:900000:1798191000000:LIMIT:DNA:0.5933","trade_sha":"1c92d485b9a1a2f17c6cb4d51be9ce709890b0270219e74045233ab859ef95a3"}
SYMBOLS=frozenset(("LINK_USDT","SOL_USDT","LTC_USDT","SUI_USDT","APT_USDT","ORDI_USDT","NEAR_USDT"))
SLOTS=frozenset(("oil_slot","cm_slot","metal_slot"))
PERMIT_FIELDS=frozenset(("symbol","slot","event","signal","trade_id","trade_sha","placement_ref","placement_blob",
    "placed_ts","expiry_ts","side","entry","stop","tp","tick","frozen_sha","sizing_sha","branch"))
def _hash_obj(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def _configure():
    global SYMBOL,SLOT,EVENT,SIGNAL,TRADE_ID,TRADE_SHA,PLACEMENT_REF,PLACEMENT_BLOB,PLACED,EXPIRY,SIDE,ENTRY,STOP,TP,TICK,FROZEN_SHA,SIZING_SHA,BRANCH,SEED_URL
    p=PERMIT
    if type(p) is not dict or set(p)!=PERMIT_FIELDS:raise Hold("NO_EXACT_OWNER_PERMIT")
    if p["symbol"] not in SYMBOLS or p["slot"] not in SLOTS or type(p["side"]) is not int or p["side"] not in (-1,1):raise Hold("PERMIT_IDENTITY")
    prefix=p["symbol"]+":"+str(p["side"])+":"
    event=p["event"]
    if not isinstance(event,str) or not re.fullmatch(re.escape(prefix)+"EVENT:[0-9]+",event):raise Hold("PERMIT_EVENT")
    for k in ("signal","trade_id"):
        if not isinstance(p[k],str) or not p[k].startswith(prefix) or len(p[k])>200:raise Hold("PERMIT_SIGNAL")
    for k in ("trade_sha","frozen_sha","sizing_sha"):
        if not isinstance(p[k],str) or not re.fullmatch(r"[0-9a-f]{64}",p[k]):raise Hold("PERMIT_DIGEST")
    for k in ("placement_ref","placement_blob"):
        if not isinstance(p[k],str) or not re.fullmatch(r"[0-9a-f]{40}",p[k]):raise Hold("PERMIT_REF")
    if not all(type(p[k]) is int and 10**12<=p[k]<10**13 for k in ("placed_ts","expiry_ts")) or not 0<p["expiry_ts"]-p["placed_ts"]<=900000:raise Hold("PERMIT_TTL")
    nums=tuple(Decimal(str(p[k])) for k in ("entry","stop","tp","tick"))
    if not all(x.is_finite() and x>0 for x in nums):raise Hold("PERMIT_PRICE")
    entry,stop,tp,tick=nums
    if any(x%tick for x in (entry,stop,tp)) or not p["side"]*(entry-stop)>0 or not p["side"]*(tp-entry)>0:raise Hold("PERMIT_GEOMETRY")
    expected_prefix="research/pb-engine-source-proof-"+p["symbol"].lower().replace("_","-")+"-"+event.rsplit(":",1)[1]+"-"
    if not isinstance(p["branch"],str) or not re.fullmatch(re.escape(expected_prefix)+r"[0-9]{8}",p["branch"]):raise Hold("PERMIT_BRANCH")
    SYMBOL,SLOT,EVENT,SIGNAL,TRADE_ID,TRADE_SHA,PLACEMENT_REF,PLACEMENT_BLOB,PLACED,EXPIRY,SIDE=(p[k] for k in ("symbol","slot","event","signal","trade_id","trade_sha","placement_ref","placement_blob","placed_ts","expiry_ts","side"))
    ENTRY,STOP,TP,TICK=nums;FROZEN_SHA,SIZING_SHA,BRANCH=p["frozen_sha"],p["sizing_sha"],p["branch"]
    SEED_URL="https://api.mexc.com/api/v1/contract/depth/"+SYMBOL+"?limit=1000"
WS_HOST="contract.mexc.com"
WS_PATH="/edge?Trans-Protocol=Protobuf"
MAX_BYTES=1_048_576
def now_ms():return time.time_ns()//1_000_000

def _api(path,raw=False):
    cmd=["gh","api","--hostname","github.com","--method","GET"]
    if raw:cmd+=["-H","Accept: application/vnd.github.raw+json"]
    p=subprocess.run(cmd+[path],capture_output=True,timeout=5,check=False)
    if p.returncode or len(p.stdout)>3_000_000:raise Hold("PUBLIC_STATE_READ_FAILED")
    return json.loads(p.stdout)
def _head():
    obj=_api("repos/"+REPO+"/git/ref/heads/alfa-runtime")
    sha=obj["object"]["sha"]
    if obj.get("ref")!="refs/heads/alfa-runtime" or not re.fullmatch(r"[0-9a-f]{40}",sha):raise Hold("RUNTIME_REF_UNKNOWN")
    return sha
def _state(ref,expected_blob=None):
    d=_api("repos/"+REPO+"/contents/state/multi_scanner_state.json?ref="+ref)
    if d.get("type")!="file" or d.get("encoding")!="base64" or not isinstance(d.get("content"),str):raise Hold("STATE_BLOB_UNAVAILABLE")
    data=base64.b64decode("".join(d["content"].split()),validate=True)
    oid=hashlib.sha1(("blob "+str(len(data))+"\0").encode()+data).hexdigest()
    if oid!=d.get("sha") or (expected_blob is not None and oid!=expected_blob):raise Hold("STATE_BLOB_MISMATCH")
    return json.loads(data)

def _active(state):
    a=state.get(SLOT,{}).get("active")
    if type(a) is not dict or any(a.get(k)!=v for k,v in {"symbol":SYMBOL,"signal_event_key":EVENT,"phase":"PENDING_LIMIT","order_type":"LIMIT","side":SIDE,"placed_ts":PLACED,"expires_ts":EXPIRY,"opened_ts":None,"trade_id":TRADE_ID,"signal_id":SIGNAL,"alpha_profile":"V168_PROFIT_5_7","alpha_limit_strict":True}.items()):raise Hold("ACTIVE_IDENTITY_CHANGED")
    if any(Decimal(str(a.get(k)))!=v for k,v in {"entry":ENTRY,"initial_stop":STOP,"stop":STOP,"tp":TP,"tick":TICK}.items()):raise Hold("ACTIVE_GEOMETRY_CHANGED")
    expected=[SYMBOL,EVENT,SIGNAL,SIDE,float(ENTRY),float(STOP),float(TP),"LIMIT"]
    sizing=a.get("sizing")
    if a.get("primary_target_frozen")!=expected or type(sizing) is not dict or not sizing or not isinstance(sizing.get("primary_leverage_witness_sha256"),str) or _hash_obj(expected)!=FROZEN_SHA or _hash_obj(sizing)!=SIZING_SHA:raise Hold("ACTIVE_FROZEN_IDENTITY_UNKNOWN")
    return a

def _placement_receipt(state):
    recs=state.get("main_summary",{}).get("decision_audit",{}).get("native_dna_ab_receipts",{}).get("records",[])
    matches=[r for r in recs if r.get("symbol")==SYMBOL and r.get("baseline",{}).get("execution",{}).get("placed_ts")==PLACED]
    return matches

def active_guard():
    if (os.getenv("GITHUB_REPOSITORY")!=REPO or os.getenv("GITHUB_EVENT_NAME")!="pull_request" or
        os.getenv("GITHUB_HEAD_REF")!=BRANCH or os.getenv("GITHUB_RUN_ATTEMPT")!="1" or os.getenv("GITHUB_ACTOR_ID")!="286479969" or not os.getenv("GITHUB_ACTOR") or os.getenv("GITHUB_TRIGGERING_ACTOR")!=os.getenv("GITHUB_ACTOR") or not os.getenv("GH_TOKEN")):raise Hold("UNAUTHORIZED_EXECUTION_CONTEXT")
    event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr=event.get("pull_request",{});head=pr.get("head",{});base=pr.get("base",{})
    sha=head.get("sha")
    if (event.get("action")!="opened" or event.get("sender",{}).get("id")!=286479969 or event.get("repository",{}).get("id")!=1503999681
        or head.get("ref")!=BRANCH or head.get("repo",{}).get("full_name")!=REPO or base.get("ref")!="main"
        or not isinstance(sha,str) or not re.fullmatch(r"[0-9a-f]{40}",sha) or sha!=os.getenv("EXPECTED_HEAD_SHA")):raise Hold("PR_EVENT_NOT_APPROVED")
    checked=subprocess.run(["git","rev-parse","HEAD"],capture_output=True,text=True,timeout=3,check=False)
    if checked.returncode or checked.stdout.strip()!=sha:raise Hold("CHECKOUT_MISMATCH")
    placement=_state(PLACEMENT_REF,PLACEMENT_BLOB);original=_active(placement)
    records=_placement_receipt(placement)
    if len(records)!=1 or records[0]["baseline"]["execution"].get("trade_sha256")!=TRADE_SHA or records[0]["baseline"]["execution"].get("expires_ts")!=EXPIRY:raise Hold("PLACEMENT_RECEIPT_MISMATCH")
    h1=_head();state=_state(h1);current_active=_active(state)
    if current_active["sizing"]!=original["sizing"] or current_active["primary_target_frozen"]!=original["primary_target_frozen"]:raise Hold("ACTIVE_FROZEN_SIZING_CHANGED")
    # Later cycles can omit placement diagnostics; exact immutable original and
    # latest active lifecycle identity are both independently verified above.
    current=_placement_receipt(state)
    if len(current)>1 or (current and (current[0]["baseline"]["execution"].get("trade_sha256")!=TRADE_SHA or current[0]["baseline"]["execution"].get("expires_ts")!=EXPIRY)):raise Hold("CURRENT_RECEIPT_CONFLICT")
    health=state["health"];run=str(health["run_id"])
    runs=_api("repos/"+REPO+"/actions/workflows/alfa-paper.yml/runs?per_page=1")["workflow_runs"]
    if len(runs)!=1 or str(runs[0]["id"])!=run or runs[0]["status"]!="completed" or runs[0]["conclusion"]!="success":raise Hold("ORDINARY_SCAN_NOT_QUIESCENT")
    if _head()!=h1:raise Hold("RUNTIME_CHANGED")
    now=now_ms();updated=state.get("updated_ts")
    if type(updated) is not int or not 0<=now-updated<=60_000 or not PLACED<now<EXPIRY-25_000:raise Hold("ACTIVE_OR_CADENCE_WINDOW")
    return h1,run,now

_TOKEN=re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
def validate_handshake(head,key):
    """RFC-style bounded headers. No raw names/values/cookies in error output."""
    try:lines=head.decode("iso-8859-1").split("\r\n")
    except (AttributeError,UnicodeError):raise Hold("HANDSHAKE_MALFORMED_STATUS") from None
    parts=lines[0].split()
    if len(parts)<2 or parts[0]!="HTTP/1.1" or len(parts[1])!=3 or not parts[1].isascii() or not parts[1].isdigit():raise Hold("HANDSHAKE_MALFORMED_STATUS")
    if parts[1]!="101":raise Hold("WS_HTTP_"+parts[1])
    headers={}
    critical={"upgrade","sec-websocket-accept"}
    for line in lines[1:]:
        k,sep,v=line.partition(":")
        if not sep or not _TOKEN.fullmatch(k) or any(ord(x)<32 and x!="\t" or ord(x)==127 for x in v):raise Hold("HANDSHAKE_MALFORMED_HEADER")
        name=k.lower()
        if name in critical and name in headers:raise Hold("HANDSHAKE_DUPLICATE_CRITICAL")
        headers.setdefault(name,[]).append(v.strip(" \t"))
    # HTTP permits combining list-valued Connection fields, and multiple
    # unrelated response headers. Noncritical values are never persisted/used.
    tokens=[v.strip(" \t").lower() for line in headers.get("connection",[]) for v in line.split(",")]
    if not all(_TOKEN.fullmatch(x) for x in tokens) or "upgrade" not in tokens:raise Hold("HANDSHAKE_CONNECTION_TOKEN")
    if len(headers.get("upgrade",[]))!=1 or headers["upgrade"][0].lower()!="websocket":raise Hold("HANDSHAKE_UPGRADE_MISMATCH")
    expect=base64.b64encode(hashlib.sha1((key+"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()).decode("ascii")
    if headers.get("sec-websocket-accept")!=[expect]:raise Hold("HANDSHAKE_ACCEPT_MISMATCH")
    if "sec-websocket-extensions" in headers:raise Hold("HANDSHAKE_UNSOLICITED_EXTENSION")
    if "sec-websocket-protocol" in headers:raise Hold("HANDSHAKE_UNSOLICITED_PROTOCOL")

class WS:
    def __init__(self,deadline):
        self.deadline=deadline;self.buf=bytearray();self.sock=None
    def _timeout(self,limit=3.0):
        left=self.deadline-time.monotonic()
        if left<=0:raise Hold("DEADLINE")
        return min(limit,left)
    def _read(self,n):
        while len(self.buf)<n:
            self.sock.settimeout(self._timeout())
            chunk=self.sock.recv(min(65536,max(1,n-len(self.buf))))
            if not chunk:raise Hold("WS_CLOSED")
            self.buf.extend(chunk)
        out=bytes(self.buf[:n]);del self.buf[:n];return out
    def open(self):
        raw=socket.create_connection((WS_HOST,443),timeout=self._timeout())
        try:
            raw.settimeout(self._timeout())
            self.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=WS_HOST)
            key=base64.b64encode(os.urandom(16)).decode("ascii")
            msg=("GET "+WS_PATH+" HTTP/1.1\r\nHost: "+WS_HOST+"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: "+key+"\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii")
            self.sock.settimeout(self._timeout());self.handshake_send_ns=time.monotonic_ns();self.sock.sendall(msg)
            while b"\r\n\r\n" not in self.buf:
                self.sock.settimeout(self._timeout());chunk=self.sock.recv(4096)
                if not chunk:raise Hold("HANDSHAKE_CLOSED")
                self.buf.extend(chunk)
                if len(self.buf)>16384:raise Hold("HANDSHAKE_SIZE")
            end=self.buf.index(b"\r\n\r\n");head=bytes(self.buf[:end]);del self.buf[:end+4]
            validate_handshake(head,key)
            self.handshake_accept_ns=time.monotonic_ns()
        except Exception:
            if self.sock:self.sock.close()
            else:raw.close()
            raise
    def send(self,opcode,payload):
        if type(payload) is not bytes or len(payload)>=126:raise Hold("OUTGOING_FRAME_SIZE")
        key=os.urandom(4);masked=bytes(x^key[i%4] for i,x in enumerate(payload))
        self.sock.settimeout(self._timeout());self.last_send_ns=time.monotonic_ns();self.sock.sendall(bytes([0x80|opcode,0x80|len(payload)])+key+masked);self.last_send_return_ns=time.monotonic_ns()
    def receive(self):
        a,b=self._read(2);opcode=a&15;n=b&127
        if a&0x70 or not a&0x80 or b&0x80 or opcode not in (1,2,8,9,10):raise Hold("WS_FRAME_FLAGS")
        if n==126:n=struct.unpack("!H",self._read(2))[0]
        elif n==127:n=struct.unpack("!Q",self._read(8))[0]
        if n>MAX_BYTES or (opcode>=8 and n>125):raise Hold("WS_FRAME_SIZE")
        body=self._read(n);receive=now_ms();self.last_frame_receive_ns=time.monotonic_ns()
        if opcode==8:raise Hold("WS_CLOSE_FRAME")
        if opcode==9:self.send(10,body)
        return opcode,body,receive
    def close(self):
        if self.sock:self.sock.close()

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def seed_once(deadline):
    left=deadline-time.monotonic()
    if left<=0:raise Hold("DEADLINE")
    opener=build_opener(ProxyHandler({}),NoRedirect())
    try:
        with opener.open(Request(SEED_URL,method="GET",headers={"User-Agent":"ALFA-BBO-proof/1","Accept":"application/json","Connection":"close"}),timeout=min(3.,left)) as resp:
            if resp.status!=200:raise Hold("REST_HTTP_"+str(resp.status))
            body=resp.read(MAX_BYTES+1);received=now_ms()
    except HTTPError as exc:
        status=exc.code;exc.close();raise Hold("REST_HTTP_"+str(status)) from None
    if len(body)>MAX_BYTES or time.monotonic()>deadline:raise Hold("SEED_SIZE_OR_DEADLINE")
    return json.loads(body,parse_float=Decimal),received

def main():
    report={"status":"HOLD","wss_attempts":0,"seed_GET_attempts":0,"subscriptions":0,"frames":0,"depth_frames":0,"contiguous":0,"fresh_le2000_at_observe":0,"actual_native_decision":"NOT_EVALUATED","execution":"UNKNOWN","source":"MEXC_PB_ENGINE_CTS","production":"UNCHANGED"}
    ws=None;old_handler=None;ages=[];receive_ages=[];versions=[];system_gaps=[];system_to_receive=[];decode_ms=[];apply_ms=[]
    try:
        _configure()
        report["permit_sha256"]=_hash_obj(PERMIT)
        sha,run,guard_ms=active_guard()
        report.update(runtime_sha=sha,ordinary_run=run,guard_ms=guard_ms)
        deadline=time.monotonic()+20.
        def interrupt(*_):raise Hold("BOUNDED_DEADLINE")
        old_handler=signal.signal(signal.SIGALRM,interrupt);signal.setitimer(signal.ITIMER_REAL,20.)
        ws=WS(deadline);report["wss_attempts"]=1;ws.open()
        report["handshake_header_wait_ms"]=round((ws.handshake_accept_ns-ws.handshake_send_ns)/1e6,3)
        # One seed after successful 101, before subscription. Guard still valid
        # only within its bounded launch window; no repeated HTTP if it fails.
        if now_ms()>=EXPIRY-1000 or _head()!=sha:raise Hold("ACTIVE_OR_RUNTIME_CHANGED_BEFORE_SEED")
        latest=_api("repos/"+REPO+"/actions/workflows/alfa-paper.yml/runs?per_page=1")["workflow_runs"]
        if len(latest)!=1 or str(latest[0]["id"])!=run or latest[0]["status"]!="completed":raise Hold("ORDINARY_SCAN_STARTED_BEFORE_SEED")
        if deadline-time.monotonic()<5:raise Hold("INSUFFICIENT_BOUNDED_WINDOW")
        report["seed_GET_attempts"]=1
        seed_begin=time.monotonic_ns();seed,received=seed_once(deadline);report["seed_call_to_return_ms"]=round((time.monotonic_ns()-seed_begin)/1e6,3);book=Book(SYMBOL,TICK,seed,received)
        if now_ms()>=EXPIRY-1000 or _head()!=sha:raise Hold("ACTIVE_OR_RUNTIME_CHANGED_BEFORE_SUBSCRIPTION")
        latest=_api("repos/"+REPO+"/actions/workflows/alfa-paper.yml/runs?per_page=1")["workflow_runs"]
        if len(latest)!=1 or str(latest[0]["id"])!=run or latest[0]["status"]!="completed" or deadline-time.monotonic()<2:raise Hold("ORDINARY_SCAN_OR_WINDOW_CHANGED_BEFORE_SUBSCRIPTION")
        payload=json.dumps({"method":"sub.depth","param":{"symbol":SYMBOL}},separators=(",",":")).encode("ascii")
        ws.send(1,payload);report["subscriptions"]=1;sub_send=ws.last_send_ns;report["subscription_socket_send_return_ms"]=round((ws.last_send_return_ns-sub_send)/1e6,3)
        first=None;last=None
        while time.monotonic()<deadline and report["frames"]<100 and now_ms()<EXPIRY:
            op,data,receive=ws.receive();report["frames"]+=1
            if op==1:
                # Bounded documented subscribe acknowledgement only; no
                # market text substitution for a requested PB source.
                ctl=json.loads(data)
                if ctl.get("channel") not in ("rs.sub.depth","pong") or ctl.get("data") not in ("success",None):raise Hold("UNEXPECTED_TEXT")
                continue
            if op in (9,10):continue
            report["depth_frames"]+=1
            received_ns=ws.last_frame_receive_ns;update=decode(data,SYMBOL,TICK,receive);decoded_ns=time.monotonic_ns();book.apply(update);applied_ns=time.monotonic_ns();report["contiguous"]+=1
            if first is None:first=update.engine_ms;report["subscription_send_to_first_contiguous_receive_ms"]=round((received_ns-sub_send)/1e6,3)
            last=update.engine_ms
            observed=now_ms();receive_ages.append(receive-update.engine_ms);ages.append(observed-update.engine_ms);versions.append(update.end)
            system_gaps.append(update.system_ms-update.engine_ms);system_to_receive.append(receive-update.system_ms);decode_ms.append(round((decoded_ns-received_ns)/1e6,3));apply_ms.append(round((applied_ns-decoded_ns)/1e6,3))
            try:
                book.observe(observed);report["fresh_le2000_at_observe"]+=1
            except Hold:pass
        report.update(first_engine_ms=first,last_engine_ms=last,status="OBSERVED_ENGINE_BOOK_ONLY" if report["contiguous"]>=3 and report["fresh_le2000_at_observe"]>=3 else "HOLD")
    except Exception as e:
        reason=str(e) if isinstance(e,Hold) else type(e).__name__;report["reason"]=reason
        if reason in ("BOUNDED_DEADLINE","DEADLINE") and report["contiguous"]>=3 and report["fresh_le2000_at_observe"]>=3:report["status"]="OBSERVED_ENGINE_BOOK_ONLY"
    finally:
        if old_handler is not None:signal.setitimer(signal.ITIMER_REAL,0);signal.signal(signal.SIGALRM,old_handler)
        if ws:ws.close()
    if ages:report.update(engine_to_receive_ms_min=min(receive_ages),engine_to_receive_ms_max=max(receive_ages),engine_to_observe_ms_min=min(ages),engine_to_observe_ms_max=max(ages),first_version=versions[0],last_version=versions[-1],engine_to_system_ms_max=max(system_gaps),system_to_receive_ms_max=max(system_to_receive),receive_to_decode_ms_max=max(decode_ms),decode_to_apply_ms_max=max(apply_ms),clock_offset="UNKNOWN_NOT_RTT")
    print(json.dumps(report,sort_keys=True))
if __name__=="__main__":main()
