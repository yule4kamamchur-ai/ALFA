"""Offline-only D book for TARGET10 Adaptive. No scanner launcher, I/O or transport.

Upstream must first authenticate the immutable source and supply the corresponding
already captured feed; this library does NOT prove Git/App delivery. No continuous runner.
"""
from contextvars import ContextVar
from copy import deepcopy
from hashlib import sha256
import json
import math
import re

VERSION='D_ADAPTIVE_SHADOW_4'
BASE='d746555a7bf3b1e228092ff0cfc8ef4c1dd63437'
MARK='alfa_d_lineage'
SCOPE='OFFLINE_PRIVATE_D'
_SIZE=ContextVar('isolated_adaptive_size',default=None)
_SOURCE=ContextVar('isolated_adaptive_source',default=None)

def finite(v):return type(v) in (float,int) and math.isfinite(v)
def digest(obj):return sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def new():
    return dict(version=VERSION,base=BASE,book={'_isolated_d':VERSION},
                opening_balance_usdt=100.,cursor=None,receipts=[])
def _key(c):
    return [c.get(k) for k in ('symbol','signal_event_key','signal_id','side','v167_route','model_schema','order_type','entry','stop','tp')]
def lineage(c,now):
    s=_SOURCE.get()
    if s is None:raise ValueError('No private source')
    cand=digest(['candidate',_key(c)])
    dec=digest(['decision',VERSION,cand,*s,now]);att=digest(['attempt',dec])
    return dict(policy=VERSION,book='D',source_commit=s[0],cycle_id=s[1],source_feed_sha256=s[2],
                asof_ts=now,candidate_id=cand,decision_id=dec,attempt_id=att,
                native_signal_id=c['signal_id'],native_event_id=c['signal_event_key'])
def quantity(c):
    v=_SIZE.get()
    if v is not None and v[0]!=_key(c):raise ValueError('native size requested for a different candidate')
    return v[1] if v is not None else None
PUBLIC_TICKER='https://api.mexc.com/api/v1/contract/ticker'

def wire_funding(row):
    """Before any native float(default) conversion, preserve zero vs missing/invalid."""
    if not isinstance(row,dict) or not isinstance(row.get('symbol'),str):return None
    raw=row.get('fundingRate');stamp=row.get('timestamp')
    try:
        if type(raw) not in (int,float,str) or type(stamp) not in (int,str):return None
        if type(stamp) is str and not stamp.isdecimal():return None
        rate=float(raw);stamp=int(stamp)
        if not math.isfinite(rate) or stamp<=0:return None
        if stamp<10000000000:stamp*=1000
    except (ValueError,OverflowError,TypeError):return None
    return {'source':PUBLIC_TICKER,'symbol':row['symbol'],'rate':rate,'exchange_ts':stamp,'wire_type':type(raw).__name__}

class TickerWitness:
    """Private one-cycle tap of an already authorized fetcher. NEVER calls separately or mutates a response.
    Invoked only by an explicit caller; sealed feed contains no full tickers or credentials.
    A failed tap cannot affect fetcher's result/supervision; it cannot create positive evidence.
    """
    def __init__(self,fetcher):
        self.fetcher=fetcher;self.ticks=None;self.ambiguous=False;self.sealed=False;self.ticker_calls=0
    def __call__(self,url,*args,**kwargs):
        if url==PUBLIC_TICKER:
            self.ticker_calls+=1
            if self.ticker_calls!=1 or self.sealed:self.ambiguous=True
        result=self.fetcher(url,*args,**kwargs)
        if url==PUBLIC_TICKER and not self.ambiguous:
            try:
                ok=(type(result) is dict and result.get('success') is True
                    and type(result.get('code')) is int and result['code']==0
                    and type(result.get('data')) is list and bool(result['data']))
                if not ok:self.ambiguous=True
                else:
                    rows=result['data']
                    ticks={}
                    for row in rows:
                        if not isinstance(row,dict) or not isinstance(row.get('symbol'),str):continue
                        sym=row['symbol']
                        if sym in ticks:ticks[sym]=None
                        else:ticks[sym]=wire_funding(row)
                    self.ticks=ticks
            except Exception:self.ambiguous=True
        return result
    def seal(self,feed):
        if self.sealed:raise ValueError('ticker witness already consumed')
        if len(feed)!=1 or len(feed[0])!=4:raise ValueError('one captured scan required')
        sc,state,raw,flow=feed[0]
        inputs=deepcopy(raw);self.sealed=True
        for sym,row in inputs.items():
            if isinstance(row,dict):
                row['_v164_d_wire_funding']=deepcopy((self.ticks or {}).get(sym)) if not self.ambiguous else None
        return [(sc,deepcopy(state),inputs,deepcopy(flow))]

def bind_market_evidence(pool,raw_inputs,now):
    """D-only: never accept scalar funding normalized from missing ticker data to zero.
    Use same-symbol native raw ticker snapshot from this captured feed, including its quote clock.
    This binds observation time, not a forthcoming settlement time; future payments remain unknown.
    """
    out=[]
    for c in pool:
        raw=raw_inputs.get(c.get('symbol'))
        item={**c,'_d_funding':None}
        if isinstance(raw,dict):
            qt=raw.get('quote_ts');r=raw.get('_v164_funding');wire=raw.get('_v164_d_wire_funding')
            if (isinstance(wire,dict) and wire.get('source')==PUBLIC_TICKER
                and wire.get('wire_type') in ('int','float','str')
                and type(wire.get('exchange_ts')) is int and wire['exchange_ts']==qt
                and finite(wire.get('rate')) and wire['rate']==r and wire.get('symbol')==c.get('symbol')
                and raw.get('symbol')==c.get('symbol') and type(qt) is int and qt==c.get('quote_ts')
                and 0<=now-qt<=60000 and raw.get('quote_valid') is True and finite(r)
                and finite(c.get('funding_rate')) and r==c['funding_rate']):
                item['_d_funding']={'source':'MEXC_NATIVE_TICKER','symbol':c['symbol'],'quote_ts':qt,'rate':r}
        out.append(item)
    return out

def inputs_ok(c,now):
    ev=c.get('_d_funding') or {}
    if (c.get('v168') is not True or not isinstance(ev,dict) or ev.get('source')!='MEXC_NATIVE_TICKER'
            or ev.get('symbol')!=c.get('symbol') or ev.get('quote_ts')!=c.get('quote_ts')
            or not finite(ev.get('rate')) or ev['rate']!=c.get('funding_rate')):return False
    if not all(isinstance(c.get(k),str) and bool(c[k]) for k in ('symbol','signal_id','signal_event_key','v167_route','model_schema')):return False
    if type(c.get('signal_known_ts')) is not int or not 0<c['signal_known_ts']<=now:return False
    if type(c.get('quote_ts')) is not int or not 0<=now-c['quote_ts']<=60000:return False
    if c.get('quote_valid') is not True or c.get('analysis_fresh') is not True:return False
    required=('entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate')
    if not all(finite(c.get(k)) and c[k]>=0 for k in required) or not finite(c.get('funding_rate')):return False
    if any(not finite(c.get(k)) or c[k]<0 for k in ('fee_rate','slippage_rate')) or c.get('tp1_enabled') or c.get('tp1_hit'):return False
    return True

def size_ok(c,z,b,p,now):
    """Pre-entry envelope at the current D-book mark; includes stressed costs."""
    if b.get('_isolated_d')!=VERSION or b.get('_v168_asof')!=now or not inputs_ok(c,now):return False
    try:
        rr=c['side']*(c['tp']-c['entry'])/c['risk']
        r,n,m=p.exposure({**c,'sizing':z,'initial_stop':c['stop'],'phase':'PENDING_LIMIT'},now)
        used,nom,margin=p.reservations(b,now);cap=p.budget(b);tp=z['v168_net_tp_usd']
        return (all(finite(v) for v in (rr,r,n,m,tp,used,nom,margin,cap['deposit_usdt'],cap['notional_usd']))
             and p.risk_slots(b,now,cap)['free_slots']>0 and 0<r<=7.5 and 0<m<=33.33
             and used+r<=min(15.,cap['risk_usd']) and margin+m<=cap['deposit_usdt']
             and n+nom<=cap['notional_usd'] and tp>=10 and rr>=1.93 and tp>=1.93*r)
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):return False

def nominate(sc,b,pool,now,diag,cancels,bars,baseline_history):
    import mexc_profit_v168 as p
    import alfa_target10_adaptive as a
    from alfa_target10_shadow import current_policy
    if current_policy()!='D' or b.get('_isolated_d')!=VERSION or _SOURCE.get() is None:raise ValueError('isolated D only')
    # Do not pass incomplete candidates to the planner's numerical sizing routines.
    good=[c for c in pool if inputs_ok(c,now)]
    from alfa_target10_segment_guard import budget_unknown
    unresolved=max(performance(b)['unknown'],budget_unknown(p.rows(b,'_history'),p.positions(b),now))
    plan=(dict(report={'status':'ACCOUNT_ECONOMICS_UNRESOLVED','unknown_closed':unresolved},picks=[])
          if unresolved else a.plan(good,b,baseline_history,bars,now,shadow=True,choice_gate=size_ok))
    rows=[];selected=[];decisions={}
    for c in good:
        cid=digest(_key(c))
        if cid in decisions:raise ValueError('duplicate final candidate')
        decisions[cid]=dict(lineage(c,now),attempt_id=None,decision='NOT_SELECTED',
                            evidence=a.evidence(c,baseline_history,now,shadow=True)['status'])
    for pick in plan['picks']:
        c=pick['candidate'];z=pick['sizing'];q=z['contracts']
        ident={**lineage(c,now),'observed_funding':deepcopy(c['_d_funding'])};rec=decisions[digest(_key(c))]
        if not size_ok(c,z,b,p,now) or q<pick['baseline_contracts']:raise ValueError('planner output violates constraints')
        token=_SIZE.set((_key(c),q))
        try: admitted=p.admit_ranked(sc,b,[c],now,diag,cancels,None)
        finally:_SIZE.reset(token)
        rec.update(attempt_id=ident['attempt_id'],decision='NATIVE_REJECTED')
        if not admitted:continue
        active=b[p.slot(c['symbol'])+'_active']
        if (active['phase']!='OPEN' or active['trade_id']!=c['signal_id']
              or active.get('signal_event_key')!=c['signal_event_key']
              or any(active.get(k)!=c.get(k) for k in ('entry','tp','stop'))
              or active.get('tp1_enabled') or active.get('tp1_hit')
              or any(active['sizing'].get(k)!=z.get(k) for k in
                     ('contracts','v168_net_tp_usd','portfolio_reserved_risk_usd','position_usdt','v168_funding_reserve_rate'))):
            raise ValueError('native execution disagrees with reviewed plan')
        active[MARK]=deepcopy(ident)
        active['sizing']['alfa_target10_policy']=VERSION
        rec.update(decision='NATIVE_SHADOW_OPEN',native_trade_id=active['trade_id'],
                   quantity=q,net_tp_usdt=z['v168_net_tp_usd'],planned_risk_usdt=z['portfolio_reserved_risk_usd'])
        selected.extend(admitted)
    for c in pool:
        if inputs_ok(c,now):rows.append(decisions[digest(_key(c))])
        else:
            # Missing IDs remain unknown, never invent a match.
            ident={'native_signal_id':c.get('signal_id'),'native_event_id':c.get('signal_event_key')}
            if all(ident.values()):ident.update(lineage(c,now))
            rows.append(dict(**{k:v for k,v in ident.items() if k!='attempt_id'},decision='INPUT_UNKNOWN',attempt_id=None))
    return selected,dict(plan['report'],book='D',version=VERSION,mode=SCOPE,final_pool=rows,promotion_evidence=False)

def performance(book):
    """All closed native D positions and modeled-cost-complete subset, never venue fills."""
    import mexc_profit_v168 as p
    hist=p.rows(book,'_history')
    if book.get('archived',{}).get('trades',0):raise ValueError('full D history required; join archives before reporting')
    known=[];keys=set()
    for h in hist:
        info=h.get(MARK) or {}
        if info.get('policy')!=VERSION or info.get('book')!='D' or not info.get('attempt_id') or info['attempt_id'] in keys:raise ValueError('missing/duplicate or foreign terminal attribution')
        keys.add(info['attempt_id'])
        if h.get('trade_id')!=info.get('native_signal_id') or h.get('signal_event_key')!=info.get('native_event_id'):raise ValueError('inconsistent D terminal identity')
        if h.get('quality')=='OBSERVED_M1' and h.get('cost_status')==p.GOOD_FUND and h.get('close_origin')=='BOT' and not h.get('tp1_hit') and finite(h.get('net_usd')):known.append(h['net_usd'])
    w=sum(v for v in known if v>0);loss=-sum(v for v in known if v<0)
    return dict(modelled_closed=len(hist),cost_complete=len(known),unknown=len(hist)-len(known),
                subset_net_usdt=round(sum(known),8) if known else None,
                net_usdt_all=round(sum(known),8) if known and len(known)==len(hist) else None,
                subset_wr=sum(v>0 for v in known)/len(known) if known else None,
                subset_pf=w/loss if loss else None,promotion_evidence=False)

def feed_digest(feed):
    if len(feed)!=1 or len(feed[0])!=4:raise ValueError('one offline feed required')
    _,state,inputs,flow=feed[0]
    return digest(['ALFA_OFFLINE_NATIVE_FEED_V1',state,inputs,flow])

def advance(prior,feed,baseline_A,*,source_commit,cycle_id,previous_commit,expected_feed_sha256=None,expected_a_sha256=None,expected_prior_d_sha256=None,offline=False):
    """One copy-on-success OFFLINE cycle, sourced from a preverified private A book and captured feed.
    No authorization, persistence, dispatch or authentication is provided by this function.
    Synthetic testing must supply its own explicit fixtures. Never call run_shadow_cycle/run_one here.
    """
    from alfa_target10_shadow import policy
    from mexc_storage_v1716 import archival_cycle
    import mexc_profit_v168 as p
    if offline is not True:raise ValueError('offline only; no deployed transport')
    if (prior.get('version')!=VERSION or prior.get('base')!=BASE or prior.get('opening_balance_usdt')!=100.
         or prior.get('book',{}).get('_isolated_d')!=VERSION or not isinstance(prior.get('receipts'),list)):raise ValueError('unknown D ledger; never reset')
    if expected_prior_d_sha256!=digest(prior) or expected_a_sha256!=digest(baseline_A):raise ValueError('D or A input not bound to independent manifest')
    if not re.fullmatch('[0-9a-f]{40}',source_commit) or not isinstance(cycle_id,str) or not cycle_id:raise ValueError('invalid immutable source reference')
    if not isinstance(expected_feed_sha256,str) or not re.fullmatch('[0-9a-f]{64}',expected_feed_sha256) or expected_feed_sha256!=feed_digest(feed):raise ValueError('feed not bound to independent source manifest')
    sc,state,inputs,flow=feed[0];ts=state.get('updated_ts');last=prior['cursor']
    import mexc_multi_scanner as native_sc
    if sc is not native_sc:raise ValueError('reviewed native scanner module required')
    if type(ts) is not int or ts<=0:raise ValueError('missing cycle time')
    if last is None:
        if previous_commit is not None or prior['receipts'] or prior['book']!=new()['book']:raise ValueError('invalid starting state')
    else:
        if (last['source_commit']!=previous_commit or ts<=last['asof_ts'] or last!=prior['receipts'][-1]['cursor']
               or last.get('d_book_sha256')!=digest(prior['book'])
               or prior['book'].get('cycles')!=len(prior['receipts']) or prior['book'].get('last_run_ts')!=last['asof_ts']):raise ValueError('invalid chronology')
    if any(x['cursor']['source_commit']==source_commit or x['cursor']['cycle_id']==cycle_id for x in prior['receipts']):raise ValueError('duplicate input')
    if (not isinstance(baseline_A,dict) or baseline_A.get('version')!='ALFA_TARGET10_SHADOW_V1'
            or set(baseline_A.get('books',{}))!={'A','B','C'}):raise ValueError('separate baseline A ledger required')
    from alfa_target10_shadow import _validate
    _validate(baseline_A)
    if baseline_A['last_ts'] is not None and baseline_A['last_ts']>=ts:raise ValueError('A history must predate D cycle')
    working=deepcopy(prior);b=working['book']
    t=_SOURCE.set((source_commit,cycle_id,expected_feed_sha256,expected_a_sha256,expected_prior_d_sha256))
    try:
        with policy('D',deepcopy(p.rows(baseline_A['books']['A'],'_history'))):
            summary=archival_cycle(p.update)(sc,b,deepcopy(state),deepcopy(inputs),allow_new=True,flow=deepcopy(flow))
    finally:_SOURCE.reset(t)
    if summary['asof_ts']!=ts or p.starting_balance(b)!=100. or b.get('cycles')!=len(prior['receipts'])+1:raise ValueError('native D checkpoint mismatch')
    cursor={'source_commit':source_commit,'cycle_id':cycle_id,'asof_ts':ts,'source_feed_sha256':expected_feed_sha256,
            'd_book_sha256':digest(b),'source_a_sha256':expected_a_sha256,'prior_d_sha256':expected_prior_d_sha256}
    working['cursor']=cursor
    working['receipts'].append(dict(cursor=cursor,planner=summary['alfa_target10_adaptive'],metrics=performance(b)))
    return working
