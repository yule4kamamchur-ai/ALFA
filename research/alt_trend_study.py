"""Replay frozen V1 trend/reversal masks on archived public ALFA bars.

Retrospective timestamp-truncated OHLCV, NOT proof of exact arrival, fills,
or a new active strategy. Compare same strict baseline labels; a skipped
episode is zero without reallocation. Actual PAPER closures are separate.
"""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from alfa_alt_trend_research import STEP, RULES, market_frame, trend_verdict
from research.relative_execution_study import strict_label, metrics, _validate

DAY=86_400_000

def archive_map(snapshots):
    rows=defaultdict(dict);conflicts=defaultdict(dict)
    for snap in sorted(snapshots,key=lambda s:s['asof']):
        for item in snap['instruments']:
            sym=item['symbol']
            for bar in item['bars']:
                t=bar['t']*1000 if bar['t']<10**11 else bar['t']
                if t+STEP>snap['asof']:continue
                data=tuple(bar.get(k) for k in ('o','h','l','c'))
                if t not in rows[sym]:rows[sym][t]=bar
                elif tuple(rows[sym][t].get(k) for k in ('o','h','l','c'))!=data:
                    conflicts[sym][t]=bar
    return {sym:list(sorted(b.values(),key=lambda x:x['t']))+list(conflicts[sym].values()) for sym,b in rows.items()},sum(map(len,conflicts.values()))

def verdict(row,bars):
    t=row['placed_ts'];ctx=row.get('context') or {}
    # For new prospective records use the frozen exact placement verdict.
    # Reconstructed historical features are separately labeled.
    stored=ctx.get('alt_trend_v1')
    if isinstance(stored,dict) and stored.get('version')=='ALFA_ALT_TREND_RESEARCH_1':
        # Do not repair a prospectively unknown/stale context retrospectively.
        if stored.get('status')!='OBSERVED' or stored.get('asof')!=t//STEP*STEP:
            return dict(status='UNKNOWN',**dict.fromkeys(RULES,'UNKNOWN')),'FROZEN_AT_DECISION'
        return stored,'FROZEN_AT_DECISION'
    return trend_verdict(market_frame(bars.get(row['symbol'],[]),t),row['side'],ctx,t),'RETROSPECTIVE'

def score(rows,bars,asof):
    coverage=Counter();matched=[];groups=defaultdict(list)
    for r in _validate(rows,asof):
        a=strict_label(r,'A',asof)
        if not a or a[0]!='closed':
            coverage['no_strict_closed']+=1;continue
        coverage['strict_closed']+=1
        v,origin=verdict(r,bars);coverage[origin]+=1
        if any(v.get(k) not in ('PASS','SKIP') for k in RULES):
            coverage['unknown_context']+=1;continue
        coverage['matched']+=1
        matched.append((r,a[1],v))
    # Closed labels ordered by maturity; overlap makes drawdown an outcome
    # sequence statistic, NOT mark-to-market or a constrained account replay.
    matched.sort(key=lambda p:(p[0]['arms']['A']['end_ts'],p[0]['identity']))
    for _,value,v in matched:
        groups['own_counter' if v['own_counter'] else 'own_not_counter'].append(value)
        groups['relative_counter' if v['relative_conflict'] else 'relative_not_counter'].append(value)
        groups['confirmation_'+v['confirmation']].append(value)
    baseline=metrics([x[1] for x in matched]);result={}
    for name in RULES:
        kept=[v for r,v,t in matched if t[name]=='PASS'];skipped=[v for r,v,t in matched if t[name]=='SKIP']
        candidate=[v if t[name]=='PASS' else 0. for r,v,t in matched]
        result[name]=dict(kept=metrics(kept),opportunity=metrics(candidate),
                          skipped=metrics(skipped),delta_r=sum(candidate)-baseline['net_r'],
                          retained_fraction=len(kept)/len(matched) if matched else None,
                          stressed={str(cost):dict(baseline=sum(v-cost for _,v,_ in matched),
                              candidate=sum(v-cost for v in kept)) for cost in (.05,.10)})
    return dict(coverage=dict(coverage),baseline=baseline,rules=result,
                groups={k:metrics(v) for k,v in groups.items()},
                matched_days=len({r['placed_ts']//DAY for r,_,_ in matched}))

def report(memory,archive,split):
    b=memory['parallel_v164']['books']['V168_PROFIT_5_7']['v178_pairs'];asof=memory['last_run_ts']
    rows=b['results']+[dict(v,identity=k) for k,v in b['active'].items()]
    if not 0<split<asof:raise ValueError('invalid time split')
    _validate(rows,asof);bars,conflicts=archive_map(archive['snapshots'])
    dev=[r for r in rows if r['placed_ts']<split and type(r.get('end_ts')) is int and r['end_ts']<split]
    later=[r for r in rows if r['placed_ts']>=split]
    actual=[]
    for r in archive['actual']:
        v,origin=verdict(r,bars)
        actual.append(dict(symbol=r['symbol'],route=r['route'],side=r['side'],placed_ts=r['placed_ts'],
                           closed_ts=r['closed_ts'],net_usd=r['net_usd'],verdict=v,origin=origin))
    return dict(snapshot_ms=asof,split_ms=split,mode='RETROSPECTIVE_NOT_HOLDOUT',
                archive_conflicting_ohlc=conflicts,all=score(rows,bars,asof),
                development=score(dev,bars,split-1),later=score(later,bars,asof),
                purged=len(rows)-len(dev)-len(later),actual_paper=actual,
                automatic_promotion=False)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('memory');p.add_argument('archive');p.add_argument('--split',required=True)
    a=p.parse_args();dt=datetime.fromisoformat(a.split.replace('Z','+00:00'))
    if dt.tzinfo is None:p.error('timezone required')
    with open(a.memory,encoding='utf8') as f:m=json.load(f)
    with open(a.archive,encoding='utf8') as f:arc=json.load(f)
    print(json.dumps(report(m,arc,int(dt.timestamp()*1000)),indent=2,allow_nan=False))

if __name__=='__main__':main()
