"""Owner-scoped clean primary PAPER admission; no exchange or state writes."""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
import math, os, re, json, hashlib
from pathlib import Path
import mexc_early_v1687 as early

PROFILE='ALFA_CLEAN_PROFILE_V1'
ROUTES=frozenset(('LIQUIDITY_SWEEP','SMC_SWEEP_MSS','SMC_FVG','SMC_ORDER_BLOCK','BREAKOUT_RETEST'))
SYMBOLS=frozenset(s+'_USDT' for s in ('SOL','LINK','LTC','APT','ORDI','SUI','NEAR','AVAX','ETH','XRP','DOGE','BNB'))
MAX_RISK_USD=7.50
TARGET_RISK_USD=4.50
H1_STOP_MIN=Decimal('.012')
H1_STOP_MAX=Decimal('.030')
ROUTE_BLOCKED='ALFA_CLEAN_PROFILE_ROUTE_BLOCKED'
STOP_RANGE='ALFA_CLEAN_PROFILE_H1_STOP_RANGE'
_SCOPE=ContextVar('alfa_clean_profile',default=(False,None,False))
@contextmanager
def cycle(active,cutover=None,*,drain=False):
    token=_SCOPE.set((active is True,cutover,drain is True or cutover is not None))
    try:yield
    finally:_SCOPE.reset(token)
def enabled():return _SCOPE.get()[0] is True
def cutover():return _SCOPE.get()[1]
def draining():return _SCOPE.get()[2] is True

def canonical_route(c):
    if not isinstance(c,dict) or type(c.get('symbol')) is not str or c.get('symbol') not in SYMBOLS or c.get('research_variant') or c.get('v167_variant'):
        return None
    route=c.get('v167_route');setup=c.get('setup')
    if route in ('SMC_SWEEP_MSS','SMC_FVG','SMC_ORDER_BLOCK') and setup==route:
        return route
    if route=='LIQUIDITY_SWEEP' and setup=='M5_LIQUIDITY_SWEEP_RECLAIM' and c.get('family')=='LIQUIDITY_SWEEP':
        return route
    if route==early.BOS and early.is_break_retest_candidate(c) and type(c.get('v178_context')) is dict and c['v178_context'].get('entry_model')==early.BREAK_RETEST:
        return 'BREAKOUT_RETEST'
    return None

def reason(c):
    if canonical_route(c) is None:return ROUTE_BLOCKED
    try:
        if type(c['side']) is not int or c['side'] not in (-1,1):return STOP_RANGE
        if any(type(c[k]) not in (int,float) or not math.isfinite(c[k]) for k in ('entry','stop')):return STOP_RANGE
        e,sl=Decimal(str(c['entry'])),Decimal(str(c['stop']))
        if e<=0 or sl<=0 or not H1_STOP_MIN*e<=c['side']*(e-sl)<=H1_STOP_MAX*e:return STOP_RANGE
    except (KeyError,TypeError,ValueError,InvalidOperation):return STOP_RANGE
    return None

def final_reason(c):
    r=reason(c)
    if not r and not (c.get('v171_runner') is True and c.get('alpha_exit_policy')=='V171_PROFIT_LOCK_RUNNER'):
        return 'ALFA_CLEAN_PROFILE_RUNNER_REQUIRED'
    return r

def ordinary_authority(root,bootstrap,env):
    # No prospective, research, or stale run can inherit authority.
    expected=Path(env.get('RUNNER_TEMP','/nonexistent'))/'alfa-private'/'.alfa-state'
    forbidden=('ALFA_OWNER_SESSION_RESET_V2_APPROVED','ALFA_OWNER_SESSION_RESET_V3_PARENT',
       'ALFA_CANDIDATE_ONLY_REQUESTED','ALFA_CANDIDATE_ONLY_CAPTURE','ALFA_CANDIDATE_AUTO_CAPTURE',
       'ALFA_AUDITED_NEW_SEGMENT_CAPTURE','ALFA_STAGED_CAPTURE','ALFA_STAGED_MARKET_RECEIPTS_CAPTURE',
       'ALFA_STAGED_DEPTH_RECEIPTS_CAPTURE','ALFA_NATIVE_DNA_V2_REQUESTED','ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED')
    return (not bootstrap and root.absolute()==expected.absolute()
      and env.get('ALFA_CLEAN_PROFILE_NATIVE_ALLOWED')=='true'
      and env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REPOSITORY')=='yule4kamamchur-ai/ALFA'
      and env.get('GITHUB_REPOSITORY_ID')=='1503999681' and env.get('GITHUB_REF')=='refs/heads/main'
      and env.get('GITHUB_REF_PROTECTED')=='true' and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
      and env.get('GITHUB_RUN_ATTEMPT')=='1' and env.get('ALFA_NEW_LEDGER')=='false'
      and re.fullmatch('[0-9a-f]{40}',env.get('ALFA_RESET_PRIOR_RUNTIME_SHA','')) is not None
      and env.get('ALFA_SHADOW_PREPARE')!='success'
      and not any(env.get(k) not in (None,'','false') for k in forbidden))

def cutover_request(raw, book, state, positions, env, now):
    """Strict exact parent + complete native identity set; no blanket close all.
    Inputs have no price, quantity, cash, P&L, or secret fields."""
    if env.get('ALFA_CLEAN_PROFILE_OWNER_APPROVED')!='true' or env.get('GITHUB_ACTOR_ID')!='286479969':
        raise ValueError('Clean profile owner confirmation absent')
    if book.get('alfa_evaluation_epoch') is not None:
        raise ValueError('Clean evaluation epoch already exists')
    x=json.loads(raw)
    if type(x) is not dict or set(x)!={'prior_runtime_sha','positions'}:
        raise ValueError('Invalid exact clean profile cutover')
    if x['prior_runtime_sha']!=env.get('ALFA_RESET_PRIOR_RUNTIME_SHA'):
        raise ValueError('Stale clean profile runtime parent')
    if not isinstance(x['positions'],list) or len(x['positions'])>12:
        raise ValueError('Invalid exact position list')
    actual=[];requested=[]
    for a in positions:
        if a.get('phase')!='OPEN':
            raise ValueError('Pending LIMIT requires separate resolved lifecycle before clean epoch')
        actual.append(dict(symbol=a['symbol'],opened_ts=a['opened_ts'],trade_id=a.get('trade_id') or a.get('signal_id')))
    for a in x['positions']:
        if (type(a) is not dict or set(a)!={'symbol','opened_ts','trade_id'}
             or type(a['symbol']) is not str or a['symbol'] not in SYMBOLS or type(a['opened_ts']) is not int
             or not isinstance(a['trade_id'],str) or not a['trade_id']):
            raise ValueError('Invalid native identity')
        requested.append(a)
    key=lambda a:(a['symbol'],a['opened_ts'],a['trade_id'])
    if sorted(actual,key=key)!=sorted(requested,key=key) or len({key(a) for a in actual})!=len(actual):
        raise ValueError('Clean profile exact position identity mismatch')
    if not type(now) is int or not now>=state['updated_ts']:
        raise ValueError('Invalid cutover clock')
    run_id=int(env.get('GITHUB_RUN_ID','0'))
    if run_id<=0:raise ValueError('Clean profile run id missing')
    op=hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    req=[dict(**a,issue=run_id*100+i,requested_ts=now,actor='OWNER_WORKFLOW',kind='CLOSE_OPEN')
         for i,a in enumerate(sorted(actual,key=key),1)]
    return {'operation_id':op,'requests':req,'prior_runtime_sha':x['prior_runtime_sha'],
            'position_ids':requested,'run_id':run_id,'requested_ts':now}
