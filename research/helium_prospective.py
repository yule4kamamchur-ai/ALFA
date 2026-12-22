"""Frozen prospective filter cohort on native v178 Arm A, not a simulated account.
Reads published snapshots only. Never places orders, writes PAPER, or retroactively
admits already-known outcomes. Deliberately abstains on unverified zero ATR.
"""
from __future__ import annotations
import copy
import math
import re
from .impulse_band_gate import WEAK_ROUTE_PAPER_V1, evaluate_impulse_band, _parse_move_atr
from .shadow_impulse_rehab import evaluate_shadow_candidate

VERSION = "ALFA_HELIUM_PROSPECTIVE_V1"
MODELS = ("CONTROL", "HELIUM-1", "HELIUM-2")

def _clock(ts):
    return type(ts) is int and ts > 0

def _sha(source):
    return isinstance(source,str) and re.fullmatch("[0-9a-f]{40}",source) is not None

def initialize(source, ts):
    if not _sha(source) or not _clock(ts):
        raise ValueError("invalid genesis")
    return {"version":VERSION,"cutoff_ts":ts,"cursor":{"source":source,"ts":ts},
            "entries":{},"missed":{},"cycles":0}

def decisions(route,context):
    atr=_parse_move_atr(context)
    # Native local_context/wave uses zero for missing/stale/invalid data.
    # A positive value is a recorded proxy, not a separate venue verification.
    usable=atr if atr is not None and atr>0 else None
    control="VETO" if route in WEAK_ROUTE_PAPER_V1 else "ALLOW"
    if usable is None:
        return atr,{"CONTROL":control,"HELIUM-1":"VETO" if control=="VETO" else "UNKNOWN",
                    "HELIUM-2":"VETO" if route=="EARLY_TREND_M1" else "UNKNOWN"}
    c={"local_move_atr":usable}
    return atr,{"CONTROL":control,
                "HELIUM-1":"VETO" if control=="VETO" else evaluate_impulse_band(c).decision,
                "HELIUM-2":evaluate_shadow_candidate(route,c).decision}

def advance(state, source, ts, pairs):
    if state.get("version")!=VERSION or not _sha(source) or not _clock(ts):
        raise ValueError("invalid input")
    cursor=state["cursor"]
    if source==cursor["source"] and ts==cursor["ts"]:return copy.deepcopy(state)
    if ts<=cursor["ts"] or source==cursor["source"]:raise ValueError("non-monotonic source")
    nxt=copy.deepcopy(state)
    for identity,p in pairs["active"].items():
        placed=p.get("placed_ts");route=p.get("route");arm=p.get("arms",{}).get("A",{})
        if not isinstance(identity,str) or not identity or not isinstance(route,str) or not route or not _clock(placed) or placed>ts:
            raise ValueError("malformed active episode")
        if placed<=state["cutoff_ts"] or identity in nxt["entries"] or identity in nxt["missed"]:
            continue
        # Never admit an episode whose Arm A outcome is already visible.
        if arm.get("status") or arm.get("phase") not in ("OPEN","PENDING_LIMIT"):
            nxt["missed"][identity]={"placed_ts":placed,"reason":"OUTCOME_OR_PHASE_NOT_ELIGIBLE_AT_FIRST_OBSERVATION"}
            continue
        atr,verdicts=decisions(route,p.get("context"))
        nxt["entries"][identity]={"route":route,"placed_ts":placed,"first_seen_ts":ts,
               "first_source":source,"atr":atr,"atr_unknown":atr is None or atr==0,
               "verdicts":verdicts,"outcome":None}
    for p in pairs["results"]:
        identity=p.get("identity");placed=p.get("placed_ts")
        if not isinstance(identity,str) or not identity or not _clock(placed) or placed<=state["cutoff_ts"]:continue
        if identity not in nxt["entries"]:
            nxt["missed"].setdefault(identity,{"placed_ts":placed,"reason":"NOT_OBSERVED_BEFORE_OUTCOME"})
            continue
        rec=nxt["entries"][identity]
        if rec["outcome"] is not None:continue
        arm=p.get("arms",{}).get("A",{});end=arm.get("end_ts");val=arm.get("net_r")
        if (not _clock(end) or not rec["first_seen_ts"]<end<=ts or
            placed!=rec["placed_ts"] or p.get("route")!=rec["route"]):
            continue # invalid chronology is never booked
        status=arm.get("status");quality=arm.get("quality");opened=arm.get("opened_ts")
        verified=(status=="closed" and quality=="OBSERVED_M1" and
                  _clock(opened) and placed<=opened<=end and type(val) in (int,float) and math.isfinite(val))
        expired=(status=="expired" and opened is None and quality=="OBSERVED_M1" and type(val) in (int,float) and val==0)
        rec["outcome"]={"kind":"CLOSED" if verified else "EXPIRED" if expired else "CENSORED",
                        "net_r":val if verified or expired else None,"end_ts":end,"source":source}
    nxt["cursor"]={"source":source,"ts":ts};nxt["cycles"]+=1
    return nxt

def _metrics(rows):
    closed=sorted((r["outcome"] for r in rows if r["outcome"] and r["outcome"]["kind"]=="CLOSED"),key=lambda o:o["end_ts"])
    rs=[o["net_r"] for o in closed];wins=sum(v>0 for v in rs);gp=sum(v for v in rs if v>0);gl=-sum(v for v in rs if v<0)
    eq=peak=dd=0.
    for v in rs:
        eq+=v;peak=max(peak,eq);dd=max(dd,peak-eq)
    return {"admitted":len(rows),"closed":len(rs),"expired":sum(bool(r["outcome"] and r["outcome"]["kind"]=="EXPIRED") for r in rows),
            "censored":sum(bool(r["outcome"] and r["outcome"]["kind"]=="CENSORED") for r in rows),
            "pending":sum(r["outcome"] is None for r in rows),"net_r":round(sum(rs),6),
            "wr_pct":100*wins/len(rs) if rs else None,"pf":gp/gl if gl else None,
            "closure_order_mdd_r":round(dd,6)}

def summary(state):
    entries=list(state["entries"].values());models={}
    for name in MODELS:
        selected=[r for r in entries if r["verdicts"][name]=="ALLOW"]
        models[name]={**_metrics(selected),"vetoed":sum(r["verdicts"][name]=="VETO" for r in entries),
                      "unknown_abstained":sum(r["verdicts"][name]=="UNKNOWN" for r in entries),
                      "known_atr":_metrics([r for r in selected if not r["atr_unknown"]]),
                      "unknown_atr":_metrics([r for r in selected if r["atr_unknown"]])}
    return {"scope":"NATIVE_ARM_A_FILTER_COHORT_NOT_PORTFOLIO","cycles":state["cycles"],
            "observed":len(entries),"missed_unseen":len(state["missed"]),
            "unknown_atr":sum(r["atr_unknown"] for r in entries),"models":models}
