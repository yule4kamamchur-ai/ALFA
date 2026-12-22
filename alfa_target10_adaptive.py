"""Candidate-level PAPER planning experiment. No orders, no mutable trading state.

Exact retained baseline PAPER cohorts, strict observed labels, and cost stress.
Descriptive estimates are NOT calibrated probabilities or promotion evidence.
The planner examines only candidates that passed the existing trading gates.
"""
from collections import Counter
from copy import deepcopy
from math import ceil, isfinite, log, sqrt
import os
from hashlib import sha256

VERSION='TARGET10_ADAPTIVE_V1'
OBS='alfa_target10_adaptive_observation'
COHORT='alfa_target10_adaptive_cohort'
TERMINAL='alfa_target10_adaptive_terminal'
COHORT_POLICY='ALFA_ADAPTIVE_BASELINE_LIFECYCLE_20261221_V1'
POLICY_FLAGS=('BZU_V171_ASSET_DNA','BZU_V1713_RETENTION','BZU_V1715_POSITION_INTELLIGENCE','BZU_V172_LOCAL_EXIT_MODE','BZU_V172_1R_BE_LIVE','BZU_V175_BTC_IMPULSE','BZU_V174_GEOMETRY_TREND','BZU_V173_QUALITY','ALFA_ALT_TREND_PAPER_PILOT','BZU_SIDE_HEAT','BZU_SIDE_HEAT_STEPS','MEXC_TAKER_FEE_RATE','MEXC_MAKER_FEE_RATE','MEXC_SLIPPAGE_RATE')
DAY=86400000
STEP=900000
MIN_LABELS=30
MIN_DAYS=7
MAX_CANDIDATES=12
EXTRA_COST_PER_SIDE=.0005  # additional 10 bps round-trip stress, not observed depth
CORR_WEIGHT=.25  # fixed research score penalty, not a cost or risk limit


def enabled():
    return os.getenv('ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE','false').lower()=='true'


def number(x):
    return type(x) in (int,float) and isfinite(x)


def fingerprint():
    # Bump COHORT_POLICY on any admission, execution-cost or lifecycle change.
    # Freeze the flags at admission AND terminal observation.
    return COHORT_POLICY+':'+sha256('|'.join(k+'='+str(os.getenv(k,'')) for k in POLICY_FLAGS).encode()).hexdigest()


def capture(c,book,cap,now):
    """Freeze baseline-only metadata on an actually placed order; no private rejected candidates."""
    from mexc_profit_v168 import budget, reservations, risk_slots, target10_enabled
    from alfa_target10 import marked
    from alfa_target10_shadow import current_policy
    private=current_policy()
    if private not in (None,'A'):return None
    if not enabled() or target10_enabled() or marked(c) or not c.get('v168'):return None
    try:
        cap=cap or budget(book);used,nom,margin=reservations(book,now);slots=risk_slots(book,now,cap)
        z=c['sizing'];spec=c['contract_spec']
        if not all(number(x) for x in (used,nom,margin,cap['deposit_usdt'])):return None
        def numeric_fields(row,keys):
            return {k:float(row[k]) if row.get(k) is not None and number(float(row[k])) else None for k in keys}
        return dict(policy=fingerprint(),decision_ts=now,source='SHADOW_BASELINE_ADMISSION' if private=='A' else 'ACTUAL_BASELINE_PAPER_ADMISSION',
                    entry=c['entry'],initial_stop=c['stop'],tp=c['tp'],contracts=z['contracts'],
                    order_type=c['order_type'],contract_spec=numeric_fields(spec,('contractSize','volUnit','minVol','maxVol','maxLeverage')),
                    planned_loss_usdt=z['portfolio_reserved_risk_usd'],planned_net_tp_usdt=z['v168_net_tp_usd'],
                    side_heat_mult=z.get('side_heat_mult'),available_collateral_usdt=cap['deposit_usdt']-margin,
                    reserved_risk_usdt=used,reserved_notional_usdt=nom,free_slots=slots['free_slots'],
                    cost_model=numeric_fields(c,('fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','funding_rate')))
    except Exception:return None


def key(c):
    return tuple(c.get(k) for k in ('symbol','signal_id','v167_route','model_schema','side','order_type','entry','stop','tp'))


def evidence(c,history,now,*,shadow=False):
    """Conditional strictly observable closed outcomes, never V171 placeholder forecasts.

    LIMIT selection/fill probability is not identified by these retained closes.
    In runner trades a low recorded peak cannot prove failure to reach target
    intra-exit bar; only explicit positive confirmation is counted.
    """
    from mexc_profit_v168 import GOOD_FUND
    from alfa_target10 import marked
    from mexc_rehabilitation_v180 import marker as rehab_marker
    out=dict(status='INSUFFICIENT_LABELS',n=0,days=0,tp_confirmed=0,tp_unknown=0,
             tp_reach_range=None,p_target_calibrated=None,mean_net_r=None,stress_mean_r=None)
    if c.get('order_type')!='MARKET':
        return {**out,'status':'LIMIT_FILL_NOT_IDENTIFIED'}
    fields=('symbol','side','v167_route','model_schema','alpha_exit_policy','alpha_profile','regime')
    if any(c.get(k) is None for k in fields) or not number(c.get('rr')) or c['rr']<=0:
        return {**out,'status':'COHORT_UNKNOWN'}
    source='SHADOW_BASELINE_ADMISSION' if shadow else 'ACTUAL_BASELINE_PAPER_ADMISSION'
    rows={}; conflict=set()
    for h in history:
        if not all(h.get(k)==c[k] for k in fields) or h.get('route')!='MARKET':continue
        if bool(h.get('v171_runner'))!=bool(c.get('v171_runner')):continue
        if marked(h) or rehab_marker(h) or h.get('source') not in (None,source) or h.get('close_origin')!='BOT' or h.get('quality')!='OBSERVED_M1' or h.get('cost_status')!=GOOD_FUND or h.get('tp1_hit'):continue
        receipt=h.get(COHORT);terminal=h.get(TERMINAL);policy=fingerprint()
        if not isinstance(receipt,dict) or not isinstance(terminal,dict):continue
        if receipt.get('source')!=source or receipt.get('policy')!=policy or terminal.get('policy')!=policy:continue
        if not all(receipt.get(k)==h.get(k) and h.get(k) is not None for k in ('entry','initial_stop','tp','contracts')):continue
        if receipt.get('order_type')!='MARKET' or receipt.get('decision_ts')!=h.get('placed_ts'):continue
        start,end=h.get('placed_ts'),h.get('closed_ts')
        opened=h.get('opened_ts')
        available=terminal.get('label_known_ts')
        if not all(type(t) is int for t in (start,opened,end,available)) or not start<=opened<end<=available<now or now-end>21*DAY:continue
        e,sl,tp,x,r=(h.get(k) for k in ('entry','initial_stop','tp','exit','net_r'))
        if not all(number(v) for v in (e,sl,tp,x,r)) or min(e,sl,tp,x)<=0:continue
        side=c['side'];d=side*(e-sl)
        if d<=0:continue
        rr=side*(tp-e)/d
        if rr<=0 or abs(rr-c['rr'])>max(.25,.15*c['rr']):continue
        # Use realized net R after recorded costs/funding, then stress extra costs.
        stress=r-EXTRA_COST_PER_SIDE*(e+x)/d
        if not number(stress):continue
        # A hit is not the same as a profitable close. Runner exit-bar negatives unknown.
        runner=h.get('v1713_runner_state') or {}
        hit=h.get('reason')=='TAKE_PROFIT' or (isinstance(runner,dict) and runner.get('initial_target_reached') is True)
        peak=h.get('peak_r')
        if h.get('v171_runner') and number(peak) and peak>rr+.00005:hit=True
        tp_label=True if hit else None if h.get('v171_runner') else False
        event=h.get('signal_event_key') or h.get('trade_id')
        if not isinstance(event,str) or not event:continue
        row=(start,end,r,stress,tp_label)
        if event in rows and rows[event]!=row:conflict.add(event)
        rows[event]=row
    vals=[v for k,v in sorted(rows.items()) if k not in conflict]
    n=len(vals);days=len({v[0]//DAY for v in vals})
    hits=sum(v[4] is True for v in vals);unknown=sum(v[4] is None for v in vals)
    out.update(n=n,days=days,tp_confirmed=hits,tp_unknown=unknown,
               tp_reach_range=[hits/n,(hits+unknown)/n] if n else None)
    if n<MIN_LABELS or days<MIN_DAYS:return out
    base=sum(v[2] for v in vals)/n;stress=sum(v[3] for v in vals)/n
    if not all(number(x) for x in (base,stress)):return {**out,'status':'NONFINITE_EVIDENCE'}
    return {**out,'status':'DESCRIPTIVE_POSITIVE' if stress>0 else 'NONPOSITIVE_STRESSED_EDGE',
            'mean_net_r':base,'stress_mean_r':stress}


def signed_correlation(a,b,now,side_a,side_b):
    """32 aligned close-to-close M15 log returns, no missing/partial/stale candles."""
    if type(now) is not int or side_a not in (-1,1) or side_b not in (-1,1):return None
    latest=now//STEP*STEP-STEP
    required=[latest-i*STEP for i in range(32,-1,-1)]
    def returns(bars):
        m={}
        for bar in bars or ():
            if type(bar.ts) is not int or bar.ts<required[0] or bar.ts>latest:continue
            if bar.ts in m or not number(bar.close) or bar.close<=0:return None
            m[bar.ts]=bar.close
        if any(t not in m for t in required):return None
        return [log(m[v])-log(m[u]) for u,v in zip(required,required[1:])]
    try:
        x,y=returns(a),returns(b)
        if x is None or y is None:return None
        mx,my=sum(x)/len(x),sum(y)/len(y)
        x=[v-mx for v in x];y=[v-my for v in y]
        den=sqrt(sum(v*v for v in x)*sum(v*v for v in y))
        if den<=1e-20:return None
        return max(-1.,min(1.,side_a*side_b*sum(u*v for u,v in zip(x,y))/den))
    except (TypeError,AttributeError,ValueError,OverflowError):return None


def _choices(c,b,p):
    """Min >=10 and max funded sizes; neither below baseline same-book quantity."""
    cap=p.budget(b)
    base=p.size(deepcopy(c),b,cap,target10_override=False)
    alt=p.size(deepcopy(c),b,cap,target10_override=True)
    if not base or not alt:return [],'TARGET10_UNAVAILABLE'
    maximum=alt['contracts'];minimum=base['contracts']
    if maximum<minimum:return [],'BELOW_BASELINE_SIZE'
    per=alt['v168_net_tp_usd']/maximum;step=alt['contract_step']
    want=max(minimum,ceil(p.TARGET10_NET_TP/per/step)*step)
    sizes=[alt]
    if want<maximum:
        small=p.size(deepcopy(c),b,cap,target10_override=True,target10_contract_cap=want)
        if small is None and want+step<maximum:
            small=p.size(deepcopy(c),b,cap,target10_override=True,target10_contract_cap=want+step)
        if small and minimum<=small['contracts']<maximum:sizes.append(small)
    return [(z,minimum,maximum) for z in sizes],'SIZED'


def _reserve(b,c,z,p,now):
    # Only a new top-level dictionary and fresh position; the ledger is read-only.
    # PENDING_LIMIT reserves the same initial risk, collateral, notional and slot
    # as a fresh MARKET nomination without changing lifecycle or fake-filling it.
    return {**b,p.slot(c['symbol'])+'_active':{**deepcopy(c),'sizing':deepcopy(z),
            'phase':'PENDING_LIMIT','opened_ts':None,'placed_ts':now,'initial_stop':c['stop'],'pnl_usd':0.}}


def _risk_score(c,z,b,bars,p,now):
    penalty=0.;n=0
    for a in p.positions(b):
        rho=signed_correlation(bars.get(c['symbol']),bars.get(a['symbol']),now,c['side'],a.get('side'))
        if rho is None:return None
        loss=(a.get('sizing') or {}).get('portfolio_reserved_risk_usd')
        if not number(loss) or loss<0:return None
        penalty+=CORR_WEIGHT*max(0.,rho)*min(loss,z['portfolio_reserved_risk_usd']);n+=1
    return penalty,n


def plan(pool,book,history,bars,now,*,shadow=False,choice_gate=None):
    """Bounded enumeration of up to two sequential nominations, on one pre-gate portfolio.

    Uses size() for every reservation. Composite score is stressed conditional
    EV minus a fixed non-economic correlation penalty; this is not a profit forecast.
    Unknown cohort/correlation => abstain, never estimate a zero or bypass gates.
    Only aggregates may be published; picks remain transient in process.
    """
    import mexc_profit_v168 as p
    report=dict(version=VERSION,mode='INDEPENDENT_SHADOW_GATED_POOL' if shadow else 'PASSIVE_FINAL_ELIGIBLE_POOL',asof_ts=now,
                primary_enabled=False,promotion_evidence=False,eligible_candidates=len(pool),
                evidence_status={},proposed_slots=0,proposed_reserved_risk_usdt=None,
                proposed_collateral_usdt=None,proposed_stressed_ev_usdt=None,
                proposed_composite_score=None,proposed_tp_usdt=None,
                candidate_limit=MAX_CANDIDATES,status='NO_ELIGIBLE_CANDIDATES')
    def result(picks=()):return {'picks':list(picks),'report':report}
    if not enabled():report['status']='DISABLED';return result()
    if p.target10_enabled():report['status']='PRIMARY_TARGET10_INCOMPATIBLE';return result()
    if p.is_quiet_hours(now):report['status']='QUIET_HOURS';return result()
    if book.get('_v168_asof')!=now:report['status']='ASOF_MISMATCH';return result()
    free=p.risk_slots(book,now,p.budget(book))['free_slots']
    report['free_slots']=free
    if not free:report['status']='NO_FREE_SLOT_REPLACEMENT_NOT_MODELED';return result()
    counts=Counter();known=[]
    # Baseline rank supplies deterministic structural-quality ordering. It
    # is not interpreted as a probability. Only gated READY candidates qualify.
    for c in p.ranked_candidates(pool):
        ev=evidence(c,history,now,shadow=shadow);counts[ev['status']]+=1
        if ev['status']=='DESCRIPTIVE_POSITIVE':known.append((c,ev))
    report['evidence_status']=dict(counts)
    report['positive_evidence_candidates']=len(known)
    report['evaluated_candidates']=min(len(known),MAX_CANDIDATES)
    report['candidate_truncated']=len(known)>MAX_CANDIDATES
    if not known:report['status']='NO_POSITIVE_OBSERVED_COHORT' if pool else 'NO_ELIGIBLE_CANDIDATES';return result()
    # Freeze candidate order before any proposal. Unknowns not replaced by heuristics.
    known=known[:MAX_CANDIDATES];best=(0.,0.,0.);winner=[];winner_book=book
    _,_,initial_margin=p.reservations(book,now)
    unknowns=0
    def search(b,picks,score,ev_total):
        nonlocal best,winner,winner_book,unknowns
        if picks:
            _,_,m=p.reservations(b,now)
            metric=(score,-m,ev_total)
            if metric>best:best=metric;winner=list(picks);winner_book=b
        if len(picks)>=min(2,free):return
        for c,ev in known:
            if any(q['candidate']['symbol']==c['symbol'] for q in picks):continue
            choices,_=_choices(c,b,p)
            for z,lo,hi in choices:
                if choice_gate is not None and not choice_gate(c,z,b,p,now):continue
                corr=_risk_score(c,z,b,bars,p,now)
                if corr is None:unknowns+=1;continue
                penalty,n=corr
                stress=ev['stress_mean_r']*z['risk_usd']
                if not number(stress) or stress-penalty<=0:continue
                trial=_reserve(b,c,z,p,now)
                cap=p.budget(trial);used,nom,margin=p.reservations(trial,now)
                if (p.risk_slots(trial,now,cap)['unprotected_count']>p.MAX_UNPROTECTED or used>cap['risk_usd']+1e-8
                    or nom>cap['notional_usd']+1e-8 or margin>cap['deposit_usdt']+1e-8):continue
                q=dict(candidate=c,sizing=z,baseline_contracts=lo,max_contracts=hi,evidence=ev,stress_ev=stress,correlation_penalty=penalty)
                search(trial,picks+[q],score+stress-penalty,ev_total+stress)
    search(book,[],0.,0.)
    report['unknown_correlation_scenarios']=unknowns
    if not winner:report['status']='NO_FEASIBLE_POSITIVE_PLAN';return result()
    _,_,final_margin=p.reservations(winner_book,now)
    report.update(status='EXPLORATORY_PLAN_NOT_VALIDATED',proposed_slots=len(winner),
                  proposed_reserved_risk_usdt=round(sum(q['sizing']['portfolio_reserved_risk_usd'] for q in winner),6),
                  proposed_collateral_usdt=round(final_margin-initial_margin,6),
                  proposed_stressed_ev_usdt=round(best[2],6),proposed_composite_score=round(best[0],6),
                  proposed_tp_usdt=round(sum(q['sizing']['v168_net_tp_usd'] for q in winner),6))
    return result(winner)


def attach(plan_result,selected,book):
    """Store only actual PAPER admissions that exactly match a proposed plan."""
    import mexc_profit_v168 as p
    matched=0
    # Only the identical prefix has a comparable admission context. If the
    # first size differs, the second hypothetical reservation no longer
    # matches the actual portfolio; do not label the second as comparable.
    for c,q in zip(selected,plan_result['picks']):
        if key(c)!=key(q['candidate']):break
        a=book.get(p.slot(c['symbol'])+'_active')
        if not a or key(a)!=key(c):break
        z=q['sizing'];b=a.get('sizing') or {}
        a[OBS]=dict(version=VERSION,scope='MATCHED_BASELINE_ADMISSION_ONLY',
                    entry=c['entry'],initial_stop=c['stop'],tp=c['tp'],baseline_contracts=b.get('contracts'),
                    contracts=z['contracts'],risk_usd=z['risk_usd'],net_tp_usd=z['v168_net_tp_usd'])
        matched+=1
        if b.get('contracts')!=z.get('contracts'):break
    return {**plan_result['report'],'baseline_selected':len(selected),'matched_selected':matched}


def matched_summary(history,active,unfilled):
    """Same-path readback only, never a re-ranked portfolio backtest."""
    rows=[h for h in history if isinstance(h.get(OBS),dict)]
    pairs={}
    conflicts=set()
    for h in rows:
        o=h[OBS]
        if o.get('version')!=VERSION or h.get('quality')!='OBSERVED_M1' or h.get('cost_status')!='FUNDING_SETTLED_RATE_MARK_PROXY' or h.get('close_origin')!='BOT' or h.get('tp1_hit'):continue
        if not all(h.get(k)==o.get(k) and h.get(k) is not None for k in ('entry','initial_stop','tp')) or h.get('contracts')!=o.get('baseline_contracts'):continue
        if not all(number(v) for v in (h.get('net_r'),h.get('net_usd'),o.get('risk_usd'))) or o['risk_usd']<=0:continue
        t=h.get(TERMINAL) or {};cohort=h.get(COHORT) or {}
        if not all(type(v) is int for v in (h.get('placed_ts'),h.get('opened_ts'),h.get('closed_ts'),t.get('label_known_ts'))):continue
        if not h['placed_ts']<=h['opened_ts']<h['closed_ts']<=t['label_known_ts'] or cohort.get('policy')!=t.get('policy'):continue
        event=(h.get('symbol'),h.get('signal_event_key') or h.get('trade_id'))
        if not all(isinstance(k,str) and k for k in event):continue
        v=(h['net_usd'],h['net_r']*o['risk_usd'])
        if event in pairs and pairs[event]!=v:conflicts.add(event)
        pairs[event]=v
    pairs=[v for k,v in pairs.items() if k not in conflicts]
    return dict(retained_history_only=True,matched_closed=len(rows),comparable_closed=len(pairs),
                matched_open=sum(isinstance(a.get(OBS),dict) for a in active),
                matched_unfilled=sum(isinstance(h.get(OBS),dict) for h in unfilled),
                actual_net_usdt=sum(a for a,b in pairs) if pairs else None,
                hypothetical_same_path_net_usdt=sum(b for a,b in pairs) if pairs else None,
                promotion_evidence=False)

def cohort_summary(history,active,unfilled):
    def recorded(rows):return [h for h in rows if isinstance(h.get(COHORT),dict)]
    h=recorded(history);a=recorded(active);u=recorded(unfilled)
    return dict(retained_history_only=True,closed=len(h),open=len(a),unfilled=len(u),
                strict_current_market_closed=sum(r.get('route')=='MARKET' and r.get('quality')=='OBSERVED_M1'
                    and r.get('cost_status')=='FUNDING_SETTLED_RATE_MARK_PROXY' and r.get('close_origin')=='BOT'
                    and r[COHORT].get('policy')==fingerprint() and (r.get(TERMINAL) or {}).get('policy')==fingerprint() for r in h))
