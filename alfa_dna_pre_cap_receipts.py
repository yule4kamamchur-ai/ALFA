"""OFF-by-default private source-only witness for one existing DNA cap seam.

Preserves the exact prepared object and consumed native inputs before the
unchanged displaced() call. No recomputation, new provider calls, strategy
decision, order, mutation of any native inputs, or economic outcome. The host
must explicitly enable this optional sibling in its existing private observer.
"""
import json, math, os, re
from types import SimpleNamespace
import alfa_market_receipt_provenance as market

VERSION="ALFA_PRIVATE_DNA_PRE_CAP_V1"
ROUTE="ST_M1_SHORT_PULLBACK"
TF=("Min1","Min5","Min15","Min60","Hour4")
FALLBACK=("candles_1m","candles_5m","candles_15m","_trend_h1","_trend_h4")
MAX_ROWS=32
MAX_BYTES=1024*1024
MAX_CANDIDATE_BYTES=2*1024*1024
MAX_INLINE_BYTES=256*1024
MAX_ZONE_ROWS=256
MAX_UNFILLED=500
MAX_TF_BARS=1024
MAX_SERIES_BARS=4096
TTL_ENV=("BZU_V171_ASSET_DNA",)+tuple("BZU_V176_"+k for k in (
    "GATE","TTL","LIMIT_TTL_MIN","LIMIT_TTL_MAX","MAX_SIGNAL_AGE_MIN",
    "SPREAD_RATIO","SPREAD_MAX_BPS","DEPTH_QTY_ADVERSE","DEPTH_COUNT_ADVERSE",
    "TRADE_ADVERSE","TRADE_MIN_COUNT","FLOW_REQUIRED"))
SECRET_KEYS={"authorization","api_key","api_secret","private_key","password","access_token","secret","token","pem"}

def need(x,reason):
    if not x:raise ValueError(reason)

def _plain(x):
    # Reject non-JSON values instead of coercing native tuple/object types.
    # Bound work and never copy suspected secret-bearing fields.
    nodes=0
    def check(v,depth):
        nonlocal nodes
        nodes+=1;need(nodes<=180000 and depth<=32,"JSON_SHAPE_CAP")
        t=type(v)
        if v is None or t in (bool,int):return
        if t is float:need(math.isfinite(v),"NONFINITE_SOURCE");return
        if t is str:need(len(v)<=65536,"STRING_CAP");return
        if t is list:
            for z in v:check(z,depth+1)
            return
        need(t is dict,"NONJSON_SOURCE")
        for k,z in v.items():
            need(type(k) is str and k.lower() not in SECRET_KEYS,"SENSITIVE_OR_INVALID_SOURCE_KEY")
            check(z,depth+1)
    check(x,0)

def _clone(v,limit):
    _plain(v);b=market.encoded(v)
    need(len(b)<=limit,"SOURCE_BYTE_CAP")
    return json.loads(b)

def _sidecar(obs):
    s=getattr(obs,"_alfa_dna_pre_cap",None)
    if s is None:
        s={"rows":{},"series":{},"zones":{},"unfilled":{},"failed":None,"observed_pre_cap_calls":0}
        obs._alfa_dna_pre_cap=s
    return s

def _share(bag,v):
    digest=market.sha(v)
    if digest in bag:need(market.encoded(bag[digest])==market.encoded(v),"SOURCE_HASH_CONFLICT")
    else:bag[digest]=v
    return digest

def _frame(rows,symbol):
    need(type(rows) is list and len(rows)<=32,"FRAME_ROSTER_UNKNOWN")
    found=[r for r in rows if type(r) is dict and r.get("symbol")==symbol]
    need(len(found)==1,"FRAME_IDENTITY_UNKNOWN")
    return found[0]

def _candidate_parts(c,frame):
    _plain(c);full=market.encoded(c)
    need(len(full)<=MAX_CANDIDATE_BYTES,"PREPARED_SOURCE_CAP")
    refs={};inline={}
    for k,v in c.items():
        if k in frame and market.encoded(v)==market.encoded(frame[k]):
            refs[k]=market.sha(v)
        else:inline[k]=v
    inline=_clone(inline,MAX_INLINE_BYTES)
    # Inline and referenced keys are the complete source key set, not a lossy
    # geometry projection. Native frame values are not duplicated in output.
    return {"prepared_candidate_sha256":market.sha(c),
            "prepared_keys":sorted(c),"prepared_inline":inline,"prepared_frame_refs":refs}

def materialize_candidate(row,frame):
    keys=row["prepared_keys"];refs=row["prepared_frame_refs"];inline=row["prepared_inline"]
    need(type(keys) is list and len(keys)==len(set(keys)) and set(keys)==set(refs)|set(inline)
         and not set(refs)&set(inline),"PREPARED_KEYS_MISMATCH")
    c=dict(inline)
    for k,d in refs.items():
        need(k in frame and market.sha(frame[k])==d,"PREPARED_FRAME_FIELD_UNKNOWN")
        c[k]=frame[k]
    _plain(c)
    need(market.sha(c)==row["prepared_candidate_sha256"],"PREPARED_SOURCE_HASH_MISMATCH")
    return c

def _series(obs,symbol,series,asof,clock):
    need(type(series) in (tuple,list) and len(series)==len(TF),"SERIES_SHAPE_UNKNOWN")
    out={};count=0
    for tf,bars in zip(TF,series):
        need(type(bars) in (list,tuple) and len(bars)<=MAX_TF_BARS,"TF_CAP")
        count+=len(bars);need(count<=MAX_SERIES_BARS,"SERIES_CAP")
        step=market.STEPS[tf];prev=0;arr=[]
        for b in bars:
            values=market.bar_tuple(b);ts=values[0]
            need(ts%step==0 and prev<ts and ts+step<=asof,"CONSUMED_BAR_ORDER_OR_CLOSE")
            digest=market.sha(values);rid=obs._match(symbol,tf,b)
            if rid is not None:
                r=obs.records.get(rid)
                if (type(r) is not dict or market.sha(r)!=rid or
                    (r.get("symbol"),r.get("tf"),r.get("open_ms"),r.get("bar_sha256"))!=(symbol,tf,ts,digest)
                    or not market._ordered(obs.capture_started,market._clock(r["known"]))
                    or not market._ordered(market._clock(r["known"]),clock)
                    or r["known"][0]<ts+step):rid=None
            arr.append({"open_ms":ts,"bar_sha256":digest,"receipt_id":rid});prev=ts
        out[tf]=arr
    return {"symbol":symbol,"native_asof":asof,"tf_order":list(TF),"rows":out}

def _zones(obs,symbol,zones,clock):
    need(type(zones) is list and len(zones)<=MAX_ZONE_ROWS,"ZONE_CAP")
    arr=[];old=(getattr(obs,"_alfa_alt_receipts",None) or {}).get("zones",{})
    for z in zones:
        native=_clone(z,32768);proof=None
        item=old.get(id(z))
        if item and item[0] is z and type(item[1]) is dict:
            p=item[1]
            # Reuse exact already observed zone source. Never recalculate
            # target/zone provenance or claim a nearest matching zone.
            if (p.get("symbol")==symbol and market.encoded(p.get("zone"))==market.encoded(native) and
                market.sha({k:v for k,v in p.items() if k!="source_id"})==p.get("source_id")
                and market._ordered(obs.capture_started,market._clock(p["observed_clock"]))
                and market._ordered(market._clock(p["observed_clock"]),clock)):
                proof=_clone({k:v for k,v in p.items() if k!="zone"},65536)
        arr.append({"native_zone":native,"source_without_duplicate_zone":proof})
    return arr

def _unfilled(unfilled,asof):
    need(type(unfilled) is list and len(unfilled)<=5000,"UNFILLED_SOURCE_UNKNOWN")
    rows=[h for h in unfilled if type(h) is dict and h.get("v167_route")==ROUTE]
    need(len(rows)<=MAX_UNFILLED,"UNFILLED_CAP")
    # This is the exact route-filtered native input to recover_ok, not
    # evidence that the entire historical archive was complete.
    need(all(type(h.get("ts")) is int and 0<h["ts"]<=asof for h in rows),"UNFILLED_CLOCK_UNKNOWN")
    return {"scope":"NATIVE_ROUTE_FILTERED_RECOVER_INPUT","source_count":len(unfilled),
            "route_rows":_clone(rows,MAX_INLINE_BYTES),"archive_complete":None}

def _record(obs,audit,raw_id,raw,c,series,zones,unfilled,frame_rows,now):
    s=_sidecar(obs)
    if s["failed"] is not None:return None
    need(len(s["rows"])<MAX_ROWS,"DNA_ROW_CAP")
    need(type(raw_id) is int and raw_id>0 and type(getattr(audit,"now",None)) is int
         and audit.now==now and audit.private is not None,"RAW_AUDIT_ID_UNKNOWN")
    symbol=c.get("symbol");side=c.get("side");event=c.get("signal_event_key")
    need(type(symbol) is str and re.fullmatch("[A-Z0-9]+_USDT",symbol)
         and type(side) is int and side in (-1,1) and type(event) is str
         and re.fullmatch(re.escape(symbol)+":"+str(side)+r":EVENT:[0-9]+",event)
         and c.get("status")=="READY" and c.get("order_type") in ("MARKET","LIMIT")
         and type(c.get("signal_id")) is str and c["signal_id"],"PREPARED_IDENTITY_UNKNOWN")
    clock=market._clock(obs.clock())
    need(type(now) is int and 10**12<=now<=clock[0] and market._ordered(obs.capture_started,clock),
         "PREPARED_CLOCK_UNKNOWN")
    key=f"{now}:{symbol}:raw:{raw_id}"
    need(type(audit.raw) is list and raw_id<=len(audit.raw)
         and audit.raw[raw_id-1].get("id")==key
         and audit.raw[raw_id-1].get("symbol")==symbol
         and audit.raw[raw_id-1].get("route")==ROUTE,
         "NATIVE_RAW_AUDIT_LINK_UNKNOWN")
    need(key not in s["rows"],"DUPLICATE_PRE_CAP_RAW")
    need(type(raw) is dict,"RAW_SOURCE_UNKNOWN")
    _plain(raw)
    need(len(market.encoded(raw))<=MAX_CANDIDATE_BYTES,"RAW_SOURCE_CAP")
    raw_proof=(getattr(obs,"_alfa_alt_receipts",None) or {}).get("raw",{}).get((symbol,raw_id))
    if type(raw_proof) is not dict or not raw_proof.get("actual_raw_observed"):
        raw_proof=None
    else:
        raw_proof=_clone(raw_proof,32768)
        if (not market._ordered(obs.capture_started,market._clock(raw_proof["actual_raw_observed"]))
            or not market._ordered(market._clock(raw_proof["actual_raw_observed"]),clock)):
            raw_proof=None
    frame=_frame(frame_rows,symbol)
    parts=_candidate_parts(c,frame)
    rec={"raw_id":key,"raw_ordinal":raw_id,"symbol":symbol,"side":side,"event_id":event,
         "signal_id":c["signal_id"],"signal_known_ts":c.get("signal_known_ts"),"route":ROUTE,"native_asof":now,
         "prepared_clock":clock,"clock_semantics":"NATIVE_PRE_CAP_OBSERVATION_NOT_ADMISSION",
         "raw_sha256":market.sha(raw),"raw_event_id":raw.get("signal_event_key") if type(raw) is dict else None,
         "raw_signal_id":raw.get("signal_id") if type(raw) is dict else None,
         "raw_source_receipt":raw_proof,
         "series_id":_share(s["series"],_series(obs,symbol,series,now,clock)),
         "zones_id":_share(s["zones"],_zones(obs,symbol,zones,clock)),
         "unfilled_id":_share(s["unfilled"],_unfilled(unfilled,now)),
         "ttl_environment":_clone({k:os.getenv(k) for k in TTL_ENV},4096),
         **parts}
    s["rows"][key]=rec
    need(len(market.encoded(s))<=MAX_BYTES,"DNA_PRE_CAP_BYTE_CAP")
    return {"raw_id":key,"prepared_candidate_sha256":parts["prepared_candidate_sha256"]}

def record(audit,raw_id,raw,c,series,zones,unfilled,frame_rows,now):
    obs=market.current()
    if obs is None or getattr(obs,"dna_pre_cap_enabled",False) is not True:return None
    if type(c) is not dict or c.get("v167_route")!=ROUTE:return None
    try:
        s=_sidecar(obs);s["observed_pre_cap_calls"]+=1
        return _record(obs,audit,raw_id,raw,c,series,zones,unfilled,frame_rows,now)
    except Exception as e:
        # Do not fail the primary scan or the independent bar/ALT witnesses.
        # Never serialize exception text; it may contain source values.
        try:
            s=_sidecar(obs);n=s["observed_pre_cap_calls"];s.clear();s.update(rows={},series={},zones={},unfilled={},failed="DNA_PRE_CAP_CAPTURE_UNKNOWN",observed_pre_cap_calls=n)
        except Exception:pass

def _frame_manifest(frame,tf):
    potential=frame.get("_potential_series") or {}
    raw=potential.get(tf,frame.get(FALLBACK[TF.index(tf)],[]))
    need(type(raw) is list and len(raw)<=MAX_TF_BARS,"FINAL_TF_ROSTER_UNKNOWN")
    out={}
    for x in raw:
        need(type(x) is dict and type(x.get("t")) is int and all(type(x.get(k)) in (int,float) for k in ("o","h","l","c","v")),"FINAL_BAR_UNKNOWN")
        b=SimpleNamespace(ts=x["t"]*1000,open=x["o"],high=x["h"],low=x["l"],close=x["c"],volume=x["v"])
        v=market.bar_tuple(b);need(v[0] not in out,"DUPLICATE_FINAL_BAR")
        out[v[0]]=market.sha(v)
    return out

def seal(obs,bar_receipt,frame_state):
    if getattr(obs,"dna_pre_cap_enabled",False) is not True:return None
    basis={"version":VERSION,"source_build":obs.build,"source_run":obs.run,"status":"UNKNOWN"}
    try:
        s=_sidecar(obs)
        if s.get("failed") is not None:return {**basis,"reason":s["failed"],"observed_pre_cap_calls":s["observed_pre_cap_calls"],"rows":{}}
        if not s["rows"]:return {**basis,"status":"NO_PRE_CAP_CALLS","observed_pre_cap_calls":0,"rows":{}}
        ready={};proper=type(bar_receipt) is dict and bar_receipt.get("source_build")==obs.build and bar_receipt.get("source_run")==obs.run
        final=bar_receipt["capture_finished"] if proper else None
        records=bar_receipt["records"] if proper else {}
        need(type(frame_state) is dict and frame_state.get("health",{}).get("run_id")==str(obs.run)
             and frame_state.get("health",{}).get("run_attempt")=="1"
             and frame_state.get("alfa_runtime",{}).get("project")=="ALFA"
             and frame_state.get("alfa_runtime",{}).get("mode")=="PAPER","FINAL_STAGE_IDENTITY_UNKNOWN")
        for key,r in s["rows"].items():
            reasons=[];sym=r["symbol"];frame=_frame(frame_state["instruments"],sym)
            need(frame_state.get("updated_ts")==r["native_asof"],"FINAL_NATIVE_ASOF_MISMATCH")
            # Exact referenced field readback; no source reconstruction from later targets.
            try:materialize_candidate(r,frame)
            except Exception:reasons.append("PREPARED_FRAME_FIELD_UNKNOWN")
            if final is None or bar_receipt.get("native_asof")!=r["native_asof"] or not market._ordered(r["prepared_clock"],market._clock(final)):
                reasons.append("SEALED_BAR_OR_CLOCK_UNKNOWN")
            raw=r["raw_source_receipt"]
            if (raw is None or raw.get("event_id")!=r["event_id"]
                or r["raw_event_id"]!=r["event_id"] or type(r["signal_known_ts"]) is not int
                or raw.get("signal_known_ts")!=r["signal_known_ts"]):
                reasons.append("RAW_EVENT_CLOCK_UNKNOWN")
            ser=s["series"][r["series_id"]]["rows"];bar_n=0;bar_bound=0
            for tf,rows in ser.items():
                try:idx=_frame_manifest(frame,tf)
                except Exception:idx={}
                for bar in rows:
                    bar_n+=1;rid=bar["receipt_id"];b=records.get(rid)
                    if (idx.get(bar["open_ms"])==bar["bar_sha256"] and type(b) is dict
                        and market.sha(b)==rid and market._ordered(market._clock(b["known"]),r["prepared_clock"])
                        and (b.get("symbol"),b.get("tf"),b.get("open_ms"),b.get("bar_sha256"))==
                            (sym,tf,bar["open_ms"],bar["bar_sha256"])):
                        bar_bound+=1
            if not all(ser[t] for t in TF) or bar_bound!=bar_n:reasons.append("CONSUMED_BAR_RECEIPTS_INCOMPLETE")
            zones=s["zones"][r["zones_id"]];zone_bound=0
            for zone in zones:
                p=zone["source_without_duplicate_zone"]
                if (p and market.sha({**{k:v for k,v in p.items() if k!="source_id"},"zone":zone["native_zone"]})==p["source_id"]
                    and market._ordered(market._clock(p["observed_clock"]),r["prepared_clock"])
                    and all(x in records for x in p["input_receipt_ids"])):zone_bound+=1
            if zone_bound!=len(zones):reasons.append("CONSUMED_ZONE_RECEIPTS_INCOMPLETE")
            out={**r,"status":"OBSERVED_PREPARED_SOURCE_FIELDS_ONLY" if not reasons else "UNKNOWN",
                 "reasons":reasons,"consumed_bar_count":bar_n,"sealed_bar_receipt_count":bar_bound,
                 "consumed_zone_count":len(zones),"sealed_zone_source_count":zone_bound,
                 "economic_source":None,"admission":None,"execution":None,"pnl":None}
            ready[key]={**out,"row_sha256":market.sha(out)}
        obj={**basis,"status":"OBSERVED_PRE_CAP_OBJECTS","observed_pre_cap_calls":s["observed_pre_cap_calls"],
             "source_fields_complete_count":sum(x["status"]=="OBSERVED_PREPARED_SOURCE_FIELDS_ONLY" for x in ready.values()),
             "rows":ready,
             "series":s["series"],"zones":s["zones"],"unfilled":s["unfilled"]}
        need(len(market.encoded(obj))<=MAX_BYTES,"DNA_SEAL_CAP")
        return obj
    except Exception:
        attempted=(getattr(obs,"_alfa_dna_pre_cap",None) or {}).get("observed_pre_cap_calls")
        return {**basis,"reason":"DNA_PRE_CAP_SEAL_UNKNOWN","observed_pre_cap_calls":attempted,"rows":{}}
