"""Isolated v1 ICT calibration; offline chart-proxy evidence only.

Never imported by ACTIVE PAPER, does not call exchange, admission, update,
state persistence, or order functions. Run from pinned source branch with
owner-authorized local archives. Uses frozen 15-day split, no fit after final.
"""
import os,sys,types,json,zipfile,io,math,hashlib,time,collections,statistics,datetime,bisect,argparse,importlib,inspect
from pathlib import Path
from collections import namedtuple,Counter,defaultdict
from math import ceil,floor
from datetime import datetime,timezone
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
B=namedtuple('B','ts open high low close volume')
DA=FU=None
MARKET_SHA='96422f4d31f7e0b0a89ec606e8a564333ec8f6c3f618a3e3b31c7859af62fa07'
FUNDING_SHA='7d6955aebb9d28ec66bf1d3aa05980c8f5bfe54e53940e2128c853f9500bde8c'
SOURCE_BASE='b21469280e87d771608753b3581450ed3e55ee00'
SOURCE_BLOBS={
 "alfa_ict_reason_diag.py": "ee5ca031647add6a0d097f66535171e18d5f304f",
 "alfa_ict_block_entries.py": "7705ab475338100fee956f48bf28d00864305f20",
 "alfa_ict_reversal_routes.py": "d9e7e9755e3b672c9c8af153b620ac19c8ef1037",
 "alfa_ict_risk_targets.py": "e8c1e65f8e1d63d9741e4abe42e97a9639954462",
 "alfa_ict_paper.py": "93611388736f92e7f9dcf17d86f896a8ab37c6f5",
 "alfa_high_freq_paper.py": "dea80559764dd3d3a6a35bdfe892f12e17f61284",
 "mexc_potential_v1684.py": "4082f8c0ac95b35e04b41c6d9967ec6a635ad5da",
 "mexc_smc_v1686.py": "b6518bc7a37bb6fdab407f1bebf1861ea8612fd1",
 "mexc_geometry.py": "220928805fbbabd5ad09acad1b794f360d85affe",
 "mexc_direction.py": "91a8fd465800b112215fb4a9f43980b348522d85",
 "mexc_opportunity.py": "07ae9ddc368c7a7e6f53c03816bb4cf80d8999c0",
 "alfa_clean_profile.py": "7732afb2454c5f6717230795096de42d5e00cfc4",
 "alfa_hf_next_structural_tp.py": "8b9e803de5431680df6f8d4abd21357779c2be16"
}
STEP={'M1':60000,'M5':300000,'M15':900000,'H1':3600000,'H4':14400000}
TFS=list(STEP)
WINS={'M1':310,'M5':180,'M15':180,'H1':180,'H4':180}
specs={'SOL':(.01,.1),'ETH':(.01,.01),'BNB':(.01,.01),'NEAR':(.001,1),'LTC':(.01,.01),'APT':(.0001,.1),'AVAX':(.001,.1),'DOGE':(.00001,100),'LINK':(.001,.1),'ORDI':(.001,.1),'SUI':(.0001,1),'XRP':(.0001,1)}
def utc(d):return int(datetime(2026,11,d,tzinfo=timezone.utc).timestamp()*1000)
START=utc(16); STOP=int(datetime(2026,12,1,tzinfo=timezone.utc).timestamp()*1000)
SPLITS=[('TRAIN',START,utc(25)),('VALIDATION',utc(25),utc(28)),('TEST',utc(28),STOP)]
PURGE=19*3600000
ROUTES=['ICT_BREAKER_BLOCK','ICT_MITIGATION_BLOCK','ICT_REJECTION_BLOCK','ICT_FALSE_FLAG']
def load_module(name,src):
 m=types.ModuleType(name);m.__file__='research:'+name+'.py';sys.modules[name]=m;exec(compile(src,m.__file__,'exec'),m.__dict__);return m

def verify_sources():
 for name,digest in SOURCE_BLOBS.items():
  data=(ROOT/name).read_bytes()
  sha=hashlib.sha1(('blob '+str(len(data))+'\0').encode()+data).hexdigest()
  if sha!=digest:raise ValueError('Unpinned native source '+name)
def sha256(path):
 h=hashlib.sha256()
 with open(path,'rb') as f:
  for raw in iter(lambda:f.read(1024*1024),b''):h.update(raw)
 return h.hexdigest()
import alfa_ict_reason_diag as rd, alfa_high_freq_paper as hf, alfa_ict_paper as ict
import alfa_clean_profile as clean
from mexc_geometry import directional_round
from mexc_smc_v1686 import structure_map
from mexc_opportunity import cost_r
D=Decimal
B0=importlib.import_module('alfa_ict_block_entries');R0=importlib.import_module('alfa_ict_reversal_routes')
def replace1(src,old,new):
 if src.count(old)!=1:raise ValueError('Unpinned detector seam: '+old)
 return src.replace(old,new)

def build_variants(*,verify=True):
 if verify:verify_sources()
 BLOCK_SOURCE=inspect.getsource(B0); REV_SOURCE=inspect.getsource(R0)
 # Only these replacements; no runtime mutation or backdated confirmation.
 B1SRC=replace1(BLOCK_SOURCE,"if j <= last[1] or rows[j].ts+STEP < last[3]:","if j <= last[1]:")
 B1SRC=replace1(B1SRC,"known=rows[j].ts+STEP","known=max(rows[j].ts+STEP,last[3])")
 B1SRC=replace1(B1SRC,".25*_atr(prefix)",".40*_atr(prefix)")
 B1=load_module('research_ict_block_late',B1SRC)
 R1SRC=replace1(REV_SOURCE,"WICK_SHARE = .60","WICK_SHARE = .50")
 R1SRC=replace1(R1SRC,"WICK_BODY_RATIO = 2.0","WICK_BODY_RATIO = 1.5")
 R1SRC=replace1(R1SRC,"IMPULSE_MEDIAN_RANGE = 1.5","IMPULSE_MEDIAN_RANGE = 1.25")
 R1SRC=replace1(R1SRC,"FLAG_IMPULSE_RATIO = .70","FLAG_IMPULSE_RATIO = .85")
 R1=load_module('research_ict_reversal_thresholds',R1SRC)
 return B1,R1
B1=R1=None
def load_series(sym,tf):
 import pyarrow.parquet as pq
 out=[];step=STEP[tf]
 with zipfile.ZipFile(DA) as z:
  for month in ('2026-10','2026-11'):
   if tf in ('M1','M5','M15') and month=='2026-10':continue
   path=f'parquet/binance_usdm/{sym}USDT/{month}/{tf}.parquet'
   d=pq.read_table(io.BytesIO(z.read(path)),columns=['open_time','open','high','low','close','volume','close_time']).to_pydict()
   assert all(a+step-1==b for a,b in zip(d['open_time'],d['close_time']))
   out.extend(B(*row) for row in zip(*(d[k] for k in ('open_time','open','high','low','close','volume'))))
 assert out and all(a.ts+step==b.ts for a,b in zip(out,out[1:]))
 assert all(b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high for b in out)
 return ([x.ts for x in out],out)
def load_funding(sym):
 import pyarrow.parquet as pq
 ts=[];rate=[]
 with zipfile.ZipFile(FU) as z:
  for month in ('2026-10','2026-11'):
   d=pq.read_table(io.BytesIO(z.read(f'funding/binance_usdm/{sym}USDT/{month}/settlements.parquet')),columns=['calc_time','last_funding_rate']).to_pydict()
   ts+=d['calc_time'];rate+=d['last_funding_rate']
 assert all(a<b for a,b in zip(ts,ts[1:]))
 return ts,rate
def win(data,tf,now,n=None):
 ts,rows=data; i=bisect.bisect_right(ts,now-STEP[tf]);return rows[max(0,i-(n or WINS[tf])):i]
def split_for(now):
 return next(((a,b,c) for a,b,c in SPLITS if b<=now<c),None)
def add_diag(target,report):
 for route,by_side in report['routes'].items():
  for side,stages in by_side.items():
   for stage,reasons in stages.items():
    for reason,n in reasons.items():target[(route,stage,reason)]+=n
def money(c,contract,f):
 e,sl,tp,d,s=(c[k] for k in ('entry','stop','tp','risk','side'))
 rr=s*(tp-e)/d
 proof=clean.cost_proof(c)
 if rr<1.7-1e-9:return None,'GROSS_RR_BELOW_1_70'
 if rr<2-1e-9 and (not proof or not proof['within_cap']):return None,'COST_R'
 # unchanged conservative economics; no 8.25 exception in chart model
 reserve=max(.0006,18*max(0,s*f))
 def reserve_cost(x):return cost_r(c,x,partial=False)*d+.0004*max(e,x)+reserve*e
 loss=d+reserve_cost(sl);gain=s*(tp-e)-reserve_cost(tp)
 if gain<=0:return None,'NET_TP'
 if gain/loss>5+1e-9:return None,'NET_RR'
 maxq=floor(min(7.5/loss,5000/e)/contract+1e-12)
 targetq=max(1,floor(4.5/loss/contract+1e-12))
 q=max(targetq,ceil(10/gain/contract-1e-12))
 if q>maxq:return None,'NET_TP_OR_RISK'
 return dict(qty=q*contract,risk_all=q*contract*loss,net_tp=q*contract*gain,gross_rr=rr,cost_r=proof['max_cost_r'] if proof else None,net_rr=gain/loss,notional=q*contract*e),None

def outcome(c,z,m,ft,now,tick):
 ts,bars=m; e,sl,tp,d,side=(c[k] for k in ('entry','stop','tp','risk','side'))
 # placed at end of previous fully closed M1; only future candles.
 b=bisect.bisect_left(ts,now); end=bisect.bisect_left(ts,now+3600000)
 fill=None;eps=tick*1e-8
 for i in range(b,end):
  row=bars[i]
  if (row.low<=e-tick+eps if side==1 else row.high>=e+tick-eps):
   fill=i;break
 if fill is None:return dict(result='EXPIRED',end=now+3600000)
 # Opening beyond the invalidation makes the exact LIMIT fill/exit path
 # unidentifiable from OHLC; never silently credit either terminal.
 if side*(bars[fill].open-sl)<=0:return dict(result='UNKNOWN',end=bars[fill].ts+60000)
 max_end=bars[fill].ts+18*3600000
 end=bisect.bisect_left(ts,max_end)
 if end>len(bars) or not end or bars[end-1].ts+60000!=max_end:return dict(result='UNKNOWN',end=max_end)
 ex=None;reason='TIMEOUT'
 for i in range(fill,end):
  row=bars[i]
  hit_sl=(row.low<=sl+eps if side==1 else row.high>=sl-eps)
  hit_tp=(row.high>=tp-eps if side==1 else row.low<=tp+eps)
  if hit_sl:
   ex=min(sl,row.open) if side==1 else max(sl,row.open);reason='SL';endidx=i;break
  if i>fill and hit_tp:
   ex=tp;reason='TP';endidx=i;break
 if ex is None:ex=bars[end-1].close;endidx=end-1
 # if both TP and SL are present SL takes precedence. A TP in the fill
 # minute is NOT counted. Fill known = minute close, not guessed tick.
 filled_at=bars[fill].ts+60000;closed_at=bars[endidx].ts+60000
 fts,rates=ft;j=bisect.bisect_left(fts,bars[fill].ts);k=bisect.bisect_left(fts,closed_at)
 # Charge adverse funding in ambiguous fill/exit minute, credit only when certainly open.
 funding=0.
 for ftm,rate in zip(fts[j:k],rates[j:k]):
  ix=bisect.bisect_right(ts,ftm-60000)-1
  if ix<0:raise ValueError('funding price proxy missing')
  charge=side*rate*bars[ix].close
  if charge>0 or filled_at<=ftm<bars[endidx].ts:funding+=charge
 unit=side*(ex-e)-cost_r(c,ex,partial=False)*d-.0004*max(e,ex)-funding
 net=z['qty']*unit
 return dict(result=reason,end=closed_at,fill=filled_at,exit=ex,net=net,R=unit/d,funding_usd=z['qty']*funding)

def mkstats(rows):
 pnl=[x['net'] for x in rows if 'net' in x]
 seq=sorted((x for x in rows if 'net' in x),key=lambda r:(r['end'],r['symbol'],r['side'],r['known']))
 gains=sum(max(0,x) for x in pnl); losses=-sum(min(0,x) for x in pnl)
 eq=peak=mdd=0.
 for x in seq:eq+=x['net'];peak=max(peak,eq);mdd=max(mdd,peak-eq)
 unknown=sum(x['result']=='UNKNOWN' for x in rows)
 result=dict(orders=len(rows),fills=len(pnl),known_fills=len(pnl),TP=sum(x['result']=='TP' for x in rows),SL=sum(x['result']=='SL' for x in rows),TIMEOUT=sum(x['result']=='TIMEOUT' for x in rows),EXPIRED=sum(x['result']=='EXPIRED' for x in rows),UNKNOWN=sum(x['result']=='UNKNOWN' for x in rows),WR=100*sum(x>0 for x in pnl)/len(pnl) if pnl else None,PF=gains/losses if losses else None,EV=sum(pnl)/len(pnl) if pnl else None,net=sum(pnl),MDD=mdd if pnl else None,status='COMPLETE' if not unknown else 'UNKNOWN')
 if unknown:
  result.update(fills=None,WR=None,PF=None,EV=None,net=None,MDD=None)
 return result

def portfolio(rows):
 # Disjoint split paths; same symbol not concurrently occupied, 2 risk slots,
 # per-symbol cooldown measured after terminal. Portfolio model all-in risk <=15.
 active=[];cool={};result=[];equity=500.
 for r in sorted(rows,key=lambda v:(v['now'],v['symbol'],v['side'],v['known'])):
  still=[]
  for v in active:
   if v['end']<=r['now']:
    equity+=v.get('net',0)
    if 'net' in v:cool[v['symbol']]=v['end']+3600000
   else:still.append(v)
  active=still
  if len(active)>=2 or any(v['symbol']==r['symbol'] for v in active) or cool.get(r['symbol'],0)>r['now']:continue
  if sum(v['risk_all'] for v in active)+r['risk_all']>15+1e-9:continue
  if sum(v['notional']/10+v['risk_all'] for v in active)+r['notional']/10+r['risk_all']>equity:continue
  active.append(r);result.append(r)
  # Unknown fill/exit is not a zero-P&L release of a risk slot, capital or
  # cooldown. Do not model additional orders after first admitted unknown.
  if r['result']=='UNKNOWN':return result
 return result

total=defaultdict(Counter); reasons=defaultdict(Counter); seen=defaultdict(set); candidates=[];geometry_records=[]
SPLIT_DAYS={name:(end-start-PURGE)/86400000 for name,start,end in SPLITS}
def analyze(sym):
 tick,contract=specs[sym];step=STEP['M1'];asset={tf:load_series(sym,tf) for tf in TFS};fund=load_funding(sym)
 m=asset['M1'];fund_ts,fund_rate=fund
 start_time=time.monotonic();zone_cache={}
 def zones(series,now):
  zz=[]
  for j in range(1,5):
   rows=series[j];key=(rows[0].ts,rows[-1].ts,len(rows)) if rows else None
   if j not in zone_cache or zone_cache[j][0]!=key:
    only=[[] for _ in range(5)];only[j]=rows
    zone_cache[j]=(key,structure_map(only,now,tick,symbol=sym+'_USDT'))
   zz+=zone_cache[j][1]
  return sorted(zz,key=lambda z:z['known'],reverse=True)
 with clean.cycle(True),hf.cycle(True):
  for now in range(START,STOP,300000):
   sp=split_for(now)
   if sp is None or now>=sp[2]-PURGE:continue
   sn=sp[0]
   mrows=win(m,'M1',now,15);m15=win(asset['M15'],'M15',now,96)
   assert mrows[-1].ts+60000==now and m15[-1].ts+900000<=now
   p=D(str(mrows[-1].close));t=D(str(tick));bid=(p-t/2)//t*t;ask=(p+t/2)//t*t+t
   assert bid>0 and ask>bid
   f=fund_rate[bisect.bisect_right(fund_ts,now)-1]
   quote=dict(symbol=sym+'_USDT',tick=tick,bid=float(bid),ask=float(ask),quote_ts=now,quote_valid=True,price=float(p),funding_rate=f,analysis_fresh=True,regime='UNKNOWN')
   frames={'M1':mrows,'M15':m15}
   for arm,modb,modr in [('BASE',B0,R0),('VAR',B1,R1)]:
    for side in (-1,1):
     for route in ROUTES:total[(arm,route,sn)]['checks']+=1
     with rd.observe(ROUTES) as report:
      b=modb.detect(frames,side,quote,tick,now)
      r=modr.detect(frames,side,quote,tick,now)
     add_diag(reasons[arm],report)
     pros=b+r
     if not pros:continue
     series=tuple(win(asset[tf],tf,now) for tf in TFS)
     for prop in pros:
      route=prop['route'];kk=(arm,route,sn);event=(sym,side,prop['known_ms']);total[kk]['proposal_rows']+=1
      if (kk,event,'prop') not in seen['stages']:total[kk]['proposal_events']+=1;seen['stages'].add((kk,event,'prop'))
      # Reevaluate when needed, never backdate proposal or collect several
      # independently funded variants from one route-side-event.
      if (kk,event,'economic') in seen['stages']:continue
      # clear scope for each synthetic build; only isolated proof generated.
      hf._SCOPE.get().clear()
      with rd.observe(ROUTES) as build_di:
       c=ict._build(quote,series,now,zones(series,now),prop)
      add_diag(reasons[arm],build_di)
      if c is None:continue
      if (kk,event,'geometry') not in seen['stages']:
       total[kk]['geometry_events']+=1;seen['stages'].add((kk,event,'geometry'));geometry_records.append(dict(arm=arm,route=route,split=sn,symbol=sym,side=side,now=now,known=prop['known_ms'],entry=c['entry'],sl=c['stop'],tp=c['tp'],rr=c['rr']))
      z,why=money(c,contract,f)
      if why:reasons[arm][(route,'economics',why)]+=1;continue
      total[kk]['economic_events']+=1;seen['stages'].add((kk,event,'economic'))
      out=outcome(c,z,m,fund,now,tick)
      candidates.append(dict(arm=arm,route=route,split=sn,symbol=sym,side=side,now=now,known=prop['known_ms'],entry=c['entry'],sl=c['stop'],tp=c['tp'],**z,**out))
 print('SYMBOL',sym,'elapsed',round(time.monotonic()-start_time,2),'candidates',len(candidates),flush=True)

# Prefix invariance: exact detector replies on finite prefixes vs appended future
# rows; future OHLC intentionally extreme yet ignored. Test on each symbol,
# sampled closed M15 decision clocks independent of outcomes.
def prefix_tests():
 tests=0
 for sym in specs:
  tick,_=specs[sym];m=load_series(sym,'M1');f=load_series(sym,'M15')
  for now in (START+3600000,utc(25)+3600000,utc(28)+3600000):
   x=win(m,'M1',now,15);y=win(f,'M15',now,96)
   zz={'M1':x,'M15':y};future={'M1':x+[B(now,100,101,99,100,1)],'M15':y+[B(now,100,101,99,100,1)]}
   p=x[-1].close;q={'quote_valid':True,'quote_ts':now,'bid':max(tick,p-tick),'ask':p+tick}
   for mod in (B0,B1,R0,R1):
    for side in (-1,1):
     assert mod.detect(zz,side,q,tick,now)==mod.detect(future,side,q,tick,now)
     tests+=1
 print('PREFIX_INVARIANCE',tests,flush=True)


def main(argv=None):
 global DA,FU,B1,R1
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--market-archive',required=True,type=Path)
 parser.add_argument('--funding-archive',required=True,type=Path)
 args=parser.parse_args(argv)
 verify_sources()
 DA,FU=str(args.market_archive),str(args.funding_archive)
 if sha256(DA)!=MARKET_SHA or sha256(FU)!=FUNDING_SHA:
  raise ValueError('Archive hash mismatch')
 # All environment changes below are scoped to this explicit offline CLI.
 before=os.environ.copy()
 try:
  # Reproduce the frozen fee/slip assumptions; do not inherit account rates.
  for sym in ('',*specs):
   prefix='MEXC_'+(sym+'_' if sym else '')
   for key,value in (('TAKER_FEE_RATE','.0002'),('MAKER_FEE_RATE','.0002'),('SLIPPAGE_RATE','.0001')):
    os.environ[prefix+key]=value
  os.environ.update(HIGH_FREQ_PAPER='true',ALFA_CLEAN_ECONOMICS_V2='true',ALFA_ICT_REASON_DIAG_ENABLED='true',ALFA_PAPER_TARGET10='false',**{k:'true' for k in ('ALFA_ICT_BREAKER_ENABLED','ALFA_ICT_MITIGATION_ENABLED','ALFA_ICT_REJECTION_ENABLED','ALFA_ICT_FALSE_FLAG_ENABLED')})
  B1,R1=build_variants(verify=False)
  total.clear(); reasons.clear();seen.clear();candidates.clear();geometry_records.clear()
  for sym in specs:analyze(sym)
  prefix_tests()
  records=[]
  for kk,c in sorted(total.items()):
   arm,route,split=kk
   seq=[x for x in candidates if (x['arm'],x['route'],x['split'])==kk]
   stats=mkstats(seq);ps=mkstats(portfolio(seq))
   records.append(dict(arm=arm,route=route,split=split,eligible_days=SPLIT_DAYS[split],counts=dict(c),frequency=c['proposal_events']/SPLIT_DAYS[split],chart=stats,portfolio_model=ps))
  print('RESULT_JSON',json.dumps({'design':'2026-11-16--12-01 UTC; fixed 5m scans, 19h purge; no selection', 'rows':records,'candidate_records':candidates,'geometry_records':geometry_records,'reason_counts':{arm:[[r,s,k,v] for (r,s,k),v in cnt.most_common()] for arm,cnt in reasons.items()}},separators=(',',':'),allow_nan=False),flush=True)
  
 finally:
  os.environ.clear(); os.environ.update(before)
if __name__=='__main__':main()
