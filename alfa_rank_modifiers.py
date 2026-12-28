"""Protected clean native PAPER rank-only observations. No network or gate authority."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import math
import os

FLAGS = ('ALFA_SWEEP_RECLAIM_SCORE_ENABLED', 'ALFA_VOLUME_DELTA_ENABLED',
         'ALFA_CONTEXT_ADAPTIVE_ENABLED')
MODES = ('ALFA_SWEEP_RECLAIM_SCORE_MODE', 'ALFA_VOLUME_DELTA_MODE',
         'ALFA_CONTEXT_ADAPTIVE_MODE')
VERSION = 'ALFA_CLEAN_RANK_FEATURES_V1'
RECEIPT = 'alfa_rank_features'
FIELDS = ('sweep_score','delta_ratio','pd_pos','atr_pct')
_SCOPE = ContextVar('alfa_native_rank_observation', default=None)


def flags():
    from alfa_clean_profile import enabled, draining
    from alfa_target10_shadow import current_policy
    if not enabled() or draining() or current_policy() is not None:
        return (False,False,False)
    return tuple(os.getenv(flag)=='true' and os.getenv(mode,'RANK_ONLY')=='RANK_ONLY'
                 for flag,mode in zip(FLAGS,MODES))


def number(value,lo=-math.inf,hi=math.inf):
    return (float(value) if type(value) in (int,float) and math.isfinite(value)
            and lo<=value<=hi else None)


def _source(value):
    return value if isinstance(value,str) and 0<len(value)<=80 else 'UNKNOWN'


def observe(c,series,flow,now,active):
    """Rank-time causal features only; never reuse a later JIT tape."""
    s,d,h={},{},{}
    try:
        if active[0]:
            from alfa_sweep_reclaim_score import sweep_features
            s=sweep_features(c,series,now)
    except Exception: s={}
    try:
        if active[1]:
            from alfa_volume_delta import delta_features
            d=delta_features(c,series,flow,now)
    except Exception: d={}
    try:
        if active[2]:
            from alfa_context_adaptive import context_features
            h=context_features(c,series,now)
    except Exception: h={}
    if not isinstance(s,dict):s={}
    if not isinstance(d,dict):d={}
    if not isinstance(h,dict):h={}
    return {'version':VERSION,'asof_ms':now,
            'sweep_score':number(s.get('sweep_score'),0,1),
            'sweep_source':_source(s.get('sweep_source')) if active[0] and s.get('sweep_source')!='UNAVAILABLE' else 'UNKNOWN' if active[0] else 'DISABLED',
            'sweep_known_ms':s.get('sweep_known_ms') if type(s.get('sweep_known_ms')) is int and 0<s['sweep_known_ms']<=now else None,
            'delta_ratio':number(d.get('delta_ratio')),
            'delta_score':number(d.get('delta_score'),0,1),
            'delta_source':_source(d.get('delta_source')) if active[1] else 'DISABLED',
            'delta_unit':_source(d.get('delta_unit')) if active[1] else 'DISABLED',
            'delta_reason':_source(d.get('delta_reason')) if active[1] and d.get('delta_reason') is not None else None,
            'delta_ts':d.get('delta_ts') if type(d.get('delta_ts')) is int and 0<d['delta_ts']<=now else None,
            'pd_pos':number(h.get('pd_pos'),0,100),
            'atr_pct':number(h.get('atr_pct'),0,100),
            'context_score':number(h.get('context_score'),.95,1.05),
            'context_source':_source(h.get('context_source')) if active[2] else 'DISABLED',
            'context_h1_close_ms':h.get('context_h1_close_ms') if type(h.get('context_h1_close_ms')) is int and 0<h['context_h1_close_ms']<=now else None,
            'pd_status':_source(h.get('pd_status')) if active[2] else 'DISABLED',
            'atr_status':_source(h.get('atr_status')) if active[2] else 'DISABLED',
            'atr_buffer_multiplier':number(h.get('atr_buffer_multiplier'),.8,1.2),
            'atr_buffer_status':'PROPOSAL_ONLY_NO_NATIVE_MUTATION' if active[2] else 'DISABLED'}


def unknown_observation(now,active):
    # Explicit unknown observation, no fabricated zero signal or price.
    out={'version':VERSION,'asof_ms':now,**{key:None for key in (*FIELDS,'delta_score','context_score','delta_ts','delta_unit','sweep_known_ms','context_h1_close_ms','atr_buffer_multiplier')}}
    for key,flag in zip(('sweep_source','delta_source','context_source'),active):
        out[key]='UNKNOWN' if flag else 'DISABLED'
    out.update(rank_competition_eligible=False,rank_bonus_points=0.,observation_status='OBSERVER_ERROR')
    return out


def bonus(obs):
    """Bounded ±0.75 preference points; missing is exactly neutral."""
    s=obs.get('sweep_score');d=obs.get('delta_score');h=obs.get('context_score')
    return .6*(s-.5 if s is not None else 0.)+.6*(d-.5 if d is not None else 0.)+3*(h-1. if h is not None else 0.)


def order(queue,eligible_indices,free_slots,observed,base_points):
    """Only reorder actual competing indices; preserve all objects and ties."""
    if type(free_slots) is not int or free_slots<=0:return list(queue)
    indices=list(eligible_indices)
    if len(indices)<2:return list(queue)
    by_symbol={}
    for i in indices:by_symbol.setdefault(queue[i].get('symbol'),[]).append(i)
    groups=[indices] if len(by_symbol)>free_slots else [g for g in by_symbol.values() if len(g)>1]
    out=list(queue)
    for group in groups:
        if len(group)<2:continue
        ordered=sorted(group,key=lambda i:-(base_points[i]+bonus(observed[id(queue[i])])))
        for position,i in zip(group,ordered):out[position]=queue[i]
    return out


@contextmanager
def admission(candidate,series,flow,now,active,observation):
    """In-memory exact native candidate identity, never a persisted capability."""
    holder={}
    token=_SCOPE.set((candidate,series,flow,now,active,observation,holder))
    try:yield holder
    finally:_SCOPE.reset(token)


def note_created(active,candidate,jit_result,decision_ms,cycle):
    """Record an in-memory pointer only, with no computation before native commit."""
    scope=_SCOPE.get()
    if scope and scope[0] is candidate and active.get('clean_profile')=='ALFA_CLEAN_PROFILE_V1':
        scope[-1]['creation']=(active,candidate,jit_result,decision_ms,cycle)


def _atr_identity(scope, active, candidate, result, cycle, pair):
    if pair is None:return scope[0] is candidate
    try:
        from alfa_primary_depth_gate import variant_id
        return (pair.base is scope[0] and pair.adjusted is candidate and pair.cycle is cycle
                and getattr(cycle,'_atr_pairs',{}).get(id(pair.base)) is pair
                and result.ready and result.variant==variant_id(candidate)==variant_id(active)
                and (active.get('primary_depth_admission') or {}).get('variant_sha256')==result.variant
                and result.row.get('status')=='PASS' and any(row is result.row for row in cycle._rows))
    except Exception:return False


def note_atr_created(active,pair,jit_result,decision_ms,cycle):
    # The baseline's rank-time observation remains immutable, but actual
    # admission telemetry belongs to the verified selected child only.
    scope=_SCOPE.get()
    # Pointer-only at this boundary, just like note_created. All candidate
    # hash comparisons happen in stamp after the actual native slot commit.
    if (scope and scope[0] is pair.base and pair.cycle is cycle
            and active.get('clean_profile')=='ALFA_CLEAN_PROFILE_V1'):
        scope[-1]['creation']=(active,pair.adjusted,jit_result,decision_ms,cycle,pair)


def finalize(active,holder):
    """Passively attach only to the actual committed native slot, after JIT."""
    if not isinstance(holder,dict) or not isinstance(active,dict):return
    creation=holder.get('creation')
    if creation and creation[0] is active:stamp(*creation)


def stamp(active,candidate,jit_result,decision_ms,cycle=None,atr_pair=None):
    """The allocator calls after all native creation checks and commit."""
    scope=_SCOPE.get()
    try:
        if not scope or not _atr_identity(scope,active,candidate,jit_result,cycle,atr_pair) or not any(flags()) or active.get('phase') not in ('OPEN','PENDING_LIMIT'):
            return
        _,series,flow,nominal,switches,rank,_=scope
        if not any(switches) or not isinstance(rank,dict) or decision_ms<nominal:return
        # The exact final checked JIT snapshot is already in memory. No extra
        # request or retrospective ranking update; otherwise retain rank source.
        final=deepcopy(rank)
        if jit_result is not None and jit_result.ready:
            final=observe(candidate,series,{**jit_result.snapshot,'symbol':candidate['symbol']},decision_ms,switches)
            if switches[1] and final.get('delta_source')=='DEALS_PRICE_X_CONTRACTS' and type(jit_result.trade_capture) is tuple and cycle is not None:
                # Capture already retains the raw public response for PR150;
                # validate against the native final bound tape, never request.
                from atlas_requote import Capture
                from alfa_jit_depth_refresh import DEALS_URL
                from alfa_volume_delta import aggregate_contract_volume
                wire=cycle.fetcher
                if type(wire) is Capture:
                    raw=wire.raw.get(DEALS_URL+candidate['symbol']+'?limit=100')
                    if isinstance(raw,tuple) and len(raw)==2:
                        aggregate=aggregate_contract_volume(raw[1],{**jit_result.snapshot,'symbol':candidate['symbol']},decision_ms)
                        if isinstance(aggregate,dict) and aggregate.get('volume_source')=='DEALS_CONTRACT_VOLUME':
                            delta=number(aggregate.get('contract_volume_delta_ratio'),-1,1)
                            if delta is not None:
                                final.update(delta_source='DEALS_CONTRACT_VOLUME',
                                    delta_unit='BUY_SELL_CONTRACT_RATIO',delta_reason=None,delta_ratio=number(aggregate.get('buy_sell_volume_ratio'),0),
                                    delta_score=.5*(1+candidate['side']*delta),
                                    contract_volume_delta_ratio=delta,volume_side=aggregate.get('volume_side'),
                                    delta_trade_count=aggregate.get('trade_count'),delta_ts=aggregate.get('trade_ts'),
                                    delta_received_ts=aggregate.get('trade_received_ts'),
                                    delta_trade_window_ms=aggregate.get('trade_window_ms'))
        if atr_pair is not None:final['atr_buffer_status']='APPLIED_NATIVE'
        receipt={'version':VERSION,'rank_asof_ms':nominal,'admission_ms':decision_ms,
                 'flags':dict(zip(FLAGS,switches)),'rank_observation':deepcopy(rank),
                 'admission_observation':final}
        if atr_pair is not None:
            receipt['atr_buffer']={'baseline_variant_sha256':atr_pair.base_variant,
                'selected_variant_sha256':jit_result.variant,
                'baseline_stop':atr_pair.base.get('stop'),'selected_stop':candidate.get('stop'),
                'factor':atr_pair.factor,'atr_pct':atr_pair.atr_pct}
        active[RECEIPT]=receipt
        active.update({k:final[k] for k in FIELDS})
    except Exception:
        # Passive observation cannot fail an otherwise valid entry. Preserve
        # explicit NULLs if an unexpected observer failed on the actual trade.
        if scope and _atr_identity(scope,active,candidate,jit_result,cycle,atr_pair) and active.get('clean_profile')=='ALFA_CLEAN_PROFILE_V1':
            try:
                _,_,_,nominal,switches,rank,_=scope
                fallback=unknown_observation(decision_ms,switches)
                active[RECEIPT]={'version':VERSION,'rank_asof_ms':nominal,'admission_ms':decision_ms,
                    'flags':dict(zip(FLAGS,switches)),
                    'rank_observation':deepcopy(rank) if isinstance(rank,dict) else unknown_observation(nominal,switches),
                    'admission_observation':fallback}
                active.update({k:None for k in FIELDS})
            except Exception:return


def copy_receipt(active):
    """Copy only already frozen native admission observations to close/cancel."""
    r=active.get(RECEIPT)
    if isinstance(r,dict) and r.get('version')==VERSION and active.get('clean_profile')=='ALFA_CLEAN_PROFILE_V1':
        return {RECEIPT:deepcopy(r),**{k:active.get(k) for k in FIELDS}}
    return {}
