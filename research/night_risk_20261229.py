"""ALFA NIGHT_RISK_20261229 observational research; NO production writes.
Inputs: previously frozen 15-day native60 chart result, native HF raw geometry,
existing verified Binance M1/M5/M15/H1/H4 archive and historical funding archive.
No historical BBO/Depth/liquidation receipt: chart scenario, not native fills.
"""
import os,sys,math,json,hashlib,zipfile,io
from collections import Counter
from bisect import bisect_left,bisect_right
from pathlib import Path
from types import SimpleNamespace
import pyarrow.parquet as pq
from functools import lru_cache
ROOT=Path(os.getenv('ALFA_ARCHIVE_ROOT','/workspace/scratch/763876544703'))
NATIVE=Path(os.getenv('ALFA_NATIVE_ROOT',str(Path(__file__).resolve().parents[1])))
sys.path.insert(0,str(NATIVE))
import mexc_asset_dna_v171 as dna
import mexc_supertrend_v166 as st
from mexc_adaptive_profit_lock import initialize as init_lock
from mexc_runner_v1713 import Context,protect as ret_protect
from mexc_geometry import directional_round
from mexc_opportunity import cost_r
MIN=60000; HOUR=60*MIN; HORIZON=18*HOUR
SOURCE=ROOT/'atlas_native60_eval/results.jsonl'
RAW=ROOT/'atlas_high_freq_research_final/results'
ARCH=ROOT/'atlas_retro_input/Atlas_Binance_USDM_Sep-Nov2026_91d_13_series.zip'
FUND=ROOT/'atlas_retro_input/Atlas_Binance_USDM_Funding_Jun-Nov2026_183d.zip'
ALLOWED_CAT={'CAT_A_HTF_NEUTRAL_BOTH_ZERO','CAT_A_BREAK_ONLY_IN_TRANSITION'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def jsonl(p):return [json.loads(s) for s in p.read_text().splitlines() if s]
@lru_cache(None)
def raw(symbol):return jsonl(RAW/(symbol.split('_')[0]+'.jsonl'))
STEPS={'M1':MIN,'M5':5*MIN,'M15':15*MIN,'H1':HOUR,'H4':4*HOUR}
@lru_cache(None)
def data(symbol,tf):
 step=STEPS[tf];result=[];s=symbol.replace('_','')
 with zipfile.ZipFile(ARCH) as z:
  for mo in ('2026-09','2026-10','2026-11'):
   t=pq.read_table(io.BytesIO(z.read(f'parquet/binance_usdm/{s}/{mo}/{tf}.parquet')),columns=['open_time','open','high','low','close','volume','close_time']).to_pydict()
   assert all(a+step-1==b for a,b in zip(t['open_time'],t['close_time']))
   result.extend(SimpleNamespace(ts=a,open=o,high=h,low=l,close=c,volume=v) for a,o,h,l,c,v in zip(t['open_time'],t['open'],t['high'],t['low'],t['close'],t['volume']))
 ts=[b.ts for b in result]
 assert all(b-a==step for a,b in zip(ts,ts[1:]))
 return ts,result
def subset(symbol,tf,lo,hi):
 ts,bs=data(symbol,tf);step=STEPS[tf]
 return bs[bisect_left(ts,lo):bisect_right(ts,hi-step)]
def bars_dict(xs):return [dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in xs]
@lru_cache(None)
def settle(symbol):
 s=symbol.replace('_','');out=[]
 with zipfile.ZipFile(FUND) as z:
  for mo in ('2026-11',):
   p=f'funding/binance_usdm/{s}/{mo}/settlements.parquet'
   if p not in z.namelist():return None
   t=pq.read_table(io.BytesIO(z.read(p)),columns=['calc_time','last_funding_rate']).to_pydict()
   out.extend(zip(t['calc_time'],t['last_funding_rate']))
 ts,bs=data(symbol,'M1')
 result=[]
 for t,r in sorted(out):
  ix=bisect_right(ts,t-MIN)-1
  if ix>=0 and ts[ix]+MIN<=t:result.append((t,r,bs[ix].close))
 return result
def costs(c,x,stress=1.):
 e=c['entry']; d=c['risk']
 return stress*(cost_r(c,x,partial=False)*d+.0004*max(e,x))
def plan_cost(c,x,stress=1.):return costs(c,x,stress)+c['v168_funding_reserve_rate']*c['entry']*stress
def signed_funding(c,fill,t):
 fs=settle(c['symbol'])
 if fs is None:return None
 return sum(c['side']*r*mark for known,r,mark in fs if fill<known<=t)
def candidate(x):
 rr=raw(x['symbol'])[x['line']-1]; z=rr['entries'][x['entry_index']]
 assert x['entry']==z['entry'] and x['stop']==z['stop']
 c={**x,**{k:z[k] for k in ('entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','funding_rate','ttl_min')}}
 c.update(risk=abs(c['entry']-c['stop']),tick=rr['tick'],unit=rr['contract_size'],order_type=c['order'],raw_zone=rr.get('raw_zone'),quote_proxy_price=rr['quote_proxy_price'],v168_funding_reserve_rate=max(.0006,18*max(0.,c['side']*c['funding_rate'])),v171_runner=True,clean_profile='ALFA_CLEAN_PROFILE_V1')
 assert .006-1e-9<=c['risk']/c['entry']<=.03+1e-9
 assert 1.7-1e-9<=c['rr']<=2.5+1e-8
 if c['order']=='LIMIT':
  assert c['ttl_min']==60 and abs(c['entry']-c['quote_proxy_price'])/c['quote_proxy_price']<=.01+1e-9
 return c
def pick_cohort():
 rows=jsonl(SOURCE); base=[r for r in rows if r['origin']=='NATIVE_BASE']
 # Empty-history comparator; permit exact two Cat A passive reasons only if cost proof is known <=.12.
 good=[r for r in base if r['empty_history_dna_pass'] and r['v176_age']['ok'] and not(set(r['cat_reasons'])-ALLOWED_CAT) and (not r['cat_reasons'] or r['cost_proof']['within_cap']) and (r['rr']>=2-1e-8 or r['cost_proof']['within_cap'])]
 # Deterministic causal first event. Same-clock alternative chosen solely by known net RR.
 d={}; ordered=sorted(good,key=lambda r:(r['now'],-r['net_rr_proxy'],r['symbol'],r['signal']))
 for r in ordered:d.setdefault(r['native_event'],r)
 return base,good,[candidate(r) for r in d.values()]
def touch(side,level,b,profit=False):return (b.high>=level if side==1 else b.low<=level) if profit else (b.low<=level if side==1 else b.high>=level)
def stop_fill(s,level,b):return min(level,b.open) if s==1 else max(level,b.open)
def limit_event(c,b):
 s=c['side'];e=c['entry'];tick=c['tick'];sl=c['stop'];tp=c['tp']
 hit=(b.low<=e-tick+1e-10 if s==1 else b.high>=e+tick-1e-10)
 missed=touch(s,e+.75*(tp-e),b,True)
 if hit and (missed or s*(b.open-sl)<=0):
  return 'UNKNOWN_INTRABAR_ORDER'
 return 'FILL' if hit else 'LIMIT_MISSED_TARGET' if missed else None
def fill_chart(c):
 t=c['now']; s=c['side']; e=c['entry']; tick=c['tick'];sl=c['stop'];tp=c['tp']
 if c['order']=='MARKET':return dict(fill=t,fill_bar=None,deadline=t)
 deadline=t+c['ttl_min']*MIN
 for b in subset(c['symbol'],'M1',t,deadline):
  status=limit_event(c,b)
  if status=='UNKNOWN_INTRABAR_ORDER':
   return dict(fill=None,deadline=b.ts+MIN,status=status,unresolved=True)
  if status=='FILL':return dict(fill=b.ts+MIN,fill_bar=b,deadline=b.ts+MIN)
  if status=='LIMIT_MISSED_TARGET':return dict(fill=None,deadline=b.ts+MIN,status=status)
 return dict(fill=None,deadline=deadline,status='LIMIT_EXPIRED')
def target_lock(c,n,price,stop,accrued,stress):
 # Solve modeled net floor at +2 price-R, directionally round, no retroactive installation.
 s=c['side'];e=c['entry'];d=c['risk'];p=e+s*n*d
 for _ in range(6):p=e+s*(n*d+plan_cost(c,p,stress)+max(0.,accrued))
 q=directional_round(p,c['tick'],s)
 if q<=0 or s*(price-q)<c['tick'] or s*(q-stop)<=c['tick']*.5:return stop
 if s*(q-e)-plan_cost(c,q,stress)-max(0.,accrued)<n*d-1e-8:return stop
 return q
@lru_cache(None)
def model_context(symbol,fill):
 lo=fill-25*24*HOUR; hi=fill+HORIZON
 series={tf:subset(symbol,tf,lo,hi) for tf in ('M5','M15','H1','H4')}
 item={'candles_5m':bars_dict(series['M5']),'candles_15m':bars_dict(series['M15']),'_trend_h1':bars_dict(series['H1']),'_trend_h4':bars_dict(series['H4'])}
 # Supertrend is one-pass causal. Keep just the 500 H1 / 510 M15 bars
 # before fill, then append future bars for known-time lookup.
 trends={}
 for tf in ('M15','H1'):
  step={'M15':15*MIN,'H1':HOUR}[tf];xs=series[tf]
  ix=bisect_right([b.ts+step for b in xs],fill);series_for_st=xs[max(0,ix-500):]
  signals=st.supertrend(series_for_st)
  # Prefix-invariance check before use; exact at representative later cutoff.
  n=len(series_for_st)//2; head=st.supertrend(series_for_st[:n])
  assert signals[:len(head)]==head
  trends[step]=[(r['ts']+step,r) for r in signals]
 return item,trends,Context(item,hi)
def path(c,exit2=False,lock3=False,stress=1.):
 f=fill_chart(c)
 if f['fill'] is None:return dict(status=f['status'],end=f['deadline'],fill=None,net_unit=None if f.get('unresolved') else 0.,peak=0,locks=0)
 t=f['fill']; e=c['entry'];s=c['side'];d=c['risk'];initial=c['stop'];stop=initial
 a={**c,'phase':'OPEN','opened_ts':t,'funding_r':0.,'peak_r':0.,'be_armed':False}
 end=t+HORIZON;peak=0.;locks=0
 # Keep actual settlement cash separate from stress reserve used for BE/lock.
 def finish(x,ts,status):
  fund=signed_funding(c,t,ts)
  if fund is None:
   return dict(status='UNKNOWN_FUNDING',end=ts,fill=t,net_unit=None,peak=peak,locks=locks)
  return dict(status=status,end=ts,fill=t,net_unit=s*(x-e)-costs(c,x,stress)-fund,peak=peak,locks=locks,exit=x,stop=stop,funding=fund)
 b=f['fill_bar']
 if b is not None and touch(s,initial,b):return finish(stop_fill(s,initial,b),b.ts+MIN,'FILL_BAR_STOP')
 item,trends,ctx=model_context(c['symbol'],t)
 last=None; pending_exit=False
 # A quote-based exit is approximated at next complete M1 open; never credit
 # an exhaustion exit on the prior bar. Native BBO/Depth are unavailable.
 for b in subset(c['symbol'],'M1',t,end):
  if pending_exit:
   if s*(b.open-stop)<=0:return finish(b.open,b.ts,'STOP_GAP')
   return finish(b.open,b.ts,'EXHAUSTION_NEXT_OPEN_PROXY')
  if touch(s,stop,b):return finish(stop_fill(s,stop,b),b.ts+MIN,'STOP_OR_LOCK')
  if exit2 and touch(s,e+s*2*d,b,True):
   peak=max(peak,2.)
   return finish(e+s*2*d,b.ts+MIN,'RECOVERY_2R_EXIT')
  peak=max(peak,s*((b.high if s==1 else b.low)-e)/d)
  now=b.ts+MIN
  fund=signed_funding(c,t,now)
  if fund is None:return finish(b.close,now,'UNKNOWN_FUNDING')
  a['funding_r']=fund/d;a['peak_r']=peak
  if 'v1712_adaptive_lock' not in a:init_lock(a,item,now)
  # Apply native close-only monotone protection; no use of unclosed trend bars.
  stop=dna.protect(a,stop,peak,b.close,now,c['tick'],trends)
  if s*(e+s*peak*d-c['tp'])>=-1e-9 or (a.get('v1713_runner_state') or {}).get('initial_target_reached'):
   stop=ret_protect(a,stop,peak,b.close,now,c['tick'],trends,ctx,'OBSERVED_M1',post_target_only=True)
   pending_exit=bool((a.get('v1713_runner_state') or {}).get('exit_pending'))
  if lock3 and peak>=3:
   p=target_lock(c,2,b.close,stop,fund,stress)
   if s*(p-stop)>0:stop=p;locks+=1
  last=b
 if last is None or last.ts+MIN!=end:return dict(status='CENSORED_WINDOW',end=end,fill=t,net_unit=None,peak=peak,locks=locks)
 return finish(last.close,end,'MARK_18H_RESEARCH')
def model_size(c,target,cap,capital,used,margin,heat,stress=1.):
 # Faithful two-tier economics proxy: native reference quantity times <=3,
 # 10x cap, step floor, target tier first; CAP tier smallest step for net TP.
 # Exact venue liquidation witness remains unavailable; never certify native.
 d=c['risk'];e=c['entry'];u=c['unit'];loss=d+plan_cost(c,c['stop'],stress);gain=c['side']*(c['tp']-e)-plan_cost(c,c['tp'],stress)
 if gain<=0 or gain/loss>5:return None,'NET_RR'
 cap=min(cap,15-used,capital)
 avail=capital-margin
 if cap<=0 or avail<=0:return None,'CAPITAL'
 ref_qty=math.floor(min(5/loss,100/(e/5+plan_cost(c,c['stop'],stress)))/u+1e-10)*u
 max_qty=min(ref_qty*3,avail/(e/10+plan_cost(c,c['stop'],stress)),cap/loss)
 def floor_qty(lim):
  q=math.floor(lim/u+1e-10)
  if heat<1:q=math.floor(q*heat+1e-12)
  return q*u
 qty=floor_qty(min(max_qty,target/loss))
 tier='TARGET'
 if qty*gain<10:
  qcap=floor_qty(max_qty)
  want=math.ceil(10/(gain*u)-1e-10)*u
  if want<0 or want>qcap+1e-9:return None,'NET_TP_LT10'
  qty=want;tier='CAP_MIN_STEP'
  if qty*gain<10-1e-9:return None,'NET_TP_LT10'
 if qty<u or qty*loss>cap+1e-8 or qty*gain<10-1e-8:return None,'INVALID_SIZE'
 lev=next((l for l in range(1,11) if qty*(e/l+plan_cost(c,c['stop'],stress))<=avail+1e-8),None)
 if lev is None:return None,'MARGIN'
 return dict(qty=qty,risk=qty*loss,net_tp=qty*gain,margin=qty*(e/lev+plan_cost(c,c['stop'],stress)),lev=lev,tier=tier,net_rr=gain/loss),None
def metrics(closed,start=500):
 vals=[x['net'] for x in closed]; eq=start;peak=start;mdd=0.
 for v in vals:eq+=v;peak=max(peak,eq);mdd=max(mdd,peak-eq)
 wins=[x for x in vals if x>0];loss=[x for x in vals if x<0]
 return dict(n=len(vals),wins=len(wins),losses=len(loss),wr=100*len(wins)/len(vals) if vals else None,pf=sum(wins)/-sum(loss) if loss else None,net=sum(vals),EV=sum(vals)/len(vals) if vals else None,end_eq=eq,mdd=mdd)
def marked_mdd(closed,stress):
 # Minute close mark proxy net of modeled exit costs/funding, explicit
 # mark-only metric; no intrabar order assumed. Aggregate simultaneous events.
 timeline={}
 for a in closed:
  c=a['candidate'];q=a['qty'];f=a['fill'];end=a['end']
  # At an intra-minute chart exit, use terminal realized mark at end; never
  # value future same-bar extremes.
  old=0.
  for b in subset(c['symbol'],'M1',f,end):
   t=b.ts+MIN
   if t>=end:break
   curr=q*(c['side']*(b.close-c['entry'])-costs(c,b.close,stress)-signed_funding(c,f,t))
   timeline[t]=timeline.get(t,0.)+curr-old;old=curr
  timeline[end]=timeline.get(end,0.)+a['net']-old
 eq=500.;peak=500.;dd=0.
 for t,delta in sorted(timeline.items()):
  eq+=delta;peak=max(peak,eq);dd=max(dd,peak-eq)
 assert abs(eq-(500+sum(a['net'] for a in closed)))<1e-6
 return dd
def require_terminal(row):
 # Unknown fills/cash outcomes cannot silently release capacity nor become
 # zero realized cash. Stop downstream portfolio attribution once terminal
 # ambiguity has become known; do not use a future label to skip admission.
 if row['net'] is None:raise ValueError('UNRESOLVED_TERMINAL_NO_DOWNSTREAM_ATTRIBUTION')
def simulation(cohort,paths,mode,stress=1.):
 active=[]; closed=[]; balances=500.; lastloss=False; prev_loss_seed=False;stats=Counter(); last={}
 for c in cohort:
  now=c['now']
  # Observe only terminal events strictly earlier than the decision, never
  # future labels, same-time outcomes, or pending LIMIT as closed trades.
  done=sorted([a for a in active if a['end']<now],key=lambda r:(r['end'],r['symbol']))
  for a in done:
   require_terminal(a)
   active.remove(a)
   if a['net'] is not None and a['fill'] is not None:
    balances+=a['net'];closed.append(a);lastloss=a['net']<0
  if any(a['symbol']==c['symbol'] for a in active):stats['SYMBOL_BUSY']+=1;continue
  if len(active)>=2:stats['SLOT_BUSY']+=1;continue
  key=(c['symbol'],c['side'])
  if last.get(key,-HORIZON)+HOUR>now:stats['COOLDOWN']+=1;continue
  recovery=lastloss
  # Cost-stress candidate gate preserves native conditional economics and
  # explicit cost cap for any authorized Category A bypass.
  if (c['rr']<2-1e-8 or c['cat_reasons']) and c['cost_proof']['max_cost_r']*stress>.12+1e-10:
   stats['COST_R_GT_0_12']+=1;continue
  target=2.25 if recovery and mode in ('HALF_TARGET_SOFT','HALF_CAP_HARD') else 4.5
  cap=2.25 if recovery and mode=='HALF_CAP_HARD' else 7.5
  e_mark=balances
  for a in active:
   if a['fill'] is not None and a['fill']<now:
    ts,bs=data(a['symbol'],'M1');ix=bisect_right(ts,now-MIN)-1
    if ix>=0:e_mark+=a['qty']*(a['side']*(bs[ix].close-a['entry']))
  capital=max(0.,min(balances,e_mark))
  heat=.5 if any(a['side']==c['side'] for a in active) else 1.
  size,why=model_size(c,target,cap,capital,sum(a['risk'] for a in active),sum(a['margin'] for a in active),heat,stress)
  if size is None:
   stats[why]+=1
   if recovery and mode=='HALF_CAP_HARD':stats['RECOVERY_REJECTED']+=1
   continue
  if recovery:stats['RECOVERY_ADMITTED']+=1
  if recovery and mode=='HALF_TARGET_SOFT' and size['risk']>2.25+1e-8:stats['SOFT_HALF_CAP_EXCEEDED']+=1
  arm='EXIT2' if recovery and mode=='RECOVERY_EXIT2' else 'LOCK3' if mode=='LOCK3' else 'BASE'
  outcome=paths[(c['native_event'],arm)]
  if outcome['net_unit'] is None:
   # Censored outcomes not allowed to become zero/closed trades.
   stats['UNRESOLVED_PATH']+=1
  assert size['risk']<=cap+1e-8 and sum(a['risk'] for a in active)+size['risk']<=15+1e-8
  ret={**size,**outcome,'candidate':c,'symbol':c['symbol'],'side':c['side'],'entry':c['entry'],'now':now,'event':c['native_event'],'route':c['route'],'order':c['order'],'recovery':recovery,'net':size['qty']*outcome['net_unit'] if outcome['net_unit'] is not None else None}
  active.append(ret);last[key]=now;stats['ADMITTED']+=1;stats['TIER_'+size['tier']]+=1
  stats['OUTCOME_'+outcome['status']]+=1
  if outcome['locks']:stats['LOCK3_CHANGED']+=1
  if outcome['fill'] is None:stats['UNFILLED']+=1
 for a in sorted(active,key=lambda r:(r['end'],r['symbol'])):
  require_terminal(a)
  if a['fill'] is not None and a['net'] is not None:closed.append(a)
 closed.sort(key=lambda r:(r['end'],r['symbol']))
 return {'metrics':{**metrics(closed),'marked_mdd_close_proxy':marked_mdd(closed,stress)},'stats':dict(stats),'closed':[{k:v for k,v in a.items() if k in ('symbol','event','order','now','fill','end','status','risk','net_tp','net','recovery','peak','locks')} for a in closed]}
def ob_audit(cohort):
 stats=Counter();w=[]
 for c in cohort:
  z=c.get('raw_zone') or {}
  if z.get('kind')!='ORDER_BLOCK':continue
  stats['OB']+=1;step=z['step'];tf={300000:'M5',900000:'M15',3600000:'H1',14400000:'H4'}.get(step)
  if tf is None or z['known']>c['now']:stats['UNKNOWN']+=1;continue
  xs=subset(c['symbol'],tf,z['known']-6*step,z['known'])
  if len(xs)!=6 or xs[-1].ts+step!=z['known']:
   stats['UNKNOWN']+=1;continue
  # Exact native OB rule: last opposite body in prior five candles,
  # then full range matches source low/high.
  b=next((b for b in reversed(xs[:-1]) if z['side']*(b.close-b.open)<0),None)
  if b is None or abs(b.low-z['low'])>c['tick']*1e-6 or abs(b.high-z['high'])>c['tick']*1e-6:
   stats['UNKNOWN']+=1;continue
  lo,hi=sorted((b.open,b.close));mid=(lo+hi)/2;sl=c['stop'];stats['EXACT_BODY']+=1
  stats['INSIDE_BODY']+=lo<=sl<=hi
  # In invalidation-side half of body means a too-tight SL within the body.
  stats['INSIDE_ADVERSE_HALF']+=(lo<=sl<=mid if c['side']==1 else mid<=sl<=hi)
  stats['OUTSIDE_DISTAL']+=(sl<z['low'] if c['side']==1 else sl>z['high'])
  w.append((c['symbol'],c['native_event'],z['known'],lo,hi,mid,sl))
 return dict(stats),w
def primitive_checks():
 b=SimpleNamespace(high=110.,low=90.,open=91.,close=100.)
 assert stop_fill(1,95.,b)==91. and touch(1,95.,b) and touch(1,105.,b,True)
 assert stop_fill(-1,105.,b)==105. and touch(-1,105.,b) and touch(-1,95.,b,True)
 c=dict(entry=100.,risk=2.,side=1,tick=.01,entry_fee_rate=.0002,exit_fee_rate=.0002,
        entry_slip_rate=.0001,exit_slip_rate=.0001,spread_cost_rate=.0004,
        v168_funding_reserve_rate=.0006)
 # Net lock not retroactively installed through an already-crossed price.
 assert target_lock(c,2.,103.,98.,0.,1.)==98.
 assert target_lock(c,2.,106.,98.,0.,1.)>104.
 c.update(stop=98.,tp=104.)
 assert limit_event(c,SimpleNamespace(open=100.,low=99.99,high=100.5))=='FILL'
 assert limit_event(c,SimpleNamespace(open=100.,low=99.995,high=100.5)) is None
 assert limit_event(c,SimpleNamespace(open=100.,low=99.9,high=103.1))=='UNKNOWN_INTRABAR_ORDER'
 assert limit_event(c,SimpleNamespace(open=97.9,low=97.5,high=99.))=='UNKNOWN_INTRABAR_ORDER'
 assert limit_event({**c,'side':-1,'stop':102.,'tp':96.},SimpleNamespace(open=100.,high=100.02,low=96.5))=='UNKNOWN_INTRABAR_ORDER'
 try:require_terminal({'net':None})
 except ValueError as exc:assert str(exc)=='UNRESOLVED_TERMINAL_NO_DOWNSTREAM_ATTRIBUTION'
 else:raise AssertionError('Unresolved terminal cannot become zero cash')
def main():
 primitive_checks()
 base,good,cohort=pick_cohort()
 print('INPUTS',json.dumps({p.name:sha(p) for p in [SOURCE,ARCH,FUND]})); print('RAW_WITNESS_SHA',json.dumps({p.name:sha(p) for p in sorted(RAW.glob('*.jsonl'))}))
 print('COHORT',len(base),len(good),len(cohort),len({c['native_event'] for c in cohort}))
 assert len(base)==60 and len(good)==45 and len(cohort)==31
 print('OB_COHORT',json.dumps(ob_audit(cohort)[0]))
 print('OB_ALL_NATIVE_60',json.dumps(ob_audit([candidate(x) for x in base])[0]))
 for stress in (1.,1.5):
  paths={}
  for c in cohort:
   for name in ('BASE','EXIT2','LOCK3'):
    k=(c['native_event'],name);paths[k]=path(c,exit2=name=='EXIT2',lock3=name=='LOCK3',stress=stress)
  print('PATH',stress,Counter(x['status'] for (ev,a),x in paths.items() if a=='BASE')); assert all(x['net_unit'] is not None for x in paths.values()), 'A candidate path is unresolved; do not attribute downstream exact cohort P&L'
  for mode in ('BASE','HALF_TARGET_SOFT','HALF_CAP_HARD','RECOVERY_EXIT2','LOCK3'):
   result=simulation(cohort,paths,mode,stress)
   # Prefix check: admission decisions/known terminal outcomes cannot change
   # when later candidate rows are appended (we compare actual closed records
   # admitted before prefix, excluding later outcomes).
   pref=cohort[:20];cutoff=pref[-1]['now']
   small=simulation(pref,paths,mode,stress)
   assert [x for x in result['closed'] if x['now']<=cutoff]==small['closed']
   print('RESULT',stress,mode,json.dumps({k:v for k,v in result.items() if k!='closed'},allow_nan=False)); print('CASE_ROWS',stress,mode,json.dumps(result['closed'],allow_nan=False))
if __name__=='__main__':main()
