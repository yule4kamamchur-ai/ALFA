"""Conservative PAPER-only admission proof using public contemporaneous MEXC data.
No exchange account calls, leverage changes, or existing-position management.
Unknown/unsupported tier metadata is not evidence of liquidation safety.
"""
from __future__ import annotations
import math
from decimal import Decimal, ROUND_CEILING

UNKNOWN='ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN'
RISK='ALFA_PRIMARY_LIQUIDATION_RISK'
DETAIL_SOURCE='/api/v1/contract/detail'
COUNTRY_SOURCE='/api/v1/contract/detail/country'
MARK_SOURCE='/api/v1/contract/ticker'
DETAIL_MAX_AGE=120000  # one nominal scanner cycle
MARK_MAX_AGE=60000     # same native executable quote freshness boundary
FIELDS=('symbol','countryConfigContractMaxLeverage','minLeverage','maxLeverage',
        'contractSize','volUnit','minVol','maxVol','limitMaxVol','riskLimitType','riskLimitMode',
        'riskLimitCustom','maintenanceMarginRate','initialMarginRate','riskBaseVol','riskIncrVol',
        'riskIncrMmr','riskIncrImr','riskLevelLimit','riskLongShortSwitch','liquidationFeeRate',
        'riskBaseVolLong','riskBaseVolShort','riskIncrVolLong','riskIncrVolShort')
class Invalid(ValueError):pass

def require(ok):
    if not ok:raise Invalid()

def dec(x,*,zero=False):
    require(type(x) in (int,float,str) and not isinstance(x,bool))
    q=Decimal(str(x));require(q.is_finite() and (q>=0 if zero else q>0));return q

def count(x,*,zero=False):
    n=dec(x,zero=zero);require(n==n.to_integral_value());return int(n)

def stamp(x,now,age):
    require(type(x) is int and 0<=now-x<=age and x>0)

def capture_detail(row,received,source):
    if source not in (DETAIL_SOURCE,COUNTRY_SOURCE) or type(row) is not dict:return None
    # Preserve only documented public contract metadata, no account data.
    out={k:row[k] for k in FIELDS if k in row}
    custom=out.get('riskLimitCustom')
    if type(custom) is list:
        out['riskLimitCustom']=[{k:x[k] for k in ('level','maxVol','mmr','imr','maxLeverage') if k in x}
                                if type(x) is dict else None for x in custom[:101]]
    return dict(source=source,received_ts=received,fields=out)

def capture_mark(ticker,received):
    try:
        require(type(ticker) is dict and type(ticker.get('symbol')) is str)
        t=count(ticker['timestamp']);t=t*1000 if t<10_000_000_000 else t
        stamp(t,received,MARK_MAX_AGE)
        fair,bid,ask=(dec(ticker[k]) for k in ('fairPrice','bid1','ask1'));require(bid<=ask)
        return dict(source=MARK_SOURCE,symbol=ticker['symbol'],exchange_ts=t,received_ts=received,
                    fair_price=float(fair),bid=float(bid),ask=float(ask))
    except Exception:return None

def required_fields_present(data):
    try:
        f=data['fields']
        base=('symbol','countryConfigContractMaxLeverage','minLeverage','maxLeverage','contractSize',
              'volUnit','minVol','maxVol','limitMaxVol','riskLimitType','riskLimitMode',
              'riskLongShortSwitch','liquidationFeeRate')
        req=('riskLimitCustom',) if f.get('riskLimitMode')=='CUSTOM' else ('maintenanceMarginRate','initialMarginRate','riskBaseVol','riskIncrVol','riskIncrMmr','riskIncrImr','riskLevelLimit')
        if f.get('riskLimitMode')=='INCREASE' and f.get('riskLongShortSwitch') in (1,'1'):
            req=(*req,'riskBaseVolLong','riskBaseVolShort','riskIncrVolLong','riskIncrVolShort')
        return all(f.get(k) is not None for k in (*base,*req))
    except Exception:return False

def tier(f,q,side):
    require(f['riskLimitType']=='BY_VOLUME')
    switch=count(f['riskLongShortSwitch'],zero=True);require(switch in (0,1))
    mode=f['riskLimitMode']
    if mode=='CUSTOM':
        require(switch==0 and type(f['riskLimitCustom']) is list and 0<len(f['riskLimitCustom'])<=100)
        prior=None;chosen=None
        for i,row in enumerate(f['riskLimitCustom'],1):
            require(type(row) is dict and set(row)=={'level','maxVol','mmr','imr','maxLeverage'} and count(row['level'])==i)
            bound=dec(row['maxVol']);mmr=dec(row['mmr'],zero=True);imr=dec(row['imr']);lev=dec(row['maxLeverage'])
            require(0<=mmr<imr<=1)
            if prior is not None:require(bound>prior[0] and mmr>=prior[1] and imr>=prior[2] and lev<=prior[3])
            prior=(bound,mmr,imr,lev)
            if chosen is None and q<=bound:chosen=(i,mmr,imr,lev)
        return chosen
    require(mode=='INCREASE')
    base_key='riskBaseVol';inc_key='riskIncrVol'
    if switch:
        suffix='Long' if side==1 else 'Short';base_key+=suffix;inc_key+=suffix
    base=dec(f[base_key]);inc=dec(f[inc_key],zero=True);limit=count(f['riskLevelLimit'])
    mm0=dec(f['maintenanceMarginRate'],zero=True);im0=dec(f['initialMarginRate'])
    mm_inc=dec(f['riskIncrMmr'],zero=True);im_inc=dec(f['riskIncrImr'],zero=True)
    # MEXC's native one-tier schedules can have zero increments. There is no
    # second tier, so only the published base volume is admissible. Zero
    # increment with multiple declared tiers is inconsistent/UNKNOWN.
    if inc==0:
        require(limit==1)
        if q>base:return None
        level=1
    else:
        level=1+int((max(Decimal(0),q-base)/inc).to_integral_value(rounding=ROUND_CEILING))
    if level>limit:return None
    mmr=mm0+(level-1)*mm_inc;imr=im0+(level-1)*im_inc
    require(0<=mmr<imr<=1)
    return level,mmr,imr,1/imr

def verify(candidate,z,lev,now,price_cost,funding,*,primary_leverage_cap=5):
    """Return (reason, public planning evidence). Never infer a missing venue field.
    Stress fair basis uses observed adverse mark/executable spread; costs use the
    existing native fee, slip, funding reserve on the stressed exit (no double
    count of invented slippage or favorable funding).
    """
    try:
        require(type(now) is int and type(candidate.get('liquidation_metadata')) is dict and type(candidate.get('liquidation_mark')) is dict)
        meta=candidate['liquidation_metadata'];mark=candidate['liquidation_mark'];f=meta['fields']
        require(meta['source'] in (DETAIL_SOURCE,COUNTRY_SOURCE) and mark['source']==MARK_SOURCE and
                candidate['symbol']==f['symbol']==mark['symbol'] and required_fields_present(meta))
        stamp(meta['received_ts'],now,DETAIL_MAX_AGE);stamp(mark['received_ts'],now,MARK_MAX_AGE)
        stamp(mark['exchange_ts'],now,MARK_MAX_AGE);require(mark['exchange_ts']<=mark['received_ts'])
        cs,step,minq,maxq,limitq=(dec(f[k]) for k in ('contractSize','volUnit','minVol','maxVol','limitMaxVol'))
        q=dec(z['contracts']);qty=dec(z['qty']);e=dec(candidate['entry']);sl=dec(candidate['stop']);L=dec(lev)
        require(qty==q*cs and dec(z['contract_size'])==cs and dec(z['contract_step'])==step and q%step==0 and minq<=maxq and minq<=limitq)
        if q<minq or q>maxq or candidate['order_type']=='LIMIT' and q>limitq:return RISK,None
        lo=dec(f['minLeverage']);hi=dec(f['maxLeverage']);country=dec(f['countryConfigContractMaxLeverage'],zero=True)
        require(type(primary_leverage_cap) is int and primary_leverage_cap in (5,10))
        require(lo<=hi and (country==0 or country>=lo) and L<=primary_leverage_cap)
        if primary_leverage_cap==10:require(L==L.to_integral_value())
        if L<lo or L>hi or country and L>country:return RISK,None
        side=candidate['side'];require(type(side) is int and side in (-1,1))
        t=tier(f,q,side)
        if t is None:return RISK,None
        level,mmr,imr,maxlev=t;fee=dec(f['liquidationFeeRate'],zero=True);require(fee<1 and mmr+fee<1)
        if L>maxlev or 1/L<imr:return RISK,None
        fair,bid,ask=(dec(mark[k]) for k in ('fair_price','bid','ask'));require(bid<=ask and
            dec(candidate['bid'])==bid and dec(candidate['ask'])==ask)
        # For a long use opening ask minus fair; short uses fair minus bid.
        adverse=max(Decimal(0),ask-fair if side==1 else fair-bid)
        stressed=sl-side*adverse
        stressed=min(stressed,fair) if side==1 else max(stressed,fair)
        if stressed<=0:return RISK,None
        cost=dec(price_cost(candidate,float(stressed),funding),zero=True)
        equity=qty*e/L-qty*(abs(e-stressed)+cost)
        maintenance=qty*max(e,stressed)*(mmr+fee)
        if equity<=maintenance:return RISK,None
        return None,dict(status='CONSERVATIVE_TIER_STRESS_PASS_PAPER',tier=level,mmr=float(mmr),imr=float(imr),
                         liquidation_fee_rate=float(fee),mark_price=float(fair),mark_ts=mark['exchange_ts'],
                         detail_ts=meta['received_ts'],adverse_mark_basis=float(adverse),stressed_mark=float(stressed),
                         stressed_equity_usdt=float(equity),maintenance_plus_fee_usdt=float(maintenance),
                         cushion_usdt=float(equity-maintenance),detail_source=meta['source'])
    except Exception:return UNKNOWN,None
