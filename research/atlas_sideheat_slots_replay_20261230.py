"""Offline Atlas SideHeat and slot capacity research. No runtime imports or writes.
Input: public immutable snapshot refs (list of {sha,date}) and raw GitHub JSON.
Frozen hypotheses: H1 protected same-side TREND+expansion only (candidate-only,
 no change to slots or risk); H2 3 slots at unchanged $7.50/$15 risk, same
 SideHeat and margin. Refusals remain counterfactual; no simulated fill claim.
Native executable/cost/runner state is absent for rejected previews, so return UNKNOWN
when necessary. Separate modeled M1 first passage with explicit approximations.
"""
import sys,json,math,hashlib,collections,concurrent.futures,urllib.request,time,re
from pathlib import Path
from datetime import datetime,timezone
BUILD='b21469280e87d771608753b3581450ed3e55ee00'
SIDE='V173_SIDE_HEAT_CAP'; SLOT='V168_ACTIVE_RISK_BUSY'
WHY=(SIDE,SLOT)
def digest(s): return hashlib.sha256(s.encode()).hexdigest()
def fetch(row):
    url='https://raw.githubusercontent.com/yule4kamamchur-ai/ALFA/'+row['sha']+'/state/multi_scanner_state.json'
    for n in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'AtlasResearch'}),timeout=45) as f: x=json.load(f)
            m=x['main_summary']; d=m['clean_path_diagnostics']; p=x['portfolio']; b=x.get('btc_macro',{})
            # Only retain causal fields and public metadata, no extra files.
            active=[]
            for a in x['cm_slot']['active_positions']:
                i=next((i for i in x['instruments'] if i['symbol']==a['symbol']),{})
                active.append((a['symbol'],a['side'],a.get('phase'),a.get('placed_ts'),a.get('opened_ts'),a.get('stop'),i.get('v168_locked_profit_usd')))
            ins={}
            for i in x['instruments']:
                ins[i['symbol']]={'tick':i.get('tick'),'bars':i.get('chart_candles_1m',[]),'best':i.get('v168_best_potential'),'rel':i.get('relative_alpha',{}),'bid':i.get('bid'),'ask':i.get('ask')}
            return dict(sha=row['sha'],date=row['date'],t=x['updated_ts'],scan=x['scan_started_ts'],build=m['decision_audit']['native_dna_ab_receipts']['source_build_sha'],records=d['records'],omits=d.get('omitted',0)+d.get('target_outcomes_omitted',0),errors=d.get('observer_errors',0),raw=m['decision_audit']['raw_candidates'],port={k:p.get(k) for k in ('free_margin_usdt','used_risk_usd','used_notional_usd','notional_usd','deposit_usdt','free_slots','unprotected_count','protected_count','balance_usdt','equity_usdt')},active=active,closed=[{k:a.get(k) for k in ('symbol','side','route','route_name','opened_ts','placed_ts','closed_ts','net_usd','reason','entry_profile','close_origin','trade_id')} for a in x.get('closed_history',[])],ins=ins,macro=b.get('side'),health=x['health']['status'])
        except Exception as ex:
            if n==2:return dict(sha=row['sha'],error=str(ex))
            time.sleep(n+1)
def stable(a,b):
    if not a or not b:return False
    def ids(x): return sorted((z[0],z[1],z[2],z[3],z[4]) for z in x['active'])
    def closes(x): return sorted((z['symbol'],z['closed_ts']) for z in x['closed'] if z['closed_ts'])
    return ids(a)==ids(b) and closes(a)==closes(b) and 0<b['t']-a['t']<240000
def capacity(c,a,b):
    if not stable(a,b):return {'reason':'UNSTABLE_BOOK'}
    # Necessary conditions only: zero costs, perfect contract granularity and 10x
    # are maximally generous; still cannot spend unrealized profits.
    riskroom=max(15-a['port']['used_risk_usd'],15-b['port']['used_risk_usd'],0)
    budget=min(7.5,riskroom)
    rr=c['rr'];d=abs(c['E']-c['S']);g=abs(c['T']-c['E'])
    qmin=10/g;minrisk=qmin*d;minmargin=qmin*c['E']/10;minnotional=qmin*c['E']
    freemargin=max(a['port']['free_margin_usdt'],b['port']['free_margin_usdt'])
    notionalroom=max(a['port']['notional_usd']-a['port']['used_notional_usd'],b['port']['notional_usd']-b['port']['used_notional_usd'])
    active=b['active']; own=any(z[0]==c['sym'] for z in active)
    same=[z for z in active if z[1]==c['side'] and z[0]!=c['sym']]
    protected=[z for z in same if isinstance(z[6],(int,float)) and z[6]>0 and any(y[0]==z[0] and isinstance(y[6],(int,float)) and y[6]>0 for y in a['active'])]
    failures=[]
    if own:failures.append('SYMBOL_BUSY')
    if minrisk>budget+1e-9:failures.append('NET_TP_RISK_LOWER_BOUND')
    if minmargin>freemargin+1e-9:failures.append('MARGIN_LOWER_BOUND')
    if minnotional>notionalroom+1e-9:failures.append('NOTIONAL_LOWER_BOUND')
    if rr<1.7 or rr>5.0 and minrisk<2-1e-8: # NetRR<=5 means at least 2 reserve for $10
        if rr<1.7:failures.append('GROSS_RR')
        if rr>5 and budget<2-1e-8:failures.append('NET_RR_RISK_LOWER_BOUND')
    if c['why']==SLOT and len(same)>=2:failures.append('UNCHANGED_SIDE_HEAT_ZERO')
    if c['why']==SLOT and (a['port']['unprotected_count']!=2 or b['port']['unprotected_count']!=2):failures.append('NOT_STABLE_TWO_SLOTS')
    # SideHeat narrow research rule, frozen before seeing outcomes. Excluding
    # protected same-side only cannot justify actual admission by itself.
    candidate_alt=(c['why']==SIDE and len(protected)>0 and c['regime']=='TREND' and c['expansion'] is True and a['port']['free_slots']>0 and b['port']['free_slots']>0)
    return dict(reason='IMPOSSIBLE' if failures else 'NECESSARY_ONLY',failures=failures,riskroom=riskroom,minrisk=minrisk,freemargin=freemargin,minmargin=minmargin,samedir=len(same),protected_same=len(protected),candidate_alt=candidate_alt)
def bind(s):
    allowed=[z for z in s['records'] if z.get('scope')=='ALLOWED']
    for sym,i in s['ins'].items():
        b=i.get('best');r=(b or {}).get('tp_next_structural_receipt') or {}
        if (b or {}).get('tp_mode')!='NEXT_STRUCTURAL_RR' or not r.get('identity') or not r.get('decision_ms'):continue
        sy,event,signal,side,E,S,T,order=r['identity']
        if (sy,side,E,S,T,order)!=(sym,b.get('side'),b.get('entry'),b.get('stop'),b.get('tp'),b.get('order_type')):continue
        raw=signal
        if order=='LIMIT' and ':DNA:' in signal:
            prefix,tail=signal.rsplit(':DNA:',1)
            try:
                if float(tail)==E:raw=prefix
            except ValueError:pass
        rawsha=digest(raw);evsha=digest(event)
        matches=[q for q in allowed if q.get('symbol')==sym and q.get('canonical_route')==b.get('route') and q.get('signal_sha256')==rawsha and q.get('event_sha256')==evsha and q.get('side')==side and any(n.get('order_type')==order and abs(n.get('gross_rr',-1)-b['rr'])<1e-8 for n in q.get('nearest_targets',[]))]
        if len(matches)!=1:continue
        out=matches[0].get('target_outcomes',{}).get('clean',{})
        why=b.get('final_admission_reason') or b.get('reason') or b.get('admission')
        if not out.get(why,0):
            if b.get('eligible') and len(out)==1 and out.get('ADMITTED')==1:why='ADMITTED'
            else:continue
        yield dict(sha=s['sha'],t=r['decision_ms'],sym=sym,event=evsha,signal=rawsha,route=b['route'],side=side,E=E,S=S,T=T,order=order,why=why,rr=b['rr'],tick=i['tick'],regime=b.get('v1711_regime') or 'UNKNOWN',expansion=b.get('v1711_local_expansion'),macro=s.get('macro'),preview_risk=b.get('planned_loss_usd'),preview_tp=b.get('net_tp_usd'),money=b.get('money_ok'))
def replay(c,bar,mode='STATIC',bps=12,trigger=1.5):
    # CHART proxy, not executable native runner. Exact native policy after +1R
    # uses funding/side quote/SuperTrend/H1/M5; these inputs aren't persisted
    # for rejected candidates. PROTECT_CENSOR reports that boundary UNKNOWN.
    E,S,T,tick,side=c['E'],c['S'],c['T'],c['tick'],c['side']; t=c['t']; d=abs(E-S)
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and x>0 for x in (E,S,T,tick)) or side*(E-S)<=0 or side*(T-E)<=0:return dict(status='UNKNOWN_GEOMETRY')
    g=lambda tm:bar.get((c['sym'],tm))
    stop_hit=lambda k,p:S is not None and (k[2]<=p if side==1 else k[1]>=p)
    tp_hit=lambda k,p:(k[1]>=p if side==1 else k[2]<=p)
    through=lambda k:(k[2]<=E-tick+1e-10 if side==1 else k[1]>=E+tick-1e-10)
    peak=lambda k:max(0,(k[1]-E)/d if side==1 else (E-k[2])/d)
    def out(status,ts=None,price=None,fill=None):
        ret=dict(status=status,time=ts,fill=fill,exit=price)
        if price is not None:ret['netR']=side*(price-E)/d-(bps/10000)*E/d
        return ret
    start=((t+59999)//60000)*60000;part=t//60000*60000;fill=t if c['order']=='MARKET' else None
    if part!=start:
        k=g(part)
        if k is None:return out('CENSORED_START')
        if c['order']=='LIMIT' and (through(k) or tp_hit(k,E+side*.75*abs(T-E))):return out('UNKNOWN_PLACEMENT_PARTIAL_MINUTE')
        if c['order']=='MARKET' and (stop_hit(k,S) or tp_hit(k,T) or (mode!='STATIC' and peak(k)>=1.)):return out('UNKNOWN_ENTRY_PARTIAL_MINUTE',part,fill=fill)
    if c['order']=='LIMIT':
        expiry=t+3600000;tt=start
        while tt+60000<=expiry:
            k=g(tt)
            if k is None:return out('CENSORED_TTL')
            if through(k):
                fill=tt+60000
                if side*(k[0]-S)<=0:return out('UNKNOWN_FILL_BAR_GAP',tt,fill=fill)
                if stop_hit(k,S):return out('SL',tt+60000,S,fill)
                if tp_hit(k,T) or (mode!='STATIC' and peak(k)>=1.):return out('UNKNOWN_FILL_BAR_TARGET_OR_PROTECTION',tt,fill=fill)
                start=tt+60000;break
            if tp_hit(k,E+side*.75*abs(T-E)):return out('LIMIT_MISSED_TARGET',tt+60000)
            tt+=60000
        if fill is None:
            if tt<expiry:
                k=g(tt)
                if k is None:return out('CENSORED_TTL')
                if through(k):return out('UNKNOWN_TTL_PARTIAL_MINUTE',tt)
            return out('LIMIT_TTL_NO_CHART_FILL',expiry)
    elif c['order']!='MARKET':return out('UNKNOWN_ORDER')
    end=fill+14400000;stop=S;best=0;locked=False
    for tt in range(start,end-59999,60000):
        k=g(tt)
        if k is None:return out('CENSORED_POST_FILL',tt,fill=fill)
        if stop_hit(k,stop):
            p=min(k[0],stop) if side==1 else max(k[0],stop)
            return out('SL' if stop==S else 'PROFIT_LOCK_PROXY' if locked else 'BE_PROXY',tt+60000,p,fill)
        if mode=='STATIC' and tp_hit(k,T):return out('TP',tt+60000,T,fill)
        best=max(best,peak(k))
        if mode=='PROTECT_CENSOR' and best>=1.:return out('NATIVE_PROTECTION_UNKNOWN',tt+60000,fill=fill)
        if mode=='PROTECTION_PROXY':
            # Deterministic simplified post-bar +1 BE / +0.4R lock after
            # trigger; not native adaptive post-target runner or realized fill.
            cost=(bps/10000)*E
            if best>=1.:
                raw=E+side*(cost+(.4*d if best>=trigger else 0)); desired=(math.ceil(raw/tick-1e-10) if side==1 else math.floor(raw/tick+1e-10))*tick
                if side*(desired-stop)>0 and side*(k[3]-desired)>=tick:
                    stop=desired;locked=best>=trigger
            # No artificial initial-TP exit; native runner continuation unknown.
    k=g((end//60000)*60000-60000)
    if k is None:return out('CENSORED_POST_FILL',end,fill=fill)
    return out('TIMEOUT_240M_MARK',end,k[3],fill)
def metrics(rows):
    vals=[v['netR'] for v in rows if 'netR'in v];wins=sum(v>0 for v in vals);g=sum(max(0,v) for v in vals);l=sum(max(0,-v) for v in vals);cur=hi=dd=0
    # candidate independent sample, MDD on chronological exit sequence, not portfolio.
    for z in sorted((z for z in rows if 'netR'in z),key=lambda z:z.get('time',0)):
        cur+=z['netR'];hi=max(hi,cur);dd=max(dd,hi-cur)
    return dict(n=len(rows),ready=len(vals),outcomes=dict(collections.Counter(z['status'] for z in rows)),wr=wins/len(vals) if vals else None,pf=g/l if l else None,ev=sum(vals)/len(vals) if vals else None,netR=sum(vals) if vals else None,seq_mddR=dd if vals else None)
def analyze(rows):
    counts=collections.Counter();sig=collections.defaultdict(set);ev=collections.defaultdict(set);bar={};conflicts=set();allc=[];previous=None;admissions={}
    for s in rows:
        for i in s['records']:
            if i.get('scope')!='ALLOWED':continue
            for reason,v in i.get('target_outcomes',{}).get('clean',{}).items():
                if reason not in WHY:continue
                counts[reason]+=v
                if i.get('signal_sha256'):sig[reason].add(i['signal_sha256'])
                if i.get('event_sha256'):ev[reason].add((i['event_sha256'],i.get('canonical_route')))
        for sym,i in s['ins'].items():
            for q in i['bars'] or []:
                t=int(q['t'])*1000
                if t+60000>s['scan']:continue
                k=(q['o'],q['h'],q['l'],q['c'])
                idx=(sym,t)
                if idx not in bar:bar[idx]=k
                elif bar[idx]!=k:bar[idx]=None;conflicts.add(idx)
        for c in bind(s):
            if c['why'] in WHY:c['capacity']=capacity(c,previous,s)
            allc.append(c)
        for a in s['active']:
            admissions.setdefault((a[0],a[3]),dict(symbol=a[0],placed=a[3],phase=a[2],opened=a[4]))
            if a[2]=='OPEN':admissions[(a[0],a[3])].update(phase='OPEN',opened=a[4])
        previous=s
    # Exact geometry earliest across ALL terminal outcomes, then event-route-reason.
    unique={}
    for c in allc:
        key=(c['signal'],c['sym'],c['side'],c['E'],c['S'],c['T'],c['order'])
        unique.setdefault(key,c)
    blocked=[c for c in unique.values() if c['why'] in WHY]
    events={}
    for c in blocked:events.setdefault((c['event'],c['route'],c['why']),c)
    grouped={}
    for reason in WHY:
        coh=[c for c in events.values() if c['why']==reason];ca=[c['capacity'] for c in coh]
        cap=dict(status=dict(collections.Counter(v['reason'] for v in ca)),failure=dict(collections.Counter(f for v in ca for f in v.get('failures',[]))),narrow_alt=sum(v.get('candidate_alt',False) for v in ca),narrow_possible=sum(v.get('candidate_alt',False) and v['reason']=='NECESSARY_ONLY' for v in ca),stable_count=len([v for v in ca if v['reason']!='UNSTABLE_BOOK']),any_protected=sum(v.get('protected_same',0)>0 for v in ca))
        models={}
        for mode,bb,tr in [('STATIC',12,1.5),('STATIC',16,1.5),('PROTECT_CENSOR',12,1.5),('PROTECTION_PROXY',12,1.5),('PROTECTION_PROXY',16,1.0)]:
            models[f'{mode}_{bb}_{tr}']=metrics([replay(c,bar,mode,bb,tr) for c in coh])
        splits={}
        for k in ('regime','side','sym','route','order','macro'):
            sub={}
            for group in sorted({str(c[k]) for c in coh}):
                g=[c for c in coh if str(c[k])==group];sub[group]=metrics([replay(c,bar,'STATIC',12) for c in g])
            splits[k]=sub
        # Capacity status at every exact observation and dedup earliest respectively.
        ao=[c['capacity'] for c in allc if c['why']==reason]
        cap['all_observed_status']=dict(collections.Counter(v['reason'] for v in ao))
        cap['all_observed_failure']=dict(collections.Counter(f for v in ao for f in v.get('failures',[])))
        cap['all_observed_narrow_possible']=sum(v.get('candidate_alt',False) and v['reason']=='NECESSARY_ONLY' for v in ao)
        # Cross reason observations + first event sample numbers.
        grouped[reason]=dict(terminal=counts[reason],raw_signal_ids=len(sig[reason]),raw_event_route_ids=len(ev[reason]),bound_obs=len(ao),exact_geo=len([c for c in blocked if c['why']==reason]),event_route_n=len(coh),capacity=cap,models=models,splits=splits)
    return dict(build=BUILD,window=[rows[0]['t'],rows[-1]['t']],snapshot_n=len(rows),missing=sum(s['omits'] for s in rows),observer_errors=sum(s['errors'] for s in rows),health=dict(collections.Counter(s['health'] for s in rows)),bound_total=len(allc),unique_geometry=len(unique),bar_count=len(bar),bar_conflicts=len(conflicts),raw_events_intersection=len(ev[SIDE]&ev[SLOT]),groups=grouped,actual_admitted_orders=len(admissions),actual_fills_seen=sum(v['phase']=='OPEN' for v in admissions.values()),actual_closed=rows[-1]['closed'])
def selftest():
    C=dict(sym='X',t=60000,side=1,E=100,S=98,T=104,tick=.1,order='LIMIT')
    B={('X',60000):(101,102.9,100,101),('X',120000):(101,102,99.8,100),('X',180000):(100,105,97,102)}
    assert replay(C,B)['status']=='SL'
    assert replay(C,{('X',60000):(101,105,99.8,102)})['status']=='UNKNOWN_FILL_BAR_TARGET_OR_PROTECTION'
    assert replay({**C,'t':61000},{('X',60000):(101,102,99.8,100)})['status']=='UNKNOWN_PLACEMENT_PARTIAL_MINUTE'
    c={**C,'order':'MARKET'}
    assert replay(c,{('X',60000):(96,97,95,96)})['netR']<-2
    assert replay(c,{('X',60000):(100,102.5,99,102),( 'X',120000):(102,102,99,100)},'PROTECT_CENSOR')['status']=='NATIVE_PROTECTION_UNKNOWN'
    z=replay(c,{('X',60000):(100,102.5,99,102),('X',120000):(102,102,99,100)},'PROTECTION_PROXY')
    assert z['status']=='BE_PROXY' and 0<=z['netR']<=.051
    assert replay(C,{('X',60000):(101,103.1,100,102)})['status']=='LIMIT_MISSED_TARGET'
    p=dict(used_risk_usd=14,free_margin_usdt=100,notional_usd=5000,used_notional_usd=1000,unprotected_count=2,free_slots=0)
    a=dict(t=1000,port=p,active=[('A',1,'OPEN',10,20,1,None),('B',-1,'OPEN',11,21,2,None)],closed=[])
    b={**a,'t':121000}; c=dict(sym='X',side=1,rr=2,E=100,S=98,T=104,why=SLOT,regime='TREND',expansion=True)
    assert 'NET_TP_RISK_LOWER_BOUND' in capacity(c,a,b)['failures']
    assert capacity(c,a,{**b,'active':[]})['reason']=='UNSTABLE_BOOK'
    q={**p,'used_risk_usd':0,'unprotected_count':0,'free_slots':2}
    a={**a,'port':q,'active':[('A',1,'OPEN',10,20,1,1.)]}; b={**a,'t':121000}
    assert capacity({**c,'why':SIDE},a,b)['candidate_alt'] is True
    assert capacity({**c,'why':SIDE,'regime':'FLAT'},a,b)['candidate_alt'] is False
if __name__=='__main__':
    selftest()
    if sys.argv[1]=='--selftest':print('11/11 edge/capacity fixtures PASS')
    else:
        p=sys.argv[1]; manifest=json.loads(p if p.lstrip().startswith('[') else Path(p).read_text())
        assert len({x['sha'] for x in manifest})==len(manifest) and all(re.fullmatch(r'[0-9a-f]{40}',x['sha']) for x in manifest)
        assert manifest and manifest[0]['sha']=='86b5bc7486fec24c897dd4d3ee392f7c330e419b' and manifest[-1]['sha']=='1dbbc44faf766fc7f7fa4c74295f0d52abc79ed0'
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            rows=list(pool.map(fetch,manifest))
        errors=[r for r in rows if 'error'in r]
        if errors:print('fetch errors',errors,file=sys.stderr);sys.exit(2)
        rows.sort(key=lambda r:r['t'])
        assert len(set(r['t'] for r in rows))==len(rows) and {r['build'] for r in rows}=={BUILD}
        ans=analyze(rows); print(json.dumps(ans,separators=(',',':')))
