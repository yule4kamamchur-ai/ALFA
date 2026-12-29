import unittest
from dataclasses import replace
import mexc_early_v1687 as early
import mexc_multi_scanner as sc
from mexc_direction import signal_event_key

T=1800000000000
def b(ts,o,h,l,c,v=100.):return sc.Bar(ts,o,h,l,c,v)
def mirror(rows):return [b(x.ts,200-x.open,200-x.low,200-x.high,200-x.close,x.volume) for x in rows]

def fixture(side=1):
    f=[b(T-(25-i)*300000,99.8,100.,99.6,99.8) for i in range(25)]
    f[-1]=b(T-300000,99.85,100.55,99.8,100.3,200.)
    m=[b(T-(25-i)*60000,99.9,100.05,99.75,99.9) for i in range(25)]
    m[-1]=b(T-60000,100.,100.55,99.9,100.3,200.)
    m += [b(T,100.25,100.30,99.99,100.05),b(T+60000,100.05,100.35,100.0,100.25)]
    h=[b(T-(80-i)*3600000,90+i*.1,90.2+i*.1,89.8+i*.1,90.1+i*.1) for i in range(80)]
    m15=[b(T-(80-i)*900000,96+i*.05,96.1+i*.05,95.9+i*.05,96.05+i*.05) for i in range(80)]
    now=T+120000+500
    if side==-1:f,m,m15,h=map(mirror,(f,m,m15,h))
    q=100.25 if side==1 else 99.75
    base=dict(symbol='SUI_USDT',tick=.01,bid=q-.01 if side==1 else q,ask=q if side==1 else q+.01,
              quote_valid=True,analysis_fresh=True,trend_tick_valid=True,contract_spec={'fixture':True},quote_ts=now)
    return base,m,f,m15,h,now

def same_geometry_fixture(side=1,*,ignition=False):
    """Closed M1/M5/M15/H1 agree exactly; deterministic synthetic source."""
    step=900000; n=96; flat=8; width=2.10 if ignition else 2.13; f=[]
    for i in range(n):
        mid=60+i*(39.8/(n-flat-1)) if i<n-flat else 99.8
        for j in range(3):
            hi,lo=(mid+width,mid-width) if i<n-flat else (100.,99.6)
            f.append(b(T-n*step+i*step+j*300000,mid-.04 if i<n-flat else 99.8,hi,lo,mid,100.))
    f[-1]=b(T-300000,99.85,100.55,99.8,100.3,200.)
    m=[b(x.ts+j*60000,x.open if j==0 else x.close,x.high,x.low,x.close,x.volume/5)
       for x in f for j in range(5)]
    if ignition:
        m[-5:]=[b(T-300000+j*60000,99.85 if j==0 else 99.9,100.05,99.8,99.9,40.) for j in range(4)]+[b(T-60000,99.9,100.55,99.9,100.3,40.)]
    m += [b(T,100.25,100.30,99.99,100.05),b(T+60000,100.05,100.35,100.,100.25)]
    def aggregate(rows,base_step,target_step):
        groups={}
        for x in rows:groups.setdefault(x.ts//target_step*target_step,[]).append(x)
        return [b(k,v[0].open,max(x.high for x in v),min(x.low for x in v),v[-1].close,sum(x.volume for x in v))
                for k,v in groups.items() if len(v)==target_step//base_step and v[0].ts==k]
    m15,h,h4=[aggregate(f,300000,k) for k in (900000,3600000,14400000)]
    if side==-1:f,m,m15,h,h4=map(mirror,(f,m,m15,h,h4))
    assert f==aggregate(m,60000,300000)
    assert m15==aggregate(f,300000,900000)
    assert h==aggregate(f,300000,3600000)
    q=100.25 if side==1 else 99.75;now=T+120500
    base=dict(symbol='SUI_USDT',tick=.01,bid=q-.01 if side==1 else q,ask=q if side==1 else q+.01,
              price=q,quote_valid=True,analysis_fresh=True,trend_tick_valid=True,contract_spec={'fixture':True},quote_ts=now)
    return base,m,f,m15,h,h4,now


class MarketBreakRetest(unittest.TestCase):
    def test_first_closed_causal_retest_and_future_prefix(self):
        for side in (1,-1):
            with self.subTest(side=side):
                base,m,f,m15,h,now=fixture(side)
                out,why=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,spec={'min_stop_pct':.003,'max_stop_pct':.03},existing=[])
                self.assertEqual(why,'READY')
                c=out[0]; self.assertEqual(c['order_type'],'MARKET');self.assertEqual(c['setup'],early.BOS);self.assertEqual(c['v168_market_break_retest']['model'],early.BREAK_RETEST)
                self.assertEqual(c['signal_known_ts'],T+120000)
                self.assertEqual(c['signal_event_key'],signal_event_key(base['symbol'],side,T))
                self.assertEqual(c['v168_market_break_retest']['break_known_ts'],T)
                self.assertEqual(c['target_kind'],'SMC_PLACEHOLDER')
                self.assertGreater(side*(c['entry']-c['structural_stop']),0)
                future=m+[b(now//60000*60000,1.,1000.,.01,999.)]
                again,_=early.break_retest_market(sc,base,{},now,m=future,f=f,fifteen=m15,hour=h,spec={'min_stop_pct':.003,'max_stop_pct':.03},existing=[])
                self.assertEqual(again,out)
    def test_no_chase_gap_consumed_and_duplicate(self):
        base,m,f,m15,h,now=fixture()
        kw=dict(m=m,f=f,fifteen=m15,hour=h,spec={'min_stop_pct':.003,'max_stop_pct':.03},existing=[])
        out,_=early.break_retest_market(sc,base,{},now,**kw)
        self.assertEqual(len(out),1)
        for changed_base,consumed,changed_kw in (
            ({**base,'ask':101.,'bid':100.99},{},{}),
            (base,{out[0]['signal_event_key']:T},{}),
            (base,{}, {'existing':[{**out[0]}]}),
            (base,{}, {'m':m[:-2]+m[-1:]}),
            (base,{}, {'m':m[:-1]}),
            (base,{}, {'m':m[:-2]+[replace(m[-2],low=99.),m[-1]]}),
            (base,{}, {'hour':mirror(h)}),
        ):
            with self.subTest(changed_base=changed_base!=base,consumed=bool(consumed),changed=list(changed_kw)):
                self.assertEqual(early.break_retest_market(sc,changed_base,consumed,now,**{**kw,**changed_kw})[0],[])
        # Previously rejected raw nomination and a distinct LIMIT don't suppress actual later retest.
        for existing in ([{'signal_event_key':out[0]['signal_event_key'],'order_type':'MARKET','status':'WATCH'}],
                         [{'signal_event_key':out[0]['signal_event_key'],'order_type':'LIMIT','status':'READY'}],
                         [{**out[0],'stop':out[0]['stop']-.1}]):
            self.assertEqual(len(early.break_retest_market(sc,base,{},now,**{**kw,'existing':existing})[0]),1)

    def test_clean_hf_true_retest_not_suppressed_by_blocked_raw_same_geometry(self):
        import os
        from unittest.mock import patch
        import alfa_clean_profile as clean
        import alfa_high_freq_paper as hf
        flag='ALFA_CLEAN_BREAK_RETEST_DEDUP_ENABLED'
        for side,ignition in ((side,ignition) for side in (1,-1) for ignition in (False,True)):
            with self.subTest(side=side,ignition=ignition):
                base,m,f,m15,h,_,now=same_geometry_fixture(side,ignition=ignition)
                spec=sc.instrument_spec(base['symbol'])
                kw=dict(m1=m,m5=f,m15=m15,h1=h,spec=spec,market_break_retest=True)
                direct,dwhy=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,spec=spec,existing=[])
                self.assertEqual(dwhy,'READY');expected,=direct
                with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',flag:'false'}),clean.cycle(True),hf.cycle(True):
                    self.assertTrue(hf.active())
                    off,owhy,_=early.select(sc,base,{},now,**kw)
                    self.assertEqual(owhy[early.BREAK_RETEST],'SAME_EVENT_MARKET_INTENT')
                    matches=[x for x in off if x['signal_event_key']==expected['signal_event_key'] and
                        x['order_type']=='MARKET' and all(x[k]==expected[k] for k in ('entry','stop','tp'))]
                    self.assertTrue(matches)
                    self.assertIn(early.IGNITION if ignition else early.BOS,{x['setup'] for x in matches})
                    self.assertTrue(all(not early.is_break_retest_candidate(x) for x in matches))
                    self.assertTrue(all(clean.canonical_route(dict(x,v167_route=x['setup'],v178_context={'entry_model':early.BREAK_RETEST})) is None for x in matches))
                with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',flag:'true'}),clean.cycle(True),hf.cycle(True):
                    on,why,_=early.select(sc,base,{},now,**kw)
                    self.assertEqual(why[early.BREAK_RETEST],'READY')
                    new=[x for x in on if early.is_break_retest_candidate(x)]
                    self.assertEqual(new,[expected])
                    self.assertEqual([x for x in on if not early.is_break_retest_candidate(x)],off)
                    self.assertEqual(clean.canonical_route(dict(expected,v167_route=early.BOS,v178_context={'entry_model':early.BREAK_RETEST})),'BREAKOUT_RETEST')
                    duplicate,dwhy=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,spec=spec,existing=[expected])
                    self.assertEqual((duplicate,dwhy),([], 'SAME_EVENT_MARKET_INTENT'))
                    used,uwhy=early.break_retest_market(sc,base,{expected['signal_event_key']:T},now,m=m,f=f,fifteen=m15,hour=h,spec=spec,existing=[])
                    self.assertEqual((used,uwhy),([], 'CONSUMED'))
                for authority,drain in ((False,False),(True,True)):
                    with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',flag:'true'}),clean.cycle(True,drain=drain),hf.cycle(authority):
                        self.assertFalse(hf.active())
                        legacy,lwhy,_=early.select(sc,base,{},now,**kw)
                        self.assertEqual((legacy,lwhy),(off,owhy))

    def test_same_geometry_retest_through_native_update_no_legacy_probe_enrollment(self):
        import os
        from unittest.mock import patch
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        import test_alfa_atr_raw_detector_fixture as native
        import alfa_primary_liquidation as liq
        base,m,f,m15,h,h4,now=same_geometry_fixture()
        fixture=native.state_fixture
        def state_fixture():
            state,inputs,flow,book,series,clock=fixture()
            self.assertEqual(clock,now)
            row=state['instruments'][0]
            row.update(price=base['price'],bid=base['bid'],ask=base['ask'],liquidation_mark=liq.capture_mark(
                dict(symbol=base['symbol'],timestamp=now,bid1=base['bid'],ask1=base['ask'],fairPrice=(base['bid']+base['ask'])/2),now))
            inputs[base['symbol']].update(price=base['price'])
            return state,inputs,flow,book,series,clock
        def run(flag):
            with (patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_BREAK_RETEST_DEDUP_ENABLED':flag,
                    'ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED':'true'}),hf.cycle(True),
                    patch.object(native,'source_bars',return_value=(base,(m,f,m15,h,h4),now)),
                    patch.object(native,'state_fixture',side_effect=state_fixture)):
                return native.phase2_fixture(enabled=False)
        off,book_a,gets_a=run('false');on,book_b,gets_b=run('true')
        a=off['decision_audit']['market_limit_funnel']['native_market_break_retest']
        b=on['decision_audit']['market_limit_funnel']['native_market_break_retest']
        self.assertEqual(a['raw'],0)
        self.assertEqual(b['raw'],1)
        model=[r for r in on['clean_path_diagnostics']['records'] if r['canonical_route']=='BREAKOUT_RETEST']
        self.assertEqual(len(model),1,model)
        self.assertEqual(model[0]['order_type'],'MARKET')
        for k in ('v168_probes','v168_probe_history','v168_probe_unfilled'):
            self.assertEqual(book_a.get(k),book_b.get(k))
        # The correction is not a trade mandate; all later native geometry,
        # finance, trend and final JIT/Depth guards remain.
        self.assertEqual(gets_a,[])
        self.assertEqual(gets_b,[])
        self.assertEqual(p.positions(book_a),p.positions(book_b))

    def test_native_primary_funnel_new_retest_does_not_bypass_nonpref_or_funding(self):
        import os,copy
        from unittest.mock import patch
        import alfa_runtime as rt
        import mexc_profit_v168 as p
        from test_alfa_runtime import fixture as stock,TwoRiskSlotsTests
        base,m,f,m15,h,now=fixture()
        # Exact generated M5 BOS remains valid but quote has retraced too
        # far from original breakout reference. A new natural closed M1
        # reclaim is present. This is synthetic source, not market evidence.
        f[-1]=b(T-300000,99.85,100.55,99.8,100.39,200.)
        m[-3]=b(T-60000,100.1,100.55,99.9,100.39,200.)
        m[-2]=b(T,100.39,100.4,99.99,100.02)
        m[-1]=b(T+60000,100.02,100.16,100.,100.12)
        for i in range(65,80):
            x=h[i];level=97.5+(i-65)*.13
            h[i]=b(x.ts,level,level+.20,level-.1,level+.1)
        h[-7]=b(h[-7].ts,98.5,98.8,97.9,98.55)
        m15[45]=b(m15[45].ts,m15[45].open,105.1,m15[45].low,m15[45].close,100)
        def bars(r):return [dict(t=x.ts//1000,o=x.open,h=x.high,l=x.low,c=x.close,v=x.volume) for x in r]
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            rt._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true')
            state=sc.run_scan(fetcher=stock,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=100.09,ask=100.1,price=100.1,tick=.01)
            for k,rs in zip(('Min1','Min5','Min15','Min60'),(m,f,m15,h)):
                row.setdefault('_potential_series',{})[k]=bars(rs)
            src=inputs['SUI_USDT'];src.update(tick=.01,price=100.1);src['_alpha_candidates']=[]
            fx=TwoRiskSlotsTests(methodName='runTest');fx.NOW=now;fx.setUp()
            liq=fx.candidate('SUI_USDT');liq.update(entry=100.1);fx.liquidation_fixture(liq);fx.doCleanups()
            liq['liquidation_mark'].update(bid=100.09,ask=100.1)
            row.update({k:liq[k] for k in ('contract_spec','liquidation_metadata','liquidation_mark')})
            state['instruments']=[row]
            state['health']['source']='GITHUB_ACTIONS';state['health']['microstructure_schedule']='DEPTH_LAST'
            def run(enabled,missing=False,moderate=False,stale=False,duplicate=False):
                if enabled is None:os.environ.pop('ALFA_MARKET_BREAK_RETEST_ENABLED',None)
                else:os.environ['ALFA_MARKET_BREAK_RETEST_ENABLED']='true' if enabled else 'false'
                x=copy.deepcopy(state);book={}
                if missing:x['instruments'][0].pop('liquidation_mark')
                if moderate:
                    x['btc_macro']={'state':'BULLISH','pressure':{'level':1,'pressure_side':1,'z_15m':1.2,'asof_ts':now}}
                    x['instruments'][0]['relative_alpha']={'available':True,'label':'LEADER'}
                    x['instruments'][0]['v178_relative']={'asof':now//900000*900000,'z30':.2,'z60':.3,'z240':.4,'turn':.1}


                local_flow=copy.deepcopy(flow)
                if stale:local_flow['SUI_USDT']['depth_ts']=now-2001
                if duplicate:
                    # Distinct raw M1/M5 stops converge to the same genuine
                    # native H1 MARKET stop; no cloned target.
                    x['instruments'][0].update(bid=100.24,ask=100.25,price=100.25)
                    x['instruments'][0]['liquidation_mark'].update(bid=100.24,ask=100.25,fair_price=100.25)
                    ff=list(f);mm=list(m)
                    ff[-1]=b(T-300000,99.85,100.55,99.8,100.3,200.)
                    mm[-3]=b(T-60000,100.,100.55,99.9,100.3,200.)
                    mm[-2]=b(T,100.25,100.30,99.99,100.05)
                    mm[-1]=b(T+60000,100.05,100.35,100.0,100.25)
                    x['instruments'][0]['_potential_series'].update(Min1=bars(mm),Min5=bars(ff))
                # Observe actual enrollment inputs without replacing the native
                # writers; the fixture must exercise a genuine selected MARKET.
                enrollment={'probes':[],'pair_selected':[],'pair_candidates':[]}
                def ident(c):
                    return (c.get('signal_id'),c.get('order_type'),c.get('entry'),
                            c.get('stop'),c.get('tp'),(c.get('v178_context') or {}).get('entry_model'))
                start=p.probe_start;register=p.paired.register_candidates
                def probe_spy(b,c,t):
                    enrollment['probes'].append(ident(c))
                    return start(b,c,t)
                def pair_spy(b,selected,candidates,t):
                    candidates=list(candidates)
                    enrollment['pair_selected'].extend(map(ident,selected))
                    enrollment['pair_candidates'].extend(map(ident,candidates))
                    return register(b,selected,iter(candidates),t)
                with patch.object(p,'probe_start',side_effect=probe_spy),patch.object(p.paired,'register_candidates',side_effect=pair_spy):
                    result=p.update(sc,book,x,copy.deepcopy(inputs),allow_new=True,flow=local_flow)
                return result,book,enrollment
            on,book,on_enroll=run(True)
            off,old,off_enroll=run(False)
            default,default_book,default_enroll=run(None)
            bad,badbook,bad_enroll=run(True,True)
            moderate,moderate_book,moderate_enroll=run(True,False,True)
            moderate_off,moderate_old,moderate_off_enroll=run(False,False,True)
            stale,stale_book,stale_enroll=run(True,False,True,True)
            dup,dup_book,dup_enroll=run(True,False,False,False,True)
        audit=lambda r:r['decision_audit']['market_limit_funnel']['native_market_break_retest']
        self.assertEqual(audit(off)['raw'],0)
        self.assertEqual(default,off)
        self.assertEqual(default_book,old)
        self.assertEqual(default_enroll,off_enroll)
        # Neither rejected nor admitted new model may consume legacy
        # hypothetical quota or be registered as a paired old-policy cohort.
        self.assertTrue(off_enroll['probes'] or off_enroll['pair_candidates'])
        self.assertEqual(on_enroll,off_enroll)
        self.assertEqual(moderate_enroll,moderate_off_enroll)
        for observed in (on_enroll,bad_enroll,moderate_enroll,stale_enroll,dup_enroll):
            for rows in observed.values():
                self.assertFalse(any(row[-1]==early.BREAK_RETEST for row in rows),observed)
        self.assertEqual((audit(on)['raw'],audit(on)['targets']),(1,1))
        self.assertEqual(audit(on)['funded_preview'],{'FUNDED_PREVIEW_PASS':1})
        self.assertEqual(audit(on)['outcomes'],{'V171_NONPREF_MARKET_NEEDS_PROOF':1})
        self.assertEqual(audit(on)['native_selected_receipts'],{})
        self.assertEqual(audit(bad)['outcomes'],{'ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN':1})
        self.assertEqual(p.positions(book),p.positions(old));self.assertEqual(p.positions(badbook),[])
        self.assertEqual(on['admissions'],off['admissions'])

        self.assertEqual(audit(moderate)['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        active=p.positions(moderate_book)
        self.assertEqual(len(active),1)
        a=active[0];z=a['sizing']
        self.assertEqual((a['entry'],a['initial_stop'],a['tp']),(100.1,97.86,105.1))
        self.assertEqual(a['signal_event_key'],signal_event_key('SUI_USDT',1,T))
        self.assertEqual(a['v178_context']['entry_model'],early.BREAK_RETEST)
        self.assertEqual(a['primary_depth_admission']['status'],'PASS')
        self.assertGreaterEqual((a['tp']-a['entry'])/(a['entry']-a['initial_stop']),2.)
        self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
        self.assertLessEqual(z['v168_net_rr_usd'],5.)
        self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
        self.assertLessEqual(z['v168_leverage'],10)
        self.assertEqual(p.risk_slots(moderate_book,now)['free_slots'],1)
        self.assertEqual(audit(stale)['outcomes'],{'ALFA_PRIMARY_DEPTH_STALE_2000':1})
        self.assertEqual(p.positions(stale_book),[])
        self.assertEqual(audit(dup)['dna_market_absence'],{'SAME_EVENT_NATIVE_MARKET_GEOMETRY':1})
        self.assertEqual(audit(dup)['targets'],0)

    def test_clean_registered_break_retest_nonpref_opt_in(self):
        # Exact native trigger and source-bound target, synthetic price fixture.
        import os,copy
        from unittest.mock import patch
        import test_atlas_two_phase as tf
        import mexc_profit_v168 as p
        import mexc_asset_dna_v171 as dna
        import alfa_clean_profile as clean
        import alfa_high_freq_paper as hf
        import alfa_primary_liquidation as liq
        def make(side=1):
         q,m,f,m15,h,now=fixture(side)
         # Coherent model trigger source from existing native fixture; a separately
         # still-confirmed M15 stop and opposing target, no synthetic dollar TP.
         def change(x,o=None,hi=None,lo=None,cl=None):
          if side==-1:
           hi,lo=(200-lo if lo is not None else None),(200-hi if hi is not None else None)
          return replace(x,**{k:v for k,v in (('high',hi),('low',lo)) if v is not None})
         m15[73]=change(m15[73],lo=99.2)
         m15[45]=change(m15[45],hi=102.6)
         fx=tf.Phase2Finalists(methodName='runTest');fx.setUp();fx.now=fx.fx.now=fx.fx.fx.NOW=now
         base=fx.fx.candidate('MARKET',symbol='NEAR_USDT',side=side);spec=sc.instrument_spec('NEAR_USDT')
         q['symbol']='NEAR_USDT';base.update({k:v for k,v in q.items() if k!='contract_spec'})
         base['contract_spec'].update(contractSize=1.,maxLeverage=10)
         fx.fx.fx.liquidation_fixture(base);base.update(bid=q['bid'],ask=q['ask'],quote_ts=now);base['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
         base['liquidation_mark']=liq.capture_mark(dict(symbol=base['symbol'],timestamp=now,bid1=base['bid'],ask1=base['ask'],fairPrice=(base['bid']+base['ask'])/2),now)
         return fx,base,(m,f,m15,h,[]),now,spec
        flag='ALFA_CLEAN_BREAK_RETEST_NONPREF_PAPER_ENABLED'
        for side in (1,-1):
            fx,base,series,now,spec=make(side)
            try:
                with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',flag:'false'}),clean.cycle(True),hf.cycle(True):
                    raw,why=early.break_retest_market(sc,base,{},now,m=series[0],f=series[1],fifteen=series[2],hour=series[3],spec=spec,existing=[])
                    self.assertEqual(why,'READY')
                    pre=p.prepare(sc,base,raw[0],[],[],{},now,*series[:4],spec,clean_primary=True)
                    pre['v178_context']={'entry_model':early.BREAK_RETEST}
                    c,why=dna.market_variant_reason(pre,series,now,clean_primary=True,high_freq=True)
                    c=dna.tag(p.potential_targets(c,series,now,clean_primary=True,high_freq=True)[0])
                    self.assertTrue(hf.registered(c))
                    self.assertEqual(c['primary_target_origin'],'NATIVE_BASE')
                    book=copy.deepcopy(fx.fx.fx.book);book['_v168_asof']=now
                    z=p.size(c,book)
                    self.assertIsNotNone(z)
                    self.assertGreaterEqual(z['v168_net_tp_usd'],10)
                    self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5)
                    self.assertLessEqual(z['v168_net_rr_usd'],5)
                    def admit(x=c,htf=None,local=None,btc=None,alpha=None):
                        return dna.admission(x,z,[],now,htf or {'side':side,'state':'TREND'},local or {'side':side,'er':.8,'move_atr':1.5},btc_macro=btc or {'state':'NEUTRAL'},rel_alpha=alpha or {'available':True,'label':'NEUTRAL'})
                    off=admit();self.assertEqual(off['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')
                    with patch.dict(os.environ,{flag:'true'}):
                        on=admit()
                        self.assertTrue(on['eligible'],on['status'])
                        self.assertFalse(on['v171_preferred'])
                        self.assertEqual(on['v171_rank'],off['v171_rank'])
                        self.assertEqual(on['v171_break_retest_nonpref_receipt']['former_rejection'],off['status'])
                        generic=copy.deepcopy(c);generic.pop('v168_market_break_retest')
                        self.assertEqual(admit(generic)['status'],off['status'])
                        changed=copy.deepcopy(c);changed['primary_target_origin']='ALTERNATIVE_EXT'
                        self.assertEqual(admit(changed)['status'],off['status'])
                        self.assertEqual(admit(local={'side':-side,'er':.8,'move_atr':1.5})['status'],'V1711_LOCAL_OPPOSING')
                        btc={'state':'BEARISH' if side==1 else 'BULLISH'}
                        alpha={'available':True,'label':'LAGGARD' if side==1 else 'LEADER'}
                        self.assertEqual(admit(btc=btc,alpha=alpha)['status'],'V176_BTC_BEARISH_LONG_LAGGARD' if side==1 else 'V176_BTC_BULLISH_SHORT_LEADER')
                        with hf.cycle(False):
                            self.assertEqual(admit()['status'],off['status'])

                        # Actual native Phase2 and persisted position, with the
                        # ordinary protected coexistence/24h scope of the live runner.
                        import atlas_intraday as pilot
                        import mexc_supertrend_v166 as st
                        import mexc_paired_entry_v178 as paired
                        import mexc_signal_gate_v176 as gate
                        import mexc_btc_impulse_v175 as pressure
                        import alfa_alt_trend_pilot as trend
                        from alfa_alt_trend_research import market_frame,trend_verdict
                        for stale in (True,False):
                            b=copy.deepcopy(book)
                            scope=dict(book=b,issued={},coexistence=True,persistent_coexistence=True,
                                       coexistence_admission=True,entry_24h=True,exclusive=False,
                                       nominal_ms=now,two_phase=True,jit_deals_refresh=True,
                                       radar=(base['symbol'],),passive_legacy_trend=True,passive_probation=True)
                            token=pilot._SCOPE.set(scope)
                            try:
                                with patch.dict(os.environ,ALFA_PAPER_CAT_A_GUARDS='true',
                                        ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false'):
                                    pre=p.prepare(sc,base,raw[0],[],[],{},now,*series[:4],spec,clean_primary=True)
                                    htf=st.context(series[2],series[3],now);local=early.local_context(series[1],series[2],series[3],now)
                                    relative={'available':True,'label':'NEUTRAL'}
                                    residual={'asof':now//900000*900000,'z30':.3*side,'z60':.5*side,'z240':.8*side,'turn':.1*side}
                                    btc={'state':'NEUTRAL','side':0,'pressure':{'level':0,'pressure_side':0}}
                                    pre['v178_context']=paired.context(htf,local,relative,residual,side,btc)
                                    pre['v178_context']['entry_model']=early.BREAK_RETEST
                                    pre['v178_origin']=paired.origin(pre)
                                    native=dna.market_variant_reason(pre,series,now,clean_primary=True,high_freq=True)[0]
                                    native=dna.tag(p.potential_targets(native,series,now,clean_primary=True,high_freq=True)[0])
                                    mf=market_frame(series[2],now)
                                    native['v178_context']['alt_trend_v1']=trend_verdict(mf,side,native['v178_context'],now)
                                    native['v1685_features']=p.potential.features(native,series,now)
                                    zz=p.size(native,b);self.assertIsNotNone(zz)
                                    meta=dna.admission(native,zz,[],now,htf,local,btc_macro=btc,
                                            rel_alpha=relative,btc_pressure=btc['pressure'],passive_probation=True)
                                    self.assertTrue(meta['eligible'],meta['status'])
                                    native['v167_expected']=meta;native['sizing']=zz;native['rank_score']=meta['v171_rank']
                                    out,_=gate.filter_pool([native],{},b,now,defer_flow=True);self.assertEqual(out,[native])
                                    out,_=pressure.filter_pool(out,btc,b,now);self.assertEqual(out,[native])
                                    out,_,_=trend.filter_pool(out,{base['symbol']:mf},now,active=True);self.assertEqual(out,[native])
                                    trend.annotate_pass(native,now)
                                    self.assertTrue(pilot.phase_two_authorized(native,now,now+300))
                                    cyc,calls=fx.cycle(native,authority=pilot.phase_two_authorized,
                                            depth=fx.fx.payload(native,ts=now-10000) if stale else None)
                                    selected,b,rejected=fx.fx.invoke(native,cyc,old={},clock=now+310,book=b)
                                    self.assertEqual(len(calls),2)
                                    if stale:
                                        self.assertEqual(selected,[]);self.assertEqual(p.positions(b),[])
                                        continue
                                    self.assertEqual(len(selected),1,rejected)
                                    active,=p.positions(b)
                                    self.assertEqual(active['v167_expected']['v171_break_retest_nonpref_receipt'],meta['v171_break_retest_nonpref_receipt'])
                                    self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                                    witness=copy.deepcopy(active)
                                    with patch.dict(os.environ,{flag:'false','HIGH_FREQ_PAPER':'false'}),hf.cycle(False):
                                        self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
                                        self.assertEqual(active,witness)
                            finally:
                                pilot._SCOPE.reset(token)
            finally:
                fx.doCleanups()

    def test_clean_retest_nonpref_actual_update_ordinary_phase2(self):
        # Whole protected native update wrapper; synthetic public wire only,
        # fresh consistent source metadata and unchanged route/target gates.
        import os,copy
        from unittest.mock import patch
        import test_alfa_atr_raw_detector_fixture as native
        import alfa_high_freq_paper as hf
        import alfa_primary_liquidation as liq
        import mexc_profit_v168 as p
        q,m,f,m15,h,now=fixture(1)
        m15[73]=replace(m15[73],low=99.2)
        m15[45]=replace(m15[45],high=102.6)
        def source():
            return q,(m,f,m15,h,[]),now
        stock_state=native.state_fixture
        def state_fixture():
            state,inputs,flow,book,series,now=stock_state()
            row=state['instruments'][0]
            row['contract_spec'].update(contractSize=1.,maxLeverage=10)
            fields=row['liquidation_metadata']['fields']
            fields.update(contractSize=1.,maxLeverage=10)
            fields['riskLimitCustom'][0]['maxLeverage']=10
            row.update(price=q['ask'],bid=q['bid'],ask=q['ask'],
                       liquidation_mark=liq.capture_mark(dict(symbol=q['symbol'],timestamp=now,
                            bid1=q['bid'],ask1=q['ask'],fairPrice=(q['bid']+q['ask'])/2),now))
            inputs[q['symbol']].update(price=q['ask'])
            state['btc_macro']={'state':'NEUTRAL','side':0,'pressure':{'level':0,'pressure_side':0}}
            row['relative_alpha']={'available':True,'label':'NEUTRAL'}
            return state,inputs,flow,book,series,now
        flag='ALFA_CLEAN_BREAK_RETEST_NONPREF_PAPER_ENABLED'
        def run(enabled):
            with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',
                    'ALFA_CLEAN_BREAK_RETEST_DEDUP_ENABLED':'true',flag:enabled,
                    'ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED':'true'}),hf.cycle(True), \
                    patch.object(native,'source_bars',side_effect=source), \
                    patch.object(native,'state_fixture',side_effect=state_fixture):
                return native.phase2_fixture(enabled=False)
        off,old,old_calls=run('false')
        on,book,calls=run('true')
        audit=lambda r:r['decision_audit']['market_limit_funnel']['native_market_break_retest']
        a,b=audit(off),audit(on)
        self.assertEqual((a['raw'],a['targets'],a['funded_preview']),
                         (b['raw'],b['targets'],b['funded_preview']))
        self.assertEqual(a['outcomes'],{'V171_NONPREF_MARKET_NEEDS_PROOF':1})
        self.assertEqual(b['outcomes'],{'ADMITTED':1})
        self.assertEqual(b['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        self.assertEqual(old_calls,[]);self.assertEqual(len(calls),2)
        self.assertEqual(p.positions(old),[])
        active,=p.positions(book)
        self.assertEqual((active['entry'],active['initial_stop'],active['tp']),(100.25,99.17,102.6))
        self.assertEqual(active['v167_expected']['v171_break_retest_nonpref_receipt']['former_rejection'],
                         'V171_NONPREF_MARKET_NEEDS_PROOF')
        self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
        # A later cycle's transient next-target registry cannot retroactively
        # invalidate an already funded legacy native target record.
        import alfa_hf_next_structural_tp as nt
        import alfa_clean_profile as clean
        old_candidate=active['sizing']['primary_leverage_witness']['candidate']
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',nt.FLAG:'true'}),clean.cycle(True),hf.cycle(True):
            hf._SCOPE.get().add(nt._identity_key(old_candidate))
            self.assertTrue(nt.required(old_candidate))
            self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
        for k in ('v168_probes','v168_probe_history','v168_probe_unfilled'):
            self.assertEqual(book.get(k),old.get(k))

    def test_next_structural_target_actual_update_ordinary_phase2(self):
        # Whole protected native update wrapper; synthetic public wire only,
        # fresh consistent source metadata and unchanged route/target gates.
        import os,copy
        from unittest.mock import patch
        import test_alfa_atr_raw_detector_fixture as native
        import alfa_high_freq_paper as hf
        import alfa_primary_liquidation as liq
        import mexc_profit_v168 as p
        q,m,f,m15,h,now=fixture(1)
        m15[73]=replace(m15[73],low=99.2)
        m15[45]=replace(m15[45],high=102.6)
        m15[55]=replace(m15[55],high=101.0)
        def source():
            return q,(m,f,m15,h,[]),now
        stock_state=native.state_fixture
        def state_fixture():
            state,inputs,flow,book,series,now=stock_state()
            row=state['instruments'][0]
            row['contract_spec'].update(contractSize=1.,maxLeverage=10)
            fields=row['liquidation_metadata']['fields']
            fields.update(contractSize=1.,maxLeverage=10)
            fields['riskLimitCustom'][0]['maxLeverage']=10
            row.update(price=q['ask'],bid=q['bid'],ask=q['ask'],
                       liquidation_mark=liq.capture_mark(dict(symbol=q['symbol'],timestamp=now,
                            bid1=q['bid'],ask1=q['ask'],fairPrice=(q['bid']+q['ask'])/2),now))
            inputs[q['symbol']].update(price=q['ask'])
            state['btc_macro']={'state':'NEUTRAL','side':0,'pressure':{'level':0,'pressure_side':0}}
            row['relative_alpha']={'available':True,'label':'NEUTRAL'}
            return state,inputs,flow,book,series,now
        flag='ALFA_HF_NEXT_STRUCTURAL_TP_ENABLED'
        catflag='ALFA_HF_ALLOW_CAT_A_NEUTRAL'
        from contextlib import nullcontext
        native_cat=p.cat_a.evaluate_entry_cat_a
        def neutral_cat(payload,**kwargs):
            ctx={**(payload.get('context') or {}),'htf_state':'TRANSITION',
                 'alt_trend_v1':{'h1_side':0,'m15_side':0,'confirmation':'BREAK_ONLY'}}
            return native_cat({**payload,'context':ctx},**kwargs)
        def run(enabled,neutral=None):
            with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true',
                    'ALFA_CLEAN_BREAK_RETEST_DEDUP_ENABLED':'true','ALFA_CLEAN_BREAK_RETEST_NONPREF_PAPER_ENABLED':'true',flag:enabled,
                    'ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED':'true',catflag:'true' if neutral=='on' else 'false'}),hf.cycle(True), \
                    patch.object(native,'source_bars',side_effect=source), \
                    patch.object(native,'state_fixture',side_effect=state_fixture), \
                    (patch.object(p.cat_a,'evaluate_entry_cat_a',side_effect=neutral_cat) if neutral is not None else nullcontext()):
                return native.phase2_fixture(enabled=False)
        off,old,old_calls=run('false')
        on,book,calls=run('true')
        audit=lambda r:r['decision_audit']['market_limit_funnel']['native_market_break_retest']
        a,b=audit(off),audit(on)
        self.assertEqual(a['raw'],b['raw'])
        self.assertEqual(a['raw'],1)
        self.assertEqual(a['targets'],0)
        self.assertEqual(b['targets'],1)
        self.assertEqual(b['outcomes'],{'ADMITTED':1})
        self.assertEqual(b['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        self.assertEqual(old_calls,[]);self.assertEqual(len(calls),2)
        self.assertEqual(p.positions(old),[])
        active,=p.positions(book)
        self.assertEqual((active['entry'],active['initial_stop'],active['tp']),(100.25,99.17,102.6))
        self.assertEqual(active['tp_mode'],'NEXT_STRUCTURAL_RR')
        receipt=active['tp_next_structural_receipt']
        self.assertEqual(receipt['chosen']['tp'],102.6)
        self.assertEqual(receipt['skipped'][0]['tp'],101.0)
        self.assertEqual(receipt['chosen']['source']['type'],'SWING')
        self.assertEqual(receipt['chosen']['source']['step'],900000)
        self.assertEqual(active['primary_target_origin'],'NATIVE_BASE')
        self.assertGreaterEqual(active['v168_barrier_count'],1)
        self.assertGreaterEqual(active['sizing']['v168_net_tp_usd'],10.)
        self.assertTrue(p._valid_primary_leverage_record(active,active['sizing']))
        retained=copy.deepcopy(active);retained['tp']+=.5;retained['stop']+=.1
        with patch.dict(os.environ,{flag:'false','HIGH_FREQ_PAPER':'false'}),hf.cycle(False):
            self.assertTrue(p._valid_primary_leverage_record(retained,retained['sizing']))
        bad=copy.deepcopy(active);bad.pop('tp_mode');bad.pop('tp_next_structural_receipt')
        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
        for k in ('v168_probes','v168_probe_history','v168_probe_unfilled'):
            self.assertEqual(book.get(k),old.get(k))
        # Full ordinary Phase2 path with an injected, genuine Category A
        # HTF-neutral/BREAK_ONLY evaluator input, not a bypassed evaluator.
        blocked,blocked_book,blocked_calls=run('true',neutral='off')
        released,released_book,released_calls=run('true',neutral='on')
        self.assertFalse(blocked_calls);self.assertFalse(p.positions(blocked_book))
        self.assertEqual(len(released_calls),2)
        chosen,=p.positions(released_book)
        self.assertEqual((chosen['entry'],chosen['initial_stop'],chosen['tp']),(100.25,99.17,102.6))
        self.assertEqual(chosen['cat_a_status']['passive_guards'],
                         ['CAT_A_HTF_NEUTRAL_BOTH_ZERO','CAT_A_BREAK_ONLY_IN_TRANSITION'])
        self.assertEqual(chosen['cat_a_status']['remaining_guards'],[])
        self.assertTrue(p._valid_primary_leverage_record(chosen,chosen['sizing']))
        self.assertEqual(released['two_phase_scan']['stage2']['selected'],1)

