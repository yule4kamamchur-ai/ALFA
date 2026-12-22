"""Detached passive diagnostics. OFF by default. One in-process use per ordinary cycle.
No network client, disk, order, or sink. Native scanner outputs and trading choices are unchanged.
Legitimate fallback can supply ranking features; it is not a venue-clock receipt or cash settlement.
"""
from collections import Counter
import math, os, time
from quote_clock_evidence import classify

TICKER='https://api.mexc.com/api/v1/contract/ticker'
SYMS=frozenset(s+'_USDT' for s in ('APT','LINK','LTC','NEAR','ORDI','SOL','SUI'))
def _ms(t):return type(t) is int and 10**12<=t<10**13
def _venue_ms(t):
    if type(t) is str:
        if not (0<len(t)<=13 and t.isascii() and t.isdecimal()):return None
        t=int(t)
    if type(t) is not int or t<=0:return None
    t=t*1000 if t<10**10 else t
    return t if _ms(t) else None
def _finite(x):
    if type(x) not in (float,int,str) or (type(x) is str and len(x)>40):return None
    try:
        n=float(x)
        return n if math.isfinite(n) else None
    except (ValueError,OverflowError):return None
def _strfield(x):
    return x if type(x) in (int,float) or x is None or (type(x) is str and len(x)<=40) else False
def _unknown(reason):
    return dict(clock='UNKNOWN',clock_reason=reason,observed_exchange_ms=None,observed_quote_ms=None,asof_ts=None,source_run=None,
            funding='UNKNOWN',observed_ticker_rate=None,settlement='UNKNOWN',execution_size='UNKNOWN')

class Witness:
    """Wrap the existing fetch only; never fetch during annotation. Optional outer wrapper for D.
    Keep only a one-cycle reference to needed native rows to verify the scanner actually consumed
    that same object (_validate_live_ticker overwrites _observed_ts); release all refs on annotation.
    Captured exchange timestamp, quote & funding are snapshots from *before* native normalization.
    These are observations on the trusted in-process producer, not an authorization or signature.
    """
    def __init__(self,fetcher,*,enabled=False,clock_ms=None):
        self.fetcher=fetcher;self.enabled=enabled is True;self.clock_ms=clock_ms or (lambda:time.time_ns()//1_000_000)
        self.run=os.environ.get('GITHUB_RUN_ID');self.calls=0;self.tap={};self.rx=None;self.consumed=False
    def __call__(self,url,*a,**kw):
        watch=self.enabled and url==TICKER and not self.consumed
        if watch:self.calls+=1
        result=self.fetcher(url,*a,**kw)
        if watch and self.calls==1:
            try:
                self.rx=self.clock_ms()
                if type(result) is not dict or result.get('success') is not True or type(result.get('code')) is not int or result['code']!=0:return result
                rows=result.get('data');seen=set()
                if type(rows) is not list or len(rows)>16384:return result
                for r in rows:
                    if type(r) is not dict:continue
                    sy=r.get('symbol')
                    if type(sy) is not str or sy not in SYMS:continue
                    if sy in seen or '_observed_ts' in r:
                        self.tap.pop(sy,None);seen.add(sy);continue
                    seen.add(sy);self.tap[sy]=(r,{k:_strfield(r.get(k)) for k in ('timestamp','bid1','ask1','fundingRate')})
            except Exception:self.tap={}
        return result
    def annotate(self,native_feed,primary_state):
        def blank(r):return {sy:_unknown(r) for sy in sorted(SYMS)}
        if not self.enabled:return blank('OFF')
        if self.consumed:return blank('ALREADY_USED')
        self.consumed=True;saved,self.tap=self.tap,{}
        try:
            if self.calls!=1 or not _ms(self.rx):return blank('NO_UNIQUE_TICKER')
            if type(native_feed) not in (tuple,list) or len(native_feed)!=1:return blank('NO_UNIQUE_FRAME')
            _,st,inputs,_=native_feed[0];p=primary_state;now=p['updated_ts'];start=p['scan_started_ts']
            if (type(self.run) is not str or not self.run.isascii() or not self.run.isdecimal() or int(self.run)<=0 or
                p.get('alfa_runtime',{}).get('mode')!='PAPER' or p.get('alfa_runtime',{}).get('project')!='ALFA' or
                not (_ms(start) and _ms(now) and start<=self.rx<=now) or
                any(s['updated_ts']!=now or s['scan_started_ts']!=start or s['health'].get('run_id')!=self.run or
                    s['health'].get('run_attempt')!='1' or s['health'].get('source')!='GITHUB_ACTIONS' for s in (p,st))):
                return blank('SOURCE_CLOCK_RUN_MISMATCH')
            markets=[]
            for s in (p,st):
                rows=s['instruments']
                if type(rows) is not list or len(rows)!=len(SYMS) or {r['symbol'] for r in rows}!=SYMS:return blank('UNEXPECTED_SYMBOL_COVERAGE')
                markets.append({r['symbol']:r for r in rows})
            if type(inputs) is not dict or set(inputs)!=SYMS:return blank('NO_NATIVE_INPUTS')
            out=blank('UNBOUND_WIRE')
            for sy,(ref,wire) in saved.items():
                obs=ref.get('_observed_ts')
                if not _ms(obs) or obs>now:continue
                normalized=[m[sy] for m in markets]+[inputs[sy]]
                b,a=_finite(wire['bid1']),_finite(wire['ask1'])
                if (b is None or a is None or not 0<b<=a or any(
                    type(x) is not dict or x.get('symbol')!=sy or x.get('quote_valid') is not True or
                    type(x.get('quote_ts')) is not int or x['quote_ts']!=obs or _finite(x.get('bid'))!=b or _finite(x.get('ask'))!=a
                    for x in normalized)):continue
                raw=wire['timestamp'];ts=_venue_ms(raw);q=_unknown('UNKNOWN_OR_MISMATCHED_WIRE_CLOCK');q.update(observed_quote_ms=obs,asof_ts=now,source_run=int(self.run))
                if ts==obs:
                    # The actual validated object has the unmodified exchange timestamp; no inferred local validation time or network latency.
                    q.update(clock='EXCHANGE_CLOCK',clock_reason='EXACT_NATIVE_WIRE',observed_exchange_ms=ts)
                elif ((raw is None or type(raw) is int and raw==0 or type(raw) is str and raw=='') or
                       (ts is not None and ts>obs)) and self.rx<=obs:
                    # Under the pinned native validator fallback/clamp sets _observed_ts to the ORIGINAL validation cutoff.
                    kind=classify(enabled=True,wire={'symbol':sy,'timestamp':raw},symbol=sy,native_capture_ms=obs,native_quote_ms=obs).kind
                    if kind in ('SCANNER_FALLBACK_NO_EXCHANGE_CLOCK','FUTURE_EXCHANGE_CLAMPED'):
                        q.update(clock='SCANNER_FALLBACK',clock_reason=kind,observed_exchange_ms=ts)
                f=_finite(wire['fundingRate'])
                # Independently identify an observed *ticker rate*, including zero. Never a paid rate/cash result.
                if f is not None and _finite(inputs[sy].get('_v164_funding'))==f:
                    q.update(funding='OBSERVED_TICKER_RATE_ONLY',observed_ticker_rate=f)
                out[sy]=q
            return out
        except (KeyError,IndexError,TypeError,ValueError,OverflowError):return blank('INVALID_NATIVE_SOURCE')

def ranking_lineage(decisions,annotations,*,enabled=False):
    """Classify within one already-verified native decision trace. Not a venue execution or lifetime link.
    Pairing uses only exact native parent IDs; matching by symbol/price guesses is forbidden. The
    normalized scan can still serve native models whether or not external clock provenance is known.
    """
    if enabled is not True:return None
    if type(decisions) is not dict or type(annotations) is not dict:return {'status':'UNKNOWN_INPUT','pairs':None}
    ts=decisions.get('asof_ts');raw=decisions.get('raw_candidates');targets=decisions.get('targets')
    if (not _ms(ts) or type(raw) is not list or type(targets) is not list or len(raw)+len(targets)>100000 or
        any(type(x) is not dict or type(x.get('id')) is not str for group in (raw,targets) for x in group)):
        return {'status':'UNKNOWN_INPUT','pairs':None}
    def valid_id(row,kind,i):
        sy=row.get('symbol')
        return type(sy) is str and sy in SYMS and row['id']==f'{ts}:{sy}:{kind}:{i}'
    rcounts=Counter(x['id'] for x in raw);tcounts=Counter(x['id'] for x in targets)
    parents={x['id']:x for i,x in enumerate(raw,1) if valid_id(x,'raw',i) and rcounts[x['id']]==1}
    pairs=[]
    for i,x in enumerate(targets,1):
        sy=x.get('symbol');rid=x.get('raw_id');r=parents.get(rid) if type(rid) is str else None
        linked=bool(valid_id(x,'target',i) and tcounts[x['id']]==1 and r is not None and r.get('symbol')==sy)
        # Do not assume alternative order types, geometry, route or trades have identical IDs.
        m=annotations.get(sy) if type(sy) is str else None
        clock=m.get('clock') if (type(m) is dict and m.get('asof_ts')==ts and type(decisions.get('ordinary_run')) is int
            and decisions['ordinary_run']>0 and m.get('source_run')==decisions['ordinary_run']) else None
        pairs.append(dict(target_id=x['id'],raw_id=rid if type(rid) is str else None,raw_final_pair_eligible=linked,
            reason='NATIVE_PARENT_LINK' if linked else 'UNKNOWN_OR_UNLINKED_PARENT',outcome=x.get('outcome'),
            clock=clock if clock in ('EXCHANGE_CLOCK','SCANNER_FALLBACK') else 'UNKNOWN'))
    return {'status':'IMPLEMENTED_NATIVE_HOOKS_ONLY','raw_count':len(raw),'target_count':len(targets),'unlinked_count':sum(not p['raw_final_pair_eligible'] for p in pairs),'pairs':pairs}
