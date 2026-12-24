"""OFF-only paired ALFA PAPER/replay receipt summary. No evaluator, orders, I/O, fitting or prices.
Uses native A/B/C/D identity guards and the existing M1-reprice decision report shape.
A decision report (even ELIGIBLE) never creates a fill or P&L. External caller attests
detached records against immutable receipts, not against candidate-supplied flags.
"""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from alfa_native_abcd_prospective import identity,number,clock

VERSION="ALFA_PAIRED_PULLBACK_TERMINAL_SUMMARY_1"
OFF=True
MAX_ROWS=256
STATES=("SETTLED","FILL_OBSERVED","TOUCH_ONLY","PROVEN_NO_FILL","GATE_REJECT","UNKNOWN")
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return sha256(canon(x).encode()).hexdigest()
def text(x):return type(x) is str and 0<len(x)<=192
def d(x):
    if not number(x):raise ValueError("UNSUPPORTED_NUMBER")
    return Decimal(str(x))
def utc(n):return clock(n)
def proof(grants,role,body):
    try:return type(grants) is frozenset and (role,digest(body)) in grants
    except (ValueError,TypeError,RecursionError):return False

def decision(report,arm):
    """Exact M1 reprice output is decision-only; cannot be its own terminal receipt."""
    if (type(report) is not dict or report.get("execution","MISSING") is not None
        or report.get("pnl","MISSING") is not None or not text(report.get("version"))):return None
    s=report.get(arm)
    if type(s) is not dict or s.get("status") not in ("ELIGIBLE","REJECT","UNKNOWN","WAIT"):return None
    return s

def key(sel):
    p=sel["A"]
    if not text(sel.get("instance")) or not text(sel.get("source")) or not identity(p):return None
    t=sel["D0"];a=sel["A"];b=sel.get("B")
    if not utc(t) or a.get("decision_ts")!=t or not text(sel.get("cost_policy")) or type(sel.get("basis_usdt")) is not int or sel["basis_usdt"]!=100:return None
    if sel.get("population") not in ("PAPER_RECEIPTS","DETACHED_REPLAY","SYNTHETIC_ONLY") or not text(sel.get("exit_policy")):return None
    if b is not None:
        if (not identity(b) or not utc(b.get("decision_ts")) or b["decision_ts"]<=t
            or any(b[k]!=a[k] for k in ("symbol","event_id","signal_id","route","schema","side","order_type","stop","tp"))):return None
    return sel["instance"],a["symbol"],a["side"],a["event_id"]

def _unknown():return ("UNKNOWN",None,None,None)
def observe(sel,arm,row,asof,grants):
    p=sel.get(arm)
    if p is None or type(row) is not dict:return _unknown()
    try:
        if row.get("candidate_id")!=p["candidate_id"] or row.get("decision_ts")!=p["decision_ts"] or p["decision_ts"]>asof:return _unknown()
        if not proof(grants,"LIFECYCLE",{"selection":sel,"arm":arm,"record":row}):return _unknown()
        state=row.get("state")
        if state not in STATES:return _unknown()
        g=decision(row.get("native_report"),arm)
        if g is None or not proof(grants,"DECISION",{"selection":sel,"arm":arm,"native_report":row["native_report"]}):return _unknown()
        if state=="UNKNOWN":return _unknown()
        if state=="GATE_REJECT":
            return (state,None,None,None) if g["status"]=="REJECT" and row.get("fill") is None else _unknown()
        if state=="TOUCH_ONLY":
            return (state,None,None,None) if row.get("fill") is None else _unknown()
        if g["status"]!="ELIGIBLE":return _unknown()
        placement=row.get("placement");f=row.get("fill");funded=row.get("funded")
        if not all(type(x) is dict for x in (placement,funded)):return _unknown()
        if (funded.get("status") not in ("PASS","ELIGIBLE") or funded.get("scope")!="FINAL"
            or funded.get("candidate_id")!=p["candidate_id"] or funded.get("decision_ts")!=p["decision_ts"]
            or not proof(grants,"FUNDED",{"selection":sel,"arm":arm,"receipt":funded})):return _unknown()
        q=funded.get("quote")
        if (type(q) is not dict or q.get("symbol")!=p["symbol"] or q.get("size_source")!="NATIVE_EXECUTABLE_CONTRACTS"
            or not utc(q.get("exchange_ts")) or not utc(q.get("received_ts")) or not q["exchange_ts"]<=q["received_ts"]<=p["decision_ts"]
            or p["decision_ts"]-q["exchange_ts"]>60000 or d(q["available_contracts"])<d(funded["contracts"])):return _unknown()
        start=placement.get("placed_ts");expiry=placement.get("expiry_ts")
        if not (utc(start) and utc(expiry) and p["decision_ts"]<=start<=asof and expiry>start and text(placement.get("order_id"))):return _unknown()
        if state=="PROVEN_NO_FILL":
            end=row.get("no_fill_terminal_ts");known=row.get("label_available_ts")
            return (state,None,None,None) if f is None and utc(end) and utc(known) and expiry<=end<=known<=asof and row.get("no_fill_complete") is True else _unknown()
        if type(f) is not dict or f.get("order_id")!=placement["order_id"] or f.get("evidence")!="ATTESTED_EXECUTION":return _unknown()
        opened=f.get("fill_ts");received=f.get("known_ts")
        if not (utc(opened) and utc(received) and start<=opened<=expiry and opened<=received<=asof and text(f.get("fill_id"))):return _unknown()
        if not all(d(f[k])==d(funded[k])>0 for k in ("qty","contracts","contract_size","step")):return _unknown()
        qty=d(f["qty"]);e=d(f["price"]);s=p["side"]
        if qty!=d(f["contracts"])*d(f["contract_size"]) or d(f["contracts"])%d(f["step"])!=0:return _unknown()
        if not d(p["stop"])*s<e*s<d(p["tp"])*s:return _unknown()
        if state=="FILL_OBSERVED":return state,None,None,None
        z=row.get("settlement")
        if type(z) is not dict or z.get("fill_id")!=f["fill_id"] or not text(z.get("settlement_id")) or z.get("complete") is not True:return _unknown()
        closed=z.get("closed_ts");mature=z.get("label_available_ts")
        if not utc(closed) or not utc(mature) or not opened<closed<=mature<=asof or received>mature:return _unknown()
        if d(z["qty"])!=qty or d(z["original_stop"])!=d(p["stop"]) or d(z["original_tp"])!=d(p["tp"]):return _unknown()
        if (z.get("population")!=sel["population"] or z.get("cost_policy")!=sel["cost_policy"] or z.get("exit_policy")!=sel["exit_policy"]
            or z.get("funding_complete") is not True or z.get("cost_complete") is not True or z.get("full_close") is not True
            or type(z.get("partial_exit_count")) is not int or z["partial_exit_count"]!=0):return _unknown()
        x=d(z["price"]);fee=d(z["fee_usdt"]);spread=d(z["nonembedded_spread_usdt"]);slip=d(z["nonembedded_slip_usdt"]);fund=d(z["signed_funding_debit_usdt"])
        if x<=0 or min(fee,spread,slip)<0:return _unknown()
        if not all(z.get(k) in ("IN_FILL_PRICES","SEPARATE_EXPLICIT") for k in ("spread_treatment","slip_treatment")):return _unknown()
        if (z["spread_treatment"]=="IN_FILL_PRICES" and spread!=0) or (z["slip_treatment"]=="IN_FILL_PRICES" and slip!=0):return _unknown()
        net=s*qty*(x-e)-fee-spread-slip-fund
        ex=row.get("excursion");mf=ma=None
        try:
            if type(ex) is dict and ex.get("coverage")=="COMPLETE_FILL_TO_EXIT" and ex.get("start_ms")==opened and ex.get("end_ms")==closed and utc(ex.get("known_ts")) and closed<=ex["known_ts"]<=asof:
                lo,hi=d(ex["low"]),d(ex["high"])
                if 0<lo<=min(e,x)<=max(e,x)<=hi:
                    mf=qty*(hi-e if s==1 else e-lo);ma=qty*(e-lo if s==1 else hi-e)
        except (KeyError,ValueError,TypeError,ArithmeticError):pass
        return state,net,(mf,ma),((qty,d(f["contracts"]),d(f["contract_size"]),d(f["step"])),z["settlement_id"],f["fill_id"],placement["order_id"])
    except (KeyError,ValueError,ArithmeticError,TypeError,AttributeError):return _unknown()

def stats(rows):
    if not rows:return dict(N=0,net=None,pf=None,ev=None,wr=None,mfe_usdt=None,mae_usdt=None,excursion_N=0)
    a=[r[1] for r in rows];wins=sum(x>0 for x in a);gp=sum(x for x in a if x>0);gl=-sum(x for x in a if x<0)
    path=[r[2] for r in rows if r[2] is not None and None not in r[2]]
    return dict(N=len(a),net=float(sum(a)),pf=float(gp/gl) if gl else None,ev=float(sum(a)/len(a)),wr=wins/len(a),
                mfe_usdt=float(sum(x[0] for x in path)/len(path)) if path else None,
                mae_usdt=float(sum(x[1] for x in path)/len(path)) if path else None,excursion_N=len(path))

def summarize(pairs,asof,grants=frozenset()):
    """One event per preregistered selection; conflicting variants quarantine, never outcome-pick.
    Metrics only on BOTH-arm settled intersection. Unknown/no-fill/reject remain denominators.
    This function does not set policy status, infer economic absence, or authorize trading.
    """
    if type(pairs) is not list or len(pairs)>MAX_ROWS or not utc(asof):raise ValueError("UNBOUNDED_INPUT")
    groups={};invalid=0
    for pair in pairs:
        try:
            s=pair["selection"];k=key(s)
            if k is None or s["D0"]>asof or not proof(grants,"FROZEN_SELECTION",s):raise ValueError("UNBOUND_SELECTION")
            groups.setdefault(k,{})[digest(pair)]=pair
        except (TypeError,ValueError,KeyError):invalid+=1
    counts={"A":Counter(),"B":Counter()};pairs_confirmed=[];verified_settlements=[];conflicts=0;pair_issues=0
    for group in groups.values():
        if len(group)!=1:
            conflicts+=1;continue
        r=next(iter(group.values()));sel=r["selection"]
        a,b=(observe(sel,arm,r.get(arm),asof,grants) for arm in ("A","B"))
        counts["A"][a[0]]+=1;counts["B"][b[0]]+=1
        verified_settlements.extend((sel["population"],r) for r in (a,b) if r[0]=="SETTLED")
        if a[0]==b[0]=="SETTLED":
            if a[3][0]!=b[3][0] or any(x==y for x,y in zip(a[3][1:],b[3][1:])):
                pair_issues+=1
            else:pairs_confirmed.append((sel["population"],a,b))
    # Never count the same underlying fill, settlement or order under another event within an arm.
    reused=Counter((pop,i,v) for pop,r in verified_settlements for i,v in enumerate(r[3][1:]))
    good=[(pop,a,b) for pop,a,b in pairs_confirmed if all(reused[(pop,i,v)]==1 for r in (a,b) for i,v in enumerate(r[3][1:]))]
    alias_excluded=len(pairs_confirmed)-len(good)
    scopes={}
    for pop in ("PAPER_RECEIPTS","DETACHED_REPLAY","SYNTHETIC_ONLY"):
        q=[(a,b) for x,a,b in good if x==pop]
        scopes[pop]=dict(A=stats([x[0] for x in q]),B=stats([x[1] for x in q]),
            paired_delta_usdt=float(sum(b[1]-a[1] for a,b in q)) if q else None)
    return dict(version=VERSION,active=False,inputs=len(pairs),unbound_input_rows=invalid,unique_events=len(groups),conflicting_events=conflicts,
        mismatched_size_or_identity=pair_issues,alias_excluded=alias_excluded,coverage={k:{s:v[s] for s in STATES} for k,v in counts.items()},
        paired_settled=len(good),results=scopes)
