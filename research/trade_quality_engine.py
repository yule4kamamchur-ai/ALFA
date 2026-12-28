"""OFF-only, predeclared Trade Quality Engine research rubric.

Not a trading gate, probability, calibrated EV, or production ranker. All
native admission, immutable source and label witnesses are externally
verified by the research caller; this module checks the typed binding,
chronology and completeness only. Never read/write live state or fetch data.
"""
from __future__ import annotations
import json
import hashlib
import math
import re
from collections import Counter, defaultdict

VERSION = 'ATLAS_TRADE_QUALITY_R1_OFF'
GROUPS = {
    'STRUCTURE': (20, ('structure_confirmed','htf_alignment','false_breakout_confirmed')),
    'ENTRY_EXEC': (20, ('entry_distance_atr','liquidity_coverage','execution_cost_bps')),
    'TARGET': (15, ('tp_first_p','headroom_r')),
    'REGIME': (15, ('regime_match','directional_relative_atr','impulse_atr')),
    'ECONOMICS': (20, ('net_tp_usdt',)),
    'HISTORICAL': (10, ('analog_expectancy_lower_r',)),
}
FEATURES = tuple(name for _, names in GROUPS.values() for name in names)
STATISTICAL = frozenset(('tp_first_p','analog_expectancy_lower_r'))
MIN_PRIOR_N = 50
MIN_TRAIN, MIN_VALID, MIN_TEST = 100, 50, 50
MIN_TEST_DAY_BLOCKS = 20
DAY_MS = 86_400_000
MAX_ROWS = 100000
SEED = 20261228
BOOTSTRAPS = 1000
COHORT_FIELDS = ('event_namespace','variant_namespace','venue','account',
                 'session_id','policy_sha256','entry_build_sha')


def _cohort(row):
    return tuple(row[k] for k in COHORT_FIELDS)


def _finite(n):
    return type(n) in (int,float) and -1e100<n<1e100


def _stamp(n):
    return type(n) is int and 1577836800000<=n<4102444800000


def _sha(s, sizes=(64,)):
    return (isinstance(s,str) and len(s) in sizes and re.fullmatch('[0-9a-f]+',s)
            is not None and any(c!='0' for c in s))


def _key(s):
    return isinstance(s,str) and 0<len(s)<=512


def _unit(n):
    return max(0.,min(1.,float(n)))


def _identity(row):
    if not isinstance(row,dict):
        return False
    return (row.get('event_namespace')=='SCOPE_VENUE_SESSION_NATIVE_EVENT_KEY'
            and row.get('variant_namespace')=='CANDIDATE_V2_DEPTH_VARIANT_ID'
            and row.get('venue')=='MEXC_FUTURES' and row.get('account')=='V168_PROFIT_5_7'
            and isinstance(row.get('session_id'),str)
            and re.fullmatch('[A-Z0-9_-]{1,128}',row['session_id']) is not None
            and _sha(row.get('policy_sha256')) and _sha(row.get('entry_build_sha'),(40,))
            and _sha(row.get('event_key')) and _sha(row.get('variant_sha256'))
            and isinstance(row.get('symbol'),str)
            and re.fullmatch(r'[A-Z0-9]{2,18}_USDT',row['symbol']) is not None
            and type(row.get('side')) is int and row['side'] in (-1,1)
            and row.get('order_type') in ('MARKET','LIMIT') and _stamp(row.get('decision_ms')))


def evidence_digest(source_ref, source_blob, source_locator):
    # Stable identifier for one externally verified exact source location.
    # Do not include feature name or value: reusing the same receipt across
    # groups must not turn into distinct evidence.
    if (not _sha(source_ref,(40,64)) or not _sha(source_blob,(40,64))
            or not _key(source_locator)
            or re.fullmatch(r'[A-Za-z0-9_.:\[\]/-]+',source_locator) is None):
        return None
    return hashlib.sha256(json.dumps([source_ref,source_blob,source_locator],
                        separators=(',',':')).encode()).hexdigest()


def _bound(w, row, *, future=False):
    # Source metadata is syntactic contract, NOT proof/authentication.
    if (not isinstance(w,dict) or w.get('source_mode')!='MEXC_PAPER_NATIVE'
            or any(w.get(k)!=row[k] for k in COHORT_FIELDS)
            or not _sha(w.get('source_build_sha'),(40,))
            or w.get('event_key')!=row['event_key'] or w.get('variant_sha256')!=row['variant_sha256']
            or w.get('symbol')!=row['symbol'] or w.get('order_type')!=row['order_type']
            or type(w.get('side')) is not int or w['side']!=row['side']
            or not _sha(w.get('source_ref'),(40,64)) or not _sha(w.get('source_blob'),(40,64))
            or not _sha(w.get('evidence_id')) or w['evidence_id']!=evidence_digest(
                w.get('source_ref'),w.get('source_blob'),w.get('source_locator'))
            or not _stamp(w.get('effective_ms')) or not _stamp(w.get('known_ms'))
            or w['effective_ms']>w['known_ms']):
        return False
    return future or w['known_ms']<=row['decision_ms']


def _statistical(w):
    # A fitted or empirical IN-SAMPLE estimate is not an OOS-calibrated
    # point-in-time input. The actual calibrated model/label receipt is a
    # separate externally checked dependency, not generated here.
    return (w.get('forecast_status')=='PRIOR_OOS_CALIBRATED'
            and type(w.get('independent_n')) is int and w['independent_n']>=MIN_PRIOR_N
            and w.get('costs_complete') is True and _stamp(w.get('trained_until_ms'))
            and _stamp(w.get('label_cutoff_ms'))
            and w['trained_until_ms']<=w['label_cutoff_ms']<w['known_ms'])


def _feature(name, v):
    """Frozen transform; units/sign documented, no fitted coefficients."""
    if name in ('structure_confirmed','regime_match','false_breakout_confirmed'):
        if type(v) is not bool:
            return None
        return float(not v if name=='false_breakout_confirmed' else v)
    if name=='htf_alignment':
        return {'ALIGNED':1.,'NEUTRAL':.5,'OPPOSED':0.}.get(v) if isinstance(v,str) else None
    if not _finite(v):
        return None
    if name=='entry_distance_atr':
        return _unit(1.-v) if v>=0 else None
    if name=='liquidity_coverage':
        return _unit(v) if v>=0 else None
    if name=='execution_cost_bps':
        return _unit(1.-v/20.) if v>=0 else None
    if name=='tp_first_p':
        return float(v) if 0<=v<=1 else None
    if name=='headroom_r':
        return _unit(v/4.) if v>=0 else None
    if name=='directional_relative_atr':
        return _unit((v+1.)/2.)
    if name=='impulse_atr':
        return _unit(1.-v/2.5) if v>=0 else None
    if name=='net_tp_usdt':
        return _unit(v/20.) if v>=10. else None
    if name=='analog_expectancy_lower_r':
        return _unit((v+1.)/2.)
    return None


def _grade(value):
    return 'A+' if value>=90 else 'A' if value>=80 else 'B' if value>=70 else 'C' if value>=60 else 'D'


def score(candidate, *, enabled=False):
    result = {'version':VERSION,'status':'OFF','score':None,'grade':None,
              'group_scores':{},'feature_scores':{},'unknown_features':[]}
    if enabled is not True:
        return result
    out=dict(result,status='UNKNOWN_INPUT')
    if not _identity(candidate):
        return out
    gate=candidate.get('final_native_gate')
    if (not _bound(gate,candidate) or gate.get('status') not in ('FINAL_NATIVE_PASS','FINAL_NATIVE_BLOCK')
            or gate['source_build_sha']!=candidate['entry_build_sha']
            or gate['effective_ms']!=candidate['decision_ms'] or gate['known_ms']!=candidate['decision_ms']):
        return dict(out,status='UNKNOWN_NATIVE_GATE',unknown_features=list(FEATURES))
    if gate['status']=='FINAL_NATIVE_BLOCK':
        return dict(out,status='BLOCKED_NATIVE_GATE')
    feats=candidate.get('features')
    if not isinstance(feats,dict):
        return dict(out,status='MISSING_EVIDENCE',unknown_features=list(FEATURES))
    evidence_groups={}
    unknown=[]; known={}; groups={}; dependent=False
    for group,(weight,names) in GROUPS.items():
        for name in names:
            w=feats.get(name)
            if (not _bound(w,candidate) or w.get('status')!='VERIFIED_PREDECISION'
                    or not _sha(w.get('evidence_id'))
                    or (name in STATISTICAL and not _statistical(w))):
                unknown.append(name)
                continue
            v=_feature(name,w.get('value'))
            if v is None:
                unknown.append(name)
                continue
            # One evidence identity cannot independently support two groups.
            # Inside a group min aggregation never rewards duplicates.
            prior=evidence_groups.setdefault(w['evidence_id'],group)
            dependent=dependent or prior!=group
            known[name]=round(v,8)
        if all(name in known for name in names):
            groups[group]=round(weight*min(known[name] for name in names),8)
    result=dict(out,feature_scores=known,group_scores=groups,unknown_features=unknown)
    if dependent:
        return dict(result,status='DEPENDENT_EVIDENCE')
    if unknown:
        return dict(result,status='MISSING_EVIDENCE')
    value=round(math.fsum(groups.values()),8)
    return dict(result,status='HYPOTHESIS_SCORE',score=value,grade=_grade(value))


def _realized(row, candidate, asof):
    if (not _bound(row,candidate,future=True) or row.get('status')!='NATIVE_PAPER_CLOSED_NET'
            or row.get('closure_policy_sha256')!=candidate['policy_sha256']
            or row.get('fill_status')!='NATIVE_PAPER_FILL' or row.get('costs_complete') is not True
            or not _stamp(row.get('opened_ms')) or not _stamp(row.get('closed_ms'))
            or not candidate['decision_ms']<=row['opened_ms']<=row['closed_ms']<=row['known_ms']<=asof
            or row['effective_ms']!=row['closed_ms'] or not _finite(row.get('net_usdt'))):
        return None
    baseline=candidate.get('baseline_rank')
    baseline_score=(float(baseline['value']) if _bound(baseline,candidate)
                    and baseline.get('status')=='VERIFIED_NATIVE_RANK'
                    and baseline.get('kind')=='HIGHER_IS_BETTER_NATIVE_RANK_SCORE'
                    and _finite(baseline.get('value')) else None)
    costs=row.get('roundtrip_cost_usdt')
    return dict(net=float(row['net_usdt']),known=row['known_ms'],closed=row['closed_ms'],
                baseline_score=baseline_score,
                costs=float(costs) if _finite(costs) and costs>=0 else None)


def _corr(a,b):
    if len(a)<2 or len(set(a))<2 or len(set(b))<2:
        return None
    from scipy.stats import spearmanr
    x=float(spearmanr(a,b).statistic)
    return x if math.isfinite(x) else None


def _closed_metrics(rows, extra_cost_multiplier=0.):
    # Net metrics count actual individual closures; drawdown uses known
    # closure-time batches rather than inventing an intra-timestamp ordering
    # or using the earlier decision order of overlapping trades.
    from research.quality import realized_metrics
    ordered=sorted(rows,key=lambda r:(r['closed'],r['event']))
    cashflow=[r['net']-(extra_cost_multiplier*r['costs'] if extra_cost_multiplier else 0.)
              for r in ordered]
    batches=defaultdict(list)
    for row,value in zip(ordered,cashflow):
        batches[row['closed']].append(value)
    result=realized_metrics(cashflow)
    batch_values=[math.fsum(values) for _,values in sorted(batches.items())]
    result['realized_max_drawdown_usdt']=realized_metrics(batch_values)['realized_max_drawdown_usdt']
    result['drawdown_basis']='CLOSED_TIMESTAMP_BATCH'
    return result


def evaluate(pairs, *, asof_ms, enabled=False):
    """Evaluate only a frozen, actual cost-complete closed PAPER cohort.

    This is conditional association, not counterfactual P&L, an optimization
    or a policy selection. No thresholds are fit. Missing/unfilled/chart
    outcomes are never treated as losses, wins or known fill-rate.
    """
    out={'version':VERSION,'status':'OFF','net_effect':'UNKNOWN','p_fill':'UNKNOWN',
         'conditional_closed_only':True,'promotion_evidence':False}
    if enabled is not True:
        return out
    out['status']='UNKNOWN_INPUT'
    if not _stamp(asof_ms) or not isinstance(pairs,list) or len(pairs)>MAX_ROWS:
        return out
    # Freeze the event/decision-time roster BEFORE examining any outcome or
    # feature completeness. Conflicting variants remain in the roster at
    # their earliest *candidate* decision, but never become scored labels.
    roster={}; unique={}; conflicts=set(); invalid=0; duplicate=0
    claims=defaultdict(set); cohorts=set()
    for item in pairs:
        c=item.get('candidate') if isinstance(item,dict) else None
        if not _identity(c) or c['decision_ms']>asof_ms:
            invalid+=1
            continue
        cohorts.add(_cohort(c))
        k=c['event_key']; decision=c['decision_ms']
        if k in roster:
            duplicate+=1
            roster[k]=min(roster[k],decision)
        else:
            roster[k]=decision
        try:
            canonical=json.dumps(c,sort_keys=True,allow_nan=False,separators=(',',':'))
            if len(canonical)>65536:
                raise ValueError('oversized witness')
        except (TypeError,ValueError,OverflowError):
            conflicts.add(k)
            continue
        if k in unique:
            if canonical!=unique[k][0]:
                conflicts.add(k)
            unique[k][2].append(item.get('outcome'))
        else:
            unique[k]=[canonical,c,[item.get('outcome')]]
        # One immutable native source locator must not identify two different
        # event-level receipts, even if event/variant fields were relabelled.
        # A shared candle/indicator may legitimately inform several events;
        # this disjointness is for event-specific gate and outcome receipts.
        for role,w in (('GATE',c.get('final_native_gate')),('OUTCOME',item.get('outcome'))):
            if _bound(w,c,future=role=='OUTCOME') and w['known_ms']<=asof_ms:
                claims[w['evidence_id']].add((k,role))
    if len(cohorts)>1:
        return dict(out,status='MIXED_COHORT',cohort_n=len(cohorts),input_n=len(pairs),
                    invalid_n=invalid,unique_event_n=len(roster))
    collisions={k for owners in claims.values() if len(owners)>1 for k,_ in owners}
    times=sorted(set(roster.values()))
    start_val=times[int(len(times)*.6)] if len(times)>=3 else None
    start_test=times[int(len(times)*.8)] if len(times)>=3 else None
    split_for=lambda t:('UNSPLIT' if start_val is None else
                        'TRAIN' if t<start_val else 'VALID' if t<start_test else 'TEST')
    roster_split=Counter(split_for(t) for t in roster.values())
    unknown_split={key:Counter() for key in ('TRAIN','VALID','TEST','UNSPLIT')}
    observations=[]; reasons=Counter()
    def reject(k,reason,*,count=True):
        unknown_split[split_for(roster[k])][reason]+=1
        if count:reasons[reason]+=1
    for k in roster:
        if k in conflicts:
            reject(k,'CONFLICT_EVENT',count=False)
            continue
        if k in collisions:
            reject(k,'RECEIPT_IDENTITY_COLLISION')
            continue
        _,c,labels=unique[k]
        s=score(c,enabled=True)
        if s['status']!='HYPOTHESIS_SCORE':
            reject(k,s['status'])
            continue
        # Append-only point-in-time: future outcomes do not overwrite a
        # prior known terminal; no outcome completeness affects the split.
        # Prior unfilled/unavailable statuses are not a competing closure.
        terminal_claims={}
        for label in labels:
            if (not isinstance(label,dict) or label.get('status')!='NATIVE_PAPER_CLOSED_NET'
                    or not _stamp(label.get('known_ms')) or label['known_ms']>asof_ms):
                continue
            try:
                digest=json.dumps(label,sort_keys=True,allow_nan=False,separators=(',',':'))
                if len(digest)>65536:
                    raise ValueError('oversized terminal')
            except (TypeError,ValueError,OverflowError):
                digest='INVALID_TERMINAL'
                label=None
            terminal_claims[digest]=label
        if len(terminal_claims)>1:
            conflicts.add(k)
            reject(k,'CONFLICT_TERMINAL',count=False)
            continue
        label=_realized(next(iter(terminal_claims.values()),None),c,asof_ms)
        if label is None:
            reject(k,'UNKNOWN_NATIVE_CLOSED_NET')
            continue
        observations.append(dict(score=s['score'],grade=s['grade'],groups=s['group_scores'],
                                 decision=c['decision_ms'],event=k,**label))
    observations.sort(key=lambda r:(r['decision'],r['event']))
    out.update(input_n=len(pairs),unique_event_n=len(roster),invalid_n=invalid,
               duplicate_n=duplicate,conflict_n=len(conflicts),receipt_collision_event_n=len(collisions),
               reason_counts=dict(reasons),evaluated_closed_n=len(observations),
               roster_split_counts=dict(roster_split))
    if start_val is None:
        return dict(out,status='INSUFFICIENT_NATIVE_CLOSED_COHORT',
                    unknown_by_split={k:dict(v) for k,v in unknown_split.items()})
    train=[r for r in observations if r['decision']<start_val and r['known']<start_val]
    valid=[r for r in observations if start_val<=r['decision']<start_test and r['known']<start_test]
    test=[r for r in observations if r['decision']>=start_test]
    for r in observations:
        if (r['decision']<start_val<=r['known']
                or start_val<=r['decision']<start_test<=r['known']):
            unknown_split[split_for(r['decision'])]['PURGED_IMMATURE_LABEL']+=1
    blocks=defaultdict(list)
    for row in test:
        blocks[row['decision']//DAY_MS].append(row['net'])
    counts=[len(train),len(valid),len(test)]
    out.update(split_counts=counts,purged_n=len(observations)-sum(counts),
               validation_start_ms=start_val,holdout_start_ms=start_test,test_day_blocks=len(blocks),
               unknown_by_split={k:dict(v) for k,v in unknown_split.items()})
    if len(observations)<MIN_TRAIN+MIN_VALID+MIN_TEST:
        return dict(out,status='INSUFFICIENT_NATIVE_CLOSED_COHORT')
    if any(n<minimum for n,minimum in zip(counts,(MIN_TRAIN,MIN_VALID,MIN_TEST))) or len(blocks)<MIN_TEST_DAY_BLOCKS:
        return dict(out,status='INSUFFICIENT_PURGED_TIME_BLOCKS')
    train_net=[r['net'] for r in train]
    groups=list(GROUPS)
    correlations=[]
    for i,a in enumerate(groups):
        for b in groups[i+1:]:
            corr=_corr([r['groups'][a] for r in train],[r['groups'][b] for r in train])
            correlations.append(dict(a=a,b=b,rho=corr,possible_overlap=abs(corr)>=.7 if corr is not None else None))
    # Ablation is descriptive only on TRAIN, weights stay frozen before OOS.
    ablation={}
    for group in groups:
        weight=GROUPS[group][0]
        ablation[group]=_corr([(r['score']-r['groups'][group])*100/(100-weight) for r in train],train_net)
    by_grade={}
    for grade in ('A+','A','B','C','D'):
        cohort=[r for r in test if r['grade']==grade]
        # No small-cell actionable statistic.
        by_grade[grade]={'n':len(cohort),'status':'DESCRIPTIVE' if len(cohort)>=30 else 'INSUFFICIENT',
                         'metrics':_closed_metrics(cohort) if len(cohort)>=30 else None}
    test_net=[r['net'] for r in test]
    baseline_n=sum(r['baseline_score'] is not None for r in test)
    baseline_corr=(_corr([r['baseline_score'] for r in test],test_net)
                   if baseline_n==len(test) else None)
    # Bootstrap complete time blocks, not individual correlated trades.
    import random
    randomizer=random.Random(SEED)
    values=list(blocks.values())
    estimates=[]
    for _ in range(BOOTSTRAPS):
        sample=[r for _ in values for r in randomizer.choice(values)]
        estimates.append(math.fsum(sample)/len(sample))
    estimates.sort()
    stress={}
    if all(r['costs'] is not None for r in test):
        for multiplier in (.5,1.):
            stress[str(multiplier)]=_closed_metrics(test,multiplier)
    return dict(out,status='CONDITIONAL_NATIVE_ASSOCIATION',train_group_correlations=correlations,
                train_full_rank_rho=_corr([r['score'] for r in train],train_net),train_group_ablation_rho=ablation,
                validation_rank_rho=_corr([r['score'] for r in valid],[r['net'] for r in valid]),
                holdout_rank_rho=_corr([r['score'] for r in test],test_net),
                holdout_paper_baseline_rank_rho=baseline_corr,holdout_baseline_rank_n=baseline_n,
                holdout_actual_closed_metrics=_closed_metrics(test),holdout_grade_metrics=by_grade,
                holdout_expectancy_block_bootstrap_95=[estimates[25],estimates[974]],
                cost_stress_scenarios=stress or 'UNKNOWN')
