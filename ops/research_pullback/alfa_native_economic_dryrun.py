"""OFF-only native natural-candidate economic dry-run, no orders or fills.

Authenticates exact same-decision native candidate/portfolio/market via keyed
lookup supplied by an independently verified source loader. For NATIVE_* use
the actual current production size() on detached copies; retain ALL native
gates. For ALTERNATIVE_* keep its actual native rejection and calculate only an
explicit conditional monetary envelope using pure native cost/contract/tier
primitives. No target relabel, no history or live ledger mutation.
"""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING
import hashlib, math, os
from alfa_native_abcd_prospective import identity, number, clock, equal
from alfa_native_authoritative_recompute import pinned_engine, _identity_bound, ENV_KEYS, KNOWN_REFUSALS, canonical

VERSION="ALFA_NATIVE_ECONOMIC_DRYRUN_OFF_1"
ORIGINS=("NATIVE_BASE","NATIVE_DETECTOR","ALTERNATIVE_BASE","ALTERNATIVE_EXT")
SCOPES=("ACTUAL_NATIVE_RECEIPT","OFF_DNA3_NATURAL","OFF_ALT_HORIZON")
GOALS=(10,15,20)
def unknown(why):return dict(version=VERSION,status="UNKNOWN",reason=why,native=None,reference=None,conditional=None,execution=None,pnl=None,admission=None)
def dec(x):
    if not number(x):raise ValueError("NONFINITE")
    return Decimal(str(x))
def ceil_step(n,step):
    return float((dec(n)/dec(step)).to_integral_value(rounding=ROUND_CEILING)*dec(step))

def _receipt(native,source,cid,now,build):
    if type(source) is not dict or set(source)!={"build_sha","source_sha","scope","lookup_id","derivation","normalized","native_candidate","book","quote","native_env"}:
        raise ValueError("SOURCE_SCHEMA_UNKNOWN")
    if source["build_sha"]!=build or source["scope"] not in SCOPES or type(source["source_sha"]) is not str or len(source["source_sha"])!=40 or any(ch not in "0123456789abcdef" for ch in source["source_sha"]):
        raise ValueError("SOURCE_BUILD_UNKNOWN")
    if source["native_env"]!={k:os.getenv(k) for k in ENV_KEYS}:raise ValueError("NATIVE_ENV_UNKNOWN")
    c=source["normalized"]; n=source["native_candidate"]; b=source["book"]; q=source["quote"]
    if not identity(c) or source["lookup_id"]!=cid or c["decision_ts"]!=now or not clock(now) or not _identity_bound(c,n) or b["_v168_asof"]!=now:
        raise ValueError("SOURCE_IDENTITY_CLOCK_UNKNOWN")
    if source["scope"]=="OFF_DNA3_NATURAL":
        d=source["derivation"]
        if type(d) is not dict or set(d)!={"prepared_scope_sha256","ordinal","tagged_full_candidate_sha256"} or type(d["ordinal"]) is not int or not 1<=d["ordinal"]<=3 or type(d["prepared_scope_sha256"]) is not str or len(d["prepared_scope_sha256"])!=64 or any(x not in "0123456789abcdef" for x in d["prepared_scope_sha256"]):raise ValueError("DERIVED_SCOPE_UNKNOWN")
        if d["tagged_full_candidate_sha256"]!=hashlib.sha256(canonical(n).encode()).hexdigest() or cid!="DNA3:"+hashlib.sha256(canonical(d).encode()).hexdigest():raise ValueError("DERIVED_IDENTITY_MISMATCH")
    elif source["derivation"] is not None or c["candidate_id"]!=cid:raise ValueError("NATIVE_IDENTITY_MISMATCH")
    if c["origin"] not in ORIGINS or n[native.PRIMARY_TARGET_FROZEN]!=[n.get(k) for k in native.PRIMARY_TARGET_ID_FIELDS]:
        raise ValueError("NATIVE_TARGET_FREEZE_UNKNOWN")
    if c["origin"] in ("NATIVE_BASE","NATIVE_DETECTOR") and native._primary_target_origin_reason(n,required=True) is not None:
        raise ValueError("NATIVE_ORIGIN_UNKNOWN")
    if c["origin"].startswith("ALTERNATIVE_") and native._primary_target_origin_reason(n,required=True)!="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN":
        raise ValueError("ALT_NATIVE_GUARD_CHANGED")
    if not native._primary_budget_enabled() or native.candidate_v2.enabled():raise ValueError("PRIMARY_CONTEXT_UNKNOWN")
    if n.get("target_kind")=="SMC_PLACEHOLDER" or n.get("v177_two_step_limit"):raise ValueError("UNFROZEN_GEOMETRY")
    if not native._primary_native_cost_known(n) or not number(n.get("funding_rate")):raise ValueError("NATIVE_COST_UNKNOWN")
    if not all(number(n.get(k)) and n[k]>0 for k in ("entry","stop","tp","risk","tick")) or n["side"] not in (-1,1):
        raise ValueError("GEOMETRY_UNKNOWN")
    e,sl,tp,side=n["entry"],n["stop"],n["tp"],n["side"]
    if not equal(n["risk"],side*(e-sl)) or side*(tp-e)<=0 or not all(dec(n[k])%dec(n["tick"])==0 for k in ("entry","stop","tp")):
        raise ValueError("GEOMETRY_UNKNOWN")
    if type(q) is not dict or set(q)!={"symbol","exchange_ts","received_ts","bid","ask","available_contracts","size_source"} or q["symbol"]!=n["symbol"] or not all(clock(q[k]) for k in ("exchange_ts","received_ts")) or not clock(c["signal_known_ts"]) or q["exchange_ts"]!=c["quote_ts"] or not c["signal_known_ts"]<=q["exchange_ts"]<=q["received_ts"]<=now or now-q["exchange_ts"]>60000:
        raise ValueError("QUOTE_CLOCK_UNKNOWN")
    if not all(number(q.get(k)) and q[k]>0 and equal(q[k],n.get(k)) for k in ("bid","ask")) or q["bid"]>q["ask"]:
        raise ValueError("QUOTE_UNKNOWN")
    if n["order_type"]=="MARKET":
        from decimal import ROUND_FLOOR
        step=dec(n["tick"]); px=dec(q["ask"] if side==1 else q["bid"])
        px=(px/step).to_integral_value(rounding=ROUND_CEILING if side==1 else ROUND_FLOOR)*step
        if px!=dec(e):raise ValueError("MARKET_ENTRY_QUOTE_MISMATCH")
    m=n["liquidation_mark"];meta=n["liquidation_metadata"]
    if m["exchange_ts"]!=q["exchange_ts"] or m["received_ts"]!=q["received_ts"] or not all(equal(m[k],q[k]) for k in ("bid","ask")) or meta["fields"]["symbol"]!=n["symbol"]:
        raise ValueError("TIER_MARK_SOURCE_UNKNOWN")
    spec=n["contract_spec"]
    for nk,mk in (("contractSize","contractSize"),("volUnit","volUnit"),("minVol","minVol"),("maxVol","maxVol"),("maxLeverage","maxLeverage")):
        if Decimal(str(spec[nk]))!=Decimal(str(meta["fields"][mk])):raise ValueError("CONTRACT_SOURCE_MISMATCH")
    size_known=q["size_source"]=="NATIVE_EXECUTABLE_CONTRACTS" and number(q["available_contracts"]) and q["available_contracts"]>0
    # LIMIT BBO quantity at another price never represents passive execution
    # at the proposed entry. Even exact depth would not establish queue/fill.
    return c,n,b,q,size_known

def _book(native,n,b,now):
    cap=native.budget(b,primary=True); used,nom,margin=native.reservations(b,now); slots=native.risk_slots(b,now,cap)
    vals=(cap["deposit_usdt"],cap["balance_usdt"],cap["equity_usdt"],cap["risk_usd"],cap["notional_usd"],used,nom,margin,cap["risk_scale"])
    if not all(number(x) for x in vals) or not all(x>=0 for x in (cap["deposit_usdt"],used,nom,margin)) or not 1<=cap["risk_scale"]<=3:
        raise ValueError("FUNDED_BOOK_UNKNOWN")
    if not equal(cap["deposit_usdt"],max(0.,min(cap["balance_usdt"],cap["equity_usdt"]))) or not equal(cap["risk_usd"],min(15.,cap["deposit_usdt"])) or not equal(cap["notional_usd"],10.*cap["deposit_usdt"]):raise ValueError("FUNDED_POLICY_UNKNOWN")
    if used>cap["risk_usd"] or margin>cap["deposit_usdt"] or nom>cap["notional_usd"] or not 0<=slots["unprotected_count"]<=2 or not 0<=slots["free_slots"]<=2:raise ValueError("BOOK_OVER_CAP")
    heat_n,heat_m=native.side_heat(n,b)
    if not number(heat_n) or heat_n<0 or not number(heat_m) or not 0<=heat_m<=1:raise ValueError("SIDE_HEAT_UNKNOWN")
    active=native.positions(b)
    same_symbol=any(x["symbol"]==n["symbol"] for x in active)
    return cap,used,nom,margin,slots,heat_m,same_symbol

def _costs(native,n):
    e,sl,tp,s=n["entry"],n["stop"],n["tp"],n["side"]
    f=native.funding_rate_reserve(n); cs=native.price_cost(n,sl,f);ct=native.price_cost(n,tp,f)
    if not all(number(x) and x>=0 for x in (f,cs,ct)):raise ValueError("COST_UNKNOWN")
    loss=s*(e-sl)+cs; gain=s*(tp-e)-ct
    if loss<=0:raise ValueError("LOSS_UNKNOWN")
    return f,cs,ct,loss,gain

def _reference(native,n,cap,cs,gain):
    """Reconstruct the unchanged REF diagnostic from native pure lot sizing.
    This is not a funded plan or a replacement for the primary size() gate.
    """
    e,sl=n["entry"],n["stop"];spec=n["contract_spec"];rc=min(native.REFERENCE_BALANCE,cap["deposit_usdt"])
    rlev=min(native.MAX_LEVERAGE,float(spec["maxLeverage"]))
    nb=min(native.MAX_LEVERAGE*rc,rc/(1/rlev+cs/e))
    z,why=native.contract_size(e,sl,min(native.REFERENCE_MAX_RISK,cap["risk_usd"],rc),nb,cs/(e+sl),spec,require_contract=True,min_risk_budget=0.)
    if z is None:return dict(status="UNKNOWN",reason=why),None
    planned=z["reserve_usd"];net=z["qty"]*gain;why=None
    if not 0<planned<=native.REFERENCE_MAX_RISK+1e-8:why="V168_RISK_OVER_5"
    elif n.get("v171_runner") and net<native.dna.minimum_tp(n)-1e-8:why="V171_NET_TP_LT_8" if native.dna.asset_class(n["symbol"])=="ALT" else "V168_NET_TP_LT_7"
    elif n.get("v171_runner") and native.dna.full_risk_required(n) and planned<native.dna.RISK_TARGET-1e-8:why="V171_FULL_RISK_UNAVAILABLE"
    elif net<native.REFERENCE_MIN_TP-1e-8:why="V168_NET_TP_LT_7"
    return dict(status="REJECT" if why else "PASS",reason=why,contracts=z["contracts"],qty=z["qty"],net_tp=net,planned_loss=planned,net_rr=net/planned,leverage=rlev),z

def _ranges(n,z,gain,loss):
    """Quantized necessary ranges below a known economic ceiling. Not a
    recommendation to shrink native quantity; no liquidation/fill inferred.
    """
    from mexc_portfolio_intelligence import MIN_NOTIONAL
    step=z["contract_step"];units=z["contract_size"];minimum=z["min_contracts"]
    out={}
    for target in GOALS:
        if gain<=0 or gain/loss<1.93:
            out[str(target)]=None;continue
        qmin=ceil_step(max(minimum,target/(gain*units),MIN_NOTIONAL/(n["entry"]*units)),step)
        out[str(target)]=[qmin,z["contracts"]] if qmin<=z["contracts"]+1e-8 else None
    return out

def _envelope(native,n,book_info,ref,f,cs,ct,loss,gain,now):
    """ALTERNATIVE and early-refusal economics ONLY. Native horizon/reference
    refusal remains intact. We do not invoke production admission with a
    rewritten target. Use native pure cost/contract/liq primitives and bound
    each L under actual portfolio constraints. No smaller-tier retry here:
    if the maximum fails tier proof, the safe lower range is UNKNOWN.
    """
    cap,used,nom,margin,slots,heat,same=book_info
    if same or slots["free_slots"]<=0 or heat<=0:return dict(status="BLOCKED_PORTFOLIO",plans=[])
    e,sl=n["entry"],n["stop"];spec=n["contract_spec"];d=n["risk"]
    if d<max(native.stop_floor(n)*e,2*n["tick"])-1e-8:return dict(status="BLOCKED_GEOMETRY",plans=[])
    rr=n["side"]*(n["tp"]-e)/d
    if rr<1.8-1e-8 or (rr>native.MAX_RR+1e-8 and not (n.get("target_kind") in ("V1684_CONFIRMED_ZONE","V1688_MEASURED_MOVE") and n.get("model_schema") in native.SCHEMAS and str(n["model_schema"]).startswith(("MEXC_V1684_","MEXC_V171_",native.dna.SCHEMA_PREFIX)))):
        return dict(status="BLOCKED_GEOMETRY",plans=[])
    allocation=min(native.PRIMARY_ADAPTIVE_MARGIN,max(0.,cap["deposit_usdt"]-margin))
    risk_limit=min(native.TRADE_RISK,max(0.,cap["risk_usd"]-used))
    if allocation<=0 or risk_limit<=0:return dict(status="BLOCKED_PORTFOLIO",plans=[])
    if ref is None:return dict(status="REFERENCE_UNKNOWN",plans=[])
    m=float(spec["maxLeverage"])
    if not number(m) or m<1:return dict(status="CONTRACT_UNKNOWN",plans=[])
    plans=[]
    for L in range(1,min(10,math.floor(m))+1):
        nb=min(max(0.,cap["notional_usd"]-nom),allocation/(1/L+cs/e))
        maxvol=min(float(spec["maxVol"]),ref["contracts"]*cap["risk_scale"])
        z,why=native.contract_size(e,sl,risk_limit,nb,cs/(e+sl),{**spec,"maxVol":maxvol},require_contract=True,min_risk_budget=0.)
        if z is not None and heat<1.-1e-12:
            step=z["contract_step"];want=math.floor(z["contracts"]*heat/step+1e-9)*step
            if want<=0:z=None;why="V173_SIDE_HEAT_CAP"
            else:z,why=native.contract_size(e,sl,risk_limit,nb,cs/(e+sl),{**spec,"maxVol":min(float(spec["maxVol"]),want)},require_contract=True,min_risk_budget=0.)
        if z is None:
            plans.append(dict(leverage=L,status="NATIVE_QUANTITY_NO_PLAN" if why in KNOWN_REFUSALS else "UNKNOWN_QUANTITY",reason=why));continue
        planned=z["reserve_usd"];tp=z["qty"]*gain;reserved=z["notional"]/L+z["qty"]*cs
        if planned>risk_limit+1e-8 or planned+used>cap["risk_usd"]+1e-8 or reserved>allocation+1e-8 or reserved+margin>cap["deposit_usdt"]+1e-8 or z["notional"]+nom>cap["notional_usd"]+1e-8:
            plans.append(dict(leverage=L,status="BOUND_INVALID",reason="CAP_MISMATCH"));continue
        reason,proof=native.liquidation.verify(n,z,L,now,native.price_cost,f,primary_leverage_cap=10)
        monetary=tp>=10 and planned>0 and tp/planned>=1.93
        # Exact proof only for the evaluated ceiling, not for every lot in the range.
        status="CONDITIONAL_CEILING_TIER_PASS" if reason is None and proof is not None else "CONDITIONAL_CEILING_TIER_UNPROVEN"
        ranges=_ranges(n,z,gain,loss)
        plans.append(dict(leverage=L,status=status,reason=reason,contracts=z["contracts"],qty=z["qty"],notional=z["notional"],planned_loss=planned,net_tp=tp,net_rr=tp/planned,reserved_margin=reserved,monetary_floor_met=monetary,theoretical_lot_ranges=ranges,liquidation_tier=proof["tier"] if proof else None))
    return dict(status="CONDITIONAL_ONLY_NOT_ADMISSION",plans=plans)

def evaluate_source(native,source,cid,now,build):
    """Pure scoped evaluator; native engine is independently pinned by entry point."""
    try:
        c,n,b,q,size_known=_receipt(native,source,cid,now,build)
        binfo=_book(native,n,deepcopy(b),now)
        f,cs,ct,loss,gain=_costs(native,n)
        reference,ref=_reference(native,n,binfo[0],cs,gain)
        # Never alter target_origin, SL, TP, cost, quantities or live book.
        cc,bb=deepcopy(n),deepcopy(b)
        cc.pop("alpha_execution_reason",None)
        z=native.size(cc,bb,cap=None,research=False,primary_final=True)
        if z is None:
            reason=cc.get("alpha_execution_reason")
            known=set(KNOWN_REFUSALS)|{"ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN","ALFA_PRIMARY_NET_TP_LT_10","ALFA_PRIMARY_NET_RR_LT_1_93","ALFA_PRIMARY_FUNDED_COLLATERAL_UNAVAILABLE","V168_TARGET_R_RANGE","SMC_NO_STRUCTURAL_TARGET"}
            native_result=dict(status="NATIVE_REFUSED" if reason in known else "UNKNOWN",reason=reason)
            conditional=_envelope(native,n,binfo,ref,f,cs,ct,loss,gain,now)
        else:
            proof=z["primary_liquidation_proof"];w=z["primary_leverage_witness"];L=z["v168_leverage"];qty=w["quantity"]["qty"]
            reason,raw=native.liquidation.verify(n,w["quantity"],L,now,native.price_cost,f,primary_leverage_cap=10)
            if reason or raw is None or canonical(native._bind_leverage_proof(raw,n,w["quantity"],L,now))!=canonical(proof):return unknown("NATIVE_SELECTED_PROOF_UNKNOWN")
            if c["origin"].startswith("ALTERNATIVE_"):return unknown("ALT_GUARD_UNEXPECTED_PASS")
            if reference["status"]!="PASS" or not all(equal(z[k],reference[j]) for k,j in (("reference_contracts","contracts"),("reference_net_tp_usd","net_tp"),("reference_planned_loss_usd","planned_loss"),("reference_leverage","leverage"))):return unknown("REFERENCE_REPLAY_MISMATCH")
            if type(L) is not int or not 1<=L<=10:return unknown("NATIVE_LEVERAGE_UNKNOWN")
            planned=z["portfolio_reserved_risk_usd"];net=z["v168_net_tp_usd"];rr=net/planned
            if net<10 or rr<1.93 or planned>7.5+1e-8 or planned+binfo[1]>15+1e-8 or binfo[4]["free_slots"]<=0 or z["v168_reserved_margin_usd"]+binfo[3]>binfo[0]["deposit_usdt"]+1e-8:
                return unknown("NATIVE_SELECTED_INVARIANT_MISMATCH")
            native_result=dict(status="NATIVE_DRYRUN_PLAN_ONLY",reason=None,contracts=z["contracts"],qty=qty,notional=z["position_usdt"],leverage=L,planned_loss=planned,net_tp=net,net_rr=rr,reserved_margin=z["v168_reserved_margin_usd"],goal_met=[v for v in GOALS if net>=v],liquidation_tier=raw["tier"])
            conditional=None
        if n["order_type"]=="LIMIT": market_status="LIMIT_QUEUE_AND_FUTURE_FILL_UNKNOWN"
        else: market_status="MARKET_EXECUTABLE_SIZE_UNPROVEN" if not size_known or z is None or q["available_contracts"]<z["contracts"] else "MARKET_DISPLAYED_SIZE_ONLY_NO_FILL"
        cost_model=dict(entry_fee=n.get("entry_fee_rate",n.get("fee_rate")),exit_fee=n.get("exit_fee_rate",n.get("fee_rate")),entry_slip=n.get("entry_slip_rate",n.get("slippage_rate")),exit_slip=n.get("exit_slip_rate",n.get("slippage_rate")),spread=n["spread_cost_rate"],funding_rate=n["funding_rate"],funding_reserve=f,stop_cost_per_unit=cs,target_cost_per_unit=ct,scope="SOURCE_NATIVE_COST_MODEL_NOT_SETTLEMENT")
        cap,used,nom,margin,slots,heat,same=binfo
        funded=dict(cash=cap["deposit_usdt"],equity=cap["equity_usdt"],balance=cap["balance_usdt"],reserved_risk=used,reserved_notional=nom,reserved_margin=margin,free_slots=slots["free_slots"],used_slots=slots["unprotected_count"],side_heat=heat,same_symbol=same)
        return dict(version=VERSION,status="OBSERVED_ECONOMIC_DIAGNOSTIC",reason=None,origin=c["origin"],scope=source["scope"],reference=reference,native=native_result,conditional=conditional,cost_model=cost_model,funded=funded,market_status=market_status,execution=None,pnl=None,admission=None)
    except ValueError as exc:
        why=str(exc)
        return unknown(why if 1<=len(why)<=80 and all(ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for ch in why) else "EXACT_ECONOMIC_SOURCE_UNKNOWN")
    except Exception:return unknown("EXACT_ECONOMIC_SOURCE_UNKNOWN")

def observe_economics(authenticated_source, candidate_id, decision_ts, *, build_sha):
    """Authenticated isolated entry; missing source/build or native pin => UNKNOWN."""
    try:
        if not callable(authenticated_source) or type(build_sha) is not str or len(build_sha)!=40 or any(ch not in "0123456789abcdef" for ch in build_sha) or not clock(decision_ts):return unknown("AUTHENTICATED_SOURCE_UNKNOWN")
        import mexc_profit_v168 as native
        if not pinned_engine(native):return unknown("NATIVE_BUILD_UNVERIFIED")
        return evaluate_source(native,authenticated_source(candidate_id,decision_ts),candidate_id,decision_ts,build_sha)
    except Exception:return unknown("AUTHENTICATED_SOURCE_UNKNOWN")
