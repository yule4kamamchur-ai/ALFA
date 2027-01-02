"""Additive, causal entry telemetry for the native primary PAPER slot only.

The observer reads the existing scan (no network). Admission and lifecycle run
first; an observer failure never changes an order, trade or risk decision.
A LIMIT placement is not a fill. Fill receipts are tied to the native ledger
opened_ts; an OHLC fill at bar close is not an observed intraminute execution.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import os
import json
import alfa_entry_clock_telemetry as entry_clocks

FLAG = 'ALFA_ENTRY_CONTEXT_TELEMETRY_ENABLED'
VERSION = 'ALFA_ENTRY_CONTEXT_V1'
PENDING_KEY = '_entry_context_pending_observation'
SCAN_AGE_MS = 120_000
BTC_TICKER_AGE_MS = 60_000
M15 = 900_000
H1 = 3_600_000
KINDS = {'btc_macro':'MEXC_BTC_MACRO_CLOSED_BARS_TICKER',
         'relative_alpha':'NATIVE_RELATIVE_ALPHA_M15','smt':'NATIVE_ICT_SMT_M15'}
MACRO_SIDE = {'BULLISH':1,'BEARISH':-1,'NEUTRAL':0}
LABELS = ('LEADER','LAGGARD','NEUTRAL','INDEPENDENT')
REASONS = frozenset(('NO_CAUSAL_SNAPSHOT','MISSING_BTC_TICKER_TIMESTAMP',
    'STALE_OR_FUTURE_SOURCE','BTC_BAR_BOUNDARY_UNPROVEN','BTC_MACRO_UNKNOWN',
    'RELATIVE_ALPHA_UNAVAILABLE','M15_BOUNDARY_UNPROVEN','SMT_DISABLED','SMT_INPUT_UNAVAILABLE',
    'SMT_AMBIGUOUS','OBSERVER_ERROR','M15_BOUNDARY_CHANGED','H1_BOUNDARY_CHANGED',
    'PARTIAL_CONTEXT','NO_VALID_CONTEXT'))
_SCAN = ContextVar('alfa_entry_context_scan', default=None)
_SCOPE = ContextVar('alfa_entry_context_primary', default=None)


def enabled():
    return os.getenv(FLAG)=='true'


def _capture_enabled():
    return enabled() or os.getenv('ALFA_HF_BLOCK_LONG_BTC_DOWN')=='true'


def _ts(value):
    return type(value) is int and value > 0


def _unknown_source(field, reason):
    return dict(kind=KINDS[field], known_ms=None, asof_ms=None, age_ms=None,
                observation_age_ms=None, reason=reason)


def _observation(field, asof, known=None, value=None, reason=None, **proof):
    source = _unknown_source(field, reason) if reason else dict(
        kind=KINDS[field],known_ms=known,asof_ms=asof,reason=None,**proof)
    return dict(value=value,source=source)


def _bar_close(rows, step, asof):
    # Raw fetched bars are open-clock; no future/unfinished bar contributes.
    if not isinstance(rows,(list,tuple)) or not rows:return None
    try:
        timestamps=[x.ts for x in rows]
        if (not all(_ts(t) and t%step==0 and t+step<=asof for t in timestamps)
                or timestamps!=sorted(set(timestamps))):
            return None
        return timestamps[-1]+step
    except (TypeError,ValueError,AttributeError):
        return None


def _ticker_ts(ticker):
    # Never use _observed_ts alone: native validation allows a missing raw
    # timestamp to fall back to receive time, and clamps slight future stamps.
    if not isinstance(ticker,dict):return None
    raw=ticker.get('timestamp')
    if type(raw) is int:stamp=raw
    elif isinstance(raw,str) and raw.isascii() and raw.isdecimal():
        try:stamp=int(raw)
        except ValueError:return None
    else:return None
    if 0<stamp<10_000_000_000:stamp*=1000
    return stamp if _ts(stamp) and ticker.get('_observed_ts')==stamp else None


def _btc(state,ticker,btc15,btc1,asof,btc_fresh):
    source=_ticker_ts(ticker)
    if source is None:return _observation('btc_macro',asof,reason='MISSING_BTC_TICKER_TIMESTAMP')
    if not btc_fresh or not 0<=asof-source<=BTC_TICKER_AGE_MS:
        return _observation('btc_macro',asof,reason='STALE_OR_FUTURE_SOURCE')
    c15,c1=_bar_close(btc15,M15,asof),_bar_close(btc1,H1,asof)
    if c15!=asof//M15*M15 or c1!=asof//H1*H1:
        return _observation('btc_macro',asof,reason='BTC_BAR_BOUNDARY_UNPROVEN')
    m=state.get('btc_macro') or {};value=m.get('state')
    if value not in MACRO_SIDE or type(m.get('side')) is not int or m['side']!=MACRO_SIDE[value]:
        return _observation('btc_macro',asof,reason='BTC_MACRO_UNKNOWN')
    return _observation('btc_macro',asof,source,value,m15_closed_ms=c15,h1_closed_ms=c1)


def _relative(row, alt15, btc15, asof):
    r=row.get('relative_alpha') or {}; c15=asof//M15*M15
    if (row.get('analysis_fresh') is not True or r.get('available') is not True
            or not _ts(r.get('cross_rank')) or r.get('label') not in LABELS):
        return _observation('relative_alpha',asof,reason='RELATIVE_ALPHA_UNAVAILABLE')
    if _bar_close(alt15,M15,asof)!=c15 or _bar_close(btc15,M15,asof)!=c15:
        return _observation('relative_alpha',asof,reason='M15_BOUNDARY_UNPROVEN')
    value=dict(label=r['label'],absolute_label=r.get('absolute_label') if r.get('absolute_label') in LABELS else 'UNKNOWN',
               cross_rank=r['cross_rank'])
    return _observation('relative_alpha',asof,c15,value,m15_closed_ms=c15)


def _smt(row,alt15,btc15,asof,on):
    if not on:return _observation('smt',asof,reason='SMT_DISABLED')
    try:
        from alfa_ict_market_context import smt_divergence
        tag=smt_divergence(alt15,btc15,now_ms=asof,step_ms=M15,side=1,alt_tick=row.get('tick'))
        evidence=tag.get('evidence') or {};known=evidence.get('known_ms')
        if known!=asof//M15*M15 or not _ts(known):
            return _observation('smt',asof,reason='SMT_INPUT_UNAVAILABLE')
        status=tag.get('status')
        if status=='NO_SIGNAL' and evidence.get('bullish') is False and evidence.get('bearish') is False:
            value='NO_SIGNAL'
        elif status=='OBSERVED' and evidence.get('bullish') is True and evidence.get('bearish') is False:
            value='BULLISH'
        elif status=='OBSERVED' and evidence.get('bullish') is False and evidence.get('bearish') is True:
            value='BEARISH'
        else:return _observation('smt',asof,reason='SMT_AMBIGUOUS' if status=='AMBIGUOUS' else 'SMT_INPUT_UNAVAILABLE')
        return _observation('smt',asof,known,value,m15_closed_ms=known)
    except Exception:return _observation('smt',asof,reason='OBSERVER_ERROR')


def remember_scan(state, data, btc_ticker, asof, btc_fresh, smt_enabled, *, clock_capture=None):
    """Bind the exact existing scan object to the data retrieval clock.

    All candle GETs precede the ticker batch in run_scan. asof is that batch's
    receipt clock (quote_ts), not the later publication or pressure timestamp.
    """
    _SCAN.set(None)
    if not _capture_enabled():return
    try:
        if not _ts(asof) or not _ts(state.get('updated_ts')) or asof>state['updated_ts']:return
        b15,b1=data.get(('BTC_USDT','Min15'),[]),data.get(('BTC_USDT','Min60'),[])
        macro=_btc(state,btc_ticker,b15,b1,asof,btc_fresh)
        out={}
        for row in state.get('instruments',[]):
            sym=row.get('symbol')
            if not isinstance(sym,str) or sym in out or row.get('retired_symbol'):continue
            alt=data.get((sym,'Min15'),[])
            out[sym]=dict(symbol=sym,asof_ms=asof,fields={
                'btc_macro':deepcopy(macro),'relative_alpha':_relative(row,alt,b15,asof),
                'smt':_smt(row,alt,b15,asof,smt_enabled)})
            if clock_capture is not None:entry_clocks.observe(clock_capture,'smt',sym)
        _SCAN.set((state,out))
        if clock_capture is not None:entry_clocks.observe(clock_capture,'snapshot',state,data,btc_ticker,asof,out)
    except Exception:
        # Do not fail the scanner; native admission can record UNKNOWN.
        _SCAN.set((state,{}))


@contextmanager
def primary_scope(state, *, allowed):
    """Only the existing primary invocation may write receipt metadata."""
    cached=_SCAN.get()
    snapshots=(cached[1] if cached is not None and cached[0] is state else {})
    token=_SCOPE.set(snapshots if allowed is True and _capture_enabled() else None)
    try:
        with entry_clocks.primary_scope(state,allowed):
            yield
    finally:
        _SCOPE.reset(token)
        _SCAN.set(None)


def _eligible(a):
    return (isinstance(a,dict) and a.get('alpha_profile')=='V168_PROFIT_5_7'
            and not a.get('v178_pair') and a.get('source')!='SHADOW'
            and type(a.get('side')) is int and a['side'] in (-1,1)
            and isinstance(a.get('symbol'),str) and _ts(a.get('placed_ts')))


def _sample(a):
    scope=_SCOPE.get()
    return scope.get(a['symbol']) if scope is not None else None


def _order_identity(a):
    ident=a.get('signal_id') or a.get('trade_id')
    return [a['symbol'],a['side'],a['placed_ts'],ident if isinstance(ident,str) else None]


def _select(a,ts):
    # The current scan may postdate a historical LIMIT bar fill. A bounded
    # previously persisted sample is permitted only if exact order-bound
    # and known before the event. A replaced/repriced record cannot borrow it.
    prior=a.get(PENDING_KEY)
    if not isinstance(prior,dict) or prior.get('order_identity')!=_order_identity(a):
        prior=None
    valid=[]
    for s in (_sample(a),prior):
        if (isinstance(s,dict) and s.get('symbol')==a['symbol'] and _ts(s.get('asof_ms')) and s['asof_ms']<=ts):
            valid.append(s)
    return max(valid,key=lambda s:s['asof_ms']) if valid else None


def _field(field, sample, ts):
    if sample is None:return None,_unknown_source(field,'NO_CAUSAL_SNAPSHOT')
    asof=sample['asof_ms']
    if not 0<=ts-asof<=SCAN_AGE_MS:return None,_unknown_source(field,'STALE_OR_FUTURE_SOURCE')
    obs=(sample.get('fields') or {}).get(field) or {};source=obs.get('source') or {};known=source.get('known_ms')
    if source.get('reason'):
        return None,_unknown_source(field,source['reason'] if isinstance(source['reason'],str) and source['reason'] in REASONS else 'OBSERVER_ERROR')
    if source.get('kind')!=KINDS[field] or source.get('asof_ms')!=asof or not _ts(known) or known>asof:
        return None,_unknown_source(field,'STALE_OR_FUTURE_SOURCE')
    if source.get('m15_closed_ms')!=ts//M15*M15:
        return None,_unknown_source(field,'M15_BOUNDARY_CHANGED')
    if field=='btc_macro':
        if source.get('h1_closed_ms')!=ts//H1*H1:
            return None,_unknown_source(field,'H1_BOUNDARY_CHANGED')
        if ts-known>BTC_TICKER_AGE_MS:return None,_unknown_source(field,'STALE_OR_FUTURE_SOURCE')
    elif known!=ts//M15*M15:
        return None,_unknown_source(field,'M15_BOUNDARY_CHANGED')
    value=obs.get('value')
    if ((field=='btc_macro' and value not in MACRO_SIDE) or
        (field=='relative_alpha' and (not isinstance(value,dict) or value.get('label') not in LABELS
          or not _ts(value.get('cross_rank')))) or
        (field=='smt' and value not in ('BULLISH','BEARISH','NO_SIGNAL'))):
        return None,_unknown_source(field,'OBSERVER_ERROR')
    proof={k:source[k] for k in ('m15_closed_ms','h1_closed_ms') if k in source}
    return deepcopy(value),dict(kind=KINDS[field],known_ms=known,asof_ms=asof,
                     age_ms=ts-known,observation_age_ms=ts-asof,reason=None,**proof)


def _clock(a,event,ts):
    if event=='PLACEMENT':return 'NATIVE_LIMIT_PLACEMENT'
    if a.get('order_type')=='MARKET':return 'NATIVE_MARKET_ADMISSION'
    events=a.get('eval_events') or []
    for row in reversed(events if isinstance(events,list) else []):
        if isinstance(row,dict) and row.get('ts')==ts and row.get('step') in ('FILL_BAR','FILL_QUOTE'):
            return 'NATIVE_LIMIT_BAR_CLOSE' if row['step']=='FILL_BAR' else 'NATIVE_LIMIT_QUOTE'
    return 'NATIVE_LIMIT_LEDGER_OPENED_TS'


def _build(a,event,ts,fields):
    values={k:v[0] for k,v in fields.items()};source={k:v[1] for k,v in fields.items()}
    macro=values['btc_macro'];rel=values['relative_alpha'] or {};smt=values['smt'];side=a['side']
    alignment=('UNKNOWN' if macro is None else 'NEUTRAL' if macro=='NEUTRAL'
               else 'WITH' if side==MACRO_SIDE[macro] else 'AGAINST')
    label=rel.get('label','UNKNOWN')
    smt_status=('UNKNOWN' if smt is None else 'NO_SIGNAL' if smt=='NO_SIGNAL'
                else 'ALIGNED' if side==MACRO_SIDE[smt] else 'OPPOSITE')
    observed=sum(v is not None for v in values.values())
    reasons={v['reason'] for v in source.values() if v['reason']}
    reason=None if observed==3 else (next(iter(reasons)) if observed==0 and len(reasons)==1 else 'PARTIAL_CONTEXT' if observed else 'NO_VALID_CONTEXT')
    ident=a.get('signal_id') or a.get('trade_id')
    return dict(version=VERSION,event_kind=event,event_clock=_clock(a,event,ts),
        symbol=a['symbol'],side=side,signal_id=ident if isinstance(ident,str) else None,
        placed_ts=a['placed_ts'],opened_ts=ts if event=='FILL' else None,entry_context_timestamp=ts,
        btc_macro_at_entry=macro or 'UNKNOWN',btc_alignment_at_entry=alignment,
        relative_label=label,relative_absolute_label=rel.get('absolute_label') if rel.get('absolute_label') in LABELS else 'UNKNOWN',
        relative_cross_rank=rel.get('cross_rank'),is_leader=None if label=='UNKNOWN' else label=='LEADER',
        directional_strength=None if label=='UNKNOWN' else label==('LEADER' if side==1 else 'LAGGARD'),
        smt_status=smt_status,smt_aligned=None if smt_status=='UNKNOWN' else smt_status=='ALIGNED',
        status='OBSERVED' if observed==3 else 'PARTIAL' if observed else 'UNKNOWN',reason=reason,source=source)


def _receipt(a,event,ts):
    sample=_select(a,ts)
    return _build(a,event,ts,{field:_field(field,sample,ts) for field in KINDS})


def _save(a,key,event,ts):
    if key in a or not _ts(ts):return
    try:
        out=_receipt(a,event,ts)
    except Exception:
        # No failure can affect entry/exit or restore a prior context.
        out=_build(a,event,ts,{field:(None,_unknown_source(field,'OBSERVER_ERROR')) for field in KINDS})
    a[key]=out


def _remember_pending(a):
    current=_sample(a)
    previous=a.get(PENDING_KEY)
    if isinstance(current,dict) and (not isinstance(previous,dict) or not _ts(previous.get('asof_ms'))
                                    or previous.get('order_identity')!=_order_identity(a)
                                    or current['asof_ms']>previous['asof_ms']):
        a[PENDING_KEY]={**deepcopy(current),'order_identity':_order_identity(a)}


def note_created(a):
    if not enabled() or _SCOPE.get() is None or not _eligible(a):return
    try:
        if a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None and a.get('order_type')=='LIMIT':
            _save(a,'placement_context','PLACEMENT',a['placed_ts'])
            _remember_pending(a)
        elif a.get('phase')=='OPEN' and a.get('order_type')=='MARKET' and a.get('opened_ts')==a['placed_ts']:
            _save(a,'entry_context','FILL',a['opened_ts'])
        entry_clocks.note_created(a,_clock(a,'FILL',a.get('opened_ts')))
    except Exception:return


def after_advance(a,was_pending):
    """Called immediately AFTER native advance, BEFORE native close record.

    The same-bar fill+STOP still has its actual opened_ts in the local active
    object even though the caller will subsequently remove the slot.
    """
    if not enabled() or _SCOPE.get() is None or not _eligible(a):return
    try:
        if was_pending and a.get('phase')=='OPEN' and _ts(a.get('opened_ts')) and a['opened_ts']>a['placed_ts']:
            _save(a,'entry_context','FILL',a['opened_ts'])
            a.pop(PENDING_KEY,None)
        elif a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None:
            _remember_pending(a)
        entry_clocks.after_advance(a,was_pending,_clock(a,'FILL',a.get('opened_ts')))
    except Exception:return


def copy_receipts(a):
    # Preserve already written valid receipts even if the observer is rolled
    # OFF; quarantine malformed/mismatched receipts from presentation without
    # editing the stored trade, and never let a copy failure alter lifecycle.
    out={}
    for key,event,ts_key in (('placement_context','PLACEMENT','placed_ts'),('entry_context','FILL','opened_ts')):
        try:
            r=a.get(key);ts=a.get(ts_key);ident=a.get('signal_id') or a.get('trade_id')
            if (not isinstance(r,dict) or r.get('version')!=VERSION or r.get('event_kind')!=event
                    or not _ts(ts) or r.get('entry_context_timestamp')!=ts
                    or r.get('symbol')!=a.get('symbol') or r.get('side')!=a.get('side')
                    or r.get('placed_ts')!=a.get('placed_ts') or r.get('opened_ts')!=(ts if event=='FILL' else None)
                    or r.get('signal_id')!=(ident if isinstance(ident,str) else None)):
                continue
            json.dumps(r,allow_nan=False)
            out[key]=deepcopy(r)
        except Exception:continue
    out.update(entry_clocks.copy_receipt(a))
    return out
