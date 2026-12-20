"""Offline BTC/alt and paired-entry study; no scanner writes or promotion.

Only deduplicated independent paired entries with observed chronological labels
are used. Expiries with partial/unobserved windows are excluded in the strict
view. These are *modeled* net R values, not exchange receipts or account P&L.
"""
from collections import Counter
from datetime import datetime, timezone
import argparse
import json
import math
from statistics import mean
from alfa_relative_research import number, relative_verdict

DAY=86400000
EPS=1e-12
THRESHOLDS=(.5,.75,1.,1.5)
MIN_TRAIN=60
MIN_HOLDOUT=30

def strict_label(r,arm,asof):
    a=(r.get('arms') or {}).get(arm) or {}
    p=r.get('placed_ts');end=a.get('end_ts');net=a.get('net_r')
    if not (type(p) is int and type(end) is int and p<=end<=asof
            and a.get('quality')=='OBSERVED_M1' and number(net)):return None
    if a.get('status')=='closed' and type(a.get('opened_ts')) is int and p<=a['opened_ts']<=end:
        return ('closed',float(net))
    if (a.get('status')=='expired' and a.get('opened_ts') is None and net==0
        and a.get('reason') in ('LIMIT_EXPIRED','NO_RECLAIM_ORDER','NO_ROUTE_ORDER','THESIS_ALREADY_TRAVERSED')):
        return ('expired',0.)
    return None

def metrics(values):
    profit=sum(x for x in values if x>0);loss=-sum(x for x in values if x<0)
    n=len(values);equity=peak=dd=0.
    for x in values:
        equity+=x;peak=max(equity,peak);dd=max(dd,peak-equity)
    return dict(n=n,net_r=sum(values),expectancy_r=mean(values) if n else None,
                win_rate=sum(x>0 for x in values)/n if n else None,
                profit_factor=profit/loss if loss>EPS else None,sequence_drawdown_r=dd)

def _validate(rows,asof):
    ids=set();out=[]
    for r in rows:
        ident=r.get('identity')
        if not isinstance(ident,str) or not ident or ident in ids:raise ValueError('missing/duplicate identity')
        ids.add(ident)
        if r.get('source')!='INDEPENDENT':continue
        if type(r.get('placed_ts')) is not int or r['placed_ts']>asof:raise ValueError('invalid placement')
        out.append(r)
    return sorted(out,key=lambda r:(r['placed_ts'],r['identity']))

def compare(rows,asof):
    independent=_validate(rows,asof);reasons=Counter();subgroups={};routes={}
    rules={k:[] for k in ('rank','residual','persistent')}
    pair_values={}
    for r in independent:
        a=strict_label(r,'A',asof)
        if not a:reasons['A_EXCLUDED']+=1
        else:
            reasons['A_'+a[0].upper()]+=1
            v=relative_verdict(r.get('side'),r.get('context'),r['placed_ts'])
            for name,skip in (('rank',v['rank']=='COUNTER'),('residual',v['deteriorating']),('persistent',v['shadow_veto'])):
                rules[name].append((a[1],0. if skip else a[1],skip,a[0]))
            if a[0]=='closed':
                k=v['rank'];subgroups.setdefault(k,[]).append(a[1])
                routes.setdefault(str(r.get('route') or 'UNKNOWN'),[]).append((a[1],r['placed_ts']//DAY))
            orig=r.get('original_order_type')
            if orig not in ('MARKET','LIMIT'):continue
            for alt in ('B','C'):
                b=strict_label(r,alt,asof)
                if b:pair_values.setdefault(orig+'_A_vs_'+alt,[]).append((a[1],b[1],a[0],b[0]))
                else:reasons[orig+'_'+alt+'_EXCLUDED']+=1
    result={}
    for k,vals in rules.items():
        base=[v[0] for v in vals];cand=[v[1] for v in vals]
        stress={str(extra):dict(baseline_net_r=sum(v[0]-(extra if v[3]=='closed' else 0.) for v in vals),candidate_net_r=sum(v[1]-(extra if v[3]=='closed' and not v[2] else 0.) for v in vals)) for extra in (.05,.1)}
        result[k]=dict(n=len(vals),baseline=metrics(base),candidate=metrics(cand),cost_stress_extra_r=stress,
                       candidate_net_r=sum(cand),delta_r=sum(cand)-sum(base),
                       skipped=sum(v[2] for v in vals),skipped_closed=sum(v[2] and v[3]=='closed' for v in vals))
    pairs={}
    for k,vals in pair_values.items():
        base=[v[0] for v in vals];cand=[v[1] for v in vals]
        pairs[k]=dict(n=len(vals),baseline=metrics(base),alternative=metrics(cand),
                     delta_r=sum(cand)-sum(base),a_closed=sum(v[2]=='closed' for v in vals),
                     alternative_closed=sum(v[3]=='closed' for v in vals))
    return dict(population=len(independent),coverage=dict(reasons),rules=result,
                closed_by_rank={k:metrics(v) for k,v in subgroups.items()},entry_pairs=pairs,
                closed_by_route={k:{**metrics([x[0] for x in v]),'days':len({x[1] for x in v}),
                    'review':'INSUFFICIENT_EVIDENCE' if len(v)<30 or len({x[1] for x in v})<3 else 'RESEARCH_REVIEW_ONLY'} for k,v in routes.items()},
                early_exit='NOT_MEASURABLE_WITH_TERMINAL_ONLY_LABELS')

def optimize(rows,asof):
    """Pre-registered bounded grid; future final holdout only after evidence gate.
    Fit no preprocessing on final test, use complete UTC days and purged folds.
    """
    from research.quality import chronological_folds,reserve_holdout
    labels=[r for r in _validate(rows,asof) if (strict_label(r,'A',asof) or ('',0))[0]=='closed']
    days=sorted({r['placed_ts']//DAY for r in labels})
    base=dict(seed=42,trial_budget=len(THRESHOLDS),thresholds=list(THRESHOLDS),min_train=MIN_TRAIN,min_holdout=MIN_HOLDOUT,
              filled_labels=len(labels),days=len(days),trials=0)
    if len(days)<5 or len(labels)<MIN_TRAIN+MIN_HOLDOUT:
        return dict(base,status='BLOCKED_INSUFFICIENT_EVIDENCE')
    # Final two distinct UTC observation days; purge labels maturing on/after cutoff.
    start=days[-2]*DAY
    d=[r['placed_ts'] for r in labels];end=[r['arms']['A']['end_ts'] for r in labels]
    groups=len(set(t for t in d if t>=start))
    tr,held=reserve_holdout(d,end,holdout_groups=groups)
    if len(tr)<MIN_TRAIN or len(held)<MIN_HOLDOUT:return dict(base,status='BLOCKED_INSUFFICIENT_MATURE_LABELS')
    train=[labels[i] for i in tr];holdout=[labels[i] for i in held]
    try:
        folds=list(chronological_folds([r['placed_ts'] for r in train],[r['arms']['A']['end_ts'] for r in train],n_splits=3))
    except ValueError:return dict(base,status='BLOCKED_PURGE')
    import optuna
    def score(pop,threshold):
        vals=[strict_label(r,'A',asof)[1] for r in pop]
        mask=[relative_verdict(r['side'],r.get('context'),r['placed_ts'],threshold)['shadow_veto'] for r in pop]
        kept=[0. if skip else val for skip,val in zip(mask,vals)]
        return dict(n=len(vals),baseline=metrics(vals),candidate=metrics(kept),
                    delta_r=sum(kept)-sum(vals),retained=sum(not x for x in mask))
    def objective(trial):
        threshold=trial.suggest_categorical('threshold',list(THRESHOLDS))
        v=[score([train[i] for i in va],threshold) for _,va in folds]
        trial.set_user_attr('folds',v)
        # prevent all-skip solution and require some observed eligible events.
        if any(f['retained']<max(1,.6*f['n']) for f in v):return -1e9
        return sum(f['delta_r'] for f in v)/sum(f['n'] for f in v)
    study=optuna.create_study(direction='maximize',sampler=optuna.samplers.GridSampler({'threshold':list(THRESHOLDS)},seed=42))
    study.optimize(objective,n_trials=len(THRESHOLDS),n_jobs=1)
    trials=[dict(params=t.params,value=t.value,folds=t.user_attrs.get('folds')) for t in study.trials]
    if study.best_value<=0:return dict(base,status='REJECTED_VALIDATION',trials=len(trials),trial_log=trials)
    chosen=study.best_params['threshold']
    return dict(base,status='RESEARCH_ONLY_HOLDOUT_EVALUATED',trials=len(trials),trial_log=trials,
                chosen=chosen,train_n=len(train),holdout_n=len(holdout),holdout=score(holdout,chosen),
                holdout_start_ms=start,automatic_promotion=False)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('memory');p.add_argument('--split',required=True)
    args=p.parse_args()
    dt=datetime.fromisoformat(args.split.replace('Z','+00:00'))
    if dt.tzinfo is None:p.error('split needs timezone')
    split=int(dt.timestamp()*1000)
    with open(args.memory,encoding='utf-8') as f:m=json.load(f)
    b=m['parallel_v164']['books']['V168_PROFIT_5_7']['v178_pairs'];asof=m['last_run_ts']
    rows=b['results']+[dict(v,identity=k) for k,v in b['active'].items()]
    _validate(rows,asof)
    if not 0<split<asof:p.error('split must precede snapshot')
    development=[r for r in rows if r['placed_ts']<split and type(r.get('end_ts')) is int and r['end_ts']<split]
    later=[r for r in rows if r['placed_ts']>=split]
    print(json.dumps(dict(snapshot_ms=asof,chronological_split_ms=split,all=compare(rows,asof),
        development=compare(development,split-1),retrospective_later=compare(later,asof),
        purged=len(rows)-len(development)-len(later),optuna=optimize(rows,asof)),indent=2,allow_nan=False))

if __name__=='__main__':main()
