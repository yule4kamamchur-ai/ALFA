"""ALFA own-price structure + BTC residual challenger. Observation only.

Frozen V1 hypotheses, computed strictly from closed, contiguous M15 bars.
Never changes orders, admission, sizing, stops, targets, or account state.
"""
from collections import Counter
from statistics import fmean
from alfa_relative_research import number

STEP=900_000
HOUR=4*STEP
VERSION='ALFA_ALT_TREND_RESEARCH_1'
RULES=('own_bos','own_retest','joint_retest')
RESIDUAL_THRESHOLD=.75
ATR_BREAK=.10
ATR_BODY=.25
ATR_RETEST=.25

def _stamp(row):
    t=row.get('t') if isinstance(row,dict) else getattr(row,'ts',None)
    return t*1000 if type(t) is int and 0<t<10**11 else t

def _prices(row):
    if isinstance(row,dict):p=tuple(row.get(k) for k in ('o','h','l','c'))
    else:p=tuple(getattr(row,k,None) for k in ('open','high','low','close'))
    if not all(number(x) and x>0 for x in p):return None
    o,h,l,c=p
    return p if l<=min(o,c)<=max(o,c)<=h else None

def _aggregate(rows):
    return rows[0][0],max(x[1] for x in rows),min(x[2] for x in rows),rows[-1][3]

def _structure(left,right):
    """Directional structure needs higher high/low/close or lower all three."""
    a,b=_aggregate(left),_aggregate(right)
    if all(b[k]>a[k] for k in (1,2,3)):return 1
    if all(b[k]<a[k] for k in (1,2,3)):return -1
    return 0

def _reversal(pre,last,side,atr):
    # Mirror long/short into a rising coordinate, so comparisons are symmetric.
    if side==1:rows=pre+last
    else:rows=[(-o,-l,-h,-c) for o,h,l,c in pre+last]
    history=rows[:-3];br,rt,cf=rows[-3:]
    level=max(x[1] for x in history)
    brk=(history[-1][3]<=level and br[3]>=level+ATR_BREAK*atr
         and br[3]-br[0]>=ATR_BODY*atr)
    retest=(brk and level-ATR_RETEST*atr<=rt[2]<=level+ATR_RETEST*atr
            and rt[3]>=level)
    confirmed=(retest and cf[2]>=level-ATR_RETEST*atr
               and cf[3]>rt[1] and cf[3]>=level+ATR_BREAK*atr and cf[3]>cf[0])
    return 'BREAK_RETEST_CONFIRMED' if confirmed else 'BREAK_ONLY' if brk else 'NONE'

def market_frame(bars,now):
    """Reference before the three confirmation bars, not after reversal.

    H1: compare two preceding two-hour OHLC aggregates aligned to UTC hour.
    M15: compare preceding two four-bar aggregates. Break/retest/confirmation:
    each a distinct completed M15; level = preceding 8-bar high/low.
    Require exact continuous coverage; conflicting duplicates fail closed.
    Ignore future data even when it is malformed. No volume imputation.
    """
    if type(now) is not int or now<=0:return {'status':'UNKNOWN'}
    end=now//STEP*STEP; anchor=end-3*STEP
    h1end=anchor//HOUR*HOUR
    start=min(h1end-4*HOUR,anchor-9*STEP)
    unknown=dict(status='UNKNOWN',asof=end)
    by={}
    try:
        for row in bars:
            t=_stamp(row)
            if type(t) is not int or t<start or t>=end:continue
            if t%STEP:return unknown
            p=_prices(row)
            if p is None or (t in by and by[t]!=p):return unknown
            by[t]=p
        if set(by)!=set(range(start,end,STEP)):return unknown
        hours=[_aggregate([by[t+i*STEP] for i in range(4)]) for t in range(h1end-4*HOUR,h1end,HOUR)]
        pre=[by[t] for t in range(anchor-8*STEP,anchor,STEP)]
        last=[by[t] for t in range(anchor,end,STEP)]
        prev=by[anchor-9*STEP][3];tr=[]
        for o,h,l,c in pre:
            tr.append(max(h-l,abs(h-prev),abs(l-prev)));prev=c
        atr=fmean(tr)
        if not number(atr) or atr<=0:return unknown
        return dict(status='OBSERVED',asof=end,h1_side=_structure(hours[:2],hours[2:]),
                    m15_side=_structure(pre[:4],pre[4:]),
                    long_confirmation=_reversal(pre,last,1,atr),
                    short_confirmation=_reversal(pre,last,-1,atr))
    except (TypeError,ValueError,KeyError,OverflowError):return unknown

def trend_verdict(frame,side,ctx,now):
    """Three pre-registered skip-only hypotheses. Unknown != pass/skip.

    Relative conflict: adverse beta-adjusted H1 and H4 z-scores, not rank alone.
    Repair: non-adverse 30m residual and improving recent residual impulse.
    Joint asks for structure plus repair against own OR residual trend.
    """
    out=dict(version=VERSION,status='UNKNOWN',confirmation='UNKNOWN',own_counter=None,
             relative_conflict=None,relative_repair=None,**dict.fromkeys(RULES,'UNKNOWN'))
    if (type(side) is not int or side not in (1,-1) or type(now) is not int
        or not isinstance(frame,dict) or frame.get('status')!='OBSERVED'
        or frame.get('asof')!=now//STEP*STEP):return out
    h,m=frame.get('h1_side'),frame.get('m15_side')
    if h not in (-1,0,1) or m not in (-1,0,1):return out
    own=side*h==-1 or side*m==-1
    confirmation=frame.get('long_confirmation' if side==1 else 'short_confirmation')
    if confirmation not in ('NONE','BREAK_ONLY','BREAK_RETEST_CONFIRMED'):return out
    confirmed=confirmation=='BREAK_RETEST_CONFIRMED'
    out.update(status='OWN_OBSERVED',asof=frame['asof'],h1_side=h,m15_side=m,
               own_counter=own,confirmation=confirmation,
               own_bos='SKIP' if own and confirmation=='NONE' else 'PASS',
               own_retest='SKIP' if own and not confirmed else 'PASS')
    ctx=ctx if isinstance(ctx,dict) else {};r=ctx.get('residual')
    if not isinstance(r,dict) or r.get('asof')!=frame['asof'] or not all(number(r.get(k)) for k in ('z30','z60','z240','turn')):return out
    conflict=side*r['z60']<=-RESIDUAL_THRESHOLD and side*r['z240']<=-RESIDUAL_THRESHOLD
    repair=side*r['z30']>=0 and side*r['turn']>0
    out.update(status='OBSERVED',relative_conflict=conflict,relative_repair=repair,
               joint_retest='SKIP' if (own or conflict) and not (confirmed and repair) else 'PASS')
    return out

def summarize(prepared,selected,frames,market,now):
    """Aggregate same observation over actual prepared/admitted contexts;
    compact per-symbol directional research health for the latest scan.
    No persistent raw OHLCV and no extra decisions.
    """
    def counts(rows):
        n=Counter()
        for row in rows:
            v=(row.get('v178_context') or {}).get('alt_trend_v1') or {}
            n['observations']+=1
            n['status_'+str(v.get('status','UNKNOWN'))]+=1
            for key in RULES:n[key+'_'+str(v.get(key,'UNKNOWN'))]+=1
        return dict(n)
    current={}
    for sym,frame in frames.items():
        item=market.get(sym) or {}
        ctx={'residual':item.get('v178_relative')}
        current[sym]={k:trend_verdict(frame,d,ctx,now) for k,d in (('LONG',1),('SHORT',-1))}
    return dict(version=VERSION,mode='OBSERVATION_ONLY',prepared=counts(prepared),
                admitted=counts(selected),symbols=current)

def _metrics(values):
    n=len(values);profit=sum(v for v in values if v>0);loss=-sum(v for v in values if v<0)
    return dict(n=n,net_r=sum(values),mean_r=sum(values)/n if n else None,
                wr_pct=100*sum(v>0 for v in values)/n if n else None,
                pf=profit/loss if loss>0 else None)

def prospective_summary(rows,now):
    """Frozen, retained independent closed A labels only. Do not backfill older
    contexts and do not count unfilled/ambiguous/censored arms as zero.
    Report all 3 pre-registered hypotheses, never auto-select the best.
    """
    seen=set();matched=[];coverage=Counter()
    for r in rows:
        if r.get('source')!='INDEPENDENT':continue
        ident=r.get('identity')
        if not isinstance(ident,str) or not ident or ident in seen:
            # Duplicate evidence invalidates this metric, not the scanner.
            return dict(status='DUPLICATE_OR_MISSING_ID',automatic_promotion=False)
        seen.add(ident)
        v=(r.get('context') or {}).get('alt_trend_v1')
        if not isinstance(v,dict) or v.get('version')!=VERSION:
            coverage['not_frozen']+=1;continue
        p=r.get('placed_ts')
        if (v.get('status')!='OBSERVED' or type(p) is not int or v.get('asof')!=p//STEP*STEP
            or any(v.get(k) not in ('PASS','SKIP') for k in RULES)):
            coverage['unknown_context']+=1;continue
        a=(r.get('arms') or {}).get('A') or {};op=a.get('opened_ts');end=a.get('end_ts');net=a.get('net_r')
        if not (a.get('status')=='closed' and a.get('quality')=='OBSERVED_M1'
                and type(op) is int and type(end) is int and p<=op<=end<=now and number(net)):
            coverage['no_strict_closed']+=1;continue
        coverage['matched']+=1;matched.append((net,v,p))
    result={}
    for key in RULES:
        kept=[r for r,v,_ in matched if v[key]=='PASS']
        skipped=[r for r,v,_ in matched if v[key]=='SKIP']
        result[key]=dict(kept=_metrics(kept),skipped=_metrics(skipped),
                         delta_r=-sum(skipped),opportunity_net_r=sum(kept),
                         stressed_net_r={str(cost):sum(v-cost for v in kept) for cost in (.05,.10)})
    return dict(status='COLLECTING' if not matched else 'RESEARCH_ONLY',
                coverage=dict(coverage),days=len({p//86_400_000 for _,_,p in matched}),
                baseline=_metrics([x[0] for x in matched]),rules=result,
                automatic_promotion=False)
