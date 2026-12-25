"""Native Depth research coordinator (explicit detached fixture trial only).

This is an incremental OFF scheduler seam, NOT a final JIT admission adapter.
The original native preliminary candidate list is merely a precursor; it does
not prove final rank or gate passes. This module makes no direct network calls.
Native scanner supplies its existing fetcher and native collect; no extra GET.
"""
import math
import json
import threading
import time
from mexc_direction import signal_event_key
from alfa_jit_depth_off import _book

ORIGIN='https://api.mexc.com'
COOLDOWN_NS=15_000_000_000
MAX_AGE_MS=2000
MAX_PRIORITY=2


class FrozenFixtureTransport:
    """No callable/network fallback: replay only exact JSON payloads from arm A."""
    def __init__(self,payloads):
        if type(payloads) is not dict or not all(type(k) is str and type(v) is dict for k,v in payloads.items()):
            raise ValueError('Expected explicit frozen JSON response map')
        self._json={k:json.dumps(v,allow_nan=False,separators=(',',':')) for k,v in payloads.items()}
        self._calls=[]
        self._lock=threading.Lock()

    def __call__(self,url):
        with self._lock:
            self._calls.append(url)
            if url not in self._json:raise ValueError('Missing frozen fixture URL')
            return json.loads(self._json[url])

    @property
    def calls(self):
        with self._lock:return list(self._calls)


class _ProcessLedger:
    def __init__(self):
        self.lock=threading.Lock()
        self.active=None
        self.last_cycle=-1
        self.cooldown_until_ns=0


_GLOBAL=_ProcessLedger()


def _candidate_rank(c,symbol,now):
    if type(c) is not dict or c.get('symbol')!=symbol or c.get('status')!='READY' or c.get('order_type') not in ('LIMIT','MARKET'):
        return None
    side=c.get('side');known=c.get('signal_known_ts')
    if type(side) is not int or side not in (-1,1) or type(known) is not int or not 0<known<=now:
        return None
    if c.get('signal_event_key')!=signal_event_key(symbol,side,known):return None
    score=c.get('rank_score',c.get('score'))
    if type(score) not in (int,float) or not math.isfinite(score):return None
    return score


def precursor_plan(raw_inputs,symbols,now):
    """Existing detector READY rank only; no financial or admission inference."""
    by={}
    for sym in symbols:
        raw=(raw_inputs.get(sym) or {}).get('_alpha_candidates') or []
        for c in raw:
            rank=_candidate_rank(c,sym,now)
            if rank is not None:by[sym]=max(rank,by.get(sym,rank))
    priority=sorted(by,key=lambda s:(-by[s],s))[:MAX_PRIORITY]
    return {'status':'PRECURSOR_ONLY_NOT_FINAL_RANK' if priority else 'NOT_EVALUATED_NO_PRECURSOR',
            'priority_symbols':priority,'eligible_final_count':None,'precursor_symbols':len(by)}


def _rate_limited(exc):
    return getattr(exc,'code',None)==429 or getattr(exc,'status',None)==429 or str(exc)=='MEXC API code 429'


class DepthCycle:
    """One process scope per nominal cycle. Hold lock through dispatch/receipt."""
    def __init__(self,cycle_ms,symbols,fetcher):
        if type(cycle_ms) is not int or cycle_ms<=0 or type(symbols) not in (tuple,list) or len(symbols)!=len(set(symbols)):
            raise ValueError('Invalid native depth trial scope')
        if not symbols or len(symbols)>7 or any(type(s) is not str or not s.endswith('_USDT') or not s[:-5].isascii() or not s[:-5].isalnum() or s!=s.upper() for s in symbols):
            raise ValueError('Invalid native depth trial roster')
        self.cycle_ms=cycle_ms;self.symbols=tuple(symbols);self.fetcher=fetcher
        self.attempted=set();self.status={};self.closed=False;self.ledger=_GLOBAL
        with self.ledger.lock:
            if self.ledger.active is not None or cycle_ms<=self.ledger.last_cycle:
                raise ValueError('Native depth cycle already active or consumed')
            self.ledger.active=self
            self.ledger.last_cycle=cycle_ms

    def fetch(self,url):
        prefix=ORIGIN+'/api/v1/contract/depth/'
        sym=next((s for s in self.symbols if url==prefix+s+'?limit=10'),None)
        if sym is None:raise ValueError('Invalid native depth trial URL')
        # A single atomic process-wide check/send/response/429 update. Not a
        # replacement limiter: the supplied native urllib fetcher paces 140ms.
        with self.ledger.lock:
            if self.closed or self.ledger.active is not self or sym in self.attempted:
                raise ValueError('Duplicate native depth trial request')
            if time.monotonic_ns()<self.ledger.cooldown_until_ns:
                self.status[sym]='HTTP_429_COOLDOWN';raise ValueError('Native depth cooldown')
            self.attempted.add(sym)
            try:
                payload=self.fetcher(url)
                if type(payload) is dict and type(payload.get('code')) is int and payload['code']==429:
                    self.ledger.cooldown_until_ns=max(self.ledger.cooldown_until_ns,time.monotonic_ns()+COOLDOWN_NS)
                    self.status[sym]='HTTP_429';raise ValueError('Native depth API 429')
                stamp,_,_=_book(payload,sym)
                rx=time.time_ns()//1_000_000
                if stamp>rx:
                    self.status[sym]='FUTURE_AT_RECEIPT';raise ValueError('Native depth future receipt')
                # Preserve the native flow parser/evidence on valid >=2s rows;
                # such rows are NEVER JIT-fresh. Native parser applies its own
                # 30s policy, unchanged. No admission and no second request.
                self.status[sym]='RECEIPT_VALID_2S' if rx-stamp<=MAX_AGE_MS else 'JIT_STALE_AT_RECEIPT'
                return payload
            except Exception as exc:
                if _rate_limited(exc):
                    self.ledger.cooldown_until_ns=max(self.ledger.cooldown_until_ns,time.monotonic_ns()+COOLDOWN_NS)
                    self.status[sym]='HTTP_429'
                elif sym not in self.status:self.status[sym]='UNKNOWN_ERROR'
                raise

    def close(self):
        with self.ledger.lock:
            self.closed=True
            if self.ledger.active is self:self.ledger.active=None

    def report(self):
        return {'cycle_ms':self.cycle_ms,'requested_symbols':len(self.symbols),
                'fixture_fetch_attempts':len(self.attempted),'max_per_symbol':1,
                'receipt_status':dict(self.status),'final_decision_age':'NOT_EVALUATED',
                'full_native_revalidation':'HOLD','actual_performance':'NOT_EVALUATED'}


def collect_trial(collect,raw_inputs,symbols,cycle_ms,quote_ts,fetcher,base):
    """Existing native parser/collector, same roster; no external activation."""
    if base.rstrip('/')!=ORIGIN or type(fetcher) is not FrozenFixtureTransport:
        raise ValueError('Native trial requires exact MEXC origin and frozen fixture transport')
    plan=precursor_plan(raw_inputs,symbols,quote_ts)
    priority=plan['priority_symbols'];early=[s for s in symbols if s not in priority]
    cycle=DepthCycle(cycle_ms,symbols,fetcher)
    out={}
    try:
        for group in (early,priority):
            if group:
                out.update(collect(group,base,cycle.fetch,kinds=('depth',)))
        return out,{**plan,**cycle.report()}
    finally:
        cycle.close()
