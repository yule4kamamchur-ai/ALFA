"""Bounded in-process target-origin diagnostics. Counts only, no admission.
No I/O, no new data request, no target generation or price/decision mutation.
"""
from collections import Counter
import math,re

VERSION="ALFA_PRIMARY_ALT_ORIGIN_COUNTS_V1"
MAX_ROWS=10000
ALT_REASON="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN"
ORIGINS=("NATIVE_DETECTOR","NATIVE_BASE","ALTERNATIVE_BASE","ALTERNATIVE_EXT","MISSING","OTHER")
FROZEN=("MATCH","MISSING","MISMATCH")
KINDS=("V1684_CONFIRMED_ZONE","V1688_MEASURED_MOVE","DETECTOR","SMC_PLACEHOLDER","MISSING","OTHER")
SOURCES=("NOT_PUBLICLY_VERIFIED","NO_PRIVATE_OBSERVER","SOURCE_CAPTURE_FAILED","SOURCE_UNBOUND","SOURCE_MISSING",
         "SOURCE_CLOCK_UNKNOWN","SOURCE_OBSERVED_UNSEALED")
IDENTITY=("symbol","signal_event_key","signal_id","v167_route","model_schema","side","order_type","entry","stop","tp")
TARGET_FIELDS=("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")

def _bucket(value,allowed):
    if value is None:return "MISSING"
    return value if type(value) is str and value in allowed and value not in ("MISSING","OTHER") else "OTHER"

def snapshot(c):
    # Same frozen identity predicate as the native gate; no false horizon
    # conclusion from missing/invalid metadata. All IDs stay in process.
    origin=_bucket(c.get("primary_target_origin"),ORIGINS)
    kind=_bucket(c.get("target_kind"),KINDS)
    native=[c.get(k) for k in TARGET_FIELDS];f=c.get("primary_target_frozen")
    frozen="MISSING" if f is None else "MATCH" if type(f) is list and f==native else "MISMATCH"
    sym=c.get("symbol");side=c.get("side");event=c.get("signal_event_key")
    valid_symbol=type(sym) is str and re.fullmatch(r"[A-Z0-9]{1,24}_USDT",sym) is not None
    valid_event=(valid_symbol and type(side) is int and side in (-1,1) and type(event) is str
                 and len(event)<=220 and re.fullmatch(re.escape(sym)+":"+str(side)+r":EVENT:[0-9]+",event) is not None)
    v=tuple(c.get(k) for k in IDENTITY)
    valid_variant=(valid_event and all(type(v[i]) is str and 0<len(v[i])<=220 for i in (2,3,4))
                   and v[6] in ("LIMIT","MARKET") and all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in v[7:]))
    return (origin,frozen,kind,sym if valid_symbol else None,event if valid_event else None,
            v if valid_variant else None,tuple(native) if valid_variant and frozen=="MATCH" else None,
            c.get('signal_known_ts') if type(c.get('signal_known_ts')) is int else None)

def _clock(x):
    return type(x) in (list,tuple) and len(x)==2 and all(type(n) is int and n>0 for n in x)

def _before(a,b):
    return _clock(a) and _clock(b) and a[0]<=b[0] and a[1]<=b[1]

def _source(obs,now,ordinal,snap,hashval):
    if obs is None:return "NO_PRIVATE_OBSERVER"
    st=getattr(obs,"_alfa_alt_receipts",None)
    if type(st) is not dict or st.get("failed") is True:return "SOURCE_CAPTURE_FAILED"
    origin,_,_,sym,event,variant,frozen,signal_known=snap
    tid=f"{now}:{sym}:target:{ordinal}"
    row=st.get("targets",{}).get(tid)
    if (type(row) is not dict or event is None or variant is None or frozen is None
        or row.get("origin")!=origin or row.get("event_id")!=event or row.get("variant_id")!=hashval(list(variant))
        or row.get("frozen")!=list(frozen)):return "SOURCE_UNBOUND"
    source=row.get("target_source")
    if source is None:return "SOURCE_MISSING"
    if (type(source) is not dict or source.get("symbol")!=sym or
        type(source.get("source_id")) is not str or not re.fullmatch(r"[a-f0-9]{64}",source["source_id"]) or source['source_id']!=hashval({k:v for k,v in source.items() if k!='source_id'})):
        return "SOURCE_UNBOUND"
    raw=row.get("raw_signal")
    actual=raw.get("actual_raw_observed") if type(raw) is dict else None
    if not (type(signal_known) is int and signal_known>0 and type(raw) is dict and raw.get("event_id")==event
            and raw.get("signal_known_ts")==signal_known and _clock(actual) and signal_known<=actual[0]
            and _before(actual,row.get("target_assembly")) and type(source.get("confirmed_ms")) is int
            and source["confirmed_ms"]>0 and _clock(source.get("observed_clock")) and source["confirmed_ms"]<=source["observed_clock"][0]
            and _before(source.get("input_decode_receipt_clock"),source.get("input_known_clock"))
            and _before(source.get("input_known_clock"),source.get("observed_clock"))
            and _before(source.get("observed_clock"),row.get("target_assembly"))):
        return "SOURCE_CLOCK_UNKNOWN"
    # Not a seal, history receipt, probability or admission certificate.
    return "SOURCE_OBSERVED_UNSEALED"

def summarize(rows,reasons,now,*,include_unsealed=False,source_observer=None):
    """Counts only. Normal public summary never inspects optional private scope.
    Explicit offline/private callers may inspect unsealed source availability;
    that output is not used by CycleAudit or public state.
    """
    try:
        if len(rows)!=len(reasons) or len(rows)>MAX_ROWS or any(r is None for r in rows):
            raise ValueError("DIAGNOSTIC_COVERAGE")
        if include_unsealed is True:
            from alfa_market_receipt_provenance import sha
        all_origins=Counter(dict.fromkeys(ORIGINS,0))
        all_frozen=Counter(dict.fromkeys(FROZEN,0))
        rejected_origins=Counter(dict.fromkeys(ORIGINS,0))
        rejected_frozen=Counter(dict.fromkeys(FROZEN,0))
        rejected_kinds=Counter(dict.fromkeys(KINDS,0))
        sources=Counter(dict.fromkeys(SOURCES,0))
        events=set();variants=set();unknown_event=unknown_variant=refused=0
        for i,(r,reason) in enumerate(zip(rows,reasons),1):
            origin,frozen,kind,sym,event,variant,_,_=r
            all_origins[origin]+=1;all_frozen[frozen]+=1
            if reason!=ALT_REASON:continue
            refused+=1;rejected_origins[origin]+=1;rejected_frozen[frozen]+=1;rejected_kinds[kind]+=1
            sources[_source(source_observer,now,i,r,sha) if include_unsealed is True else 'NOT_PUBLICLY_VERIFIED']+=1
            if event is None:unknown_event+=1
            else:events.add(event)
            if variant is None:unknown_variant+=1
            else:variants.add(variant)
        return dict(version=VERSION,status="OBSERVED",target_observations=len(rows),
            all_origins=dict(all_origins),all_frozen=dict(all_frozen),alt_refusal_observations=refused,
            refused_origins=dict(rejected_origins),refused_frozen=dict(rejected_frozen),
            refused_target_kinds=dict(rejected_kinds),source_witness_status=dict(sources),
            known_unique_refused_events=len(events),unknown_event_identity_observations=unknown_event,
            known_unique_refused_variants=len(variants),unknown_variant_identity_observations=unknown_variant,
            history_status={"NOT_EVALUATED_BY_CATEGORICAL_GATE":refused})
    except Exception:
        return dict(version=VERSION,status="INCOMPLETE",reason="DIAGNOSTIC_UNAVAILABLE")
