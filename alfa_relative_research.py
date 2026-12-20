"""Read-only BTC/alt alignment hypotheses, not an admission or exit gate."""
from collections import Counter
import math

STEP=900000
VERSION='ALFA_RELATIVE_RESEARCH_1'

def number(x):
    return type(x) in (int,float) and math.isfinite(x)

def _label(side,label):
    if side not in (-1,1) or label not in ('LEADER','LAGGARD','NEUTRAL','INDEPENDENT'):
        return 'UNKNOWN'
    if label in ('NEUTRAL','INDEPENDENT'):return 'MIXED'
    return 'ALIGNED' if (side,label) in ((1,'LEADER'),(-1,'LAGGARD')) else 'COUNTER'

def relative_verdict(side,ctx,now,threshold=.75):
    """Only a completed as-of M15 residual can support a prospective hypothesis.
    Rank alone does not imply absolute strength or directional price movement.
    """
    ctx=ctx if isinstance(ctx,dict) else {}
    res=ctx.get('residual') or {}
    rank=_label(side,ctx.get('relative_label'))
    absolute=_label(side,ctx.get('relative_absolute_label'))
    out=dict(rank=rank,absolute=absolute,residual='UNKNOWN',persistent='UNKNOWN',
             deteriorating=False,shadow_veto=False)
    if type(side) is not int or side not in (-1,1) or type(now) is not int or not isinstance(res,dict):
        return out
    asof=res.get('asof')
    if (type(asof) is not int or asof%STEP!=0 or not 0<=now-asof<STEP
        or not all(number(res.get(k)) for k in ('z30','z60','z240','turn'))
        or not number(threshold) or threshold<=0):
        return out
    a,b,c,t=(side*res[k] for k in ('z30','z60','z240','turn'))
    out['residual']='COUNTER' if b<=-threshold else 'ALIGNED' if b>=threshold else 'MIXED'
    out['persistent']='COUNTER' if b<=-threshold and c<=-threshold and a<0 else 'ALIGNED' if b>=threshold and c>=threshold and a>0 else 'MIXED'
    out['deteriorating']=b<=-threshold and t<=0
    # A separate shadow hypothesis from Mike's short-window veto: require
    # a ranked counter-entry AND adverse residual across 30m/1h/4h.
    out['shadow_veto']=rank=='COUNTER' and out['persistent']=='COUNTER'
    return out

def early_checkpoint(a,item,ctx,now):
    """New *observational* early-exit study: weak + persistent opposite strength.
    Four full post-entry M15s, quote and processed cursor at the checkpoint;
    never treat a prior close, missing bar or a protected position as eligible.
    """
    try:
        if a.get('phase')!='OPEN':return 'NOT_OPEN'
        if a.get('be_armed') or a.get('tp1_hit') or a.get('v171_locked'):return 'PROTECTED'
        opened=a['opened_ts']
        if type(opened) is not int:return 'MISSING_CHECKPOINT_DATA'
        first=((opened+STEP-1)//STEP)*STEP;deadline=first+4*STEP
        if now<deadline or now-deadline>180000:return 'OUTSIDE_CHECKPOINT'
        if a.get('data_gap') or type(a.get('processed_until_ts')) is not int or a['processed_until_ts']<deadline:return 'MISSING_CHECKPOINT_DATA'
        qts=item.get('quote_ts');bid=item.get('bid');ask=item.get('ask')
        if not (item.get('quote_valid') is True and type(qts) is int and deadline<=qts<=now and now-qts<=60000
                and number(bid) and number(ask) and 0<bid<=ask and number(a.get('peak_r'))):
            return 'MISSING_CHECKPOINT_DATA'
        starts={}
        for bar in item.get('candles_15m') or []:
            t=bar.get('t')
            if type(t) is not int:continue
            t=t*1000 if t<10**11 else t
            if first<=t<deadline:
                prices=tuple(bar.get(k) for k in ('o','h','l','c'))
                if not all(number(x) and x>0 for x in prices):return 'MISSING_CHECKPOINT_DATA'
                o,h,l,c=prices
                if not l<=min(o,c)<=max(o,c)<=h or (t in starts and starts[t]!=prices):return 'MISSING_CHECKPOINT_DATA'
                starts[t]=prices
        if set(starts)!=set(range(first,deadline,STEP)):return 'MISSING_CHECKPOINT_DATA'
        if relative_verdict(a['side'],ctx,now)['residual']=='UNKNOWN':return 'MISSING_RELATIVE_CONTEXT'
        if a['peak_r']<.25 and relative_verdict(a['side'],ctx,now)['shadow_veto']:
            return 'SHADOW_EARLY_EXIT'
        return 'SHADOW_KEEP'
    except (KeyError,TypeError,ValueError,OverflowError):return 'MISSING_CHECKPOINT_DATA'

def summarize(candidates,selected,active,market,now):
    """Only aggregate counts, no new raw traces, no feedback to selection."""
    def counts(rows):
        out=Counter()
        for c in rows:
            v=relative_verdict(c.get('side'),c.get('v178_context'),now)
            out['observations']+=1
            out['rank_'+v['rank']]+=1
            out['absolute_'+v['absolute']]+=1
            out['residual_'+v['residual']]+=1
            out['persistent_'+v['persistent']]+=1
            out['shadow_veto']+=int(v['shadow_veto'])
        return dict(out)
    early=Counter()
    current_open=Counter()
    for a in active:
        if a.get('phase')!='OPEN':continue
        base=market.get(a.get('symbol')) or {}
        ra=base.get('relative_alpha') or {}
        ctx=dict(relative_label=ra.get('label'),relative_absolute_label=ra.get('absolute_label'),residual=base.get('v178_relative'))
        v=relative_verdict(a.get('side'),ctx,now)
        current_open['rank_'+v['rank']]+=1
        current_open['residual_'+v['residual']]+=1
        early[early_checkpoint(a,base,ctx,now)]+=1
    return dict(version=VERSION,mode='OBSERVATION_ONLY',prepared=counts(candidates),admitted=counts(selected),
                open_current_alignment=dict(current_open),early_checkpoint=dict(early))
