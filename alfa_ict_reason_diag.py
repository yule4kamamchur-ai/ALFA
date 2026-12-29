"""Bounded, passive observation of the actual ICT call, no market I/O."""
from contextvars import ContextVar
from contextlib import contextmanager
import os

FLAG='ALFA_ICT_REASON_DIAG_ENABLED'
ROUTES=('ICT_BREAKER_BLOCK','ICT_MITIGATION_BLOCK','ICT_REJECTION_BLOCK','ICT_FALSE_FLAG')
_CONTEXT=ContextVar('alfa_ict_reason_diag',default=None)
MAX_KEYS=96

def enabled():
    return os.getenv(FLAG)=='true'

@contextmanager
def observe(routes):
    if not enabled():
        yield None
        return
    report={'version':'ICT_REASON_DIAGNOSTICS_V1','units':'ACTUAL_ROUTE_SIDE_INVOCATION_AND_ATTEMPT','routes':{},'observer_errors':0}
    try:
        token=_CONTEXT.set((frozenset(routes),report))
    except Exception:
        yield None
        return
    try:
        yield report
    finally:
        _CONTEXT.reset(token)

def note(route,side,stage,reason):
    # Called only after an actual branch was selected; never decides eligibility.
    ctx=_CONTEXT.get()
    if ctx is None:return
    report=None
    try:
        allowed,report=ctx
        if route not in allowed or route not in ROUTES or type(side) is not int or side not in (-1,1):return
        if stage not in ('invoke','detector','proposal','build','result') or type(reason) is not str or len(reason)>80:return
        rs=report['routes'].setdefault(route,{}).setdefault('LONG' if side==1 else 'SHORT',{})
        counts=rs.setdefault(stage,{})
        if reason not in counts and len(counts)>=MAX_KEYS:
            report['observer_errors']+=1
            return
        counts[reason]=counts.get(reason,0)+1
    except Exception:
        try:report['observer_errors']+=1
        except Exception:pass
        return

def both(routes,side,stage,reason):
    for route in routes:note(route,side,stage,reason)

def failed(route,side,stage,reason):
    note(route,side,stage,reason)
    return None



def conditional_rr_fields(default_min):
    """Report actual protected scope, not a new gate or universal relaxation."""
    try:
        import alfa_clean_profile as clean
        if not enabled() or not clean.economics_v2():return {}
        return {'min_gross_rr_scope':'DEFAULT_NOT_CONDITIONAL_CLEAN',
                'clean_conditional_min_gross_rr':float(clean.MIN_GROSS_RR),
                'clean_conditional_max_cost_r':float(clean.MAX_COST_R),
                'clean_conditional_policy':'ALFA_CLEAN_ECONOMICS_V2_NATIVE_COST_PROOF_AND_STRUCTURAL_ORIGIN',
                'clean_conditional_default_gross_rr':float(default_min)}
    except Exception:return {}


def target_lane_counts(targets):
    """Rows, not unique events, approvals, fills, or hypothetical profit."""
    try:
        if not enabled():return {}
        import alfa_clean_profile as clean
        if not clean.economics_v2():return {}
        marked=nonclean=baseline=0
        for _,c,o in targets:
            if c.get('_clean_v2_primary_target') is True:marked+=1
            else:
                nonclean+=1
                if o.get('reason')=='ALFA_CLEAN_BASELINE_OBSERVATION_ONLY':baseline+=1
        return {'stage1_clean_marked_target_rows':marked,
                'stage1_nonclean_target_rows':nonclean,
                'stage1_baseline_observation_only_rows':baseline,
                'stage1_target_lane_status':'OBSERVED_TARGET_ROWS_NOT_ADMISSIONS'}
    except Exception:return {'stage1_target_lane_status':'UNKNOWN'} if enabled() else {}
