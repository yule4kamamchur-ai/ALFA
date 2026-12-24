"""Private opt-in witness for existing MEXC REST depth response, no I/O or gates."""
from __future__ import annotations
import hashlib,json,re
from decimal import Decimal
from threading import Lock
from urllib.parse import urlsplit

MAX_BYTES=64_000
MAX_PAYLOAD_BYTES=128_000
MAX_SYMBOLS=16
MAX_LEVELS=10
AGE_MS=2_000
LAYOUT="MEXC_CONTRACT_REST_PRICE_CONTRACTS_ORDERS_V1"
_NATIVE_FIELDS=("depth_ts","depth_received_ts","best_bid","best_ask","depth_count_imbalance","depth_qty_imbalance","depth_layout")

def encoded(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sha(x):
    return hashlib.sha256(encoded(x)).hexdigest()

def integer(x):
    if type(x) is int:
        return x
    if type(x) is str and 1<=len(x)<=32 and x.isascii() and x.isdecimal():
        return int(x)
    raise ValueError("INTEGER")

def dec(x):
    if type(x) not in (int,float,str) or len(str(x))>64:
        raise ValueError("DECIMAL")
    y=Decimal(str(x))
    if not y.is_finite() or not 0<y<=Decimal("1e15"):
        raise ValueError("DECIMAL")
    return y

def clock(x):
    if type(x) not in (list,tuple) or len(x)!=2 or any(type(v) is not int or v<=0 for v in x) or not 10**12<=x[0]<10**13:
        raise ValueError("CLOCK")
    return list(x)

def ordered(*clocks):
    return all(a[0]<=b[0] and a[1]<=b[1] for a,b in zip(clocks,clocks[1:]))

def exact_url(url,symbol):
    u=urlsplit(url)
    if not re.fullmatch(r"[A-Z0-9]+_USDT",symbol) or u.scheme!="https" or u.netloc!="api.mexc.com" or u.path!="/api/v1/contract/depth/"+symbol or u.query!="limit=10" or u.fragment:
        raise ValueError("SOURCE")
    return url

def levels(raw):
    if type(raw) is not list or not 1<=len(raw)<=MAX_LEVELS:
        raise ValueError("LEVEL_COUNT")
    out=[]; seen=set()
    for row in raw:
        if type(row) not in (list,tuple) or len(row)!=3:
            raise ValueError("LEVEL_LAYOUT")
        price,qty,count=row
        p,q=dec(price),dec(qty)
        n=integer(count)
        if p in seen or not 0<n<=10**12:
            raise ValueError("AMBIGUOUS_LEVEL")
        seen.add(p)
        out.append(list(row))
    return out

def native_part(row):
    if type(row) is not dict or not all(k in row for k in _NATIVE_FIELDS):
        raise ValueError("NATIVE_RESULT")
    return {k:row[k] for k in _NATIVE_FIELDS}

def receipt(symbol,url,payload,native,queued,started,decoded,parsed):
    exact_url(url,symbol)
    q,s,d,p=map(clock,(queued,started,decoded,parsed))
    if not ordered(q,s,d,p):
        raise ValueError("CLOCK_ORDER")
    if type(payload) is not dict or payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"]!=0 or len(encoded(payload))>MAX_PAYLOAD_BYTES:
        raise ValueError("PAYLOAD")
    data=payload.get("data")
    if type(data) is not dict:
        raise ValueError("DATA")
    ts=integer(data.get("timestamp"))
    n=native_part(native)
    received=n["depth_received_ts"]
    if type(received) is not int or n["depth_ts"]!=ts or n["depth_layout"]!=LAYOUT or not 0<=received-ts<=30_000 or received>d[0]:
        raise ValueError("NATIVE_CLOCK")
    asks,bids=levels(data.get("asks")),levels(data.get("bids"))
    best_ask=min(dec(x[0]) for x in asks);best_bid=max(dec(x[0]) for x in bids)
    if best_bid>=best_ask or float(best_bid)!=n["best_bid"] or float(best_ask)!=n["best_ask"]:
        raise ValueError("NATIVE_BBO")
    raw_version=data.get("version")
    try:
        version=integer(raw_version)
        if not 0<version<=10**30:
            raise ValueError("VERSION")
    except Exception:
        version=None
    wire={"timestamp":data["timestamp"],"version":raw_version if version is not None else None,"asks":asks,"bids":bids}
    return dict(status="OBSERVED_DEPTH_SNAPSHOT",symbol=symbol,source_url=url,book_version=version,
                exchange_system_ms=ts,exchange_event_ms=None,source_clock_semantics="REST_SYSTEM_TIMESTAMP_NOT_ENGINE",
                fetch_call_clock_semantics="CALL_ENTRY_BEFORE_NATIVE_LIMITER_NOT_WIRE_SEND",
                native_received_ms=received,queued=q,fetch_call_started=s,decode_return=d,parse_complete=p,apply_complete=None,
                decoded_payload_sha256=sha(payload),wire_fields_sha256=sha(wire),wire_fields=wire,native_result_sha256=sha(n),
                units="PRICE_USDT_PER_BASE_UNIT__DISPLAYED_CONTRACTS__ORDER_COUNT",
                contract_size=None,contract_spec_sha256=None,contract_spec_known_clock=None,vol_unit=None)

class DepthCapture:
    def __init__(self,observer):
        self.observer=observer
        self.pending={};self.done={};self.unknown=set();self.lock=Lock()
        self.failed=False;self.sealed=False

    def stamp(self):
        try:
            return clock(self.observer.clock())
        except Exception:
            self.failed=True
            return None

    def note(self,symbol,url,payload,native,queued,started,decoded,parsed):
        try:
            obj=receipt(symbol,url,payload,native,queued,started,decoded,parsed)
        except Exception:
            obj=None
        with self.lock:
            if self.sealed or symbol in self.pending or symbol in self.done or symbol in self.unknown or len(self.pending)+len(self.done)+len(self.unknown)>=MAX_SYMBOLS:
                self.failed=True
                return
            if obj is None:
                self.unknown.add(symbol)
            else:
                self.pending[symbol]=obj

    def applied(self,symbol,native):
        now=self.stamp()
        with self.lock:
            obj=self.pending.pop(symbol,None)
            if obj is None:
                return
            try:
                if now is None or not ordered(obj["parse_complete"],now) or sha(native_part(native))!=obj["native_result_sha256"]:
                    raise ValueError("APPLY")
                obj["apply_complete"]=now
                self.done[symbol]=obj
            except Exception:
                self.unknown.add(symbol)

    def seal(self,feed,primary_state):
        with self.lock:
            if self.sealed or self.failed or self.pending or len(feed)!=1:
                return None
            self.sealed=True
            captured=dict(self.done)
        _,state,_,native_depth=feed[0]
        if (state.get("health",{}).get("run_id")!=str(self.observer.run) or
                primary_state.get("health",{}).get("run_id")!=str(self.observer.run) or
                state["updated_ts"]!=primary_state["updated_ts"]):
            return None
        finished=self.stamp()
        if finished is None:
            return None
        rows={};seen=set()
        for row in state["instruments"]:
            symbol=row["symbol"]
            if symbol in seen:
                return None
            seen.add(symbol)
            obj=captured.get(symbol)
            try:
                if obj is None or sha(native_part(native_depth[symbol]))!=obj["native_result_sha256"] or not ordered(obj["apply_complete"],finished):
                    raise ValueError("UNBOUND")
                spec=row.get("contract_spec")
                if type(spec) is dict:
                    try:
                        dec(spec["contractSize"]);dec(spec["volUnit"])
                        obj.update(contract_size=spec["contractSize"],vol_unit=spec["volUnit"],contract_spec_sha256=sha(spec))
                    except Exception:
                        pass
                rows[symbol]=obj
            except Exception:
                rows[symbol]={"status":"UNKNOWN","reason":"MISSING_OR_UNBOUND_NATIVE_DEPTH","exchange_event_ms":None}
        if set(captured)-seen or len(rows)>MAX_SYMBOLS:
            return None
        out={"version":"ALFA_PRIVATE_MEXC_DEPTH_RECEIPTS_V1","source_build":self.observer.build,"source_run":self.observer.run,"capture_finished":finished,"rows":rows}
        return out if len(encoded(out))<=MAX_BYTES else None

def enable(observer):
    # Called only from the separately approved private host adapter; default absent.
    if getattr(observer,"_alfa_depth_capture",None) is not None:
        raise ValueError("DUPLICATE_DEPTH_CAPTURE")
    observer._alfa_depth_capture=DepthCapture(observer)

def active():
    try:
        from alfa_market_receipt_provenance import current
        return getattr(current(),"_alfa_depth_capture",None)
    except Exception:
        return None

def seal(observer,feed,primary_state):
    try:
        cap=getattr(observer,"_alfa_depth_capture",None)
        return cap.seal(feed,primary_state) if cap is not None else None
    except Exception:
        return None

def verify_stage_depth(stage,expected_build,expected_run):
    """Strict nested readback check after independent immutable outer source seal.
    It validates source provenance, not exchange executable order fills.
    """
    try:
        ident=stage["ident"]
        if ident["build"]!=expected_build or ident["run"]!=expected_run:
            return None
        env=stage["market_provenance"]["depth_receipts_v1"]
        if (type(env) is not dict or len(encoded(env))>MAX_BYTES or
                env.get("version")!="ALFA_PRIVATE_MEXC_DEPTH_RECEIPTS_V1" or
                env.get("source_build")!=expected_build or type(env.get("source_run")) is not int or env["source_run"]!=expected_run):
            return None
        if env.get("status")=="UNKNOWN":
            if set(env)!={"version","status","reason","source_build","source_run"} or env["reason"]!="PRIVATE_DEPTH_UNBOUND":
                return None
            return {"status":"UNKNOWN","observed":0}
        if set(env)!={"version","source_build","source_run","capture_finished","rows"}:
            return None
        finish=clock(env["capture_finished"])
        state,_,native_depth=stage["frame"]
        instruments={row["symbol"]:row for row in state["instruments"]}
        if len(instruments)!=len(state["instruments"]) or set(instruments)!=set(env["rows"]) or len(instruments)>MAX_SYMBOLS:
            return None
        observed=0
        for symbol,row in env["rows"].items():
            if row.get("status")=="UNKNOWN":
                if set(row)!={"status","reason","exchange_event_ms"} or row["reason"]!="MISSING_OR_UNBOUND_NATIVE_DEPTH" or row["exchange_event_ms"] is not None:
                    return None
                continue
            if (row["status"]!="OBSERVED_DEPTH_SNAPSHOT" or row["symbol"]!=symbol or
                    row["exchange_event_ms"] is not None or
                    row["source_clock_semantics"]!="REST_SYSTEM_TIMESTAMP_NOT_ENGINE" or
                    row["fetch_call_clock_semantics"]!="CALL_ENTRY_BEFORE_NATIVE_LIMITER_NOT_WIRE_SEND" or
                    row["units"]!="PRICE_USDT_PER_BASE_UNIT__DISPLAYED_CONTRACTS__ORDER_COUNT"):
                return None
            exact_url(row["source_url"],symbol)
            q,s,d,p,a=map(clock,(row["queued"],row["fetch_call_started"],row["decode_return"],row["parse_complete"],row["apply_complete"]))
            if not ordered(q,s,d,p,a,finish):
                return None
            wire=row["wire_fields"]
            if set(wire)!={"timestamp","version","asks","bids"} or sha(wire)!=row["wire_fields_sha256"]:
                return None
            ts=integer(wire["timestamp"])
            if ts!=row["exchange_system_ms"] or not 10**12<=ts<10**13:
                return None
            version=integer(wire["version"]) if wire["version"] is not None else None
            if version!=row["book_version"] or (version is not None and not 0<version<=10**30):
                return None
            if not re.fullmatch(r"[a-f0-9]{64}",row["decoded_payload_sha256"]):
                return None
            asks,bids=levels(wire["asks"]),levels(wire["bids"])
            native=native_part(native_depth[symbol])
            from mexc_microstructure_v164 import parse_depth
            reparsed=parse_depth({"data":{"timestamp":wire["timestamp"],"asks":asks,"bids":bids}},row["native_received_ms"])
            if (sha(native_part(reparsed))!=sha(native) or sha(native)!=row["native_result_sha256"] or native["depth_ts"]!=ts or
                    native["depth_received_ts"]!=row["native_received_ms"] or native["depth_layout"]!=LAYOUT or
                    not 0<=row["native_received_ms"]-ts<=30_000 or row["native_received_ms"]>d[0] or
                    float(min(dec(x[0]) for x in asks))!=native["best_ask"] or
                    float(max(dec(x[0]) for x in bids))!=native["best_bid"] or native["best_bid"]>=native["best_ask"]):
                return None
            if row["contract_spec_known_clock"] is not None:
                return None
            if row["contract_spec_sha256"] is not None:
                spec=instruments[symbol]["contract_spec"]
                if sha(spec)!=row["contract_spec_sha256"] or row["contract_size"]!=spec["contractSize"] or row["vol_unit"]!=spec["volUnit"]:
                    return None
                dec(row["contract_size"]);dec(row["vol_unit"])
            elif row["contract_size"] is not None or row["vol_unit"] is not None:
                return None
            observed+=1
        return {"status":"VERIFIED_DISPLAYED_SOURCE_ONLY","observed":observed,"unknown":len(instruments)-observed,"execution":"UNKNOWN"}
    except Exception:
        return None

def snapshot_market_model(row,target_clock,side,q):
    """Conditional displayed-book sweep of an independently authenticated sealed row.
    The caller must verify source/build/run and intended funded quantity; never an order,
    fill, queue or BBO event proof. No primary caller.
    """
    unknown={"status":"UNKNOWN","execution":"UNKNOWN"}
    try:
        if type(row) is not dict or row.get("status")!="OBSERVED_DEPTH_SNAPSHOT":
            return unknown
        t=clock(target_clock)
        wire=row["wire_fields"]
        if sha(wire)!=row["wire_fields_sha256"] or integer(wire["timestamp"])!=row["exchange_system_ms"]:
            return unknown
        age=t[0]-row["exchange_system_ms"]
        if not 0<=age<=AGE_MS or not ordered(row["apply_complete"],t):
            return dict(unknown,reason="STALE_OR_UNAPPLIED",system_age_ms=age)
        if type(side) is not int or side not in (-1,1):
            return unknown
        amount=dec(q);unit=dec(row["vol_unit"]);size=dec(row["contract_size"])
        if amount%unit:
            return unknown
        raw=row["wire_fields"]["asks" if side==1 else "bids"]
        book=sorted(((dec(x[0]),dec(x[1])) for x in raw),reverse=side==-1)
        available=sum((n for _,n in book),Decimal(0))
        if available<amount:
            return dict(unknown,reason="INSUFFICIENT_DISPLAYED_CONTRACTS",system_age_ms=age)
        remaining=amount;cash=Decimal(0)
        for price,n in book:
            used=min(n,remaining);cash+=price*used;remaining-=used
            if not remaining:break
        vwap=cash/amount
        slip=(vwap-book[0][0])*side/book[0][0]*10000
        return {"status":"MODELED_DISPLAYED_SNAPSHOT_ONLY","execution":"UNKNOWN","exchange_event_ms":None,
                "system_age_ms":age,"available_contracts":str(available),"intended_contracts":str(amount),
                "conditional_vwap":str(vwap),"conditional_slippage_bps":str(slip),"conditional_notional_usdt":str(cash*size)}
    except Exception:
        return unknown
