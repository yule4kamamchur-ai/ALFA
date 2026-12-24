"""Offline native MARKET monetary-refusal -> improved-price confirmation V1.
No order, fill, replay economics, account mutation or private I/O.
Requires independently authenticated source and funded receipt adapters.
The A arm refuses; B only supplies a candidate label if all conditions are known.
"""
from __future__ import annotations
import math,json
from decimal import Decimal,ROUND_CEILING,ROUND_FLOOR
from alfa_native_abcd_prospective import (IDENTITY,GATES,number,clock,identity,evaluate,
    prefix,equal,M1,unknown,reject,eligible,uid)
VERSION="ALFA_NATIVE_FUNDED_REPRICE_M1_2BAR_V1"
REFUSALS={"ALFA_PRIMARY_NET_TP_LT_10":"NET_TP_LT_10","ALFA_PRIMARY_NET_RR_LT_1_93":"NET_RR_LT_1_93"}

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def bound(verifier,kind,ident,ts,expected):
    if not callable(verifier):return False
    try:return canonical(verifier(kind,ident,ts))==canonical(expected)
    except Exception:return False

def funded_bound(v,c):
    try:
        return callable(v) and canonical(v(c["candidate_id"],c["decision_ts"]))==canonical(
            {"candidate_id":c["candidate_id"],"decision_ts":c["decision_ts"],"funded":c["funded"]})
    except Exception:return False

def dec(x):
    if not number(x):raise ValueError("UNKNOWN_NUMERIC")
    return Decimal(str(x))
def exact_number(a,b):
    try:return dec(a)==dec(b)
    except (ValueError,ArithmeticError):return False
def tick_aligned(price,tick):
    try:return dec(tick)>0 and dec(price)%dec(tick)==0
    except (ValueError,ArithmeticError):return False
def improved(original,new,side,tick):
    # Exact normalized native decimal tick semantics, including tiny ticks.
    return dec(tick)>0 and side*(dec(original)-dec(new))>=dec(tick)
def native_tick_quote(bid,ask,side,tick):
    q=dec(ask if side==1 else bid);t=dec(tick)
    return (q/t).to_integral_value(rounding=ROUND_CEILING if side==1 else ROUND_FLOOR)*t

def report(a,b):return {"version":VERSION,"A":a,"B":b,"execution":None,"pnl":None}

def observe(initial,followup,*,verify_source=None,verify_funded=None,verify_native_v2=None,_one_bar=False):
    """Initial source contains a fully verified native final monetary rejection;
    followup contains exact first eligible quote after confirmation only.
    Trusted caller supplies independently attested rows by stable ID/time.
    It must prove no skipped earlier usable quote after BOTH full M1 receipt
    clocks, not just theoretical candle close, and complete postdecision M1 coverage.
    Absence of either attestation => UNKNOWN, not a zero or hypothetical fill.
    """
    u=unknown("INITIAL_SOURCE_UNKNOWN")
    try:
        if type(initial) is not dict or set(initial)!={"candidate","native_expiry_ts","native_final_reason","all_nonmonetary_gates_verified"}:return report(u,u)
        c=initial["candidate"]
        if not identity(c) or not clock(c.get("decision_ts")) or not bound(verify_source,"INITIAL",c["candidate_id"],c["decision_ts"],initial):return report(u,u)
        t=c["decision_ts"];expiry=initial["native_expiry_ts"];why=REFUSALS.get(initial["native_final_reason"])
        if c["order_type"]!="MARKET" or c.get("origin") not in ("NATIVE_DETECTOR","NATIVE_BASE"):return report(reject("OUTSIDE_POPULATION"),reject("OUTSIDE_POPULATION"))
        if why is None or initial["all_nonmonetary_gates_verified"] is not True or c.get("cat_a_reasons")!=[] or c.get("gates")!=dict.fromkeys(GATES,"PASS") or not funded_bound(verify_funded,c):
            return report(u,u)
        # Baseline must be an actual native refusal for exactly the frozen
        # monetary reason. Recheck original geometry, costs and funded state.
        a=evaluate(c,"A",verify_funded,verify_native_v2=verify_native_v2) if verify_native_v2 is not None else evaluate(c,"A",verify_funded)
        if a["status"]!="REJECT" or a["reason"]!=why:return report(u,u)
        if not clock(expiry) or expiry<=t:return report(a,unknown("NATIVE_EXPIRY_UNKNOWN"))
        deadline=min(expiry,t+5*M1);first=t//M1*M1+M1;n=1 if _one_bar else 2;end=first+n*M1
        if first<=t or end>deadline:return report(a,reject("NO_CONFIRMATION_WINDOW"))
        if type(followup) is not dict or set(followup)!={"asof","bars","quote","reprice_candidate","coverage","first_quote_after_confirmation","invalidation"}:return report(a,unknown("FOLLOWUP_UNKNOWN"))
        now=followup["asof"]
        if not clock(now) or now<t or not bound(verify_source,"FOLLOWUP",c["candidate_id"],now,followup):return report(a,unknown("FOLLOWUP_SOURCE_UNKNOWN"))
        if followup["coverage"]!="COMPLETE_RECEIPTS":return report(a,unknown("FOLLOWUP_COVERAGE_UNKNOWN"))
        if now<end:return report(a,{"status":"WAIT","reason":("FIRST_POSTDECISION_BAR_NOT_CLOSED" if _one_bar else "FIRST_TWO_POSTDECISION_BARS_NOT_CLOSED"),"runway_r":None})
        rows=prefix(followup["bars"],M1,end,n,now)
        if rows is None:return report(a,unknown("POST_DECISION_BARS_UNKNOWN"))
        # prefix validated exactly two unique required completed bars and
        # their observation clocks. Information exists only after receipts.
        receipt_cutoff=max(end,*(r["known_ts"] for r in followup["bars"] if first<=r["ts"]<end))
        e,sl,tp,s=(c[k] for k in ("entry","stop","tp","side"));tick=c["funded"]["tick"]
        if not all(tick_aligned(p,tick) for p in (e,sl,tp)):return report(a,unknown("NATIVE_TICK_GEOMETRY_UNKNOWN"))
        # First two complete bars only; no selecting a later convenient pair.
        # Stop or target touched before order eligibility -> abandon.
        for o,h,l,cl in rows:
            if (l<=sl or h>=tp) if s==1 else (h>=sl or l<=tp):return report(a,reject("PROTECTED_LEVEL_TOUCHED"))
        o1,_,_,cl1=rows[0]
        if _one_bar:
            if not s*(cl1-o1)>0:return report(a,reject("ONE_BAR_CONFIRMATION_FAILED"))
        else:
            o2,_,_,cl2=rows[1]
            if not(s*(cl1-o1)<0 and improved(e,cl1,s,tick) and s*(cl2-o2)>0 and s*(cl2-cl1)>=0 and improved(e,cl2,s,tick)):
                return report(a,reject("TWO_BAR_CONFIRMATION_FAILED"))
        q=followup["quote"]
        if type(q) is not dict or set(q)!={"symbol","exchange_ts","received_ts","bid","ask","available_contracts","size_source"}:
            return report(a,unknown("FIRST_EXECUTABLE_QUOTE_UNKNOWN"))
        qt,rt=q.get("exchange_ts"),q.get("received_ts")
        # Timestamp tie cannot prove which input was available first. Require
        # a strictly later exchange quote AND local receipt; ties HOLD.
        if q.get("symbol")!=c["symbol"] or not all(clock(x) for x in(qt,rt)) or not receipt_cutoff<qt<=rt<=now or now-qt>M1:return report(a,unknown("QUOTE_CLOCK_UNKNOWN"))
        witness=followup["first_quote_after_confirmation"]
        if type(witness) is not dict or witness!={"status":"FIRST_USABLE_QUOTE","after_ts":receipt_cutoff}:return report(a,unknown("FIRST_EXECUTABLE_QUOTE_UNKNOWN"))
        if qt>deadline or rt>deadline or now>deadline:return report(a,reject("NATIVE_EXPIRY"))
        # Signed exact source adapter must also cover partial interval from
        # decision to first full candle and second-close to executable quote.
        v=followup["invalidation"]
        if type(v) is not dict or set(v)!={"from_ts","through_ts","status"} or v["from_ts"]!=t or v["through_ts"]!=rt:return report(a,unknown("INVALIDATION_PATH_UNKNOWN"))
        if v["status"]=="TOUCH":return report(a,reject("PROTECTED_LEVEL_TOUCHED"))
        if v["status"]!="NO_TOUCH":return report(a,unknown("INVALIDATION_PATH_UNKNOWN"))
        if q.get("size_source")!="NATIVE_EXECUTABLE_CONTRACTS" or not all(number(q.get(k)) and q[k]>0 for k in ("bid","ask","available_contracts")) or q["bid"]>q["ask"]:return report(a,unknown("EXECUTABLE_SIZE_UNKNOWN"))
        if q["available_contracts"]<c["funded"]["contracts"]:return report(a,reject("INSUFFICIENT_EXECUTABLE_SIZE"))
        price=native_tick_quote(q["bid"],q["ask"],s,tick)
        if s*(dec(e)-price)<dec(tick) or s*(price-dec(sl))<=0 or s*(dec(tp)-price)<=0:return report(a,reject("NO_IMPROVED_EXECUTABLE_PRICE"))
        b=followup["reprice_candidate"]
        if not identity(b) or b.get("decision_ts")!=now or b.get("quote_ts")!=qt or b.get("signal_known_ts")!=c["signal_known_ts"] or dec(b.get("entry"))!=price:
            return report(a,unknown("REPRICE_IDENTITY_UNKNOWN"))
        if any(b[k]!=c[k] for k in IDENTITY if k!="entry") or b.get("origin")!=c.get("origin") or b.get("frozen")!=[b[k] for k in IDENTITY]:
            return report(a,unknown("REPRICE_GEOMETRY_CHANGED"))
        if not all(exact_number(b.get("funded",{}).get(k),c["funded"][k]) for k in ("contracts","contract_size","qty","step","tick")):
            return report(a,unknown("SIZE_POLICY_CHANGED"))
        if not funded_bound(verify_funded,b):return report(a,unknown("REPRICE_FUNDED_RECEIPT_UNKNOWN"))
        # All normal protected rules re-evaluated on the new actual candidate:
        # no change to SL/TP/BE quantity or 7.5/15 risk, 2 slots.
        bdecision=evaluate(b,"A",verify_funded,verify_native_v2=verify_native_v2,expected_execution_quote=q) if verify_native_v2 is not None else evaluate(b,"A",verify_funded)
        return report(a,bdecision)
    except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):return report(u,u)


def observe_native_pullback_one_bar(initial,followup,*,verify_source=None,verify_funded=None):
    """OFF/Shadow-only candidate label. No placement or execution."""
    r=observe(initial,followup,verify_source=verify_source,verify_funded=verify_funded,_one_bar=True)
    return {**r,"version":"ALFA_NATIVE_FUNDED_REPRICE_M1_1BAR_SHADOW_V1"}


def observe_native_pullback_current_funded_v2(initial,followup,*,verify_source=None,verify_funded=None,verify_native_v2=None):
    """New OFF branch: one-bar causal confirmation plus native L1–10 evidence.
    The original V1 two-bar and prior one-bar entry points remain unchanged.
    """
    if not callable(verify_native_v2):
        u=unknown("NATIVE_V2_SOURCE_UNKNOWN"); r=report(u,u)
    else:
        r=observe(initial,followup,verify_source=verify_source,verify_funded=verify_funded,verify_native_v2=verify_native_v2,_one_bar=True)
    return {**r,"version":"ALFA_NATIVE_FUNDED_REPRICE_M1_1BAR_NATIVE_V2_OFF"}
