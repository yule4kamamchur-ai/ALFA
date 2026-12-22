"""PAPER TARGET10 attribution and read-only same-path observation.

Only actual admitted baseline plans are observed, using the portfolio before
placement. This is not an independent portfolio replay or a liquidity model.
No candidate or ledger is edited here; caller may attach receipt metadata.
"""
from copy import deepcopy
import math
import os

POLICY='PAPER_TARGET10_V1'
MARKER='alfa_target10_policy'
OBS='alfa_target10_observation'
FIELDS=(MARKER,'alfa_target10_min_net_tp_usd')

def marked(row):
    # Fail closed for unknown/malformed versions too. Do not use this to
    # cancel already admitted orders or alter actual account accounting.
    z=row.get('sizing') or {}
    return any(k in row or (isinstance(z,dict) and k in z) for k in FIELDS)

def receipt(row,observed_at=None):
    z=row.get('sizing') or {}
    out={}
    for k in FIELDS:
        if k in row:out[k]=row[k]
        elif isinstance(z,dict) and k in z:out[k]=z[k]
    if 'alfa_d_lineage' in row and z.get(MARKER)=='D_ADAPTIVE_SHADOW_4':out['alfa_d_lineage']=deepcopy(row['alfa_d_lineage'])
    if OBS in row:out[OBS]=deepcopy(row[OBS])
    # Separate passive V2 receipt, never an actual TARGET10 policy marker.
    from alfa_target10_adaptive import OBS as ADAPTIVE_OBS, COHORT, TERMINAL, fingerprint
    if ADAPTIVE_OBS in row:out[ADAPTIVE_OBS]=deepcopy(row[ADAPTIVE_OBS])
    if COHORT in row:
        out[COHORT]=deepcopy(row[COHORT])
        if type(observed_at) is int:out[TERMINAL]={'policy':fingerprint(),'label_known_ts':observed_at}
    return out

def observing():
    return os.getenv('ALFA_PAPER_TARGET10_OBSERVE','false').lower()=='true'

def observe(candidate,book,cap):
    from mexc_profit_v168 import size
    from alfa_target10_shadow import current_policy
    if current_policy() is not None:return None
    if not observing() or marked(candidate) or not candidate.get('v168'):
        return None
    try:
        c=deepcopy(candidate)
        z=size(c,book,cap,target10_override=True)
        base=dict(version=POLICY,scope='BASELINE_ADMISSION_SAME_PATH_ONLY',
                  decision='REJECTED' if z is None else 'ELIGIBLE',
                  entry=c['entry'],initial_stop=c['stop'],tp=c['tp'],
                  baseline_contracts=candidate['sizing']['contracts'])
        if z is None:
            base['reason']=c.get('alpha_execution_reason') or 'UNKNOWN'
        else:
            base.update(contracts=z['contracts'],risk_usd=z['risk_usd'],
                        planned_loss_usd=z['portfolio_reserved_risk_usd'],
                        planned_net_tp_usd=z['v168_net_tp_usd'],
                        position_usdt=z['position_usdt'])
        return base
    except Exception:
        return dict(version=POLICY,scope='BASELINE_ADMISSION_SAME_PATH_ONLY',
                    decision='UNKNOWN',reason='OBSERVER_ERROR')

def summary(history,active,unfilled=()):
    rows=[h for h in history if isinstance(h.get(OBS),dict)]
    pending=[a for a in active if isinstance(a.get(OBS),dict)]
    misses=[h for h in unfilled if isinstance(h.get(OBS),dict)]
    pairs=[]
    for h in rows:
        o=h[OBS]
        if o.get('version')!=POLICY or o.get('decision') not in ('ELIGIBLE','REJECTED'):continue
        if h.get('quality')!='OBSERVED_M1' or h.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY' or h.get('close_origin')=='MANUAL':continue
        if not all(h.get(k)==o.get(k) and h.get(k) is not None for k in ('entry','initial_stop','tp')):continue
        if h.get('contracts')!=o.get('baseline_contracts') or h.get('tp1_hit'):continue
        a=h.get('net_usd');r=h.get('net_r')
        if not all(type(x) in (int,float) and math.isfinite(x) for x in (a,r)):continue
        if o['decision']=='REJECTED':b=0.
        else:
            risk=o.get('risk_usd')
            if type(risk) not in (int,float) or not math.isfinite(risk) or risk<=0:continue
            b=r*risk
        pairs.append((a,b))
    return dict(version=POLICY,mode='PASSIVE_SAME_PATH_NOT_PORTFOLIO_REPLAY',
                primary_enabled=os.getenv('ALFA_PAPER_TARGET10','false').lower()=='true',
                retained_history_only=True,observed_closed=len(rows),observed_open=len(pending),
                observed_unfilled=len(misses),comparable_closed=len(pairs),
                excluded_closed=len(rows)-len(pairs),
                baseline_eligible_decisions=sum(h[OBS].get('decision')=='ELIGIBLE' for h in rows+pending+misses),
                baseline_rejected_decisions=sum(h[OBS].get('decision')=='REJECTED' for h in rows+pending+misses),
                actual_baseline_net_usdt=round(sum(a for a,b in pairs),4) if pairs else None,
                hypothetical_same_path_net_usdt=round(sum(b for a,b in pairs),4) if pairs else None,
                promotion_evidence=False)
