"""Allowlisted PRIVATE projection. No IO/network, no strategy re-execution."""
from dataclasses import dataclass,field
import hashlib,json,math,re
from packet import canonical,digest

SYMBOLS=("SOL_USDT","LINK_USDT","LTC_USDT","APT_USDT","ORDI_USDT","SUI_USDT","NEAR_USDT")
PROFILE="V168_PROFIT_5_7"
TF={"M1":(60000,120),"M5":(300000,100),"M15":(900000,100),"H1":(3600000,100),"H4":(14400000,50)}
TOKEN=re.compile(r"[a-zA-Z0-9_:.|+-]{1,120}\Z")
COST=("gross_r","cost_r_estimate","funding_r","net_r","net_usd")
STATE_DIR=b"state"
STATE_LEAF=b"multi_scanner_state.json"
OID=re.compile(r"[0-9a-f]{40}\Z")
FLOW_MAX_AGE_MS=30_000  # Same maximum age as V164 native REST snapshot admission.
FLOW_MAX_TRADES=100  # The documented cap requested by the native collector.
class Rejected(Exception):pass

@dataclass(frozen=True)
class ParentObjects:
    # Raw Git object payloads (without their object headers), not caller clocks.
    commit:bytes=field(repr=False)
    tree:bytes=field(repr=False)
    state_tree:bytes=field(repr=False)
    state:bytes=field(repr=False)

@dataclass(frozen=True)
class Evidence:
    mode:str
    verified_parent:str
    previous_generation_ms:int  # Optional caller value cannot override bound parent clock.
    local_state_bytes:bytes=field(repr=False)
    events_bytes:bytes=field(repr=False)
    paper_memory_bytes:bytes=field(repr=False)
    parent_objects:ParentObjects|None=field(default=None,repr=False)

def bounded_bytes(data,limit):
    return type(data) is bytes and 0<len(data)<=limit

def git_oid(kind,data):
    # Functional Git object-ID verification; the expected parent is external
    # to the evidence package (exact first parent from verified source).
    return hashlib.sha1(kind+b" "+str(len(data)).encode("ascii")+b"\0"+data,usedforsecurity=False).hexdigest()

def tree_leaf(tree,expected_name,expected_mode):
    i=0;matched=None;seen=set()
    while i<len(tree):
        n=tree.find(b"\0",i);end=n+21
        if n<i or end>len(tree):raise Rejected("PARENT_EVENT_WINDOW_UNVERIFIED")
        mode,sep,name=tree[i:n].partition(b" ")
        if not sep or not name or b"/" in name or name in seen:
            raise Rejected("PARENT_EVENT_WINDOW_UNVERIFIED")
        seen.add(name)
        if name==expected_name:
            if mode!=expected_mode:raise Rejected("PARENT_EVENT_WINDOW_UNVERIFIED")
            matched=tree[n+1:end].hex()
        i=end
    if matched is None:raise Rejected("PARENT_EVENT_WINDOW_UNVERIFIED")
    return matched

def parent_generation(s,e):
    fs=e.parent_objects
    def reject():
        raise Rejected("PARENT_EVENT_WINDOW_UNVERIFIED")
    if (type(fs) is not ParentObjects or not bounded_bytes(fs.commit,128*1024) or
        not bounded_bytes(fs.tree,512*1024) or not bounded_bytes(fs.state_tree,512*1024) or
        not bounded_bytes(fs.state,4*1024*1024) or type(s.parent) is not str or
        not OID.fullmatch(s.parent) or git_oid(b"commit",fs.commit)!=s.parent):
        reject()
    header=fs.commit.partition(b"\n\n")
    mt=re.fullmatch(rb"tree ([0-9a-f]{40})",header[0].split(b"\n",1)[0])
    if not header[1] or not mt or git_oid(b"tree",fs.tree).encode("ascii")!=mt[1]:
        reject()
    if git_oid(b"tree",fs.state_tree)!=tree_leaf(fs.tree,STATE_DIR,b"40000"):
        reject()
    if git_oid(b"blob",fs.state)!=tree_leaf(fs.state_tree,STATE_LEAF,b"100644"):
        reject()
    old=mapping(json.loads(fs.state))
    start=timestamp(old.get("updated_ts"))
    prior=mapping(old.get("main_summary")).get("asof_ts")
    if (start is None or timestamp(prior)!=start or start>=s.generation_ms or
        timestamp(e.previous_generation_ms)!=start or
        mapping(old.get("alfa_runtime")).get("instance")!=s.instance):
        reject()
    return start

def number(x):
    # Range-check ints without any conversion, including hundreds of digits.
    if type(x) is int:return x if -10**12<=x<=10**12 else None
    return x if type(x) is float and math.isfinite(x) and abs(x)<=1e12 else None
def timestamp(x):
    return x if type(x) is int and 10**12<=x<10**13 else None
def label(x):
    return x if type(x) is str and TOKEN.fullmatch(x) else None
def mapping(x):return x if type(x) is dict else {}
def scalar(x):
    return label(x) if type(x) is str else (x if type(x) is bool else number(x))
def chosen(d,fields):return {k:scalar(mapping(d).get(k)) for k in fields}

def market_flow(s,row):
    raw=mapping(row)
    clean={k:None for k in ("depth_ts","depth_received_ts","trade_ts","trade_received_ts","trade_count",
                            "depth_qty_imbalance","trade_imbalance")}
    def fresh(value):
        t=timestamp(value)
        return t if t is not None and 0<=s.generation_ms-t<=FLOW_MAX_AGE_MS else None
    def imbalance(key):
        z=number(raw.get(key))
        return z if z is not None and -1<=z<=1 else None
    ev=fresh(raw.get("depth_ts"));rec=fresh(raw.get("depth_received_ts"))
    if ev is not None and rec is not None and ev<=rec:
        clean.update(depth_ts=ev,depth_received_ts=rec,depth_qty_imbalance=imbalance("depth_qty_imbalance"))
    ev=fresh(raw.get("trade_ts"));rec=fresh(raw.get("trade_received_ts"));count=raw.get("trade_count")
    if rec is not None and type(count) is int and 0<=count<=FLOW_MAX_TRADES:
        if count==0 and raw.get("trade_ts") is None:
            clean.update(trade_received_ts=rec,trade_count=0)
        elif count>0 and ev is not None and ev<=rec:
            clean.update(trade_ts=ev,trade_received_ts=rec,trade_count=count,trade_imbalance=imbalance("trade_imbalance"))
    depth="OBSERVED" if clean["depth_qty_imbalance"] is not None else (
        "PARTIAL" if clean["depth_ts"] is not None else "UNKNOWN")
    trades=("OBSERVED_EMPTY" if clean["trade_count"]==0 else "OBSERVED" if clean["trade_imbalance"] is not None
            else "PARTIAL" if clean["trade_count"] is not None else "UNKNOWN")
    return clean,{"depth":depth,"trades":trades}

def market_rows(s,market):
    out={}
    for sym in SYMBOLS:
        src=mapping(mapping(market).get(sym))
        if not src:
            out[sym]={"status":"NOT_EVALUATED_OR_MISSING","executable_size":None,
                      "executable_size_status":"UNKNOWN_NOT_OBSERVED"}
            continue
        quote=chosen(src.get("quote"),("quote_ts","price","bid","ask","quote_valid","analysis_fresh","trend_tick_valid","tick"))
        qtime=timestamp(mapping(src.get("quote")).get("quote_ts"))
        if qtime is not None and qtime>s.generation_ms:qtime=None
        quote["quote_ts"]=qtime
        fresh=bool(src.get("quote_fresh") is True and quote.get("quote_valid") is True and
            qtime is not None and 0<=s.generation_ms-qtime<=60000 and
            number(quote.get("bid")) is not None and number(quote.get("ask")) is not None and 0<quote["bid"]<=quote["ask"])
        if not fresh:
            quote["bid"]=quote["ask"]=None
        qstatus="OBSERVED_AT_CAPTURE" if fresh else "UNKNOWN_OR_STALE"
        bars={}
        for name,(step,cap) in TF.items():
            rows=mapping(src.get("closed_bars")).get(name)
            if type(rows) is not list:
                bars[name]={"status":"MISSING","rows":[]};continue
            valid=[];seen=set()
            for row in rows[-cap:]:
                q=chosen(row,("ts","open","high","low","close","volume"))
                start=timestamp(mapping(row).get("ts"))
                q["ts"]=start
                a,b,c,d=(number(q[k]) for k in ("open","high","low","close"))
                if (start is None or start in seen or start+step>s.generation_ms or
                    any(x is None for x in (a,b,c,d)) or not 0<c<=min(a,d)<=max(a,d)<=b):continue
                seen.add(start)
                if type(q["volume"]) not in (int,float) or q["volume"]<0:q["volume"]=None
                valid.append(q)
            dropped=len(rows)-len(valid)
            bars[name]={"status":"OBSERVED" if valid and dropped==0 else ("PARTIAL" if valid else "UNKNOWN"),
                        "rows":valid,"missing_volume_count":sum(v["volume"] is None for v in valid),"unusable_input_count":dropped}
        flow,flow_status=market_flow(s,src.get("flow"))
        out[sym]={"status":"OBSERVED_CAPTURE","venue":"MEXC_PUBLIC_DATA","quote_status":qstatus,"quote":quote,
                  "spread":quote["ask"]-quote["bid"] if fresh else None,"quote_clock":"TICKER_CLOCK_UNRESOLVED",
                  "closed_bars":bars,"flow":flow,"flow_status":flow_status,"flow_missing":[k for k,v in flow.items() if v is None],
                  "executable_size":None,"executable_size_status":"UNKNOWN_NOT_OBSERVED"}
    return out

def decision_status(reason):
    if reason is None:return "UNKNOWN"
    if reason=="UNRESOLVED":return "NOT_EVALUATED_OR_UNKNOWN"
    if reason=="UNKNOWN" or reason.startswith(("UNKNOWN_","UNRESOLVED_")):return "UNKNOWN"
    if reason=="NOT_EVALUATED" or reason.startswith("NOT_EVALUATED_"):return "NOT_EVALUATED"
    return "OBSERVED"

def decisions(trace):
    d={}
    missing=0
    for label_,keys in (("raw_candidates",("result",)),("targets",("outcome",))):
        xs=trace.get(label_)
        d[label_]=[];seen=set()
        if type(xs) is not list:missing+=1;continue
        for x in xs:
            a=mapping(x)
            row={"id":label(a.get("id")),"raw_id":label(a.get("raw_id")),"symbol":label(a.get("symbol")),
                 "route":label(a.get("route")),"signal_known_ts":None,keys[0]:label(a.get(keys[0]))}
            if not row["id"] or row["id"] in seen or row["symbol"] not in SYMBOLS:
                missing+=1;continue
            seen.add(row["id"])
            row["decision_status"]=decision_status(row[keys[0]])
            row["geometry"]=chosen(a.get("geometry"),("signal_id","signal_event_key","side","order_type","entry","stop","tp","risk","rr"))
            if label_=="targets":
                row["expected_cost_inputs"]=chosen(a.get("costs"),("fee_rate","slippage_rate","entry_fee_rate",
                    "exit_fee_rate","entry_slip_rate","exit_slip_rate","spread_cost_rate"))
                row["planned_sizing"]=chosen(a.get("sizing"),("contracts","contract_size","position_usdt",
                    "portfolio_reserved_risk_usd","v168_net_tp_usd"))
            d[label_].append(row)
    d["route_coverage"]={sym:{label(k):label(v) for k,v in mapping(routes).items() if label(k)}
                         for sym,routes in mapping(trace.get("route_results")).items() if sym in SYMBOLS}
    d["unusable_or_missing_rows"]=missing
    d["scope"]="OBSERVED_NATIVE_MUX_AND_TARGETS_NOT_FULL_REJECT_DENOMINATOR"
    return d

def key(x, *, through, closed_required=False):
    trade=label(x.get("trade_id") or x.get("signal_id"))
    sym=label(x.get("symbol"));o=timestamp(x.get("opened_ts"));raw_c=x.get("closed_ts");c=timestamp(raw_c)
    if (sym not in SYMBOLS or trade is None or o is None or o>through or
        (raw_c is not None and (c is None or c<o or c>through)) or (closed_required and c is None)):
        return None
    return (sym,trade,o,c)

def executions(s,e):
    base={"status":"UNKNOWN_NO_VERIFIED_EVENT_WINDOW","source":"IMMUTABLE_PAPER_EVENTS_AND_PRIMARY_MEMORY",
          "real_exchange_fill_status":"NOT_APPLICABLE_PAPER","venue_receipt":None,
          "pending_terminal_coverage":"NOT_OBSERVED_IN_EVENT_INDEX","cycle":None,"scan_started_ms":None,"rows":[]}
    if e is None:return base
    if (type(e) is not Evidence or e.mode!="DETACHED_BOUND_EVENT_FIXTURE" or e.verified_parent!=s.parent or
        any(not bounded_bytes(b,limit) for b,limit in
            ((e.local_state_bytes,4*1024*1024),(e.events_bytes,4*1024*1024),(e.paper_memory_bytes,24*1024*1024))) or
        digest(e.local_state_bytes)!=s.state_sha256 or digest(e.events_bytes)!=s.events_sha256 or
        digest(e.paper_memory_bytes)!=s.memory_sha256):
        raise Rejected("EVENT_EVIDENCE_UNVERIFIED")
    start=parent_generation(s,e)
    state=json.loads(e.local_state_bytes);summary=mapping(state.get("main_summary"))
    event=json.loads(e.events_bytes);mem=json.loads(e.paper_memory_bytes)
    if (not all(type(t) is int and t==s.generation_ms for t in
           (state.get("updated_ts"),summary.get("asof_ts"),event.get("updated_ts"),mem.get("last_run_ts")))): 
        raise Rejected("EVENT_GENERATION_UNVERIFIED")
    root=mapping(mapping(mapping(mem.get("parallel_v164")).get("books")).get(PROFILE))
    if root and (type(root.get("last_run_ts")) is not int or root["last_run_ts"]!=s.generation_ms):
        raise Rejected("PRIMARY_HISTORY_GENERATION_UNVERIFIED")
    lookup={}
    slots=root.get("_v167_slots",[])
    for slot in slots if type(slots) is list else []:
        if type(slot) is not str or not re.fullmatch(r"v168_[a-z0-9]+_usdt",slot):continue
        history=root.get(slot+"_history",[])
        if type(history) is not list:continue
        for h in history:
            item=mapping(h); k=key(item,through=s.generation_ms,closed_required=True)
            if k is not None:lookup.setdefault(k,[]).append(item)
    obs=base["rows"];seen=set()
    bad=0
    for bucket in ("active","closed"):
        seq=event.get(bucket)
        if type(seq) is not list:bad+=1;continue
        for item in seq:
            i=mapping(item);k=key(i,through=s.generation_ms,closed_required=bucket=="closed")
            if k is None or (bucket=="active" and k[3] is not None):bad+=1;continue
            for cls,t in (("PAPER_MODELED_OPEN",k[2]),("PAPER_MODELED_CLOSE",k[3])):
                if t is None or not start<t<=s.generation_ms or (cls,k[0],k[1],t) in seen:continue
                seen.add((cls,k[0],k[1],t))
                h=lookup.get(k,[])
                close=cls=="PAPER_MODELED_CLOSE"
                exact=close and len(h)==1 and number(i.get("net_usd")) is not None and number(h[0].get("net_usd"))==number(i.get("net_usd"))
                known={c:number(h[0].get(c)) if exact else None for c in COST}
                status=label(h[0].get("cost_status")) if exact else None
                if status!="FUNDING_SETTLED_RATE_MARK_PROXY":
                    # Native unsettled or unavailable funding can store a zero
                    # placeholder and an estimated net. Neither is full evidence.
                    for field in ("funding_r","net_r","net_usd"):known[field]=None
                flag="OBSERVED_PAPER_COST_ESTIMATE" if status=="FUNDING_SETTLED_RATE_MARK_PROXY" and all(x is not None for x in known.values()) else (
                    "PARTIAL_PAPER_COST_ESTIMATE" if any(x is not None for x in known.values()) else "UNKNOWN_NO_MATCHED_LEDGER_COST")
                obs.append({"id":f"{s.instance}:{k[0]}:{k[1]}:{cls}:{t}","symbol":k[0],"trade_id":k[1],
                    "kind":cls,"at_ms":t,"mode":"PAPER_MODEL_NOT_EXCHANGE",
                    "reason":label(i.get("reason")) if close else None,
                    "quality":label(h[0].get("quality")) if exact else None,
                    "venue_receipt":None,
                    "execution_price":number(h[0].get("exit")) if exact and close else None,
                    "price_status":"OBSERVED_PAPER_MODEL" if exact and number(h[0].get("exit")) is not None else "UNKNOWN_NOT_IN_EVENT_INDEX",
                    "cost_status":flag,"native_cost_status":status,"cost":known})
    cycle=summary.get("cycles")
    started=timestamp(state.get("scan_started_ts"))
    base.update(status="SCOPED_OBSERVED_EVENTS_NOT_COMPLETE_HISTORY",previous_generation_ms=start,unusable_event_rows=bad,
                cycle=cycle if type(cycle) is int and 0<cycle<2**31 else None,
                scan_started_ms=started if started is not None and started<=s.generation_ms else None)
    obs.sort(key=lambda x:(x["at_ms"],x["id"]))
    return base

def project(s,d,e=None):
    t=mapping(d["trace"])
    return canonical({"schema":1,"scope":"ALFA_PRIVATE_ALLOWLISTED_OBSERVATION_FIXTURE",
        "source":d["source"],"source_tree":s.tree,"runtime_parent":s.parent,"same_runner_capture_sha256":s.sealed_packet_sha256,
        "market":market_rows(s,t.get("market")),"decisions":decisions(t),
        "paper_events":executions(s,e)})
