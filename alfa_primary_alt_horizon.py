"""Primary BASE-only conditional historical price feasibility, not execution.
No I/O, no simulated fills, no forecast probability. Ordinary scan owns issuance.
"""
from contextlib import contextmanager
from copy import deepcopy
from contextvars import ContextVar
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import hashlib
import json
import math
from statistics import mean

VERSION='ALFA_PRIMARY_ALT_BASE_PRICE_PATH_V1'
FIELDS=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')
PROOF='primary_alt_horizon_proof'
DIGEST='primary_alt_horizon_sha256'
SOURCE='_primary_alt_source'
READY='_primary_alt_inputs_ready_ms'
_SCOPE=ContextVar('primary_alt_price_path',default=None)
M15=900000
H1=3600000
N=16  # existing fixed 240m M15 first-passage window
MAX_BARS=145

def _num(x):return type(x) in (int,float) and math.isfinite(x)
def _time(x):return type(x) is int and x>0
def _digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

@contextmanager
def cycle(now,rows,enabled):
    ready={}
    for r in rows:
        if isinstance(r,dict) and isinstance(r.get('symbol'),str):
            sym=r['symbol'];ready[sym]=None if sym in ready else r.get(READY)
    token=_SCOPE.set((now,ready,{}) if enabled and any(_time(v) and v<now for v in ready.values()) else None)
    try:yield
    finally:_SCOPE.reset(token)

def active():return _SCOPE.get() is not None

def _frame(rows,step,cutoff):
    out=[]
    for b in rows:
        v=list(b) if isinstance(b,(list,tuple)) else [b.ts,b.open,b.high,b.low,b.close]
        if len(v)!=5 or not _time(v[0]) or v[0]%step:return None
        if v[0]+step>=cutoff:continue  # strictly prior to event/decision
        if not all(_num(x) and x>0 for x in v[1:]):return None
        if not v[3]<=min(v[1],v[4])<=max(v[1],v[4])<=v[2]:return None
        out.append(v)
    out=out[-MAX_BARS:]
    if len(out)<15 or not all(b[0]-a[0]==step for a,b in zip(out,out[1:])):return None
    if not 0<cutoff-(out[-1][0]+step)<=step:return None
    return out

def _atr(rows):
    r=rows[-15:]
    return mean(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(r,r[1:]))

def _er(rows):
    r=rows[-9:];path=sum(abs(b[4]-a[4]) for a,b in zip(r,r[1:]))
    return abs(r[-1][4]-r[0][4])/path if path else 0.

def _round(p,tick,side):
    p,t=Decimal(str(p)),Decimal(str(tick))
    return float((p/t).to_integral_value(rounding=ROUND_FLOOR if side==1 else ROUND_CEILING)*t)

def verify_alt_horizon(c,closed_m15,closed_h1,now_ms):
    """Return a deterministic, replayable price-path receipt or None (UNKNOWN).
    The caller's ordinary scope supplies actual input readiness and representative.
    Bars received in this scan are decision-known; no historical receive time is invented.
    """
    try:
        if c.get('primary_target_origin')!='ALTERNATIVE_BASE' or c.get('v168_tp_band')!='BASE' or c.get('target_kind')!='V1684_CONFIRMED_ZONE':return None
        frozen=[c.get(k) for k in FIELDS]
        if _digest(c.get('primary_target_frozen'))!=_digest(frozen) or not all(x is not None and type(x) is not bool for x in frozen):return None
        if not all(isinstance(c.get(k),str) and c[k] for k in ('symbol','v167_route')) or any(not ((type(c.get(k)) is str and c[k]) or (type(c.get(k)) is int and c[k]>0)) for k in ('signal_event_key','signal_id')) or c.get('order_type') not in ('MARKET','LIMIT'):return None
        ready=c.get(READY);signal=c.get('signal_known_ts')
        if not all(_time(x) for x in (now_ms,ready,signal)) or not (ready<now_ms and signal<=now_ms):return None
        cutoff=min(signal,now_ms)
        side=c['side'];entry,sl,tp,tick=(c[k] for k in ('entry','stop','tp','tick'))
        if type(side) is not int or side not in (-1,1) or not all(_num(x) and x>0 for x in (entry,sl,tp,tick)):return None
        risk=side*(entry-sl);gain=side*(tp-entry)
        if risk<=0 or gain<=0 or not 1.8-1e-8<=gain/risk<=2.5+1e-8:return None
        source=c.get(SOURCE)
        if type(source) is not dict or set(source)!={'step','center_ts','native_level','distance','confirmed_ms'} or type(source['step']) is not int or source['step'] not in (M15,H1) or not _time(source['center_ts']) or not all(_num(source[k]) for k in ('native_level','distance')):return None
        m=_frame(closed_m15,M15,cutoff);h=_frame(closed_h1,H1,cutoff)
        if not m or not h:return None
        src=m if source['step']==M15 else h
        hits=[i for i,b in enumerate(src) if b[0]==source['center_ts']]
        if len(hits)!=1:return None
        ix=hits[0]
        if ix<=0 or ix>=len(src)-1:return None
        before,center,after=src[ix-1:ix+2];p=center[2 if side==1 else 3]
        if not _time(source['confirmed_ms']) or source['confirmed_ms']!=after[0]+source['step'] or source['confirmed_ms']>=cutoff:return None
        if source['native_level']!=p or source['distance']!=side*(p-entry) or source['distance']<=tick:return None
        if not all(side*(p-x[2 if side==1 else 3])>=tick*.5 for x in (before,after)):return None
        if _round(entry+side*source['distance'],tick,side)!=tp:return None
        a,ah=_atr(m),_atr(h)
        if not all(_num(x) and x>0 for x in (a,ah)) or len(m)<N+16:return None
        # The existing fixed 240m M15 model: contiguous disjoint historical
        # windows, ATR ratio .4..2.5, ER difference<=.25, direction agreement,
        # STOP wins same-bar ambiguity. Only a demonstrated price path, no fill.
        current=m[-1][4]-m[-9][4];er=_er(m)
        target_units=gain/a;stop_units=risk/a;paths=[]
        for i in range(len(m)-N-1,14,-N):
            pre=m[i-14:i+1];future=m[i+1:i+N+1];v=_atr(pre)
            if not v or not .4<=v/a<=2.5 or abs(er-_er(pre))>.25:continue
            trend=m[i][4]-m[i-8][4]
            if abs(current)>.5*a and current*trend<0:continue
            ref=m[i][4];outcome='TIMEOUT';event=future[-1][0]+M15
            for b in future:
                fav=side*((b[2] if side==1 else b[3])-ref)/v
                adv=-side*((b[3] if side==1 else b[2])-ref)/v
                if adv>=stop_units:outcome='STOP';event=b[0]+M15;break
                if fav>=target_units:outcome='TP';event=b[0]+M15;break
            paths.append([pre[-1][0]+M15,future[-1][0]+M15,event,outcome])
        if not any(x[3]=='TP' for x in paths):return None
        return dict(version=VERSION,status='OBSERVED_CONDITIONAL_PRICE_PATH',frozen=frozen,route=c['v167_route'],
            origin=c['primary_target_origin'],source=dict(source),signal_known_ts=signal,input_ready_ms=ready,asof_ms=now_ms,
            cutoff_ms=cutoff,tick=tick,atr_m15=a,atr_h1=ah,target_atr_m15=target_units,target_atr_h1=gain/ah,
            stop_atr_m15=stop_units,horizon_min=240,paths=paths,closed_m15=m,closed_h1=h)
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError,AttributeError):return None

def issue(c,m15,h1,now,source):
    s=_SCOPE.get()
    if not s or s[0]!=now or not source:return
    try:
        ready=s[1].get(c.get('symbol'))
        d={**c,SOURCE:source,READY:ready}
        proof=verify_alt_horizon(d,m15,h1,now)
        if proof is None:return
        digest=_digest(proof);s[2][digest]=deepcopy(proof)
        c[PROOF]=proof;c[DIGEST]=digest
    except (TypeError,ValueError,OverflowError):return

def live_verified(c):
    s=_SCOPE.get()
    try:
        p=c[PROOF];d=c[DIGEST]
        return bool(s and p['asof_ms']==s[0] and d in s[2] and d==_digest(p) and p==s[2][d] and
            _digest(p['frozen'])==_digest([c.get(k) for k in FIELDS])==_digest(c.get('primary_target_frozen')) and
            p['route']==c.get('v167_route') and p['signal_known_ts']==c.get('signal_known_ts') and
            p['tick']==c.get('tick') and c.get('primary_target_origin')=='ALTERNATIVE_BASE' and
            c.get('v168_tp_band')=='BASE' and c.get('target_kind')=='V1684_CONFIRMED_ZONE')
    except (KeyError,TypeError,ValueError,OverflowError):return False

def historical_verified(c,now):
    try:
        p=c[PROOF];d=c[DIGEST]
        if p['asof_ms']!=now or d!=_digest(p):return False
        base={**c,SOURCE:p['source'],READY:p['input_ready_ms']}
        return _digest(verify_alt_horizon(base,p['closed_m15'],p['closed_h1'],now))==d
    except (KeyError,TypeError,ValueError,OverflowError):return False
