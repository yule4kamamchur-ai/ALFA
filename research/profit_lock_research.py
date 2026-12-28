"""PR163 Profit Lock hypotheses, OFF by default, local closed-bar research only.

This module does not import ALFA runtime, alter orders, state, or source data.
Exposure, quote and funding evidence are not inferred from candle paths.
"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, InvalidOperation
from math import isfinite
import json
from pathlib import Path
import re

BASE = "44e5c701ccd771151e233661fb3551161794ab28"
MINUTE = 60_000
HORIZON = 24 * 60 * MINUTE
ARMS = ("FIXED", "STRUCTURAL_ATR", "STRUCTURAL_AFTER_FIXED", "M15_TRAILING",
        "DYNAMIC_ATR", "TREND_STRENGTH", "MOMENTUM_WEAKENING",
        "AFTER_NATIVE_TP", "CAUSAL_SWING_MINMAX")
SHA = re.compile(r"^[0-9a-f]{40}$")
COST_FIELDS = ("entry_fee_rate", "entry_slip_rate", "exit_fee_rate",
               "exit_slip_rate", "spread_cost_rate", "funding_reserve_rate")
SOURCE = "CLOSED_M1_BAR_PROXY_NOT_EXECUTION"


class Unknown(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Unknown(reason)


def number(value):
    return type(value) in (float, int) and isfinite(value)


def positive(value):
    return number(value) and value > 0


def clock(value):
    return type(value) is int and value > 0


def grid(value, tick):
    try:
        return positive(value) and positive(tick) and Decimal(str(value)) % Decimal(str(tick)) == 0
    except (InvalidOperation, ValueError, OverflowError):
        return False


def verified_tick(trade, witness, decision_ms):
    """No guess from precision, current mark, fallback or unverified contract tick."""
    require(isinstance(witness, dict) and witness.get("trend_tick_valid") is True
            and witness.get("symbol") == trade.get("symbol")
            and positive(witness.get("tick"))
            and clock(witness.get("observed_ms")) and witness["observed_ms"] <= decision_ms,
            "UNKNOWN_TICK")
    require(isinstance(witness.get("source_ref"), str) and SHA.fullmatch(witness["source_ref"])
            and isinstance(witness.get("source_blob"), str) and SHA.fullmatch(witness["source_blob"]),
            "UNKNOWN_TICK_SOURCE")
    tick = witness["tick"]
    require(trade.get("tick") is None or positive(trade["tick"]) and trade["tick"] == tick,
            "TICK_MISMATCH")
    require(grid(trade["initial_stop"], tick) and grid(trade["tp"], tick), "OFF_GRID_BARRIER")
    return tick


def round_stop(raw, trade, witness, decision_ms, *, favorable=False):
    """Structural stops round away from price; fixed modeled floor rounds favorable.
    Both refuse missing/stale/invalid tick attestations; never silently fallback.
    """
    tick = verified_tick(trade, witness, decision_ms)
    side = trade["side"]
    require(type(side) is int and side in (-1, 1) and positive(raw), "INVALID_STOP")
    try:
        direction = side if favorable else -side
        q = (Decimal(str(raw)) / Decimal(str(tick))).to_integral_value(
            rounding=ROUND_CEILING if direction > 0 else ROUND_FLOOR)
        out = float(q * Decimal(str(tick)))
    except (InvalidOperation, ArithmeticError, ValueError):
        raise Unknown("INVALID_ROUNDING") from None
    require(positive(out) and grid(out, tick), "INVALID_ROUNDED_GRID")
    return out


def trade_geometry(t):
    require(isinstance(t, dict) and type(t.get("symbol")) is str and t["symbol"]
            and type(t.get("id")) is str and t["id"]
            and type(t.get("side")) is int and t["side"] in (-1,1)
            and clock(t.get("opened_ts")) and all(positive(t.get(k)) for k in
                ("entry", "initial_stop", "tp")), "POSITION")
    require(t["side"]*(t["entry"]-t["initial_stop"]) > 0 and
            t["side"]*(t["tp"]-t["entry"]) > 0, "GEOMETRY")
    require(t.get("runner") is True and t.get("tp1_enabled") is False, "UNSUPPORTED_LIFECYCLE")
    risk=abs(t["entry"]-t["initial_stop"])
    require(positive(risk), "RISK")
    return risk


def rates(t):
    c=t.get("modeled_costs")
    require(isinstance(c,dict) and all(number(c.get(k)) and 0<=c[k]<=.02
            for k in COST_FIELDS), "UNKNOWN_MODELED_COSTS")
    a=c.get("known_funding_debit_r")
    require(number(a) and a>=0, "UNKNOWN_FUNDING_RESERVE")
    return c


def fixed_floor(t, witness, ts, goal_r):
    """Native fixed-floor cost iteration from DNA v171 protect; not native lifecycle.
    4 iterations with explicit rates, stress .0004 and frozen funding reserve.
    Dynamic accrued funding unavailable remains a research assumption, never net P&L.
    """
    risk=trade_geometry(t);c=rates(t); e=t["entry"];side=t["side"]
    require(number(goal_r) and goal_r>=0, "INVALID_LOCK_GOAL")
    p=e+side*goal_r*risk
    for _ in range(4):
        cost=(c["entry_fee_rate"]+c["entry_slip_rate"])*e
        cost+=(c["exit_fee_rate"]+c["exit_slip_rate"]+c["spread_cost_rate"])*p
        cost+=.0004*max(e,p)+c["funding_reserve_rate"]*e+c["known_funding_debit_r"]*risk
        p=e+side*(goal_r*risk+cost)
    return round_stop(p,t,witness,ts,favorable=True)


def _m1(rows, asof):
    require(isinstance(rows,list) and clock(asof), "BAR_INPUT")
    out={}
    for b in rows:
        require(isinstance(b,dict) and type(b.get("t")) is int, "BAR_CLOCK")
        t=b["t"]*1000
        if t+MINUTE>asof:
            continue
        require(t>0 and t%MINUTE==0, "BAR_ALIGNMENT")
        known=b.get("received_ms",t+MINUTE)
        require(clock(known) and known>=t+MINUTE, "BAR_RECEIPT")
        if known>asof:
            continue  # Malformed not-yet-known payload cannot change an earlier prefix.
        o,h,l,c=(b.get(k) for k in "ohlc")
        require(all(positive(v) for v in (o,h,l,c)) and l<=min(o,c)<=max(o,c)<=h, "BAR_OHLC")
        v=(t,o,h,l,c,known)
        require(t not in out or out[t]==v,"CONFLICTING_BAR")
        out[t]=v
    return out


def _aggregate(m1, minutes):
    span=minutes*MINUTE; n=minutes; out=[]
    for t in sorted({k//span*span for k in m1}):
        rows=[m1.get(t+i*MINUTE) for i in range(n)]
        if all(b is not None for b in rows):
            out.append((t,rows[0][1],max(b[2] for b in rows),min(b[3] for b in rows),
                        rows[-1][4],max(b[5] for b in rows)))
    return out


def _window(frames, minutes, ts, n=15):
    step=minutes*MINUTE; end=ts//step*step
    bars=[b for b in frames if end-n*step<=b[0]<end and b[5]<=ts]
    if len(bars)!=n or any(b[0]!=end-n*step+i*step for i,b in enumerate(bars)):
        return None
    return bars


def _atr(bars):
    if not bars or len(bars)<2:return None
    a=sum(max(b[2],a[4])-min(b[3],a[4]) for a,b in zip(bars,bars[1:]))/(len(bars)-1)
    return a if positive(a) else None


def _efficiency(bars, side):
    if not bars:return None
    move=sum(abs(b[4]-a[4]) for a,b in zip(bars,bars[1:]))
    return max(-1.,min(1.,side*(bars[-1][4]-bars[0][4])/move)) if move>0 else 0.


def _edge(bars,side):
    return min(b[3] for b in bars) if side==1 else max(b[2] for b in bars)


def pivot_stops(t,witness,frames,ts,price,*,atr_buffer):
    """PR163 _levels reimplemented with strict source tick guard and no future.
    2+2 confirmed pivot; every later observed bar must stay strictly outside it.
    """
    tick=verified_tick(t,witness,ts);side=t["side"];c=[]
    for minutes in (5,15):
        b=_window(frames[minutes],minutes,ts)
        a=_atr(b)
        if not a:continue
        v=[x[3 if side==1 else 2] for x in b]
        for i in range(2,13):
            level=v[i]
            if b[i][0]<t["opened_ts"] or any(side*(x-level)<=0 for x in v[i-2:i]+v[i+1:]):
                continue
            if side*(price-level)<=0:continue
            buffer=max(tick,a*.25) if atr_buffer else tick
            raw=level-side*buffer
            if positive(raw):c.append(round_stop(raw,t,witness,ts))
    return c


def proposals(arm,t,witness,frames,ts,peak,price,old):
    side=t["side"];e=t["entry"];risk=abs(e-t["initial_stop"])
    tick=verified_tick(t,witness,ts)
    if ts<witness["observed_ms"] or peak<1-1e-10:return old
    be=fixed_floor(t,witness,ts,0.);floors=[be]
    fixed_trigger=peak>=1.5-1e-10
    fixed=False
    if arm!="STRUCTURAL_ATR" and fixed_trigger:
        lock=fixed_floor(t,witness,ts,.4)
        floors.append(lock)
        fixed=(side*(old-lock)>=-1e-12 or side*(price-lock)>=tick-1e-12)
    alt=[]
    # Structural-only arm competes after valid BE; the other structural arm
    # waits until the fixed +1.5R trigger. No partials or explicit exits.
    if arm=="STRUCTURAL_ATR" or arm=="STRUCTURAL_AFTER_FIXED" and fixed:
        alt=pivot_stops(t,witness,frames,ts,price,atr_buffer=True)
    elif arm=="CAUSAL_SWING_MINMAX" and fixed:
        alt=pivot_stops(t,witness,frames,ts,price,atr_buffer=False)
    elif arm=="M15_TRAILING" and fixed:
        b=_window(frames[15],15,ts);a=_atr(b)
        raw=(_edge(b[-3:],side)-side*max(tick,.25*a)) if a else None
        if positive(raw):alt=[round_stop(raw,t,witness,ts)]
    elif arm in ("DYNAMIC_ATR","TREND_STRENGTH","MOMENTUM_WEAKENING") and fixed:
        b=_window(frames[5],5,ts);a=_atr(b);er=_efficiency(b,side)
        if a and er is not None:
            if arm=="DYNAMIC_ATR":
                mult=2. if er>=.6 else 1. if er<=.3 else 1.5
                raw=price-side*max(tick,mult*a)
            elif arm=="TREND_STRENGTH":
                n=8 if er>=.6 else 3 if er<=.3 else 5
                raw=_edge(b[-n:],side)-side*max(tick,.25*a)
            else:
                weakening=all(side*(x[4]-y[4])<0 for y,x in zip(b[-4:-1],b[-3:]))
                raw=_edge(b[-3:],side)-side*max(tick,.25*a) if weakening else None
            if positive(raw):alt=[round_stop(raw,t,witness,ts)]
    elif arm=="AFTER_NATIVE_TP" and fixed and peak>=side*(t["tp"]-e)/risk-1e-10:
        floors.append(fixed_floor(t,witness,ts,.6*peak))
        alt=pivot_stops(t,witness,frames,ts,price,atr_buffer=True)
    # Cost-aware floor, monotone and at least one confirmed tick from the
    # closed mark. No back-fill of a crossed protected stop.
    valid=[]
    for x in floors+alt:
        if x and grid(x,tick) and side*(x-old)>tick*.5 and side*(price-x)>=tick-1e-12 and side*(x-be)>=-1e-12:
            valid.append(x)
    return max(valid,key=lambda x:side*x) if valid else old


def _unknown(reason,identity=None):
    return dict(status=reason,source=SOURCE,trade_id=identity,arms={a:{"status":reason,"gross_r_proxy":None,
        "net_r":None,"mfe_capture_proxy":None,"giveback_proxy":None} for a in ARMS})


def replay(trade,bars,witness,asof_ms):
    """Replay a frozen runner on bar-close proxies. 24h common horizon from fill.
    No real quote/funding settlement, synthetic returns never actual PAPER.
    """
    try:
        risk=trade_geometry(trade);require(clock(asof_ms) and trade["opened_ts"]<=asof_ms,"ASOF")
        rates(trade)
        # Validate provenance and grid before a single proposal; later verified
        # witness may not authorize changes before its observed timestamp.
        tick=verified_tick(trade,witness,asof_ms)
        first=((trade["opened_ts"]+MINUTE-1)//MINUTE)*MINUTE
        end=min(asof_ms//MINUTE*MINUTE,(trade["opened_ts"]+HORIZON)//MINUTE*MINUTE)
        m1=_m1(bars,asof_ms)
        require(end>first,"NO_COMPLETE_POST_FILL_M1")
        path=[m1.get(t) for t in range(first,end,MINUTE)]
        require(all(b is not None for b in path),"PATH_GAP")
        require(all(b[5]<=b[0]+MINUTE for b in path),"MISSING_CAUSAL_RECEIPT")
        side=trade["side"];e=trade["entry"];target=trade["tp"]
        if first!=trade["opened_ts"]:
            part=m1.get(first-MINUTE)
            require(part is not None and part[5]<=first,"PARTIAL_ENTRY_UNOBSERVED")
            could_stop=(part[3]<=trade["initial_stop"] if side==1 else part[2]>=trade["initial_stop"])
            could_arm=side*((part[2] if side==1 else part[3])-e)>=risk-1e-12
            could_target=side*((part[2] if side==1 else part[3])-target)>=0
            require(not (could_stop or could_arm or could_target),"UNKNOWN_PARTIAL_ENTRY_ORDER")
        frames={m:_aggregate(m1,m) for m in (5,15)}
        def favorable(b):return side*((b[2] if side==1 else b[3])-e)/risk
        full_peak=max(0.,max(favorable(b) for b in path))
        arms={}
        for arm in ARMS:
            stop=trade["initial_stop"];peak=0.;trigger=None;updates=[];terminal=None
            for b in path:
                t,o,h,l,close,known=b;ts=t+MINUTE
                # Stop takes precedence; favorable wick in stop bar is NOT credited.
                stop_hit=l<=stop if side==1 else h>=stop
                if stop_hit:
                    px=min(o,stop) if side==1 else max(o,stop)
                    gross=side*(px-e)/risk
                    terminal=dict(status="CHART_STOP_PROXY",exit_ts=ts,exit_price_proxy=px,
                        gross_r_proxy=gross,net_r=None,mfe_before_exit_proxy=peak,
                        giveback_proxy=max(0.,peak-gross),
                        mfe_capture_proxy=max(0.,gross)/peak if peak>0 else None,
                        returned_to_loss_after_1R=bool(trigger and gross<0),
                        same_bar_target_order_unknown=side*((h if side==1 else l)-target)>=0)
                    break
                peak=max(peak,favorable(b))
                if trigger is None and peak>=1-1e-10:trigger=ts
                # No proposal before exact tick witness became known.
                if ts<witness["observed_ms"]:continue
                try:new=proposals(arm,trade,witness,frames,ts,peak,close,stop)
                except Unknown:continue
                if side*(new-stop)>tick*.5:
                    updates.append((ts,new));stop=new
            if terminal is None:
                terminal=dict(status="CENSORED",exit_ts=None,exit_price_proxy=None,gross_r_proxy=None,
                    net_r=None,mfe_before_exit_proxy=peak,giveback_proxy=None,mfe_capture_proxy=None,
                    returned_to_loss_after_1R=None,same_bar_target_order_unknown=None)
            terminal.update(first_1R_known_ms=trigger,stop_updates=len(updates),last_stop=stop,
                            first_update=updates[0] if updates else None)
            if terminal["exit_ts"]:
                later=[b for b in path if b[0]>=terminal["exit_ts"]]
                terminal["later_native_target_touch_proxy"]=any(side*((b[2] if side==1 else b[3])-target)>=0 for b in later)
                terminal["full_path_mfe_minus_exit_proxy"]=max(0.,full_peak-terminal["gross_r_proxy"])
            else:
                terminal.update(later_native_target_touch_proxy=None,full_path_mfe_minus_exit_proxy=None)
            arms[arm]=terminal
        baseline=arms["FIXED"]
        for a in arms.values():
            a["earlier_than_fixed_proxy"]=(a["exit_ts"]<baseline["exit_ts"]) if a["exit_ts"] and baseline["exit_ts"] else None
        return dict(status="CHART_PROXY_ONLY",source=SOURCE,trade_id=trade["id"],
            bar_receipt_scope="SOURCE_RECEIPTS_OR_EXPLICIT_BAR_CLOSE_PROXY",
            first_complete_m1=first,partial_entry_excluded=first!=trade["opened_ts"],
            horizon_end=end,complete_horizon=end==(trade["opened_ts"]+HORIZON)//MINUTE*MINUTE,
            bar_count=len(path),full_path_mfe_proxy=full_peak,tick_verified=True,
            cost_status="MODEL_RESERVE_NOT_SETTLED",arms=arms)
    except (Unknown,KeyError,TypeError,ArithmeticError,ValueError,AttributeError) as e:
        identity=trade.get('id') if isinstance(trade,dict) and isinstance(trade.get('id'),str) else None
        return _unknown(str(e) if isinstance(e,Unknown) else "UNKNOWN_INPUT",identity)


def aggregate(results):
    """Dedup identical trades, exclude conflicting or unknown identity rows.
    Matched complete terminal cohort separate from per-arm terminal totals.
    """
    unique={};duplicate_n=unknown_identity_n=0;conflicts=set()
    for row in results:
        identity=row.get("trade_id")
        if not isinstance(identity,str) or not identity:
            unknown_identity_n+=1;continue
        if identity in conflicts:duplicate_n+=1;continue
        if identity in unique:
            duplicate_n+=1
            if unique[identity]!=row:
                conflicts.add(identity);del unique[identity]
        else:unique[identity]=row
    kept=list(unique.values());out={}
    common=[r for r in kept if r.get("complete_horizon") is True and all(
        r["arms"][a]["status"]=="CHART_STOP_PROXY" for a in ARMS)]
    base_sum=sum(r["arms"]["FIXED"]["gross_r_proxy"] for r in common) if common else None
    def total(rows,k):
        v=[r[k] for r in rows if number(r.get(k))]
        return sum(v) if v else None
    def capture(rows):
        v=[r["mfe_capture_proxy"] for r in rows if number(r.get("mfe_capture_proxy"))]
        return sum(v)/len(v) if v else None
    for arm in ARMS:
        statuses=Counter(r["arms"][arm]["status"] for r in kept)
        terminal=[r["arms"][arm] for r in kept if r["arms"][arm]["status"]=="CHART_STOP_PROXY"]
        matched=[r["arms"][arm] for r in common]
        matched_sum=total(matched,"gross_r_proxy")
        out[arm]=dict(status_counts=dict(statuses),terminal_proxy_n=len(terminal),
            gross_r_proxy_sum=total(terminal,"gross_r_proxy"),net_r=None,pf=None,
            mean_mfe_capture_proxy=capture(terminal),giveback_proxy_sum=total(terminal,"giveback_proxy"),
            earlier_than_fixed_proxy=sum(r.get("earlier_than_fixed_proxy") is True for r in terminal),
            later_native_target_touch_proxy=sum(r.get("later_native_target_touch_proxy") is True for r in terminal),
            returned_to_loss_after_1R=sum(r.get("returned_to_loss_after_1R") is True for r in terminal),
            matched=dict(n=len(matched),gross_r_proxy_sum=matched_sum,
                gross_delta_vs_fixed_proxy=matched_sum-base_sum if matched_sum is not None else None,
                giveback_proxy_sum=total(matched,"giveback_proxy"),mean_mfe_capture_proxy=capture(matched),
                earlier_than_fixed=sum(r.get("earlier_than_fixed_proxy") is True for r in matched),
                later_target_touch=sum(r.get("later_native_target_touch_proxy") is True for r in matched),
                returned_to_loss=sum(r.get("returned_to_loss_after_1R") is True for r in matched)))
    return dict(source=SOURCE,n=len(kept),input_n=len(results),duplicate_n=duplicate_n,
                conflict_identity_n=len(conflicts),unknown_identity_n=unknown_identity_n,
                matched_complete_terminal_n=len(common),arms=out,execution_pairs=0)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--research",action="store_true",help="Explicit OFF-by-default local replay")
    p.add_argument("--input",type=Path)
    args=p.parse_args()
    if not args.research:
        print(json.dumps({"status":"OFF","market_gets":0,"native_mutations":0}));return
    if args.input is None:p.error("--input required")
    data=json.loads(args.input.read_bytes())
    rows=[replay(x["trade"],x["bars"],x.get("tick_witness"),x["asof_ms"]) for x in data]
    print(json.dumps({"summary":aggregate(rows),"rows":rows},allow_nan=False,sort_keys=True))


if __name__=="__main__":
    main()
