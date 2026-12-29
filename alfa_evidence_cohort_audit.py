"""OFF-only historical entry-cohort audit, no trading authority.

Never mutate, delete or relabel the stored ledger. Classify each observed
record from its persisted entry provenance; unknown/mixed evidence remains
visible but must not become a training label or a veto of a new profile.
The audit does NOT change EvidenceCache, admission, risk, exits, or history.
"""
from collections import defaultdict, Counter
import math
import os

FLAG="ALFA_EVIDENCE_COHORT_AUDIT_ENABLED"
VERSION="ALFA_ENTRY_COHORT_AUDIT_V1"
HF="HIGH_FREQ_PAPER_V1"
ICT="HIGH_FREQ_ICT_PAPER_V1"
ADAPTIVE="ADAPTIVE_BASELINE"
OLD_ADAPTIVE="ATLAS_INTRADAY_RECLAIM_1"
LEGACY="H1_LEGACY_ARCHIVE"
UNKNOWN="UNKNOWN_ARCHIVE"
PROFILES=(LEGACY,ADAPTIVE,HF,ICT,UNKNOWN)
ICT_ROUTES=("ICT_BREAKER_BLOCK","ICT_MITIGATION_BLOCK","ICT_REJECTION_BLOCK","ICT_FALSE_FLAG")
LEARN_QUALITY=("OBSERVED_M1",)
COMPLETE_FUND="FUNDING_SETTLED_RATE_MARK_PROXY"

def enabled():
    return os.getenv(FLAG,"false")=="true"

def _number(v):
    return type(v) in (int,float) and math.isfinite(v)

def _positive(v):
    return _number(v) and v>0

def _clock(v):
    return type(v) is int and v>0

def _route(r):
    a=r.get("route_name");b=r.get("v167_route")
    if a is not None and b is not None and a!=b:return None
    v=a or b
    return v if type(v) is str and v else None

def _order(r):
    a=r.get("order_type");b=r.get("route")
    if a in ("MARKET","LIMIT") and b in ("MARKET","LIMIT") and a!=b:return None
    v=a if a in ("MARKET","LIMIT") else b
    return v if v in ("MARKET","LIMIT") else None

def _placed(r):
    p=r.get("placed_ts") or r.get("opened_ts")
    return p if _clock(p) else None

def _known(v,p):
    return _clock(v) and p is not None and v<=p

def _unknown(reason):
    return {"profile":UNKNOWN,"evidence":"UNKNOWN","reason":reason,"learning_identity":False}

def _receipt_bound(r,receipt,p):
    """When only a geometry receipt is present, require its full row binding."""
    try:
        if not isinstance(receipt,dict) or p is None:return False
        if any(receipt.get(k)!=r.get(k) for k in ("symbol","side","entry","signal_event_key")):return False
        if receipt.get("order_type")!=_order(r):return False
        stop=r.get("initial_stop",r.get("stop"))
        return receipt.get("stop")==stop and _positive(stop) and _known(receipt.get("anchor_known"),p)
    except (AttributeError,TypeError,ValueError):return False

def classify(record):
    """Label only persisted provenance; do not infer from date/model name."""
    if not isinstance(record,dict):return _unknown("RECORD_UNKNOWN")
    r=record;profile=r.get("entry_profile");admission=r.get("atlas_admission_model")
    ent=r.get("v171_entry") or {};receipt=r.get("alfa_high_freq_geometry");placed=_placed(r)
    if not isinstance(ent,dict):return _unknown("ENTRY_PROVENANCE_MALFORMED")
    if receipt is not None and not isinstance(receipt,dict):return _unknown("RECEIPT_MALFORMED")
    marker=receipt.get("version") if isinstance(receipt,dict) else None
    if profile is not None and profile not in (HF,ICT,ADAPTIVE):
        return _unknown("UNRECOGNIZED_PROFILE_VERSION")
    if marker is not None and (marker not in (HF,ICT) or (profile is not None and profile!=marker)):
        return _unknown("PROFILE_RECEIPT_CONFLICT")
    if admission not in (None,"LEGACY_PAPER",OLD_ADAPTIVE):
        return _unknown("ADMISSION_MODEL_UNKNOWN")
    prior_h1=_positive(ent.get("h1_anchor")) and _known(ent.get("h1_known"),placed)
    hf_anchor=ent.get("anchor_tf")=="M15" and _positive(ent.get("anchor_price")) and _known(ent.get("anchor_known"),placed)
    route=_route(r)
    p=profile or marker
    if marker is not None and not _receipt_bound(r,receipt,placed):
        return _unknown('UNBOUND_PROFILE_RECEIPT')
    if p in (HF,ICT) and (admission==OLD_ADAPTIVE or prior_h1):
        return _unknown("CROSS_PROFILE_CONFLICT")
    if p==ADAPTIVE or (p is None and admission==OLD_ADAPTIVE):
        if marker is not None or admission=="LEGACY_PAPER":
            return _unknown("ADAPTIVE_RECEIPT_CONFLICT")
        return {"profile":ADAPTIVE,"evidence":"PERSISTED_ADAPTIVE_IDENTITY","reason":None,"learning_identity":True}
    if p==HF:
        if route in ICT_ROUTES:return _unknown("HF_ICT_ROUTE_CONFLICT")
        if profile!=HF and marker==HF and isinstance(receipt,dict):
            hf_anchor=(receipt.get("anchor_tf")=="M15" and _positive(receipt.get("anchor")) and _known(receipt.get("anchor_known"),placed))
        return {"profile":HF,"evidence":"PERSISTED_M15_PROVENANCE" if hf_anchor else "EXPLICIT_PROFILE_ONLY",
                "reason":None if hf_anchor else "ANCHOR_DETAIL_UNAVAILABLE","learning_identity":bool(hf_anchor)}
    if p==ICT:
        if route not in ICT_ROUTES:return _unknown("ICT_ROUTE_UNKNOWN")
        t=r.get("ict_tags");target=(t.get("target") if isinstance(t,dict) else None)
        proven=isinstance(target,dict) and target.get("target_authority")=="ICT_NATIVE_DETECTOR_SOURCE_V1"
        if not proven and isinstance(receipt,dict):
            target=receipt.get("target");proven=isinstance(target,dict) and target.get("target_authority")=="ICT_NATIVE_DETECTOR_SOURCE_V1"
        return {"profile":ICT,"evidence":"PERSISTED_NATIVE_ICT_TARGET" if proven else "EXPLICIT_PROFILE_ONLY",
                "reason":None if proven else "ICT_TARGET_PROVENANCE_UNAVAILABLE","learning_identity":bool(proven)}
    if hf_anchor:return _unknown("UNMARKED_M15_GEOMETRY")
    if prior_h1 and admission in (None,"LEGACY_PAPER"):
        # A structural H1 anchor is observable, but its exact old risk/TP
        # policy vintage usually is not. Audit only, no automatic hard prior.
        return {"profile":LEGACY,"evidence":"PERSISTED_H1_ANCHOR","reason":"LEGACY_POLICY_VINTAGE_UNRESOLVED",
                "learning_identity":False}
    return _unknown("ENTRY_PROFILE_UNAVAILABLE")

def cohort_key(record, source):
    """Audit key; no substitute for native acceptance or verified history."""
    label=classify(record);p=label["profile"]
    # An explicit future evidence-policy version belongs to its own stratum.
    # Unknown old values must stay unknown; no date-inferred version.
    return (source,p,str(record.get("evidence_cohort_version") or "POLICY_VERSION_UNRECORDED"),
            str(record.get("clean_profile") or "UNKNOWN"),
            str(record.get("geometry_policy") or "UNKNOWN"),
            str(record.get("alpha_exit_policy") or "UNKNOWN"),
            str(record.get("model_schema") or "UNKNOWN"),
            _route(record),_order(record),record.get("side"))

def _source_matches(r,source):
    # PAPER history rows omit 'source' in native persistence. This is
    # acceptable ONLY where the caller identified the PAPER history list.
    return r.get("source") in (None,source) if source=="PAPER" else r.get("source")=="SHADOW"

def _identity(r):
    s=r.get("symbol");i=r.get("trade_id") or r.get("signal_id")
    if type(s) is not str or not s or type(i) is not str or not i:return None
    return (s,i)

def _metric_rows(rows):
    """Use only observed units. A native Shadow closure can have R but no USD."""
    batches=defaultdict(float);closed=len(rows);wins=outcome_n=0;gp=gl=0.;usd_n=0
    gp_r=gl_r=0.;netr_n=manual=0
    for r in rows:
        u=r.get("net_usd");v=r.get("net_r")
        if _number(u):
            u=float(u);usd_n+=1;gp+=max(u,0.);gl+=max(-u,0.);batches[r["closed_ts"]]+=u
        if _number(v):
            v=float(v);netr_n+=1;gp_r+=max(v,0.);gl_r+=max(-v,0.)
        if _number(u) and _number(v) and ((u>0)!=(v>0) or (u<0)!=(v<0)):
            # Do not choose a winner from contradictory outcomes.
            pass
        elif _number(u) or _number(v):
            outcome_n+=1;wins+=(u if _number(u) else v)>0
        manual+=(r.get("close_origin")=="MANUAL" or r.get("reason")=="MANUAL_CLOSE")
    eq=peak=dd=0.
    for t in sorted(batches):
        eq+=batches[t];peak=max(peak,eq);dd=max(dd,peak-eq)
    usd_complete=closed>0 and usd_n==closed
    r_complete=closed>0 and netr_n==closed
    return {"closed":closed,"wins":wins if outcome_n==closed else None,
            "known_outcome_n":outcome_n,"win_rate":wins/closed if closed and outcome_n==closed else None,
            "usd_observed_n":usd_n,"r_observed_n":netr_n,
            "net_usd":round(gp-gl,8) if usd_complete else None,
            "pf":gp/gl if usd_complete and gl else None,
            "pf_r":gp_r/gl_r if r_complete and gl_r else None,
            "net_r":round(gp_r-gl_r,8) if r_complete else None,
            "realized_mdd_usd":round(dd,8) if usd_complete else None,"manual":manual}

def audit(paper_closed,shadow_closed,now,*,paper_unfilled=(),shadow_unfilled=(),force=None):
    """Read-only split of supplied native history/probe collections.

    Descriptive ledger metrics include manual and old rows as recorded,
    separated by profile+source. Learning preview is strictly labelled,
    chronological, cost-complete and de-duplicated; never a live veto.
    Missing provenance remains visible and is never rewritten.
    """
    base={"version":VERSION,"mode":"OFF","active_authority":False,"history_mutated":False}
    if not (enabled() if force is None else force is True):return base
    if not _clock(now):return {**base,"mode":"AUDIT_UNKNOWN","reason":"CLOCK_UNKNOWN"}
    groups=defaultdict(list);unfilled=Counter();invalid=Counter();labels=Counter();learning={}
    sources=(("PAPER",paper_closed,paper_unfilled),("SHADOW",shadow_closed,shadow_unfilled))
    for source,closed,misses in sources:
        seen=set();closed=list(closed)
        invalid[(source,"NONDICT_RECORD")]+=sum(not isinstance(v,dict) for v in closed)
        signatures=defaultdict(set)
        for v in closed:
            if not isinstance(v,dict) or not _source_matches(v,source):continue
            k=_identity(v)
            if k is not None:
                signatures[k].add(repr((classify(v),_route(v),_order(v),_placed(v),v.get("closed_ts"),
                    v.get("entry"),v.get("initial_stop"),v.get("net_usd"),v.get("net_r"),v.get("close_origin"),
                    v.get("reason"),v.get("cost_status"),v.get("quality"),v.get("evidence_cohort_version"),
                    v.get("clean_profile"),v.get("geometry_policy"),v.get("alpha_exit_policy"),v.get("model_schema"),
                    v.get("side"),v.get("signal_event_key"),v.get("signal_id"))))
        conflicts={k for k,vals in signatures.items() if len(vals)>1}
        for r in sorted((v for v in closed if isinstance(v,dict)),
                        key=lambda x:(x.get("closed_ts") if _clock(x.get("closed_ts")) else 10**30,str(x.get("trade_id") or x.get("signal_id") or ""))):
            label=classify(r);profile=label["profile"];labels[(source,profile,label["evidence"])]+=1
            if not _source_matches(r,source):
                invalid[(source,"SOURCE_MISMATCH")]+=1;continue
            k=_identity(r);end=r.get("closed_ts");placed=_placed(r)
            if k is None or not _clock(end) or end>=now or placed is None or placed>=end:
                invalid[(source,"LEDGER_METRIC_UNAVAILABLE")]+=1;continue
            if k in conflicts:
                invalid[(source,"CONFLICTING_TRADE_ID")]+=1;continue
            if k in seen:
                invalid[(source,"DUPLICATE_TRADE_ID")]+=1;continue
            seen.add(k)
            route=_route(r) or "UNKNOWN_ROUTE";order=_order(r) or "UNKNOWN_ORDER"
            groups[(source,profile,route,order)].append(r)
            if not _number(r.get("net_usd")):
                invalid[(source,"LEDGER_USD_UNAVAILABLE")]+=1
            if not _number(r.get("net_r")):
                invalid[(source,"LEDGER_R_UNAVAILABLE")]+=1
            event=r.get("signal_event_key")
            if (not label["learning_identity"] or r.get("close_origin")!="BOT" or r.get("reason")=="MANUAL_CLOSE"
                or r.get("cost_status")!=COMPLETE_FUND or r.get("quality") not in LEARN_QUALITY
                or not _number(r.get("net_r"))
                or (_number(r.get("net_usd")) and ((r["net_usd"]>0)!=(r["net_r"]>0) or (r["net_usd"]<0)!=(r["net_r"]<0)))
                or type(event) is not str or not event
                or type(r.get("side")) is not int or r.get("side") not in (-1,1) or route=="UNKNOWN_ROUTE" or order=="UNKNOWN_ORDER"
                or not r.get("model_schema") or not r.get("alpha_exit_policy")
                or not r.get("clean_profile") or not r.get("geometry_policy")
                or type(r.get("evidence_cohort_version")) is not str or not r["evidence_cohort_version"]):
                continue
            key=cohort_key(r,source)+(r["symbol"],event)
            sort=(placed,str(r.get("signal_id") or r.get("trade_id") or ""),end)
            if key not in learning or sort<learning[key][0]:learning[key]=(sort,r)
        miss_seen=set()
        for r in misses:
            if not isinstance(r,dict) or not _source_matches(r,source):
                invalid[(source,"UNFILLED_SOURCE_UNKNOWN")]+=1;continue
            label=classify(r);key=_identity(r);placed=_placed(r)
            if key is not None and placed is not None:key=key+(placed,)
            else:key=None
            t=r.get("ts")
            if key is None or not _clock(t) or t>=now or key in miss_seen:
                invalid[(source,"UNFILLED_ID_OR_CLOCK_UNKNOWN")]+=1;continue
            miss_seen.add(key);unfilled[(source,label["profile"],_route(r) or "UNKNOWN_ROUTE",_order(r) or "UNKNOWN_ORDER")]+=1
    by_profile=defaultdict(list)
    for (source,profile,route,order),rows in groups.items():by_profile[(source,profile)].extend(rows)
    by_key=Counter((k[0],k[1]) for k in learning)
    profile_rows=[]
    for source,_c,_m in sources:
        for profile in PROFILES:
            v=_metric_rows(by_profile[(source,profile)])
            profile_rows.append({"source":source,"profile":profile,**v,
                "unfilled":sum(n for k,n in unfilled.items() if k[:2]==(source,profile)),
                "learning_preview_n":by_key[(source,profile)]})
    detail=[]
    for key in sorted(set(groups)|set(unfilled)):
        source,profile,route,order=key
        detail.append({"source":source,"profile":profile,"route":route,"order":order,**_metric_rows(groups.get(key,[])),"unfilled":unfilled[key]})
    return {**base,"mode":"PASSIVE_AUDIT","policy":"NO_NATIVE_GATE_OR_RISK_EFFECT",
            "by_profile":profile_rows,"by_route_order":detail,
            "labels":[{"source":k[0],"profile":k[1],"evidence":k[2],"n":v} for k,v in sorted(labels.items())],
            "unavailable":[{"source":k[0],"reason":k[1],"n":v} for k,v in sorted(invalid.items()) if v],
            "learning_preview_scope":"STRICT_VERSIONED_NON_EXECUTING","active_authority":False}
