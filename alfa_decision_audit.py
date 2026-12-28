"""Passive PAPER decision coverage. Public summary contains counts and bounded primary BASE context observations.

Private research trace is opt-in, in-process, and never sent to runtime files,
GitHub, logs or the dashboard. No market requests or trading inputs are changed.
"""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
import math
import alfa_candidate_receipts_v2 as candidate_v2
import alfa_target_origin_diagnostics as origin_diag
import alfa_primary_alt_horizon as horizon_diag
import alfa_market_diagnostics as market_diag
import alfa_base_context_diag as base_diag
import alfa_native_dna_ab_receipts as native_ab

_PRIVATE = ContextVar('alfa_private_decision_trace', default=None)
VERSION = 'ALFA_DECISION_COVERAGE_1'

@contextmanager
def capture_private():
    """For a trusted local research caller only; persistence is its responsibility."""
    trace = []
    token = _PRIVATE.set(trace)
    try:
        yield trace
    finally:
        _PRIVATE.reset(token)

def _num(value):
    return type(value) in (int, float) and math.isfinite(value)

def _fields(row, names):
    return {k: row.get(k) if type(row.get(k)) in (str, bool) or _num(row.get(k)) else None for k in names}

def _safe(fn):
    # Observability must not become an additional trading gate.
    def wrapped(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception:
            self.errors += 1
            return None
    return wrapped

class CycleAudit:
    def __init__(self, now, *, origin_diagnostics=False, market_diagnostics=False, base_context_diagnostics=False, native_ab_session=None, native_ab_build=None):
        self.now = now
        self.private = _PRIVATE.get()
        self.counts = Counter({k:0 for k in ('symbols','fresh_quotes','missing_fresh_quotes','trade_count_observed','trade_count_missing','executable_size_unavailable','closed_m1_observed','closed_m1_missing','raw_candidates')})
        self.raw_reasons = Counter()
        self.trade_count_missing_reasons = Counter()
        self.targets = []
        self.target_origins = [] if origin_diagnostics is True else None
        self.target_horizons = [] if origin_diagnostics is True else None
        self.raw = []
        self.market = {}
        self.errors = 0
        self.native_ab_cycle = None
        self.native_ab_requested = native_ab_session is not None
        if self.native_ab_requested:
            try:self.native_ab_cycle=native_ab.NativeABReceipts(now,native_ab_session,native_ab_build)
            except Exception:pass
        self.base_context_cycle = None
        if base_context_diagnostics is True and base_diag.enabled():
            try:self.base_context_cycle=base_diag.BaseContextDiagObserver(now)
            except Exception:pass
        self.market_cycle = None
        self.market_diagnostics_requested = market_diagnostics is True
        if self.market_diagnostics_requested:
            try:self.market_cycle = market_diag.MarketCycle(now)
            except Exception:pass

    def _market(self, method, *args):
        if self.market_cycle is None:return None
        try:return getattr(self.market_cycle,method)(*args)
        except Exception:
            self.market_cycle.errors+=1
            return None

    @_safe
    def symbol(self, sym, base, series, flow):
        self.counts['symbols'] += 1
        q = base.get('quote_ts')
        bid, ask = base.get('bid'), base.get('ask')
        fresh = (base.get('quote_valid') is True and type(q) is int and
                 0 <= self.now-q <= 60000 and _num(bid) and _num(ask) and 0 < bid <= ask)
        self.counts['fresh_quotes' if fresh else 'missing_fresh_quotes'] += 1
        # Current flow collector saves imbalance, not absolute executable size.
        if type(flow.get('trade_count')) is int:
            self.counts['trade_count_observed'] += 1
        else:
            self.counts['trade_count_missing'] += 1
            reason = ('DEALS_REQUEST_OR_PARSE_ERROR' if flow.get('deals_error')
                      else 'NO_FRESH_VALID_TRADE_WINDOW')
            self.trade_count_missing_reasons[reason] += 1
        self.counts['executable_size_unavailable'] += 1
        self.counts['closed_m1_observed' if series[0] else 'closed_m1_missing'] += 1
        if self.private is not None:
            # Bounded closed bars only. Volume comes from the source row,
            # not Bar.volume, whose historical parser defaults missing v to 0.
            recorded_bars={}
            potential=base.get('_potential_series') or {}
            for tf,key,src,bars,cap in zip(('M1','M5','M15','H1','H4'),
                    ('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),
                    ('Min1','Min5','Min15','Min60','Hour4'),series,(120,100,100,100,50)):
                raw=potential.get(src,base.get(key,[])) or []
                by={}
                for row in raw:
                    ts=row.get('t')
                    if type(ts) is int:by[ts*1000 if ts<10**11 else ts]=row
                recorded_bars[tf]=[dict(ts=b.ts,open=b.open,high=b.high,low=b.low,close=b.close,
                    volume=by.get(b.ts,{}).get('v') if _num(by.get(b.ts,{}).get('v')) else None) for b in bars[-cap:]]
            self.market[sym] = dict(closed_bars=recorded_bars,quote=_fields(base, ('quote_ts','price','bid','ask','quote_valid','analysis_fresh','trend_tick_valid','tick')),
                quote_fresh=fresh, spread=ask-bid if fresh else None,
                executable_size=None, flow=_fields(flow, ('depth_ts','depth_received_ts','trade_ts','trade_received_ts','trade_count','depth_qty_imbalance','trade_imbalance')),
                closed_bar_coverage={tf:dict(count=len(bars),first_ts=bars[0].ts if bars else None,last_ts=bars[-1].ts if bars else None)
                    for tf,bars in zip(('M1','M5','M15','H1','H4'),series)})

    def base_context(self,symbol,htf,local,series,btc_macro):
        if self.base_context_cycle is not None:
            self.base_context_cycle.register(symbol,htf,local,series,btc_macro)

    @_safe
    def candidate(self, sym, route, raw, *, primary_route=True):
        self.counts['raw_candidates'] += 1
        idx = self.counts['raw_candidates']
        if self.market_cycle is not None:self._market('raw',idx,sym,route,raw,primary_route)
        if self.private is not None:
            self.raw.append(dict(id=f'{self.now}:{sym}:raw:{idx}',symbol=sym,route=route,
                geometry=_fields(raw, ('signal_id','signal_event_key','side','order_type','entry','stop','tp','status')),
                result='UNRESOLVED'))
        return idx

    @_safe
    def raw_result(self, idx, reason):
        self.raw_reasons[str(reason or 'UNKNOWN')] += 1
        if self.market_cycle is not None:self._market('raw_result',idx,reason)
        if self.private is not None and idx:
            self.raw[idx-1]['result'] = str(reason or 'UNKNOWN')

    def dna_variant(self, idx, entry_variants, market, reason):
        self._market('dna_variant',idx,entry_variants,market,reason)

    @_safe
    def target(self, raw_id, candidate, option):
        # Keep references until final selection. Do not change either object.
        self.targets.append((raw_id,candidate,option))
        horizon_status=None
        if self.target_origins is not None and len(self.target_origins)<origin_diag.MAX_ROWS:
            try:self.target_origins.append(origin_diag.snapshot(candidate))
            except Exception:self.target_origins.append(None)
            try:
                horizon_status=horizon_diag.diagnostic_status(candidate,self.now)
                self.target_horizons.append(horizon_status)
            except Exception:self.target_horizons.append(None)
        if self.base_context_cycle is not None and option.get('research_only') is not True:
            self.base_context_cycle.record(candidate,horizon_status=horizon_status)
        candidate_v2.target(candidate,self.now,raw_id)

    @_safe
    def atr_selected(self,original,actual,pair):
        # One existing ranked opportunity produced one actual native child.
        # Replace only this *audit* target reference after confirmed selection;
        # retain the original rank-time geometry explicitly. No extra target,
        # no invented admission, and no mutation of either native object.
        matches=[i for i,(_,c,_) in enumerate(self.targets) if c is original]
        if len(matches)!=1 or pair.base is not original or pair.adjusted is not actual:
            self.errors+=1;return
        i=matches[0];raw,_,option=self.targets[i]
        from alfa_primary_depth_gate import variant_id
        option['atr_buffer']={'status':'SELECTED_NATIVE_VARIANT','factor':pair.factor,'atr_pct':pair.atr_pct,
            'baseline_variant_sha256':pair.base_variant,'selected_variant_sha256':variant_id(actual),
            'baseline_entry':original.get('entry'),'baseline_stop':original.get('stop'),
            'baseline_rr':original.get('rr'),'baseline_net_tp_usd':(original.get('sizing') or {}).get('v168_net_tp_usd')}
        option.update(rr=actual.get('rr'),entry=actual.get('entry'),stop=actual.get('stop'),
            tp=actual.get('tp'),stop_pct=100*actual['risk']/actual['entry'],
            net_tp_usd=actual['sizing']['v168_net_tp_usd'],
            planned_loss_usd=actual['sizing']['portfolio_reserved_risk_usd'],
            risk_status=actual['sizing'].get('v171_risk_status'))
        self.targets[i]=(raw,actual,option)
        if self.target_origins is not None and i<len(self.target_origins):
            self.target_origins[i]=origin_diag.snapshot(actual)
            self.target_horizons[i]=horizon_diag.diagnostic_status(actual,self.now)
        # Existing base-context row is a rank-time baseline observation, not
        # an actual alternate fill. Label it honestly without adding a row.
        if self.base_context_cycle is not None:
            self.base_context_cycle.outcome(original,'ADMITTED_ATR_VARIANT')

    @_safe
    def finish(self, diag, pool, available, after_gate, after_pressure, selected, *, after_pilot=None, pilot_reasons=None, final_rejections=None, native_active=(), unavailable_reasons=None):
        if after_pilot is None:after_pilot=after_pressure
        pilot_reasons=pilot_reasons or {}
        pools = [set(map(id, x)) for x in (pool,available,after_gate,after_pressure,after_pilot,selected)]
        route_counts, outcomes, detail = Counter(), Counter(), []
        origin_reasons=[]
        unavailable_counts = {}
        for d in diag.values():
            route_counts.update(str(v or 'UNKNOWN') for v in (d.get('entry_routes') or {}).values())
        for i,(raw,c,o) in enumerate(self.targets,1):
            ident = id(c)
            if ident in pools[5]: reason='ADMITTED'
            elif ident in pools[4]: reason=(final_rejections or {}).get(ident,'NOT_SELECTED')
            elif ident in pools[3]: reason=pilot_reasons.get(ident,'ALFA_ALT_TREND_CONTEXT_UNAVAILABLE')
            elif ident in pools[2]: reason='BTC_PRESSURE_FILTER'
            elif ident in pools[1]: reason='SIGNAL_GATE_FILTER'
            elif ident in pools[0]: reason='ADMISSION_UNAVAILABLE'
            else: reason=str(o.get('reason') or 'NOT_ELIGIBLE')
            outcomes[reason] += 1
            if (reason == 'ADMISSION_UNAVAILABLE' and o.get('money_ok') is True
                    and unavailable_reasons and ident in unavailable_reasons):
                order = c.get('order_type')
                if order in ('MARKET', 'LIMIT'):
                    unavailable_counts.setdefault(order, Counter())[unavailable_reasons[ident]] += 1
            if self.native_ab_cycle is not None:self.native_ab_cycle.record(c,o,reason,pools,final_rejections,native_active)
            if self.base_context_cycle is not None:self.base_context_cycle.outcome(c,reason)
            if self.market_cycle is not None:self._market('target',raw,c,o,reason,pools,final_rejections,native_active)
            if self.target_origins is not None and len(origin_reasons)<origin_diag.MAX_ROWS+1:origin_reasons.append(reason)
            if final_rejections is not None:
                # Published option fields are observational only, appended AFTER
                # final selection. Keep legacy preview rank/eligible unchanged.
                o['preview_eligible']=bool(o.get('eligible'))
                o['final_admission_status']=('ADMITTED' if ident in pools[5] else
                    'REJECTED' if ident in pools[4] and ident in final_rejections else
                    'NOT_SELECTED' if ident in pools[4] else 'NOT_EVALUATED')
                o['final_admission_reason']=reason if o['final_admission_status']=='REJECTED' else None
                o['final_eligible']=True if o['final_admission_status']=='ADMITTED' else False if o['final_admission_status']=='REJECTED' else None
            if self.private is not None:
                sym=c.get('symbol')
                detail.append(dict(id=f'{self.now}:{sym}:target:{i}',raw_id=f'{self.now}:{sym}:raw:{raw}' if raw else None,
                    symbol=sym, route=c.get('v167_route'), outcome=reason,
                    geometry=_fields(c,('signal_id','signal_event_key','side','order_type','entry','stop','tp','risk','rr')),
                    sizing=_fields(c.get('sizing') or {},('contracts','contract_size','position_usdt','portfolio_reserved_risk_usd','v168_net_tp_usd','alfa_target10_policy','alfa_target10_min_net_tp_usd')),
                    costs=_fields(c,('fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate'))))
        if self.private is not None:
            self.private.append(dict(version=VERSION,asof_ts=self.now,market=self.market,
                raw_candidates=self.raw,targets=detail,route_results={sym:dict(d.get('entry_routes') or {}) for sym,d in diag.items()}))
            candidate_v2.finish(self.targets,detail,self.private,pools)
        result = dict(version=VERSION,asof_ts=self.now,status='INCOMPLETE' if self.errors else 'OBSERVED',
            **dict(self.counts),route_status_counts=dict(route_counts),raw_dispositions=dict(self.raw_reasons),
            target_count=len(self.targets),target_outcomes=dict(outcomes),pool_count=len(pool),
            **({'alt_origin_audit':(dict(version=origin_diag.VERSION,status='INCOMPLETE',reason='PARENT_AUDIT_INCOMPLETE') if self.errors else
                 dict(version=origin_diag.VERSION,status='INCOMPLETE',reason='HORIZON_DIAGNOSTIC_INCOMPLETE') if not horizon_diag.diagnostic_complete(self.now) else
                 origin_diag.summarize(self.target_origins,origin_reasons,self.now,history_statuses=self.target_horizons))} if self.target_origins is not None else {}),
            admitted_count=len(selected),
            # This immutable scan is persisted before any external delivery/readback.
            # Do not infer success or configuration from capture or environment flags.
            private_persistence='NOT_OBSERVED_BY_SCANNER',
            private_persistence_scope='EXTERNAL_POST_PERSIST_DELIVERY',
            trade_count_missing_reasons=dict(self.trade_count_missing_reasons),
            executable_size_status='NOT_COLLECTED_AS_EXECUTABLE_SIZE',
            observer_errors=self.errors)
        if self.target_origins is not None and result.get('alt_origin_audit',{}).get('status')=='OBSERVED':
            result['alt_origin_audit']['base_source_missing_provenance']=horizon_diag.source_missing_report(
                self.targets,self.target_origins,self.target_horizons,origin_reasons,self.now)
            if horizon_diag.opposing_zone_enabled():
                result['alt_origin_audit']['atlas_source_offers']=horizon_diag.source_offer_report(
                    self.targets,self.target_horizons,origin_reasons,self.now)
        if self.target_origins is not None:
            first_passage=horizon_diag.first_passage_report(self.targets,self.target_origins,self.target_horizons,self.now,
                result.get('alt_origin_audit',{}).get('status')=='OBSERVED')
            if first_passage is not None:result.setdefault('alt_origin_audit',{})['first_passage_diagnostics']=first_passage
        if unavailable_counts:
            result['funded_admission_unavailable'] = {order: dict(counts) for order, counts in unavailable_counts.items()}
        if self.market_diagnostics_requested:
            report=self._market('report')
            if report is None:report={'version':market_diag.CYCLE_VERSION,'status':'INCOMPLETE'}
            if self.errors:report['status']='INCOMPLETE'
            result['market_limit_funnel']=report
        if self.base_context_cycle is not None:
            try:result['base_context_diag']=self.base_context_cycle.report()
            except Exception:result['base_context_diag']={'version':base_diag.VERSION,'status':'INCOMPLETE'}
        if self.native_ab_cycle is not None:
            try:result['native_dna_ab_receipts']=self.native_ab_cycle.report()
            except Exception:result['native_dna_ab_receipts']={'version':native_ab.VERSION,'status':'INCOMPLETE','paired_status':'NOT_EVALUATED'}
        elif self.native_ab_requested:
            result['native_dna_ab_receipts']={'version':native_ab.VERSION,'status':'INCOMPLETE','reason':'OBSERVER_INIT_ERROR','paired_status':'NOT_EVALUATED'}
        return result
