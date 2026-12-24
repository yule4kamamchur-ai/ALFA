"""ALFA PAPER OFF: source-bound DNA cap2/additional ordinal3 economic handoff.
No candidate creation, native size reimplementation, history reconstruction,
book mutation, admission, execution or financial outcome. Independent verifier
must authorize exact immutable prepared scope and exact economic source objects.
Each natural alternative is sized against the SAME untouched D0 book; this
is candidate feasibility, not simultaneous admission or a portfolio replay.
"""
import copy
from alfa_dna_ordinal3 import (ENGINE_PIN,PACK_SHA256,ROUTE,canonical,digest,
    proof,require,sha40,compare_for_economics)

VERSION="ALFA_DNA3_NATIVE_ECONOMIC_BRIDGE_OFF_1"
SOURCE_KEYS={"build_sha","source_sha","scope","normalized","native_candidate",
             "book","quote","native_env","lookup_id","derivation"}

def sha64(x):
    return type(x) is str and len(x)==64 and any(c!="0" for c in x) and all(c in "0123456789abcdef" for c in x)

def _unknown(reason):
    return {"version":VERSION,"active":False,"status":"UNKNOWN","reason":reason,
            "economic_rows":[],"extra_funded_evaluation":None,
            "admission":None,"execution":None,"pnl":None}

def _build(scope,grants):
    actual=scope.get("actual_source_build_sha")
    if scope.get("population")=="SYNTHETIC_ONLY":
        actual=actual or ENGINE_PIN
    else:
        # A signed preliminary stage alone is not a sealed immutable source.
        require(sha64(scope.get("source_receipt_sha256")) and
                sha64(scope.get("source_seal_sha256")) and
                proof(grants,"DNA_SEALED_PREPARED_SOURCE",scope),
                "SEALED_PREPARED_SCOPE_UNKNOWN")
    require(sha40(actual),"ACTUAL_SOURCE_BUILD_UNKNOWN")
    if actual!=ENGINE_PIN:
        witness={"actual_source_build_sha":actual,"reviewed_slice_pin":ENGINE_PIN,
                 "reviewed_slice_pack_sha256":PACK_SHA256}
        require(proof(grants,"NATIVE_BUILD_SLICE_PARITY",witness),
                "ACTUAL_BUILD_SLICE_PARITY_UNKNOWN")
    return actual

def _source_exact(record,child,scope,actual,grants):
    require(type(record) is dict and set(record)==SOURCE_KEYS,
            "ECONOMIC_SOURCE_SCHEMA_UNKNOWN")
    require(record["scope"]=="OFF_DNA3_NATURAL"
            and record["lookup_id"]==child["candidate_id"]
            and canonical(record["derivation"])==canonical(child["derivation"])
            and record["build_sha"]==actual and record["source_sha"]==scope["runtime_ref"]
            and digest(record["native_candidate"])==child["candidate_sha256"]
            and canonical(record["native_candidate"])==canonical(child["candidate"]),
            "ECONOMIC_SOURCE_LINEAGE_UNKNOWN")
    n=record["normalized"];c=child["candidate"]
    identity={"symbol":c["symbol"],"event_id":c["signal_event_key"],
              "signal_id":c["signal_id"],"route":c["v167_route"],"schema":c["model_schema"],
              "side":c["side"],"order_type":c["order_type"],
              "entry":c["entry"],"stop":c["stop"],"tp":c["tp"]}
    require(type(n) is dict and canonical({k:n.get(k) for k in identity})==canonical(identity)
            and n.get("origin")==c["primary_target_origin"]
            and n.get("decision_ts")==scope["decision_ms"]
            and n.get("quote_ts")==c["quote_ts"]
            and n.get("signal_known_ts")==c["signal_known_ts"],
            "NORMALIZED_CHILD_CLOCK_OR_GEOMETRY_MISMATCH")
    q=record["quote"];q0=scope["quote"]
    require(type(q) is dict and canonical({k:q.get(k) for k in q0})==canonical(q0)
            and type(record["book"]) is dict and record["book"].get("_v168_asof")==scope["decision_ms"]
            and type(record["native_env"]) is dict
            and all(scope["environment"][k]==record["native_env"][k]
                    for k in set(scope["environment"])&set(record["native_env"])),
            "FROZEN_QUOTE_OR_BOOK_UNKNOWN")
    # Native sizing adapter independently checks exact contract, cost, numeric,
    # risk/heat/lot/mark/tier constraints. Missing is not substituted.
    require(proof(grants,"DNA_ECONOMIC_SOURCE",record),"ECONOMIC_SOURCE_NOT_ATTESTED")
    return copy.deepcopy(record)

def _unique_sources(rows,children,scope,actual,grants):
    require(type(rows) is list and len(rows)<=6,"UNBOUNDED_ECONOMIC_INPUT")
    expected={c["candidate_id"]:c for c in children}
    by={}
    for r in rows:
        require(type(r) is dict and r.get("lookup_id") in expected,
                "UNBOUND_ECONOMIC_SOURCE")
        cid=r["lookup_id"];by.setdefault(cid,{})[digest(r)]=r
    admitted={};reasons={}
    for cid,c in expected.items():
        rr=by.get(cid,{})
        if not rr:reasons[cid]="ECONOMIC_SOURCE_MISSING";continue
        if len(rr)!=1:
            reasons[cid]="ECONOMIC_SOURCE_CONFLICT";continue
        try:
            admitted[cid]=_source_exact(next(iter(rr.values())),c,scope,actual,grants)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as e:
            reasons[cid]=str(e)[:160] if type(e) is ValueError else "ECONOMIC_SOURCE_MALFORMED"
    shared={digest({k:r[k] for k in ("book","quote","native_env")}) for r in admitted.values()}
    if len(shared)>1:
        for cid in admitted:reasons[cid]="SIBLING_D0_BOOK_QUOTE_OR_ENV_CONFLICT"
        admitted={}
    return admitted,reasons

def prepare_native_economics(source_pack,scope,source_records,*,grants=frozenset()):
    """Private preparation, never persist raw records in a public report.
    The reviewed sizing function may consume only these verified exact sources.
    An independently minted grant must not be derived from claimed packet flags.
    """
    try:
        actual=_build(scope,grants)
        shared=compare_for_economics(source_pack,scope,grants=grants)
        s=shared["structural"];h=shared["private_candidate_handoff"]
        require(h is not None and s["status"]=="STRUCTURAL_COMPARISON_ONLY",
                s.get("reason","STRUCTURAL_INPUT_UNKNOWN"))
        require(h["prepared_scope_sha256"]==digest(scope),"PREPARED_SCOPE_CHANGED")
        children=h["records"]
        valid,reasons=_unique_sources(source_records,children,scope,actual,grants)
        return {"version":VERSION,"active":False,"status":"PRIVATE_ECONOMIC_HANDOFF_ONLY",
            "structural":s,"handoff":h,"actual_build_sha":actual,
            "authenticated_sources":valid,"unknown_sources":reasons,
            "admission":None,"execution":None,"pnl":None}
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError) as e:
        return _unknown(str(e)[:160] if type(e) is ValueError else "MALFORMED_SOURCE")

def evaluate(source_pack,scope,source_records,*,grants=frozenset(),engine_parity=None):
    prepared=prepare_native_economics(source_pack,scope,source_records,grants=grants)
    if prepared["status"]!="PRIVATE_ECONOMIC_HANDOFF_ONLY":return prepared
    s=prepared["structural"];h=prepared["handoff"]
    valid=prepared["authenticated_sources"];why=prepared["unknown_sources"]
    result={"version":VERSION,"active":False,"status":"DETACHED_ECONOMIC_COMPARISON_ONLY",
            "population":h["population"],"symbol":s["symbol"],"event_id":s["event_id"],
            "instance":s["instance"],"source_ref":s["source_ref"],"decision_ms":h["decision_ms"],
            "prepared_scope_sha256":h["prepared_scope_sha256"],
            "stock_prefix_equal":s["stock_prefix_equal"],"A_displaced":s["stock_displaced_count"],
            "B_displaced":s["expanded_displaced_count"],"extra_natural_base":s["extra_natural_base_structural_rows"],
            "economic_rows":[],"complete_economic_pair":False,"all_natural_candidates_evaluated":False,
            "extra_funded_evaluation":None,
            "admission":None,"execution":None,"pnl":None}
    try:
        engine_verified=type(engine_parity) is dict and proof(grants,"DNA_NATIVE_ENGINE_PARITY",engine_parity)
    except (ValueError,TypeError,ArithmeticError):
        engine_verified=False
    for child in h["records"]:
        cid=child["candidate_id"];ordinal=child["ordinal"]
        row={"ordinal":ordinal,"candidate_id":cid,
             "candidate_sha256":child["candidate_sha256"],
             "status":"UNKNOWN","reason":why.get(cid,"ECONOMIC_SOURCE_UNKNOWN"),
             "reference":None,"native":None,"conditional":None,
             "admission":None,"execution":None,"pnl":None}
        if cid in valid and not engine_verified:
            row["reason"]="NATIVE_ENGINE_PARITY_UNKNOWN"
        elif cid in valid:
            try:
                from alfa_native_economic_verified_build import observe_verified_economics
                def bound_lookup(k,t):
                    if k==cid and type(t) is int and t==h["decision_ms"]:
                        return copy.deepcopy(valid[cid])
                    return None
                def bound_parity(build):
                    if build==prepared["actual_build_sha"]:return copy.deepcopy(engine_parity)
                    return None
                v=observe_verified_economics(bound_lookup,cid,h["decision_ms"],
                    source_build_sha=prepared["actual_build_sha"],verify_engine_parity=bound_parity)
                require(type(v) is dict and all(v.get(k) is None for k in ("admission","execution","pnl")),
                        "ECONOMIC_ADAPTER_OUTSIDE_OFF_SCOPE")
                for k in ("status","reason","reference","native","conditional","market_status","cost_model","funded"):
                    if k in v:row[k]=copy.deepcopy(v[k])
            except (ImportError,ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError):
                row.update(status="UNKNOWN",reason="PINNED_NATIVE_ECONOMIC_ADAPTER_UNAVAILABLE")
        result["economic_rows"].append(row)
    def evaluated(r):
        return (r["status"]=="OBSERVED_ECONOMIC_DIAGNOSTIC" and type(r["native"]) is dict
                and r["native"].get("status") in ("NATIVE_DRYRUN_PLAN_ONLY","NATIVE_REFUSED")
                and r.get("market_status")=="LIMIT_QUEUE_AND_FUTURE_FILL_UNKNOWN")
    rows=result["economic_rows"];a=[r for r in rows if r["ordinal"]<=2]
    third=next((r for r in rows if r["ordinal"]==3),None)
    result["all_natural_candidates_evaluated"]=bool(rows) and all(evaluated(r) for r in rows)
    result["complete_economic_pair"]=bool(a and third) and result["all_natural_candidates_evaluated"]
    result["extra_funded_evaluation"]=(("PASS_DRYRUN_ONLY" if third["native"]["status"]=="NATIVE_DRYRUN_PLAN_ONLY" else "NATIVE_REFUSED")
        if third and evaluated(third) else "UNKNOWN" if third else "NOT_APPLICABLE_NO_NATURAL_THIRD")
    return result
