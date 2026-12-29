"""Isolated owner-authorized ordinary PAPER entry experiment, default OFF.

The ContextVar authorizes only new entries; persisted receipts are validated
independently of the current flag so rollback never invalidates old positions.
Pure geometry helpers may be used in offline research without admission.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
import json, math, os

FLAG='HIGH_FREQ_PAPER'
KEY='alfa_high_freq_geometry'
VERSION='HIGH_FREQ_PAPER_V1'
MIN_STOP=.006
MAX_STOP=.03
MIN_TARGET=Decimal('.004')
MAX_LIMIT=Decimal('.01')
TTL_MIN=60
TTL_MS=3600000
COOLDOWN_MS=3600000
_SCOPE=ContextVar('alfa_high_freq_paper',default=None)
_ADAPTIVE_REQUOTE=ContextVar('alfa_high_freq_adaptive_requote',default=None)

@contextmanager
def cycle(ordinary):
    import alfa_ict_paper as ict
    token=_SCOPE.set(set() if ordinary is True and os.getenv(FLAG)=='true' else None)
    btc_token=ict._BTC.set(None)
    try:yield
    finally:
        ict._BTC.reset(btc_token)
        _SCOPE.reset(token)

def active():
    import alfa_clean_profile as clean
    return _SCOPE.get() is not None and clean.economics_v2() and os.getenv('ALFA_PAPER_TARGET10','false').lower()!='true'

def adaptive_allowed(c):
    # Coexistence keeps the existing independently-issued Adaptive lane,
    # never lets a raw marker convert Legacy into an exception.
    import atlas_intraday as pilot
    if (not active() or c.get('_clean_v2_adaptive_primary') is not True
            or c.get('_clean_v2_adaptive_baseline') is True or KEY in c or c.get('v167_route')!='SMC_SWEEP_MSS' or not pilot.marked(c)):
        return False
    scope=pilot._SCOPE.get()
    if scope is None:return False
    nominal=scope.get('nominal_ms')
    return ((type(nominal) is int and pilot.verified(c,nominal))
            or _ADAPTIVE_REQUOTE.get()==(nominal,pilot.identity(c)))

@contextmanager
def adaptive_requote(old,fresh,nominal,generated=()):
    # Called ONLY after the existing PR150 detector regenerated the exact
    # same Adaptive signal on the refreshed BBO; funding precedes native
    # replacement of the issued identity. Scope only that funding check.
    import atlas_intraday as pilot
    allowed=(adaptive_allowed(old) and fresh.get('_clean_v2_adaptive_primary') is True and pilot.marked(fresh)
             and all(old.get(k)==fresh.get(k) for k in ('symbol','side','order_type','signal_id','signal_event_key','stop','tp','target_kind','v167_route'))
             and any(fresh['risk']>=x['risk'] and pilot.identity(x)==pilot.identity(dict(fresh,stop=x['stop'],risk=x['risk'])) for x in generated))
    token=_ADAPTIVE_REQUOTE.set((nominal,pilot.identity(fresh)) if allowed else None)
    try:yield
    finally:_ADAPTIVE_REQUOTE.reset(token)

def _num(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x<=0:raise ValueError('number')
    return Decimal(str(x))

def target_ok(c,tp):
    try:
        e,t=_num(c['entry']),_num(tp)
        s=c['side']
        return type(s) is int and s in (-1,1) and s*(t-e)>=MIN_TARGET*e
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False

def resting(c):
    try:
        if c.get('order_type')!='LIMIT' or type(c['side']) is not int or c['side'] not in (-1,1):return False
        e,t,bid,ask=map(_num,(c['entry'],c['tick'],c['bid'],c['ask']))
        q=ask if c['side']==1 else bid
        gap=c['side']*(q-e)
        return bid<=ask and t<=gap<=MAX_LIMIT*q
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False

def _key(m):
    return json.dumps(m,sort_keys=True,separators=(',',':'),allow_nan=False)

def issue(c,anchor,known,buffer,original,now):
    # This function is reached only from the pure causal M15 pivot builder.
    # A research caller receives geometry but cannot grant native authority.
    if any(k not in c for k in ('symbol','side','entry','stop','order_type','signal_id','signal_event_key')):return c
    c[KEY]=dict(version=VERSION,anchor_tf='M15',anchor=anchor,anchor_known=known,
                buffer=buffer,original_invalidation=original,decision_ms=now,
                **{k:c[k] for k in ('symbol','side','entry','stop','order_type','signal_id','signal_event_key')})
    if active():
        _SCOPE.get().add(_key(c[KEY]))
        if os.getenv('ALFA_HF_NEXT_STRUCTURAL_TP_ENABLED')=='true':
            import alfa_hf_next_structural_tp as next_tp
            next_tp.register_seed(c)
    return c

def geometry_ok(c):
    try:
        m=c[KEY]
        import alfa_ict_paper as ict
        if isinstance(m,dict) and m.get('version')==ict.VERSION:return ict.geometry_ok(c)
        if type(m) is not dict or set(m)!={'version','anchor_tf','anchor','anchor_known','buffer','original_invalidation','decision_ms','symbol','side','entry','stop','order_type','signal_id','signal_event_key'}:return False
        if m['version']!=VERSION or m['anchor_tf']!='M15':return False
        if any(m[k]!=c.get(k) for k in ('symbol','side','entry','stop','order_type','signal_id','signal_event_key')):return False
        if not all(type(m[k]) is int and m[k]>0 for k in ('anchor_known','decision_ms')) or m['anchor_known']>m['decision_ms']:return False
        s=c['side'];e,sl,t,anchor,b,original=map(_num,(c['entry'],c['stop'],c['tick'],m['anchor'],m['buffer'],m['original_invalidation']))
        if type(s) is not int or s not in (-1,1) or c['order_type'] not in ('LIMIT','MARKET'):return False
        if not (Decimal('.006')*e<=s*(e-sl)<=Decimal('.03')*e and b>=2*t):return False
        from mexc_geometry import directional_round
        if directional_round(float(anchor)-s*float(b),float(t),-s)!=c['stop']:return False
        return s*(original-sl)+t*Decimal('0.000001')>=b
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError):return False

def registered(c):
    try:
        import alfa_ict_paper as ict
        return (active() and geometry_ok(c) and _key(c[KEY]) in _SCOPE.get()
                and (c[KEY].get('version')!=ict.VERSION or ict.enabled(c[KEY]['route'])))
    except (KeyError,TypeError,ValueError):return False

def reason(c,*,historical=False):
    """None means only HF geometry checks succeeded, never admission."""
    if not geometry_ok(c) or (not historical and not registered(c)):
        return 'HIGH_FREQ_M15_PROOF_UNKNOWN'
    if not target_ok(c,c.get('tp')):return 'HIGH_FREQ_TP_BELOW_0_4_PCT'
    if c['order_type']=='LIMIT':
        if c.get('limit_ttl_min')!=TTL_MIN or not resting(c):return 'HIGH_FREQ_LIMIT_RESTING_DISTANCE_OR_TTL'
    return None

def retained_limit(a):
    # Exact original funded receipt, persisted native candidate and placement.
    # Do not require current feature flag; never extend or rewrite expiry.
    try:
        if a.get(KEY) is None:return False
        from mexc_profit_v168 import _valid_primary_leverage_record
        z=a['sizing'];w=z['primary_leverage_witness'];c=w['candidate']
        p,e=a['placed_ts'],a['expires_ts']
        return (type(p) is int and type(e) is int and 0<p<e<=p+TTL_MS
                and c.get(KEY)==a[KEY] and c.get('limit_ttl_min')==TTL_MIN
                and c.get('order_type')=='LIMIT' and _valid_primary_leverage_record(a,z))
    except (KeyError,TypeError,ValueError,OverflowError):return False

def bind_raw(raw,base):
    # Native scanner's LIQUIDITY_SWEEP thesis omits top-level symbol.
    # Verify exact native signal/event symbol binding before adding it.
    if raw.get('symbol') is not None:return raw
    from mexc_direction import signal_event_key
    try:
        symbol=base['symbol'];ident=raw['signal_id'];s=raw['side'];known=raw['signal_known_ts']
        if (raw.get('setup')=='M5_LIQUIDITY_SWEEP_RECLAIM' and raw.get('family')=='LIQUIDITY_SWEEP'
                and type(ident) is str and ident.startswith(symbol+':')
                and raw['signal_event_key']==signal_event_key(symbol,s,known)):
            return {**raw,'symbol':symbol}
    except (KeyError,ValueError,TypeError):pass
    return raw
