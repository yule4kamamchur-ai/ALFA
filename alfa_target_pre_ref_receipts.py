"""OFF private source witness for the three reviewed current target routes.
No target generation, reference/funded sizing, market fetch, risk/SL/TP/BE
changes, admission, order, execution or settlement; one native runner only.
"""
import os,re
import alfa_market_receipt_provenance as market
import alfa_alt_target_receipt_provenance as alt
import alfa_candidate_receipts_v2 as v2
import alfa_dna_pre_cap_receipts as dna
import alfa_funded_pre_cap_receipt as funded

VERSION="ALFA_PRIVATE_TARGET_PRE_REF_V1"
ROUTES=("SMC_ACCUMULATION","ST_M15_CONTROL","SMC_ORDER_BLOCK")
ORIGINS=("NATIVE_BASE","NATIVE_DETECTOR","ALTERNATIVE_BASE","ALTERNATIVE_EXT")
MAX_ROWS=256
MAX_BYTES=2*1024*1024
FROZEN=("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")
ANCHOR_FIELDS=("trigger_tf","trigger_ts","signal_known_ts","entry_anchor","entry_anchor_ts",
               "m1_trigger_ts","m5_trigger_ts","structural_stop","structural_stop_ts","reference","structural_anchor",
               "v171_entry","v1686_zone","v1684_entry_optimizer")
def need(ok): 
    if not ok:raise ValueError("TARGET_PRE_REF_UNKNOWN")
def _scope(obs):
    s=getattr(obs,"_alfa_target_pre_ref",None)
    if s is None:
        s=dict(calls=dict.fromkeys(ROUTES,0),rows={},values={},books={},costs={},caps={},envs={},origins={},pending={},failed=False,bytes_used=4096)
        obs._alfa_target_pre_ref=s
    return s
def _fail(s):
    for k in ("rows","values","books","costs","caps","envs","origins","pending"):s[k].clear()
    s["failed"]=True
def _charge(s,k,v,reserve=0):
    # Conservative linear accounting for each new content-addressed entry.
    # Never repeatedly serialize the full bag in a hot native candidate loop.
    s["bytes_used"]+=len(market.encoded(k))+len(market.encoded(v))+32+reserve
    need(s["bytes_used"]<=MAX_BYTES)
def _share(s,name,value):
    # Reuse source values without recalculation or duplicate book snapshots.
    v=dna._clone(value,MAX_BYTES);d=market.sha(v);bag=s[name]
    if d in bag:need(market.encoded(bag[d])==market.encoded(v))
    else:
        _charge(s,d,v);bag[d]=v
    return d
def _before(obs,audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now):
    s=_scope(obs);route=c["v167_route"];s["calls"][route]+=1
    if s["failed"]:return None
    need(len(s["rows"])<MAX_ROWS and type(raw_id) is int and raw_id>0
         and type(audit.raw) is list and raw_id<=len(audit.raw) and audit.private is not None
         and type(audit.now) is int and audit.now==now and type(audit.targets) is list)
    sym=c.get("symbol");side=c.get("side");event=c.get("signal_event_key")
    need(type(sym) is str and re.fullmatch("[A-Z0-9]+_USDT",sym) and type(side) is int and side in (-1,1)
         and type(event) is str and re.fullmatch(re.escape(sym)+":"+str(side)+r":EVENT:[0-9]+",event)
         and c.get("status")=="READY" and c.get("order_type") in ("MARKET","LIMIT")
         and c.get("primary_target_origin") in ORIGINS and type(c.get("target_kind")) is str
         and type(c.get("signal_id")) is str and c["signal_id"])
    frozen=c.get("primary_target_frozen")
    need(type(frozen) is list and market.encoded(frozen)==market.encoded([c.get(k) for k in FROZEN]))
    identity={k:c.get(k) for k in v2.ID}
    need(all(x is not None for x in identity.values()))
    raw_key=f"{now}:{sym}:raw:{raw_id}"
    a=audit.raw[raw_id-1]
    need(a.get("id")==raw_key and a.get("symbol")==sym and a.get("route")==route)
    ordinal=len(audit.targets)+1;target_key=f"{now}:{sym}:target:{ordinal}"
    need(target_key not in s["rows"] and type(raw) is dict)
    clock=market._clock(obs.clock())
    need(type(now) is int and 10**12<=now<=clock[0] and market._ordered(obs.capture_started,clock))
    # Exact canonical pre-reference candidate with value/frame references, not
    # a duplicate full chart or a candidate reconstructed after rejection.
    frame=dna._frame(frame_rows,sym);parts=dna._candidate_parts(c,frame)
    inline=parts.pop("prepared_inline")
    value_refs={k:_share(s,"values",value) for k,value in inline.items()}
    dna._plain(raw);need(len(market.encoded(raw))<=dna.MAX_CANDIDATE_BYTES)
    raw_source=(getattr(obs,"_alfa_alt_receipts",None) or {}).get("raw",{}).get((sym,raw_id))
    if type(raw_source) is not dict or not raw_source.get("actual_raw_observed"):
        raw_source=None
    else:
        raw_source=dna._clone(raw_source,32768)
        if (raw_source.get("event_id")!=event or raw_source.get("signal_known_ts")!=c.get("signal_known_ts")
            or not market._ordered(obs.capture_started,market._clock(raw_source["actual_raw_observed"]))
            or not market._ordered(market._clock(raw_source["actual_raw_observed"]),clock)):raw_source=None
    # Reuse the original passive native ALT target-source witness when
    # available (also applicable to its actual native BASE representative).
    origin=(getattr(obs,"_alfa_alt_receipts",None) or {}).get("origins",{}).get(alt._key(c))
    origin_id=None
    if type(origin) is dict and origin.get("symbol")==sym and market.sha({k:v for k,v in origin.items() if k!="source_id"})==origin.get("source_id") and market._ordered(market._clock(origin["observed_clock"]),clock):
        origin_id=_share(s,"origins",origin)
    # Exact economic read-set; never call size/budget/slots here. Preserve a
    # missing field explicitly instead of failing the primary or inventing a
    # replacement trial book as actual funds.
    direct=candidate_book is book and replaceable is None
    book_id=cost_id=cap_id=env_id=None;missing=[]
    try:book_id=_share(s,"books",funded.project_native_book(book,now))
    except Exception:missing.append("EXACT_NATIVE_BOOK_UNKNOWN")
    try:
        q,m=funded._cost_quote(c,now);missing.extend(m)
        cost_id=_share(s,"costs",q)
    except Exception:missing.append("NATIVE_COST_QUOTE_UNKNOWN")
    try:
        cp=funded._cap(cap)
        if cp is None or not all(funded._num(cp[k]) for k in funded.CAP_FIELDS):missing.append("NATIVE_CAP_UNKNOWN")
        cap_id=_share(s,"caps",cp)
    except Exception:missing.append("NATIVE_CAP_UNKNOWN")
    try:
        prefix=sym.replace("_USDT","")
        env_id=_share(s,"envs",{"native_env":{k:os.getenv(k) for k in funded.ENV_KEYS},
             "fee_env":{k:os.getenv(k) for n in funded.FEE_NAMES for k in ("MEXC_"+n,"MEXC_"+prefix+"_"+n)},
             "ttl_env":{k:os.getenv(k) for k in dna.TTL_ENV}})
    except Exception:missing.append("NATIVE_ENV_UNKNOWN")
    if not direct:missing.append("REPLACEMENT_TRIAL_NOT_ACTUAL_FUNDS")
    if not raw_source:missing.append("RAW_SIGNAL_RECEIPT_UNKNOWN")
    row=dict(raw_id=raw_key,raw_index=raw_id,predicted_ordinal=ordinal,predicted_target_id=target_key,
        route=route,symbol=sym,side=side,event_id=event,signal_id=c["signal_id"],signal_known_ts=c.get("signal_known_ts"),
        native_asof=now,pre_reference_clock=clock,clock_semantics="NATIVE_PRE_REFERENCE_TARGET_OBSERVATION_NOT_DECISION",
        native_identity=dna._clone(identity,32768),frozen=list(frozen),origin=c["primary_target_origin"],target_kind=c["target_kind"],
        raw_sha256=market.sha(raw),raw_event_id=raw.get("signal_event_key"),raw_signal_id=raw.get("signal_id"),
        raw_source_receipt=raw_source,
        raw_anchor_fields=dna._clone({k:raw[k] for k in ANCHOR_FIELDS if k in raw},65536),
        native_anchor_fields=dna._clone({k:c[k] for k in ANCHOR_FIELDS if k in c},65536),
        detector_trigger_receipt_ids=None,entry_anchor_receipt_ids=None,recognition_clock=None,
        detector_trigger_status="UNKNOWN_NO_NATIVE_TRIGGER_RECEIPT",
        target_source_id=origin_id,prepared_inline_refs=value_refs,**parts,
        book_scope="DIRECT_PRE_REF_SOURCE" if direct else "REPLACEMENT_TRIAL_UNSUPPORTED",
        actual_book_sha256=book_id,candidate_book_sha256=book_id if direct else None,
        native_cap_sha256=cap_id,cost_quote_sha256=cost_id,native_env_sha256=env_id,
        book_cost_missing=missing,actual_target_id=None,actual_variant_id=None,actual_target_clock=None,
        actual_binding_status="NOT_BOUND",actual_final_quantity=None,economic_result=None,admission=None,execution=None,pnl=None)
    # Keep source identity object only in memory until actual native audit.target;
    # no synthetic UID or target count is asserted from the predicted ordinal.
    _charge(s,target_key,row,reserve=2048) # actual binding/seal fields still added
    s["rows"][target_key]=row;s["pending"][target_key]=c
    return target_key

def record_before(audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now):
    obs=market.current()
    if obs is None or getattr(obs,"target_source_enabled",False) is not True or type(c) is not dict or c.get("v167_route") not in ROUTES:return None
    try:return _before(obs,audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now)
    except Exception:
        try:_fail(_scope(obs))
        except Exception:pass
        return None

def bind_target(audit,c,token):
    obs=market.current()
    if obs is None or getattr(obs,"target_source_enabled",False) is not True or token is None:return
    try:
        s=_scope(obs)
        if s["failed"]:return
        row=s["rows"][token]
        need(s["pending"].get(token) is c and len(audit.targets)==row["predicted_ordinal"]
             and audit.targets[-1][0]==row["raw_index"] and audit.targets[-1][1] is c)
        ctx=v2._CTX.get();actual=v2._row(ctx,c) if ctx is not None else None
        need(type(actual) is dict and actual.get("raw_index")==row["raw_index"]
             and actual.get("event_id")==row["event_id"] and market.encoded(actual.get("identity"))==market.encoded(row["native_identity"])
             and market.encoded(actual.get("frozen"))==market.encoded(row["frozen"])
             and type(actual.get("variant_id")) is str and re.fullmatch("[a-f0-9]{64}",actual["variant_id"]))
        # The native ordinal comes from actual audit.target, V2 ID from actual
        # candidate receipt. No synthetic target or variant is created here.
        actual_id=f"{audit.now}:{row['symbol']}:target:{len(audit.targets)}";need(actual_id==token)
        captured=market._clock(obs.clock());need(market._ordered(row["pre_reference_clock"],captured))
        row.update(actual_target_id=actual_id,actual_variant_id=actual["variant_id"],actual_target_clock=captured,
                   actual_binding_status="BOUND_ACTUAL_NATIVE_TARGET")
        del s["pending"][token]
    except Exception:
        # The bound candidate remains a source diagnostic UNKNOWN, not an
        # admitted row, even if actual reference evaluation proceeds normally.
        try:
            row=_scope(obs)["rows"].get(token)
            if row:row["actual_binding_status"]="UNKNOWN"
        except Exception:pass

def materialize(row,values,frame):
    q={**row,"prepared_inline":{}}
    for k,d in row["prepared_inline_refs"].items():
        need(d in values and market.sha(values[d])==d)
        q["prepared_inline"][k]=values[d]
    return dna.materialize_candidate(q,frame)

def seal(obs,bar_receipt,frame_state):
    if getattr(obs,"target_source_enabled",False) is not True:return None
    basis=dict(version=VERSION,source_build=obs.build,source_run=obs.run,status="UNKNOWN",rows={})
    try:
        s=_scope(obs);basis["calls_by_route"]=dict(s["calls"])
        if s["failed"]:return {**basis,"reason":"TARGET_SOURCE_CAPTURE_UNKNOWN"}
        if not s["rows"]:return {**basis,"status":"NO_TARGET_SOURCE_CALLS"}
        need(type(frame_state) is dict and frame_state.get("health",{}).get("run_id")==str(obs.run)
             and frame_state.get("health",{}).get("run_attempt")=="1"
             and frame_state.get("alfa_runtime",{}).get("mode")=="PAPER"
             and frame_state.get("alfa_runtime",{}).get("project")=="ALFA")
        ready={}
        proper=type(bar_receipt) is dict and bar_receipt.get("source_build")==obs.build and bar_receipt.get("source_run")==obs.run
        records=bar_receipt["records"] if proper else {}
        for key,row in s["rows"].items():
            need(row["native_asof"]==frame_state.get("updated_ts"))
            missing=list(row["book_cost_missing"])
            try:materialize(row,s["values"],dna._frame(frame_state["instruments"],row["symbol"]))
            except Exception:missing.append("PRE_REFERENCE_FRAME_HASH_UNKNOWN")
            if (row["actual_binding_status"]!="BOUND_ACTUAL_NATIVE_TARGET" or key in s["pending"] or
                not proper or bar_receipt.get("native_asof")!=row["native_asof"]
                or not market._ordered(row["actual_target_clock"],market._clock(bar_receipt["capture_finished"]))):
                missing.append("ACTUAL_TARGET_OR_CLOCK_UNKNOWN")
            origin=s["origins"].get(row["target_source_id"])
            target_source_status="OBSERVED_SOURCE_FIELDS_ONLY" if (origin and all(r in records for r in origin["input_receipt_ids"])) else "UNKNOWN"
            if target_source_status!="OBSERVED_SOURCE_FIELDS_ONLY":missing.append("TARGET_LEVEL_RECEIPT_UNKNOWN")
            q={**row,"missing_source_fields":missing,"target_source_status":target_source_status,
               "status":"BOUND_PRE_REFERENCE_SOURCE_FIELDS_ONLY" if not missing else "UNKNOWN",
               "bbo_event_clock":None,"executable_size":None,"settled_funding":None}
            ready[key]={**q,"row_sha256":market.sha(q)}
        out={**basis,"status":"OBSERVED_TARGET_SOURCE_OBJECTS","rows":ready,
             **{k:s[k] for k in ("values","books","costs","caps","envs","origins")},
             "bound_source_fields_count":sum(r["status"]=="BOUND_PRE_REFERENCE_SOURCE_FIELDS_ONLY" for r in ready.values())}
        need(len(market.encoded(out))<=MAX_BYTES)
        return out
    except Exception:return {**basis,"reason":"TARGET_SOURCE_SEAL_UNKNOWN"}
