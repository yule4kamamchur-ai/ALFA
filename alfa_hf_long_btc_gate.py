"""Owner-authorized HF PAPER LONG/BTC entry gate; default OFF.
No new data requests, no strategy/exit/risk changes. Missing evidence remains
UNKNOWN (not a bearish classification and not a positive exemption).
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import os
import alfa_entry_context as ec
import alfa_high_freq_paper as hf

FLAG='ALFA_HF_BLOCK_LONG_BTC_DOWN'
VERSION='HF_LONG_BTC_DOWN_V1'
REASON='HF_LONG_BTC_DOWN'
LIMIT_REASON='LIMIT_HF_LONG_BTC_DOWN'
KEY='hf_long_btc_gate'
PENDING='_hf_long_btc_pending'
_FILL=ContextVar('hf_long_btc_native_pending',default=None)

def enabled():
    return os.getenv(FLAG)=='true' and hf.active() and ec._SCOPE.get() is not None

def _identity(a):
    return (a.get('symbol'),a.get('side'),a.get('signal_id'),a.get('placed_ts'))

def _current(a):
    s=ec._sample(a)
    return s if isinstance(s,dict) and s.get('symbol')==a.get('symbol') else None

def _choose(a,ts,prior):
    valid=[s for s in (_current(a),prior) if isinstance(s,dict)
           and s.get('symbol')==a.get('symbol') and ec._ts(s.get('asof_ms')) and s['asof_ms']<=ts]
    return max(valid,key=lambda s:s['asof_ms']) if valid else None

def observe(a,ts,prior=None):
    """Same causal observation for all three inputs; no cross-cycle mix."""
    sample=_choose(a,ts,prior)
    (macro,ms),(rel,rs),(smt,ss)=[ec._field(k,sample,ts) for k in ('btc_macro','relative_alpha','smt')]
    leader=rel.get('label')=='LEADER' if isinstance(rel,dict) else None
    bullish=smt=='BULLISH' if smt is not None else None
    blocked=macro=='BEARISH' and leader is not True and bullish is not True
    return dict(version=VERSION,ts=ts,btc_macro=macro or 'UNKNOWN',
                relative_label=rel.get('label') if isinstance(rel,dict) else 'UNKNOWN',
                leader=leader,smt=smt or 'UNKNOWN',bullish_smt=bullish,
                reason=REASON if blocked else None,
                status='BLOCK' if blocked else 'EXEMPT' if macro=='BEARISH' else 'UNKNOWN' if macro is None else 'ALLOW',
                source=dict(btc_macro=ms,relative_alpha=rs,smt=ss))

def check(c,ts):
    if not enabled() or type(c.get('side')) is not int or c.get('side')!=1 or not hf.registered(c):
        return None
    try:return observe(c,ts)
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return dict(version=VERSION,ts=ts,btc_macro='UNKNOWN',relative_label='UNKNOWN',
                    leader=None,smt='UNKNOWN',bullish_smt=None,reason=None,status='UNKNOWN',source={})

def note_created(a,observation):
    if observation is None:return
    a[KEY]=deepcopy(observation)
    if a.get('phase')=='PENDING_LIMIT':
        a[PENDING]=dict(version=VERSION,identity=list(_identity(a)),sample=deepcopy(_current(a)))

def _pending_valid(a):
    p=a.get(PENDING)
    return (a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None
            and a.get('alpha_profile')=='V168_PROFIT_5_7' and a.get('side')==1
            and isinstance(p,dict) and p.get('version')==VERSION and p.get('identity')==list(_identity(a)))

@contextmanager
def pending_scope(a):
    # Only the authoritative actual slot wrapper installs the active object.
    token=_FILL.set(a if enabled() and _pending_valid(a) else None)
    try:yield
    finally:_FILL.reset(token)

def before_fill(a,ts,*,bar_start=None):
    if _FILL.get() is not a or not enabled() or not _pending_valid(a):return None
    # An OHLC touch can occur anywhere in the candle: no snapshot newer
    # than its open is allowed to veto an earlier unseen trade. Clear only
    # a pending order explicitly created under this policy; no retroactive
    # veto of an existing OPEN or pre-policy pending order.
    cutoff=bar_start if bar_start is not None else ts
    p=a[PENDING]
    try:
        o=observe(a,cutoff,p.get('sample'))
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return None
    o.update(fill_event_ts=ts,event_clock='BAR_OPEN_BOUND' if bar_start is not None else 'QUOTE')
    a[KEY]=o
    if o['reason']:
        a.pop(PENDING,None)
        return LIMIT_REASON
    return None

def after_advance(a):
    if not isinstance(a,dict) or PENDING not in a:return
    if a.get('phase')!='PENDING_LIMIT':
        a.pop(PENDING,None);return
    if not enabled() or not _pending_valid(a):return
    current=_current(a);previous=a[PENDING].get('sample')
    if current is not None and (not isinstance(previous,dict) or current['asof_ms']>previous.get('asof_ms',0)):
        a[PENDING]['sample']=deepcopy(current)
