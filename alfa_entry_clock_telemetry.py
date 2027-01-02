"""Independent passive timing witnesses; never imported by the BTC admission gate.

This records two scan observations for a native fill, even if they are too
late/old to use. The clock relation is descriptive, not an admission result.
No API calls, new trading inputs, TTL changes or historical backfill.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json
import os
import re
import time
from threading import Lock

FLAG = 'ALFA_ENTRY_CLOCK_TELEMETRY_ENABLED'
VERSION = 'ALFA_ENTRY_CLOCK_V1'
KEY = 'entry_clock_telemetry'
PENDING = '_entry_clock_pending'
M15 = 900_000
H1 = 3_600_000
MAX_ROWS = 20_000
MAX_RECEIPT_BYTES = 8_192
_SCAN = ContextVar('alfa_clock_scan', default=None)
_SCOPE = ContextVar('alfa_clock_primary', default=None)


def enabled():
    return os.getenv(FLAG) == 'true'


def now_ms():
    return time.time_ns() // 1_000_000


def _ts(v):
    return type(v) is int and v > 0


def new_capture(allowed):
    try:
        return Capture() if allowed is True and enabled() else None
    except Exception:
        return None


def observe(capture, method, *args):
    """No observer exception may enter a native scan or admission path."""
    try:
        if capture is not None:getattr(capture,method)(*args)
    except Exception:
        return


def stamp(capture):
    try:
        return now_ms() if capture is not None else None
    except Exception:
        return None


class Capture:
    """Ephemeral exact-object clocks. Retain references to prevent id reuse.
    Direct M15/H1 bars only; derived/unwitnessed rows remain UNKNOWN.
    """
    def __init__(self):
        self._bars = {}
        self._lock = Lock()
        self._ticker = None
        self.macro_ts = None
        self.rank_ts = None
        self.smt_ts = {}

    def bars(self, sym, tf, rows, received, parsed):
        try:
            if tf not in ('Min15','Min60') or not (_ts(received) and _ts(parsed) and received <= parsed):
                return
            with self._lock:
                for b in rows:
                    if len(self._bars) >= MAX_ROWS:
                        break
                    self._bars[id(b)] = (b,sym,tf,received,parsed)
        except Exception:
            return

    def tickers(self, rows, received):
        try:
            row = rows.get('BTC_USDT')
            if isinstance(row,dict) and _ts(received):
                self._ticker = (row,received)
        except Exception:
            return

    def macro(self):
        self.macro_ts = stamp(self)

    def rank(self):
        self.rank_ts = stamp(self)

    def smt(self, sym):
        try:
            self.smt_ts[sym] = stamp(self)
        except Exception:
            return

    def _bars_clock(self, sym, tf, rows, asof):
        step = M15 if tf == 'Min15' else H1
        if not rows:
            return (None,None,None)
        close = rows[-1].ts + step
        # The requested period must be exact, not merely earlier than asof.
        if close != asof//step*step:
            return (None,None,None)
        matches = [self._bars.get(id(b)) for b in rows]
        if any(m is None or m[0] is not b or m[1:3] != (sym,tf)
               or b.ts+step > m[3] for b,m in zip(rows,matches)):
            return (close,None,None)
        return (close,max(m[3] for m in matches),max(m[4] for m in matches))

    def snapshot(self, state, data, ticker, asof, fields):
        """Capture clocks of the exact selected data. A rank depends on the
        full eligible cross section; record all 12, not just this symbol.
        The computation clock also bounds native eligibility/rank preparation.
        """
        try:
            from alfa_entry_context import _ticker_ts
            rows = sorted((r for r in state.get('instruments',[]) if not r.get('retired_symbol')),
                          key=lambda r:r['symbol'])
            members = []
            for r in rows[:12]:
                ra=r.get('relative_alpha') or {}
                members.append(dict(symbol=r['symbol'],eligible=ra.get('available') is True,
                    analysis_fresh=r.get('analysis_fresh') is True,
                    rank=ra.get('cross_rank') if type(ra.get('cross_rank')) is int else None,
                    label=ra.get('label') if ra.get('label') in ('LEADER','LAGGARD','NEUTRAL','INDEPENDENT') else 'UNKNOWN'))
            btc15=self._bars_clock('BTC_USDT','Min15',data.get(('BTC_USDT','Min15'),[]),asof)
            btc1=self._bars_clock('BTC_USDT','Min60',data.get(('BTC_USDT','Min60'),[]),asof)
            alt={r['symbol']:self._bars_clock(r['symbol'],'Min15',data.get((r['symbol'],'Min15'),[]),asof) for r in rows[:12]}
            eligible=[m for m in members if m['eligible']]
            complete=(len(rows)==len(members)==12 and len({m['symbol'] for m in members})==12
                      and len(eligible)==12 and all(m['analysis_fresh'] for m in members)
                      and sorted(m['rank'] for m in members if m['rank'] is not None)==list(range(1,13)))
            rank_inputs=[btc15]+[alt[m['symbol']] for m in eligible]
            rank_receive=_max_known([x[1] for x in rank_inputs]) if complete else None
            rank_parsed=_max_known([x[2] for x in rank_inputs]) if complete else None
            source=_ticker_ts(ticker)
            ticker_receive=self._ticker[1] if self._ticker and self._ticker[0] is ticker else None
            macro_receive=_max_known([ticker_receive,btc15[1],btc1[1]])
            result={}
            for sym, obs in fields.items():
                if sym not in alt:continue
                native=obs['fields']
                smt_receive=_max_known([btc15[1],alt[sym][1]])
                smt_parsed=_max_known([btc15[2],alt[sym][2]])
                m15=asof//M15*M15
                pair_close=m15 if btc15[0]==m15 and alt[sym][0]==m15 else None
                rank_close=m15 if complete and all(x[0]==m15 for x in rank_inputs) else None
                result[sym]=dict(asof_ts=asof,rank_members=deepcopy(members),
                    rank_members_complete=complete,
                    fields={
                        'btc_macro':_field(source,macro_receive,self.macro_ts,btc15[0],m15,native['btc_macro'],
                            received_ts_scope='BTC_TICKER_AND_SELECTED_M15_H1',
                            ticker_received_ts=ticker_receive,btc_m15_close_ts=btc15[0],
                            btc_h1_close_ts=btc1[0]),
                        'relative_alpha':_field(rank_close,rank_receive,self.rank_ts,rank_close,m15,native['relative_alpha'],
                            received_ts_scope='M15_INPUTS_ONLY_MEMBERSHIP_KNOWN_AT_COMPUTE',parsed_ts=rank_parsed),
                        'smt':_field(pair_close,smt_receive,self.smt_ts.get(sym),pair_close,m15,native['smt'],
                            received_ts_scope='BTC_AND_ALT_SELECTED_M15',parsed_ts=smt_parsed)})
            _SCAN.set((state,result))
        except Exception:
            _SCAN.set(None)


def _max_known(values):
    return max(values) if values and all(_ts(x) for x in values) else None


def _field(source, received, computed, close, expected_close, native, **extra):
    # No use of exchange source_ts as a substitute for receipt/compute time.
    return dict(source_ts=source if _ts(source) else None,
                received_ts=received if _ts(received) else None,
                computed_ts=computed if _ts(computed) else None,
                m15_close_ts=close if _ts(close) else None,expected_m15_close_ts=expected_close,
                native_reason=(native.get('source') or {}).get('reason'),
                # Values are explicitly OBSERVATION values, not attributed at fill.
                observation_value=deepcopy(native.get('value')),**extra)


@contextmanager
def primary_scope(state, allowed):
    cached=_SCAN.get()
    token=_SCOPE.set((cached[1] if cached and cached[0] is state else {}) if enabled() and allowed is True else None)
    try:
        yield
    finally:
        _SCOPE.reset(token)
        _SCAN.set(None)


def _identity(a):
    return [a.get('symbol'),a.get('side'),a.get('placed_ts'),a.get('signal_id') or a.get('trade_id'),a.get('entry'),a.get('order_type')]


def _nullable_ts(v):
    return v is None or _ts(v)


def _valid_sample(sample):
    from alfa_entry_context import REASONS
    if (not isinstance(sample,dict) or set(sample)!={'asof_ts','rank_members','rank_members_complete','fields'}
            or not _ts(sample.get('asof_ts'))):
        return False
    rows=sample.get('rank_members')
    if not isinstance(rows,list) or len(rows)>12 or type(sample.get('rank_members_complete')) is not bool:
        return False
    labels=('LEADER','LAGGARD','NEUTRAL','INDEPENDENT','UNKNOWN')
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={'symbol','eligible','analysis_fresh','rank','label'}
                or not isinstance(row.get('symbol'),str) or not re.fullmatch(r'[A-Z0-9]{1,24}_USDT',row['symbol'])
                or type(row.get('eligible')) is not bool or type(row.get('analysis_fresh')) is not bool
                or row.get('label') not in labels
                or (row.get('rank') is not None and (type(row['rank']) is not int or not 1<=row['rank']<=12))):
            return False
    if len({r['symbol'] for r in rows})!=len(rows):return False
    if sample['rank_members_complete'] and (len(rows)!=12 or not all(r['eligible'] and r['analysis_fresh'] for r in rows)
            or sorted(r['rank'] for r in rows if r['rank'] is not None)!=list(range(1,13))):return False
    fields=sample.get('fields')
    if not isinstance(fields,dict) or set(fields)!={'btc_macro','relative_alpha','smt'}:return False
    expected=sample['asof_ts']//M15*M15
    base={'source_ts','received_ts','computed_ts','m15_close_ts','expected_m15_close_ts',
          'native_reason','observation_value','received_ts_scope'}
    annotated={'clock_relation','source_age_ms','same_m15_as_cutoff'}
    extras={'btc_macro':{'ticker_received_ts','btc_m15_close_ts','btc_h1_close_ts'},
            'relative_alpha':{'parsed_ts'},'smt':{'parsed_ts'}}
    scopes={'btc_macro':'BTC_TICKER_AND_SELECTED_M15_H1',
            'relative_alpha':'M15_INPUTS_ONLY_MEMBERSHIP_KNOWN_AT_COMPUTE',
            'smt':'BTC_AND_ALT_SELECTED_M15'}
    for f,v in fields.items():
        if not isinstance(v,dict):return False
        keys=base|extras[f]
        if set(v) not in (keys,keys|annotated):return False
        if v['expected_m15_close_ts']!=expected or v['m15_close_ts'] not in (None,expected):return False
        if v['received_ts_scope']!=scopes[f]:return False
        if not all(_nullable_ts(v[k]) for k in {'source_ts','received_ts','computed_ts','m15_close_ts'}|extras[f]):return False
        if v['native_reason'] is not None and (not isinstance(v['native_reason'],str) or v['native_reason'] not in REASONS):return False
        value=v['observation_value']
        if f=='btc_macro':
            if value is not None and value not in ('BULLISH','BEARISH','NEUTRAL'):return False
            if v['btc_m15_close_ts']!=v['m15_close_ts'] or v['btc_h1_close_ts'] not in (None,sample['asof_ts']//H1*H1):return False
        else:
            if v['source_ts']!=v['m15_close_ts']:return False
            if f=='smt' and value is not None and value not in ('BULLISH','BEARISH','NO_SIGNAL'):return False
            if f=='relative_alpha':
                if not sample['rank_members_complete'] and v['received_ts'] is not None:return False
                if value is not None and (not isinstance(value,dict) or set(value)!={'label','absolute_label','cross_rank'}
                        or value['label'] not in labels or value['absolute_label'] not in labels
                        or type(value['cross_rank']) is not int or not 1<=value['cross_rank']<=12):return False
    return True


def _annotate(sample, cutoff):
    if not isinstance(sample,dict):
        return None
    try:
        if not _valid_sample(sample):return None
        out=deepcopy(sample)
        for v in out['fields'].values():
            source,received,computed=(v[k] for k in ('source_ts','received_ts','computed_ts'))
            if (not _ts(cutoff) or not all(_ts(x) for x in (source,received,computed)) or not source<=received<=computed
                    or ('parsed_ts' in v and (not _ts(v['parsed_ts']) or not received<=v['parsed_ts']<=computed))):
                relation='UNKNOWN'
            elif computed>cutoff or received>cutoff or source>cutoff:
                relation='AFTER_FILL'
            else:
                relation='BEFORE_OR_AT_FILL'
            v['clock_relation']=relation
            # Descriptive only: no TTL, boundary or UNKNOWN decisions are changed.
            v['source_age_ms']=cutoff-source if _ts(cutoff) and _ts(source) else None
            v['same_m15_as_cutoff']=(v['m15_close_ts']==cutoff//M15*M15
                                     if _ts(cutoff) and _ts(v['m15_close_ts']) else None)
        return out
    except Exception:
        return None


def _fits(payload):
    return len(json.dumps(payload,allow_nan=False,separators=(',',':')).encode())<=MAX_RECEIPT_BYTES


def _pending(a):
    scope=_SCOPE.get()
    current=scope.get(a.get('symbol')) if scope is not None else None
    if current is not None:
        sample=dict(identity=_identity(a),observation=deepcopy(current))
        if _fits(sample):
            a[PENDING]=sample


def _cutoff(fill,event_clock):
    return (fill-60_000 if event_clock=='NATIVE_LIMIT_BAR_CLOSE' else fill
            if event_clock in ('NATIVE_MARKET_ADMISSION','NATIVE_LIMIT_QUOTE') else None)


def _fill(a, event_clock):
    if KEY in a:
        return
    fill=a.get('opened_ts')
    if not _ts(fill):return
    scope=_SCOPE.get()
    current=scope.get(a['symbol']) if scope is not None else None
    prev=a.get(PENDING)
    prior=prev.get('observation') if isinstance(prev,dict) and prev.get('identity')==_identity(a) else None
    # Bar touch is interval-censored, not a known execution at the bar close.
    cutoff=_cutoff(fill,event_clock)
    # MARKET opened_ts is a native ledger decision, not a separate observed
    # receipt clock. Only a native LIMIT evaluation carries observed_at_ms.
    observed=None
    for e in reversed(a.get('eval_events') or []):
        if isinstance(e,dict) and e.get('ts')==fill and e.get('step') in ('FILL_QUOTE','FILL_BAR'):
            t=e.get('observed_at_ms')
            if _ts(t) and t>=fill:observed=t
            break
    r=dict(version=VERSION,identity=_identity(a),fill_ts=fill,fill_observed_ts=observed,event_clock=event_clock,
           clock_semantics='SOURCE_EXCHANGE_OR_BAR_CLOSE; RECEIVE_DECODED_FETCH_RETURN; COMPUTE_LOCAL_COMPLETION',
           receipt_recorded_ts=stamp(True),
           causal_cutoff_ts=cutoff,current=_annotate(current,cutoff),previous=_annotate(prior,cutoff))
    if not _fits(r):
        r.update(current=None,previous=None,reason='RECEIPT_SIZE_LIMIT')
    if _fits(r):a[KEY]=r
    a.pop(PENDING,None)


def note_created(a, event_clock):
    try:
        if not enabled() or _SCOPE.get() is None:return
        if a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None:
            _pending(a)
        elif a.get('phase')=='OPEN' and a.get('order_type')=='MARKET':
            _fill(a,event_clock)
    except Exception:
        return


def after_advance(a, was_pending, event_clock):
    try:
        if not enabled() or _SCOPE.get() is None or not was_pending:return
        if a.get('phase')=='OPEN' and _ts(a.get('opened_ts')):
            _fill(a,event_clock)
        elif a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None:
            _pending(a)
    except Exception:
        return


def copy_receipt(a):
    try:
        r=a.get(KEY)
        keys={'version','identity','fill_ts','fill_observed_ts','event_clock','clock_semantics',
              'receipt_recorded_ts','causal_cutoff_ts','current','previous'}
        if not (isinstance(r,dict) and set(r) in (keys,keys|{'reason'})
                and r.get('version')==VERSION and r.get('identity')==_identity(a)
                and _ts(r.get('fill_ts')) and r['fill_ts']==a.get('opened_ts') and _fits(r)):
            return {}
        if r.get('reason') not in (None,'RECEIPT_SIZE_LIMIT'):return {}
        if r.get('reason')=='RECEIPT_SIZE_LIMIT' and (r['current'] is not None or r['previous'] is not None):return {}
        clock=r['event_clock'];order=a.get('order_type')
        if order=='MARKET':
            if clock!='NATIVE_MARKET_ADMISSION' or r['fill_observed_ts'] is not None:return {}
        elif order=='LIMIT':
            if clock not in ('NATIVE_LIMIT_QUOTE','NATIVE_LIMIT_BAR_CLOSE','NATIVE_LIMIT_LEDGER_OPENED_TS'):return {}
        else:return {}
        observed=r['fill_observed_ts']
        if not _nullable_ts(observed) or (observed is not None and observed<r['fill_ts']):return {}
        if not _nullable_ts(r['receipt_recorded_ts']):return {}
        if r['clock_semantics']!='SOURCE_EXCHANGE_OR_BAR_CLOSE; RECEIVE_DECODED_FETCH_RETURN; COMPUTE_LOCAL_COMPLETION':return {}
        cutoff=_cutoff(r['fill_ts'],clock)
        if r['causal_cutoff_ts']!=cutoff:return {}
        for k in ('current','previous'):
            if r[k] is not None:
                annotated=_annotate(r[k],cutoff)
                if annotated is None or annotated!=r[k]:return {}
        return {KEY:deepcopy(r)}
    except Exception:
        return {}
