"""Three owner-authorized HF PAPER exceptions, independent and default OFF.

This module grants no target provenance or financial authority. Every scoped
check uses exact registered live geometry; retained trades need no current flag.
"""
import os
from copy import deepcopy
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean

RR_FLAG='ALFA_HF_RELAX_V168_TARGET_R_RANGE'
QUARANTINE_FLAG='ALFA_HF_ALLOW_V171_QUARANTINE'
CAT_FLAG='ALFA_HF_ALLOW_CAT_A_NEUTRAL'
VERSION='ALFA_HF_OWNER_GATES_V1'
CAT_REASONS=frozenset(('CAT_A_HTF_NEUTRAL_BOTH_ZERO','CAT_A_BREAK_ONLY_IN_TRANSITION'))
TAGS=('cat_a_status','v171_quarantine_status')

def enabled(c,flag):
    import atlas_intraday as pilot
    import mexc_profit_v168 as p
    if flag not in (RR_FLAG,QUARANTINE_FLAG,CAT_FLAG) or os.getenv(flag)!='true':return False
    # Only the new exceptions (not the baseline permission) demand a positive
    # native cost proof, even for gross >=2. RR scope must also diagnose a
    # failed proof, so it intentionally does not grant an admission here.
    if flag in (QUARANTINE_FLAG,CAT_FLAG):
        proof=clean.cost_proof(c)
        if proof is None or proof['within_cap'] is not True or clean.gross_reason(c):return False
    return (p._primary_budget_enabled() and clean.structural_scope(c) and hf.registered(c)
            and c.get('_clean_v2_primary_target') is True
            and not pilot.marked(c) and not c.get('_clean_v2_adaptive_primary')
            and not c.get('_clean_v2_adaptive_baseline') and not hf.reason(c)
            and not p._primary_target_origin_reason(c,required=True))

def rr_scope(c):
    import alfa_hf_next_structural_tp as next_tp
    return enabled(c,RR_FLAG) and next_tp.valid(c)

def high_rr_ok(c):
    # Only PR206's exact original native detector can exceed the BASE range.
    # Neither unproven alternatives nor EXT can obtain native authority here.
    if not rr_scope(c) or c.get('primary_target_origin')!='NATIVE_DETECTOR':return False
    proof=clean.cost_proof(c)
    return not clean.gross_reason(c) and proof is not None and proof['within_cap'] is True

def category(c,res):
    if not enabled(c,CAT_FLAG):return res
    original=list(res['triggered_guards'])
    passive=[r for r in original if r in CAT_REASONS]
    residual=[r for r in original if r not in CAT_REASONS]
    c['cat_a_status']={'policy':VERSION,'observed_guards':original,
                       'passive_guards':passive,'remaining_guards':residual}
    if not passive:return res
    # In particular, no missing/stale inputs, duplicate, configuration,
    # exhausted impulse, or any future guard can be made passive.
    return {**res,'observed_triggered_guards':original,'passive_guards':passive,
            'triggered_guards':residual,'allowed':not residual,
            'primary_reason':residual[0] if residual else None}

def copy_tags(c):
    return {k:deepcopy(c[k]) for k in TAGS if k in c}
