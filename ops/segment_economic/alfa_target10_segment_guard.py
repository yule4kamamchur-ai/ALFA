"""Detached D-only accounting guard. Never sets a native SL, TP or stop."""
from contextvars import ContextVar
from contextlib import contextmanager
_enforce=ContextVar('isolated_segment_d_require_exact_closure',default=False)
@contextmanager
def exact_cost_guard():
    token=_enforce.set(True)
    try:yield
    finally:_enforce.reset(token)
def budget_unknown(native_hist,active,now):
    # Native FUNDING_SETTLED_RATE_MARK_PROXY and an unaudited zero are not settled costs.
    # R1 has no approved revaluation importer, so every prior native closure is unresolved for NEW budget decisions.
    if _enforce.get() is not True:return 0
    unresolved=len(native_hist)
    for a in active:
        if a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None:continue
        # Same instant: no earlier interval from which a cash accrual can be inferred.
        if a.get('phase')=='OPEN' and type(a.get('opened_ts')) is int and a['opened_ts']==now:continue
        # Prior OPEN may already have accrued debt; unknown or only M1 proxy stales the economic budget.
        # Only an independently audited exact-window proof could unlock this. R1 contains no such importer.
        unresolved+=1
    return unresolved
