"""Policy for isolated V3 prospective account proxies, never main PAPER or native execution."""
from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from math import isfinite
from zoneinfo import ZoneInfo

POLICY = 'ALFA_T10_PROSPECTIVE_PROXY_APPROVED_R1'
MARGIN, MAX_LEV, RISK, PORTFOLIO = 33.33, 5., 7.5, 15.
TARGET, RR = 10., 1.93
# Same thresholds as the delivered parallel PAPER orchestrator. Proxy DD uses realized cash only.
MAX_REALIZED_DD, NET_LOSS_STOP = 8., -6.
REQUIRED = ('position_usdt','v168_margin_usd','v168_leverage','portfolio_reserved_risk_usd','contracts','contract_size','contract_step')

def num(x):
    return float(x) if type(x) in (float,int) and isfinite(x) else None

def first(*args):
    return next((x for x in args if x is not None),None)

def protected_config(cfg):
    import copy
    out=copy.deepcopy(cfg);out['integration_policy']=POLICY
    for name,model in out['models'].items():
        model['integration_policy']=POLICY
        if name!='A_CONTROL':
            model.update(max_margin_usd=MARGIN,max_leverage=MAX_LEV,max_risk_usd=RISK,min_net_tp_usd=TARGET,min_net_rr=RR)
    return out

def evidence(ep,arm):
    """Native values only. A declared risk in R is price-distance risk, not net loss."""
    z=arm.get('sizing') or {}
    if not all(num(z.get(k)) is not None and num(z[k])>0 for k in REQUIRED):
        return None
    e,sl,tp,side=(num(arm.get('entry')),num(arm.get('initial_stop')),num(arm.get('tp')),ep.get('side'))
    if e is None or sl is None or tp is None or side not in (-1,1) or e<=0 or side*(e-sl)<=0 or side*(tp-e)<=0:return None
    lots=Decimal(str(z['contracts']))/Decimal(str(z['contract_step']))
    if lots!=lots.to_integral_value():return None
    spec=arm.get('contract_spec') or {};lo=num(spec.get('minVol'));hi=num(spec.get('maxVol'))
    bounded=lo is not None and hi is not None
    if any(k in spec and num(spec[k]) is None for k in ('minVol','maxVol')):return None
    if (lo is not None and not 0<lo<=z['contracts']) or (hi is not None and not 0<z['contracts']<=hi):return None
    n=z['position_usdt'];qty=z['contracts']*z['contract_size']
    if abs(qty*e-n)>max(1e-6,n*1e-6) or abs(z['v168_margin_usd']*z['v168_leverage']-n)>max(1e-5,n*1e-6):return None
    plan_tp=num(z.get('v168_net_tp_usd'));plan_loss=num(z.get('portfolio_reserved_risk_usd'))
    if plan_tp is None:return None
    gross_t=side*(tp-e)/e;gross_s=side*(e-sl)/e
    # Includes native spread/fees/slippage/funding stress. These are not actual fills/fees.
    loss_cost=plan_loss/n-gross_s;gain_cost=gross_t-plan_tp/n
    if min(loss_cost,gain_cost)<-1e-7:return None
    return {'native_notional':n,'native_margin':z['v168_margin_usd'],'native_lev':z['v168_leverage'],'native_loss':plan_loss,
            'native_tp':plan_tp,'native_unit':e*z['contract_size']*z['contract_step'],'unit_qty':z['contract_size']*z['contract_step'],
            'min_lots':lo,'max_lots':hi,'bounded':bounded,'contracts':z['contracts'],'contract_step':z['contract_step'],
            'gross_r_unit':gross_s,'loss_frac':plan_loss/n,'target_frac':plan_tp/n,'cost_frac':max(loss_cost,gain_cost,0.)}

def size(name,cfg,ep,acct):
    x=ep.get('native_evidence'); phase=ep.get('source_phase');ts=ep['placed_ts']
    if not x:return None,'NATIVE_SIZING_UNKNOWN'
    if phase not in ('OPEN','PENDING_LIMIT'):return None,'PHASE_UNKNOWN'
    # Fresh prospective entries are observed on the exact placement snapshot, not later.
    # A reported OPEN without a contemporaneous fill is not an opened position.
    if phase=='OPEN' and num(ep.get('source_opened_ts'))!=ts:return None,'INITIAL_OPEN_FILL_TIME_UNKNOWN'
    if 0<=datetime.fromtimestamp(ts/1000,timezone.utc).astimezone(ZoneInfo('Europe/Kyiv')).hour<7:return None,'QUIET_HOURS'
    positions=acct['open_positions'].values()
    if any(p['symbol']==ep['symbol'] for p in positions):return None,'SYMBOL_RESERVED'
    if name!='A_CONTROL' and (acct['max_dd_usdt']>=MAX_REALIZED_DD or acct['balance_usdt']-100<=NET_LOSS_STOP):
        return None,'EXPERIMENT_DRAWDOWN_HOLD'
    used_margin=sum(p['margin']+p.get('cost_reserve',0.) for p in positions)
    nav=float(acct['balance_usdt']);free=nav-used_margin
    risk_left=PORTFOLIO-sum(p['planned_loss'] for p in positions if not p.get('protected'))
    lev=min(x['native_lev'],MAX_LEV)
    if lev<=0 or free<=0 or risk_left<=0:return None,'PORTFOLIO_LIMIT'
    if name=='A_CONTROL':
        n=x['native_notional']
        if x['native_lev']>MAX_LEV or n/lev>MARGIN+1e-8 or n*x['loss_frac']>RISK+1e-8:return None,'CONTROL_SOURCE_OUTSIDE_LIMITS'
    else:
        # No leverage increase. Use actual exchange contract lot step and leave cost collateral.
        cap=min(MARGIN*lev,free/(1/lev+x['cost_frac']),min(risk_left,RISK)/x['loss_frac'])
        if not x['bounded']:
            if x['native_notional']>cap+1e-8:return None,'CONTRACT_BOUNDS_UNKNOWN'
            cap=x['native_notional']
        else:cap=min(cap,x['native_unit']*x['max_lots']/x['contract_step'])
        units=int((Decimal(str(cap))/Decimal(str(x['native_unit']))).to_integral_value(rounding=ROUND_FLOOR))
        n=float(Decimal(units)*Decimal(str(x['native_unit'])))
        if n<=0 or (x['bounded'] and units*x['contract_step']<x['min_lots']):return None,'NO_CONTRACT_FITS'
        if not x['bounded']:n=x['native_notional']
    loss=n*x['loss_frac'];target=n*x['target_frac'];margin=n/lev;reserve=n*x['cost_frac']
    if loss>risk_left+1e-8 or margin+reserve>free+1e-8:return None,'PORTFOLIO_LIMIT'
    if name!='A_CONTROL' and (target<TARGET or x['target_frac']/x['loss_frac']<RR):return None,'TARGET10_OR_RR_GATE'
    return {'notional':n,'planned_loss':loss,'planned_net_tp':target,'margin':margin,'leverage':lev,'cost_reserve':reserve,
            'gross_r_basis':n*x['gross_r_unit'],'source_phase':phase},None
