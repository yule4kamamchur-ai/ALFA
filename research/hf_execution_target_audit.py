"""Offline ALFA PAPER execution/structural target audit, frozen 2026-12-30.

Input immutable public runtime state snapshots from the manifest. No scanner,
native state, market or exchange calls. HTTP fetch is optional to public GitHub
raw immutable SHAs ONLY; offline --dir is preferred. All economic results are
actual native PAPER ledger or explicitly chart-only sensitivity, never trades.
"""
from __future__ import annotations
import argparse, collections, concurrent.futures, hashlib, json, math, re, datetime
import statistics, sys, time, urllib.request
from pathlib import Path

HF='HIGH_FREQ_PAPER_V1'
ROUTES={'SMC_ORDER_BLOCK','SMC_FVG','SMC_SWEEP_MSS','LIQUIDITY_SWEEP','BREAKOUT_RETEST','ICT_BREAKER_BLOCK','ICT_MITIGATION_BLOCK','ICT_REJECTION_BLOCK','ICT_FALSE_FLAG'}
POST='b21469280e87d771608753b3581450ed3e55ee00'
PREP_CUTOFF='86b5bc7486fec24c897dd4d3ee392f7c330e419b'
COST_BPS=(.0012,.0016)
HORIZON_MS=240*60_000
def h(x):return hashlib.sha256(x.encode()).hexdigest() if isinstance(x,str) else None
def num(x):return isinstance(x,(int,float)) and math.isfinite(x)
def rd(x): return round(x,8) if isinstance(x,(float,int)) else x
def median(xs):return rd(statistics.median(xs)) if xs else None
def metric(rows, key):
    vals=[r[key] for r in rows if num(r.get(key))]
    gains=sum(max(0,v) for v in vals); losses=sum(max(0,-v) for v in vals)
    eq=hi=mdd=0.0
    for v in vals:
        eq+=v;hi=max(hi,eq);mdd=max(mdd,hi-eq)
    return {'n':len(vals),'wins':sum(v>0 for v in vals),'losses':sum(v<0 for v in vals),'wr':rd(sum(v>0 for v in vals)/len(vals)) if vals else None,'net':rd(sum(vals)),'pf':rd(gains/losses) if losses else None,'ev':rd(sum(vals)/len(vals)) if vals else None,'realized_mdd':rd(mdd)}
def phase(ts):
    # first confirmed PR206 12:46 Kyiv / PR207 13:41 Kyiv; exact build recorded separately
    return 'HF_BEFORE_PR206' if ts<1798541160000 else ('HF_PR206_BEFORE_PR207' if ts<1798544460000 else 'HF_PR207')
def fetch(m,root):
    sha=m['sha']
    if not isinstance(sha,str) or not re.fullmatch(r'[0-9a-f]{40}',sha):raise ValueError('immutable SHA required')
    for attempt in range(3):
        try:
            if root:
                x=json.loads((Path(root)/(sha+'.json')).read_text())
            else:
                url='https://raw.githubusercontent.com/yule4kamamchur-ai/ALFA/'+sha+'/state/multi_scanner_state.json'
                with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'ALFA-PAPER-offline-Audit'}),timeout=35) as f:x=json.load(f)
            return sha,x
        except Exception:
            if root or attempt==2:raise
            time.sleep(attempt+1)
def identity(a):
    t=a.get('placed_ts');s=a.get('symbol')
    return (s,t) if isinstance(s,str) and type(t) is int else None
def exact_trade(a,b):
    aid=a.get('signal_id') or a.get('trade_id');bid=b.get('trade_id') or b.get('signal_id')
    return isinstance(aid,str) and bool(aid) and aid==bid and a.get('symbol')==b.get('symbol') and a.get('placed_ts')==b.get('placed_ts') and a.get('entry')==b.get('entry') and a.get('side')==b.get('side')
def clean_match(rows,b):
    """Only unique exact raw-signal, event, route, side, order, gross RR and terminal reason.
    LIMIT :DNA suffix is never guessed; reconstruct from immutable native best receipt only.
    """
    ev=b.get('signal_event_key');sym=b.get('symbol');sig=b.get('signal_id_sha256');order=b.get('order_type')
    if not ev or not sym or not sig or order not in ('MARKET','LIMIT'):return None
    if not all(num(b.get(k)) for k in ('entry','stop','tp')):return None
    rr=(b['tp']-b['entry'])/(b['entry']-b['stop']) if b.get('entry')!=b.get('stop') else None
    if rr is None or rr<=0:return None
    matches=[r for r in rows if r.get('symbol')==sym and r.get('canonical_route')==b.get('route') and r.get('event_sha256')==h(ev) and r.get('signal_sha256')==sig and r.get('side')==b.get('side') and r.get('target_outcomes',{}).get('clean',{}).get(b.get('outcome'),0)>0 and sum(1 for v in r.get('nearest_targets',[]) if v.get('order_type')==order and math.isclose(v.get('gross_rr',0),rr,abs_tol=1e-8,rel_tol=0))==1]
    return matches[0] if len(matches)==1 else None
def best_match(rows,b,i):
    rec=b.get('tp_next_structural_receipt') or {}; ident=rec.get('identity')
    if not isinstance(ident,list) or len(ident)!=8:return None
    sym,ev,sig,side,e,s,tp,order=ident
    if (sym,side,e,s,tp,order)!=(i['symbol'],b.get('side'),b.get('entry'),b.get('stop'),b.get('tp'),b.get('order_type')):return None
    raw=sig
    if order=='LIMIT' and isinstance(sig,str):
        j=sig.rfind(':DNA:')
        try:
            if j>0 and float(sig[j+5:])==e:raw=sig[:j]
        except ValueError:pass
    why=b.get('final_admission_reason') or b.get('reason')
    a=dict(symbol=sym,signal_event_key=ev,signal_id_sha256=h(raw),side=side,entry=e,stop=s,tp=tp,route=b.get('route'),order_type=order,outcome=why)
    return a if clean_match(rows,a) else None
def ladder(a):
    rec=a.get('tp_next_structural_receipt') or {}; ident=rec.get('identity')
    if not isinstance(ident,list) or len(ident)!=8:return None
    sym,ev,sig,side,e,s,tp,order=ident
    entry=a.get('entry'); stop=a.get('initial_stop',a.get('stop')); target=a.get('tp'); o=a.get('order_type') or a.get('route')
    if (sym,side,e,s,tp,order)!=(a.get('symbol'),a.get('side'),entry,stop,target,o):return None
    if not isinstance(ev,str) or not ev or ev!=a.get('signal_event_key') or not isinstance(sig,str) or not sig or sig!=(a.get('signal_id') or a.get('trade_id')):return None
    risk=abs(e-s)
    if risk<=0:return None
    chosen=rec.get('chosen'); skips=rec.get('skipped')
    if not isinstance(chosen,dict) or not isinstance(skips,list) or chosen.get('tp')!=tp:return None
    rows=skips+[chosen]; last=0; out=[]
    when=rec.get('decision_ms')
    if type(when) is not int or type(a.get('placed_ts')) is not int or not 0<when<=a['placed_ts']:return None
    for q in rows:
        p=q.get('tp');ss=q.get('source') or {};rr=side*(p-e)/risk if num(p) else -1
        if rr<=last or not num(ss.get('known')) or ss['known']>when:return None
        if not math.isclose(float(q.get('gross_rr',0)),rr,abs_tol=1e-8,rel_tol=0):return None
        last=rr;out.append(dict(tp=p,gross_rr=rd(rr),type=ss.get('type'),step=ss.get('step'),kind=ss.get('kind'),crossed=ss.get('crossed')))
    return out
def proxy(geo,m1,cutoff,cost):
    """Fixed 240m chart-only first passage, no invented native fill; conservative gaps
    and ambiguous partial minute/fill bar. LIMIT uses strict tick and frozen TTL 60m.
    This does NOT reproduce native missed-target/price-away cancellation, BE,
    Profit Lock, Runner, exact funding, quote/depth proof or economic admission.
    """
    e,s,tp,d,t,o,tick=(geo[k] for k in ('entry','stop','tp','side','decision','order_type','tick'))
    if not all(num(v) for v in (e,s,tp,t,tick)) or tick<=0 or d*(e-s)<=0 or d*(tp-e)<=0:return ('UNKNOWN_GEOMETRY',None)
    r=abs(e-s)
    def bar(ms):return m1.get((geo['symbol'],ms//1000))
    def hs(k):return k[2]<=s if d==1 else k[1]>=s
    def ht(k):return k[1]>=tp if d==1 else k[2]<=tp
    def lf(k):return k[2]<=e-tick+1e-10 if d==1 else k[1]>=e+tick-1e-10
    def net(exit):return (d*(exit-e)-cost*e)/r
    start=((t+59999)//60000)*60000;part=(t//60000)*60000
    if part!=start:
        k=bar(part)
        if k is None:return ('CENSORED_START',None)
        if (o=='LIMIT' and lf(k)) or(o=='MARKET' and (hs(k) or ht(k))):return ('UNKNOWN_PARTIAL',None)
    fill=t
    if o=='LIMIT':
        expires=t+3600000;fill=None;z=start
        while z+60000<=expires:
            if z+60000>cutoff:return ('CENSORED_TTL',None)
            k=bar(z)
            if k is None:return ('CENSORED_TTL',None)
            if lf(k):
                if d*(k[0]-s)<=0:return ('UNKNOWN_FILL_GAP',None)
                fill=z
                if hs(k):return ('SL',net(s))
                if ht(k):return ('UNKNOWN_FILL_TARGET',None)
                start=z+60000;break
            z+=60000
        if fill is None:
            if z<expires:
                k=bar(z) if z+60000<=cutoff else None
                if k is None:return ('CENSORED_TTL',None)
                if lf(k):return ('UNKNOWN_EXPIRY_PARTIAL',None)
            return ('NO_CHART_FILL',None)
    elif o!='MARKET':return ('UNKNOWN_ORDER',None)
    end=fill+HORIZON_MS;last=None
    for z in range(start,end-59999,60000):
        if z+60000>cutoff:return ('CENSORED_POST_FILL',None)
        k=bar(z)
        if k is None:return ('CENSORED_POST_FILL',None)
        if hs(k):return ('SL',net(min(s,k[0]) if d==1 else max(s,k[0])))
        if ht(k):return ('TP',net(tp))
        last=k
    if last is None:return ('UNKNOWN_HORIZON',None)
    return ('TIMEOUT_240M',net(last[3]))
def path_excursions(a,bars,cutoff):
    e, s, d=a.get('entry'),a.get('initial_stop'),a.get('side');o=a.get('order_type') or a.get('route')
    opened=a.get('opened_ts');closed=a.get('closed_ts') or cutoff
    if not all(num(v) for v in (e,s,opened,closed)) or d not in [-1,1] or d*(e-s)<=0:return None
    # Strict interior only. Native M1 stop/target exits may be recorded at the
    # terminal candle END: exclude the entire bar ending at exact close too,
    # since its subsequent extremes need not precede the intrabar stop.
    first=(opened//60000+1)*60000;end=closed//60000*60000
    if num(a.get('closed_ts')) and closed%60000==0:end-=60000
    expected=list(range(first,end,60000))
    series=[(ms,bars.get((a['symbol'],ms//1000))) for ms in expected]
    prices=[k for _,k in series if k is not None]
    r=abs(e-s)
    mfe=max([0]+[d*((k[1] if d==1 else k[2])-e)/r for k in prices])
    mae=max([0]+[-d*((k[2] if d==1 else k[1])-e)/r for k in prices])
    if num(a.get('exit')):
        z=d*(a['exit']-e)/r;mfe=max(mfe,z);mae=max(mae,-z)
    return {'mfe_lb_r':rd(mfe),'mae_lb_r':rd(mae),'closed_m1_used':len(prices),'closed_m1_expected':len(expected),'missing':len(expected)-len(prices)}
def market_same_structure_rr(a):
    """Immediate MARKET price sensitivity using the exact funded LIMIT's own
    captured side-specific quote; never change SL/TP or imagine a market fill.
    It proves exclusion only when gross RR already falls below the floor.
    """
    from decimal import Decimal, InvalidOperation
    if a.get('order_type')!='LIMIT' or a.get('side') not in (1,-1) or type(a.get('placed_ts')) is not int or a['placed_ts']<=0 or not isinstance(a.get('symbol'),str):return None
    witness=((a.get('sizing') or {}).get('primary_leverage_witness') or {})
    c=witness.get('candidate') or {}
    keys=('symbol','side','entry','stop','tp','order_type')
    if witness.get('verified_ts')!=a.get('placed_ts') or any(c.get(k)!=a.get(k) for k in keys):return None
    if a.get('initial_stop')!=a.get('stop'):return None
    try:
        e,sl,tp,q=[Decimal(str(v)) for v in (a['entry'],a['initial_stop'],a['tp'],c['ask' if a['side']==1 else 'bid'])]
        d=Decimal(a['side'])
        if not all(v.is_finite() and v>0 for v in (e,sl,tp,q)) or d*(q-e)<=0:return None
        if d*(e-sl)<=0 or d*(tp-e)<=0 or d*(q-sl)<=0 or d*(tp-q)<=0:return None
        rr=d*(tp-q)/(d*(q-sl));limit_rr=d*(tp-e)/(d*(e-sl))
        return {'market_gross_rr':str(rr),'limit_gross_rr':str(limit_rr),'result':'GROSS_RR_BELOW_1_70' if rr<Decimal('1.70') else 'OTHER_ECONOMICS_AND_NATIVE_GATES_UNKNOWN'}
    except (KeyError,TypeError,ValueError,InvalidOperation,ZeroDivisionError):return None

def substitution_audit(manifest,root=None,workers=6):
    """Each manifest record binds one public placement SHA + symbol + placed timestamp.
    Does not simulate MARKET; compares the frozen exact structural levels only.
    """
    keys={(a.get('symbol'),a.get('placed_ts')) for a in manifest}
    if not manifest or len(keys)!=len(manifest):raise ValueError('empty or duplicate placement manifest')
    rows=[]
    for rec,(sha,x) in zip(manifest,concurrent.futures.ThreadPoolExecutor(max_workers=workers).map(lambda m:fetch(m,root),manifest)):
        matches=[a for a in x.get('cm_slot',{}).get('active_positions',[]) if a.get('symbol')==rec['symbol'] and a.get('placed_ts')==rec['placed_ts']]
        result=market_same_structure_rr(matches[0]) if len(matches)==1 else None
        rows.append({'source_sha':sha,'result':(result or {}).get('result','UNKNOWN'), 'market_gross_rr':(result or {}).get('market_gross_rr'),'limit_gross_rr':(result or {}).get('limit_gross_rr')})
    return {'n':len(rows),'counts':dict(collections.Counter(a['result'] for a in rows)),'rows':rows}

def strict_limit_fill_witness(x,rec):
    """Exact simulator evidence, never an exchange execution claim."""
    from decimal import Decimal, InvalidOperation
    rows=[a for a in x.get('cm_slot',{}).get('active_positions',[]) if all(a.get(k)==rec.get(k) for k in ('symbol','placed_ts','opened_ts'))]
    if len(rows)!=1:return None
    a=rows[0];o=a.get('opened_ts');p=a.get('placed_ts'); events=a.get('eval_events')
    if a.get('order_type')!='LIMIT' or a.get('phase')!='OPEN' or a.get('alpha_limit_strict') is not True or a.get('side') not in (-1,1):return None
    if type(o) is not int or type(p) is not int or not p<=o or not isinstance(events,list) or len(events)!=2:return None
    if events[0]!=dict(step='PLACED',ts=p,observed_at_ms=p):return None
    event=events[1];step=event.get('step')
    if event.get('ts')!=o or type(event.get('observed_at_ms')) is not int or not o<=event['observed_at_ms']<=x['updated_ts']:return None
    inst=[i for i in x.get('instruments',[]) if i.get('symbol')==a.get('symbol')]
    if len(inst)!=1:return None
    i=inst[0]
    try:
        e,tick=Decimal(str(a['entry'])),Decimal(str(a['tick']))
        if not e.is_finite() or not tick.is_finite() or min(e,tick)<=0:return None
        d=Decimal(a['side'])
        if step=='FILL_QUOTE':
            q=i.get('ask' if d==1 else 'bid')
            if i.get('quote_ts')!=o or a.get('last_quote_ts')!=o or a.get('last_quote')!=q:return None
        elif step=='FILL_BAR':
            if o%60000 or o>x['scan_started_ts']:return None
            b=[b for b in i.get('chart_candles_1m',[]) if b.get('t')==(o-60000)//1000]
            if len(b)!=1:return None
            q=b[0].get('l' if d==1 else 'h')
        else:return None
        q=Decimal(str(q))
        if not q.is_finite() or q<=0:return None
        return {'result':'STRICT_ONE_TICK_WITNESSED' if d*(e-q)>=tick else 'STRICT_ONE_TICK_NOT_WITNESSED','type':step}
    except (KeyError,TypeError,ValueError,InvalidOperation):return None

def strict_fill_audit(manifest,root=None,workers=6):
    keys={(a.get('symbol'),a.get('placed_ts'),a.get('opened_ts')) for a in manifest}
    if not manifest or len(keys)!=len(manifest):raise ValueError('empty or duplicate fill manifest')
    rows=[]
    for rec,(sha,x) in zip(manifest,concurrent.futures.ThreadPoolExecutor(max_workers=workers).map(lambda m:fetch(m,root),manifest)):
        v=strict_limit_fill_witness(x,rec) or {'result':'UNKNOWN','type':None}
        rows.append({'source_sha':sha,**v})
    return {'n':len(rows),'counts':dict(collections.Counter(z['result'] for z in rows)),'rows':rows}

def main(manifest,root=None,workers=12):
    if not manifest or len({v['sha'] for v in manifest})!=len(manifest):raise ValueError('empty or duplicate immutable manifest')
    stamps=set();builds=collections.Counter();phase_builds=collections.defaultdict(collections.Counter);phases=collections.defaultdict(lambda:collections.Counter());order_counts=collections.defaultdict(collections.Counter)
    unique=collections.defaultdict(set); raw_pairs=set(); simultaneous=set(); all_best=collections.Counter(); receipt_candidates=[]
    bars={};conflicts=set();bar_rows=0;ordmap={};terminal={};last=None;missing=[];raw_unbound=0;dropped=0
    for j,(sha,x) in enumerate(concurrent.futures.ThreadPoolExecutor(max_workers=workers).map(lambda m:fetch(m,root),manifest)):
        now=x.get('updated_ts')
        if not isinstance(now,int) or now in stamps or last and now<=last[1]['updated_ts']:raise ValueError('missing/nonmonotonic state '+sha)
        mcommit=manifest[j]
        if sha!=mcommit['sha'] or now>int(datetime.datetime.fromisoformat(mcommit['date'].replace('Z','+00:00')).timestamp()*1000)+999:raise ValueError('commit/state timestamp mismatch '+sha)
        stamps.add(now);last=(sha,x)
        m=x['main_summary'];d=m.get('clean_path_diagnostics') or {};da=m.get('decision_audit') or {}
        build=(da.get('native_dna_ab_receipts') or {}).get('source_build_sha','UNKNOWN');builds[build]+=1
        p=phase(now);phase_builds[p][build]+=1;c=phases[p];c['cycles']+=1;c['raw']+=da.get('raw_candidates',0);c['clean_omitted']+=d.get('omitted',0);c['target_omitted']+=d.get('target_outcomes_omitted',0)
        c['observer_errors']+=d.get('observer_errors',0); c['health_ok']+=int(x.get('health',{}).get('status')=='OK')
        for ot,f in ((da.get('market_limit_funnel') or {}).get('by_raw_and_target_order') or {}).items():
            for k in ('raw_observations','target_observations','raw_unknown_event_observations','target_unknown_event_observations'):
                order_counts[(p,ot)][k]+=f.get(k,0)
        cr=[r for r in d.get('records',[]) if r.get('scope')=='ALLOWED']
        c['allowed_raw']+=len(cr); c['clean_target_observations']+=sum(sum(r.get('target_outcomes',{}).get('clean',{}).values()) for r in cr)
        by_event=collections.defaultdict(set)
        for r in cr:
            ot=r.get('order_type') or 'UNKNOWN';order_counts[(p,ot)]['allowed_raw_observations']+=1
            ev=r.get('event_sha256');route=r.get('canonical_route');sid=r.get('signal_sha256')
            if ev and route and sid:
                unique[(p,ot,'raw_event_route')].add((r.get('symbol'),r.get('side'),ev,route))
                unique[(p,ot,'raw_signal')].add(sid)
                key=(r.get('symbol'),r.get('side'),ev,route)
                by_event[key].update(q.get('order_type') for q in r.get('nearest_targets',[]) if q.get('order_type') in ['MARKET','LIMIT'])
            else:raw_unbound+=1
            for q in r.get('nearest_targets',[]):
                ot2=q.get('order_type') or 'UNKNOWN';order_counts[(p,ot2)]['clean_target_geometry_receipt_observations']+=1
                if ev and route:unique[(p,ot2,'generated_event_route')].add((r.get('symbol'),r.get('side'),ev,route))
            order_counts[(p,ot)]['nearest_targets_omitted']+=r.get('nearest_targets_omitted',0)
        for key,types in by_event.items():
            if p=='HF_PR207' and types=={'MARKET','LIMIT'}:raw_pairs.add((sha,*key));simultaneous.add(key)
        # Only post-PR207, exact raw-signal hashes and unique matching frozen geometry.
        # This excludes ambiguous LIMIT variants: no inferred fills from raw funnel.
        if p=='HF_PR207':
            base=(da.get('base_context_diag') or {})
            c['base_diag_omitted']+=base.get('omitted',0)
            co=collections.defaultdict(dict)
            dup=set()
            ticks={i['symbol']:i.get('tick') for i in x.get('instruments',[])}
            for b in base.get('records',[]):
                if b.get('route') not in ROUTES or b.get('outcome') in ['ALFA_CLEAN_BASELINE_OBSERVATION_ONLY','ALFA_CLEAN_PROFILE_ROUTE_BLOCKED'] or b.get('target_origin')!='NATIVE_BASE':continue
                if not clean_match(cr,b):continue
                key=(b['symbol'],b['side'],h(b['signal_event_key']),b['route']);ot=b['order_type']
                geo={k:b[k] for k in ('symbol','side','entry','stop','tp','order_type')};geo.update(decision=now,tick=ticks.get(b['symbol']),reason=b.get('outcome'))
                if ot in co[key] and co[key][ot]!=geo:dup.add(key)
                else:co[key][ot]=geo
                all_best['exact_base_geometry_matches']+=1
            for i in x.get('instruments',[]):
                b=i.get('v168_best_potential') or {};a=best_match(cr,b,i)
                if not a:continue
                all_best['exact_best_geometry_matches']+=1
                key=(a['symbol'],a['side'],h(a['signal_event_key']),a['route']);ot=a['order_type']
                geo={k:a[k] for k in ('symbol','side','entry','stop','tp','order_type')};geo.update(decision=b['tp_next_structural_receipt']['decision_ms'],tick=i.get('tick'),reason=a.get('outcome'))
                if ot in co[key]:
                    old=co[key][ot]
                    if any(old[k]!=geo[k] for k in ('entry','stop','tp')):dup.add(key)
                else:co[key][ot]=geo
            for key, arms in co.items():
                if key not in dup and set(arms)=={'MARKET','LIMIT'} and arms['MARKET']['decision']==arms['LIMIT']['decision']:
                    # Both exact geometry in same immutable scan; financial and execution proof still missing.
                    receipt_candidates.append((sha,key,arms))
        for i in x.get('instruments',[]):
            for q in i.get('chart_candles_1m') or []:
                t=q.get('t')
                if not isinstance(t,int) or t*1000+60000>x['scan_started_ts']:continue
                vals=tuple(q.get(k) for k in ('o','h','l','c','v'))
                if not all(num(v) for v in vals):continue
                key=i['symbol'],t;bar_rows+=1
                if key not in bars:bars[key]=vals
                elif bars[key]!=vals:conflicts.add(key);bars[key]=None
        for a in (x.get('cm_slot') or {}).get('active_positions',[]):
            if a.get('entry_profile')!=HF:continue
            key=identity(a)
            if not key:continue
            if key not in ordmap:
                ordmap[key]={'first_sha':sha,'first_observed_ts':now,'placement':a,'last_sha':sha,'last':a,'phases':set()}
            v=ordmap[key];v['last']=a;v['last_sha']=sha;v['phases'].add(a.get('phase'))
        for a in (x.get('limit_terminal_receipts') or {}).get('rows',[]):
            key=identity(a)
            if key:
                q=terminal.setdefault(key,[]);entry=(sha,a)
                if entry not in q:q.append(entry)
        if j%100==99:print('processed '+str(j+1),file=sys.stderr,flush=True)
    cutoff=last[1]['updated_ts'];closed=[a for a in last[1]['closed_history'] if a.get('entry_profile')==HF and a.get('close_origin')=='BOT' and num(a.get('placed_ts'))]
    byclose={identity(a):a for a in closed};current={identity(a):a for a in last[1].get('cm_slot',{}).get('active_positions',[]) if a.get('entry_profile')==HF}
    rows=[]
    for key,v in ordmap.items():
        orig=v['placement'];latest=current.get(key) or byclose.get(key) or v['last'];o=orig.get('order_type')
        if key in byclose:
            final=byclose[key]
            status='CLOSED' if exact_trade(orig,final) else 'UNKNOWN_IDENTITY'
        elif key in current:
            final=current[key]; status=final.get('phase') if exact_trade(orig,final) else 'UNKNOWN_IDENTITY'
        else:
            final=v['last'];term_rows=terminal.get(key,[])
            terminal_unique=len({json.dumps(q,sort_keys=True) for _,q in term_rows})==1
            status='TERMINAL_UNFILLED' if terminal_unique and v['phases']=={'PENDING_LIMIT'} and all(a.get('status')=='OBSERVED' for _,a in term_rows) else 'DISAPPEARED_UNKNOWN'
        placed=orig['placed_ts'];opened=final.get('opened_ts');known=orig.get('signal_known_ts')
        ladder_info=ladder(orig);near=ladder_info[0] if ladder_info else None
        rr=orig.get('alfa_rr_plan') or {};sizing=orig.get('sizing') or {};witness=sizing.get('primary_leverage_witness') or {};cand=witness.get('candidate') or {}
        exact_quote=(witness.get('verified_ts')==placed and all(cand.get(k)==orig.get(k) for k in ('symbol','side','entry','stop','tp','order_type')))
        bid=cand.get('bid') if exact_quote else None;ask=cand.get('ask') if exact_quote else None
        recognition_price=ask if orig.get('side')==1 else bid
        # exact native admitted quote, not raw signal recognition quote
        entry=orig.get('entry');distance=100*abs(entry-recognition_price)/recognition_price if num(recognition_price) and recognition_price>0 else None
        exc=path_excursions(final,bars,cutoff) if status in ['OPEN','CLOSED'] else None
        peak=final.get('peak_r') if status in ['OPEN','CLOSED'] else None
        runner=final.get('v1713_runner_state') or {}
        target_reach=bool(runner.get('initial_target_reached')) if runner.get('initial_target_reached') is not None else None
        def observed_peak_hit(q):
            if not num(peak):return None
            rr=q['gross_rr']
            # Native peak_R rounded in closed ledger; proximity to boundary is unknown.
            if abs(peak-rr)<=.0001:return None
            return peak>rr
        if ladder_info and num(peak):
            target_reach=observed_peak_hit(ladder_info[-1]) if target_reach is None else target_reach
        known_hit=runner.get('initial_target_known_ts')
        row=dict(symbol=key[0],side=orig.get('side'),route=orig.get('route_name'),order=o,status=status,placed=placed,opened=opened if status in ['CLOSED','OPEN'] else None,closed=final.get('closed_ts') if status=='CLOSED' else None,first_sha=v['first_sha'],last_sha=v['last_sha'],
            terminal=terminal.get(key),signal_to_fill_ms=opened-known if status in ['OPEN','CLOSED'] and num(opened) and num(known) and opened>=known else None,placement_to_fill_ms=opened-placed if status in ['OPEN','CLOSED'] and num(opened) and opened>=placed else None,
            admitted_quote_distance_pct=rd(distance),frozen_ttl_ms=orig.get('expires_ts')-placed if o=='LIMIT' and num(orig.get('expires_ts')) else None,entry=entry,initial_stop=orig.get('initial_stop'),tp=orig.get('tp'),planned_gross_rr=rr.get('planned_gross_rr'),planned_net_rr=rr.get('planned_net_rr'),planned_net_tp=rr.get('planned_net_tp'),planned_loss=rr.get('planned_loss'),
            native_cost_r=witness.get('cost_proof',{}).get('max_cost_r'),reason=final.get('reason') if status=='CLOSED' else None,net_usd=final.get('net_usd') if status=='CLOSED' else None,net_r=final.get('net_r') if status=='CLOSED' else None,gross_r=final.get('gross_r') if status=='CLOSED' else None,cost_r=final.get('cost_r_estimate') if status=='CLOSED' else None,funding_r=final.get('funding_r') if status=='CLOSED' else None,risk_usd=final.get('risk_usd') if status=='CLOSED' else None,
            native_peak_r=peak,excursions=exc,chosen_rank=len(ladder_info) if ladder_info else None,first_levels=ladder_info[:3] if ladder_info else None,chosen_target=ladder_info[-1] if ladder_info else None,first_level_below_rr_1_70=near['gross_rr']<1.7 if near else None,chosen_touched=target_reach,target_known_ms=known_hit,minutes_to_target=(known_hit-opened)/60000 if num(known_hit) and num(opened) and known_hit>=opened else None,
            first_three_touch_flags=[observed_peak_hit(q) for q in ladder_info[:3]] if ladder_info and num(peak) else None,
            peak_fraction_of_planned_tp=rd(peak/rr['planned_gross_rr']) if num(peak) and num(rr.get('planned_gross_rr')) and rr['planned_gross_rr']>0 else None,
            admission_fee_rates={k:cand.get(k) for k in ('entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','funding_rate')},regime=orig.get('regime'))
        rows.append(row)
    rows.sort(key=lambda z:z['placed']);closedrows=sorted([a for a in rows if a['status']=='CLOSED'],key=lambda z:z['closed'])
    out={'window':{'manifest_n':len(manifest),'first':manifest[0],'last':manifest[-1],'cutoff_ms':cutoff},'builds':dict(builds),'phase_builds':{k:dict(v) for k,v in phase_builds.items()},'phases':{k:dict(v) for k,v in phases.items()},'order_funnel':{'|'.join(k):dict(v) for k,v in order_counts.items()},'unique_counts':{'|'.join(k):len(v) for k,v in unique.items()},'identity_missing_raw_obs':raw_unbound,
         'm1_rows':bar_rows,'m1_unique':len(bars),'m1_conflicts':len(conflicts),'exact_pairs':{'raw_simultaneous_event_route_scan_n':len(raw_pairs),'raw_unique_event_route_n':len(simultaneous),'exact_matched_geometry_scan_pairs':len(receipt_candidates),'same_event_route_across_scans_both_types_n':len(unique.get(('HF_PR207','MARKET','generated_event_route'),set()) & unique.get(('HF_PR207','LIMIT','generated_event_route'),set())),**all_best},'orders':rows}
    paired={}
    for sha,key,arms in receipt_candidates:
        if key not in paired:paired[key]=(sha,arms)
    psummary=[]
    for key,(sha,arms) in paired.items():
        reasons={ot:geo.get('reason') for ot,geo in arms.items()}
        arm={ot:{'geometry':{k:v for k,v in geo.items() if k!='symbol'},'outcomes':[proxy(geo,bars,cutoff,cost) for cost in COST_BPS]} for ot,geo in arms.items()}
        psummary.append(dict(source_sha=sha,route=key[-1],arms=arm,reasons=reasons))
    out['paired_chart_only_first_event']=psummary
    for ot in ['MARKET','LIMIT']:
        rr=[a for a in rows if a['order']==ot];cc=[a for a in closedrows if a['order']==ot];fill=[a for a in rr if a['status']in ['OPEN','CLOSED']]
        out.setdefault('native',{})[ot]={'orders':len(rr),'fills':len(fill),'closed':len(cc),'statuses':dict(collections.Counter(a['status'] for a in rr)),'fill_rate':rd(len(fill)/len(rr)) if rr else None,'verified_expiry_n':sum(any(q.get('reason')=='LIMIT_EXPIRED' for _,q in (a.get('terminal') or [])) for a in rr),
            'net_usd':metric(cc,'net_usd'),'net_r':metric(cc,'net_r'),'median_place_to_fill_ms':median([a['placement_to_fill_ms'] for a in fill if num(a['placement_to_fill_ms'])]),'median_signal_known_to_fill_ms':median([a['signal_to_fill_ms'] for a in fill if num(a['signal_to_fill_ms'])]),'median_admitted_quote_distance_pct':median([a['admitted_quote_distance_pct'] for a in rr if num(a['admitted_quote_distance_pct'])]),
            'median_peak_r_closed':median([a['native_peak_r'] for a in cc if num(a['native_peak_r'])]),'median_mae_lb_r_closed':median([a['excursions']['mae_lb_r'] for a in cc if a['excursions']]),'median_cost_r_closed':median([a['cost_r'] for a in cc if num(a['cost_r'])]),'median_funding_r_closed':median([a['funding_r'] for a in cc if num(a['funding_r'])])}
    out['native']['ALL']=metric(closedrows,'net_usd');out['missing_closed_placement_keys']=len(set(byclose)-set(ordmap))
    filledrows=[a for a in rows if a['status'] in ('OPEN','CLOSED')]
    out['target_summary']={'all_ladder_n':sum(a['chosen_rank'] is not None for a in rows),'chosen_rank_distribution':dict(collections.Counter(str(a['chosen_rank']) for a in rows)),'first_target_below_1_70_n':sum(a['first_level_below_rr_1_70'] is True for a in rows),'closed_n':len(closedrows),'closed_first3_peak_hits':[sum(bool(a.get('first_three_touch_flags') and len(a['first_three_touch_flags'])>j and a['first_three_touch_flags'][j] is True) for a in closedrows) for j in range(3)],'closed_chosen_hits':sum(a['chosen_touched'] is True for a in closedrows),'filled_chosen_hits_so_far':sum(a['chosen_touched'] is True for a in filledrows),'open_censored':sum(a['status']=='OPEN' for a in rows),'chosen_source_counts':dict(collections.Counter(str(q['chosen_target']['type'])+'|'+str(q['chosen_target']['step']) for q in rows if q.get('chosen_target'))),'closed_exit_reasons':dict(collections.Counter(q['reason'] for q in closedrows)),'median_peak_over_planned_gross_tp_closed':median([a['peak_fraction_of_planned_tp'] for a in closedrows if num(a['peak_fraction_of_planned_tp'])]),'native_initial_tp_known_minutes':[a['minutes_to_target'] for a in closedrows if num(a['minutes_to_target'])],'closed_m1_expected':sum(a['excursions']['closed_m1_expected'] for a in closedrows if a.get('excursions')),'closed_m1_missing':sum(a['excursions']['missing'] for a in closedrows if a.get('excursions'))}

    return out
if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--manifest',required=True);ap.add_argument('--dir');ap.add_argument('--public-github',action='store_true');ap.add_argument('--workers',type=int,default=12);ap.add_argument('--mode',choices=('replay','substitution','fill-witness'),default='replay')
    args=ap.parse_args()
    if not args.dir and not args.public_github:ap.error('select --dir or explicit --public-github')
    manifest=json.loads(Path(args.manifest).read_text())
    print(json.dumps(({'replay':main,'substitution':substitution_audit,'fill-witness':strict_fill_audit}[args.mode])(manifest,args.dir,args.workers),indent=2,ensure_ascii=False))
