"""Offline prospective ALFA A/B/C/D admission/ranking only. Never trades.
Trusted adapter must authenticate signed source/geometry/funded receipt; this
module does not authenticate Git or produce fills. Unknown != reject/zero P&L.
"""
from __future__ import annotations
import hashlib, json, math, re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

VERSION = "ALFA_NATIVE_ABCD_PROSPECTIVE_1"
NEUTRAL = "CAT_A_HTF_NEUTRAL_BOTH_ZERO"
M15, M5, M1 = 900000, 300000, 60000
MAX_MS=4102444800000
GATES=("signal","btc_pressure","alt_trend","weak_route","liquidation","symbol_available","geometry","costs","reference","freshness","night")
IDENTITY=("symbol","event_id","signal_id","route","schema","side","order_type","entry","stop","tp")
def number(v):
    try:return type(v) in (float,int) and math.isfinite(v) and abs(v)<=1e15
    except (TypeError,ValueError,OverflowError):return False
def clock(v):return type(v) is int and 0<v<MAX_MS
def equal(a,b):return number(a) and number(b) and math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-9)
def uid(c):
    return hashlib.sha256(json.dumps([c[k] for k in IDENTITY],separators=(",",":"),allow_nan=False).encode()).hexdigest()
def answer(status,reason=None,rank=None):
    return {"status":status,"reason":reason,"runway_r":rank}
def unknown(reason):return answer("UNKNOWN",reason)
def reject(reason):return answer("REJECT",reason)
def eligible(rank=None):return answer("ELIGIBLE",rank=rank)
def identity(c):
    if type(c) is not dict or not all(k in c for k in IDENTITY):return False
    s=c["side"]; symbol=c["symbol"];event=c["event_id"]
    if type(s) is not int or s not in (-1,1) or type(symbol) is not str or not re.fullmatch("[A-Z0-9_]+",symbol):return False
    if type(event) is not str or not re.fullmatch(re.escape(symbol)+":"+str(s)+r":EVENT:\d+",event):return False
    if not all(type(c[k]) is str and 0<len(c[k])<=200 for k in ("signal_id","route","schema")):return False
    if c["order_type"] not in ("MARKET","LIMIT"):return False
    if not all(number(c[k]) and c[k]>0 for k in ("entry","stop","tp")):return False
    if s*(c["entry"]-c["stop"])<=0 or s*(c["tp"]-c["entry"])<=0:return False
    return c.get("candidate_id")==uid(c)
# Explicit OFF-only current-primary native evidence adapter. Legacy mode is unchanged.
NATIVE_V2_POLICY = "ALFA_PRIMARY_ADAPTIVE_LEVERAGE_1_10_V2"

def _native_v2_bound(c, f, verify_funded, verify_native_v2, unit_cost, reserve, expected_execution_quote):
    """Trusted source adapter keyed only by ID/time (never echoed candidate input).
    It must independently authenticate immutable source and *complete* native
    premonetary sizing attempts, with known refusals distinguished from UNKNOWN.
    For an OFF reprice, those attempts must be recomputed in an isolated native
    adapter using the same contracts, SL/TP and source-frozen funded snapshot;
    laundering a derived candidate into production admission is not permitted.
    This checks the selection proof, replays the actual pure liquidation verifier,
    and never sizes, fetches market data, modifies books, or claims a fill.
    """
    try:
        if not callable(verify_funded) or not callable(verify_native_v2):return unknown("NATIVE_V2_SOURCE_UNKNOWN")
        import alfa_primary_liquidation as liq
        from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
        def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
        now=c["decision_ts"]; cid=c["candidate_id"]
        expected={"candidate_id":cid,"decision_ts":now,"funded":f}
        if canon(verify_funded(cid,now))!=canon(expected):return unknown("AUTHENTICATED_FUNDED_RECEIPT_MISMATCH")
        v=verify_native_v2(cid,now)
        if type(v) is not dict or set(v)!={"candidate_id","decision_ts","funded","policy","quote","liquidation_metadata","liquidation_mark","liquidation_proof","trials"}:
            return unknown("NATIVE_V2_SOURCE_UNKNOWN")
        if v["policy"]!=NATIVE_V2_POLICY or canon({k:v[k] for k in expected})!=canon(expected):
            return unknown("NATIVE_V2_SOURCE_MISMATCH")
        q=v["quote"]
        if type(q) is not dict or set(q)!={"symbol","exchange_ts","received_ts","bid","ask","available_contracts","size_source"}:
            return unknown("EXECUTABLE_SIZE_UNKNOWN")
        if expected_execution_quote is not None and canon(q)!=canon(expected_execution_quote):return unknown("EXECUTABLE_QUOTE_MISMATCH")
        if q["size_source"]!="NATIVE_EXECUTABLE_CONTRACTS" or not all(number(q[k]) and q[k]>0 for k in ("bid","ask","available_contracts")) or q["bid"]>q["ask"]:
            return unknown("EXECUTABLE_SIZE_UNKNOWN")
        if q["symbol"]!=c["symbol"] or not all(clock(q[k]) for k in ("exchange_ts","received_ts")) or q["exchange_ts"]!=c["quote_ts"] or not c["signal_known_ts"]<=q["exchange_ts"]<=q["received_ts"]<=now or now-q["exchange_ts"]>60000:
            return unknown("EXECUTABLE_QUOTE_CLOCK_UNKNOWN")
        # This scoped experiment compares immediate MARKET economics only.
        if c["order_type"]!="MARKET":return unknown("LIMIT_EXECUTABLE_QUEUE_UNKNOWN")
        tick=Decimal(str(f["tick"])); px=Decimal(str(q["ask"] if c["side"]==1 else q["bid"]))
        px=(px/tick).to_integral_value(rounding=ROUND_CEILING if c["side"]==1 else ROUND_FLOOR)*tick
        if px!=Decimal(str(c["entry"])):return unknown("EXECUTABLE_QUOTE_MISMATCH")
        if q["available_contracts"]<f["contracts"]:return reject("INSUFFICIENT_EXECUTABLE_SIZE")
        if type(f["leverage"]) is not int:return unknown("NATIVE_V2_LEVERAGE_UNKNOWN")
        # Attested native premonetary attempt vector, not invented re-sizing. The
        # native preference is maximum valid native quantity then lowest leverage
        # on a tie; no deliberately smaller order to achieve a lower leverage.
        trials=v["trials"]; cap=min(10,math.floor(f["contract_leverage_max"]))
        if type(trials) is not list or len(trials)!=cap:return unknown("NATIVE_V2_SELECTION_UNKNOWN")
        safe=[]
        for L,t in enumerate(trials,1):
            if type(t) is not dict or set(t)!={"leverage","status","contracts","reason"} or type(t["leverage"]) is not int or t["leverage"]!=L:
                return unknown("NATIVE_V2_SELECTION_UNKNOWN")
            if t["status"]=="SAFE_NATIVE":
                if t["reason"] is not None or not number(t["contracts"]) or t["contracts"]<=0 or not f["contract_min"]<=t["contracts"]<=f["contract_max"] or not equal(t["contracts"]/f["step"],round(t["contracts"]/f["step"])):
                    return unknown("NATIVE_V2_SELECTION_UNKNOWN")
                safe.append((t["contracts"],-L))
            elif t["status"]=="KNOWN_REJECT":
                if t["contracts"] is not None or type(t["reason"]) is not str or not t["reason"] or "UNKNOWN" in t["reason"]:
                    return unknown("NATIVE_V2_SELECTION_UNKNOWN")
            else:return unknown("NATIVE_V2_SELECTION_UNKNOWN")
        if not safe:return unknown("NATIVE_V2_SELECTION_UNKNOWN")
        qtyL=max(safe)
        if qtyL!=(f["contracts"],-f["leverage"]):return unknown("NATIVE_V2_SELECTION_MISMATCH")
        m=v["liquidation_metadata"]; mark=v["liquidation_mark"]; proof=v["liquidation_proof"]
        mf=m["fields"]
        # Bind venue contract fields to the authenticated funded receipt rather
        # than accepting an independently chosen tier or contract specification.
        if not all(Decimal(str(mf[k]))==Decimal(str(f[j])) for k,j in (("contractSize","contract_size"),("volUnit","step"),("minVol","contract_min"),("maxVol","contract_max"),("maxLeverage","contract_leverage_max"))):
            return unknown("NATIVE_V2_CONTRACT_SOURCE_MISMATCH")
        if mark["exchange_ts"]!=q["exchange_ts"] or mark["received_ts"]!=q["received_ts"]:
            return unknown("NATIVE_V2_MARK_QUOTE_MISMATCH")
        native={k:c[k] for k in ("symbol","side","entry","stop","order_type")}
        native.update(bid=q["bid"],ask=q["ask"],liquidation_metadata=m,liquidation_mark=mark)
        nz={"contracts":f["contracts"],"qty":f["qty"],"contract_size":f["contract_size"],"contract_step":f["step"]}
        reason,actual=liq.verify(native,nz,f["leverage"],now,lambda _,px,__ : unit_cost(px),reserve,primary_leverage_cap=10)
        if reason==liq.RISK:return reject("NATIVE_V2_LIQUIDATION_RISK")
        if reason or actual is None or canon(actual)!=canon(proof):return unknown("NATIVE_V2_LIQUIDATION_UNKNOWN")
        return None
    except Exception:return unknown("NATIVE_V2_SOURCE_UNKNOWN")

def _v2_funded_plan(c):
    f=c["funded"]
    return {"contracts":f["contracts"],"qty":f["qty"],"notional":f["qty"]*c["entry"],
            "selected_leverage":f["leverage"],"planned_loss":f["planned_loss"],
            "net_tp":f["net_tp"],"net_rr":f["net_tp"]/f["planned_loss"],
            "reserved_margin":f["reserved_new_margin"],
            "desired_tp_supported":[x for x in (10,15,20) if f["net_tp"]>=x]}

def base(c,verify_funded=None,*,verify_native_v2=None,expected_execution_quote=None):
    """Exact FINAL monetary receipt, not preview. First known rejection wins;
    missing field/provenance means UNKNOWN (not a hypothetical admissible plan)."""
    if not identity(c):return unknown("IDENTITY_UNKNOWN")
    now,known,quote=c.get("decision_ts"),c.get("signal_known_ts"),c.get("quote_ts")
    if not all(clock(v) for v in (now,known,quote)) or not known<=quote<=now or now-quote>60000:return unknown("CAUSAL_CLOCK_UNKNOWN")
    if c.get("origin") not in ("NATIVE_DETECTOR","NATIVE_BASE"):
        return reject("ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN") if c.get("origin") in ("ALTERNATIVE_EXT","ALTERNATIVE_BASE") else unknown("NATIVE_ORIGIN_UNKNOWN")
    if c.get("frozen")!=[c[k] for k in IDENTITY]:return unknown("FROZEN_IDENTITY_CHANGED")
    if c.get("dynamic_limit") is True:return reject("DYNAMIC_LIMIT_UNKNOWN")
    if c.get("dynamic_limit") is not False:return unknown("DYNAMIC_LIMIT_STATUS_UNKNOWN")
    # Explicit state from native gates, never substitute absent values.
    g=c.get("gates")
    if type(g) is not dict or set(g)!=set(GATES):return unknown("GATE_RECEIPT_UNKNOWN")
    if any(v not in ("PASS","FAIL","UNKNOWN") for v in g.values()):return unknown("GATE_RECEIPT_UNKNOWN")
    for k in GATES:
        if g[k]=="FAIL":return reject(k.upper())
    if any(v!="PASS" for v in g.values()):return unknown("GATE_RECEIPT_UNKNOWN")
    if datetime.fromtimestamp(now/1000,timezone.utc).astimezone(ZoneInfo("Europe/Kyiv")).hour<7:return reject("QUIET_HOURS")
    f=c.get("funded")
    if type(f) is not dict or f.get("phase")!="ACTUAL_FINAL" or f.get("asof")!=now:return unknown("FINAL_FUNDED_UNKNOWN")
    keys=("cash","reserved_margin","reserved_risk","reserved_notional","notional_cap","contracts","step","contract_size","qty","tick","leverage","entry_fee","exit_fee","entry_slip","exit_slip","spread","funding_reserve","funding_rate","loss_cost_per_unit","gain_cost_per_unit","planned_loss","net_tp","reserved_new_margin","contract_min","contract_max","contract_leverage_max","funded_balance","funded_equity","portfolio_risk_cap")
    if not all(number(f.get(k)) and (k in ("net_tp","funding_rate","funded_balance","funded_equity") or f[k]>=0) for k in keys):return unknown("FINAL_FUNDED_UNKNOWN")
    if type(f.get("used_slots")) is not int or not 0<=f["used_slots"]<=2:return unknown("SLOT_UNKNOWN")
    if f["used_slots"]==2:return reject("RISK_SLOTS_BUSY")
    if f.get("funding_provenance")!="NATIVE_STRESSED_RESERVE" or f.get("cost_provenance")!="NATIVE_STRESSED_COST":return unknown("COST_PROVENANCE_UNKNOWN")
    capital=max(0.,min(f["funded_balance"],f["funded_equity"]))
    lev_cap=10 if verify_native_v2 is not None else 5
    if not (equal(f["cash"],capital) and equal(f["portfolio_risk_cap"],min(15,capital)) and equal(f["notional_cap"],lev_cap*capital)):return unknown("FUNDED_CAP_RECEIPT_MISMATCH")
    if f["reserved_risk"]>f["portfolio_risk_cap"] or f["reserved_margin"]>f["cash"] or f["reserved_notional"]>f["notional_cap"]:return reject("PORTFOLIO_CAP")
    if not all(f[k]>0 for k in ("contracts","step","contract_size","qty","tick","leverage")):return unknown("CONTRACT_UNKNOWN")
    if not 0<f["contract_min"]<=f["contract_max"] or f["contract_leverage_max"]<=0:return unknown("CONTRACT_CAP_UNKNOWN")
    if f["leverage"]>min(lev_cap,f["contract_leverage_max"]) or not f["contract_min"]<=f["contracts"]<=f["contract_max"] or not equal(f["contracts"]/f["step"],round(f["contracts"]/f["step"])) or not equal(f["qty"],f["contracts"]*f["contract_size"]):return reject("CONTRACT_GEOMETRY")
    e,sl,tp,s=(c[k] for k in ("entry","stop","tp","side"))
    if not all(equal(p/f["tick"],round(p/f["tick"])) for p in (e,sl,tp)):return reject("PRICE_TICK")
    # Exact source policy142d4b13: mexc_profit_v168 funding_rate_reserve /
    # price_cost, mexc_opportunity.cost_r(partial=False); not a fitted model.
    reserve=max(.0006,18*max(0.,s*f["funding_rate"]))
    def unit_cost(exit_price):
        return ((f["entry_fee"]+f["entry_slip"])*e+
                (f["exit_fee"]+f["exit_slip"]+f["spread"])*exit_price+
                .0004*max(e,exit_price)+reserve*e)
    if not (equal(f["funding_reserve"],reserve) and equal(f["loss_cost_per_unit"],unit_cost(sl)) and equal(f["gain_cost_per_unit"],unit_cost(tp))):return unknown("NATIVE_COST_COMPONENT_MISMATCH")
    risk=s*(e-sl);gain=s*(tp-e);qty=f["qty"]
    loss=qty*(risk+f["loss_cost_per_unit"]);net=qty*(gain-f["gain_cost_per_unit"])
    required_margin=qty*e/f["leverage"]+qty*f["loss_cost_per_unit"]
    if not(equal(loss,f["planned_loss"]) and equal(net,f["net_tp"]) and equal(required_margin,f["reserved_new_margin"])):return unknown("FINANCIAL_RECEIPT_MISMATCH")
    if loss>7.5 or loss+f["reserved_risk"]>f["portfolio_risk_cap"]:return reject("PORTFOLIO_RISK")
    if required_margin>min(100,f["cash"]-f["reserved_margin"]) or qty*e+f["reserved_notional"]>f["notional_cap"]:return reject("FUNDED_MARGIN")
    if verify_native_v2 is not None:
        gate=_native_v2_bound(c,f,verify_funded,verify_native_v2,unit_cost,reserve,expected_execution_quote)
        if gate:return gate
    if net<10:return reject("NET_TP_LT_10")
    if net/loss<1.93:return reject("NET_RR_LT_1_93")
    # Required authenticated adapter: keyed lookup in the independently
    # verified immutable source, never a callback that receives candidate data
    # and echoes it. No independent source proof => HOLD, even if math agrees.
    # This binds individual native fee/slippage/spread/funding components,
    # aggregate native price_cost, actual funded collateral and contract caps.
    if not callable(verify_funded):return unknown("AUTHENTICATED_FUNDED_RECEIPT_REQUIRED")
    try:
        receipt=verify_funded(c["candidate_id"],now)
        expected={"candidate_id":c["candidate_id"],"decision_ts":now,"funded":f}
        # Canonical JSON equality distinguishes bool/int and detects extra fields.
        if type(receipt) is not dict or json.dumps(receipt,sort_keys=True,separators=(",",":"),allow_nan=False)!=json.dumps(expected,sort_keys=True,separators=(",",":"),allow_nan=False):
            return unknown("AUTHENTICATED_FUNDED_RECEIPT_MISMATCH")
    except Exception:return unknown("AUTHENTICATED_FUNDED_RECEIPT_UNAVAILABLE")
    causes=c.get("cat_a_reasons")
    if type(causes) is not list or any(type(r) is not str or not r for r in causes) or len(set(causes))!=len(causes):return unknown("CAT_A_RECEIPT_UNKNOWN")
    return None

def prefix(bars,step,end,n,decision):
    """Exact closed contiguous prefix: extraneous future rows ignored before
    checking fields, but missing/duplicate/conflicting required rows UNKNOWN."""
    if type(bars) is not list:return None
    start=end-n*step;by={}
    for b in bars:
        if type(b) is not dict or not clock(b.get("ts")):return None
        t=b["ts"]
        if t<start or t>=end:continue
        if t%step or not clock(b.get("known_ts")) or not t+step<=b["known_ts"]<=decision:return None
        vals=tuple(b.get(k) for k in ("open","high","low","close"))
        if not all(number(v) and v>0 for v in vals) or not vals[2]<=min(vals[0],vals[3])<=max(vals[0],vals[3])<=vals[1]:return None
        if t in by:return None
        by[t]=vals
    if set(by)!=set(range(start,end,step)):return None
    return [by[t] for t in range(start,end,step)]

def _aggregate(rows):return rows[0][0],max(r[1] for r in rows),min(r[2] for r in rows),rows[-1][3]
def _structure(left,right):
    a,b=_aggregate(left),_aggregate(right)
    return 1 if all(b[k]>a[k] for k in (1,2,3)) else -1 if all(b[k]<a[k] for k in (1,2,3)) else 0
def reversal(rows,side):
    """Frozen ALFA existing _reversal thresholds; 1 preceding close, 8 pre bars,
    one break, one retest, one confirmation. No target or stop recomputation."""
    if rows is None or len(rows)!=12:return None
    pre=rows[1:9];last=rows[9:];prev=rows[0][3];tr=[]
    for o,h,l,c in pre:
        tr.append(max(h-l,abs(h-prev),abs(l-prev)));prev=c
    atr=sum(tr)/8
    if not number(atr) or atr<=0:return None
    r=pre+last if side==1 else [(-o,-l,-h,-c) for o,h,l,c in pre+last]
    hist=r[:-3];br,rt,cf=r[-3:];level=max(x[1] for x in hist)
    brk=hist[-1][3]<=level and br[3]>=level+.10*atr and br[3]-br[0]>=.25*atr
    retest=brk and level-.25*atr<=rt[2]<=level+.25*atr and rt[3]>=level
    confirmed=retest and cf[2]>=level-.25*atr and cf[3]>rt[1] and cf[3]>=level+.10*atr and cf[3]>cf[0]
    return "BREAK_RETEST_CONFIRMED" if confirmed else "BREAK_ONLY" if brk else "NONE"

def context(c):
    now=c["decision_ts"];ctx=c.get("context");frames=c.get("bars")
    if type(ctx) is not dict or type(frames) is not dict or ctx.get("status")!="OBSERVED":return None
    end=now//M15*M15;anchor=end-3*M15;h1end=anchor//(4*M15)*(4*M15)
    start=min(h1end-16*M15,anchor-9*M15)
    rows=prefix(frames.get("M15"),M15,end,(end-start)//M15,now)
    if rows is None or ctx.get("asof")!=end:return None
    def at(t,n):i=(t-start)//M15;return rows[i:i+n]
    h1rows=at(h1end-16*M15,16);pr=at(anchor-8*M15,8)
    h1,m15=_structure(h1rows[:8],h1rows[8:]),_structure(pr[:4],pr[4:])
    if any(type(ctx.get(k)) is not int for k in ("h1_side","m15_side")) or (h1,m15)!=(ctx["h1_side"],ctx["m15_side"]):return None
    con=reversal(rows[-12:],c["side"])
    if con is None or ctx.get("confirmation")!=con:return None
    r=ctx.get("residual")
    if type(r) is not dict or r.get("asof")!=end or not all(number(r.get(k)) for k in ("z30","z60","z240","turn")):return None
    s=c["side"];repair=s*r["z30"]>=0 and s*r["turn"]>0
    conflict=s*r["z60"]<=-.75 and s*r["z240"]<=-.75
    if ctx.get("relative_repair") is not repair or ctx.get("relative_conflict") is not conflict:return None
    local=ctx.get("local_side");move=ctx.get("local_move_atr")
    if type(local) is not int or local not in (-1,0,1) or not number(move) or move<0:return None
    return h1,m15,con,repair,conflict,local,move

def runway(c):
    """Vetted signed causal nearest-zone summary. No invented zero barriers;
    exact source-frame computation is responsibility of the audited adapter."""
    now=c["decision_ts"];r=c.get("runway");bars=c.get("bars")
    if type(r) is not dict or type(bars) is not dict or r.get("asof")!=now or r.get("provenance")!="NATIVE_CAUSAL_STRUCTURAL_ZONES":return None
    steps={"M1":M1,"M5":M5,"M15":M15,"H1":3600000,"H4":14400000}
    # Native zone engine uses up to 145 available bars, not an invented 145
    # when the source intentionally supplies fewer. Adapter attests exact
    # window lengths from the signed input frame, including known completeness.
    counts=r.get("source_window_counts")
    minimum={"M1":1,"M5":5,"M15":3,"H1":3,"H4":3}
    if r.get("coverage")!="COMPLETE" or type(counts) is not dict or set(counts)!=set(steps):return None
    for tf,step in steps.items():
        n=counts[tf]
        if type(n) is not int or not minimum[tf]<=n<=145 or prefix(bars.get(tf),step,now//step*step,n,now) is None:return None
    levels=r.get("opposing_levels")
    if type(levels) is not list:return None
    s,e,tp,sl=(c[k] for k in ("side","entry","tp","stop"));dist=s*(tp-e);d=s*(e-sl)
    for z in levels:
        if type(z) is not dict or not clock(z.get("known_ts")) or z["known_ts"]>now or type(z.get("side")) is not int or z["side"]!=-s or not number(z.get("price")) or z["price"]<=0:return None
        x=s*(z["price"]-e)
        if x>0:dist=min(dist,x)
    return dist/d

def evaluate(c,arm,verify_funded=None,*,verify_native_v2=None,expected_execution_quote=None):
    if type(arm) is not str or arm not in ("A","B","C","D"):return unknown("ARM_UNKNOWN")
    try:
        b=base(c,verify_funded,verify_native_v2=verify_native_v2,expected_execution_quote=expected_execution_quote)
        if b:return b
        reasons=c["cat_a_reasons"]
        if not reasons:
            if arm=="D":
                r=runway(c)
                return eligible(r) if r is not None else unknown("RUNWAY_CONTEXT_UNKNOWN")
            return {**eligible(),"funded_plan":_v2_funded_plan(c)} if verify_native_v2 is not None else eligible()
        if arm not in ("B","C") or reasons!=[NEUTRAL]:return reject("CAT_A:"+"|".join(reasons))
        ctx=context(c)
        if ctx is None:return unknown("CAUSAL_CONTEXT_UNKNOWN")
        h,m,con,repair,conflict,local,move=ctx
        if (h,m)!=(0,0):return unknown("HTF_RECEIPT_MISMATCH")
        if not repair or conflict or local!=c["side"] or move>=2.5:return reject("NEUTRAL_CONFIRMATION_FAILED")
        if arm=="C":
            now=c["decision_ts"]
            con=reversal(prefix(c["bars"].get("M5"),M5,now//M5*M5,12,now),c["side"])
            if con is None:return unknown("LOCAL_M5_CONTEXT_UNKNOWN")
        return eligible() if con=="BREAK_RETEST_CONFIRMED" else reject("NEUTRAL_CONFIRMATION_FAILED")
    except (TypeError,ValueError,ArithmeticError,KeyError):return unknown("MALFORMED_RECEIPT")

def compare(candidates,arm,verify_funded=None):
    """Decision/rank only, NOT execution. Identical variant IDs fail batch;
    event variants get one representative according to unchanged original order.
    D only changes priority among multiple same-cycle eligible distinct events;
    if any A-eligible event lacks known runway, D comparisons HOLD."""
    if type(candidates) is not list or not candidates or type(arm) is not str or arm not in ("A","B","C","D"):return {"status":"UNKNOWN","ranked":[]}
    if any(not identity(c) or not clock(c.get("decision_ts")) for c in candidates):return {"status":"UNKNOWN","ranked":[]}
    ids=[c["candidate_id"] for c in candidates]
    if len(ids)!=len(set(ids)) or len({c["decision_ts"] for c in candidates})!=1:return {"status":"UNKNOWN","ranked":[]}
    results=[evaluate(c,arm,verify_funded) for c in candidates]
    if arm=="D":
        baseline=[evaluate(c,"A",verify_funded) for c in candidates]
        # Unknown native candidate could change the competitive pool, so
        # ranking a known subset is not a complete paired comparison.
        if any(b["status"]=="UNKNOWN" or (b["status"]=="ELIGIBLE" and a["status"]!="ELIGIBLE") for b,a in zip(baseline,results)):
            return {"status":"UNKNOWN","ranked":[],"decisions":results}
    seen=set();items=[]
    for i,(c,a) in enumerate(zip(candidates,results)):
        if a["status"]!="ELIGIBLE" or c["event_id"] in seen:continue
        seen.add(c["event_id"]);items.append((i,c,a))
    if arm=="D" and len(items)>1:items.sort(key=lambda x:(-x[2]["runway_r"],x[0]))
    unknown_n=sum(r["status"]=="UNKNOWN" for r in results)
    coverage="UNKNOWN" if unknown_n==len(results) else "PARTIAL" if unknown_n else "OBSERVED"
    return {"status":coverage,"ranked":[x[1]["candidate_id"] for x in items],"decisions":results}
