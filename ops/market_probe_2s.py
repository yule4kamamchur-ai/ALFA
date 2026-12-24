"""Detached one-shot, public MEXC REST diagnostic. OFF unless explicitly called.
No scanner, order, account, disk, secret, or schedule. A REST observation is
not proof of continuous order flow, candle freshness, or executable fills.
"""
import argparse
import json
import os
import time
from decimal import Decimal, InvalidOperation

SYMBOL = "SOL_USDT"
BASE = "https://api.mexc.com/api/v1/contract"
DETAIL, DEPTH, TICKER = BASE+"/detail", BASE+"/depth/"+SYMBOL+"?limit=10", BASE+"/ticker"
MAX_AGE_MS = 2000
MIN_MS = 10**12
MAX_MS = 10**13
N = 3
WINDOW = 10.0
PERIOD = 1.5

class Unknown(ValueError):
    pass

class DepthClockUnknown(Unknown):
    def __init__(self, reason, stamp, received, applied):
        super().__init__(reason)
        self.rejected_clock=dict(system_timestamp_ms=stamp,receive_complete_ms=received,
                                 apply_ms=applied,age_ms=applied-stamp)

class TransitionUnknown(Unknown):
    def __init__(self, reason, evidence):
        super().__init__(reason)
        self.evidence=evidence

TRANSITION_CLOCKS=("system_timestamp_ms","receive_complete_ms","apply_ms")

def transition(previous, sample):
    """Same ordered acceptance gates; only classify first rejected transition."""
    deltas={k:sample[k]-previous[k] for k in TRANSITION_CLOCKS}
    states={k:("TIE" if v==0 else "REVERSED" if v<0 else "GAP" if v>MAX_AGE_MS else "OK")
            for k,v in deltas.items()}
    version_delta=sample["version"]-previous["version"]
    relation="SAME" if version_delta==0 else "BACKWARD" if version_delta<0 else "FORWARD"
    evidence=dict(deltas_ms=deltas,clock_status=states,version_delta=version_delta,version_relation=relation)
    for key in TRANSITION_CLOCKS:
        if states[key]!="OK":
            raise TransitionUnknown("DUPLICATE_OR_OBSERVATION_GAP",dict(evidence,first_violation=key))
    if version_delta<=0:
        raise TransitionUnknown("DUPLICATE_OR_REVERSED_VERSION",dict(evidence,first_violation="version"))
    return version_delta

def check_depth_clock(stamp, received, applied):
    if stamp>received:
        raise DepthClockUnknown("FUTURE_DEPTH_SYSTEM_CLOCK",stamp,received,applied)
    if received>applied:
        raise DepthClockUnknown("DEPTH_APPLY_BEFORE_RECEIVE",stamp,received,applied)
    if applied-stamp>MAX_AGE_MS:
        reason="STALE_DEPTH_SYSTEM_CLOCK" if received==applied else "STALE_DEPTH_AT_APPLY"
        raise DepthClockUnknown(reason,stamp,received,applied)

def require(ok, reason):
    if not ok:
        raise Unknown(reason)

def ms(x):
    require(type(x) is int and MIN_MS <= x < MAX_MS, "MISSING_INVALID_EXCHANGE_CLOCK")
    return x

def number(x, allow_zero=False):
    require(type(x) in (int,float,str) and len(str(x))<=40, "INVALID_NUMBER")
    try:
        d=Decimal(str(x))
    except InvalidOperation:
        raise Unknown("INVALID_NUMBER")
    require(d.is_finite() and (d>=0 if allow_zero else d>0), "INVALID_NUMBER")
    return d

def data(payload):
    require(type(payload) is dict and payload.get("success") is True
            and type(payload.get("code")) is int and payload["code"]==0, "BAD_API_ENVELOPE")
    require("data" in payload, "MISSING_DATA")
    return payload["data"]

def unique_row(payload):
    rows=data(payload)
    require(type(rows) is list, "BAD_FULL_SYMBOL_LIST")
    matches=[r for r in rows if type(r) is dict and r.get("symbol")==SYMBOL]
    require(len(matches)==1, "MISSING_DUPLICATE_SYMBOL")
    return matches[0]

def size(payload):
    r=unique_row(payload)
    require(r.get("baseCoin")=="SOL" and r.get("quoteCoin")==r.get("settleCoin")=="USDT"
            and type(r.get("futureType")) is int and r.get("futureType")==1, "CONTRACT_TYPE_UNKNOWN")
    return number(r.get("contractSize"))

def book(payload, received, applied, cs):
    r=data(payload)
    require(type(r) is dict and r.get("symbol",SYMBOL)==SYMBOL, "BAD_DEPTH_SYMBOL")
    stamp=ms(r.get("timestamp"))
    check_depth_clock(stamp,received,applied)
    version=r.get("version")
    require(type(version) is int and version>0, "INVALID_VERSION")
    def best(side, sorter):
        rows=r.get(side)
        require(type(rows) is list and 0<len(rows)<=10, "EMPTY_BAD_DEPTH")
        levels=[]
        for row in rows:
            require(type(row) is list and len(row)==3, "BAD_DEPTH_LEVEL")
            p,q,n=number(row[0]),number(row[1]),number(row[2])
            require(n==n.to_integral_value(), "INVALID_ORDER_COUNT")
            levels.append((p,q,n))
        require(len({p for p,_,_ in levels})==len(levels), "DUPLICATE_PRICE")
        return sorter(levels, key=lambda x:x[0])
    b,a=best("bids",max),best("asks",min)
    require(b[0]<a[0], "CROSSED_BOOK")
    return dict(system_timestamp_ms=stamp, receive_complete_ms=received, apply_ms=applied,
                version=version, bid=str(b[0]), ask=str(a[0]), bid_contracts=str(b[1]),
                ask_contracts=str(a[1]), bid_base_size=str(b[1]*cs), ask_base_size=str(a[1]*cs),
                bid_orders=str(b[2]), ask_orders=str(a[2]), unit="DISPLAYED_CONTRACTS_NOT_FILL")

def ticker(payload, received):
    try:
        r=unique_row(payload)
        ts=ms(r.get("timestamp"))
        require(ts<=received, "FUTURE_TRADE_CLOCK")
        b,a=number(r.get("bid1")),number(r.get("ask1"))
        require(b<a, "CROSSED_TICKER")
        return dict(status="OBSERVED_TRADE_CLOCK" if received-ts<=MAX_AGE_MS else "STALE_TRADE_CLOCK",
                    trade_timestamp_ms=ts, receive_complete_ms=received, ticker_bid=str(b),ticker_ask=str(a),
                    fair_price=str(number(r.get("fairPrice"))),
                    volume24_contracts=str(number(r.get("volume24"),allow_zero=True)),
                    mark_clock="UNKNOWN", volume_clock="UNKNOWN")
    except Unknown as exc:
        return dict(status="UNKNOWN", reason=str(exc))

def probe(fetcher, *, enabled=False, wall=lambda:time.time_ns()//1_000_000,
          mono=time.monotonic, sleep=time.sleep):
    """Bounded native public GET-only fixture seam. No auto restart or retries."""
    out=dict(symbol=SYMBOL, status="OFF", accepted=0, samples=[], stream_continuity="UNKNOWN",
             matching_engine_clock="UNKNOWN", execution="UNKNOWN")
    if enabled is not True:
        return out
    end=mono()+WINDOW
    def fetch(url):
        remaining=end-mono()
        require(remaining>0, "TIME_BUDGET")
        payload=fetcher(url,timeout=min(1.7,remaining))
        rx=ms(wall())
        require(mono()<=end, "TIME_BUDGET")
        return payload,rx
    try:
        p,_=fetch(DETAIL)
        cs=size(p)
        out["contract_size_base"]=str(cs)
        start=mono()
        prev=None
        for i in range(N):
            delay=start+PERIOD*i-mono()
            if delay>0:
                sleep(delay)
            p,rx=fetch(DEPTH)
            # Parsing completion is measured after validating the actual depth row.
            sample=book(p,rx,rx,cs)
            applied=ms(wall())
            check_depth_clock(sample["system_timestamp_ms"],rx,applied)
            sample["apply_ms"]=applied
            if prev is not None:
                sample["snapshot_version_delta"]=transition(prev,sample)
            prev=sample.copy()
            # Ticker clock denotes last trade, not the order book or per-field mark clock.
            p,trx=fetch(TICKER)
            sample["ticker"]=ticker(p,trx)
            out["samples"].append(sample)
            out["accepted"]+=1
        out["status"]="REST_SYSTEM_CLOCK_3_OF_3_ONLY"
    except TransitionUnknown as exc:
        out.update(status="UNKNOWN",reason=str(exc),rejected_transition=exc.evidence)
    except DepthClockUnknown as exc:
        out.update(status="UNKNOWN",reason=str(exc),rejected_clock=exc.rejected_clock)
    except Unknown as exc:
        out.update(status="UNKNOWN",reason=str(exc))
    except Exception as exc:
        out.update(status="UNKNOWN",reason="PUBLIC_TRANSPORT_OR_PARSE_"+type(exc).__name__)
    return out

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--probe",action="store_true")
    args=parser.parse_args()
    # A manually reviewed, separately bounded job only; never call from the scanner.
    if not args.probe or os.getenv("GITHUB_ACTIONS")!="true":
        print(json.dumps(probe(None),sort_keys=True))
        return
    from alfa_runtime import fetch_public_market
    print(json.dumps(probe(fetch_public_market,enabled=True),sort_keys=True,allow_nan=False))

if __name__=="__main__":
    main()
