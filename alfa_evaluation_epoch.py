"""Additive PAPER reporting epoch. Never changes canonical trading capital or history.

The caller owns manual authorization, the admission drain and flat verification.
This observer keeps only a compact baseline, cumulative metrics and the last
native close ordinal/digest. No raw history copy, exchange I/O or trading gate.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re

KEY='alfa_evaluation_epoch'
VERSION='ALFA_EVALUATION_EPOCH_V1'
PLAN_VERSION='ALFA_INITIAL_RR_PLAN_V1'
BUCKETS=('GROSS_LT2','GROSS_2_TO_LT3','GROSS_3_TO_5','GROSS_GT5','UNKNOWN')
ORIGINS=('BOT','MANUAL','UNKNOWN')
TOTAL_FIELDS=('trades','wins','net_usd','gross_profit','gross_loss')
PLAN_FIELDS=('planned_net_rr','planned_gross_rr','planned_net_tp','planned_loss',
             'planned_loss_cost','planned_tp_cost')


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def _count(x):
    return type(x) is int and x>=0


def _timestamp(x):
    return type(x) is int and x>0


def _near(a,b):
    return _number(a) and _number(b) and math.isclose(a,b,rel_tol=0.,abs_tol=1e-7)


def _money(x,positive=False):
    return float(x) if _number(x) and (x>0 if positive else x>=0) else None


def _totals(value):
    if not isinstance(value,dict):
        raise ValueError('canonical totals missing')
    t={k:value.get(k) for k in TOTAL_FIELDS}
    if (not _count(t['trades']) or not _count(t['wins']) or t['wins']>t['trades']
            or not all(_number(t[k]) for k in ('net_usd','gross_profit','gross_loss'))
            or min(t['gross_profit'],t['gross_loss'])<0
            or not _near(t['net_usd'],t['gross_profit']-t['gross_loss'])):
        raise ValueError('canonical totals invalid')
    return t


def _empty(plan=False):
    row=dict(trades=0,wins=0,losses=0,net_usd=0.,gross_profit=0.,gross_loss=0.)
    if plan:
        for f in PLAN_FIELDS:
            row[f+'_n']=0
            row[f+'_sum']=0.
    return row


def _append(row,net):
    row['trades']+=1
    row['wins']+=int(net>0)
    row['losses']+=int(net<0)
    row['net_usd']+=net
    row['gross_profit']+=max(net,0.)
    row['gross_loss']+=max(-net,0.)


def _public(row,plan=False):
    out={k:row[k] for k in ('trades','wins','losses','net_usd','gross_profit','gross_loss')}
    out.update(wr_pct=100*row['wins']/row['trades'] if row['trades'] else None,
               pf=row['gross_profit']/row['gross_loss'] if row['gross_loss']>0 else None)
    if plan:
        for f in PLAN_FIELDS:
            n=row[f+'_n'];val=row[f+'_sum']
            out[f+'_n']=n
            if f.endswith('_rr'):
                out[f+'_mean']=val/n if n else None
            else:
                out[f+'_sum_usdt']=val if n else None
    return out


def _geometry(side,entry,stop,tp):
    """Decimal string operands retain tick-level boundary without display rounding."""
    if type(side) is not int or side not in (-1,1) or not all(_number(x) and x>0 for x in (entry,stop,tp)):
        return None,'UNKNOWN'
    try:
        e,sl,t=map(lambda x:Decimal(str(x)),(entry,stop,tp))
        d=side*(e-sl);g=side*(t-e)
        if min(d,g)<=0:
            return None,'UNKNOWN'
        ratio=g/d;rr=float(ratio)
        if not math.isfinite(rr) or rr<=0:
            return None,'UNKNOWN'
        # Compare exact decimal distances, not a rounded ratio at boundaries.
        bucket=('GROSS_LT2' if g<2*d else 'GROSS_2_TO_LT3' if g<3*d else
                'GROSS_3_TO_5' if g<=5*d else 'GROSS_GT5')
        return rr,bucket
    except (InvalidOperation,ValueError,OverflowError,ZeroDivisionError):
        return None,'UNKNOWN'


def rr_plan(active):
    """Freeze a sanitized initial geometry/sizing receipt at native admission only."""
    if not isinstance(active,dict):
        active={}
    side=active.get('side');entry=active.get('entry');stop=active.get('initial_stop');tp=active.get('tp')
    rr,bucket=_geometry(side,entry,stop,tp)
    sizing=active.get('sizing')
    if not isinstance(sizing,dict):sizing={}
    # A supplied native initial liquidation proof must agree with the creation
    # geometry; a moved or mismatched proof is never reconstructed as a plan.
    proof=sizing.get('primary_liquidation_proof')
    if isinstance(proof,dict) and any(proof.get(k)!=v for k,v in
            (('side',side),('entry',entry),('initial_stop',stop),('original_tp',tp))):
        rr,bucket=None,'UNKNOWN'
    if rr is None:side=entry=stop=tp=None
    loss=_money(sizing.get('portfolio_reserved_risk_usd'),positive=True)
    net_tp=_money(sizing.get('v168_net_tp_usd'),positive=True)
    net_rr=_money(sizing.get('v168_net_rr_usd'),positive=True)
    if net_rr is not None and loss is not None and net_tp is not None and not _near(net_rr,net_tp/loss):
        # Keep the explicitly stored net figure only when its complete native
        # sizing witness reconciles. Unknown never becomes zero or a gate.
        net_rr=None
    return dict(version=PLAN_VERSION,side=side,entry=entry,initial_stop=stop,original_tp=tp,
                gross_bucket=bucket,planned_gross_rr=rr,
                planned_net_rr=net_rr,planned_loss=loss,planned_net_tp=net_tp,
                planned_loss_cost=_money(sizing.get('v168_planned_loss_cost_usd')),
                planned_tp_cost=_money(sizing.get('v168_planned_tp_cost_usd')))


def _verified_plan(value):
    if not isinstance(value,dict) or value.get('version')!=PLAN_VERSION:
        return 'UNKNOWN',{}
    rr,bucket=_geometry(value.get('side'),value.get('entry'),value.get('initial_stop'),value.get('original_tp'))
    if bucket!=value.get('gross_bucket') or (rr is None and value.get('planned_gross_rr') is not None):
        return 'UNKNOWN',{}
    if rr is not None and not _near(rr,value.get('planned_gross_rr')):
        return 'UNKNOWN',{}
    vals={f:_money(value.get(f),positive=not f.endswith('_cost')) for f in PLAN_FIELDS}
    vals['planned_gross_rr']=rr
    if vals['planned_net_rr'] is not None and vals['planned_net_tp'] is not None and vals['planned_loss'] is not None:
        if not _near(vals['planned_net_rr'],vals['planned_net_tp']/vals['planned_loss']):
            vals['planned_net_rr']=None
    return bucket,vals


def start(book,now,balance,totals,*,operation_id,flat):
    """Initialize once only from caller-verified native flat post-close cash."""
    if (not isinstance(book,dict) or not isinstance(operation_id,str)
            or not re.fullmatch('[A-Za-z0-9_.:-]{1,128}',operation_id)):
        raise ValueError('evaluation operation identity')
    old=book.get(KEY)
    if old is not None:
        if isinstance(old,dict) and old.get('version')==VERSION and old.get('id')==operation_id:
            return {'status':'ALREADY_STARTED'}
        raise ValueError('evaluation epoch already exists')
    if not _timestamp(now) or not _number(balance) or balance<0 or flat is not True:
        raise ValueError('native flat cash proof required')
    slots=book.get('_v167_slots')
    if (not isinstance(slots,list) or not slots
            or any(not isinstance(s,str) or book.get(s+'_active') is not None for s in slots)
            or any(v is not None for k,v in book.items() if k.startswith('v168_') and k.endswith('_active'))):
        raise ValueError('native open or pending exposure')
    t=_totals(totals)
    cycles,admissions=book.get('cycles'),book.get('admissions',0)
    if not _count(cycles) or not _count(admissions):
        raise ValueError('canonical counter proof required')
    book[KEY]=dict(version=VERSION,id=operation_id,started_ts=now,
        starting_balance_usdt=float(balance),baseline=t,baseline_cycles=cycles,
        baseline_admissions=admissions,peak_usdt=float(balance),scan_mdd_usdt=0.,
        last_present_ts=None,last_present_equity=None,last_ordinal=t['trades'],
        last_close_digest=None,origins={k:_empty() for k in ORIGINS},
        rr_buckets={k:_empty(plan=True) for k in BUCKETS})
    return {'status':'STARTED'}


def _origin(row):
    if row.get('close_origin')=='MANUAL' or row.get('reason')=='MANUAL_CLOSE':
        return 'MANUAL'
    return 'BOT' if row.get('close_origin')=='BOT' else 'UNKNOWN'


def record_close(book,row,*,ordinal):
    """Append one observer aggregate for a committed native close, never an order.

    ordinal is the all-time native close count *after* append (hot and cold).
    Repeated last receipt is idempotent; older/altered/out-of-sequence evidence
    is fail-closed for telemetry, without changing the native trading ledger.
    """
    old=book.get(KEY)
    if old is None:return {'status':'INACTIVE'}
    if not isinstance(old,dict) or old.get('version')!=VERSION or not isinstance(row,dict):
        return {'status':'INCOMPLETE','reason':'INVALID_EPOCH_OR_CLOSE'}
    if (not _timestamp(old.get('started_ts')) or not _count(old.get('last_ordinal'))
            or not isinstance(old.get('origins'),dict) or not isinstance(old.get('rr_buckets'),dict)):
        return {'status':'INCOMPLETE','reason':'INVALID_EPOCH_BASELINE'}
    closed=row.get('closed_ts')
    if _timestamp(closed) and closed<=old['started_ts']:
        return {'status':'PRIOR_EPOCH'}
    key=row.get('trade_id') or row.get('signal_event_key')
    if (not _timestamp(closed) or not _timestamp(row.get('opened_ts'))
            or not old['started_ts']<row['opened_ts']<=closed
            or not isinstance(key,str) or not key or not _number(row.get('net_usd'))
            or not _count(ordinal)):
        return {'status':'INCOMPLETE','reason':'CLOSE_IDENTITY_OR_CASH_UNKNOWN'}
    bucket,plan=_verified_plan(row.get('alfa_rr_plan'))
    origin=_origin(row); net=row['net_usd']
    digest=hashlib.sha256(json.dumps([key,row['opened_ts'],closed,net,origin,bucket,plan],
        sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    if ordinal==old['last_ordinal'] and digest==old['last_close_digest']:
        return {'status':'DUPLICATE'}
    if ordinal!=old['last_ordinal']+1:
        return {'status':'INCOMPLETE','reason':'NATIVE_CLOSE_ORDINAL_MISMATCH'}
    new=deepcopy(old)
    try:
        _append(new['origins'][origin],net)
        if origin=='BOT':
            rr=new['rr_buckets'][bucket];_append(rr,net)
            for f,val in plan.items():
                if val is not None:
                    rr[f+'_n']+=1;rr[f+'_sum']+=val
        new['last_ordinal']=ordinal;new['last_close_digest']=digest
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return {'status':'INCOMPLETE','reason':'INVALID_EPOCH_AGGREGATES'}
    book[KEY]=new
    return {'status':'RECORDED'}


def present(book,summary,totals,now):
    """Publish independently reconciled epoch; never overwrite canonical fields."""
    state=book.get(KEY)
    if state is None:return {'status':'INACTIVE'}
    if not isinstance(state,dict):
        summary['evaluation_epoch']={'version':VERSION,'status':'INCOMPLETE','reason':'INVALID_EPOCH_MARKER'}
        return summary['evaluation_epoch']
    base_view={'version':VERSION,'id':state.get('id'),'started_ts':state.get('started_ts'),
               'starting_balance_usdt':state.get('starting_balance_usdt')}
    def fail(reason):
        view={**base_view,'status':'INCOMPLETE','reason':reason}
        summary['evaluation_epoch']=view
        return view
    try:
        if state.get('version')!=VERSION or not _timestamp(now) or now<state['started_ts']:
            return fail('EPOCH_OR_CLOCK_UNKNOWN')
        t=_totals(totals);base=_totals(state['baseline'])
        delta={k:t[k]-base[k] for k in TOTAL_FIELDS}
        if (not _count(delta['trades']) or not _count(delta['wins']) or delta['wins']>delta['trades']
                or min(delta['gross_profit'],delta['gross_loss']) < -1e-7):
            return fail('CANONICAL_BASELINE_REGRESSION')
        if t['trades']!=state['last_ordinal']:
            return fail('NATIVE_CLOSE_ORDINAL_MISMATCH')
        origins=state['origins'];buckets=state['rr_buckets']
        for k in TOTAL_FIELDS:
            if not _near(sum(z[k] for z in origins.values()),delta[k]):
                return fail('ORIGIN_TOTAL_MISMATCH')
            if not _near(sum(z[k] for z in buckets.values()),origins['BOT'][k]):
                return fail('RR_BUCKET_TOTAL_MISMATCH')
        bal,eq=summary.get('balance_usdt'),summary.get('equity_usdt')
        if (not _near(bal,state['starting_balance_usdt']+delta['net_usd']) or not _number(eq)
                or summary.get('asof_ts')!=now):
            return fail('NATIVE_CASH_OR_ASOF_MISMATCH')
        cycles=book['cycles']-state['baseline_cycles'];adm=book.get('admissions',0)-state['baseline_admissions']
        if not _count(cycles) or not _count(adm):
            return fail('NATIVE_COUNTER_REGRESSION')
        previous=state['last_present_ts']
        if previous is not None and (now<previous or now==previous and not _near(eq,state['last_present_equity'])):
            return fail('PRESENTATION_CLOCK_REGRESSION')
        peak=max(state['peak_usdt'],eq);mdd=max(state['scan_mdd_usdt'],peak-eq)
        n,w=delta['trades'],delta['wins'];losses=sum(z['losses'] for z in origins.values())
        view={**base_view,'status':'OBSERVED','balance_usdt':bal,'equity_usdt':eq,
            'realised_usdt':round(delta['net_usd'],2),'trades':n,'wins':w,'losses':losses,
            'wr_pct':100*w/n if n else None,'pf':max(0.,delta['gross_profit'])/delta['gross_loss'] if delta['gross_loss']>1e-7 else None,
            'scan_mdd_usdt':mdd,'cycles':cycles,'admissions':adm,
            'origins':{k:_public(v) for k,v in origins.items()},
            'rr_buckets':{k:_public(v,plan=True) for k,v in buckets.items()}}
        state['peak_usdt']=peak;state['scan_mdd_usdt']=mdd
        state['last_present_ts']=now;state['last_present_equity']=eq
        summary['evaluation_epoch']=view
        return view
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return fail('EPOCH_RECONCILIATION_UNKNOWN')
