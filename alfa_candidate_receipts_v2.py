"""Private-only native candidate receipt capture. No I/O, no gates.
Explicit trusted observer context; errors poison only the private envelope.
No extra sizing, order, fill or market-data calls.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib,json,math

VERSION='ALFA_PRIVATE_CANDIDATE_RECEIPTS_V2'
_CTX=ContextVar('alfa_candidate_receipts_v2',default=None)
ID=('symbol','signal_event_key','signal_id','v167_route','model_schema','side','order_type','entry','stop','tp')
CONTEXT=('htf_state','local_side','local_er','local_move_atr','relative','relative_label','relative_absolute_label','btc_pressure','btc_side','h1_side','m15_side','confirmation','relative_repair','relative_conflict','alt_status','alt_asof')
RESIDUAL=('asof','beta','corr_btc','z30','z60','z240','turn')
SOURCE=('signal_known_ts','quote_ts','primary_target_origin','target_kind','v168_tp_band','v168_barrier_count','tick','v177_two_step_limit')
FUNDS=('cash','funded_balance','funded_equity','portfolio_risk_cap','notional_cap','reserved_margin','reserved_risk','reserved_notional','used_slots','free_slots','allocation','risk_limit')
COST=('entry_fee','exit_fee','entry_slip','exit_slip','spread','funding_rate','funding_reserve','loss_cost_per_unit','gain_cost_per_unit','contract_min','contract_max','contract_leverage_max','tick','leverage')
ROUND=('contracts','step','contract_size','qty','notional','side_heat','planned_loss','net_tp','net_rr')
MARGIN=('reserved_new_margin',)
PLACEMENT=('trade_id','signal_id','signal_event_key','entry','initial_stop','tp','placed_ts','opened_ts','phase')
LIQ=('status','reason')
CAT=('allowed','primary_reason','atr_status','net_rr')
def encoded(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def hashval(x):return hashlib.sha256(encoded(x)).hexdigest()
def scalar(x):
    if x is None or type(x) is bool:return x
    if type(x) is str:return x if len(x)<=220 else None
    if type(x) in (float,int) and abs(x)<=1e15 and math.isfinite(x):return x
    return None
def values(src,keys):
    return {k:scalar(src.get(k)) for k in keys} if type(src) is dict else dict.fromkeys(keys)
def numeric(x):return x if type(x) in (int,float) and scalar(x) is not None else None
def clock(x,now):
    return x if type(x) is int and 0<x<=now else None
def safe(fn):
    def wrapped(*a,**k):
        scope=_CTX.get()
        if scope is None:return None
        try:return fn(scope,*a,**k)
        except Exception:scope['failed']=True;return None
    return wrapped
@contextmanager
def capture():
    scope={'rows':{},'aliases':{},'refs':{},'rechecks':set(),'trials':{},'failed':False,'finished':False}
    token=_CTX.set(scope)
    try:yield scope
    finally:_CTX.reset(token)
def enabled():return _CTX.get() is not None
def _row(scope,c):
    trial=scope['trials'].get(id(c))
    if trial is not None:return trial['row']
    i=scope['aliases'].get(id(c),id(c))
    return scope['rows'].get(i)
@safe
def target(scope,c,now,raw_id):
    if id(c) in scope['rows']:raise ValueError('duplicate target object')
    # Hold references to prevent id reuse until capture concludes.
    scope['refs'][id(c)]=c
    identity=values(c,ID);ctx=c.get('v178_context') or {}
    alt=ctx.get('alt_trend_v1') or {}
    context=values(ctx,CONTEXT)
    context.update(values(alt,('h1_side','m15_side','confirmation','relative_repair','relative_conflict')))
    context.update(alt_status=scalar(alt.get('status')),alt_asof=clock(alt.get('asof'),now))
    source=values(c,SOURCE)
    for k in ('signal_known_ts','quote_ts'):source[k]=clock(source[k],now)
    frozen=c.get('primary_target_frozen')
    frozen=[scalar(x) for x in frozen] if type(frozen) is list and len(frozen)==8 else None
    event=identity['signal_event_key']
    complete=all(identity[k] is not None for k in ID)
    entry=dict(identity=identity,variant_id=hashval([identity[k] for k in ID]) if complete else None,
        event_id=event,raw_index=raw_id if type(raw_id) is int and raw_id>0 else None,
        source=source,frozen=frozen,context=context,
        residual=values(ctx.get('residual'),RESIDUAL),
        funded=dict(phase='NOT_EVALUATED',scope=None,step_source=None,asof=now,**dict.fromkeys(FUNDS+COST+ROUND+MARGIN)),
        prior_funded=None,prior_liquidation=None,liquidation=dict.fromkeys(LIQ),category=dict(**dict.fromkeys(CAT),triggers=None),
        placement=dict.fromkeys(PLACEMENT))
    entry['residual']['asof']=clock(entry['residual']['asof'],now)
    scope['rows'][id(c)]=entry
@safe
def replacement(scope,original,staged):
    if id(original) not in scope['rows'] or id(staged) in scope['aliases']:raise ValueError('unbound replacement')
    scope['aliases'][id(staged)]=id(original);scope['refs'][id(staged)]=staged
@safe
def recheck(scope,c):
    r=_row(scope,c)
    if r is None:return
    i=id(c)
    if i in scope['rechecks']:raise ValueError('duplicate recheck')
    scope['rechecks'].add(i)
@safe
def begin(scope,c,now):
    r=_row(scope,c)
    if r is None:return
    f=r['funded']
    if f['phase']=='ACTUAL_FINAL':
        if id(c) not in scope['rechecks'] or r['prior_funded'] is not None:raise ValueError('duplicate actual evaluation')
        scope['rechecks'].remove(id(c))
        r['prior_funded']=dict(f);r['prior_liquidation']=dict(r['liquidation'])
        r['liquidation']=dict.fromkeys(LIQ)
        f.update(dict.fromkeys(FUNDS+COST+ROUND+MARGIN))
        f['step_source']='SCANNER_RECHECK'
    else:f['step_source']='RANK_PRECHECK'
    if now!=f['asof']:raise ValueError('mixed decision clock')
    f.update(phase='ACTUAL_FINAL',scope='REPLACEMENT_TRIAL' if id(c) in scope['aliases'] else 'DIRECT')
@safe
def leverage_trial(scope,original,trial,leverage):
    """Capture one existing native sizing attempt in private scratch state.
    Does not create a candidate, mutate candidates, or call sizing again.
    """
    r=_row(scope,original)
    if r is None:return
    i=id(trial)
    if (r['funded']['phase']!='ACTUAL_FINAL' or i in scope['trials'] or
            i in scope['rows'] or i in scope['aliases'] or i==id(original) or
            type(leverage) is not int or not 1<=leverage<=10):
        raise ValueError('unbound leverage trial')
    scope['refs'][i]=trial
    scope['trials'][i]={'owner':id(original),'row':{'funded':{**r['funded'],'leverage':leverage},
                                                   'liquidation':dict(r['liquidation'])}}
@safe
def select_leverage_trial(scope,original,trial):
    """Commit only the exact object whose return or rejection was selected.
    Discard all other attempts. No public trace fields or extra evaluations.
    """
    r=_row(scope,original)
    if r is None:return
    record=scope['trials'].get(id(trial))
    if record is None or record['owner']!=id(original):raise ValueError('selected leverage trial absent')
    r['funded']=dict(record['row']['funded'])
    r['liquidation']=dict(record['row']['liquidation'])
    for i in list(scope['trials']):
        if scope['trials'][i]['owner']==id(original):
            del scope['trials'][i]
            scope['refs'].pop(i,None)
@safe
def fields(scope,c,**kw):
    r=_row(scope,c)
    if r is None or r['funded']['phase']!='ACTUAL_FINAL':return
    if not set(kw)<=set(FUNDS+COST+ROUND+MARGIN):raise ValueError('unknown funded field')
    r['funded'].update({k:numeric(v) for k,v in kw.items()})
@safe
def clear_unknown_quantity(scope,c):
    """No valid size was returned by the actual later native attempt."""
    r=_row(scope,c)
    if r is None or r['funded']['phase']!='ACTUAL_FINAL':return
    r['funded'].update(dict.fromkeys(ROUND+MARGIN))
@safe
def attempted_quantity(scope,c,z,lev,side,entry,tp,loss_cost,gain_cost,heat):
    """Record a lower-step native attempt that actually lost venue evidence.
    Observer arithmetic is isolated under safe(), never executed when OFF.
    """
    planned=z['reserve_usd'];profit=z['qty']*(side*(tp-entry)-gain_cost)
    margin=max(z['notional']/lev+z['qty']*loss_cost,z['notional']/lev+(z['notional']/entry)*loss_cost)
    fields(c,contracts=z['contracts'],step=z['contract_step'],contract_size=z['contract_size'],qty=z['qty'],
           notional=z['notional'],side_heat=heat,planned_loss=planned,net_tp=profit,
           net_rr=profit/planned if planned>0 else None,reserved_new_margin=margin)
@safe
def category(scope,c,result):
    r=_row(scope,c)
    if r is None or result is None:return
    if type(result) is not dict:raise ValueError('category schema')
    tr=result.get('triggered_guards')
    if type(tr) is not list or len(tr)>16 or any(type(x) is not str or not x.startswith('CAT_A_') or len(x)>100 for x in tr):raise ValueError('category reasons')
    r['category']={**values(result,CAT),'net_rr':scalar((result.get('rr_audit') or {}).get('net_rr')),'triggers':list(tr)}
@safe
def liquidation(scope,c,reason,proof):
    r=_row(scope,c)
    if r is None:return
    status=('UNKNOWN' if reason=='ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN' else
            'PASS' if reason is None and type(proof) is dict else 'FAIL' if reason else None)
    r['liquidation']={'status':status,'reason':scalar(reason)}
@safe
def placed(scope,c,a):
    r=_row(scope,c)
    if r is None or type(a) is not dict:return
    r['placement']=values(a,PLACEMENT)
@safe
def finish(scope,targets,detail,trace,pools):
    if scope['finished'] or len(targets)!=len(detail) or scope['trials']:raise ValueError('duplicate/mixed finish or incomplete leverage evaluation')
    scope['finished']=True
    receipts=[]
    for (_,c,o),d in zip(targets,detail):
        r=scope['rows'].get(id(c))
        if r is None:raise ValueError('missing candidate capture')
        # No mutation of candidate or public V1 trace.
        receipts.append(dict(target_id=d['id'],outcome=d['outcome'],preview=values(o,('preview_eligible','money_ok','net_tp_usd','planned_loss_usd')),stages=[id(c) in p for p in pools],**r))
    if len(receipts)!=len(scope['rows']):raise ValueError('unmatched candidate')
    trace.append(dict(version=VERSION,status='INCOMPLETE' if scope['failed'] else 'OBSERVED',rows=receipts))

# Reader-side strict envelope validation. No arbitrary extra fields or public extension.
def validate(rows,targets,asof):
    def req(ok):
        if not ok:raise ValueError('PRIVATE_CANDIDATE_V2_HOLD')
    def scalars(d,keys):
        req(type(d) is dict and set(d)==set(keys))
        for k,v in d.items():req(v is None or scalar(v)==v)
    req(type(rows) is list and type(targets) is list and len(rows)==len(targets)<=10000)
    def numeric_fields(d,keys):
        for k in keys:req(d[k] is None or numeric(d[k]) is not None)
    def text_fields(d,keys):
        for k in keys:req(d[k] is None or type(d[k]) is str)
    seen=set()
    for r,t in zip(rows,targets):
        req(type(r) is dict and set(r)=={'target_id','outcome','identity','variant_id','event_id','raw_index','source','frozen','context','residual','funded','liquidation','category','placement','preview','stages','prior_funded','prior_liquidation'})
        req(r['target_id']==t['id'] and r['outcome']==t['outcome'] and r['target_id'] not in seen);seen.add(r['target_id'])
        scalars(r['preview'],('preview_eligible','money_ok','net_tp_usd','planned_loss_usd'))
        req(type(r['stages']) is list and len(r['stages'])==6 and all(type(x) is bool for x in r['stages']))
        stages=r['stages'];outcome=r['outcome']
        req(stages[-1]==(outcome=='ADMITTED') and all(not later or earlier for earlier,later in zip(stages,stages[1:])))
        if not stages[4]:
            req(outcome not in ('NOT_SELECTED','NATIVE_ADMISSION_NOT_OBSERVED','NATIVE_REPLACEMENT_PORTFOLIO_CAP','ALFA_PRIMARY_NET_TP_LT_10','ALFA_PRIMARY_NET_RR_LT_1_93','ALFA_PRIMARY_NET_RR_GT_2_50','ALFA_PRIMARY_NET_RR_GT_5_00','ALFA_PRIMARY_NET_RR_UNKNOWN','ALFA_PRIMARY_GROSS_RR_LT_2_00','ALFA_PRIMARY_GROSS_RR_UNKNOWN','ALFA_PRIMARY_DYNAMIC_LIMIT_NET_TP_UNVERIFIED'))
            if stages[2] and not stages[3]:req(outcome=='BTC_PRESSURE_FILTER')
            elif stages[1] and not stages[2]:req(outcome=='SIGNAL_GATE_FILTER')
            elif stages[0] and not stages[1]:req(outcome=='ADMISSION_UNAVAILABLE')
        if r['funded']['phase']=='ACTUAL_FINAL':req(stages[4])
        ident=r['identity'];scalars(ident,ID)
        numeric_fields(ident,('entry','stop','tp'));text_fields(ident,('symbol','signal_event_key','signal_id','v167_route','model_schema','order_type'))
        req(ident['side'] is None or type(ident['side']) is int and ident['side'] in (-1,1))
        req(ident['symbol']==t['symbol'] and ident['v167_route']==t['route'])
        # V1 geometry is final; V2 freezes pre-money geometry. Any mutation becomes HOLD.
        for k in ('signal_event_key','signal_id','side','order_type','entry','stop','tp'):req(ident[k]==t['geometry'][k])
        req(r['event_id']==ident['signal_event_key'])
        req(r['variant_id']==(hashval([ident[k] for k in ID]) if all(ident[k] is not None for k in ID) else None))
        raw=t['raw_id'];req(r['raw_index']==(int(raw.rsplit(':',1)[1]) if raw is not None else None))
        scalars(r['source'],SOURCE);scalars(r['context'],CONTEXT);scalars(r['residual'],RESIDUAL)
        numeric_fields(r['source'],('signal_known_ts','quote_ts','v168_barrier_count','tick'));numeric_fields(r['residual'],RESIDUAL)
        text_fields(r['source'],('primary_target_origin','target_kind','v168_tp_band'))
        req(r['source']['v177_two_step_limit'] is None or type(r['source']['v177_two_step_limit']) is bool)
        numeric_fields(r['context'],('local_side','local_er','local_move_atr','btc_side','h1_side','m15_side','alt_asof'))
        for k in ('relative_repair','relative_conflict'):req(r['context'][k] is None or type(r['context'][k]) is bool)
        for stamp in (r['source']['signal_known_ts'],r['source']['quote_ts'],r['context']['alt_asof'],r['residual']['asof']):req(stamp is None or clock(stamp,asof)==stamp)
        frozen=r['frozen'];req(frozen is None or type(frozen) is list and encoded(frozen)==encoded([ident[k] for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')]))
        def funded(f):
            scalars(f,('phase','scope','step_source','asof')+FUNDS+COST+ROUND+MARGIN)
            numeric_fields(f,FUNDS+COST+ROUND+MARGIN)
            for k in set(FUNDS+COST+ROUND+MARGIN)-{'funding_rate','funded_balance','funded_equity','net_tp','net_rr'}:
                req(f[k] is None or f[k]>=0)
            for k in ('used_slots','free_slots'):req(f[k] is None or type(f[k]) is int and 0<=f[k]<=2)
            req(type(f['asof']) is int and f['asof']==asof and f['phase'] in ('ACTUAL_FINAL','NOT_EVALUATED'))
            if f['phase']=='NOT_EVALUATED':req(f['scope'] is None and f['step_source'] is None and all(f[k] is None for k in FUNDS+COST+ROUND+MARGIN))
            else:req(f['scope'] in ('DIRECT','REPLACEMENT_TRIAL') and f['step_source'] in ('RANK_PRECHECK','SCANNER_RECHECK'))
        f=r['funded'];funded(f)
        pf=r['prior_funded'];pl=r['prior_liquidation']
        if f['step_source']=='SCANNER_RECHECK':
            funded(pf);scalars(pl,LIQ);req(pf['step_source']=='RANK_PRECHECK' and pf['scope']==f['scope'])
        else:req(pf is None and pl is None)
        def liq_result(d):
            scalars(d,LIQ);status,reason=d['status'],d['reason']
            if status=='UNKNOWN':req(reason=='ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN')
            elif status=='FAIL':req(type(reason) is str and bool(reason) and reason!='ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN')
            else:req(status in (None,'PASS') and reason is None)
        liq_result(r['liquidation'])
        if pl is not None:liq_result(pl)
        cat=r['category'];req(type(cat) is dict and set(cat)==set(CAT+('triggers',)))
        scalars({k:cat[k] for k in CAT},CAT);tr=cat['triggers']
        req(tr is None or type(tr) is list and len(tr)<=16 and len(set(tr))==len(tr) and all(type(x) is str and x.startswith('CAT_A_') and len(x)<=100 for x in tr))
        if tr is not None:req(type(cat['allowed']) is bool and (not tr if cat['allowed'] else cat['primary_reason'] in tr))
        scalars(r['placement'],PLACEMENT)
        p=r['placement']
        if r['outcome']!='ADMITTED':req(all(x is None for x in p.values()))
        else:
            # No fabricated order IDs: if native linkage not captured, entire private stage HOLD.
            req((ident['signal_id'] is None or p['trade_id']==ident['signal_id']) and type(p['placed_ts']) is int and p['placed_ts']>0 and p['signal_event_key']==ident['signal_event_key'] and p['signal_id']==ident['signal_id'] and p['entry']==ident['entry'] and p['tp']==ident['tp'] and p['initial_stop']==ident['stop'] and p['phase'] in ('OPEN','PENDING_LIMIT') and p['placed_ts']==asof and (p['opened_ts']==asof if p['phase']=='OPEN' else p['opened_ts'] is None))
    return True
