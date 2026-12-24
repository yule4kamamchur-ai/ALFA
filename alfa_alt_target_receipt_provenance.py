"""Private-only ALT observation adjunct for native market receipts.
No I/O, new market calls, candidate mutation, sizing, ranking, gate or order.
All optional evidence fails closed independently of the primary scan.
"""
import math
import alfa_market_receipt_provenance as market
import alfa_candidate_receipts_v2 as candidate_v2

VERSION="ALFA_PRIVATE_ALT_TARGET_RECEIPTS_V1"
STEPS={v:k for k,v in market.STEPS.items()}
ALT=("ALTERNATIVE_BASE","ALTERNATIVE_EXT")
REASON="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN"
KEYS=("symbol","signal_event_key","signal_id","side","order_type","entry","stop","tp","target_kind")
MAX_ROWS=10000
MAX_OBJECTS=30000
MAX_BYTES=1024*1024

def _clock(v):return market._clock(v)
def _stamp(obs):return _clock(obs.clock())
def _ordered(a,b):return market._ordered(a,b)
def _key(c):return market.sha([c.get(k) for k in KEYS])
def _ctx(obs):
    state=getattr(obs,"_alfa_alt_receipts",None)
    if state is None:
        state=dict(raw={},raw_levels={},zones={},merged={},origins={},targets={},keys={},failed=False)
        obs._alfa_alt_receipts=state
    return state
def _bounded(st):
    if sum(len(st[k]) for k in ("raw","raw_levels","zones","merged","origins","targets","keys"))>=MAX_OBJECTS:raise ValueError("ALT_OBJECT_CAP")
def _guard(fn):
    def call(*args):
        obs=market.current()
        if obs is None:return None
        state=None
        try:
            state=_ctx(obs)
            if state["failed"]:return None
            _bounded(state);return fn(obs,state,*args)
        except Exception:
            if state is not None:state["failed"]=True
            return None
    return call

def _source(obs,symbol,step,bars,kind,level,confirmed,side=None,zone=None):
    """Exact observed source inputs only. Never infer known from bar.close."""
    known=_stamp(obs)
    if type(confirmed) is not int or confirmed<=0 or confirmed>known[0] or step not in STEPS or not bars:
        return None
    ids=[obs._match(symbol,STEPS[step],b) for b in bars]
    if None in ids:return None
    ids=list(dict.fromkeys(ids))
    if len({obs.records[r]["open_ms"] for r in ids})!=len(ids):return None
    clocks=[_clock(obs.records[r]["known"]) for r in ids]
    if any(not _ordered(k,known) for k in clocks):return None
    inputs_known=max(clocks,key=lambda x:x[1])
    if any(not _ordered(k,inputs_known) for k in clocks):return None
    # Actual decode-return clocks from all native leaf batches, not theoretical close or aggregation time.
    leaves=set();pending=list(ids);seen=set()
    while pending:
        rid=pending.pop()
        if rid in seen:continue
        seen.add(rid);rec=obs.records[rid]
        if rec["batch_id"]:leaves.add(rec["batch_id"])
        elif rec["child_ids"]:pending.extend(rec["child_ids"])
        else:return None
    if not leaves:return None
    receives=[_clock(obs.batches[k]["receive"]) for k in leaves]
    decode=max(receives,key=lambda x:x[1])
    if any(not _ordered(k,decode) for k in receives) or not _ordered(decode,inputs_known):return None
    x=dict(source_kind=kind,symbol=symbol,step=step,native_level=level,confirmed_ms=confirmed,
           input_decode_receipt_clock=decode,input_known_clock=inputs_known,observed_clock=known,input_receipt_ids=ids,side=side,zone=zone)
    return dict(source_id=market.sha(x),**x)

@_guard
def zone(obs,st,symbol,z,bars):
    if not symbol:return
    # Exact source zone object created by native structure_map.add, not a later nearest-level match.
    side=z["side"];level=z["low"] if side==-1 else z["high"]
    proof=_source(obs,symbol,z["step"],bars,"OPPOSING_ZONE",level,z["known"],side,dict(z))
    st["zones"][id(z)]=(z,proof)

@_guard
def pivot(obs,st,c,raw,step,level,confirmed,bars):
    proof=_source(obs,c["symbol"],step,bars,"CONFIRMED_SWING",level,confirmed)
    st["raw_levels"][id(raw)]=(raw,proof)

@_guard
def zone_level(obs,st,c,raw,z):
    item=st["zones"].get(id(z))
    proof=item[1] if item and item[0] is z and item[1] and item[1]["symbol"]==c["symbol"] else None
    st["raw_levels"][id(raw)]=(raw,proof)

@_guard
def representative(obs,st,merged,raw):
    # Native merge keeps the first distance; later touches/strength do not replace its source.
    item=st["raw_levels"].get(id(raw))
    st["merged"][id(merged)]=(merged,item[1] if item and item[0] is raw else None)

@_guard
def target_level(obs,st,c,merged):
    item=st["merged"].get(id(merged))
    proof=item[1] if item and item[0] is merged else None
    key=_key(c)
    # Ambiguous source geometry is UNKNOWN, never select the convenient provenance.
    if key in st["origins"]:
        if st["origins"][key]!=proof:st["origins"][key]=None
    else:st["origins"][key]=proof

@_guard
def raw_signal(obs,st,raw_id,c,symbol):
    if type(raw_id) is not int or raw_id<=0:return
    stamp=_stamp(obs);t=c.get("signal_known_ts")
    st["raw"][(symbol,raw_id)]=dict(event_id=c.get("signal_event_key"),signal_known_ts=t,
        actual_raw_observed=stamp if type(t) is int and 0<t<=stamp[0] else None)

@_guard
def target(obs,st,audit,c):
    if c.get("primary_target_origin") not in ALT:return
    if len(st["targets"])>=MAX_ROWS:raise ValueError("ALT_TARGET_CAP")
    if not audit.targets or audit.targets[-1][1] is not c:return
    symbol=c["symbol"];tid=f"{audit.now}:{symbol}:target:{len(audit.targets)}"
    source_target=obs.targets.get(tid) or {}
    known=source_target.get("target_known");raw_id=audit.targets[-1][0]
    raw=st["raw"].get((symbol,raw_id))
    if not raw or raw["event_id"]!=c.get("signal_event_key") or raw["signal_known_ts"]!=c.get("signal_known_ts"):raw=None
    cv_scope=candidate_v2._CTX.get();cv=candidate_v2._row(cv_scope,c) if cv_scope is not None else None
    variant=cv.get("variant_id") if cv else None
    if not cv or cv.get("event_id")!=c.get("signal_event_key") or cv.get("frozen")!=c.get("primary_target_frozen"):variant=None
    row=dict(target_id=tid,variant_id=variant,event_id=c.get("signal_event_key"),signal_id=c.get("signal_id"),
             origin=c.get("primary_target_origin"),target_kind=c.get("target_kind"),
             frozen=list(c.get("primary_target_frozen") or []),target_assembly=known,
             raw_signal=raw,target_source=st["origins"].get(_key(c)),native_rounded_tp=c.get("tp"),
             features=None,rejection=None)
    key=_key(c)
    if key in st["keys"]:st["keys"][key]=None
    else:st["keys"][key]=tid
    st["targets"][tid]=row

@_guard
def features(obs,st,c,rows,atr,result):
    tid=st["keys"].get(_key(c))
    if not tid:return
    known=_stamp(obs)
    ids=[obs._match(c["symbol"],"Min5",b) for b in rows[-15:]]
    proof=(len(ids)==15 and None not in ids and len(set(ids))==15 and
           all(_ordered(_clock(obs.records[r]["known"]),known) for r in ids))
    st["targets"][tid]["features"]=dict(atr=atr,values=dict(result),computed=known,input_receipt_ids=ids,
        status="OBSERVED" if proof else "UNKNOWN")

@_guard
def rejection(obs,st,c):
    if c.get("alpha_execution_reason")!=REASON:return
    tid=st["keys"].get(_key(c))
    if tid:st["targets"][tid]["rejection"]=dict(reason=REASON,actual_observed=_stamp(obs))

def seal(obs,bar_receipts):
    """Separate optional sibling in private market_provenance; no V2 schema mutation."""
    try:
        st=getattr(obs,"_alfa_alt_receipts",None)
        if not st or st["failed"] or type(bar_receipts) is not dict:return None
        records=bar_receipts["records"];final=bar_receipts["capture_finished"];out={}
        for tid,original in st["targets"].items():
            row=dict(original);source=row["target_source"];f=row["features"];raw=row["raw_signal"];r=row["rejection"];t=row["target_assembly"]
            if not source or not all(x in records for x in source["input_receipt_ids"]):row["target_source"]=None
            if not f or f["status"]!="OBSERVED" or not all(x in records for x in f["input_receipt_ids"]):row["features"]=None
            # Source observation, actual raw receipt, assembly, feature computation, rejection each separate.
            clocks=[row["target_source"]["observed_clock"] if row["target_source"] else None,t,
                    raw["actual_raw_observed"] if raw else None,row["features"]["computed"] if row["features"] else None,
                    r["actual_observed"] if r else None]
            ok=bool(row["variant_id"]) and len(row["frozen"])==8 and all(x is not None and _ordered(_clock(x),_clock(final)) for x in clocks)
            if ok:
                source_clock,assembly,raw_clock,feature_clock,reject_clock=clocks
                ok=(_ordered(source_clock,assembly) and _ordered(raw_clock,assembly) and
                    _ordered(assembly,feature_clock) and _ordered(feature_clock,reject_clock))
            row["status"]="OBSERVED_SOURCE_FIELDS_ONLY" if ok else "UNKNOWN"
            out[tid]=dict(source_receipt_sha256=market.sha(row),**row)
        obj=dict(version=VERSION,status="OBSERVED" if out else "NO_ALT_TARGETS",source_run=obs.run,source_build=obs.build,targets=out)
        return obj if len(market.encoded(obj))<=MAX_BYTES else None
    except Exception:return None
