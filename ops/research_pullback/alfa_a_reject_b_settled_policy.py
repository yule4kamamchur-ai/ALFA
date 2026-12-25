"""OFF, read-only opportunity-policy supplement; the BOTH-settled evaluator is unchanged.
Trusted caller verifies immutable D0 enrollment, source frames, whole-event no-entry,
native B decision/guard and terminal ordering from real receipts before granting digests.
One checkpoint row per event; do not pass an unreviewed future receipt or infer an order.
A known policy non-entry contributes zero ONLY in the distinct A-no-entry/B-settled cohort.
"""
from collections import Counter
from alfa_paired_pullback_terminal_summary import (
    MAX_ROWS, STATES, canon, digest, proof, key, utc, observe, stats, decision, text, d,
)

VERSION = "ALFA_A_REJECT_B_SETTLED_POLICY_OFF_1"
B_POLICY = "ALFA_NATIVE_FUNDED_REPRICE_M1_1BAR_SHADOW_V1"
NATIVE_POLICY = "ALFA_PRIMARY_ADAPTIVE_LEVERAGE_1_10_V2"
B_REPORT = "ALFA_NATIVE_FUNDED_REPRICE_M1_1BAR_NATIVE_V2_OFF"
SIZE = ("qty","contracts","contract_size","step")
A_POLICY = "CURRENT_ALFA_PAPER_A"
REASONS = ("NET_TP_LT_10", "NET_RR_LT_1_93")
POPS = ("PAPER_RECEIPTS", "DETACHED_REPLAY", "SYNTHETIC_ONLY")
def ref(x):
    return type(x) is str and len(x)==40 and any(c!="0" for c in x) and all(c in "0123456789abcdef" for c in x)
def same(a,b):
    return canon(a)==canon(b)
def _counts(n):return type(n) is int and 0<=n<=1_000_000

def frame_coverage(frames,asof,grants=frozenset()):
    """Public predecision coverage only; raw/variant sums are NOT opportunity counts."""
    if type(frames) is not list or len(frames)>MAX_ROWS or not utc(asof):raise ValueError("UNBOUNDED_INPUT")
    groups={};invalid=0
    for f in frames:
        try:
            if not ref(f["source_sha"]) or not utc(f["source_asof"]) or f["source_asof"]>asof or f["policy"]!=B_POLICY:
                raise ValueError("SOURCE_UNKNOWN")
            if f["execution"] is not None or f["pnl"] is not None or not proof(grants,"PUBLIC_FRAME_COVERAGE",f):
                raise ValueError("UNBOUND_FRAME")
            o=f["observation"]; c=f["counts"]
            if (not all(_counts(o[k]) for k in ("raw","variants","pool","admitted","unknown_size"))
                or not all(_counts(c[k]) for k in ("NO_NATIVE_SIGNAL","UNKNOWN_GEOMETRY","UNKNOWN_NATIVE_FINAL_RECEIPT"))
                or o["unknown_size"]>7 or c["NO_NATIVE_SIGNAL"]>7
                or type(f["enrolled"]) is not list or type(f["pending"]) is not list):
                raise ValueError("BAD_COVERAGE")
            r=o["target_outcomes"]
            if type(r) is not dict or any(not text(k) or not _counts(v) for k,v in r.items()) or sum(r.values())!=o["variants"]:
                raise ValueError("BAD_TARGET_PARTITION")
            groups.setdefault(f["source_sha"],{})[digest(f)]=f
        except (ValueError,TypeError,KeyError,AttributeError):invalid+=1
    accepted=[next(iter(g.values())) for g in groups.values() if len(g)==1]
    counts=Counter();target=Counter()
    for f in accepted:
        counts.update({k:f["observation"][k] for k in ("raw","variants","pool","admitted","unknown_size")})
        counts["native_no_signal_slots"]+=f["counts"]["NO_NATIVE_SIGNAL"]
        counts["enrollment_record_rows"]+=len(f["enrolled"])
        counts["pending_record_rows"]+=len(f["pending"])
        target.update(f["observation"]["target_outcomes"])
    return dict(accepted_frames=len(accepted),rejected_frames=invalid,conflicting_frames=len(groups)-len(accepted),
                raw_nomination_rows=counts["raw"],variant_rows=counts["variants"],pool_rows=counts["pool"],
                admitted_rows=counts["admitted"],unknown_size_slots=counts["unknown_size"],native_no_signal_slots=counts["native_no_signal_slots"],
                enrolled_record_rows=counts["enrollment_record_rows"],pending_record_rows=counts["pending_record_rows"],
                distinct_upstream_event_ids=None,target_outcomes=dict(target),execution=None,pnl=None)

def frozen(r,asof,grants):
    """Enrollment attested before B decision, not a B candidate backfilled at D0."""
    e=r["enrollment"];s=r["selection"]
    if (e.get("version")!=VERSION or e.get("A_policy")!=A_POLICY or e.get("B_policy")!=B_POLICY
        or e.get("native_funded_policy")!=NATIVE_POLICY or e.get("A_status")!="REJECT"
        or e.get("A_reason") not in REASONS or e.get("all_nonmonetary_gates_pass") is not True
        or not ref(e.get("source")) or not ref(e.get("source_blob"))
        or not proof(grants,"D0_POLICY_ENROLLMENT",e)):return None
    fields=("instance","source","D0","A","population","basis_usdt","cost_policy","exit_policy")
    if not all(same(e[k],s[k]) for k in fields):return None
    d0=e["D0"];freeze=e["frozen_ms"]
    if not (utc(d0) and utc(freeze) and d0<=freeze<=asof and utc(e.get("native_expiry_ts")) and d0<e["native_expiry_ts"]):return None
    f=e["frozen_size"]
    if (e["A"]["order_type"]!="MARKET" or not all(d(f[k])>0 for k in (*SIZE,"tick"))
        or d(f["qty"])!=d(f["contracts"])*d(f["contract_size"]) or d(f["contracts"])%d(f["step"])!=0):return None
    k=key({**{k:e[k] for k in fields},"B":None})
    return k

def _a_no_entry(r,asof,grants,minimum_end):
    s=r["selection"];e=r["enrollment"];a=r.get("A");p=r.get("A_no_entry")
    if type(a) is not dict or type(p) is not dict:return False
    if observe(s,"A",a,asof,grants)[0]!="GATE_REJECT":return False
    g=decision(a.get("native_report"),"A")
    if (g is None or g.get("reason")!=e["A_reason"] or a["native_report"].get("version")!=B_REPORT
        or any(a.get(k) is not None for k in ("placement","fill","settlement"))):return False
    # Positive final decision and complete native event-ledger reconciliation,
    # NOT a missing public row, LIMIT expiry, touch, or no scanner.
    if (p.get("status")!="VERIFIED_FINAL_NO_ENTRY" or p.get("candidate_id")!=s["A"]["candidate_id"]
        or p.get("event_id")!=s["A"]["event_id"] or p.get("reason")!=e["A_reason"]
        or p.get("decision_ts")!=s["D0"] or p.get("coverage_start_ms")!=s["D0"]
        or p.get("ledger_scope")!="COMPLETE_NATIVE_EVENT" or not ref(p.get("ledger_ref"))
        or not ref(p.get("ledger_blob"))
        or any(type(p.get(k)) is not int or p[k]!=0 for k in ("placements","fills","settlements"))):return False
    end=p.get("coverage_end_ms");known=p.get("known_ms")
    # A native refusal is a final no-entry only through its full allowed lifetime,
    # even when B closes earlier. Before native expiry, absence remains UNKNOWN.
    if not (utc(end) and utc(known) and max(e["native_expiry_ts"],minimum_end)<=end<=known<=asof):return False
    return proof(grants,"A_FINAL_NO_ENTRY",{"enrollment":e,"A":a,"receipt":p})

def _b_native(r,asof,grants):
    """Independent current-native funded proof and ordered full close attestation.
    Reuses observe() for receipt identity, economics, quantity, clocks and costs;
    does not reimplement strategy, sizing, exits, or assume truth of caller flags.
    """
    s=r["selection"];e=r["enrollment"];b=r.get("B");p=r.get("B_policy_receipt")
    if type(b) is not dict or type(p) is not dict:return False
    f=b["fill"];z=b["settlement"];g=b["native_report"];q=b["funded"];a=e["A"];t=s["D0"];bt=s["B"]["decision_ts"]
    # The preregistered native M1 rule keeps exact original quantity/contract
    # units and uses first full M1 strictly after D0; verify decision/quote timing,
    # actual improved tick price, and exact native report's frozen size projection.
    # Actual bar, no-earlier-quote and protected-level path evidence is attested
    # by the independently executed native policy, not inferred here.
    end=(t//60000+2)*60000
    if not (end<q["quote"]["exchange_ts"]<=q["quote"]["received_ts"]<=bt<=min(e["native_expiry_ts"],t+300000)):
        return False
    if not all(d(q[k])==d(e["frozen_size"][k]) for k in SIZE):return False
    if (a["side"]*(d(a["entry"])-d(s["B"]["entry"]))<d(e["frozen_size"]["tick"])
        or any(d(v)%d(e["frozen_size"]["tick"])!=0 for v in (a["entry"],a["stop"],a["tp"],s["B"]["entry"]))):return False
    plan=g["B"]["funded_plan"];risk=d(plan["planned_loss"]);tp=d(plan["net_tp"])
    if (any(d(plan[k])!=d(q[k]) for k in ("qty","contracts")) or not (0<risk<=d(7.5) and tp>=10 and tp/risk>=d(1.93))
        or type(plan.get("selected_leverage")) is not int or not 1<=plan["selected_leverage"]<=10
        or not 0<d(plan.get("reserved_margin"))<=100):return False
    if (g.get("version")!=B_REPORT or p.get("version")!=B_POLICY or p.get("native_report_version")!=B_REPORT or p.get("native_funded_policy")!=NATIVE_POLICY
        or p.get("candidate_id")!=s["B"]["candidate_id"] or p.get("decision_ts")!=s["B"]["decision_ts"]
        or p.get("event_id")!=s["B"]["event_id"] or p.get("side")!=s["B"]["side"]
        or p.get("funded_digest")!=digest(b["funded"]) or p.get("fill_digest")!=digest(f)
        or p.get("settlement_digest")!=digest(z) or p.get("native_report_digest")!=digest(g)
        or p.get("admission_guard")!="VERIFIED_NATIVE_SLOT_MARGIN_RISK_COST"
        or p.get("exit_ordering")!="VERIFIED_NATIVE_TERMINAL_ORDER"
        or p.get("closure_reason") not in ("STOP","TP","BE","PROFIT_LOCK_STOP")
        or p.get("closed_ts")!=z["closed_ts"] or not ref(p.get("terminal_ref")) or not ref(p.get("terminal_blob"))
        or p.get("order_id")!=b["placement"]["order_id"] or p.get("settlement_id")!=z["settlement_id"]
        or not utc(p.get("known_ms")) or not z["label_available_ts"]<=p["known_ms"]<=asof):return False
    return proof(grants,"B_NATIVE_POLICY_TERMINAL",{"enrollment":e,"selection":s,"receipt":p})

def summarize_policy(rows,asof,grants=frozenset()):
    if type(rows) is not list or len(rows)>MAX_ROWS or not utc(asof):raise ValueError("UNBOUNDED_INPUT")
    groups={};invalid=0
    for r in rows:
        try:
            k=frozen(r,asof,grants)
            if k is None:raise ValueError("UNBOUND_D0")
            groups.setdefault(k,{})[digest(r)]=r
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):invalid+=1
    a_counts=Counter();b_counts=Counter();bench=[];all_settled=[];unaligned=0
    for group in groups.values():
        if len(group)!=1:continue
        r=next(iter(group.values()));s=r["selection"];e=r["enrollment"];b=s.get("B")
        a_ok=False;out=("UNKNOWN",None,None,None)
        try:
            # The D0 denominator persists even if B is absent/future/unbound.
            a_ok=_a_no_entry(r,asof,grants,s["D0"])
            if type(b) is dict and utc(b.get("decision_ts")) and e["frozen_ms"]<b["decision_ts"]<=asof and key(s) is not None and proof(grants,"FROZEN_SELECTION",s):
                br=r.get("B")
                if type(br) is dict and type(br.get("native_report")) is dict and br["native_report"].get("version")==B_REPORT:
                    out=observe(s,"B",br,asof,grants)
                # Alias detection includes any fully validated settlement from this cohort,
                # even if its A non-entry or extra native evidence subsequently fails.
                if out[0]=="SETTLED":
                    all_settled.append((s["population"],out))
                    if not _b_native(r,asof,grants):out=("UNKNOWN",None,None,None)
                elif out[0] not in STATES:out=("UNKNOWN",None,None,None)
            elif type(b) is dict and utc(b.get("decision_ts")) and b["decision_ts"]<=asof:unaligned+=1
            if out[0]=="SETTLED":
                close=r["B"]["settlement"]["closed_ts"]
                if a_ok and _a_no_entry(r,asof,grants,close):
                    bench.append((s["population"],out))
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):out=("UNKNOWN",None,None,None)
        a_counts["VERIFIED_NO_ENTRY" if a_ok else "UNKNOWN"]+=1
        b_counts[out[0]]+=1
    reuse=Counter((pop,i,x) for pop,o in all_settled for i,x in enumerate(o[3][1:]))
    good=[(pop,o) for pop,o in bench if all(reuse[(pop,i,x)]==1 for i,x in enumerate(o[3][1:]))]
    result={}
    for pop in POPS:
        q=[o for p,o in good if p==pop]
        result[pop]=dict(matched_policy_events=len(q),A_confirmed_no_entry=len(q),
                         A_policy_contribution_usdt=0 if q else None,A_trade_metrics=None,
                         B_settled_trade=stats(q),B_minus_A_policy_contribution_usdt=float(sum(o[1] for o in q)) if q else None)
    return dict(version=VERSION,active=False,unique_D0_events=len(groups),unbound_enrollment_rows=invalid,
                conflicting_events=sum(len(g)!=1 for g in groups.values()),unaligned_B_receipts=unaligned,
                A_coverage=dict(VERIFIED_NO_ENTRY=a_counts["VERIFIED_NO_ENTRY"],UNKNOWN=a_counts["UNKNOWN"]),
                B_coverage={k:b_counts[k] for k in STATES},alias_excluded=len(bench)-len(good),
                matched_policy_events=len(good),results_by_population=result)
