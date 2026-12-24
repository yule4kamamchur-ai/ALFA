"""OFF isolated OKX public REST reference only. Never an ALFA/MEXC execution feed."""
import argparse
import json
import time
from decimal import Decimal, InvalidOperation
from urllib.request import HTTPRedirectHandler, Request, build_opener

VENUE = "OKX"
SYMBOL = "SOL-USDT-SWAP"
ORIGIN = "https://openapi.okx.com"
INSTRUMENT = ORIGIN+"/api/v5/public/instruments?instType=SWAP&instId="+SYMBOL
BOOK = ORIGIN+"/api/v5/market/books?instId="+SYMBOL+"&sz=1"
MAX_AGE_MS = 2000
MIN_MS = 10**12
MAX_MS = 10**13
PERIOD = 1.5
WINDOW = 10.0
MAX_BYTES = 1_000_000

class Unknown(ValueError):
    def __init__(self, reason, evidence=None):
        super().__init__(reason)
        self.evidence=evidence

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def need(condition,reason,evidence=None):
    if not condition:
        raise Unknown(reason,evidence)

def public_get(url,timeout):
    need(url in (INSTRUMENT,BOOK),"REFUSED_NONPUBLIC_ENDPOINT")
    need(0<timeout<=2,"REFUSED_TIMEOUT")
    request=Request(url,method="GET",headers={"Accept":"application/json","User-Agent":"ALFA-reference-probe/1"})
    with build_opener(NoRedirect()).open(request,timeout=timeout) as response:
        raw=response.read(MAX_BYTES+1)
    need(len(raw)<=MAX_BYTES,"RESPONSE_CAP")
    return json.loads(raw)

def one(payload):
    need(type(payload) is dict and payload.get("code")=="0","BAD_API_ENVELOPE")
    rows=payload.get("data")
    need(type(rows) is list and len(rows)==1 and type(rows[0]) is dict,"BAD_SINGLE_INSTRUMENT_ROW")
    return rows[0]

def positive(value):
    need(type(value) is str and 0<len(value)<=40,"INVALID_DECIMAL")
    try:
        n=Decimal(value)
    except InvalidOperation:
        raise Unknown("INVALID_DECIMAL")
    need(n.is_finite() and n>0,"INVALID_DECIMAL")
    return n

def parse_contract(payload):
    r=one(payload)
    need(r.get("instId")==SYMBOL and r.get("instType")=="SWAP"
         and r.get("ctType")=="linear" and r.get("settleCcy")=="USDT"
         and r.get("ctValCcy")=="SOL" and r.get("state")=="live","CONTRACT_METADATA_UNKNOWN")
    try:
        mult=positive(r.get("ctMult"))
    except Unknown:
        raise Unknown("CONTRACT_MULTIPLIER_UNKNOWN")
    need(mult==Decimal(1),"CONTRACT_MULTIPLIER_UNKNOWN")
    return positive(r.get("ctVal"))

def local_ms(x):
    need(type(x) is int and MIN_MS<=x<MAX_MS,"INVALID_LOCAL_CLOCK")
    return x

def source_ms(x):
    need(type(x) is str and len(x)==13 and x.isascii() and x.isdecimal(),"INVALID_BOOK_GENERATION_CLOCK")
    n=int(x)
    need(MIN_MS<=n<MAX_MS,"INVALID_BOOK_GENERATION_CLOCK")
    return n

def check_age(ts,rx,applied):
    c=dict(book_generation_ms=ts,receive_complete_ms=rx,apply_ms=applied,age_ms=applied-ts)
    if ts>rx:
        raise Unknown("FUTURE_BOOK_GENERATION_CLOCK",c)
    if rx>applied:
        raise Unknown("APPLY_BEFORE_RECEIVE",c)
    if applied-ts>MAX_AGE_MS:
        raise Unknown("STALE_BOOK_GENERATION_CLOCK",c)

def parse_book(payload,rx,cs):
    r=one(payload)
    need(r.get("instId",SYMBOL)==SYMBOL,"WRONG_BOOK_SYMBOL")
    stamp=source_ms(r.get("ts"))
    check_age(stamp,rx,rx)
    seq=r.get("seqId")
    need(type(seq) is int and seq>=0,"INVALID_SEQUENCE")
    def best(side):
        levels=r.get(side)
        need(type(levels) is list and len(levels)==1 and type(levels[0]) is list
             and len(levels[0])==4,"BAD_BOOK_LEVEL")
        p,q,unused,n=levels[0]
        need(unused=="0","UNEXPECTED_DEPRECATED_FIELD")
        p,q,n=positive(p),positive(q),positive(n)
        need(n==n.to_integral_value(),"INVALID_ORDER_COUNT")
        return p,q,n
    b,a=best("bids"),best("asks")
    need(b[0]<a[0],"CROSSED_BOOK")
    return dict(book_generation_ms=stamp,receive_complete_ms=rx,apply_ms=rx,seq_id=seq,
                bid=str(b[0]),ask=str(a[0]),bid_displayed_contracts=str(b[1]),
                ask_displayed_contracts=str(a[1]),bid_base_qty=str(b[1]*cs),
                ask_base_qty=str(a[1]*cs),bid_orders=str(b[2]),ask_orders=str(a[2]))

def probe(fetcher,*,enabled=False,wall=lambda:time.time_ns()//1_000_000,
          mono=time.monotonic,sleep=time.sleep):
    out=dict(status="OFF",venue=VENUE,symbol=SYMBOL,accepted=0,samples=[],
             source_clock="OKX_REST_BOOK_GENERATION",matching_engine_clock="UNKNOWN",
             stream_continuity="UNKNOWN",executions="UNKNOWN",mark_clock="UNKNOWN",volume_clock="UNKNOWN",
             scope="REFERENCE_ONLY_NOT_MEXC_EXECUTION",size_basis="DISPLAYED_CONTRACTS_NOT_FILL")
    if enabled is not True:
        return out
    end=mono()+WINDOW
    def fetch(url):
        left=end-mono()
        need(left>0,"TIME_BUDGET")
        payload=fetcher(url,timeout=min(1.7,left))
        rx=local_ms(wall())
        need(mono()<=end,"TIME_BUDGET")
        return payload,rx
    try:
        p,_=fetch(INSTRUMENT)
        cs=parse_contract(p)
        out.update(ctVal=str(cs),ctValCcy="SOL",ctMult="1")
        start=mono()
        prev=None
        for i in range(3):
            delay=start+PERIOD*i-mono()
            if delay>0:sleep(delay)
            p,rx=fetch(BOOK)
            s=parse_book(p,rx,cs)
            applied=local_ms(wall())
            check_age(s["book_generation_ms"],rx,applied)
            s["apply_ms"]=applied
            need(mono()<=end,"TIME_BUDGET")
            if prev is not None:
                keys=("book_generation_ms","receive_complete_ms","apply_ms")
                intervals={k:s[k]-prev[k] for k in keys}
                delta=s["seq_id"]-prev["seq_id"]
                evidence=dict(intervals_ms=intervals,seq_delta=delta)
                need(all(0<v<=MAX_AGE_MS for v in intervals.values()),
                     "DUPLICATE_OR_OBSERVATION_GAP",evidence)
                need(delta>0,"NONINCREASING_SEQUENCE",evidence)
                s["snapshot_seq_delta"]=delta
            out["samples"].append(s)
            out["accepted"]+=1
            prev=s
        out["status"]="OKX_REST_REFERENCE_3_OF_3_ONLY"
    except Unknown as e:
        out.update(status="UNKNOWN",reason=str(e),rejected_evidence=e.evidence)
    except Exception as e:
        out.update(status="UNKNOWN",reason="PUBLIC_TRANSPORT_OR_PARSE_"+type(e).__name__)
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--probe",action="store_true")
    args=p.parse_args()
    # Manual command only, with external hard timeout: timeout --signal=KILL 12s
    result=probe(public_get,enabled=args.probe)
    print(json.dumps(result,sort_keys=True,allow_nan=False))
    return 0 if result["status"] in ("OFF","OKX_REST_REFERENCE_3_OF_3_ONLY") else 2

if __name__=="__main__":
    raise SystemExit(main())
