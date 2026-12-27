"""Offline static-bracket replay of explicitly labelled, archived ALFA ALT targets.

No exchange I/O, account state writes, strategy import, feature flag, or native
caller. Only a selected displayed-option cohort is observable in public state:
the interface does *not* claim a representative/paired origin population.
Frozen input manifest and Git blob IDs establish reproducibility. Funding
settlements and executable depth are not reconstructable from OHLC; fees,
spread, slippage and adverse funding reserve are explicitly modeled.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
from pathlib import Path
from typing import Mapping

D = Decimal
M = 60_000
TTL = 900_000
SYMBOLS = tuple(s + "_USDT" for s in ("SOL","LINK","LTC","APT","ORDI","SUI","NEAR","ETH","XRP","DOGE","BNB","AVAX"))
ORIGINS = ("ALTERNATIVE_BASE", "ALTERNATIVE_EXT")
ORDERS = ("MARKET", "LIMIT")
HORIZONS = (4, 6, 8, 12)
# Native pinned c6bc47e: alfa_runtime._PAPER_ENV + mexc_supertrend_v166,
# mexc_profit_v168.price_cost. No assumption of actual exchange fills/fees.
FEE = D(".0002")
SLIP = D(".0001")
EXTRA_SPREAD = D(".0004")
EXTRA_SLIP = D(".0004")
MIN_FUND = D(".0006")


def dec(value):
    if type(value) is bool or value is None:
        raise ValueError("missing numeric input")
    v = D(str(value))
    if not v.is_finite():
        raise ValueError("non-finite input")
    return v


def integer(value):
    if type(value) is not int:
        raise ValueError("missing integer input")
    return value


def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


@dataclass(frozen=True)
class Candidate:
    snapshot: str
    ts: int
    symbol: str
    origin: str
    order: str
    side: int
    route: str
    entry: D
    stop: D
    tp: D
    tick: D
    bid: D | None
    ask: D | None
    quote_ts: int | None
    funding_rate: D | None
    displayed_net_tp: D | None
    displayed_risk: D | None
    funded_preview: bool
    entry_source_known: bool
    eligibility_reason: str | None
    preview_qty: D | None = None

    @property
    def risk(self): return self.side * (self.entry-self.stop)

    @property
    def gross_rr(self): return self.side*(self.tp-self.entry)/self.risk

    @property
    def key(self):
        # No candidate event ID in public best-option row. Do not borrow
        # the instrument's active-trade signal ID: it may belong to another
        # setup. Collapse repeated exact geometry, even across episodes.
        return (self.symbol,self.origin,self.order,self.side,self.route,
                self.entry,self.stop,self.tp)

    def cost_fee_model(self, exit_price):
        if self.bid is None or self.ask is None:
            return None
        spread=EXTRA_SPREAD+(self.ask-self.bid)/(2*self.entry)
        return ((FEE+(SLIP if self.order=="MARKET" else D(0)))*self.entry+
                (FEE+SLIP+spread)*exit_price)/self.risk

    def risk_cap_tp_upper_bound(self):
        # Optimistic fractional-quantity screen, not executable sizing.
        # Contract steps, leverage/margin, portfolio capacity/slots and all
        # other native gates can only lower this maximum.
        gain=self.net_r(self.tp)[1]
        loss=self.net_r(self.stop)[1]
        if gain is None or loss is None or gain<=0 or loss>=0:return None
        rr=gain/(-loss)
        return D("7.50")*rr if rr<=5 else None

    def net_r(self, exit_price):
        cost=self.cost_fee_model(exit_price)
        if cost is None:return None,None
        net=self.side*(exit_price-self.entry)/self.risk-cost
        if self.funding_rate is None:return net,None
        stress=(EXTRA_SLIP*max(self.entry,exit_price)+
                max(MIN_FUND,18*max(D(0),self.side*self.funding_rate))*self.entry)/self.risk
        return net,net-stress


def optional_d(v):
    try:return dec(v)
    except (ValueError,ArithmeticError,TypeError):return None


def from_state(snapshot, state, instrument):
    """Extract only original explicitly labelled target geometry, without outcome data."""
    o=instrument.get("v168_best_potential") or {}
    if o.get("primary_target_origin") not in ORIGINS:
        return None
    try:
        ts=integer(state["updated_ts"]);symbol=instrument["symbol"]
        e,s,p,k=(dec(x) for x in (o["entry"],o["stop"],o["tp"],instrument["tick"]))
        side=integer(o["side"]);order=o["order_type"];route=o["route"]
        if (symbol not in SYMBOLS or order not in ORDERS or side not in (-1,1) or
            not isinstance(route,str) or not route or route=="MEMORY_RETEST" or
            min(e,s,p,k)<=0 or side*(e-s)<=0 or side*(p-e)<=0):
            raise ValueError("unsupported target geometry")
        # Tick alignment is exact Decimal. A malformed/rounded geometry is
        # unknown rather than silently snapped to a more favorable price.
        if any(x%k for x in (e,s,p)):raise ValueError("off-grid geometry")
        # Reject evidence whose own source timestamp is later than t0.
        for name in ("v171_entry","entry_zone"):
            w=o.get(name)
            if isinstance(w,dict):
                known=w.get("known")
                if known is not None and (type(known) is not int or not 0<known<=ts):
                    raise ValueError("future source")
                known=w.get("h1_known")
                if known is not None and (type(known) is not int or not 0<known<=ts):
                    raise ValueError("future H1 source")
        bid,ask=optional_d(instrument.get("bid")),optional_d(instrument.get("ask"))
        qt=instrument.get("quote_ts")
        if not (instrument.get("quote_valid") is True and type(qt) is int and
                0<=ts-qt<=M and bid is not None and ask is not None and 0<bid<ask):
            bid=ask=qt=None
        net=optional_d(o.get("net_tp_usd")); risk=optional_d(o.get("planned_loss_usd"))
        mark=o.get("primary_liquidation_proof") or {}
        # Only a matching native funded preview witness qualifies for the
        # funding-bound sample; this is still NOT actual final admission.
        proof=bool(mark and mark.get("symbol")==symbol and mark.get("side")==side
             and optional_d(mark.get("entry"))==e and optional_d(mark.get("initial_stop"))==s
             and optional_d(mark.get("original_tp"))==p
             and type(mark.get("verified_ts")) is int and mark["verified_ts"]==ts
             and optional_d(mark.get("contracts")) is not None and optional_d(mark.get("contracts"))>0
             and optional_d(mark.get("contract_size")) is not None and optional_d(mark.get("contract_size"))>0
             and type(mark.get("selected_leverage")) is int and 1<=mark["selected_leverage"]<=10
             and mark.get("status")=="CONSERVATIVE_TIER_STRESS_PASS_PAPER")
        money=bool(net is not None and risk is not None and 0<risk<=D("7.50") and net/risk<=5)
        src=o.get("v171_entry")
        source_bound=bool(isinstance(src,dict) and type(src.get("known")) is int and 0<src["known"]<=ts)
        qty=(optional_d(mark.get("contracts"))*optional_d(mark.get("contract_size"))) if proof else None
        candidate=Candidate(snapshot,ts,symbol,o["primary_target_origin"],order,side,route,e,s,p,k,bid,ask,qt,
                         optional_d(instrument.get("funding_rate")),net,risk,False,source_bound,
                         o.get("final_admission_reason") or o.get("reason"),qty)
        # Reconcile exact matching liquidation preview quantity with the
        # configured native reserve cost model. An entry anchor alone does
        # not authenticate the target's causal source/horizon or admission.
        gain=candidate.net_r(p)[1]
        loss=candidate.net_r(s)[1]
        if proof and money and gain is not None and loss is not None:
            gn=gain*candidate.risk*qty;ls=-loss*candidate.risk*qty
            if abs(gn-net)<=D(".01") and abs(ls-risk)<=D(".01"):
                candidate=replace(candidate,funded_preview=True)
        return candidate
    except (ValueError,ArithmeticError,TypeError,KeyError):
        return None


def quote_compatible(c):
    if c.bid is None or c.ask is None:return False
    p=c.ask if c.side==1 else c.bid
    if c.order=="MARKET":
        # Native direction-aware round to actual quote grid.
        rounded=(p/c.tick).to_integral_value(rounding=ROUND_CEILING if c.side==1 else ROUND_FLOOR)*c.tick
        return c.entry==rounded
    return c.side*(p-c.entry)>=c.tick


def parse_bar(b, now):
    try:
        t=integer(b["t"])*1000
        o,h,l,c=(dec(b[k]) for k in ("o","h","l","c"))
        if t%M or t+M>now or min(o,h,l,c)<=0 or not l<=min(o,c)<=max(o,c)<=h:return None
        return t,(o,h,l,c)
    except (ValueError,ArithmeticError,TypeError,KeyError):
        return None


def hit(c, b):
    o,h,l,cl=b
    return ((l<=c.stop if c.side==1 else h>=c.stop),
            (h>=c.tp if c.side==1 else l<=c.tp),
            (l<=c.entry-c.tick if c.side==1 else h>=c.entry+c.tick))


def result(c, reason, *, filled=False, opened=None, closed=None, exit_price=None):
    model,stress=c.net_r(exit_price) if exit_price is not None else (None,None)
    return dict(reason=reason,filled=filled,opened_ms=opened,closed_ms=closed,
                exit_price=str(exit_price) if exit_price is not None else None,
                net_r_model=float(model) if model is not None else None,
                net_r_stress=float(stress) if stress is not None else None)


def replay(c, bars: Mapping, h):
    """Exact frozen geometry, contiguous closed M1, conservative SL-first.

    LIMIT: full-bar strict one-tick, 15m TTL; a partial or missing bar can
    censor the entire chronology rather than falsely backdate a fill. The
    same-bar TP/entry ordering is unknown unless a stop is also observed.
    MARKET is hypothetical fill only at a matching decision-time executable
    quote. Timeout is a modeled last fully observed close at/before the
    horizon, and never asserts exact exit execution or actual portfolio P&L.
    """
    if h not in HORIZONS:raise ValueError("unsupported horizon")
    if c.gross_rr<2:return result(c,"GEOMETRY_REJECT")
    if not quote_compatible(c):return result(c,"UNKNOWN_QUOTE")
    t=c.ts//M*M; filled=c.order=="MARKET"; opened=c.ts if filled else None
    expiry=c.ts+TTL; last=None; last_ts=None
    while True:
        deadline=(opened+h*3600_000) if filled else expiry
        if t>=deadline:
            if not filled:return result(c,"LIMIT_EXPIRED",closed=expiry)
            return result(c,"TIMEOUT",filled=True,opened=opened,closed=last_ts,exit_price=last)
        b=bars.get(t)
        if b is None:return result(c,"UNKNOWN_MISSING_M1",filled=filled,opened=opened)
        sl,tp,touch=hit(c,b)
        # Partial bar may contain movement before placement or after expiry.
        # An entirely non-touching complete wick can rule out a barrier; if
        # a relevant barrier is touched, no causal sequencing is available.
        partial=t<c.ts or t+M>deadline
        if partial:
            if (sl or tp) if filled else (touch or tp):
                return result(c,"UNKNOWN_PARTIAL_BAR",filled=filled,opened=opened)
            if t+M>deadline:
                if not filled:return result(c,"LIMIT_EXPIRED",closed=expiry)
                return result(c,"TIMEOUT",filled=True,opened=opened,closed=last_ts,exit_price=last)
            t+=M; continue
        if not filled:
            if not touch:
                if tp:return result(c,"UNFILLED_TARGET",closed=t+M)
                t+=M;continue
            filled=True;opened=t+M
            if sl:
                gap=min(b[0],c.stop) if c.side==1 else max(b[0],c.stop)
                return result(c,"SL_FIRST",filled=True,opened=opened,closed=t+M,exit_price=gap)
            if tp:return result(c,"UNKNOWN_FILL_TARGET_ORDER",filled=False)
            last=b[3];last_ts=t+M;t+=M;continue
        if sl:
            gap=min(b[0],c.stop) if c.side==1 else max(b[0],c.stop)
            return result(c,"SL_FIRST",filled=True,opened=opened,closed=t+M,exit_price=gap)
        if tp:return result(c,"TP_FIRST",filled=True,opened=opened,closed=t+M,exit_price=c.tp)
        last=b[3];last_ts=t+M;t+=M


def stats(pairs):
    n=len(pairs);counts=Counter(r["reason"] for _,r in pairs)
    # Realized cumulative model R drawdown; simultaneous closes aggregated.
    # This does not represent margin-limited or marked portfolio DD.
    completed=sorted(((c,r) for c,r in pairs if r["net_r_model"] is not None),
                     key=lambda x:(x[1]["closed_ms"],x[0].key))
    v=[r["net_r_model"] for _,r in completed]
    pnl=0.;high=0.;mdd=0.
    simultaneous=defaultdict(float)
    for _,res in completed:simultaneous[res["closed_ms"]]+=res["net_r_model"]
    for t in sorted(simultaneous):
        pnl+=simultaneous[t];high=max(high,pnl);mdd=max(mdd,high-pnl)
    gp=sum(x for x in v if x>0);gl=-sum(x for x in v if x<0)
    stress=[r["net_r_stress"] for _,r in completed if r["net_r_stress"] is not None]
    known_fills=sum(r["filled"] for _,r in pairs)
    known_no=counts["LIMIT_EXPIRED"]+counts["UNFILLED_TARGET"]
    return dict(n=n,known_fills=known_fills,fill_unknown=n-known_fills-known_no,
                terminal=len(v),TP=counts["TP_FIRST"],SL=counts["SL_FIRST"],
                TIMEOUT=counts["TIMEOUT"],unfilled=counts["LIMIT_EXPIRED"]+counts["UNFILLED_TARGET"],
                unknown=sum(v for k,v in counts.items() if k.startswith("UNKNOWN")),
                wr=100*sum(x>0 for x in v)/len(v) if v else None,pf=gp/gl if gl else None,
                net_r=sum(v) if v else None,mdd_r=mdd if v else None,
                net_r_adverse_reserve=sum(stress) if len(stress)==len(v) and stress else None,
                actual_funding_pnl=None,reason_counts=dict(counts))


def load_archive(manifest, snapshots):
    spec=json.loads(Path(manifest).read_text());root=Path(snapshots)
    bars=defaultdict(dict);conflicts=defaultdict(set); candidates={};raw_origins=Counter();coverage=Counter()
    observed=[];missing=[];rejected=Counter();origins_seen=Counter();receipt_origins=Counter();receipt_unique=defaultdict(set)
    for row in sorted(spec["rows"],key=lambda r:r["epoch"]):
        if any(type(row.get(k)) is not str or len(row[k])!=40 or
               any(c not in "0123456789abcdef" for c in row[k]) for k in ("sha","blob")):
            raise ValueError("invalid manifest object identity")
        p=root/(row["sha"]+".json")
        if not p.exists():missing.append(row["sha"]);continue
        raw=p.read_bytes()
        if git_blob(raw)!=row["blob"]:raise ValueError("immutable blob mismatch")
        z=json.loads(raw);now=integer(z["updated_ts"])
        if now>integer(row["epoch"])*1000+999:raise ValueError("state timestamp later than immutable commit")
        observed.append(row["sha"])
        # Native exact receipts are a distinct eligible-pool population,
        # never substitute them for a displayed candidate or missing origin.
        receipts=((z.get("main_summary") or {}).get("decision_audit") or {}).get("native_dna_ab_receipts") or {}
        for receipt in receipts.get("records",[]):
            if not isinstance(receipt,dict):continue
            origin=receipt.get("origin") or "MISSING";v=receipt.get("variant_sha256")
            receipt_origins[origin]+=1
            if isinstance(v,str) and len(v)==64 and all(a in "0123456789abcdef" for a in v):receipt_unique[origin].add(v)
        for instrument in z["instruments"]:
            s=instrument["symbol"]
            if s not in SYMBOLS:continue
            coverage[s]+=1
            for b in instrument.get("chart_candles_1m",()):
                x=parse_bar(b,now)
                if x is None:continue
                t,val=x
                if t in bars[s] and bars[s][t]!=val:conflicts[s].add(t)
                else:bars[s][t]=val
            if row.get("candidates") is not True:continue
            opt=instrument.get("v168_best_potential") or {}
            origin=opt.get("primary_target_origin")
            if origin not in ORIGINS:continue
            raw_origins[origin]+=1;origins_seen[(s,origin)]+=1
            if opt.get("route")=="MEMORY_RETEST":
                rejected[(origin,"blocked_memory_retest")]+=1;continue
            c=from_state(row["sha"],z,instrument)
            if c is None:rejected[(origin,"invalid_or_missing_geometry")]+=1;continue
            prior=candidates.get(c.key)
            if prior is None or (c.ts,c.snapshot)<(prior.ts,prior.snapshot):candidates[c.key]=c
    for s,ts in conflicts.items():
        for t in ts:bars[s].pop(t,None)
    return candidates,bars,dict(anchor=spec["anchor"],planned=len(spec["rows"]),observed=len(observed),missing=missing,
       coverage={s:coverage[s] for s in SYMBOLS},m1_count={s:len(bars[s]) for s in SYMBOLS},
       conflicts={s:len(conflicts[s]) for s in SYMBOLS},raw_origins=dict(raw_origins),
       invalid_geometry={"|".join(k):v for k,v in rejected.items()},
       displayed_origin_observations={"|".join(k):v for k,v in origins_seen.items()},
       native_exact_receipt_observations=dict(receipt_origins),
       native_exact_receipt_unique_variants={k:len(v) for k,v in receipt_unique.items()})


def audit(manifest, snapshots):
    candidates,bars,coverage=load_archive(manifest,snapshots)
    cs=sorted(candidates.values(),key=lambda c:(c.ts,c.key))
    good=[c for c in cs if c.gross_rr>=2]
    table=[];per_candidate=[]
    for c in good:
        d={k:str(v) if isinstance(v,D) else v for k,v in asdict(c).items()}
        d["gross_rr"]=float(c.gross_rr)
        ub=c.risk_cap_tp_upper_bound()
        d["risk_cap_tp_upper_bound_usdt"]=float(ub) if ub is not None else None
        d["outcomes"]={str(h):replay(c,bars[c.symbol],h) for h in HORIZONS}
        per_candidate.append(d)
    for origin in ORIGINS:
        for order in ORDERS:
            pool=[(c,d) for c,d in zip(good,per_candidate) if c.origin==origin and c.order==order]
            for cohort in ("all_geometry","risk_cap_upper_bound","displayed_preliminary_tp","entry_source_liquidation_preview"):
                for min_tp in (None,) if cohort=="all_geometry" else (10,20):
                    chosen=[]
                    for c,d in pool:
                        if cohort=="risk_cap_upper_bound":
                            ub=c.risk_cap_tp_upper_bound()
                            if ub is None or ub<min_tp:continue
                        elif min_tp is not None:
                            if (c.displayed_net_tp is None or c.displayed_net_tp<min_tp or
                                c.displayed_risk is None or not 0<c.displayed_risk<=D("7.50") or
                                c.displayed_net_tp/c.displayed_risk>5):continue
                        if cohort=="entry_source_liquidation_preview" and not (c.funded_preview and c.entry_source_known):continue
                        chosen.append((c,d))
                    for h in HORIZONS:
                        table.append(dict(origin=origin,order=order,cohort=cohort,min_tp=min_tp,hours=h,
                          **stats([(c,d["outcomes"][str(h)]) for c,d in chosen])))
    return dict(mode="OFFLINE_SELECTED_PUBLIC_OPTION_STATIC_BRACKET",verdict="UNKNOWN",
                verdict_reason="Selected unpaired display cohort, no authenticated ALT_EXT funded admissions, fills or complete funding. No production authorization.",
                coverage=coverage,dedup_variants=len(cs),geometry_variants=len(good),
                dedup_by_origin=dict(Counter(c.origin for c in cs)),
                geometry_by_origin=dict(Counter(c.origin for c in good)),
                geometry_by_symbol={s:sum(c.symbol==s for c in good) for s in SYMBOLS},
                invalid_gross=len(cs)-len(good),table=table,rows=per_candidate)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True)
    p.add_argument("--snapshots",required=True)
    args=p.parse_args()
    print(json.dumps(audit(args.manifest,args.snapshots),sort_keys=True,allow_nan=False,indent=2))


if __name__=="__main__":
    main()
