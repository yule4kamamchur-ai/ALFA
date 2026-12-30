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
ECONOMICS_V2='ALFA_CLEAN_ECONOMICS_V2'
NO_EXCEPTION_QTY_INCREASE='ALFA_CLEAN_NO_EXCEPTION_QTY_INCREASE'
EXCEPTION_CAP_USD=8.25
MIN_GROSS_RR=Decimal('1.70')
MAX_COST_R=Decimal('.12')

def economics_v2():
    # Only the existing protected clean native PAPER ContextVar grants scope.
    if not enabled() or draining() or os.getenv(ECONOMICS_V2)!='true':return False
    from alfa_target10_shadow import current_policy
    return current_policy() is None

def no_exception_qty_increase():
    return economics_v2() and os.getenv(NO_EXCEPTION_QTY_INCREASE)=='true'

def structural_scope(c):
    return economics_v2() and canonical_route(c) is not None

def cost_proof(c):
    """Explicit native nonpartial fee/slippage/spread inputs at original geometry."""
    from mexc_opportunity import cost_r
    try:
        if any(type(c.get(k,c.get(f))) not in (int,float) or not math.isfinite(c.get(k,c.get(f))) or c.get(k,c.get(f))<0
               for k,f in (('entry_fee_rate','fee_rate'),('exit_fee_rate','fee_rate'),('entry_slip_rate','slippage_rate'),('exit_slip_rate','slippage_rate'))):return None
        if type(c.get('spread_cost_rate')) not in (int,float) or not math.isfinite(c['spread_cost_rate']) or c['spread_cost_rate']<0:return None
        values=[cost_r(c,c[k],partial=False) for k in ('stop','tp')]
        if not all(math.isfinite(v) and v>=0 for v in values):return None
        # Exact equivalent of cost_r(partial=False), using decimal exchange
        # geometry rather than a floating-point subtraction at the boundary.
        dec=lambda v:Decimal(str(v))
        e,sl,tp=map(dec,(c['entry'],c['stop'],c['tp']))
        d=abs(e-sl)
        if d<=0:return None
        ir=dec(c.get('entry_fee_rate',c.get('fee_rate')))+dec(c.get('entry_slip_rate',c.get('slippage_rate')))
        er=dec(c.get('exit_fee_rate',c.get('fee_rate')))+dec(c.get('exit_slip_rate',c.get('slippage_rate')))+dec(c['spread_cost_rate'])
        exact=max(ir*e+er*sl,ir*e+er*tp)
        return {'sl_cost_r':values[0],'tp_cost_r':values[1],'max_cost_r':max(values),
                'max_cost_r_numerator':str(exact),'cost_r_denominator':str(d),
                'within_cap':exact<=MAX_COST_R*d}
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):return None

def gross_reason(c):
    """Pure historical-replayable policy; caller must enforce scope or witness."""
    try:
        s=c['side'];e,sl,tp=(Decimal(str(c[k])) for k in ('entry','stop','tp'))
        if type(s) is not int or s not in (-1,1) or not all(v.is_finite() and v>0 for v in (e,sl,tp)):return 'ALFA_PRIMARY_GROSS_RR_UNKNOWN'
        d=s*(e-sl);g=s*(tp-e)
        if min(d,g)<=0:return 'ALFA_PRIMARY_GROSS_RR_UNKNOWN'
        # All V2 targets must be observed natural structure, not synthetic R
        # multiples. BASE proof and native frozen identity remain independent gates.
        if c.get('target_kind') not in ('CONFIRMED_LIQUIDITY','V1684_CONFIRMED_ZONE','V168_CONFIRMED_SWING'):
            return 'ALFA_CLEAN_STRUCTURAL_TARGET_UNKNOWN'
        if g>=2*d:return None
        if g<MIN_GROSS_RR*d:return 'ALFA_CLEAN_GROSS_RR_LT_1_70'
        proof=cost_proof(c)
        if proof is None:return 'ALFA_CLEAN_COST_R_UNKNOWN'
        if proof['within_cap'] is not True:return 'ALFA_CLEAN_COST_R_GT_0_12'
        # Existing ALTERNATIVE_BASE remains subject to its full separate
        # historical/live proof (including its unchanged 1.8 minimum).
        if c.get('primary_target_origin') not in ('NATIVE_DETECTOR','NATIVE_BASE','ALTERNATIVE_BASE'):
            return 'ALFA_CLEAN_LOW_RR_TARGET_UNKNOWN'
        return None
    except (KeyError,TypeError,ValueError,InvalidOperation):return 'ALFA_PRIMARY_GROSS_RR_UNKNOWN'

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
    import alfa_ict_paper as ict
    if route in ict.ROUTES:return ict.canonical(c)
    if route in ('SMC_SWEEP_MSS','SMC_FVG','SMC_ORDER_BLOCK') and setup==route:
        return route
    if route=='LIQUIDITY_SWEEP' and setup=='M5_LIQUIDITY_SWEEP_RECLAIM' and c.get('family')=='LIQUIDITY_SWEEP':
        return route
    if route==early.BOS and early.is_break_retest_candidate(c) and type(c.get('v178_context')) is dict and c['v178_context'].get('entry_model')==early.BREAK_RETEST:
        return 'BREAKOUT_RETEST'
    return None

def reason(c,*,historical=False):
    if canonical_route(c) is None:return ROUTE_BLOCKED
    import alfa_high_freq_paper as hf
    if historical and hf.KEY in c:return hf.reason(c,historical=True)
    if not historical and hf.active() and not hf.adaptive_allowed(c):return hf.reason(c)
    if hf.KEY in c:return 'HIGH_FREQ_PAPER_SCOPE_REQUIRED'
    try:
        if type(c['side']) is not int or c['side'] not in (-1,1):return STOP_RANGE
        if any(type(c[k]) not in (int,float) or not math.isfinite(c[k]) for k in ('entry','stop')):return STOP_RANGE
        e,sl=Decimal(str(c['entry'])),Decimal(str(c['stop']))
        if e<=0 or sl<=0 or not H1_STOP_MIN*e<=c['side']*(e-sl)<=H1_STOP_MAX*e:return STOP_RANGE
    except (KeyError,TypeError,ValueError,InvalidOperation):return STOP_RANGE
    return None

def final_reason(c,*,historical=False):
    r=reason(c,historical=True) if historical else reason(c)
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
