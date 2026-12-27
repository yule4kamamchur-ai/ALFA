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
# Optional backwards-compatible joint evidence. Never publish arbitrary
# reason strings or candidate identifiers in this added field.
PREVIEW_JOINT_VERSION = 'ALFA_FUNDED_PREVIEW_STAGE_OUTCOME_V1'
PREVIEW_JOINT_REASONS = frozenset((
    'ADMITTED',
    'NOT_SELECTED',
    'ADMISSION_UNAVAILABLE',
    'SIGNAL_GATE_FILTER',
    'BTC_PRESSURE_FILTER',
    'ALFA_ALT_TREND_CONTEXT_UNAVAILABLE',
    'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN',
    'V171_PROBATION_NEEDS_EXPANSION',
    'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE',
    'V171_NONPREF_MARKET_NEEDS_PROOF',
    'V1711_IGNITION_NEEDS_LOCAL_STRUCTURE',
    'V176_BTC_BULLISH_SHORT_GUARD',
    'V168_SYMBOL_BUSY',
    'V1711_FLAT_WITHOUT_BREAK',
    'V176_BTC_BULLISH_SHORT_LEADER',
    'V171_MEMORY_RETEST_NEEDS_TREND',
    'ALFA_ALT_TREND_COUNTER_UNCONFIRMED',
    'ALFA_PRIMARY_GROSS_RR_LT_2_00',
    'ALFA_WEAK_ROUTE_PAPER_V1',
    'V1711_LOCAL_OPPOSING',
    'ALFA_PRIMARY_DEPTH_STALE_2000',
    'ALFA_PRIMARY_DEPTH_UNKNOWN_2000',
    'CAT_A_EXHAUSTED_IMPULSE',
    'CAT_A_HTF_NEUTRAL_BOTH_ZERO',
    'CAT_A_BREAK_ONLY_IN_TRANSITION',
    'ALFA_PRIMARY_NET_TP_LT_10',
    'ALFA_PRIMARY_NET_RR_GT_5_00',
    'ALFA_PRIMARY_NET_RR_UNKNOWN',
    'ALFA_PRIMARY_GROSS_RR_UNKNOWN',
    'ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN',
    'ALFA_PRIMARY_DYNAMIC_LIMIT_NET_TP_UNVERIFIED',
    'NATIVE_ADMISSION_NOT_OBSERVED',
    'NATIVE_REPLACEMENT_PORTFOLIO_CAP',
    'V171_NO_DISPLACED_STRUCTURE',
    'V171_MKT_NO_H1_ANCHOR_IN_BAND',
    'V168_ROUTE_REVALIDATION',
    'V171_NET_TP_LT_8',
    'V171_FULL_RISK_UNAVAILABLE',
    'V171_MKT_STRUCTURE_STALE',
    'ALFA_PRIMARY_TARGET_IDENTITY_CHANGED',
    'ALFA_PRIMARY_NET_TP_UNKNOWN',
    'ALFA_PRIMARY_FUNDED_COLLATERAL_UNKNOWN',
    'ALFA_PRIMARY_FUNDED_COLLATERAL_UNAVAILABLE',
    'V168_ACTIVE_RISK_BUSY',
    'V168_INVALID_GEOMETRY',
    'V168_INVALID_STOP_SPEC',
    'V168_STOP_TOO_TIGHT',
    'V168_TARGET_R_RANGE',
    'V168_INVALID_COST',
    'V168_CONTRACT_LEVERAGE',
    'ALFA_PRIMARY_EXPERIMENTAL_MARGIN_CONFLICT',
    'V168_MARGIN',
    'V168_NET_TP_LT_7',
    'V168_NEGATIVE_EVIDENCE',
    'V168_FORECAST_UNCERTAIN',
    'CAT_A_LOW_NET_RR',
    'CAT_A_CONFIGURATION_HOLD',
    'CAT_A_DUPLICATE_SIGNAL',
    'CAT_A_BLOCKED',
))
PREVIEW_JOINT_STAGES = ('PRE_FINAL_NOT_ELIGIBLE','ADMISSION_UNAVAILABLE','SIGNAL_GATE_FILTER',
    'BTC_PRESSURE_FILTER','POST_PRESSURE_FILTER','FINAL_REJECTED','FINAL_NOT_SELECTED','NATIVE_SELECTED')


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


def _native_creation_time(c,a,nominal):
    """Confirm a later native creation only from its exact typed final proof."""
    cr=c.get('primary_depth_admission')
    ar=a.get('primary_depth_admission')
    jit=any(isinstance(r,dict) and r.get('source_kind')=='REST_SYSTEM_JIT' for r in (cr,ar))
    if not jit:return nominal
    try:
        from alfa_jit_depth_refresh import VERSION,SOURCE
        from alfa_primary_depth_gate import variant_id,MAX_AGE_MS
        if (type(cr) is not dict or cr!=ar or cr.get('version')!=VERSION or cr.get('source_kind')!=SOURCE
                or cr.get('status')!='PASS' or cr.get('reason') is not None
                or cr.get('variant_sha256')!=variant_id(c) or cr.get('variant_sha256')!=variant_id(a)
                or cr.get('variant_sha256') is None or cr.get('nominal_ms')!=nominal):
            return None
        source,received,decision,checked,age=(cr.get(k) for k in ('source_ts','receive_ts','jit_decision_ms','checked_ms','age_ms'))
        digest=cr.get('snapshot_sha256')
        from alfa_depth_fallback import persisted_limit
        cap=persisted_limit(c,cr)
        if (not all(type(v) is int for v in (source,received,nominal,decision,checked,age))
                or not 0<source<=received<=decision<=checked or not nominal<=received
                or not nominal<decision or decision//60000!=nominal//60000 or checked//60000!=decision//60000
                or age!=checked-source or not 0<=age<=cap
                or type(digest) is not str or len(digest)!=64 or any(ch not in '0123456789abcdef' for ch in digest)
                or a.get('placed_ts')!=decision or a.get('processed_until_ts')!=decision
                or a.get('sizing',{}).get('primary_leverage_witness',{}).get('verified_ts')!=decision):
            return None
        if c.get('primary_target_origin')=='ALTERNATIVE_BASE':
            import alfa_primary_alt_horizon as alt
            staged=a.get('sizing',{}).get('primary_leverage_witness',{}).get('candidate',{})
            if (cr.get('alt_t0_sha256')!=c.get(alt.DIGEST) or cr.get('alt_t1_sha256')!=a.get(alt.DIGEST)
                or not alt.retained_jit_verified(a,staged,decision)
                or alt.jit_receipt_pair(c,staged,nominal,decision)!={'alt_t0_sha256':cr.get('alt_t0_sha256'),'alt_t1_sha256':cr.get('alt_t1_sha256')}):
                return None
        elif 'alt_t0_sha256' in cr or 'alt_t1_sha256' in cr:return None
        return decision
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):
        return None


class MarketCycle:
    def __init__(self, now):
        self.now=now
        self.errors=0
        self.overflow=0
        self.raw_rows={}
        self.break_retest_raw=set()
        self.break_retest=dict(raw=0,targets=0,raw_outcomes=Counter(),dna_market_absence=Counter(),
            funded_preview=Counter(),outcomes=Counter(),stages=Counter(),native_selected_receipts=Counter())
        self.excluded_research_raw=0
        self.unmapped_raw_result=0
        self.groups={kind:dict(raw=0,raw_unknown_event=0,raw_results=Counter(),raw_events=set(),
            dna=Counter(),dna_market_absence=Counter(),targets=0,target_unknown_event=0,target_unknown_variant=0,
            target_events=set(),target_variants=set(),target_from_raw_order=Counter(),funded_preview=Counter(),stages=Counter(),
            outcomes=Counter(),final_rejection_reasons=Counter(),native_selected_receipt=Counter(),
            preview_pass_joint={stage:Counter() for stage in PREVIEW_JOINT_STAGES}) for kind in ORDERS}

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
            if order=='MARKET' and c.get('v168_market_break_retest') is not None:
                from mexc_early_v1687 import is_break_retest_candidate
                if is_break_retest_candidate(c):
                    self.break_retest_raw.add(idx);self.break_retest['raw']+=1
        else:self.overflow+=1

    @_guard
    def raw_result(self, idx, reason):
        # Excluded research rows deliberately have no mapping.
        order=self.raw_rows.get(idx)
        if order is not None:
            _count(self.groups[order]['raw_results'],reason)
            if idx in self.break_retest_raw:_count(self.break_retest['raw_outcomes'],reason)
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
        if order=='MARKET' and not had_market:
            _count(g['dna_market_absence'],reason)
            if idx in self.break_retest_raw:_count(self.break_retest['dna_market_absence'],reason)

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
        is_retest=raw_id in self.break_retest_raw
        if is_retest:
            self.break_retest['targets']+=1
            self.break_retest['funded_preview'][money]+=1
            self.break_retest['stages'][stage]+=1
            _count(self.break_retest['outcomes'],reason)
        if money=='FUNDED_PREVIEW_PASS':
            label=reason if type(reason) is str and reason in PREVIEW_JOINT_REASONS else 'UNKNOWN_REASON'
            g['preview_pass_joint'][stage][label]+=1
        if stage=='NATIVE_SELECTED':
            # Selection is distinct from actual OPEN/PENDING. Confirm only
            # an exact native active receipt whose identity and time match.
            known_variant=_variant(c,event)
            records=[a for a in active if isinstance(a,dict) and known_variant is not None
                     and _variant(a,_event(a.get('symbol'),a.get('side'),a.get('signal_event_key')))==known_variant]
            receipt='UNKNOWN'
            if len(records)==1:
                a=records[0]
                created=_native_creation_time(c,a,self.now)
                if order=='MARKET' and a.get('phase')=='OPEN' and type(a.get('opened_ts')) is int and a.get('opened_ts')==created:receipt='MARKET_OPEN_CONFIRMED'
                elif order=='LIMIT' and a.get('phase')=='PENDING_LIMIT' and type(a.get('placed_ts')) is int and a.get('placed_ts')==created:receipt='LIMIT_PLACED_CONFIRMED'
            g['native_selected_receipt'][receipt]+=1
            if is_retest:self.break_retest['native_selected_receipts'][receipt]+=1

    def _preview_joint_report(self,g):
        by_stage={stage:dict(counts) for stage,counts in g['preview_pass_joint'].items() if counts}
        n=sum(sum(counts.values()) for counts in by_stage.values())
        expected=g['funded_preview'].get('FUNDED_PREVIEW_PASS',0)
        unknown=sum(counts.get('UNKNOWN_REASON',0) for counts in by_stage.values())
        status=('INCOMPLETE' if self.errors or self.overflow or self.unmapped_raw_result or n!=expected else
            'UNKNOWN_REASON_PRESENT' if unknown else 'OBSERVED')
        return dict(version=PREVIEW_JOINT_VERSION,status=status,observations=n,
            expected_funded_preview_pass=expected,unknown_reason_observations=unknown,
            by_stage_and_reason=by_stage)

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
                native_selected_receipts=dict(g['native_selected_receipt']),funded_preview_pass_joint=self._preview_joint_report(g))
        return dict(version=CYCLE_VERSION,asof_ts=self.now,
            status='INCOMPLETE' if self.errors or self.overflow or self.unmapped_raw_result else 'OBSERVED',
            observer_errors=self.errors,identity_overflow=self.overflow,unmapped_raw_results=self.unmapped_raw_result,
            excluded_research_raw_observations=self.excluded_research_raw,
            by_raw_and_target_order=result,scope='PRIMARY_PAPER_ONLY',
            native_market_break_retest={k:(dict(v) if isinstance(v,Counter) else v) for k,v in self.break_retest.items()},
            selected_is_not_inferred_fill=True,financial_results_source='EXISTING_PRIMARY_LEDGER')
