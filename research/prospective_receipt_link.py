"""Research-only prospective receipt *link*, not a capture or authority.

Reuses the existing private candidate V2 validator. No scanner, order, source
fetch, write, replay, label generation, or automatic probability caller. This
adapter checks structural identity and content addresses of an already
authorized private stage supplied by an independent verifier. It cannot
authenticate source objects or re-authorize a source capture. Public depth
gate observations are separately reported as gate-only, not fill or admission.
"""
from __future__ import annotations
import re
import alfa_candidate_receipts_v2 as v2
import alfa_market_receipt_provenance as market
from research.p1_thesis import _origin

VERSION="ALFA_OFF_PROSPECTIVE_RECEIPT_LINK_V1"
MAX_BYTES=24*1024*1024
REF_FIELDS={"repository_id","scope","venue","source_build","source_commit","source_run",
            "run_attempt","session_id","stage_sha256","decisions_sha256","market_provenance_sha256",
            "public_depth_report_sha256","source_verifier_id"}
ALWAYS_MISSING=("EXTERNAL_SOURCE_AUTHORITY","ACTUAL_ENTRY_ANCHOR_RECEIPT",
                "DETECTOR_RECOGNITION_CLOCK","MATCHING_ENGINE_BBO_EVENT_CLOCK",
                "CONFIRMED_EXECUTABLE_SIZE","FILL_OR_COVERED_EXPIRY",
                "FIXED_BARRIER_PATH_AND_PARTIAL_BAR_ORDER",
                "PRETERMINAL_MFE","COMPLETE_FIXED_POLICY_NET_COSTS",
                "FIRST_KNOWN_TERMINAL_LABEL_CLOCK")
POLICIES=("DEPTH_STANDARD_2000","DEPTH_FALLBACK_MARKET_3000","DEPTH_FALLBACK_LIMIT_3500")
def _sha(s,n=64):
    return type(s) is str and re.fullmatch("[0-9a-f]{%d}"%n,s) is not None and any(x!="0" for x in s)
def _time(x):
    return type(x) is int and 10**12<=x<10**13
def _name(s):
    return type(s) is str and 0<len(s)<=220
def _number(x):
    return type(x) in (int,float) and v2.scalar(x) is not None
def _bounded_hash(value):
    data=v2.encoded(value)
    if len(data)>MAX_BYTES:raise ValueError("RECEIPT_SOURCE_CAP")
    return v2.hashval(value)
def _need(ok):
    if not ok:raise ValueError("SOURCE_LINK_UNKNOWN")
def _unknown(reason):
    return dict(version=VERSION,status="UNKNOWN",reason=reason,
                eligibility_for_probability=False,probability_label=None,
                external_source_verification_required=True)

def public_depth_gate_only(report,variant_sha,nominal_ms,order):
    """Bounded public selected-gate proof link. This is not an external
    verifier or a price/fill reconstruction. Do not infer BBO from earlier
    ticker or derive actual creation time from nominal or duration alone.
    """
    unknown=dict(status="UNKNOWN",identity_namespace="CANDIDATE_V2_DEPTH_VARIANT_ID",
                 variant_sha256=variant_sha,actual_creation_checked_ms=None,
                 executable_bbo=None,matching_engine_event_ms=None,execution_confirmed=False)
    try:
        _need(type(report) is dict and report.get("version")=="ALFA_PRIMARY_FINAL_DEPTH_2000_V1"
              and report.get("status")=="OBSERVED" and _sha(variant_sha)
              and _time(nominal_ms) and order in ("MARKET","LIMIT"))
        rows=report["records"]
        _need(type(rows) is list and len(rows)<=64 and report.get("selected_without_pass")==0)
        hits=[r for r in rows if r.get("variant_sha256")==variant_sha and r.get("selected") is True]
        _need(len(hits)==1)
        p=hits[0]
        source,received,wall=(p.get(k) for k in ("source_ts","receive_ts","checked_ms"))
        _need(p["status"]=="PASS" and p.get("reason") is None and p["nominal_ms"]==nominal_ms
              and all(_time(x) for x in (source,received,wall))
              and source<=received<=wall and nominal_ms<=wall
              and type(p["age_ms"]) is int and p["age_ms"]==wall-source and _sha(p["snapshot_sha256"]))
        tag=p.get("depth_policy_tag","DEPTH_STANDARD_2000")
        _need(tag in POLICIES and (tag=="DEPTH_STANDARD_2000" or tag.endswith("_3000") and order=="MARKET" or tag.endswith("_3500") and order=="LIMIT"))
        out={**unknown,"status":"RECORDED_SELECTED_DEPTH_GATE_ONLY",
             "source_kind":p["source_kind"],"source_system_ms":source,"received_ms":received,
             "pre_creation_checked_ms":wall,"age_ms":p["age_ms"],"policy_tag":tag,
             "snapshot_sha256":p["snapshot_sha256"],"gate_receipt_sha256":v2.hashval(p)}
        cap={"DEPTH_STANDARD_2000":2000,"DEPTH_FALLBACK_MARKET_3000":3000,"DEPTH_FALLBACK_LIMIT_3500":3500}[tag]
        _need(p["age_ms"]<=cap)
        if p["version"]=="ALFA_PRIMARY_FINAL_DEPTH_2000_V1":
            _need(p["source_kind"]=="REST_SYSTEM" and received<=nominal_ms and tag=="DEPTH_STANDARD_2000")
            # Ordinary native check is final wall check; unlike JIT it has
            # no separately linked creation reread. Preserve semantics.
            out["ordinary_final_check_ms"]=wall
        elif p["version"]=="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1":
            t1=p["jit_decision_ms"]
            _need(p["source_kind"]=="REST_SYSTEM_JIT" and _time(t1) and nominal_ms<=received<=t1<=wall)
            out["jit_decision_ms"]=t1
            recheck=None
            if tag!="DEPTH_STANDARD_2000":
                recheck=p.get("fresh_bbo_recheck")
                _need(type(recheck) is dict and set(recheck)=={"version","variant_sha256","original_variant_sha256",
                          "source_ts","receive_ts","decision_ms","ticker_source_ts","snapshot_sha256","mark_sha256"}
                      and recheck["version"]=="ALFA_PR150_FRESH_BBO_RECHECK_V1"
                      and recheck["variant_sha256"]==variant_sha
                      and recheck["snapshot_sha256"]==p["snapshot_sha256"]
                      and _sha(recheck["original_variant_sha256"]) and _sha(recheck["mark_sha256"])
                      and (recheck["source_ts"],recheck["receive_ts"],recheck["decision_ms"])==(source,received,t1)
                      and _time(recheck["ticker_source_ts"]) and recheck["ticker_source_ts"]<=t1
                      and 0<=wall-recheck["ticker_source_ts"]<=2000
                      and 2000<t1-source<=cap and t1//60000==wall//60000)
                # The public receipt has mark digest, not the mark payload;
                # native origin/sizing and market predicates are not proven.
                out["fallback_recheck_status"]="STRUCTURALLY_LINKED_MARK_NOT_INDEPENDENTLY_VERIFIED"
            jit=report.get("jit_records",[])
            _need(type(jit) is list and len(jit)<=64)
            linked=[x for x in jit if x.get("variant_sha256")==variant_sha and x.get("selected") is True]
            if len(linked)!=1:return out
            j=linked[0]
            _need(j.get("status")=="PASS" and j.get("order_type")==order and j.get("depth_policy_tag")==tag)
            tr=j.get("trade_refresh")
            if isinstance(tr,dict) and tr.get("final_status")=="PASS":
                creation=tr.get("creation_checked_ms")
                _need(_time(creation) and wall<=creation and tr.get("decision_ms")==t1
                      and tr.get("checked_ms")==wall and type(tr.get("creation_depth_age_ms")) is int
                      and tr.get("creation_depth_age_ms")==creation-source<=cap)
                # Require at least one common tape digest, not just two
                # otherwise unrelated records with the same variant identity.
                p_tr=p.get("trade_refresh") or {}
                bound=0
                for k in ("snapshot_sha256","raw_response_sha256"):
                    if p_tr.get(k) is not None:
                        _need(tr.get(k)==p_tr[k] and _sha(tr[k]))
                        bound+=1
                if recheck is not None:
                    _need(creation//60000==t1//60000 and 0<=creation-recheck["ticker_source_ts"]<=2000)
                if bound:out["actual_creation_checked_ms"]=creation
        else:return unknown
        # Final BBO is available only when *exact* ALT snapshot was persisted
        # and binds the matching digest; even then not executable size.
        snap=p.get("alt_snapshot")
        if snap is not None and p["version"]=="ALFA_PRIMARY_FINAL_DEPTH_JIT_V1":
            _need(type(snap) is list and len(snap)==8 and snap[1]==source and snap[2]==received
                  and _name(snap[0]) and _number(snap[3]) and _number(snap[4])
                  and 0<snap[3]<snap[4] and v2.hashval(snap)==p["snapshot_sha256"])
            out["displayed_bbo"]={"symbol":snap[0],"bid":snap[3],"ask":snap[4],
                                  "meaning":"REST_DISPLAYED_SNAPSHOT_NOT_EVENT_OR_FILL"}
        return out
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
        return unknown

def _pre_ref(market_prov,tid,row,ref,bar):
    unknown=dict(status="UNKNOWN",nominal_origin=None,nominal_known_ms=None,actual_known_ms=None,
                 target_source_status="UNKNOWN",target_source_id=None)
    try:
        e=market_prov["target_pre_ref_v1"]
        _need(e.get("version")=="ALFA_PRIVATE_TARGET_PRE_REF_V1" and e.get("status")=="OBSERVED_TARGET_SOURCE_OBJECTS"
              and e["source_build"]==ref["source_build"] and e["source_run"]==ref["source_run"])
        x=e["rows"][tid]
        _need(x["actual_target_id"]==tid and x["actual_variant_id"]==row["variant_id"]
              and x["actual_binding_status"]=="BOUND_ACTUAL_NATIVE_TARGET"
              and x["native_identity"]==row["identity"] and x["frozen"]==row["frozen"]
              and x["native_asof"]==row["funded"]["asof"] and _sha(x["row_sha256"])
              and market.sha({k:v for k,v in x.items() if k!="row_sha256"})==x["row_sha256"])
        pre=market._clock(x["pre_reference_clock"]);actual=market._clock(x["actual_target_clock"])
        _need(market._ordered(market._clock(bar["capture_started"]),pre) and market._ordered(pre,actual)
              and market._ordered(actual,market._clock(bar["targets"][tid]["target_known"]))
              and market._ordered(market._clock(bar["targets"][tid]["target_known"]),market._clock(bar["capture_finished"])))
        out={**unknown,"status":"BOUND_PRE_REFERENCE_FIELDS_NOT_ENTRY_PROOF",
             "target_pre_ref_sha256":x["row_sha256"],"target_assembly_wall_ms":actual[0]}
        anchors=x["native_anchor_fields"]
        i=row["identity"]
        p={"side":i["side"],"entry":i["entry"],"initial_stop":i["stop"],"v167_route":i["v167_route"],
           "v171_entry":anchors.get("v171_entry"),"v1686_zone":anchors.get("v1686_zone")}
        try:
            level,known,kind=_origin(p,x["native_asof"])
            out.update(nominal_origin={"level":level,"kind":kind},nominal_known_ms=known)
        except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
            pass
        # Target source may be independently observed even when entry-anchor
        # receipt is missing. Never promote one source as proof of the other.
        sid=x.get("target_source_id")
        if x.get("target_source_status")=="OBSERVED_SOURCE_FIELDS_ONLY" and _sha(sid):
            source=e["origins"][sid]
            _need(market.sha(source)==sid and source["symbol"]==i["symbol"]
                  and _sha(source["source_id"])
                  and market.sha({k:v for k,v in source.items() if k!="source_id"})==source["source_id"]
                  and type(source["input_receipt_ids"]) is list and bool(source["input_receipt_ids"])
                  and len(set(source["input_receipt_ids"]))==len(source["input_receipt_ids"])
                  and all(_sha(t) and t in bar["records"] for t in source["input_receipt_ids"]))
            clk=market._clock(source["observed_clock"])
            known=market._clock(source["input_known_clock"])
            decode=market._clock(source["input_decode_receipt_clock"])
            _need(market._ordered(decode,known) and market._ordered(known,clk) and market._ordered(clk,pre)
                  and all(bar["records"][t]["symbol"]==i["symbol"]
                          and market.sha(bar["records"][t])==t
                          and market.STEPS.get(bar["records"][t]["tf"])==source["step"]
                          and type(bar["records"][t]["open_ms"]) is int
                          and bar["records"][t]["open_ms"]%source["step"]==0
                          and bar["records"][t]["open_ms"]+source["step"]<=market._clock(bar["records"][t]["known"])[0]
                          and market._ordered(market._clock(bar["records"][t]["known"]),known)
                          for t in source["input_receipt_ids"])
                  and _time(source["confirmed_ms"]) and source["confirmed_ms"]<=min(clk[0],x["native_asof"])
                  and source["source_kind"] in ("OPPOSING_ZONE","CONFIRMED_SWING")
                  and type(source["step"]) is int and source["step"] in market.STEPS.values()
                  and _number(source["native_level"]) and source["native_level"]>0
                  and i["side"]*(source["native_level"]-i["entry"])>0)
            if source["source_kind"]=="OPPOSING_ZONE":
                z=source.get("zone")
                _need(type(z) is dict and source.get("side")==z.get("side")==-i["side"]
                      and all(_number(z.get(k)) and z[k]>0 for k in ("low","high"))
                      and z["low"]<=z["high"] and source["native_level"]==z["low" if z["side"]==-1 else "high"])
            out.update(target_source_status="LINKED_SOURCE_FIELDS_ONLY",target_source_id=source["source_id"],
                       target_source_kind=source["source_kind"],target_level=source["native_level"],
                       target_nominal_known_ms=source["confirmed_ms"],target_observed_wall_ms=clk[0])
        return out
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
        return unknown

def link(decisions,market_prov,depth_report,source_ref,target_id):
    """Rejoin compact references from one immutable authorized V2 stage.
    Caller supplies externally verified source reference and actual stage
    objects. Matching digest is an integrity check, never attestation.
    """
    try:
        _need(type(source_ref) is dict and set(source_ref)==REF_FIELDS
              and source_ref["repository_id"]==1503999681
              and source_ref["scope"]=="NATIVE_PAPER_PRIVATE" and source_ref["venue"]=="MEXC_FUTURES"
              and type(source_ref["source_run"]) is int and source_ref["source_run"]>0
              and type(source_ref["run_attempt"]) is int and source_ref["run_attempt"]==1
              and _name(source_ref["session_id"]) and _name(source_ref["source_verifier_id"])
              and all(_sha(source_ref[k],40) for k in ("source_build","source_commit"))
              and all(_sha(source_ref[k]) for k in ("stage_sha256","decisions_sha256","market_provenance_sha256","public_depth_report_sha256")))
        _need(_bounded_hash(decisions)==source_ref["decisions_sha256"]
              and _bounded_hash(market_prov)==source_ref["market_provenance_sha256"]
              and _bounded_hash(depth_report)==source_ref["public_depth_report_sha256"])
        _need(decisions["version"]=="ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2"
              and decisions["ordinary_run"]==source_ref["source_run"]
              and _time(decisions["asof_ts"]))
        extra=decisions["candidate_receipts"];rows=extra["rows"];targets=decisions["targets"]
        _need(extra["version"]==v2.VERSION and extra["status"]=="OBSERVED"
              and v2.validate(rows,targets,decisions["asof_ts"]) is True)
        hits=[r for r in rows if r["target_id"]==target_id]
        _need(len(hits)==1)
        r=hits[0];i=r["identity"]
        _need(_sha(r["variant_id"]) and r["frozen"] is not None and _name(r["event_id"]))
        bar=market_prov.get("bar_receipts_v1")
        target_assembly=None
        if (type(bar) is dict and bar.get("version")==market.VERSION
                and bar.get("source_build")==source_ref["source_build"]
                and bar.get("source_run")==source_ref["source_run"]
                and bar.get("native_asof")==decisions["asof_ts"]):
            t=bar.get("targets",{}).get(target_id)
            if type(t) is dict and t.get("symbol")==i["symbol"]:
                known=market._clock(t["target_known"])
                _need(market._ordered(market._clock(bar["capture_started"]),known)
                      and market._ordered(known,market._clock(bar["capture_finished"])))
                target_assembly=known[0]
        origin=_pre_ref(market_prov,target_id,r,source_ref,bar) if target_assembly is not None else dict(status="UNKNOWN",nominal_origin=None,actual_known_ms=None,target_source_status="UNKNOWN")
        gate=public_depth_gate_only(depth_report,r["variant_id"],decisions["asof_ts"],i["order_type"])
        if gate.get("displayed_bbo") is not None:
            _need(gate["displayed_bbo"]["symbol"]==i["symbol"])
        if gate.get("policy_tag") in POLICIES[1:]:
            _need(r["source"]["primary_target_origin"] in ("NATIVE_BASE","NATIVE_DETECTOR"))
            gate["fallback_origin"]="RECORDED_NATIVE_ORIGIN_FIELD_ONLY"
        if target_assembly is not None and gate.get("pre_creation_checked_ms") is not None:
            _need(target_assembly<=gate["pre_creation_checked_ms"])
        funded=r["funded"]
        required_money=("net_tp","planned_loss","net_rr","leverage","qty","contracts","step","contract_size",
                        "notional","entry_fee","exit_fee","entry_slip","exit_slip","spread","funding_rate",
                        "funding_reserve","loss_cost_per_unit","gain_cost_per_unit")
        money={k:funded[k] for k in ("net_tp","planned_loss","net_rr","leverage","scope","step_source")}
        money["missing_fields"]=[k for k in required_money if funded[k] is None]
        money["status"]=("NOT_EVALUATED" if funded["phase"]!="ACTUAL_FINAL" else
                         "RECORDED_PARTIAL_PLANNED_ECONOMICS" if money["missing_fields"] else
                         "RECORDED_PLANNED_ECONOMICS_ONLY")
        placement=r["placement"]
        execution=dict(status="RECORDED_NATIVE_PLACEMENT_NOT_FILL" if r["outcome"]=="ADMITTED" else "NOT_EVALUATED",
                       phase=placement["phase"],nominal_placed_ms=placement["placed_ts"],
                       opened_ms=placement["opened_ts"],fixed_barrier_label=None,terminal=None)
        miss=list(ALWAYS_MISSING)
        if target_assembly is None:miss.append("ACTUAL_TARGET_ASSEMBLY_CLOCK")
        if origin.get("nominal_origin") is None:miss.append("NOMINAL_ENTRY_ORIGIN")
        if origin.get("target_source_status")!="LINKED_SOURCE_FIELDS_ONLY":miss.append("TARGET_LEVEL_SOURCE_RECEIPT")
        if gate["status"]=="UNKNOWN":miss.append("FINAL_DEPTH_GATE")
        if gate.get("actual_creation_checked_ms") is None:miss.append("DISTINCT_FINAL_CREATION_WALL")
        if gate.get("displayed_bbo") is None:miss.append("FINAL_DISPLAYED_BBO")
        if money["status"]!="RECORDED_PLANNED_ECONOMICS_ONLY":miss.append("COMPLETE_ACTUAL_FINAL_PLANNED_ECONOMICS")
        event=v2.hashval([source_ref["scope"],source_ref["venue"],source_ref["session_id"],i["symbol"],i["side"],r["event_id"]])
        return dict(version=VERSION,status="STRUCTURAL_LINK_ONLY",source_ref=dict(source_ref),
                    event_sha256=event,event_namespace="SCOPE_VENUE_SESSION_NATIVE_EVENT_KEY",
                    variant_sha256=r["variant_id"],variant_namespace="CANDIDATE_V2_DEPTH_VARIANT_ID",
                    target_id=target_id,candidate_receipt_sha256=v2.hashval(r),
                    symbol=i["symbol"],side=i["side"],order_type=i["order_type"],route=i["v167_route"],
                    model=i["model_schema"],geometry={k:i[k] for k in ("entry","stop","tp")},
                    frozen_sha256=v2.hashval(r["frozen"]),primary_target_origin=r["source"]["primary_target_origin"],
                    target_kind=r["source"]["target_kind"],nominal_asof_ms=decisions["asof_ts"],
                    nominal_signal_known_ms=r["source"]["signal_known_ts"],actual_target_assembly_wall_ms=target_assembly,
                    origin=origin,planned_economics=money,recorded_outcome=r["outcome"],stages=list(r["stages"]),
                    depth_gate=gate,execution=execution,missing_fields=miss,
                    eligibility_for_probability=False,probability_label=None,external_source_verification_required=True)
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError):
        return _unknown("SOURCE_LINK_UNKNOWN")
