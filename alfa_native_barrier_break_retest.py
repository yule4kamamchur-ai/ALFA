"""OFF-only causal prior-observed barrier break/retest research.

No engine import, routing, sizing authority, I/O, live order or target override.
Only immutable caller-supplied exact prior native target receipt can start an
observation. A new decision must use existing native nearest structural target
policy; this helper does not skip previously known or currently live targets.
"""
from __future__ import annotations
import hashlib,json,math,os
import mexc_early_v1687 as early
import mexc_supertrend_v166 as st
import mexc_entry_v1683 as legacy
from mexc_potential_v1684 import complete
from mexc_direction import signal_event_key

FLAG="ALFA_NATIVE_BARRIER_BREAK_RETEST_ENABLED"
MODEL="NATIVE_BARRIER_BREAK_RETEST_V1"
M1=60000
M5=300000
MAX_OBS_TO_BREAK_OPEN=1800000
MAX_BREAK_AGE=600000
MAX_FIRST_RETEST=300000
MAX_RETEST_AGE=180000
TFS=("M5","M15","H1")
STATES=("TREND","TRANSITION")

def enabled():return os.getenv(FLAG,"false").lower()=="true"
def num(x):return type(x) in (int,float) and math.isfinite(x)
def pos(x):return num(x) and x>0
def clk(x):return type(x) is int and x>0
def digest(x,n=64):return type(x) is str and len(x)==n and all(c in "0123456789abcdef" for c in x)
def eq(a,b,tick):return num(a) and num(b) and abs(a-b)<=tick*1e-6
def valid_side(v):return type(v) is int and v in (-1,1)

def _proof(receipt,tick,symbol,side):
    """Return exact barrier edge and immutable receipt identity or None.
    A nearest price alone is not a zone's distal boundary.
    """
    if not isinstance(receipt,dict) or not valid_side(side):return None
    r=receipt
    if r.get("symbol")!=symbol or r.get("side")!=side or r.get("scope")!="ALLOWED":return None
    if not all(digest(r.get(k),n) for k,n in (("snapshot_sha",40),("event_sha256",64),("signal_sha256",64))):return None
    if not clk(r.get("observed_ms")) or not pos(r.get("prior_quote")):return None
    if r.get("identity_status")!="EVENT_OBSERVED" or not r.get("route"):return None
    nearest=r.get("nearest")
    if not isinstance(nearest,dict) or nearest.get("source_status")!="OBSERVED" or ("band" not in nearest or nearest["band"] is not None):return None
    rr=nearest.get("gross_rr")
    if not pos(rr) or rr>=1.70 or not pos(nearest.get("tp_price")) or type(nearest.get("source_trace_omitted")) is not int or nearest["source_trace_omitted"]!=0:return None
    p=nearest.get("representative")
    if not isinstance(p,dict) or p.get("timeframe") not in TFS:return None
    known=p.get("confirmed_ms")
    if not clk(known) or known>r["observed_ms"] or not pos(p.get("source_price")):return None
    proximal=p["source_price"]
    if not eq(nearest["tp_price"],proximal,tick):return None
    if p.get("source_type")=="SWING":
        if p.get("native_crossed") is not False or p.get("native_untouched") is not True:return None
        center=p.get("pivot_center_ms")
        depth_confirm_ms={"M5":900000,"M15":1800000,"H1":7200000}
        if not clk(center) or known-center!=depth_confirm_ms[p["timeframe"]]:return None
        edge=proximal
    elif p.get("source_type")=="OPPOSING_ZONE":
        z=r.get("exact_zone")
        if (not isinstance(z,dict) or p.get("native_untouched") is not True or type(p.get("zone_touch_count")) is not int or p["zone_touch_count"]!=0
            or p.get("native_crossed") is True or not p.get("zone_kind")
            or z.get("receipt_snapshot_sha")!=r["snapshot_sha"] or not eq(z.get("source_price"),proximal,tick)
            or type(z.get("source_match_count")) is not int or z["source_match_count"]!=1
            or z.get("witness_kind") not in ("NATIVE_EXACT_ZONE_RECEIPT","NATIVE_CAUSAL_ZONE_RECONSTRUCTION","BINANCE_PROXY_CAUSAL_ZONE_RECONSTRUCTION")
            or not digest(z.get("source_identity_sha256"))
            or z.get("source_kind")!=p.get("zone_kind") or z.get("timeframe")!=p.get("timeframe") or z.get("confirmed_ms")!=known
            or not pos(z.get("low")) or not pos(z.get("high")) or z["high"]<=z["low"]):return None
        if not eq(proximal,z["low"] if side==1 else z["high"],tick):return None
        if z["witness_kind"]=="NATIVE_EXACT_ZONE_RECEIPT":
            native_id=hashlib.sha256(json.dumps(p,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
            if not (eq(p.get("zone_low"),z["low"],tick) and eq(p.get("zone_high"),z["high"],tick) and z["source_identity_sha256"]==native_id):return None
        edge=z["high"] if side==1 else z["low"]
    else:return None
    # Prior side quote must be before the proximal obstruction, not beyond it.
    if side*(proximal-r["prior_quote"])<tick-1e-12:return None
    if abs(edge/tick-round(edge/tick))>1e-5:return None
    ident=hashlib.sha256(json.dumps([r["snapshot_sha"],r["event_sha256"],r["signal_sha256"],symbol,side,
                     p["source_type"],p["timeframe"],known,proximal,edge],separators=(",",":")).encode()).hexdigest()
    return dict(receipt_id=ident,observed=r["observed_ms"],edge=edge,proximal=proximal,source=p,prior_event_hash=r["event_sha256"])

def _aligned(fifteen,hour,now,side):
    c=st.context(fifteen,hour,now)
    return c if c and c["state"] in STATES and c["side"]==side and c["h1_side"]==side else None

def propose(sc,base,receipt,now,*,m1,m5,m15,h1,spec,consumed=(),force=False,first_touch_strict=False):
    """One non-executing proposal with native raw geometry reference.
    A fresh target must be evaluated separately after the new event.
    Consumption keys are supplied by the offline caller, never mutated here.
    """
    if not (force is True or enabled()):return None,"OFF"
    try:
        tick=float(base["tick"]);bid=float(base["bid"]);ask=float(base["ask"]);qt=base["quote_ts"]
        if not (clk(now) and clk(qt) and pos(tick) and pos(bid) and pos(ask) and bid<=ask and 0<=now-qt<=60000
            and all(base.get(k) for k in ("quote_valid","analysis_fresh","trend_tick_valid","contract_spec"))):
            return None,"DATA_UNAVAILABLE"
        side=receipt.get("side") if isinstance(receipt,dict) else None
        proof=_proof(receipt,tick,base["symbol"],side)
        if proof is None:return None,"PRIOR_BARRIER_UNPROVEN"
        observed=proof["observed"];edge=proof["edge"]
        if observed>qt:return None,"PRIOR_BARRIER_FUTURE"
        if proof["receipt_id"] in consumed or proof["prior_event_hash"] in consumed:return None,"PRIOR_RECEIPT_CONSUMED"
        m=complete(m1,M1,now);f=complete(m5,M5,now);z=complete(m15,900000,now);h=complete(h1,3600000,now)
        if not (st.valid_bars(m,M1,16) and 0<=now-m[-1].ts-M1<M1 and st.valid_bars(f,M5,17) and 0<=now-f[-1].ts-M5<M5):
            return None,"DATA_UNAVAILABLE"
        current=_aligned(z,h,now,side)
        if not current:return None,"HTF_DIRECTION_UNCONFIRMED"
        # Exact contiguous first M5 closed crossover after prior observation;
        # no reuse after earlier crossing (including overlapping partial bar).
        obs_open=observed-observed%M5
        path=[b for b in f if b.ts>=obs_open]
        if [b.ts for b in path]!=list(range(obs_open,now-now%M5,M5)):
            return None,"M5_PATH_UNAVAILABLE"
        crossed=next((b for b in path if side*(b.close-edge)>=tick-1e-12),None)
        if crossed is None:return None,"NO_CLOSED_BARRIER_BREAK"
        if crossed.ts<=observed:return None,"CROSS_DURING_RECEIPT_BAR"
        if crossed.ts-observed>MAX_OBS_TO_BREAK_OPEN:return None,"PRIOR_BARRIER_EXPIRED"
        bk=crossed.ts+M5
        if not 0<=now-bk<MAX_BREAK_AGE:return None,"STALE_BREAK"
        prefix=[b for b in f if b.ts<=crossed.ts]
        if len(prefix)<18 or side*(edge-prefix[-2].close)<tick-1e-12:
            return None,"PRIOR_SIDE_OR_TRIGGER_UNKNOWN"
        native=early.trigger(prefix,side,M5,tick,early.BOS,sc.atr)
        if native is None or native["known"]!=bk:return None,"NATIVE_BOS_NOT_CONFIRMED"
        a5=native["atr"];displacement=side*(crossed.close-edge)
        if not max(tick,.12*a5)-1e-12<=displacement<=a5+1e-12:return None,"BARRIER_DISPLACEMENT_INVALID"
        if not _aligned(z,h,bk,side):return None,"HTF_DIRECTION_UNCONFIRMED"
        later=[b for b in m if b.ts>=bk]
        if [b.ts for b in later]!=list(range(bk,now-now%M1,M1)):return None,"M1_PATH_UNAVAILABLE"
        first=None
        for bar in later:
            cut=bar.ts+M1;prior=[b for b in m if b.ts<bar.ts]
            if not st.valid_bars(prior,M1,16):return None,"M1_PREFIX_UNAVAILABLE"
            a=max(tick,sc.atr(prior));wick=bar.low if side==1 else bar.high
            if not pos(a):return None,"M1_PREFIX_UNAVAILABLE"
            if side*(wick-native["anchor"])<=0 or side*(bar.close-edge)<-.25*a:return None,"BARRIER_RETEST_INVALIDATED"
            if first is not None:continue
            qualifies=(cut-bk<=MAX_FIRST_RETEST and -max(tick,.25*a)<=side*(wick-edge)<=tick
                and side*(bar.close-edge)>=tick-1e-12 and side*(bar.close-bar.open)>=.20*a
                and side*(bar.close-prior[-1].close)>=.15*a and side*(bar.close-(bar.high+bar.low)/2)>=0)
            if qualifies:first=(bar,a,wick,cut)
            elif first_touch_strict is True and side*(wick-edge)<=tick:
                # Separate conservative predeclared arm: first touch must confirm; no later rescue.
                return None,"FIRST_ACTUAL_TOUCH_UNCONFIRMED"
        if first is None:return None,"NO_FIRST_CLOSED_RETEST"
        bar,a,anchor,known=first
        if not known<=qt or not 0<=now-known<MAX_RETEST_AGE:return None,"STALE_RETEST"
        rat=_aligned(z,h,known,side)
        if not rat:return None,"HTF_DIRECTION_UNCONFIRMED"
        quote=ask if side==1 else bid
        if (side*(quote-edge)<tick-1e-12 or abs(quote-bar.close)>.65*a or
            any(side*((x.low if side==1 else x.high)-anchor)<=0 or side*(x.close-edge)<0 for x in later if x.ts>=known)
            or side*(m[-1].close-m[-1].open)<-.85*a):return None,"CHASE_OR_RETEST_INVALIDATED"
        # Use unchanged native raw structural geometry only. Placeholder TP is
        # NOT an admitted target; new event requires the normal nearest engine.
        gctx={"atr":max(tick,rat["atr"]),"state":rat["state"]}
        trig=dict(side=side,level=edge,anchor=anchor,atr=a,ref=bar.close,known=known,bar_ts=bar.ts,tf="M1")
        raw,why=legacy._geometry(sc,base,spec,gctx,trig,[],[],legacy.STRUCTURE,quote,False,True)
        if raw is None:return None,why
        native_event=signal_event_key(base["symbol"],side,bk)
        event=hashlib.sha256(json.dumps([MODEL,base["symbol"],side,bk],separators=(",",":")).encode()).hexdigest()
        # One identity fixed by original break/retest; no per-cycle relabel.
        if event in consumed or native_event in consumed:return None,"NEW_EVENT_CONSUMED"
        return dict(model=MODEL,active_authority=False,mode="OFFLINE_RESEARCH",symbol=base["symbol"],side=side,
             order_type="MARKET",retest_policy="FIRST_ACTUAL_TOUCH_STRICT" if first_touch_strict is True else "FIRST_CONFIRMED_RETEST",
             event_id=event,native_break_event_key=native_event,entry=raw["entry"],raw_detector_stop=raw["stop"],
             original_structural_invalidation=raw["structural_stop"],target=None,requires_native_nearest_target=True,
             prior=proof,break_ms=bk,break_ts=crossed.ts,break_level=edge,native_break_anchor=native["anchor"],
             first_retest_ts=bar.ts,first_retest_known_ms=known,first_retest_anchor=anchor,quote_ts=qt,
             quote=quote,context=(current,rat),raw_geometry_reference=raw),"RESEARCH_PROPOSAL"
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError,IndexError):
        return None,"DATA_UNAVAILABLE"
