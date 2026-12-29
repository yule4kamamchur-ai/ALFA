"""Generated regression for exact ICT source -> existing native PAPER gates."""
import os,unittest
from copy import deepcopy
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copytree
from decimal import Decimal

import alfa_ict_paper as ict
import alfa_clean_profile as clean
import alfa_high_freq_paper as hf
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_asset_dna_v171 as dna
import atlas_intraday as pilot
import alfa_alt_trend_pilot as trend
import alfa_primary_liquidation as liq
from alfa_alt_trend_research import trend_verdict,STEP
from test_alfa_alt_trend_pilot import candidate as trend_candidate,frame
from test_atlas_coexist_jit_deals import NOW
from test_atlas_two_phase import Phase2Finalists
import test_alfa_high_freq_runtime as runtime_fx
from test_alfa_runtime import fixture
import test_alfa_runtime as stock
import atlas_roster

FLAGS=dict(HIGH_FREQ_PAPER='true',ALFA_CLEAN_ECONOMICS_V2='true',
    ALFA_PAPER_CAT_A_GUARDS='true',ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false')

def rows(side,step,n,now):
    end=now//step*step
    def bar(i,o=100.1,h=100.3,l=99.8,c=100.1):
        if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
        return sc.Bar(end-(n-i)*step,*[round(x,8) for x in (o,h,l,c)],1000.)
    r=[bar(i) for i in range(n)]
    if step==900000:
        r[12]=bar(12,h=104.0);r[17]=bar(17,l=98.);r[19]=bar(19,o=102.5,h=102.5,l=100.,c=102.3);r[21]=bar(21,l=99.3)
    if step==300000:
        r[30]=bar(30,h=102.5);r[40]=bar(40,o=102.5,h=102.5,l=100.,c=102.3)
    return r

def candidate(fx,route,side,*,target=2.5):
    base=fx.fx.candidate('LIMIT',side=side)
    base['contract_spec'].update(contractSize=1.,maxLeverage=10)
    bid,ask=base['bid'],base['ask'];fx.fx.fx.liquidation_fixture(base)
    base['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
    base.update(bid=bid,ask=ask,quote_ts=NOW,liquidation_mark=liq.capture_mark(dict(symbol=base['symbol'],timestamp=NOW-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),NOW-100))
    five,m15=rows(side,300000,72,NOW),rows(side,900000,24,NOW)
    if target!=2.5:
        from dataclasses import replace
        def body(b,o,h,l,c):
            if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
            return replace(b,open=o,high=h,low=l,close=c)
        m15[19]=body(m15[19],100+target,100+target,100.,100+target-.2)
        five[30]=body(five[30],100.1,100+target,99.8,100.1)
        five[40]=body(five[40],100+target,100+target,100.,100+target-.2)
    series=([],five,m15,[],[])
    anchor=100.-side*.7
    center=m15[21].ts;known=m15[-1].ts+900000
    tags={'second':dict(center_ms=center,price=anchor,known_ms=center+2700000)}
    if route in ('ICT_REJECTION_BLOCK','ICT_FALSE_FLAG'):
        tags=dict(setup_tf='M15',target_level=100.+side*target,target_known_ms=m15[19].ts+900000,
                  target_type='PRIOR_CANDLE_BODY_LIQUIDITY',target_pad_ticks=1)
    prop=dict(route=route,side=side,order_type='LIMIT',entry=100.,invalidation=anchor,
        anchor_price=anchor,anchor_tf='M15',anchor_known_ms=center+(2700000 if route=='ICT_BREAKER_BLOCK' else 900000),
        known_ms=known,ict_tags=tags)
    return base,series,prop

# Real coherent provider-free M1→M5→M15 model fixture.
from dataclasses import replace
import mexc_multi_scanner as sc
from test_alfa_ict_block_entries import bars, STEP
def block_fixture(kind,side=1):
 xs=bars(kind)
 vals={
  8:(100.4,101.2,99.5 if kind=='breaker' else 99.0,99.8),
  13:(103.5,103.7,102.0,102.2),
  14:(102.1,102.5,100.7,100.8),
  15:(100.0,100.4,99.8,100.3),
  16:(100.1,101.0,99.0 if kind=='breaker' else 99.1,99.6),
  17:(100.1,102,99.55,101.7),
  18:(101.7,103.5,100.1,103.2),
  19:(103.2,104.6,102.9,104.2),
 }
 xs=[replace(x,**dict(zip(('open','high','low','close'),vals[i]))) if i in vals else x for i,x in enumerate(xs)]
 m5=[]
 for b in xs:
  for i in range(3):m5.append(sc.Bar(b.ts+i*300000,b.open,b.high,b.low,b.close,1000.))
 t=xs[-1].ts+STEP
 post=[
 (104.2,104.2,102.8,103.0),(103.0,103.3,102.7,103.0),(103.0,103.4,102.9,103.1),
 (103.1,103.8,103.0,103.2),(103.2,103.3,102.4,102.7),(102.7,103.4,102.6,103.1),
 (103.1,103.8,103.0,103.2),(102.95,103.4,101.9,102.0),(101.95,103.05,100.6,101.0)]
 for i,v in enumerate(post):m5.append(sc.Bar(t+i*300000,*v,1000.))
 m1=[sc.Bar(b.ts+i*60000,b.open,b.high,b.low,b.close,200.) for b in m5 for i in range(5)]
 def aggregate(rows,step):
  groups={}
  for b in rows:groups.setdefault(b.ts//step*step,[]).append(b)
  return [sc.Bar(k,v[0].open,max(b.high for b in v),min(b.low for b in v),v[-1].close,sum(b.volume for b in v)) for k,v in groups.items() if len(v)==step//300000 and v[0].ts==k]
 m15=aggregate(m5,STEP);h=aggregate(m5,3600000);h4=aggregate(m5,14400000);now=t+len(post)*300000
 if side==-1:
  def flip(seq):return [sc.Bar(b.ts,*[round(x,8) for x in (200-b.open,200-b.low,200-b.high,200-b.close)],b.volume) for b in seq]
  m1,m5,m15,h,h4=map(flip,(m1,m5,m15,h,h4))
 base=dict(symbol='SUI_USDT',tick=.025,bid=100.975 if side==1 else 99.0,ask=101.0 if side==1 else 99.025,quote_valid=True,quote_ts=now)
 return base,(m1,m5,m15,h,h4),now


from dataclasses import replace
import mexc_multi_scanner as sc
from test_alfa_ict_block_entries import bars, STEP
# Independent coherent synthetic bars, actual native FVG source and
# 5-minute retracement. This MUST fail the final native target identity
# because the original proximal TP is crossed in closed M1 after known.
def fixture_fvg(kind,side=1):
 xs=bars(kind)
 vals={
  8:(100.4,101.2,99.5 if kind=='breaker' else 99.0,99.8),
  13:(103.5,103.7,102.0,102.2),
  14:(102.1,102.5,100.7,100.8),
  15:(100.0,100.4,99.8,100.3),
  16:(100.1,101.0,99.0 if kind=='breaker' else 99.1,99.6),
  17:(100.1,102,99.55,101.7),
  18:(101.7,103.5,100.1,103.2),
  19:(103.2,104.6,102.9,104.2),
 }
 # ensure older zone remains live: actual opposing M15 FVG full wicks
 xs=[replace(x,**dict(zip(('open','high','low','close'),vals[i]))) if i in vals else x for i,x in enumerate(xs)]
 # one actual M15 gap after fifteen flat warmup bars near107. FVG lower edge103.5, distal105.
 warm=[]
 for i in range(16):
  warm.append(sc.Bar(xs[0].ts-(19-i)*STEP,107,107.5,106.5,107,1000.))
 warm += [sc.Bar(xs[0].ts-3*STEP,106,106.5,105,105.8,1000.),
          sc.Bar(xs[0].ts-2*STEP,105.8,106,103.4,103.6,1000.),
          sc.Bar(xs[0].ts-STEP,103.4,103.5,102.7,103.1,1000.)]
 # previous old fixture initial high104 and descending, FVG distal105 unaffected.
 m5=[]
 for b in warm+xs:
  for i in range(3):m5.append(sc.Bar(b.ts+i*300000,b.open,b.high,b.low,b.close,1000.))
 t=xs[-1].ts+STEP
 post=[(104.2,104.2,100.6,101.0)] # equal after-break one complete 5m, price returned but no zone touch
 for i,v in enumerate(post):m5.append(sc.Bar(t+i*300000,*v,1000.))
 m1=[sc.Bar(b.ts+i*60000,b.open,b.high,b.low,b.close,200.) for b in m5 for i in range(5)]
 def aggregate(rows,step):
  groups={}
  for b in rows:groups.setdefault(b.ts//step*step,[]).append(b)
  return [sc.Bar(k,v[0].open,max(b.high for b in v),min(b.low for b in v),v[-1].close,sum(b.volume for b in v)) for k,v in groups.items() if len(v)==step//300000 and v[0].ts==k]
 m15=aggregate(m5,STEP);h=aggregate(m5,3600000);h4=aggregate(m5,14400000);now=t+len(post)*300000
 if side==-1:
  def flip(seq):return [sc.Bar(b.ts,*[round(x,8) for x in (200-b.open,200-b.low,200-b.high,200-b.close)],b.volume) for b in seq]
  m1,m5,m15,h,h4=map(flip,(m1,m5,m15,h,h4))
 base=dict(symbol='SUI_USDT',tick=.025,bid=100.975 if side==1 else 99.0,ask=101.0 if side==1 else 99.025,quote_valid=True,quote_ts=now)
 return base,(m1,m5,m15,h,h4),now


class NativeICT(unittest.TestCase):
    def setUp(self):
        self.fx=Phase2Finalists(methodName='runTest');self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.fx.now=self.fx.fx.now=self.fx.fx.fx.NOW=NOW
        self.fx.fx.fx.book['_v168_asof']=NOW

    def test_exact_model_target_funding_phase2_and_rollback(self):
        # The two reversal fixtures retain exact previous behavior. The
        # block fixtures now require actual prepattern range provenance and
        # are fully exercised with real detector paths in the separate test.
        for route,target in ((r,t) for r in ict.ROUTES[2:] for t in (2.5,3.5)):
            for side in (1,-1):
                with self.subTest(route=route,side=side,target=target):
                    b=deepcopy(self.fx.fx.fx.book);base,series,proposal=candidate(self.fx,route,side,target=target)
                    scope={'book':b,'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':NOW,'two_phase':True,'jit_deals_refresh':True}
                    tok=pilot._SCOPE.set(scope)
                    try:
                        with patch.dict(os.environ,{**FLAGS,ict.ROUTE_FLAGS[route]:'true'}),clean.cycle(True),hf.cycle(True):
                            raw=ict._build(base,series,NOW,[],proposal)
                            self.assertIsNotNone(raw,(route,side))
                            self.assertTrue(ict.registered(raw));self.assertEqual(raw[hf.KEY]['route'],route)
                            self.assertEqual(raw['tp'],float(Decimal('100')+side*(Decimal(str(target))-Decimal('.01'))))
                            self.assertEqual(raw['order_type'],'LIMIT')
                            self.assertEqual(raw[hf.KEY]['target']['unoffset_level'],100+side*target)
                            self.assertTrue(.006<=raw['risk']/raw['entry']<=.03)
                            self.assertIsNone(p.prepare(sc,base,raw,[],[],{},NOW,*series[:4],sc.instrument_spec(base['symbol'])))
                            pre=p.prepare(sc,base,raw,[],[],{},NOW,*series[:4],sc.instrument_spec(base['symbol']),clean_primary=True)
                            self.assertIsNotNone(pre)
                            self.assertTrue(ict.registered(pre))
                            if target>2.5:
                                self.assertGreater(raw['rr'],4.)
                                # Legacy/Shadow target search does not acquire the new permission.
                                self.assertFalse(any(x['tp']==pre['tp'] and x.get('target_kind')==pre['target_kind'] for x in p.potential_targets(pre,series,NOW)))
                            tg=p.potential_targets(pre,series,NOW,clean_primary=True,high_freq=True)
                            self.assertEqual(len(tg),1,tg);self.assertEqual(tg[0]['primary_target_origin'],'NATIVE_DETECTOR')
                            c=dna.tag(tg[0])
                            f=frame(side,side);f['asof']=NOW//STEP*STEP
                            ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context'];ctx['residual']['asof']=f['asof']
                            ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW);c['v178_context']=ctx
                            trend.annotate_pass(c,NOW)
                            if target>2.5:
                                ref=p._size_at_leverage(c,{'_v168_asof':NOW,'_v167_slots':[]},p.budget(b),research=True,clean_reference=True)
                                self.assertIsNotNone(ref,c.get('alpha_execution_reason'))
                                legacy=dict(c);self.assertIsNone(p._size_at_leverage(legacy,{'_v168_asof':NOW,'_v167_slots':[]},p.budget(b),research=True))
                                self.assertEqual(legacy.get('alpha_execution_reason'),'V168_TARGET_R_RANGE')
                            self.assertIsNone(clean.gross_reason(c));self.assertTrue(pilot.phase_two_authorized(c,NOW,NOW+300))
                            bad=deepcopy(c);bad[hf.KEY]['target']['unoffset_level']+=side*.01
                            self.assertFalse(ict.registered(bad));self.assertIsNotNone(clean.final_reason(bad))
                            cyc,calls=self.fx.cycle(c,authority=pilot.phase_two_authorized)
                            sel,b,rej=self.fx.fx.invoke(c,cyc,old={},clock=NOW+310,book=b)
                            self.assertEqual(len(sel),1,(route,side,rej,cyc.report()))
                            self.assertEqual(len(calls),2)
                            a,=p.positions(b)
                            self.assertEqual(a['entry_profile'],ict.VERSION)
                            self.assertEqual(a['route_name'],route);self.assertEqual(a['ict_tags'],c['ict_tags'])
                            self.assertEqual(a['expires_ts']-a['placed_ts'],hf.TTL_MS)
                            self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                            self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                            self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],8.25)
                            self.assertLessEqual(a['sizing']['v168_net_rr_usd'],5.)
                        self.assertFalse(ict.registered(c))
                        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                        self.assertTrue(hf.retained_limit(a))
                        import mexc_pending_priority as cancel
                        record=cancel.cancel_record(a,NOW+120000,'LIMIT_EXPIRED')
                        self.assertEqual(record['route_name'],route);self.assertEqual(record['ict_tags'],a['ict_tags'])
                    finally:pilot._SCOPE.reset(tok)

    def test_high_rr_native_geometry_does_not_bypass_net_rr_ceiling(self):
        from dataclasses import replace
        route=ict.ROUTES[2]
        for side in (1,-1):
            with self.subTest(side=side),patch.dict(os.environ,{**FLAGS,ict.ROUTE_FLAGS[route]:'true'}),clean.cycle(True),hf.cycle(True):
                base,series,prop=candidate(self.fx,route,side,target=5.8)
                b=series[2][12]
                series[2][12]=replace(b,high=106.5 if side==1 else b.high,low=93.5 if side==-1 else b.low)
                raw=ict._build(base,series,NOW,[],prop)
                self.assertIsNotNone(raw)
                self.assertGreater(raw['rr'],6.)
                pre=p.prepare(sc,base,raw,[],[],{},NOW,*series[:4],sc.instrument_spec(base['symbol']),clean_primary=True)
                rows=p.potential_targets(pre,series,NOW,clean_primary=True,high_freq=True)
                self.assertEqual(len(rows),1)
                self.assertEqual(rows[0]['primary_target_origin'],'NATIVE_DETECTOR')
                c=dna.tag(rows[0]);book=deepcopy(self.fx.fx.fx.book)
                self.assertTrue(ict.registered(c))
                self.assertIsNone(p.size(c,book,p.budget(book),primary_final=True))
                self.assertEqual(c.get('alpha_execution_reason'),'ALFA_PRIMARY_NET_RR_GT_5_00')

    def test_generic_hf_marker_does_not_authorize_the_ict_high_rr_exception(self):
        from test_alfa_clean_structural import candidate as generic
        from test_dna_limit_reachability import bar
        now=1800000000000
        for kind in ('CONFIRMED_LIQUIDITY','V168_CONFIRMED_SWING'):
            for side in (1,-1):
                with self.subTest(kind=kind,side=side),patch.dict(os.environ,FLAGS),clean.cycle(True),hf.cycle(True):
                    raw=generic(side,kind)
                    raw.update(status='READY',rejection_codes=[],entry=100.,stop=100.-side*.5,
                        structural_stop=100.-side*.5,ask=100. if side==1 else 100.01,
                        bid=99.99 if side==1 else 100.,signal_id='hf-generic',
                        signal_event_key='hf-generic-event',tp=100.+side*3.5,risk=.5)
                    five=[bar(now-(20-i)*300000,100.,100.1,99.9,100.) for i in range(20)]
                    m15=[bar(now-(20-i)*900000,100.,100.7 if side==-1 and i==10 else 100.1,
                        99.3 if side==1 and i==10 else 99.9,100.) for i in range(20)]
                    series=([],five,m15,[],[])
                    c,why=dna.market_variant_reason(raw,series,now,clean_primary=True,high_freq=True)
                    self.assertEqual(why,'OK')
                    self.assertGreater(side*(c['tp']-c['entry'])/c['risk'],4.)
                    self.assertTrue(hf.registered(c))
                    self.assertFalse(ict.registered(c))
                    self.assertEqual(p.potential_targets(c,series,now,clean_primary=True,high_freq=True),[])

    def test_real_block_detector_native_nomination_but_age_rejected(self):
        # Actual pure detector + source map + host, not a hand-authored
        # proposal. The newly confirmed target appears 45m after the break;
        # it MUST NOT receive a fresh timestamp or bypass 10m native age.
        import mexc_smc_v1686 as smc
        from mexc_direction import trigger_age_limit
        for route,kind in ((ict.ROUTES[0],'breaker'),(ict.ROUTES[1],'mitigation')):
            for side in (1,-1):
                with self.subTest(route=route,side=side),patch.dict(os.environ,{**FLAGS,**dict.fromkeys(ict.ROUTE_FLAGS.values(),'false'),ict.ROUTE_FLAGS[route]:'true'}),clean.cycle(True),hf.cycle(True):
                    base,series,now=block_fixture(kind,side)
                    zone=smc.structure_map(series,now,base['tick'],symbol=base['symbol'])
                    from alfa_ict_block_entries import detect
                    self.assertTrue(any(q['route']==route for q in detect(series,side,base,base['tick'],now)))
                    raw=ict.nominate(base,series,now,zone)
                    # New prepattern source policy may reject before prepare;
                    # if any source survives, original native age still blocks.
                    self.assertTrue(all(ict.registered(c) and c['v167_route']==route for c in raw))
                    for c in raw:
                        self.assertGreaterEqual(now-c['signal_known_ts'],trigger_age_limit(c['trigger_tf']))
                        self.assertIsNone(p.prepare(sc,base,c,[],[],{},now,*series[:4],sc.instrument_spec(base['symbol']),clean_primary=True))

    def test_real_block_preconfirmed_fvg_crossed_after_trigger_cannot_donate_target(self):
        import mexc_smc_v1686 as smc
        from mexc_direction import trigger_age_limit
        from mexc_potential_v1684 import levels
        for route,kind in ((ict.ROUTES[0],'breaker'),(ict.ROUTES[1],'mitigation')):
            for side in (1,-1):
                with self.subTest(route=route,side=side),patch.dict(os.environ,{**FLAGS,**dict.fromkeys(ict.ROUTE_FLAGS.values(),'false'),ict.ROUTE_FLAGS[route]:'true'}),clean.cycle(True),hf.cycle(True):
                    base,series,now=fixture_fvg(kind,side)
                    z=smc.structure_map(series,now,base['tick'],symbol=base['symbol'])
                    from alfa_ict_block_entries import detect
                    self.assertTrue(any(q['route']==route for q in detect(series,side,base,base['tick'],now)))
                    raw=ict.nominate(base,series,now,z)
                    # No valid prepattern range or, if nominated, no donated
                    # native target. The original post-trigger cross remains.
                    for c in raw:
                        self.assertLess(now-c['signal_known_ts'],trigger_age_limit(c['trigger_tf']))
                        self.assertEqual(c['tp'],103.475 if side==1 else 96.525)
                        self.assertEqual(c[hf.KEY]['target']['source']['kind'],'FVG')
                        rows=levels(c,series,now,z,clean_primary=True,high_freq=True)
                        self.assertTrue(rows)
                        self.assertNotEqual(rows[0]['tp'],c['tp'])
                        self.assertFalse(ict.registered(rows[0]))
                        native=p.potential_targets(c,series,now,z,clean_primary=True,high_freq=True)
                        self.assertFalse(any(ict.registered(x) and x.get('primary_target_origin')=='NATIVE_DETECTOR' for x in native))

    def test_flags_independent_nearer_barrier_and_unregistered(self):
        base,series,prop=candidate(self.fx,ict.ROUTES[2],1)
        env={**FLAGS,**dict.fromkeys(ict.ROUTE_FLAGS.values(),'false'),ict.ROUTE_FLAGS[ict.ROUTES[2]]:'true'}
        with patch.dict(os.environ,env,clear=True),clean.cycle(True),hf.cycle(True):
            self.assertTrue(ict.enabled(ict.ROUTES[2]))
            self.assertFalse(any(ict.enabled(r) for r in ict.ROUTES if r!=ict.ROUTES[2]))
            self.assertIsNone(ict._build(base,series,NOW,[],{**prop,'route':ict.ROUTES[3]}))
            self.assertIsNotNone(ict._build(base,series,NOW,[],prop))
            self.assertIsNone(ict._build({**base,'quote_ts':NOW-1},series,NOW,[],prop))
            closer=dict(side=-1,low=101.,high=101.2,step=900000,known=NOW-900000,kind='ORDER_BLOCK',touches=0)
            self.assertIsNone(ict._build(base,series,NOW,[closer],prop))
            wrong={**prop,'anchor_price':99.4,'invalidation':99.4}
            self.assertIsNone(ict._build(base,series,NOW,[],wrong))
            with patch.dict(os.environ,{ict.ROUTE_FLAGS[ict.ROUTES[2]]:'false'}):
                self.assertIsNone(ict._build(base,series,NOW,[],prop))
        with patch.dict(os.environ,env,clear=True),clean.cycle(True):
            self.assertIsNone(ict._build(base,series,NOW,[],prop))

    def test_rank_unknown_off_and_bound(self):
        tags={'smt':{'status':'OBSERVED','rank_delta':.9},'liquidity_void':{'status':'OBSERVED','rank_delta':-.9}}
        c={'ict_tags':tags}
        with clean.cycle(True),patch.dict(os.environ,{**FLAGS,'ALFA_ICT_SMT_ENABLED':'true','ALFA_ICT_LIQUIDITY_VOID_ENABLED':'false'}),hf.cycle(True):
            self.assertEqual(ict.bonus(c),.025)
            self.assertEqual(ict.bonus({'ict_tags':{'smt':{'status':'UNKNOWN','rank_delta':1.}}}),0.)
            for broken in ('bad',[],{'smt':'bad'},{'smt':{'status':'OBSERVED','rank_delta':float('nan')}}):
                self.assertEqual(ict.bonus({'ict_tags':broken}),0.)
            x={'ict_tags':'malformed','side':1,'tick':.01}
            ict.annotate(x,([],[],[],[],[]),NOW)
            self.assertEqual(x['ict_tags']['smt']['status'],'UNKNOWN')
            with patch.dict(os.environ,{'ALFA_ICT_SMT_ENABLED':'false'}):self.assertEqual(ict.bonus(c),0.)
        self.assertEqual(ict.bonus(c),0.)

class NativeICTRuntime(unittest.TestCase):
    def test_ordinary_run_one_uses_independent_switches_and_no_new_request_when_no_signal(self):
        # Real generated protected runtime/transport entrypoint, not a fake
        # epoch. Empty model output in this fixture is intentional.
        fx=runtime_fx.HighFreqRuntime(methodName='runTest');self.addCleanup(fx.doCleanups)
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True),patch.object(stock,'SYMBOLS',stock.SYMBOLS+tuple(atlas_roster.NAMES)):
            root,env,now=fx.cutover(Path(tmp)/'base')
            results=[]
            for idx,on in enumerate((False,True)):
                dest=Path(tmp)/str(idx)/'alfa-private'/'.alfa-state'
                copytree(root,dest,symlinks=True)
                arm={**env,**dict.fromkeys(ict.ROUTE_FLAGS.values(),'true' if on else 'false')}
                seen=[]
                def probe(*args,**kwargs):
                    seen.append((hf.active(),tuple(r for r in ict.ROUTES if ict.enabled(r))))
                    return []
                with patch('alfa_ict_block_entries.detect',side_effect=probe),patch('alfa_ict_reversal_routes.detect',side_effect=probe):
                    st,_,calls=fx.combined(dest,arm,now,'true')
                if on:
                    self.assertTrue(seen)
                    self.assertTrue(all(x==(True,ict.ROUTES) for x in seen))
                else:self.assertEqual(seen,[])
                results.append((st,calls))
            self.assertEqual(results[0][1],results[1][1])
            for key in ('balance_usdt','equity_usdt','admissions','trades','open_count','evaluation_epoch'):
                self.assertEqual(results[0][0]['main_summary'][key],results[1][0]['main_summary'][key])

if __name__=='__main__':unittest.main()
