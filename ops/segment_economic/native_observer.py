"""Detached native observer, exactly one existing primary invocation; no disk or network.
Never treats native trace as actual Shadow executions. Producer signature/delivery outside.
"""
import hashlib,json,math
from collections import Counter
from dataclasses import dataclass
from contextlib import contextmanager
from alfa_decision_audit import capture_private,VERSION
import alfa_candidate_receipts_v2 as candidate_v2

class Hold(ValueError):pass
def req(x):
    if not x:raise Hold('PRIVATE_OBSERVATION_HOLD')
def count(i):return type(i) is int and 0<=i<=1000000
def raw(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(v):return hashlib.sha256(v).hexdigest()
@dataclass(frozen=True)
class Observed:
    state:object
    stage:bytes|None
    status:str
def encode_stage(trace,state,run_id):
    req(type(run_id) is str and run_id.isascii() and run_id.isdecimal() and str(int(run_id))==run_id and 0<int(run_id)<2**63)
    req(type(state) is dict and state.get('main_status')=='OK' and type(state.get('updated_ts')) is int and
        (state.get('alfa_runtime') or {}).get('mode')=='PAPER' and (state.get('alfa_runtime') or {}).get('project')=='ALFA'
        and (state.get('alfa_runtime') or {}).get('instance')=='87ce9395a35a493788c238a09162ebd1' and
        (state.get('health') or {}).get('run_id')==run_id and (state.get('health') or {}).get('source')=='GITHUB_ACTIONS'
        and (state.get('health') or {}).get('run_attempt')=='1')
    a=(state.get('main_summary') or {}).get('decision_audit')
    req(type(a) is dict and a.get('version')==VERSION and a.get('asof_ts')==state['updated_ts']
        and a.get('status')=='OBSERVED' and count(a.get('observer_errors')) and a['observer_errors']==0)
    req(type(trace) is list and len(trace)==1 and type(trace[0]) is dict)
    tr=trace[0];req(set(tr)=={'version','asof_ts','market','raw_candidates','targets','route_results'}
                    and tr['version']==VERSION and tr['asof_ts']==a['asof_ts'])
    m,r,t,rr=tr['market'],tr['raw_candidates'],tr['targets'],tr['route_results']
    req(type(m) is dict and type(rr) is dict and type(r) is list and type(t) is list and
        set(m)==set(rr) and all(type(symbol) is str and symbol for symbol in m))
    req(all(count(a.get(k)) for k in ('symbols','raw_candidates','target_count','admitted_count')) and
        (len(m),len(r),len(t))==(a['symbols'],a['raw_candidates'],a['target_count']))
    # Schema is intentionally strict: an unknown new payload field cannot introduce secret values.
    # Whitelist ONLY scalar native geometry/sizing/costs, decisions and aggregate quote/flow, no bars.
    def fields(src,keys):
        req(type(src) is dict and set(src)==set(keys));out={}
        for k in keys:
            x=src[k]
            req(x is None or type(x) in (int,bool) or (type(x) is float and math.isfinite(x)) or
                (type(x) is str and len(x)<=200))
            out[k]=x
        return out
    def txt(x):req(type(x) is str and 0<len(x)<=220);return x
    ids=set();successors=set();stamps={};rc=Counter();tc=Counter();qc=Counter()
    geo=('signal_id','signal_event_key','side','order_type','entry','stop','tp')
    for i,q in enumerate(r,1):
        req(type(q) is dict and set(q)=={'id','symbol','route','geometry','result'} and q['symbol'] in m and q['id']==f"{a['asof_ts']}:{q['symbol']}:raw:{i}" and q['id'] not in ids)
        fields(q['geometry'],geo+('status',));txt(q['route']);ids.add(q['id']);rc[txt(q['result'])]+=1
    for i,q in enumerate(t,1):
        req(type(q) is dict and set(q)=={'id','raw_id','symbol','route','outcome','geometry','sizing','costs'} and
            q['symbol'] in m and q['id']==f"{a['asof_ts']}:{q['symbol']}:target:{i}" and q['id'] not in successors and
            (q['raw_id'] is None or q['raw_id'] in ids))
        successors.add(q['id']);txt(q['route']);tc[txt(q['outcome'])]+=1
        if q['raw_id'] is not None:req(q['raw_id'].startswith(f"{a['asof_ts']}:{q['symbol']}:raw:"))
        fields(q['geometry'],geo+('risk','rr'))
        fields(q['sizing'],('contracts','contract_size','position_usdt','portfolio_reserved_risk_usd','v168_net_tp_usd','alfa_target10_policy','alfa_target10_min_net_tp_usd'))
        fields(q['costs'],('fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate'))
    req(dict(rc)==a.get('raw_dispositions') and dict(tc)==a.get('target_outcomes') and tc['ADMITTED']==a['admitted_count'])
    for sy,d in rr.items():
        req(type(d) is dict and all(type(k) is str and type(v) is str and len(k)<=140 and 0<len(v)<=220 for k,v in d.items()))
        qc.update(d.values())
    req(dict(qc)==a.get('route_status_counts'))
    for sy,d in m.items():
        req(type(d) is dict and set(d)=={'closed_bars','quote','quote_fresh','spread','executable_size','flow','closed_bar_coverage'})
        q=fields(d['quote'],('quote_ts','price','bid','ask','quote_valid','analysis_fresh','trend_tick_valid','tick'))
        flow=fields(d['flow'],('depth_ts','depth_received_ts','trade_ts','trade_received_ts','trade_count','depth_qty_imbalance','trade_imbalance'))
        req(type(d['quote_fresh']) is bool and d['executable_size'] is None and (d['spread'] is None or type(d['spread']) in (int,float)))
        stamps[sy]=dict(quote=q,quote_fresh=d['quote_fresh'],spread=d['spread'],executable_size=None,flow=flow)
    out=raw(dict(version='ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V1',asof_ts=a['asof_ts'],ordinary_run=int(run_id),
        main_observer_sha256=digest(raw(a)),primary_state_semantic_sha256=digest(raw(state)),
        coverage='IMPLEMENTED_NATIVE_HOOKS_ONLY',financial_results=None,model_executions=None,
        raw_candidates=r,targets=t,route_results=rr,market=stamps))
    req(len(out)<=3*1024*1024);return out
def observe_one(runner,args,kw,run_id,*,capture=capture_private,encoder=encode_stage):
    # No scanner retry, even if a secondary context enters/exits incorrectly. Exceptions from
    # the primary runner propagate unmasked; observer failure only suppresses the private stage.
    try:ctx=capture();trace=ctx.__enter__()
    except Exception:return Observed(runner(*args,**kw),None,'OBSERVATION_UNAVAILABLE')
    try:state=runner(*args,**kw)
    except BaseException as exc:
        try:ctx.__exit__(type(exc),exc,exc.__traceback__)
        except BaseException:pass
        raise
    try:
        ctx.__exit__(None,None,None)
        return Observed(state,encoder(trace,state,run_id),'NATIVE_OBSERVATION_STAGED')
    except Exception:return Observed(state,None,'PRIMARY_COMMITTED_PRIVATE_UNKNOWN')
def verify_committed(observed,public_blob_bytes,run_id):
    req(type(observed) is Observed and observed.status=='NATIVE_OBSERVATION_STAGED' and type(observed.stage) is bytes)
    state=json.loads(public_blob_bytes);s=json.loads(observed.stage)
    req(type(public_blob_bytes) is bytes and state==observed.state and
        digest(raw(state))==s['primary_state_semantic_sha256'] and s['main_observer_sha256']==digest(raw(state['main_summary']['decision_audit']))
        and s['ordinary_run']==int(run_id) and state['health']['run_id']==run_id and s['asof_ts']==state['updated_ts'])
    return digest(observed.stage)


@contextmanager
def capture_private_v2():
    with candidate_v2.capture(),capture_private() as trace:
        yield trace

def encode_stage_v2(trace,state,run_id):
    req(type(trace) is list and len(trace)==2)
    out=json.loads(encode_stage(trace[:1],state,run_id))
    extra=trace[1]
    req(type(extra) is dict and set(extra)=={'version','status','rows'} and extra['version']==candidate_v2.VERSION and extra['status']=='OBSERVED')
    candidate_v2.validate(extra['rows'],out['targets'],out['asof_ts'])
    out.update(version='ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2',candidate_receipts=extra)
    result=raw(out);req(len(result)<=3*1024*1024);return result

def observe_one_v2(runner,args,kw,run_id):
    """Explicit OFF-by-default adapter; caller needs separately authenticated custody."""
    return observe_one(runner,args,kw,run_id,capture=capture_private_v2,encoder=encode_stage_v2)

def validate_stage_v2(decisions):
    req(decisions.get('version')=='ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2'
        and type(decisions.get('candidate_receipts')) is dict)
    extra=decisions['candidate_receipts']
    req(set(extra)=={'version','status','rows'} and extra['version']==candidate_v2.VERSION and extra['status']=='OBSERVED')
    candidate_v2.validate(extra['rows'],decisions['targets'],decisions['asof_ts'])
