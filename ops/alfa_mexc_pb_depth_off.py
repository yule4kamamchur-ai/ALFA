"""Offline strict MEXC futures PB Depth projection; no socket or REST call."""
from decimal import Decimal,InvalidOperation
from dataclasses import dataclass
SCHEMA_COMMIT="033825833318b4bc3add4481997e9f76005c6483"
SCHEMA_BLOBS={"ContractWrapper":"cee0ee52d57e761dc1e6801edee243879e12215c","DepthInfo":"33a7e7c9d0c5e0e1dc8e86ed2b9ab226a7597f04","DepthMerge":"3a0497f183c2f42648c84e172f33ea97da3fcaf8","DepthItem":"07cc18239cedbe039bd70f8a3049e2531c0fcd1c"}
URL="wss://contract.mexc.com/edge?Trans-Protocol=Protobuf"
class Hold(ValueError):pass
def _v(b,i):
    v=0
    for k in range(10):
        if i>=len(b):raise Hold("TRUNCATED_VARINT")
        x=b[i];i+=1
        if k==9 and x>1:raise Hold("VARINT_OVERFLOW")
        v|=(x&127)<<(7*k)
        if x<128:return v,i
    raise Hold("VARINT_OVERFLOW")
def _fields(b,schema):
    if type(b) is not bytes or not 0<len(b)<=1_048_576:raise Hold("FRAME_SIZE")
    out={};i=0
    while i<len(b):
        tag,i=_v(b,i);n,w=tag>>3,tag&7
        if n not in schema or schema[n][0]!=w:raise Hold("UNEXPECTED_FIELD")
        if w==0:x,i=_v(b,i)
        elif w==2:
            count,i=_v(b,i)
            if i+count>len(b):raise Hold("TRUNCATED_FIELD")
            x=b[i:i+count];i+=count
        else:raise Hold("WIRE_TYPE")
        if schema[n][1]:out.setdefault(n,[]).append(x)
        elif n in out:raise Hold("DUPLICATE_FIELD")
        else:out[n]=x
    return out
def _d(x):
    if type(x) not in (str,int,float,Decimal) or len(str(x))>50:raise Hold("BAD_DECIMAL")
    try:v=Decimal(str(x))
    except InvalidOperation:raise Hold("BAD_DECIMAL") from None
    if not v.is_finite() or abs(v)>Decimal("1e20") or abs(v.as_tuple().exponent)>20:raise Hold("BAD_DECIMAL")
    return v
def _str(b):
    try:return b.decode("utf8")
    except (UnicodeError,AttributeError):raise Hold("BAD_TEXT") from None
def _levels(raw,tick,*,include_counts=False):
    out={};counts={}
    if len(raw)>3000:raise Hold("LEVEL_CAP")
    for row in raw:
        if type(row) is bytes:
            d=_fields(row,{1:(2,False),2:(2,False),3:(0,False)})
            p,q,n=_d(_str(d.get(1))),_d(_str(d.get(2))),d.get(3,0)
        else:
            if type(row) is not list or len(row)!=3:raise Hold("BAD_LEVEL")
            p,q,n=_d(row[0]),_d(row[1]),row[2]
        if p<=0 or p%tick or q<0 or type(n) is not int or not 0<=n<=2**31-1 or bool(q)!=bool(n) or p in out:raise Hold("BAD_LEVEL")
        out[p]=q;counts[p]=n
    return (out,counts) if include_counts else out
@dataclass(frozen=True)
class Update:
    symbol:str
    begin:int
    end:int
    engine_ms:int
    system_ms:int
    receive_ms:int
    asks:tuple
    bids:tuple
    ask_counts:tuple
    bid_counts:tuple
def decode(frame,symbol,tick,receive_ms):
    w=_fields(frame,{1:(2,False),2:(2,False),3:(0,False),2015:(2,False),2016:(2,False)})
    if _str(w.get(1))!=symbol or _str(w.get(2))!="push.depth" or (2015 in w)==(2016 in w):raise Hold("WRAPPER_SCOPE")
    if 2016 in w:
        d=_fields(w[2016],{1:(2,True),2:(2,True),3:(0,False),4:(0,False),5:(0,False),6:(0,False)})
        begin,end,cts=d.get(3),d.get(4),d.get(6)
        inner=d.get(5)
        if inner is not None and (type(inner) is not int or not 10**12<=inner<=receive_ms):raise Hold("INNER_TIME")
    else:
        d=_fields(w[2015],{1:(2,True),2:(2,True),3:(0,False),4:(0,False)})
        begin=end=d.get(3);cts=d.get(4)
    ts=w.get(3);tick=_d(tick)
    if tick<=0 or not all(type(x) is int for x in (begin,end,cts,ts,receive_ms)) or not 0<begin<=end<2**63 or not 10**12<=cts<=ts<=receive_ms<10**13:raise Hold("CLOCK_VERSION")
    asks,ac=_levels(d.get(1,[]),tick,include_counts=True)
    bids,bc=_levels(d.get(2,[]),tick,include_counts=True)
    return Update(symbol,begin,end,cts,ts,receive_ms,tuple(asks.items()),tuple(bids.items()),
      tuple(ac.items()),tuple(bc.items()))

class Book:
    """One verified REST seed + exact contiguous WS updates; any gap latches HOLD.
    No BBO event timestamp until first valid engine-clock update.
    """
    def __init__(self,symbol,tick,payload,receive_ms,*,buffered_seed=False,historical_initializer=False):
        self.symbol=symbol;self.tick=_d(tick);self.valid=False;self.dead=False;self.last=None
        if self.tick<=0 or type(payload) is not dict or payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"]!=0:raise Hold("SEED_ENVELOPE")
        d=payload.get("data")
        if type(d) is not dict:raise Hold("SEED_ENVELOPE")
        v=d.get("version");ts=d.get("timestamp")
        if d.get("symbol",symbol)!=symbol or type(v) is not int or v<=0 or type(ts) is not int or not 10**12<=ts<=receive_ms<10**13 or (not historical_initializer and not 0<=receive_ms-ts<=2000):raise Hold("SEED_CLOCK")
        if type(buffered_seed) is not bool or type(historical_initializer) is not bool or (historical_initializer and not buffered_seed):raise Hold('SEED_BUFFER_SCOPE')
        self._historical_initializer=historical_initializer
        self.seed_system_ms=ts
        if historical_initializer and (type(d.get('asks')) is not list or type(d.get('bids')) is not list or not 10<=len(d['asks'])<=1000 or not 10<=len(d['bids'])<=1000):raise Hold('SEED_FULL_TOP10_UNKNOWN')
        self.version=v;self.seed_received=receive_ms;self._buffered_seed=buffered_seed
        self.asks,self.ask_counts=_levels(d["asks"],self.tick,include_counts=True)
        self.bids,self.bid_counts=_levels(d["bids"],self.tick,include_counts=True)
        if not self.asks or not self.bids or len(self.asks)>1000 or len(self.bids)>1000 or any(q<=0 for q in (*self.asks.values(),*self.bids.values())) or max(self.bids)>=min(self.asks):raise Hold("SEED_BOOK")
        # Provider depth snapshot is limited; do not infer unseen levels beyond seed.
        self.ask_boundary=max(self.asks);self.bid_boundary=min(self.bids)
    def apply(self,u):
        if self.dead:raise Hold("LATCHED")
        try:
            if u.symbol!=self.symbol or u.begin!=self.version+1 or (u.receive_ms<self.seed_received and not self._buffered_seed) or (self.last and (u.engine_ms<self.last.engine_ms or u.receive_ms<self.last.receive_ms)):raise Hold("VERSION_GAP_OR_CLOCK")
            asks=dict(self.asks);bids=dict(self.bids)
            ac=dict(self.ask_counts);bc=dict(self.bid_counts)
            for book,counts,rows,raw_counts in ((asks,ac,u.asks,u.ask_counts),(bids,bc,u.bids,u.bid_counts)):
                levels=dict(raw_counts)
                if len(levels)!=len(rows) or set(levels)!={p for p,_ in rows}:raise Hold("COUNT_SCOPE")
                for price,qty in rows:
                    n=levels[price]
                    if type(n) is not int or not 0<=n<=2**31-1 or bool(qty)!=bool(n):raise Hold("COUNT_VALUE")
                    if qty:book[price]=qty;counts[price]=n
                    else:book.pop(price,None);counts.pop(price,None)
                if set(book)!=set(counts):raise Hold("COUNT_BOOK_SCOPE")
            # If known seed range disappears, a previously unseen level may be better.
            if not asks or not bids or max(bids)>=min(asks) or min(asks)>self.ask_boundary or max(bids)<self.bid_boundary or len(asks)>5000 or len(bids)>5000:raise Hold("BOOK_UNKNOWN")
            self.asks,self.bids=asks,bids;self.ask_counts,self.bid_counts=ac,bc;self.version=u.end;self.last=u;self.valid=True
            if u.receive_ms>=self.seed_received:self._buffered_seed=False
        except Exception:self.dead=True;self.valid=False;raise
    def observe(self,decision_ms):
        if self.dead or not self.valid or self.last is None:raise Hold("NO_ENGINE_BOOK")
        if self._historical_initializer and (self.last.receive_ms<=self.seed_received or self.last.engine_ms<self.seed_system_ms):raise Hold("NO_POSTSEED_ENGINE_BOOK")
        u=self.last
        if type(decision_ms) is not int or not u.receive_ms<=decision_ms or not 0<=decision_ms-u.engine_ms<=2000:raise Hold("STALE")
        bid=max(self.bids);ask=min(self.asks)
        return {"status":"OBSERVED_ENGINE_BOOK_ONLY","symbol":self.symbol,"version":self.version,"cts":u.engine_ms,"system_ms":u.system_ms,"receive_ms":u.receive_ms,"decision_ms":decision_ms,"bid":str(bid),"ask":str(ask),"bid_contracts":str(self.bids[bid]),"ask_contracts":str(self.asks[ask]),"execution":"UNKNOWN"}
