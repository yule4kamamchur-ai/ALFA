"""ST_M15_MARKET_COUNTER_CONFIRM_V1: read-only model decision, never a fill."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from math import isfinite

MINUTE = 60_000
POLICY = "ST_M15_MARKET_COUNTER_CONFIRM_V1"

def number(v):
    if type(v) not in (float, int):
        return False
    try:
        return isfinite(v)
    except (OverflowError, ValueError):
        return False

def stamp(v):
    # UTC epoch through 9999-12-30; leave room for zone conversion.
    return type(v) is int and 0 <= v <= 253402214399999

def night(ts):
    return datetime.fromtimestamp(ts / 1000, timezone.utc).astimezone(ZoneInfo("Europe/Kyiv")).hour < 7

def result(state, reason, **fields):
    return dict(policy=POLICY, state=state, reason=reason, **fields)

def evaluate(c, bars, quotes, gate, asof):
    """Inputs are authenticated normalized private receipts; caller owns immutable ID custody.
    Gate is a passive native risk-check receipt for the selected quote, NOT a trade command.
    All times are UTC milliseconds. No network, state writes, P&L or order creation.
    """
    if not stamp(asof) or not stamp(c.get("decision_ts")):
        return result("UNKNOWN","CLOCK")
    d=c["decision_ts"]
    if d > asof or not c.get("candidate_id") or not c.get("symbol"):
        return result("UNKNOWN","CANDIDATE_ID_OR_TIME")
    cid=c["candidate_id"]
    out=lambda s,r,**kw: result(s,r,candidate_id=cid,**kw)
    side=c.get("side")
    if c.get("route")!="ST_M15_CONTROL" or c.get("order_type")!="MARKET":
        return out("OUT_OF_COHORT","ROUTE")
    if side not in (-1,1) or type(side) is bool or c.get("local_side") not in (-1,0,1) or type(c.get("local_side")) is bool:
        return out("UNKNOWN","DIRECTION")
    if c["local_side"] != -side:
        return out("OUT_OF_COHORT","LOCAL_DIRECTION")
    if c.get("native_admitted") is False:
        return out("OUT_OF_COHORT","NATIVE_REJECTED")
    if c.get("native_admitted") is not True or c.get("native_admission_ts")!=d:
        return out("UNKNOWN","NATIVE_ADMISSION_NOT_PROVEN")
    if night(d):
        return out("REJECT","QUIET_AT_DECISION")
    geom=[c.get(k) for k in ("stop","tp","contracts")]
    if not all(number(x) and x>0 for x in geom):
        return out("UNKNOWN","GEOMETRY")
    first=(d//MINUTE+1)*MINUTE
    end=first+MINUTE
    if asof<end:
        return out("PENDING","FIRST_BAR_NOT_CLOSED")
    # Exact first eligible bar, never substitute a later one.
    matched=[b for b in bars if b.get("symbol")==c["symbol"] and b.get("start_ts")==first
        and stamp(b.get("received_ts")) and b["received_ts"]<=asof]
    if not matched:
        return out("UNKNOWN","FIRST_BAR_MISSING")
    b=min(matched,key=lambda b:b["received_ts"])
    if any(x!=b for x in matched):
        return out("UNKNOWN","AMBIGUOUS_FIRST_BAR")
    o,close=b.get("open"),b.get("close")
    if b.get("venue")!="MEXC" or b.get("closed") is not True or b.get("end_ts")!=end or b["received_ts"]<end or not all(number(x) and x>0 for x in (o,close)):
        return out("UNKNOWN","BAR_NOT_AUTHENTICATED")
    if side*(close-o)<=0:
        return out("REJECT","NO_DIRECTIONAL_CONFIRMATION")
    post=[q for q in quotes if q.get("symbol")==c["symbol"] and stamp(q.get("received_ts")) and b["received_ts"]<q["received_ts"]<=asof]
    if not post:
        return out("UNKNOWN","NO_POST_BAR_QUOTE")
    q=min(post,key=lambda q:q["received_ts"])
    if any(x!=q for x in post if x["received_ts"]==q["received_ts"]):
        return out("UNKNOWN","AMBIGUOUS_FIRST_QUOTE")
    bid,ask=q.get("bid"),q.get("ask")
    qt=q.get("quote_ts")
    px,size=(ask,q.get("ask_contracts")) if side==1 else (bid,q.get("bid_contracts"))
    if not(q.get("venue")=="MEXC" and q.get("quote_id") and q.get("valid") is True and stamp(qt)
          and b["received_ts"]<qt<=q["received_ts"] and q["received_ts"]-qt<=MINUTE
          and all(number(x) and x>0 for x in (bid,ask,size)) and bid<=ask):
        return out("UNKNOWN","QUOTE_OR_EXECUTABLE_SIZE")
    if night(q["received_ts"]):
        return out("REJECT","QUIET_AT_QUOTE")
    if size<geom[2]:
        return out("UNKNOWN","INSUFFICIENT_PROVEN_SIZE")
    if not(side*(px-geom[0])>0 and side*(geom[1]-px)>0):
        return out("REJECT","UNCHANGED_GEOMETRY_INVALID_AT_NEW_PRICE")
    if not gate or gate.get("candidate_id")!=cid or gate.get("quote_id")!=q["quote_id"] or gate.get("stop")!=geom[0] or gate.get("tp")!=geom[1] or gate.get("contracts")!=geom[2] or gate.get("entry")!=px:
        return out("UNKNOWN","RISK_GATE_NOT_BOUND")
    gt=gate.get("checked_ts")
    if not stamp(gt) or not q["received_ts"]<=gt<=asof or gt-qt>MINUTE:
        return out("UNKNOWN","RISK_GATE_CLOCK")
    if night(gt) or gate.get("allow_new") is False:
        return out("REJECT","QUIET_OR_NEW_ENTRY_DISABLED")
    if gate.get("allow_new") is not True:
        return out("UNKNOWN","ALLOW_NEW_UNKNOWN")
    fields=("free_slots","free_margin","required_margin","planned_net_risk","reserved_risk","net_rr")
    if not all(number(gate.get(k)) for k in fields) or gate.get("costs_known") is not True:
        return out("UNKNOWN","RISK_OR_COST_FIELDS")
    slot,fm,m,risk,res,rr=[gate[k] for k in fields]
    if type(slot) is not int or not 0<=slot<=2 or min(fm,m,risk,res,rr)<0 or m<=0 or risk<=0:
        return out("UNKNOWN","INVALID_RISK_FIELDS")
    if slot<1 or m>min(33.33,fm) or risk>7.5 or risk+res>15 or rr<1.93:
        return out("REJECT","NATIVE_RISK_LIMIT")
    if gate.get("native_approved") is not True:
        return out("UNKNOWN","NATIVE_GATE_NOT_PROVEN")
    return out("MODEL_ELIGIBLE","CONFIRMED",quote_id=q["quote_id"],entry=px,stop=geom[0],tp=geom[1],contracts=geom[2],checked_ts=gt,bar_start=first,bar_end=end)
