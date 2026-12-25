"""Passive read-only diagnostics for MARKET entry routing and drops.

Does NOT modify any trading decision, order type, sizing, SL/TP, RR,
Category A, Depth freshness, or execution path. Bounded counters only.
"""
from __future__ import annotations

KEY = 'alfa_market_diagnostics'
VERSION = 'ALFA_MARKET_DIAGNOSTICS_PASSIVE_V1'


def _bucket(book):
    st = book.setdefault(KEY, {
        'version': VERSION,
        'raw_market_seen': 0,
        'market_retained': 0,
        'market_substituted_to_limit': 0,
        'market_dropped_total': 0,
        'variant_drop_reasons': {},
        'admission_blocks': {},
        'sides': {'LONG': 0, 'SHORT': 0, 'UNKNOWN': 0},
        'by_route': {},
    })
    return st


MAX_ROUTES = 32


def _bounded_increment(mapping, value, limit=64):
    key=value if type(value) is str and 0<len(value)<=256 else 'UNKNOWN'
    if key in mapping or len(mapping)<limit-1:mapping[key]=mapping.get(key,0)+1
    else:mapping['__OTHER__']=mapping.get('__OTHER__',0)+1


def record_variant(book, *, symbol, route, side, raw_order_type, had_limit, had_market, drop_reason):
    """Legacy offline helper only; runtime uses cycle-local MarketCycle."""
    if raw_order_type != 'MARKET' or not isinstance(book, dict):
        return
    try:
        st = _bucket(book)
        st['raw_market_seen'] += 1
        s_lbl = 'LONG' if side == 1 else ('SHORT' if side == -1 else 'UNKNOWN')
        st['sides'][s_lbl] = st['sides'].get(s_lbl, 0) + 1
        rt = route if type(route) is str and 0<len(route)<=256 else 'UNKNOWN'
        if rt not in st['by_route'] and len(st['by_route'])>=MAX_ROUTES-1:rt='__OTHER__'
        r_row = st['by_route'].setdefault(rt, {'seen': 0, 'retained': 0, 'to_limit': 0, 'dropped': 0})
        r_row['seen'] += 1
        if had_market:
            st['market_retained'] += 1
            r_row['retained'] += 1
        elif had_limit:
            st['market_substituted_to_limit'] += 1
            r_row['to_limit'] += 1
        else:
            st['market_dropped_total'] += 1
            r_row['dropped'] += 1
        if drop_reason and drop_reason != 'OK':_bounded_increment(st['variant_drop_reasons'],drop_reason)
    except Exception:return


def record_admission_block(book, *, side, route, reason):
    """Legacy offline helper; these are stage blocks, not final decisions."""
    if not isinstance(book, dict) or not reason:return
    try:_bounded_increment(_bucket(book)['admission_blocks'],reason)
    except Exception:return


def summary(book):
    """Detached JSON-safe snapshot of legacy helper counts, no shared references."""
    from copy import deepcopy
    if not isinstance(book, dict) or KEY not in book:
        return deepcopy(_bucket({}))
    return deepcopy(book[KEY])


# Primary-only, cycle-local observer. Never persists into the trading book or
# exports event IDs/geometry. Counts observations separately from known unique
# identities. Overflow is explicit; unsupported evidence remains UNKNOWN.
from collections import Counter
import math,re
MAX_IDENTITIES = 4096
MAX_REASONS = 64
CYCLE_VERSION = 'ALFA_MARKET_LIMIT_CYCLE_FUNNEL_V2'
ORDERS = ('MARKET','LIMIT','UNKNOWN')


def _order(value):
    return value if value in ('MARKET','LIMIT') else 'UNKNOWN'


def _text(value):
    return value if type(value) is str and 0<len(value)<=256 else None


def _event(symbol, side, key):
    sym,ev=_text(symbol),_text(key)
    if not (sym and ev and len(ev)<=220 and type(side) is int and side in (-1,1)
            and re.fullmatch(r'[A-Z0-9]{1,24}_USDT',sym)
            and re.fullmatch(re.escape(sym)+':'+str(side)+r':EVENT:[0-9]+',ev)):return None
    return (sym,side,ev)


def _variant(c, event):
    route,sig,schema=(_text(c.get(k)) for k in ('v167_route','signal_id','model_schema'))
    vals=tuple(c.get(k) for k in ('entry','stop','tp'))
    if event is None or not all(x and len(x)<=220 for x in (route,sig,schema)) or not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in vals):
        return None
    order=_order(c.get('order_type'))
    if order=='UNKNOWN':return None
    return (event,route,sig,schema,order,vals)


def _count(mapping, value):
    key=_text(value) or 'UNKNOWN'
    if key in mapping or len(mapping)<MAX_REASONS-1:
        mapping[key]+=1
    else:
        mapping['__OTHER__']+=1


def _guard(fn):
    def guarded(self,*args,**kwargs):
        try:return fn(self,*args,**kwargs)
        except Exception:
            self.errors+=1
            return None
    return guarded


class MarketCycle:
    def __init__(self, now):
        self.now=now
        self.errors=0
        self.overflow=0
        self.raw_rows={}
        self.excluded_research_raw=0
        self.unmapped_raw_result=0
        self.groups={kind:dict(raw=0,raw_unknown_event=0,raw_results=Counter(),raw_events=set(),
            dna=Counter(),dna_market_absence=Counter(),targets=0,target_unknown_event=0,target_unknown_variant=0,
            target_events=set(),target_variants=set(),target_from_raw_order=Counter(),funded_preview=Counter(),stages=Counter(),
            outcomes=Counter(),final_rejection_reasons=Counter(),native_selected_receipt=Counter()) for kind in ORDERS}

    def _unique(self, values, key, group, unknown):
        if key is None:group[unknown]+=1
        elif key in values:return
        elif len(values)<MAX_IDENTITIES:values.add(key)
        else:self.overflow+=1;group[unknown]+=1

    @_guard
    def raw(self, idx, sym, route, c, primary_route):
        if not primary_route:
            self.excluded_research_raw+=1
            return
        order=_order(c.get('order_type'))
        g=self.groups[order];g['raw']+=1
        self._unique(g['raw_events'],_event(sym,c.get('side'),c.get('signal_event_key')),g,'raw_unknown_event')
        if len(self.raw_rows)<MAX_IDENTITIES:
            self.raw_rows[idx]=order
        else:self.overflow+=1

    @_guard
    def raw_result(self, idx, reason):
        # Excluded research rows deliberately have no mapping.
        order=self.raw_rows.get(idx)
        if order is not None:_count(self.groups[order]['raw_results'],reason)
        elif self.overflow:self.unmapped_raw_result+=1

    @_guard
    def dna_variant(self, idx, entry_variants, market, reason):
        order=self.raw_rows.get(idx)
        if order is None:return
        had_limit=any(isinstance(v,dict) and v.get('order_type')=='LIMIT' for v in entry_variants)
        had_market=market is not None
        g=self.groups[order]
        key=('BOTH_TYPES' if had_market and had_limit else 'MARKET_ONLY' if had_market else
             'LIMIT_ONLY' if had_limit else 'NO_VARIANT')
        g['dna'][key]+=1
        if order=='MARKET' and not had_market:_count(g['dna_market_absence'],reason)

    @_guard
    def target(self, raw_id, c, o, reason, pools, final_rejections, active):
        if o.get('research_only'):return
        order=_order(c.get('order_type'));g=self.groups[order];g['targets']+=1
        g['target_from_raw_order'][self.raw_rows.get(raw_id,'UNKNOWN')]+=1
        event=_event(c.get('symbol'),c.get('side'),c.get('signal_event_key'))
        self._unique(g['target_events'],event,g,'target_unknown_event')
        self._unique(g['target_variants'],_variant(c,event),g,'target_unknown_variant')
        # Native preview's default False is not proof of infeasibility. Only
        # the actual primary-funded preview with its reference marker counts.
        if 'reference_money_ok' not in o:money='NOT_EVALUATED_OR_UNOBSERVED'
        elif o.get('money_ok') is True:money='FUNDED_PREVIEW_PASS'
        else:money='FUNDED_PREVIEW_NOT_CONFIRMED'
        g['funded_preview'][money]+=1
        ident=id(c)
        if ident in pools[5]:stage='NATIVE_SELECTED'
        elif ident in pools[4]:
            stage='FINAL_REJECTED' if ident in (final_rejections or {}) else 'FINAL_NOT_SELECTED'
            if stage=='FINAL_REJECTED':_count(g['final_rejection_reasons'],reason)
        elif ident in pools[3]:stage='POST_PRESSURE_FILTER'
        elif ident in pools[2]:stage='BTC_PRESSURE_FILTER'
        elif ident in pools[1]:stage='SIGNAL_GATE_FILTER'
        elif ident in pools[0]:stage='ADMISSION_UNAVAILABLE'
        else:stage='PRE_FINAL_NOT_ELIGIBLE'
        g['stages'][stage]+=1;_count(g['outcomes'],reason)
        if stage=='NATIVE_SELECTED':
            # Selection is distinct from actual OPEN/PENDING. Confirm only
            # an exact native active receipt whose identity and time match.
            sig=_text(c.get('signal_id'))
            known_variant=_variant(c,event)
            records=[a for a in active if isinstance(a,dict) and known_variant is not None and a.get('signal_id')==sig
                     and a.get('symbol')==c.get('symbol') and a.get('side')==c.get('side')
                     and _order(a.get('order_type') or a.get('route'))==order
                     and a.get('signal_event_key')==event[2] and a.get('model_schema')==c.get('model_schema')
                     and all(type(a.get(k)) in (int,float) and a.get(k)==c.get(k) for k in ('entry','stop','tp'))]
            receipt='UNKNOWN'
            if len(records)==1:
                a=records[0]
                if order=='MARKET' and a.get('phase')=='OPEN' and a.get('opened_ts')==self.now:receipt='MARKET_OPEN_CONFIRMED'
                elif order=='LIMIT' and a.get('phase')=='PENDING_LIMIT' and a.get('placed_ts')==self.now:receipt='LIMIT_PLACED_CONFIRMED'
            g['native_selected_receipt'][receipt]+=1

    @_guard
    def report(self):
        result={}
        for order,g in self.groups.items():
            result[order]=dict(raw_observations=g['raw'],raw_known_unique_events=len(g['raw_events']),
                raw_unknown_event_observations=g['raw_unknown_event'],raw_outcomes=dict(g['raw_results']),
                dna_variant_observations=dict(g['dna']),dna_market_absence_reasons=dict(g['dna_market_absence']),
                target_observations=g['targets'],target_known_unique_events=len(g['target_events']),
                target_unknown_event_observations=g['target_unknown_event'],
                target_known_unique_variants=len(g['target_variants']),
                target_unknown_variant_observations=g['target_unknown_variant'],
                target_from_raw_order=dict(g['target_from_raw_order']),
                funded_preview=dict(g['funded_preview']),stages=dict(g['stages']),outcomes=dict(g['outcomes']),
                final_rejection_reasons=dict(g['final_rejection_reasons']),
                native_selected_receipts=dict(g['native_selected_receipt']))
        return dict(version=CYCLE_VERSION,asof_ts=self.now,
            status='INCOMPLETE' if self.errors or self.overflow or self.unmapped_raw_result else 'OBSERVED',
            observer_errors=self.errors,identity_overflow=self.overflow,unmapped_raw_results=self.unmapped_raw_result,
            excluded_research_raw_observations=self.excluded_research_raw,
            by_raw_and_target_order=result,scope='PRIMARY_PAPER_ONLY',
            selected_is_not_inferred_fill=True,financial_results_source='EXISTING_PRIMARY_LEDGER')
