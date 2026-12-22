"""ALFA prospective weak-route challenge; offline, no scanner or trade writes.

Discovered using the 2026-12-22 10:24 Kyiv public snapshot
d3d935655c37e475dd22d16b9a123395c20df611. The candidate is frozen before
11:00 Kyiv. Historical results are exploratory, not a holdout.
Strict observed M1 closed opportunities are modeled outcomes, not fills
or funded settlements. Expiries and non-observed outcomes are not zero.
"""
import argparse
from collections import Counter
import json
from math import isfinite
from pathlib import Path

CUTOFF_MS=1797930000000  # 2026-12-22 09:00 UTC / 11:00 Kyiv
WEAK=frozenset(('EARLY_TREND_M1','LOCAL_M1_IGNITION','SMC_ACCUMULATION','RETEST_12'))
DAY_MS=86400000
EXTRA_R=.10  # extra loss in R per kept strict modeled closure; stress, not fee estimate

def numeric(v):
    return type(v) in (int,float) and isfinite(v)

def decide(row):
    """Frozen decision on entry-time fields only; never imports runtime."""
    t=row.get('placed_ts')
    if type(t) is not int or t<CUTOFF_MS or row.get('source')!='INDEPENDENT' or not isinstance(row.get('route'),str) or not row['route']:
        return 'OUTSIDE_COHORT'
    return 'SHADOW_SKIP' if row['route'] in WEAK else 'SHADOW_KEEP'

def metrics(rows):
    r=[v for v,_ in rows];u=[v*risk for v,risk in rows]
    gain=sum(x for x in r if x>0);loss=-sum(x for x in r if x<0)
    return dict(n=len(r),wins=sum(x>0 for x in r),wr_pct=100*sum(x>0 for x in r)/len(r) if r else None,
                net_r=sum(r),net_usdt_proxy=sum(u),pf=gain/loss if loss else None,
                stressed_net_r=sum(r)-EXTRA_R*len(r))

def evaluate(rows,*,asof_ms,discovery=False):
    """Snapshot-local descriptive comparison; never asserts efficacy or promotes.
    The caller must supply the actual verified publication time of the snapshot.
    The future cohort uses only decisions after the frozen cutoff. Same A path,
    costs and size for kept events; skipped events are not counted as fills.
    """
    if type(asof_ms) is not int or asof_ms<=0:raise ValueError('invalid snapshot time')
    unique={}
    for r in rows:
        k=r.get('identity')
        if not isinstance(k,str) or not k:raise ValueError('missing opportunity identity')
        if k in unique and unique[k]!=r:raise ValueError('conflicting duplicate opportunity')
        unique[k]=r
    excluded=Counter();base=[];keep=[];skipped=[];days=set();by_route={}
    for r in unique.values():
        t=r.get('placed_ts');end=r.get('end_ts')
        if type(t) is not int or type(end) is not int or end<t:excluded['invalid_time']+=1;continue
        if r.get('source')!='INDEPENDENT':excluded['not_independent_source']+=1;continue
        if not isinstance(r.get('route'),str) or not r['route']:excluded['invalid_route']+=1;continue
        if (discovery and t>=CUTOFF_MS) or (not discovery and decide(r)=='OUTSIDE_COHORT'):
            excluded['outside_cohort']+=1;continue
        if end>asof_ms:excluded['unmatured']+=1;continue
        a=r.get('arms',{}).get('A',{})
        if a.get('status')!='closed':excluded['not_closed']+=1;continue
        if a.get('quality')!='OBSERVED_M1':excluded['unknown_quality']+=1;continue
        if type(a.get('end_ts')) is not int or not t<=a['end_ts']<=end:excluded['invalid_time']+=1;continue
        val=a.get('net_r');risk=r.get('risk_usd')
        if not numeric(val) or not numeric(risk) or risk<=0:excluded['invalid_cost_or_result']+=1;continue
        item=(val,risk);base.append(item);days.add(t//DAY_MS)
        route=r.get('route');by_route.setdefault(route,[]).append(item)
        (skipped if route in WEAK else keep).append(item)
    return dict(version='ALFA_FIXED_WEAK_ROUTE_SHADOW_1',status='RESEARCH_ONLY',discovery=discovery,
                strict_closed=len(base),placement_days=len(days),excluded=dict(excluded),
                baseline=metrics(base),challenger=metrics(keep),skipped=metrics(skipped),
                modeled_delta_r=sum(x for x,_ in keep)-sum(x for x,_ in base),
                by_route={k:metrics(v) for k,v in sorted(by_route.items())},
                promotion_evidence=False,settled_pnl_verified=False,portfolio_replay=False)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('json_file',type=Path)
    p.add_argument('--asof-ms',type=int,required=True);p.add_argument('--discovery',action='store_true')
    a=p.parse_args();rows=json.loads(a.json_file.read_text())
    print(json.dumps(evaluate(rows,asof_ms=a.asof_ms,discovery=a.discovery),indent=2,allow_nan=False))

if __name__=='__main__':main()
