"""Read-only fixed-model paper exit research (30 Dec 2026). Does not access exchange or trading state.
Candidate generator preserved from independently audited research/atlas_night_flow_macro.py at 9debdfb9; appended protection sensitivity, no threshold selection. The proxy is NOT native ALFA lifecycle.
Run: python research/atlas_day_exit_proxy.py JUN_AUG.zip SEP_NOV.zip FUNDING.zip
Research arrays are loaded from owner-authorized local archives only; results stdout.
Two hypotheses frozen before first execution, no parameter search, no live MEXC claims.
Requires numpy, pandas and pyarrow in an isolated research environment.
"""
import sys, numpy as np,pandas as pd,pyarrow.parquet as pq,zipfile,io,os,json,hashlib,collections,math
from pathlib import Path
step=900000
def seeded_ema(c,n):
    c=np.asarray(c,float);o=np.full(len(c),np.nan);o[n-1]=np.mean(c[:n])
    for j in range(n,len(c)):o[j]=o[j-1]+2/(n+1)*(c[j]-o[j-1])
    return o
def bias(c):
    b9=seeded_ema(c,9);b21=seeded_ema(c,21)
    out=np.where((c>b9)&(b9>b21),1,np.where((c<b9)&(b9<b21),-1,0));out[:21]=0;return out
def pivots(d,delta):
    h=d.high.to_numpy();l=d.low.to_numpy()
    # Each level is first known only at two right bars' close. Strict extremum to avoid ambiguous plateaus.
    mask=np.zeros(len(h),bool);mask[2:-2]=(h[2:-2]>h[:-4])&(h[2:-2]>h[1:-3])&(h[2:-2]>h[3:-1])&(h[2:-2]>h[4:])
    lo=np.zeros(len(h),bool);lo[2:-2]=(l[2:-2]<l[:-4])&(l[2:-2]<l[1:-3])&(l[2:-2]<l[3:-1])&(l[2:-2]<l[4:])
    tt=d.open_time.to_numpy()[2:]+delta
    return (tt[np.where(mask[:-2])[0]],h[mask]),(tt[np.where(lo[:-2])[0]],l[lo])
def targets(ph,pl,side,t,e,stop):
    arr=ph if side==1 else pl
    known,vals=arr; j=np.searchsorted(known,t,side='right');k=np.searchsorted(known,t-192*step,side='left')
    vals=vals[k:j]; dd=side*(vals-e); risk=abs(e-stop)
    good=vals[(dd>=max(1.7*risk,.004*e))&(dd<=5*risk)]
    return (float(np.min(good)) if side==1 else float(np.max(good))) if len(good) else None
def self_test():
    rng=np.random.default_rng(1219)
    c=(100+np.cumsum(rng.normal(0,1,256))).clip(1)
    o=np.r_[c[0],c[:-1]]
    d=pd.DataFrame(dict(open_time=np.arange(256)*step+1700000000000,high=np.maximum(o,c)+.3,low=np.minimum(o,c)-.3,open=o,close=c))
    full=pivots(d,step)
    checked=0
    for cut in range(25,256):
        pref=pivots(d.iloc[:cut],step); now=int(d.open_time.iloc[cut-1]+step)
        assert np.array_equal(bias(c[:cut]),bias(c)[:cut])
        for k in (0,1):
            known,values=full[k]; m=known<=now; np.testing.assert_array_equal(pref[k][0],known[m]);np.testing.assert_array_equal(pref[k][1],values[m]);checked+=1
        for side in (1,-1):
            stp=c[cut-1]-side*1.2
            assert targets(full[0],full[1],side,now,c[cut-1],stp)==targets(pref[0],pref[1],side,now,c[cut-1],stp);checked+=1
    print("prefix invariant checked",checked)
if sys.argv[1:]==["--self-test"]:
    self_test();sys.exit(0)
if len(sys.argv)!=4:
    raise SystemExit("provide JUN_AUG.zip SEP_NOV.zip FUNDING.zip or --self-test")
paths=[Path(x) for x in sys.argv[1:]]
zs=[zipfile.ZipFile(x) for x in paths]
months=['2026-%02d'%i for i in range(6,12)]
symbols=sorted(n.split('/')[2] for n in zs[0].namelist() if n.endswith('/2026-06/M15.parquet'))
START=int(pd.Timestamp('2026-06-01',tz='UTC').timestamp()*1000); END=int(pd.Timestamp('2026-12-01',tz='UTC').timestamp()*1000); H=12*60; step=900000
assert len(symbols)==13 and 'BTCUSDT' in symbols
hashes={}; qa=collections.Counter(); m15={}; minute={}; hour={}; funding={}
def load(s,interval):
    frames=[]
    k={'M1':60000,'M15':900000,'H1':3600000}[interval]
    for j,m in enumerate(months):
        z=zs[j//3]; prefix='parquet/binance_usdm/%s/%s/'%(s,m); ma=json.loads(z.read(prefix+'manifest.json')); data=z.read(prefix+interval+'.parquet')
        assert ma['status']=='PASS' and hashlib.sha256(data).hexdigest()==ma['parquet'][interval]['sha256']
        frame=pq.read_table(io.BytesIO(data)).to_pandas(); assert len(frame)==ma['parquet'][interval]['rows']
        assert frame.contract.eq(s).all() and frame.venue.eq('BINANCE_USDM').all() and frame.model_only_non_mexc.all()
        assert (frame.close_time==frame.open_time+k-1).all()
        assert ((frame.low<=frame[['open','close']].min(axis=1))&(frame.high>=frame[['open','close']].max(axis=1))&(frame.low>0)&(frame.volume>=0)&(frame.taker_buy_volume>=0)&(frame.taker_buy_volume<=frame.volume+1e-7)).all()
        qa[interval+'_partitions']+=1;qa[interval+'_rows']+=len(frame)
        frames.append(frame[['open_time','open','high','low','close','volume','taker_buy_volume']])
    d=pd.concat(frames,ignore_index=True);assert np.array_equal(d.open_time.to_numpy(),np.arange(START,END,k));return d
for s in symbols:
    m15[s]=load(s,'M15');hour[s]=load(s,'H1');minute[s]=load(s,'M1')
    if s=='BTCUSDT':continue
    vals=[]
    for m in months:
        prefix='funding/binance_usdm/%s/%s/'%(s,m)
        man=json.loads(zs[2].read(prefix+'manifest.json')); b=zs[2].read(prefix+'settlements.parquet'); f=pq.read_table(io.BytesIO(b)).to_pandas()
        # Different archive manifests expose the sha at different nesting. Verify explicit matching SHA recursively.
        sh=hashlib.sha256(b).hexdigest(); assert sh in json.dumps(man)
        assert f.contract.eq(s).all() and f.settlement_observed_historical.all(); vals.append(f[['calc_time','last_funding_rate','funding_interval_hours']]);qa['fund_partitions']+=1;qa['fund_rows']+=len(f)
    f=pd.concat(vals,ignore_index=True).sort_values('calc_time');assert not f.calc_time.duplicated().any(); ft=f.calc_time.to_numpy(); intervals=f.funding_interval_hours.to_numpy()*3600000
    missing=[]
    for j in range(1,len(ft)):
        if ft[j]-ft[j-1]>intervals[j]+1000:
            missing.extend(range(int(round(ft[j-1]/1000))*1000+int(intervals[j]),int(round(ft[j]/1000))*1000,int(intervals[j])))
    funding[s]=(ft,f.last_funding_rate.to_numpy(),missing);qa['missing_funding_settlements']+=len(missing)
for p in paths:
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    hashes[p.name]=h.hexdigest()
print('DATA',json.dumps({'sha256':hashes,'qa':qa,'symbols':symbols}),flush=True)
T=m15['BTCUSDT'].open_time.to_numpy()+step; TRAIN=int(pd.Timestamp('2026-09-01',tz='UTC').timestamp()*1000); VAL=int(pd.Timestamp('2026-11-01',tz='UTC').timestamp()*1000)
b=m15['BTCUSDT']; bh=hour['BTCUSDT']; b15=bias(b.close.to_numpy()); bh1=bias(bh.close.to_numpy()); idx=np.searchsorted(bh.open_time.to_numpy()+3600000,T,side='right')-1; b1=bh1[np.maximum(idx,0)]
vwap=(((b.high+b.low+b.close)/3*b.volume).rolling(96).sum()/b.volume.rolling(96).sum()).to_numpy()
macro=np.where((b1==1)&((b15==1)|(b.close>=vwap)),1,np.where((b1==-1)&((b15==-1)|(b.close<vwap)),-1,0))
macro[:192]=9
alts=[s for s in symbols if s!='BTCUSDT'];br=b.close.pct_change()*100
relative=[]
def breaks(d):
    return ((d.high.rolling(3).max()-d.high.shift(3).rolling(12).max())>1e-10).to_numpy(),((d.low.shift(3).rolling(12).min()-d.low.rolling(3).min())>1e-10).to_numpy()
btc_hh,btc_ll=breaks(b)
smt={}
for s in alts:
    d=m15[s]; ar=d.close.pct_change()*100; beta=((38/(38+10))*ar.rolling(38).cov(br)/br.rolling(38).var()+10/(38+10)).clip(.25,2)
    r=.20*((ar.rolling(2).sum()-beta*br.rolling(2).sum())/.6)+.4*(ar.rolling(4).sum()-beta*br.rolling(4).sum())+.4*((ar.rolling(16).sum()-beta*br.rolling(16).sum())/2)
    relative.append(r.to_numpy()); ah,al=breaks(d);bull=al!=btc_ll;bear=ah!=btc_hh
    smt[s]=np.where(bull&~bear,1,np.where(bear&~bull,-1,0))
rel=np.array(relative);ranks=np.argsort(np.argsort(-rel,axis=0,kind='stable'),axis=0,kind='stable')+1
def split(t):
    return 'train' if t<TRAIN else 'validation' if t<VAL else 'test_renewed_not_unseen'
def cutoff(t):
    return TRAIN if t<TRAIN else VAL if t<VAL else END
def stats(rs,days=None):
    rs=sorted(rs,key=lambda a:(a['xt'],a['symbol'],a['strategy'],a['t']))
    v=np.array([r['net'] for r in rs]); rv=np.array([r['r'] for r in rs]);cum=np.r_[0,v.cumsum()];cumr=np.r_[0,rv.cumsum()]
    gp=float(v[v>0].sum());gl=float(-v[v<0].sum());q={'n':len(v),'net':round(float(v.sum()),4),'wr':round(float((v>0).mean())*100,2) if len(v) else None,'pf':round(gp/gl,4) if gl else None,'ev_usd':round(float(v.mean()),5) if len(v) else None,'ev_r':round(float(rv.mean()),5) if len(v) else None,'mdd_usd':round(float((np.maximum.accumulate(cum)-cum).max()),4),'mdd_r':round(float((np.maximum.accumulate(cumr)-cumr).max()),4),'outcomes':dict(collections.Counter(a['exit'] for a in rs)),'loss_over_7_5':sum(r['net']<-7.50000001 for r in rs)}
    if days:q['per_day']=round(len(v)/days,4)
    return q
# All variants pre-fixed thresholds. For each route create independent model signal cohort and portfolio.
funnel=collections.defaultdict(collections.Counter); records={12:[],16:[]}
for ai,s in enumerate(alts):
    d=m15[s]; h1=hour[s]; min1=minute[s]; C=d.close.to_numpy(); O=d.open.to_numpy(); Hi=d.high.to_numpy(); Lo=d.low.to_numpy(); V=d.volume; dv=(2*d.taker_buy_volume-d.volume)
    delta=(dv/V.replace(0,np.nan)).to_numpy(); tr=np.maximum(Hi-Lo,np.maximum(abs(Hi-np.r_[C[0],C[:-1]]),abs(Lo-np.r_[C[0],C[:-1]])))
    atr=pd.Series(tr).shift(1).rolling(14).mean().to_numpy(); delta4=(dv.shift(1).rolling(4).sum()/V.shift(1).rolling(4).sum()).to_numpy(); delta12=(dv.shift(3).rolling(12).sum()/V.shift(3).rolling(12).sum()).to_numpy()
    p15=pivots(d,step);p1h=pivots(h1,3600000)
    b15_local=bias(C); h1b=bias(h1.close.to_numpy()); h1_idx=np.searchsorted(h1.open_time.to_numpy()+3600000,T,side='right')-1
    # stable chronological merge
    pool=[]
    for typ in [0,1]:
        arr=(np.r_[p15[typ][0],p1h[typ][0]],np.r_[p15[typ][1],p1h[typ][1]]); order=np.argsort(arr[0],kind='stable');pool.append((arr[0][order],arr[1][order]))
    om=min1.open.to_numpy();cm=min1.close.to_numpy();hm=min1.high.to_numpy();lm=min1.low.to_numpy(); ft,fr,fmissing=funding[s];ft_round=np.rint(ft/1000).astype(np.int64)*1000
    for i in range(192,len(d)-1):
      t=T[i]; sp=split(t)
      if t+H*60000>=cutoff(t):continue
      for side in [-1,1]:
       abs_sig=side*delta4[i]>=.08 and side*(C[i-1]-C[i-5])<0 and side*(C[i]-C[i-1])>0 and side*delta[i]>=.08
       per_sig=np.all(side*delta[i-2:i+1]>=.08) and np.all(side*np.diff(C[i-3:i+1])>0) and side*(C[i]-O[i])>=.3*atr[i] and side*delta12[i]<=0
       for model,signal in [('FLOW_ABSORPTION',abs_sig),('FLOW_PERSISTENCE',per_sig)]:
        if not signal:continue
        key=(model,sp); f=funnel[key];f['raw']+=1
        # Freeze stop and target at signal close, then revalidate next M1 open, no re-targeting.
        stop=(min(Lo[i-3:i+1])-.1*atr[i]) if side==1 else (max(Hi[i-3:i+1])+.1*atr[i])
        tp=targets(pool[0],pool[1],side,t,C[i],stop)
        if tp is None:f['no_structural_tp']+=1;continue
        midx=(t-START)//60000; e=float(om[midx]);risk=side*(e-stop);gain=side*(tp-e)
        if not(.006<=risk/e<=.03):f['sl_band']+=1;continue
        if not(1.7<=gain/risk<=5 and gain/e>=.004):f['gap_rr']+=1;continue
        # Fixed horizon; chart-only M1 open then first-passage, both hit pessimistic SL. Market gap through stop filled adverse open.
        jend=midx+H;ls=lm[midx:jend] if side==1 else hm[midx:jend];hs=hm[midx:jend] if side==1 else lm[midx:jend]
        slhit=np.flatnonzero(side*(ls-stop)<=0);tphit=np.flatnonzero(side*(hs-tp)>=0)
        si=int(slhit[0]) if len(slhit) else H;ti=int(tphit[0]) if len(tphit) else H
        if si<=ti and si<H:
          j=midx+si; price=float(min(stop,om[j]) if side==1 else max(stop,om[j]));ex='SL'
        elif ti<H:j=midx+ti;price=tp;ex='TP'
        else:j=jend-1;price=float(cm[j]);ex='TIMEOUT'
        xt=START+(j+1)*60000
        # settlement amount from observed rate and M1 close preceding (rounded jitter clocks), conservative entry/exit minute overlap treated signed actual model only.
        # settlement at exit minute boundary ambiguous: adverse-only funding where inclusion uncertain, never credit.
        # 1 ms precision jitter archive rounded nearest second; use event timestamp rounded to sec.
        ftime=ft_round
        if any(t<=m<=xt for m in fmissing):f['funding_unknown']+=1;continue
        ff=np.flatnonzero((ftime>=t)&(ftime<=xt));fund_per_qty=0.
        for q in ff:
          mt=int(np.clip((ftime[q]-START)//60000-1,0,len(cm)-1)); amount=-side*fr[q]*cm[mt]
          if ftime[q]==t or ftime[q]>=xt-60000:amount=min(0,amount)
          fund_per_qty+=amount
        strength='YES' if (ranks[ai,i]<=2 and side==1) or (ranks[ai,i]>=11 and side==-1) or smt[s][i]==side else 'NO'
        leader='YES' if (ranks[ai,i]<=2 and side==1) or (ranks[ai,i]>=11 and side==-1) else 'NO'
        smtag='ALIGNED' if smt[s][i]==side else 'OPPOSED' if smt[s][i]==-side else 'NONE_OR_AMBIGUOUS'
        mac='WITH' if macro[i]==side else 'AGAINST' if macro[i]==-side else 'NEUTRAL' if macro[i]==0 else 'UNKNOWN'
        for bp in (12,16):
          k=bp/10000.;reserve=.0006
          # symmetric half per side; planned funding reserve only, actual settlement used for realized.
          slcost=.5*k*(e+stop)+reserve*max(e,stop);tpcost=.5*k*(e+tp)+reserve*max(e,tp)
          if max(slcost,tpcost)/risk>.12:f['cost_cap_'+str(bp)]+=1;continue
          netgain=gain-tpcost; loss=risk+slcost
          if netgain<=0 or netgain/loss>5:f['net_rr_'+str(bp)]+=1;continue
          q=max(4.5/loss,10/netgain)
          if q*loss>7.5 or q*e>5000:f['risk_net_tp_'+str(bp)]+=1;continue
          net=q*(side*(price-e)-.5*k*(e+price)+fund_per_qty)
          r={'strategy':model,'split':sp,'symbol':s,'side':side,'t':int(t),'xt':int(xt),'net':float(net),'r':float(net/(q*risk)),'exit':ex,'macro':mac,'strength':strength,'leader':leader,'smt':smtag,'risk':float(q*loss),'notional':float(q*e),'gross_rr':float(gain/risk),'e':e,'stop':float(stop),'tp':float(tp),'qty':float(q),'net_tp':float(netgain*q),'funding':float(fund_per_qty*q),'atr_fraction':float(atr[i]/e),'regime_proxy':('TREND' if b15_local[i]!=0 and h1b[h1_idx[i]]==b15_local[i] else 'FLAT' if b15_local[i]==0 and h1b[h1_idx[i]]==0 else 'TRANSITION')}
          records[bp].append(r);f['eligible_'+str(bp)]+=1
    print('SYMBOL_DONE',s,flush=True)
def dedup(rs):
    unique={}
    for r in sorted(rs,key=lambda a:(a['t'],a['symbol'],a['side'],a['strategy'])):
      unique.setdefault((r['t'],r['symbol'],r['side']),r)
    return list(unique.values())
def portfolio(rs):
    # Same eligible set, chronological capacity independent of macro classification. When ties, fixed alphabetical symbol/strategy; no future outcome rank.
    accepted=[];active=[];last={};bal=500
    for r in sorted(rs,key=lambda a:(a['t'],a['symbol'],a['strategy'],a['side'])):
      t=r['t'];rem=[]
      for a in active:
        if a['xt']<=t:bal+=a['net']
        else:rem.append(a)
      active=rem
      if len(active)>=2 or r['symbol'] in [a['symbol'] for a in active] or t-last.get(r['symbol'],-10**20)<3600000:continue
      if sum(a['risk'] for a in active)+r['risk']>15+1e-8 or sum(a['notional'] for a in active)+r['notional']>10*bal+1e-8:continue
      last[r['symbol']]=t;active.append(r);accepted.append(r)
    return accepted

# --- Exit protection sensitivity, 30.12.2026. Frozen before inspecting outcomes. ---
# Input records and arrays are generated by the exact 29.12 two-flow research cohort.
# This is not the current native ALFA route funnel or execution logic. The proxy uses
# fallback BE/PL thresholds and fixed post-target retention; no native SuperTrend,
# H1 adaptive trigger, tick rounding, MEXC tape/BBO or exact lifecycle reconstruction.
# 12h horizon, actual archive settlement rates with adverse-only boundary handling.
from collections import defaultdict
CUTS=[TRAIN,VAL,END]
ARMS={'PROXY_BASE':(1.0,1.5),'BE_125':(1.25,1.5),'PL_175':(1.0,1.75),'BOTH_125_175':(1.25,1.75)}
def psize(r):return abs(r['e']-r['stop'])
FUND_CACHE={symbol:(np.rint(ft/1000).astype(np.int64)*1000,fr,np.asarray(missing),minute[symbol].close.to_numpy()) for symbol,(ft,fr,missing) in funding.items()}
def funding_amount(r,xt):
    e=r['e'];s=r['side'];t=r['t'];symbol=r['symbol'];ftime,fr,missing,cm=FUND_CACHE[symbol]
    if len(missing) and any(t<=m<=xt for m in missing):return None
    value=0.0
    for q in range(np.searchsorted(ftime,t,side='left'),np.searchsorted(ftime,xt,side='right')):
        mt=int(np.clip((ftime[q]-START)//60000-1,0,len(cm)-1));amount=-s*fr[q]*cm[mt]
        if ftime[q]==t or ftime[q]>=xt-60000:amount=min(0.,amount)
        value+=amount
    return value
def protected_path(r,bp,be,pl,candidate=None,fund=funding_amount,horizon=H):
    sig=r['t'];e=float(r['e']);S=float(r['stop']);T=float(r['tp']);side=int(r['side']);D=psize(r);qty=float(r['qty'])
    start=(sig-START)//60000;end=start+horizon
    if candidate is None:
        frame=minute[r['symbol']];candidate=(frame.open.to_numpy(),frame.high.to_numpy(),frame.low.to_numpy(),frame.close.to_numpy())
    op,hi,lo,cl=candidate;fee=bp/10000.
    # Conservative lock uses round-trip modeled cost, extra execution stress,
    # 6bp funding reserve, and only accrued adverse funding. Gains not banked.
    def net_lock(p,accrued):
        return side*(p-e)-.5*fee*(e+p)-.001*max(e,p)-max(0.,-accrued)
    def lock_level(goal,accrued):
        p=e+side*goal
        for _ in range(6):p+=side*(goal-net_lock(p,accrued))
        return p
    current=S;kind='SL';peak=0.;mae=0.;target_seen=False; firstbe=None;firstpl=None; hitidx=None
    for j in range(start,end):
        endts=START+(j+1)*60000
        adverse=lo[j] if side==1 else hi[j]
        fav=hi[j] if side==1 else lo[j]
        # Existing stop was effective at bar open. No same-bar protection from wick.
        if side*(adverse-current)<=0:
            hitidx=j;p=float(min(current,op[j]) if side==1 else max(current,op[j]));exit_tag=kind;break
        # Fully completed non-exit bar. All MFE/MAE here are path chart proxies.
        peak=max(peak,side*(fav-e)/D);mae=max(mae,-side*(adverse-e)/D)
        if side*(fav-T)>=0:target_seen=True
        # The read-only proxy retains a fixed 60% modeled peak net after target.
        # Causal lock's lack of native M15/H1 structural bands is explicitly limiting.
        accrued=fund(r,endts)
        if accrued is None:return None
        goals=[]
        if peak>=be-1e-10:goals.append(('BE',0.0))
        if peak>=pl-1e-10:goals.append(('PL',.4*D))
        if target_seen:
            peak_price=e+side*peak*D
            goals.append(('POST_TARGET',.60*max(0.,net_lock(peak_price,accrued))))
        for tag,goal in goals:
            desired=lock_level(goal,accrued)
            # No clamp to retraced close; no phantom activation. Continuous-price
            # approximation only, reserve 1e-6*D room; native tick unknown.
            if desired>0 and side*(cl[j]-desired)>1e-6*D and side*(desired-current)>1e-9*D:
                current=desired; kind=tag
                if tag=='BE' and firstbe is None:firstbe=endts
                if tag=='PL' and firstpl is None:firstpl=endts
    if hitidx is None:hitidx=end-1;p=float(cl[hitidx]);exit_tag='TIMEOUT'
    xt=START+(hitidx+1)*60000;f=fund(r,xt)
    if f is None:return None
    net=qty*(side*(p-e)-.5*fee*(e+p)+f)
    return dict(r,xt=int(xt),net=float(net),r=float(net/(qty*D)),exit=exit_tag,peakR=float(peak),maeR=float(mae),target_seen=target_seen,firstbe=firstbe,firstpl=firstpl,
        actual_grossR=float(side*(p-e)/D),capture=(float(side*(p-e)/(peak*D)) if peak>0 else None))
def summarize_protected(r):
    a=stats(r);a['peakR_median']=float(np.median([x['peakR'] for x in r])) if r else None
    a['maeR_median']=float(np.median([x['maeR'] for x in r])) if r else None
    cap=[x['capture'] for x in r if x['capture'] is not None and x['net']>0]
    a['positive_net_gross_capture_median']=float(np.median(cap)) if cap else None
    a['target_seen']=sum(x['target_seen'] for x in r)
    a['BE_first_n']=sum(x['firstbe'] is not None for x in r);a['PL_first_n']=sum(x['firstpl'] is not None for x in r)
    return a
def ident(r):return (r['t'],r['symbol'],r['side'],r['strategy'])
def paired(a,b):
    aa={ident(x):x for x in a};bb={ident(x):x for x in b}
    k=sorted(aa.keys()&bb.keys());diff=[bb[z]['net']-aa[z]['net'] for z in k]
    dr=[bb[z]['r']-aa[z]['r'] for z in k]
    # 'saved_loss' = base loss became nonloss, not assumed execution.
    return dict(n=len(k),delta_usd=float(sum(diff)),delta_r=float(sum(dr)),improved_n=sum(d>1e-9 for d in diff),worsened_n=sum(d< -1e-9 for d in diff),
      saved_loss_n=sum(aa[z]['net']<0<=bb[z]['net'] for z in k),new_loss_n=sum(aa[z]['net']>=0>bb[z]['net'] for z in k),
      baseline_profit_cut_n=sum(aa[z]['net']>0 and bb[z]['net']<aa[z]['net']-1e-9 for z in k),
      missed_usd=float(sum(max(0,-d) for d in diff)),saved_usd=float(sum(max(0,d) for d in diff)))
def verify_path_fixture():
    # Direct tests of exact proxy implementation, old stop before wick, next-bar use,
    # adverse open gap, both sides. Use independent zero-funding synthetic arrays.
    n=0
    for side in (-1,1):
        e=100.;D=2.;S=e-side*D;T=e+side*4
        r={'e':e,'stop':S,'tp':T,'side':side,'qty':1.,'symbol':'TEST','t':START}
        def run(rows):
            arr=tuple(np.array(x,float) for x in zip(*rows))
            return protected_path(r,12,1.,1.5,arr,lambda r,t:0.,len(rows))
        z=run([(e,105,95,e)])
        assert z['exit']=='SL' and z['peakR']==0.;n+=1
        first=(e,102.5,99,102.3) if side==1 else (e,101,97.5,97.7)
        z=run([first,(e,103,97,e)])
        assert z['exit']=='BE' and z['firstbe']==START+60000 and z['xt']==START+120000;n+=1
        z=run([(e-side*4,105,95,e)])
        assert z['exit']=='SL' and z['actual_grossR']==-2.;n+=1
    return n
def bootstrap_diff(base,alternative,seed=3012):
    x={ident(z):z for z in base};y={ident(z):z for z in alternative};weeks=defaultdict(list)
    for k in sorted(x.keys()&y.keys()):
        weeks[(x[k]['t']-START)//(7*86400000)].append(y[k]['net']-x[k]['net'])
    sums=np.array([sum(weeks[w]) for w in sorted(weeks)]);ns=np.array([len(weeks[w]) for w in sorted(weeks)])
    if len(sums)<4:return dict(weeks=len(sums),ev_ci95=None)
    rng=np.random.default_rng(seed);i=rng.integers(0,len(sums),(2000,len(sums)));z=sums[i].sum(axis=1)/ns[i].sum(axis=1)
    return dict(weeks=len(sums),ev_ci95=[float(v) for v in np.quantile(z,[.025,.975])])
def stratified(base,alternative,q):
    def group(r):
        atr='LOW' if r['atr_fraction']<q[0] else 'HIGH' if r['atr_fraction']>q[1] else 'MID'
        return {'ATR':atr,'ROUTE_PROXY':r['strategy'],'REGIME_PROXY':r['regime_proxy'],'SIDE':'LONG' if r['side']>0 else 'SHORT','BTC_PROXY':r['macro'],'MONTH':pd.Timestamp(r['t'],unit='ms',tz='UTC').strftime('%Y-%m')}
    ax=defaultdict(list); bx=defaultdict(list)
    for r in base:
        for k,v in group(r).items():ax[(k,v)].append(r)
    for r in alternative:
        for k,v in group(r).items():bx[(k,v)].append(r)
    return {k+'='+v:{'n':len(a),'base':stats(a),'alternative':stats(bx[(k,v)]),'paired':paired(a,bx[(k,v)])} for (k,v),a in ax.items()}
def run_protected():
    out=dict(protocol='Historical proxy from pinned 29 Dec 2-flow definitions, not native ALFA admissions. 12h M1 open entry, old stop first, no protection during bar, lock fee/stress reserve, funding settlement. Fixed 60% net retention after initial TP, continuous price, no structural native trailing/tape; no change proposed. 4 frozen arms plus original fixed SL/TP comparator; monthly chronological train/validation/reused-Nov pseudo-OOS with 12h purge. Model current fallback thresholds only, not full native baseline.',
      base='b21469280e87d771608753b3581450ed3e55ee00',source='9debdfb99ae9f9f95e4cc4a2319e220d1c789bab',data_sha=hashes,qa=dict(qa),fixtures=verify_path_fixture(),results={})
    for bp,rrs in records.items():
      # Dedup independent geometry with original stable prior source method; do not allow
      # future baseline performance to determine admission. Full-window known funding
      # is shared across all arms, including fixed-TP comparator.
      src=dedup(rrs);full=[r for r in src if funding_amount(r,r['t']+H*60000) is not None]
      forms={arm:[] for arm in ARMS}
      qatr=np.quantile([r['atr_fraction'] for r in full if r['split']=='train'],[1/3,2/3]).tolist()
      for r in full:
        for arm,(be,pl) in ARMS.items():
          z=protected_path(r,bp,be,pl)
          assert z is not None
          assert r['t']<z['xt']<=r['t']+H*60000
          forms[arm].append(z)
      for splitname in ['train','validation','test_renewed_not_unseen','all']:
        old=[r for r in full if splitname=='all' or r['split']==splitname]
        matching={arm:[r for r in rr if splitname=='all' or r['split']==splitname] for arm,rr in forms.items()}
        assert len(old)==len(matching['PROXY_BASE'])
        base=matching['PROXY_BASE'];res={'candidate_n':len(old),'atr_tertiles_from_train_only':qatr,'fixed_sl_tp':stats(old),'arms':{}}
        base_admitted=portfolio(base);base_keys={ident(z) for z in base_admitted}
        for arm,rs in matching.items():
            matched=[r for r in rs if ident(r) in base_keys]
            q=portfolio(rs)
            res['arms'][arm]={'same_all_geometry':summarize_protected(rs),
                'vs_protection_baseline':paired(base,rs),'vs_fixed_sl_tp':paired(old,rs),
                'same_baseline_admitted':summarize_protected(matched),
                'vs_same_baseline_admitted':paired(base_admitted,matched),
                'portfolio_replay':summarize_protected(q),
                'paired_block_ci':bootstrap_diff(base,rs)}
            if splitname=='all':res['arms'][arm]['strata']=stratified(base,rs,qatr)
        out['results'].setdefault(str(bp),{})[splitname]=res
    print('PROTECT_FINAL='+json.dumps(out,separators=(',',':')),flush=True)
run_protected()
