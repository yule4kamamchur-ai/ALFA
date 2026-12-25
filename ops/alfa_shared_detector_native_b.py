"""One optional PR102 detached native B on exact already-sealed A inputs."""
from contextlib import contextmanager
from copy import deepcopy
from time import perf_counter_ns
from unittest.mock import patch

def key(c):
    return (c.get('symbol'),c.get('signal_event_key'),c.get('signal_id'),c.get('side'),
        c.get('order_type'),c.get('entry'),c.get('stop'))

def target_key(c):
    return key(c)+(c.get('tp'),c.get('model_schema'),c.get('primary_target_origin'))

def _within(deadline_ns,reserve=0):return type(deadline_ns) is int and perf_counter_ns()+reserve<deadline_ns

def compare(frame,prior_book,a,actual_depth_report,proposal,*,deadline_ns):
    """Actual native B pipelines once on owned clone, no live B/journal.

    A changed upstream makes native PR99 wall UNKNOWN. The observer preserves
    only bounded aggregate actual B conditional money/Category A/floor calls
    BEFORE that gate, not final admission or a fill.
    """
    import mexc_profit_v168 as p
    import alfa_native_dna_ab_post_persist as replay
    import alfa_dna_native_replay_receipts as native
    import alfa_primary_depth_gate as depth
    result=dict(status='UNKNOWN',proposal_matches=0,native_targets=0,native_reference_size_pass=0,native_reference_size_rejected=0,native_v171_gate_pass=0,native_v171_gate_rejected=0,native_final_pool=0,
        native_alt_horizon_unknown=0,native_economic_rejection=0,native_structure_rejection=0,native_other_unknown=0,
        conditional_funded_preview_count=0,conditional_funded_count=0,conditional_funded_rejected_count=0,
        conditional_cat_a_pass_count=0,conditional_floor_pass_count=0,
        final_depth_unknown_count=0,full_native_finance_unknown=1)
    # Enough real residual time to attempt a full native B; outer 6s hard
    # limit still discards the entire child on overrun. No retry or truncation.
    if not _within(deadline_ns,2_000_000_000) or type(proposal) is not dict:return result
    if set(proposal)!={'candidate','series','zones','now','baseline','additional','baseline_reason'}:return result
    c0=proposal['candidate'];additional=proposal['additional'];baseline=proposal['baseline']
    if type(additional) is not list or not 0<len(additional)<=4 or proposal['now']!=frame['asof_ts']:return result
    added={key(c) for c in additional}
    if len(added)!=len(additional):return result
    orig_size=p.size;orig_cat=p._cat_a_admit_check;orig_floor=p._primary_final_floor_reason;orig_depth=depth.check
    orig_targets=p.potential_targets;orig_admit=p.dna.admission;orig_rank=p.admit_ranked
    matched=0;preview=set();funded=set();rejected=set();cat=set();floor=set();unknown=set();wall_unknown=set()
    generated=set();target_entries=set();ref_pass=set();ref_fail=set();dna_pass=set();dna_fail=set();rank_pool=set()
    reasons={'native_alt_horizon_unknown':set(),'native_economic_rejection':set(),'native_structure_rejection':set(),'native_other_unknown':set()}
    known_failures={'ALFA_PRIMARY_GROSS_RR_LT_2_00','ALFA_PRIMARY_NET_RR_GT_5_00','ALFA_PRIMARY_NET_TP_LT_10',
        'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE','ALFA_PRIMARY_FUNDED_COLLATERAL_UNAVAILABLE','V173_SIDE_HEAT_CAP',
        'V172_RISK_OVER_15','V168_MARGIN',p.liquidation.RISK}
    def budget():
        if not _within(deadline_ns):raise ValueError('SHARED_OFF_NATIVE_B_TIMEOUT')
    def displaced(original,c,series,zones,when,receipt):
        nonlocal matched
        budget()
        base,why=original(c,series,zones,when)
        if key(c)!=key(c0):return base,why
        if matched or c!=c0 or series!=proposal['series'] or zones!=proposal['zones'] or when!=proposal['now'] or base!=baseline or why!=proposal['baseline_reason']:
            raise ValueError('SHARED_OFF_NATIVE_B_SOURCE_PARITY')
        matched=1
        return base+deepcopy(additional),why
    def tracked(c):return key(c) in added or key(c) in target_entries
    def record_reason(c,reason):
        k=target_key(c)
        if reason=='ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN':cls='native_alt_horizon_unknown'
        elif reason in known_failures:cls='native_economic_rejection'
        elif reason in {'SMC_NO_STRUCTURAL_TARGET','V168_TARGET_R_RANGE','V171_PROBATION_NEEDS_EXPANSION','V1711_FLAT_WITHOUT_BREAK','V171_MEMORY_RETEST_NEEDS_TREND','V171_NONPREF_MARKET_NEEDS_PROOF'}:cls='native_structure_rejection'
        else:cls='native_other_unknown'
        reasons[cls].add(k)
    def targets(c,series,when,zones=()):
        budget();out=orig_targets(c,series,when,zones)
        if key(c) in added:
            if len(out)>128:raise ValueError('SHARED_OFF_NATIVE_B_COUNT_CAP')
            for v in out:generated.add(target_key(v));target_entries.add(key(v))
        return out
    def dna_admit(c,*args,**kw):
        budget();meta=orig_admit(c,*args,**kw)
        if tracked(c):
            (dna_pass if meta.get('eligible') is True else dna_fail).add(target_key(c))
            if meta.get('eligible') is not True:record_reason(c,meta.get('status'))
        return meta
    def rank(sc,book,eligible,*args,**kw):
        budget();rank_pool.update(target_key(c) for c in eligible if tracked(c))
        return orig_rank(sc,book,eligible,*args,**kw)
    def size(c,book,cap=None,**kw):
        budget();z=orig_size(c,book,cap,**kw)
        if tracked(c) and kw.get('research') is True:
            (ref_pass if type(z) is dict else ref_fail).add(target_key(c))
            if type(z) is not dict:record_reason(c,c.get('alpha_execution_reason'))
        if tracked(c) and kw.get('research') is not True and kw.get('target10_override') is None:
            if len(preview)+len(funded)+len(rejected)+len(unknown)>=64:raise ValueError('SHARED_OFF_NATIVE_B_COUNT_CAP')
            k=target_key(c)
            proven=type(z) is dict and p._primary_native_cost_known(c) and p._primary_funded_preview_money_ok(c,z)
            if proven:
                (funded if kw.get('primary_final') is True else preview).add(k)
            elif type(z) is not dict and c.get('alpha_execution_reason') in known_failures:rejected.add(k);record_reason(c,c.get('alpha_execution_reason'))
            else:unknown.add(k);record_reason(c,c.get('alpha_execution_reason'))
        return z
    def cat_check(book,c,now,**kw):
        budget();ok,out=orig_cat(book,c,now,**kw)
        k=target_key(c)
        if tracked(c) and k in funded and ok is True:cat.add(k)
        return ok,out
    def floor_check(c,tp):
        budget();why=orig_floor(c,tp);k=target_key(c)
        if tracked(c) and k in cat and not why:floor.add(k)
        return why
    def wall_check(c,snapshot,nominal,actual_ms):
        budget();r=orig_depth(c,snapshot,nominal,actual_ms)
        if tracked(c) and type(r) is dict and r.get('status')=='UNKNOWN':wall_unknown.add(target_key(c))
        return r
    try:
        # The existing exact native wall replay is unchanged. This offline
        # alternative is an owned clone and cannot reuse A after changed
        # upstream order/identity. Any missing receipt fails closed.
        with patch.object(native,'native_reachability_displaced',side_effect=displaced), \
             patch.object(p,'size',side_effect=size),patch.object(p,'_cat_a_admit_check',side_effect=cat_check), \
             patch.object(p,'_primary_final_floor_reason',side_effect=floor_check),patch.object(depth,'check',side_effect=wall_check), \
             patch.object(p,'potential_targets',side_effect=targets),patch.object(p.dna,'admission',side_effect=dna_admit),patch.object(p,'admit_ranked',side_effect=rank):
            try:
                b=replay._arm(frame,prior_book,True,actual_depth_report,prior_book,a['screens'])
                if matched!=1:raise ValueError('SHARED_OFF_NATIVE_B_SOURCE_PARITY')
                # Changed proposal may not be called a confirmed selected trade.
                if any(row.get('identity',{}).get('signal_event_key')==c0.get('signal_event_key')
                    for row in b['placements'].get('placements',[])):raise ValueError('SHARED_OFF_NATIVE_B_UNEXPECTED_SELECTION')
                status='OBSERVED' if preview or funded or rejected else 'UNKNOWN'
            except ValueError as exc:
                if str(exc)!='NATIVE_B_DEPTH_TIMING_UNKNOWN':raise
                if matched!=1:raise
                status='OBSERVED' if preview or funded or rejected else 'UNKNOWN'
        if not _within(deadline_ns):return result
        result.update(status=status,proposal_matches=matched,native_targets=len(generated),native_reference_size_pass=len(ref_pass),native_reference_size_rejected=len(ref_fail),
            native_v171_gate_pass=len(dna_pass),native_v171_gate_rejected=len(dna_fail),native_final_pool=len(rank_pool),
            **{k:len(v) for k,v in reasons.items()},conditional_funded_preview_count=len(preview),conditional_funded_count=len(funded),conditional_funded_rejected_count=len(rejected),
            conditional_cat_a_pass_count=len(cat),conditional_floor_pass_count=len(floor),
            final_depth_unknown_count=len(wall_unknown),full_native_finance_unknown=int(not funded))
        return result
    except Exception:return result
