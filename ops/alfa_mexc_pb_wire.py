"""Exact bounded official PB WebSocket transport from PR103; no caller by itself."""
import base64,hashlib,os,re,socket,ssl,struct,time
from ops.alfa_mexc_pb_depth_off import Hold
WS_HOST='contract.mexc.com'
WS_PATH='/edge?Trans-Protocol=Protobuf'
MAX_BYTES=1_048_576
_TOKEN=re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
def now_ms():return time.time_ns()//1_000_000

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
    def __init__(self,deadline,guard=None):
        self.deadline=deadline;self.buf=bytearray();self.sock=None;self.guard=guard;self.send_guard=None
    def _permit(self):
        if self.guard is not None:self.guard()
    def _send(self,payload,stamp):
        def invoke():
            self._permit();stamp();return self.sock.sendall(payload)
        return invoke() if self.send_guard is None else self.send_guard(invoke)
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
        self._permit()
        raw=socket.create_connection((WS_HOST,443),timeout=self._timeout())
        try:
            raw.settimeout(self._timeout())
            self.sock=ssl.create_default_context().wrap_socket(raw,server_hostname=WS_HOST)
            key=base64.b64encode(os.urandom(16)).decode("ascii")
            msg=("GET "+WS_PATH+" HTTP/1.1\r\nHost: "+WS_HOST+"\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: "+key+"\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii")
            self.sock.settimeout(self._timeout());self._send(msg,lambda:setattr(self,'handshake_send_ns',time.monotonic_ns()))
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
        self.sock.settimeout(self._timeout());self._send(bytes([0x80|opcode,0x80|len(payload)])+key+masked,lambda:setattr(self,'last_send_ns',time.monotonic_ns()));self.last_send_return_ns=time.monotonic_ns()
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

