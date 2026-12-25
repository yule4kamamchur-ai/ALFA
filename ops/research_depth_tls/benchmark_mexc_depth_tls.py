#!/usr/bin/env python3
"""PAPER depth transport-only benchmark. No account, state, orders or scanner mutation.
Fresh ThreadPoolExecutor(7) per depth batch, as native collect(depth-only).
Transport receipt and projected decision ages are distinct, not actual PAPER fills.
"""
import argparse, concurrent.futures as cf, http.client as hc, json, math, socket, threading, time
import urllib.request as ur
import urllib.error as ue
from collections import Counter
from urllib.parse import urlsplit

SYMBOLS=("ORDI_USDT","APT_USDT","LINK_USDT","LTC_USDT","NEAR_USDT","SOL_USDT","SUI_USDT")
BASE="https://api.mexc.com"
THRESHOLD=2000
MAX_NATIVE_AGE=30000
HEADERS={"User-Agent":"BZU-MultiScanner/15.4","Accept":"application/json"}
PATH=lambda sym: f"/api/v1/contract/depth/{sym}?limit=10"

class NoRedirect(ur.HTTPRedirectHandler):
    """Disable implicit additional GETs and cross-host redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

_NO_REDIRECT_OPENER=ur.build_opener(NoRedirect())

class Halt(Exception): pass
class Pacer:
    def __init__(self,gap):
        self.gap=gap; self.next=0; self.lock=threading.Lock(); self.stop=threading.Event(); self.reason=None
    def wait(self):
        with self.lock:
            if self.stop.is_set(): raise Halt(self.reason)
            if self.stop.wait(max(0,self.next-time.monotonic())): raise Halt(self.reason)
            self.next=time.monotonic()+self.gap
    def abort(self,why):
        self.reason=why; self.stop.set()

class CountConnect:
    """Hook actual connect() calls; fd identity alone may be recycled."""
    connects=0
    def connect(self):
        super().connect()
        self.connects+=1
        if self.sock is not None:
            try:self.sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
            except OSError:pass
class HTTPCounted(CountConnect,hc.HTTPConnection): pass
class HTTPSCounted(CountConnect,hc.HTTPSConnection): pass

class ThreadPoolTransport:
    def __init__(self,base,timeout):
        p=urlsplit(base); self.scheme=p.scheme; self.netloc=p.netloc; self.base=base
        self.timeout=timeout; self.local=threading.local()
        self.all=[]; self.lock=threading.Lock()
    def conn(self):
        pool=getattr(self.local,"conns",None)
        if pool is None: pool={}; self.local.conns=pool
        key=(self.scheme,self.netloc)
        c=pool.get(key)
        if c is None:
            cls=HTTPSCounted if self.scheme=="https" else HTTPCounted
            c=cls(self.netloc,timeout=self.timeout); c.connect(); pool[key]=c
            with self.lock:self.all.append(c)
        else:
            c.timeout=self.timeout
            if c.sock is not None:c.sock.settimeout(self.timeout)
        return c
    def fetch(self,path):
        c=self.conn()
        prior=getattr(c,"_prior_connects",None); before=c.connects
        prior_sock=c.sock
        c.request("GET",path,headers={**HEADERS,"Connection":"keep-alive"})
        # Count actual handshakes triggered in request (e.g. after Connection: close).
        used=c.connects
        reused=(prior is not None and prior==before==used and prior_sock is not None and c.sock is prior_sock)
        c._prior_connects=used
        with c.getresponse() as r:
            raw=r.read()
            if r.status!=200:raise ue.HTTPError(self.base+path,r.status,r.reason,r.headers,None)
        return raw,reused,used-before
    def close(self):
        for c in self.all:c.close()

def fresh(age): return type(age) is int and 0<=age<=THRESHOLD
def parse_payload(raw,received):
    p=json.loads(raw)
    if not isinstance(p,dict) or p.get("success") is not True:raise ValueError("API_FAILURE")
    if p.get("code") is not None and p["code"] not in (0,"0"):raise ValueError("API_CODE")
    d=p.get("data")
    if not isinstance(d,dict):raise ValueError("DATA_SCHEMA")
    ts=d.get("timestamp")
    if type(ts) is not int or ts<10**12:raise ValueError("TIMESTAMP")
    def levels(k):
        rows=d.get(k)
        if not isinstance(rows,list) or not rows:raise ValueError("DEPTH_EMPTY")
        out=[]
        for row in rows:
            if not isinstance(row,list) or len(row)<3 or any(isinstance(v,bool) for v in row[:3]):raise ValueError("DEPTH_ROW")
            v=tuple(map(float,row[:3]))
            if any(not math.isfinite(z) or z<=0 for z in v):raise ValueError("DEPTH_VALUE")
            out.append(v)
        return out
    a,b=levels("asks"),levels("bids")
    if max(v[0] for v in b)>=min(v[0] for v in a):raise ValueError("CROSSED_DEPTH")
    age=received-ts
    if age<0:raise ValueError("FUTURE_TIMESTAMP")
    return ts,age,age<=MAX_NATIVE_AGE

def batch(base,mode,pacer,timeout,offsets,round_no,workers=7):
    transport=ThreadPoolTransport(base,timeout)
    def request(sym):
        row={"sym":sym,"round":round_no,"mode":mode,"ok":False,"reuse":None}
        start=time.perf_counter()
        try:
            pacer.wait()
            sent=time.perf_counter()
            if mode=="BEFORE":
                with _NO_REDIRECT_OPENER.open(ur.Request(base+PATH(sym),headers=HEADERS),timeout=timeout) as resp:
                    if resp.status != 200:raise ue.HTTPError(base+PATH(sym),resp.status,resp.reason,resp.headers,None)
                    raw=resp.read()
            else:
                raw,row["reuse"],row["request_reconnects"]=transport.fetch(PATH(sym))
            receipt_mono=time.perf_counter()
            payload_time=int(time.time()*1000)
            ts,age,native=parse_payload(raw,payload_time)
            row.update(ok=native,age=age,ts=ts,receive_wall=payload_time,receive_mono=receipt_mono,
                       ms=(receipt_mono-sent)*1000,queue_ms=(sent-start)*1000,
                       error=None if native else "NATIVE_STALE")
        except ue.HTTPError as e:
            row["error"]="HTTP_"+str(e.code)
            if e.code in (401,403,429,451) or 300<=e.code<400:
                row["retry_after"]=e.headers.get("Retry-After") if e.headers else None
                pacer.abort(row["error"])
        except Halt as e:row["error"]="NOT_ATTEMPTED_"+str(e)
        except (TimeoutError,socket.timeout):row["error"]="TIMEOUT"
        except Exception as e:row["error"]=type(e).__name__+":"+str(e)[:80]
        return row
    try:
        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            rows=list(pool.map(request,SYMBOLS))
        barrier_wall=int(time.time()*1000)
        barrier_mono=time.perf_counter()
        for r in rows:
            if "ts" in r:
                r["batch_end_age"]=barrier_wall-r["ts"]
                r["receipt_to_batch_end_ms"]=(barrier_mono-r["receive_mono"])*1000
                r["decision_scenario_ages"]={str(ms):r["batch_end_age"]+ms for ms in offsets}
                del r["receive_mono"]
        connects=sum(c.connects for c in transport.all)
        return rows,connects,len(transport.all)
    finally:
        transport.close()

def pct(vals,q):
    if not vals:return None
    s=sorted(vals);return round(s[min(len(s)-1,int(math.ceil(q*len(s)))-1)],2)

def summary(rows,offsets):
    result={}
    for mode in ("BEFORE","AFTER"):
        r=[x for x in rows if x["mode"]==mode]; ok=[x for x in r if x["ok"]]
        lat=[x["ms"] for x in ok]
        result[mode]={"requested":len(r),"valid":len(ok),"fresh_receive":sum(fresh(x["age"]) for x in ok),
                      "fresh_batch_end":sum(fresh(x["batch_end_age"]) for x in ok),
                      "projected_fresh_decision":{str(ms):sum(fresh(x["decision_scenario_ages"][str(ms)]) for x in ok) for ms in offsets},
                      "verified_reused":sum(x["reuse"] is True for x in r),"reuse_measured":sum(x["reuse"] is not None for x in r),
                      "latency_ms":{"p50":pct(lat,.5),"p95":pct(lat,.95),"p99":pct(lat,.99),"max":max(lat,default=None)},
                      "errors":dict(Counter(x.get("error") for x in r if not x["ok"]))}
    return result

def execute(base=BASE,rounds=2,gap=.25,timeout=2.5,offsets=(0,1126,1466),workers=7):
    pacer=Pacer(gap);rows=[];counts=[]
    for rnd in range(rounds):
        for mode in (("BEFORE","AFTER") if rnd%2==0 else ("AFTER","BEFORE")):
            if pacer.stop.is_set():break
            r,connects,clients=batch(base,mode,pacer,timeout,offsets,rnd,workers=workers)
            rows+=r; counts.append({"round":rnd,"mode":mode,"connects":connects,"clients":clients})
        if pacer.stop.is_set():break
    return {"aborted":pacer.reason,"summary":summary(rows,offsets),"connections":counts,"rows":rows,
            "decision_age_kind":"SCENARIO_ONLY: batch end + post-batch offset; actual PAPER target time not observed",
            "workers":workers,"gap_s":gap,"threshold_ms":THRESHOLD,
            "abort_semantics":"stop newly paced requests; previously paced/in-flight requests may finish; no retries or redirects"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rounds",type=int,default=2)
    p.add_argument("--gap-s",type=float,default=.25)
    a=p.parse_args()
    if not 1<=a.rounds<=3 or not math.isfinite(a.gap_s) or a.gap_s<.14:p.error("bounded rounds 1..3; gap >= .14 sec")
    result=execute(rounds=a.rounds,gap=a.gap_s)
    # Public hosted-runner logs contain aggregate telemetry only.
    result.pop("rows",None)
    for mode in result["summary"].values():
        mode["fresh_receive_pct"]=round(100*mode["fresh_receive"]/mode["valid"],2) if mode["valid"] else None
        mode["fresh_batch_end_pct"]=round(100*mode["fresh_batch_end"]/mode["valid"],2) if mode["valid"] else None
        mode["errors"]={k.split(":",1)[0]:sum(v for key,v in mode["errors"].items() if key.split(":",1)[0]==k.split(":",1)[0]) for k in mode["errors"]}
    print(json.dumps(result,indent=2,allow_nan=False))
if __name__=="__main__":main()
