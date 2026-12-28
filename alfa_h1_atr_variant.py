"""OFF-only dual-geometry builder; no order, capital or market-data actions.

An alternate is issued from an exact in-cycle native DNA source, never from
a final candidate alone. The caller must retain the prepared detector and
pre-target DNA entry variant, and must run all later native guards (including
fresh shared market observation, sizing, economics and portfolio admission).
"""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal
from math import isfinite

import alfa_clean_profile as clean
import alfa_primary_alt_horizon as horizon
import mexc_asset_dna_v171 as dna
import mexc_potential_v1684 as potential
import mexc_signal_gate_v176 as gate
from mexc_direction import contiguous, scale
from mexc_geometry import directional_round

H1=3600000
READY='ATR_VARIANT_READY'
SOURCE_KEYS=('symbol','signal_event_key','signal_id','side','entry','stop','risk',
    'order_type','v167_route','setup','family','signal_known_ts','trigger_ts',
    'trigger_tf','structural_stop','structural_anchor','v171_entry','v1686_zone',
    'tick','bid','ask','quote_ts','quote_valid','v178_context')
TARGET_KEYS=('tp','target_kind','v1686_target_zone')
ALLOWED_ORIGINS=('NATIVE_DETECTOR','NATIVE_BASE','ALTERNATIVE_BASE')

def _num(v):return type(v) in (int,float) and isfinite(v)
def _same(a,b,keys):return all(a.get(k)==b.get(k) for k in keys)

def _fail(reason):return None,reason

def build_alternate(baseline,series,smc_zones,now,factor,*,original_entry_variant=None,original_detector_candidate=None):
    """Rebuild one alternate with the same H1 pivot and causal target.

    The baseline and both native source snapshots are unmodified. A factor of
    1 or a factor that rounds to the same stop is a no-op; absent/unverified
    source or any changed target or protective limit returns HOLD. Issuing an
    ALTERNATIVE_BASE uses the existing live proof registry for the new stop,
    not a copied proof or digest. This function cannot admit a candidate.
    """
    try:
        # Lazy host import permits integration without an engine import cycle.
        import mexc_profit_v168 as engine
        proof_keys=(engine.PRIMARY_TARGET_ORIGIN,engine.PRIMARY_TARGET_FROZEN,
                    horizon.PROOF,horizon.DIGEST,horizon.SOURCE,horizon.JIT_ORIGIN)
        if not _num(factor) or factor not in (.8,1.,1.2):return _fail('ATR_FACTOR_UNKNOWN')
        if factor==1:return _fail('ATR_FACTOR_NEUTRAL')
        if not all(isinstance(c,dict) for c in (baseline,original_entry_variant,original_detector_candidate)):
            return _fail('ATR_NATIVE_INPUT_MISSING')
        b=baseline;src=original_entry_variant;raw=original_detector_candidate
        if (not engine._primary_budget_enabled() or not clean.structural_scope(b)
                or not clean.structural_scope(raw) or b.get('_clean_v2_primary_target') is not True):
            return _fail('ATR_SCOPE_UNKNOWN')
        if type(now) is not int or now<=0 or any(k in src for k in proof_keys):
            return _fail('ATR_NATIVE_INPUT_INVALID')
        if b.get(engine.PRIMARY_TARGET_ORIGIN) not in ALLOWED_ORIGINS or engine._primary_target_origin_reason(b,required=True):
            return _fail('ATR_BASE_TARGET_UNVERIFIED')
        if b.get('order_type')=='LIMIT' and (b.get('alpha_limit_strict') is not True or b.get('limit_ttl_min')!=15):
            return _fail('ATR_BASE_LIMIT_POLICY')
        if clean.final_reason(b) or engine._active_gross_reason(b):
            return _fail('ATR_BASE_GEOMETRY_INVALID')
        if not _same(b,src,SOURCE_KEYS):
            return _fail('ATR_SOURCE_IDENTITY_CHANGED')
        if not _same(raw,src,('symbol','signal_event_key','side','setup','family','v167_route',
                              'signal_known_ts','structural_stop','tick','bid','ask','quote_ts','quote_valid')):
            return _fail('ATR_ORIGINAL_DETECTOR_CHANGED')
        # Re-run native pre-target generation on the exact frozen causal
        # inputs. In particular, MARKET's original detector stop is not
        # recoverable from the final candidate and must be retained separately.
        if src.get('order_type')=='MARKET':
            native,_=dna.market_variant_reason(raw,series,now,clean_primary=True)
            candidates=[native] if native is not None else []
        elif src.get('order_type')=='LIMIT':
            candidates,_=dna.displaced(raw,series,smc_zones,now,clean_primary=True)
        else:return _fail('ATR_ROUTE_UNKNOWN')
        if sum(x==src for x in candidates)!=1:return _fail('ATR_NATIVE_SOURCE_NOT_REPRODUCED')
        ent=src.get('v171_entry')
        if not isinstance(ent,dict):return _fail('ATR_H1_ANCHOR_UNKNOWN')
        anchor=ent.get('h1_anchor');anchor_known=ent.get('h1_known')
        e=src.get('entry');old=src.get('stop');s=src.get('side');tick=src.get('tick')
        original=raw.get('structural_stop');detector_stop=raw.get('stop')
        bid,ask=src.get('bid'),src.get('ask')
        if (type(s) is not int or s not in (-1,1)
                or not all(_num(v) and v>0 for v in (anchor,e,old,tick,original,detector_stop,bid,ask))
                or bid>ask or src.get('structural_anchor')!=anchor or type(anchor_known) is not int
                or not 0<anchor_known<=now):
            return _fail('ATR_H1_ANCHOR_UNKNOWN')
        hour=potential.complete(series[3],H1,now)
        if not contiguous(hour,H1,15) or not 0<=now-hour[-1].ts-H1<H1:
            return _fail('ATR_H1_CONTEXT_UNKNOWN')
        if (anchor,anchor_known) not in dna._pivots(hour[-96:],s,H1):
            return _fail('ATR_H1_ANCHOR_UNVERIFIED')
        atr=scale(hour)
        if not _num(atr) or atr<=0:return _fail('ATR_H1_CONTEXT_UNKNOWN')
        floor=max(2*tick,.1*atr)
        if old!=directional_round(anchor-s*floor,tick,-s):
            return _fail('ATR_BASE_BUFFER_CHANGED')
        stop=directional_round(anchor-s*max(2*tick,.1*atr*factor),tick,-s)
        if stop==old:return _fail('ATR_ROUNDED_NEUTRAL')
        risk=s*(e-stop)
        if (not _num(stop) or stop<=0 or risk<=0 or s*(original-stop)+tick*1e-6<floor
                or s*((bid if s==1 else ask)-stop)<=0 or ask-bid>.20*risk):
            return _fail('ATR_ORIGINAL_INVALIDATION')
        if src['order_type']=='MARKET' and s*(detector_stop-stop)<-tick*1e-6:
            return _fail('ATR_ORIGINAL_MARKET_STOP')
        # Same origin-zone distal invalidation and passive tick remain in
        # force. No entry or zone substitution from a newly attractive stop.
        zone=src.get('v1686_zone')
        if src['order_type']=='LIMIT':
            if s*((bid if s==1 else ask)-e)<tick-1e-9:
                return _fail('ATR_PASSIVE_TICK')
            if zone is not None:
                if not isinstance(zone,dict) or zone.get('side')!=s:
                    return _fail('ATR_ORIGIN_ZONE_UNKNOWN')
                distal=zone.get('low' if s==1 else 'high')
                if not _num(distal) or s*(distal-stop)<tick*.5:
                    return _fail('ATR_ORIGINAL_INVALIDATION')
        # Exact decimal stop band, not a float tolerance or adjusted SL.
        pct=s*(Decimal(str(e))-Decimal(str(stop)))/Decimal(str(e))
        if not clean.H1_STOP_MIN<=pct<=clean.H1_STOP_MAX:return _fail('ATR_STOP_RANGE')
        # Reproduce the baseline's closest target independently. Keep original
        # target-kind provenance; starting from the finalized target would
        # falsely turn a verified ALT into NATIVE_DETECTOR.
        old_targets=potential.levels(src,series,now,smc_zones,capture_alt=horizon.active(),clean_primary=True)
        if len(old_targets)!=1 or not _same(old_targets[0],b,TARGET_KEYS):
            return _fail('ATR_BASE_NEAREST_TARGET_CHANGED')
        trial=deepcopy(src)
        for k in ('sizing','v167_expected','rank_score','alpha_execution_reason','primary_liquidation_proof',
                  'primary_funded_proof','_v178_pair_sizing','_clean_v2_primary_target')+proof_keys:
            trial.pop(k,None)
        trial.update(stop=stop,risk=risk)
        if trial.get('target_kind')=='SMC_PLACEHOLDER':
            # Technical placeholder only; native search must replace it.
            trial['tp']=e+s*risk
        new_targets=potential.levels(trial,series,now,smc_zones,capture_alt=horizon.active(),clean_primary=True)
        if (len(new_targets)!=1 or not _same(new_targets[0],b,TARGET_KEYS)
                or new_targets[0].get(horizon.SOURCE)!=old_targets[0].get(horizon.SOURCE)):
            return _fail('ATR_NEAREST_SOURCE_CHANGED')
        # Native issuance creates the appropriate fresh, candidate-specific
        # proof and target freeze. The builder does not copy a baseline digest.
        issued=engine.potential_targets(trial,series,now,smc_zones,clean_primary=True)
        if len(issued)!=1:return _fail('ATR_TARGET_NOT_ISSUED')
        candidate=gate.apply_ttl(dna.tag(issued[0]))
        if (not _same(candidate,b,TARGET_KEYS+('v167_route','symbol','side','entry','signal_id','signal_event_key',
                    'signal_known_ts','order_type','v171_entry','v168_tp_band','model_schema','limit_ttl_min'))
                or candidate.get(engine.PRIMARY_TARGET_ORIGIN)!=b.get(engine.PRIMARY_TARGET_ORIGIN)
                or engine._primary_target_origin_reason(candidate,required=True)):
            return _fail('ATR_TARGET_PROOF_CHANGED')
        if candidate.get(engine.PRIMARY_TARGET_ORIGIN)=='ALTERNATIVE_BASE':
            if (not horizon.live_verified(candidate) or candidate.get(horizon.DIGEST)==b.get(horizon.DIGEST)
                    or candidate[horizon.PROOF]['source']!=b[horizon.PROOF]['source']):
                return _fail('ATR_ALT_PROOF_UNKNOWN')
        if clean.final_reason(candidate) or engine._active_gross_reason(candidate):
            return _fail('ATR_GROSS_OR_COST_GATE')
        if candidate.get('primary_target_frozen')==b.get('primary_target_frozen'):
            return _fail('ATR_TARGET_NOT_REISSUED')
        return candidate,READY
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError,AttributeError,IndexError):
        return _fail('ATR_SOURCE_UNKNOWN')
