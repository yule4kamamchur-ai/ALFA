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
FAILURE_PHASES=("START","AUDIT_SCOPE","CANDIDATE_IDENTITY","FROZEN_IDENTITY","RAW_LINEAGE",
    "PRE_REFERENCE_CLOCK","PREPARED_FRAME","PREPARED_CANDIDATE","PREPARED_INLINE_STORE",
    "RAW_CANDIDATE","RAW_RECEIPT","TARGET_ORIGIN","BOOK_SOURCE","COST_QUOTE","CAP_SOURCE",
    "ENV_SOURCE","ROW_MATERIALIZATION","ROW_BYTE_CHARGE")
FAILURE_REASONS=("ROW_CAP","RAW_INDEX_INVALID","AUDIT_SCOPE_INVALID","AUDIT_CLOCK_INVALID",
    "SYMBOL_INVALID","SIDE_INVALID","EVENT_ID_INVALID","STATUS_NOT_READY","ORDER_TYPE_INVALID",
    "TARGET_ORIGIN_INVALID","TARGET_KIND_INVALID","SIGNAL_ID_INVALID","FROZEN_IDENTITY_INVALID",
    "IDENTITY_SYMBOL_MISSING","IDENTITY_SIGNAL_EVENT_KEY_MISSING","IDENTITY_SIGNAL_ID_MISSING",
    "IDENTITY_V167_ROUTE_MISSING","IDENTITY_MODEL_SCHEMA_MISSING","IDENTITY_SIDE_MISSING",
    "IDENTITY_ORDER_TYPE_MISSING","IDENTITY_ENTRY_MISSING","IDENTITY_STOP_MISSING","IDENTITY_TP_MISSING",
    "IDENTITY_FIELDS_MISSING","RAW_ID_INVALID","RAW_SYMBOL_INVALID","RAW_ROUTE_INVALID",
    "TARGET_ORDINAL_INVALID","RAW_OBJECT_INVALID","CLOCK_INVALID",
    "RAW_SOURCE_CAP","BYTE_CAP","SHARED_VALUE_HASH_CONFLICT","JSON_SHAPE_CAP","NONFINITE_SOURCE",
    "STRING_CAP","NONJSON_SOURCE","SENSITIVE_OR_INVALID_SOURCE_KEY","SOURCE_BYTE_CAP",
    "FRAME_ROSTER_UNKNOWN","FRAME_IDENTITY_UNKNOWN","PREPARED_SOURCE_CAP","TARGET_PRE_REF_UNKNOWN",
    "VALUE_ERROR","TYPE_ERROR","KEY_ERROR","OVERFLOW_ERROR","ATTRIBUTE_ERROR","UNCLASSIFIED_EXCEPTION")
def need(ok,reason="TARGET_PRE_REF_UNKNOWN"):
    if not ok:raise ValueError(reason)
def _phase(s,phase):
    s["phase"]=phase
def _failure_reason(exc):
    # Only exact reviewed internal codes; never arbitrary exception text,
    # traceback, symbols, candidate values, keys or provider payload.
    if type(exc) is ValueError and len(exc.args)==1 and type(exc.args[0]) is str and exc.args[0] in FAILURE_REASONS:
        return exc.args[0]
    return {ValueError:"VALUE_ERROR",TypeError:"TYPE_ERROR",KeyError:"KEY_ERROR",OverflowError:"OVERFLOW_ERROR",
            AttributeError:"ATTRIBUTE_ERROR"}.get(type(exc),"UNCLASSIFIED_EXCEPTION")
MISSING_SOURCE_CODES=("EXACT_NATIVE_BOOK_UNKNOWN","NATIVE_COST_QUOTE_UNKNOWN","NATIVE_CAP_UNKNOWN",
    "NATIVE_ENV_UNKNOWN","REPLACEMENT_TRIAL_NOT_ACTUAL_FUNDS","RAW_SIGNAL_RECEIPT_UNKNOWN",
    "PRE_REFERENCE_FRAME_HASH_UNKNOWN","ACTUAL_TARGET_OR_CLOCK_UNKNOWN","TARGET_LEVEL_RECEIPT_UNKNOWN",
    "contract_spec","liquidation_metadata","liquidation_mark","entry_fee_rate","exit_fee_rate",
    "entry_slip_rate","exit_slip_rate","spread_cost_rate","funding_rate","tick","bid","ask",
    "quote_ts","signal_known_ts","quote_validity","cost_domain","causal_quote_order",
    "contract_spec_fields","liquidation_mark_clock","liquidation_metadata_clock")
ALWAYS_UNOBSERVED=("BBO_EVENT_CLOCK_UNKNOWN","EXECUTABLE_SIZE_UNKNOWN","SETTLED_FUNDING_UNKNOWN",
    "DETECTOR_TRIGGER_RECEIPT_UNKNOWN","ENTRY_ANCHOR_RECEIPT_UNKNOWN","RECOGNITION_CLOCK_UNKNOWN")
def missing_summary(status,rows,counts):
    # Counts describe source coverage per retained pre-reference target row, not
    # distinct events, actual executions or missed opportunities. On capture
    # failure every source row is discarded; no per-field result is inferred.
    if status=="OBSERVED_TARGET_SOURCE_OBJECTS":
        hist={}
        need(type(rows) is dict and len(rows)<=MAX_ROWS)
        for row in rows.values():
            missing=row.get("missing_source_fields")
            need(type(missing) is list and len(missing)<=64 and all(type(x) is str for x in missing))
            codes=set(ALWAYS_UNOBSERVED)
            codes.update(x if x in MISSING_SOURCE_CODES else "OTHER_MISSING_SOURCE_FIELD_UNKNOWN" for x in missing)
            for code in codes:hist[code]=hist.get(code,0)+1
        return {"missing_fields_status":"RETAINED_SOURCE_ROWS_ONLY","missing_fields_histogram":dict(sorted(hist.items()))}
    valid=(type(counts) is dict and set(counts)==set(ROUTES) and all(type(n) is int and 0<=n<=10000 for n in counts.values()))
    if status=="NO_TARGET_SOURCE_CALLS":
        need(valid and sum(counts.values())==0 and not rows)
        return {"missing_fields_status":"NO_TARGET_SOURCE_CALLS","missing_fields_histogram":{}}
    need(status=="UNKNOWN" and not rows)
    if not valid or sum(counts.values())==0:
        return {"missing_fields_status":"UNKNOWN_CALL_COVERAGE","missing_fields_histogram":None}
    return {"missing_fields_status":"SOURCE_ENVELOPE_UNOBSERVED",
            "missing_fields_histogram":{"PRE_REFERENCE_SOURCE_UNOBSERVED":sum(counts.values())}}

def _scope(obs):
    s=getattr(obs,"_alfa_target_pre_ref",None)
    if s is None:
        s=dict(calls=dict.fromkeys(ROUTES,0),rows={},values={},books={},costs={},caps={},envs={},origins={},pending={},failed=False,bytes_used=4096,phase="START",first_failure=None,first_charge_overrun=None)
        obs._alfa_target_pre_ref=s
    return s
def _fail(s,route,exc):
    if not s["failed"]:
        reason=_failure_reason(exc);phase=s["phase"];charged=s["bytes_used"]
        # An optional source read-set may catch a budget error as UNKNOWN.
        # Keep the earliest proven cap breach rather than the later row charge.
        if s["first_charge_overrun"] is not None:
            phase,charged=s["first_charge_overrun"];reason="BYTE_CAP"
        s["first_failure"]={"phase":phase,"reason":reason,"route":route,
            "call_index":sum(s["calls"].values()),"rows_before_failure":len(s["rows"]),
            "charged_bytes_capped":min(charged,MAX_BYTES+1),
            "byte_cap_exceeded":charged>MAX_BYTES}
    for k in ("rows","values","books","costs","caps","envs","origins","pending"):s[k].clear()
    s["failed"]=True
def _charge(s,k,v,reserve=0):
    # Conservative linear accounting for each new content-addressed entry.
    # Never repeatedly serialize the full bag in a hot native candidate loop.
    s["bytes_used"]+=len(market.encoded(k))+len(market.encoded(v))+32+reserve
    if s["bytes_used"]>MAX_BYTES and s["first_charge_overrun"] is None:
        s["first_charge_overrun"]=(s["phase"],s["bytes_used"])
    need(s["bytes_used"]<=MAX_BYTES,"BYTE_CAP")
def _share(s,name,value):
    # Reuse source values without recalculation or duplicate book snapshots.
    v=dna._clone(value,MAX_BYTES);d=market.sha(v);bag=s[name]
    if d in bag:need(market.encoded(bag[d])==market.encoded(v),"SHARED_VALUE_HASH_CONFLICT")
    else:
        _charge(s,d,v);bag[d]=v
    return d
def _before(obs,audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now):
    s=_scope(obs);route=c["v167_route"];s["calls"][route]+=1
    if s["failed"]:return None
    _phase(s,"AUDIT_SCOPE")
    need(len(s["rows"])<MAX_ROWS,"ROW_CAP")
    need(type(audit.raw) is list and audit.private is not None and type(audit.targets) is list,"AUDIT_SCOPE_INVALID")
    need(type(raw_id) is int and 0<raw_id<=len(audit.raw),"RAW_INDEX_INVALID")
    need(type(audit.now) is int and audit.now==now,"AUDIT_CLOCK_INVALID")
    _phase(s,"CANDIDATE_IDENTITY")
    sym=c.get("symbol");side=c.get("side");event=c.get("signal_event_key")
    need(type(sym) is str and re.fullmatch("[A-Z0-9]+_USDT",sym),"SYMBOL_INVALID")
    need(type(side) is int and side in (-1,1),"SIDE_INVALID")
    need(type(event) is str and re.fullmatch(re.escape(sym)+":"+str(side)+r":EVENT:[0-9]+",event),"EVENT_ID_INVALID")
    need(c.get("status")=="READY","STATUS_NOT_READY")
    need(c.get("order_type") in ("MARKET","LIMIT"),"ORDER_TYPE_INVALID")
    need(c.get("primary_target_origin") in ORIGINS,"TARGET_ORIGIN_INVALID")
    need(type(c.get("target_kind")) is str,"TARGET_KIND_INVALID")
    need(type(c.get("signal_id")) is str and c["signal_id"],"SIGNAL_ID_INVALID")
    _phase(s,"FROZEN_IDENTITY")
    frozen=c.get("primary_target_frozen")
    need(type(frozen) is list and market.encoded(frozen)==market.encoded([c.get(k) for k in FROZEN]),"FROZEN_IDENTITY_INVALID")
    identity={k:c.get(k) for k in v2.ID}
    for k,x in identity.items():
        if x is None:
            reason="IDENTITY_"+k.upper()+"_MISSING"
            need(False,reason if reason in FAILURE_REASONS else "IDENTITY_FIELDS_MISSING")
    _phase(s,"RAW_LINEAGE")
    raw_key=f"{now}:{sym}:raw:{raw_id}"
    a=audit.raw[raw_id-1]
    need(a.get("id")==raw_key,"RAW_ID_INVALID")
    need(a.get("symbol")==sym,"RAW_SYMBOL_INVALID")
    need(a.get("route")==route,"RAW_ROUTE_INVALID")
    ordinal=len(audit.targets)+1;target_key=f"{now}:{sym}:target:{ordinal}"
    need(target_key not in s["rows"],"TARGET_ORDINAL_INVALID")
    need(type(raw) is dict,"RAW_OBJECT_INVALID")
    _phase(s,"PRE_REFERENCE_CLOCK")
    clock=market._clock(obs.clock())
    need(type(now) is int and 10**12<=now<=clock[0] and market._ordered(obs.capture_started,clock),"CLOCK_INVALID")
    # Exact canonical pre-reference candidate with value/frame references, not
    # a duplicate full chart or a candidate reconstructed after rejection.
    _phase(s,"PREPARED_FRAME")
    frame=dna._frame(frame_rows,sym)
    _phase(s,"PREPARED_CANDIDATE")
    parts=dna._candidate_parts(c,frame)
    inline=parts.pop("prepared_inline")
    _phase(s,"PREPARED_INLINE_STORE")
    value_refs={k:_share(s,"values",value) for k,value in inline.items()}
    _phase(s,"RAW_CANDIDATE")
    dna._plain(raw);need(len(market.encoded(raw))<=dna.MAX_CANDIDATE_BYTES,"RAW_SOURCE_CAP")
    _phase(s,"RAW_RECEIPT")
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
    _phase(s,"TARGET_ORIGIN")
    origin=(getattr(obs,"_alfa_alt_receipts",None) or {}).get("origins",{}).get(alt._key(c))
    origin_id=None
    if type(origin) is dict and origin.get("symbol")==sym and market.sha({k:v for k,v in origin.items() if k!="source_id"})==origin.get("source_id") and market._ordered(market._clock(origin["observed_clock"]),clock):
        origin_id=_share(s,"origins",origin)
    # Exact economic read-set; never call size/budget/slots here. Preserve a
    # missing field explicitly instead of failing the primary or inventing a
    # replacement trial book as actual funds.
    direct=candidate_book is book and replaceable is None
    book_id=cost_id=cap_id=env_id=None;missing=[]
    _phase(s,"BOOK_SOURCE")
    try:book_id=_share(s,"books",funded.project_native_book(book,now))
    except Exception:missing.append("EXACT_NATIVE_BOOK_UNKNOWN")
    _phase(s,"COST_QUOTE")
    try:
        q,m=funded._cost_quote(c,now);missing.extend(m)
        cost_id=_share(s,"costs",q)
    except Exception:missing.append("NATIVE_COST_QUOTE_UNKNOWN")
    _phase(s,"CAP_SOURCE")
    try:
        cp=funded._cap(cap)
        if cp is None or not all(funded._num(cp[k]) for k in funded.CAP_FIELDS):missing.append("NATIVE_CAP_UNKNOWN")
        cap_id=_share(s,"caps",cp)
    except Exception:missing.append("NATIVE_CAP_UNKNOWN")
    _phase(s,"ENV_SOURCE")
    try:
        prefix=sym.replace("_USDT","")
        env_id=_share(s,"envs",{"native_env":{k:os.getenv(k) for k in funded.ENV_KEYS},
             "fee_env":{k:os.getenv(k) for n in funded.FEE_NAMES for k in ("MEXC_"+n,"MEXC_"+prefix+"_"+n)},
             "ttl_env":{k:os.getenv(k) for k in dna.TTL_ENV}})
    except Exception:missing.append("NATIVE_ENV_UNKNOWN")
    if not direct:missing.append("REPLACEMENT_TRIAL_NOT_ACTUAL_FUNDS")
    if not raw_source:missing.append("RAW_SIGNAL_RECEIPT_UNKNOWN")
    _phase(s,"ROW_MATERIALIZATION")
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
    _phase(s,"ROW_BYTE_CHARGE")
    _charge(s,target_key,row,reserve=2048) # actual binding/seal fields still added
    s["rows"][target_key]=row;s["pending"][target_key]=c
    return target_key

def record_before(audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now):
    obs=market.current()
    if obs is None or getattr(obs,"target_source_enabled",False) is not True or type(c) is not dict or c.get("v167_route") not in ROUTES:return None
    try:return _before(obs,audit,raw_id,raw,c,book,candidate_book,cap,replaceable,frame_rows,now)
    except Exception as exc:
        try:_fail(_scope(obs),c["v167_route"],exc)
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
        if s["failed"]:return {**basis,"reason":"TARGET_SOURCE_CAPTURE_UNKNOWN","first_failure":s["first_failure"],
            **missing_summary("UNKNOWN",{},basis["calls_by_route"])}
        if not s["rows"]:return {**basis,"status":"NO_TARGET_SOURCE_CALLS",
            **missing_summary("NO_TARGET_SOURCE_CALLS",{},basis["calls_by_route"])}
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
             "bound_source_fields_count":sum(r["status"]=="BOUND_PRE_REFERENCE_SOURCE_FIELDS_ONLY" for r in ready.values()),
             **missing_summary("OBSERVED_TARGET_SOURCE_OBJECTS",ready,basis["calls_by_route"])}
        need(len(market.encoded(out))<=MAX_BYTES)
        return out
    except Exception:return {**basis,"reason":"TARGET_SOURCE_SEAL_UNKNOWN",
        **missing_summary("UNKNOWN",{},basis.get("calls_by_route"))}
