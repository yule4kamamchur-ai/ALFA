"""Synthetic actual M15 block models using the intact prepattern range.
No live data, wire/order, optimization or profitability claim.
"""
import os,unittest
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch
import alfa_ict_paper as ict
import alfa_ict_risk_targets as risk
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean
import alfa_ict_block_entries as blocks
import mexc_smc_v1686 as smc
import mexc_profit_v168 as engine

import mexc_multi_scanner as sc
STEP=M15=900000
# Causal synthetic M15 prior outer range, whole-bar M5/M1 aggregation.
def fixture_outer(kind,side=1,*,target_high=102.8):
 # Context high/low established before first internal pivot. Two true equal highs
 # remain untouched by later internal reversal break.
 start=1798304400000- (32*STEP)
 start-=start%STEP
 o=[
 (101,101.5,100.5,101.0),(101,101.6,100.5,101.0),(101,101.7,100.5,101.0),
 (101,101.8,100.5,101.0),(101,102.1,100.5,101.4),(101.5,103,100.5,102.0),
 (102,104,100.7,102.6),(102.5,103,100.0,101.4),(101.4,102.0,99.0,100.0),
 (100,101.5,98.5,99.7),(99.7,101.6,98.9,100.7),(100.7,102.0,99.0,101.7),
 (101.7,target_high,99.1,102.0),(102,102.3,99.2,101.9),(101.9,102.5,99.3,102.0),
 (102,target_high,99.4,102.1),(102.1,102.4,99.5,101.0),(101,102.2,99.6,100.8),
 (100.8,101.9,99.9,100.5),(100.5,101.0,100.0,100.1),
 # internal pattern L1/ H1 / L2
 (100.1,100.3,99.8 if kind=='breaker' else 99.5,99.9),
 (99.9,100.4,99.9,100.2),(100.2,100.5,100.0,100.3),
 (100.3,100.55,100.05,100.4),(100.4,100.6,100.1,100.5),
 (100.5,100.55,100.0,100.2),(100.2,100.45,99.8,100.1),
 (99.85,100.3,99.8 if kind=='breaker' else 99.65,100.25),
 (99.8,100.2,99.35 if kind=='breaker' else 99.55,99.75),
 (99.75,100.35,99.65,100.2),(100.2,100.45,99.85,100.4),
 (100.4,100.85,100.35,100.8),
 ]
 # After the internal reversal break (not outer-range boundary), one M5
 # coherent retracement, still above source zone high100.3 and below target.
 m5=[]
 for i,v in enumerate(o):
  t=start+i*STEP
  for j in range(3):m5.append(sc.Bar(t+j*300000,*v,1000.))
 t=start+len(o)*STEP
 m5.append(sc.Bar(t,100.8,100.85,100.35,100.5,1000.))
 m1=[sc.Bar(b.ts+i*60000,b.open,b.high,b.low,b.close,200.) for b in m5 for i in range(5)]
 def aggregate(rows,step):
  groups={}
  for b in rows:groups.setdefault(b.ts//step*step,[]).append(b)
  return [sc.Bar(k,v[0].open,max(b.high for b in v),min(b.low for b in v),v[-1].close,sum(b.volume for b in v)) for k,v in groups.items() if len(v)==step//300000 and v[0].ts==k]
 m15=aggregate(m5,STEP);h=aggregate(m5,3600000);h4=aggregate(m5,14400000);now=t+300000
 if side==-1:
  def flip(seq):return [sc.Bar(b.ts,*[round(x,8) for x in (200-b.open,200-b.low,200-b.high,200-b.close)],b.volume) for b in seq]
  m1,m5,m15,h,h4=map(flip,(m1,m5,m15,h,h4))
 base=dict(symbol='SUI_USDT',tick=.025,bid=100.475 if side==1 else 99.5,ask=100.5 if side==1 else 99.525,quote_valid=True,quote_ts=now)
 return base,(m1,m5,m15,h,h4),now

def env(route):
    return {'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_TARGET10':'false',
            **{flag:('true' if name==route else 'false') for name,flag in ict.ROUTE_FLAGS.items()},
            **{flag:'false' for flag in ict.ENHANCER_FLAGS.values()}}

class TestBlockPrepatternNative(unittest.TestCase):
    def test_actual_detectors_intact_range_true_native_target_and_negatives(self):
        from mexc_potential_v1684 import levels
        from mexc_direction import trigger_age_limit
        for kind,route in (('breaker','ICT_BREAKER_BLOCK'),('mitigation','ICT_MITIGATION_BLOCK')):
            for side in (1,-1):
                with self.subTest(kind=kind,side=side),patch.dict(os.environ,env(route)),clean.cycle(True),hf.cycle(True):
                    base,series,now=fixture_outer(kind,side)
                    raw=blocks.detect(series,side,base,base['tick'],now)
                    self.assertEqual(len(raw),2 if kind=='breaker' else 1)
                    proposed=raw[0];self.assertEqual(proposed['route'],route)
                    exact=risk.prior_block_range(ict.frame_map(series),side,proposed['ict_tags'],proposed['known_ms'],base,now)
                    self.assertIsNotNone(exact)
                    self.assertEqual(exact['frozen_at'],proposed['ict_tags']['first']['center_ms'])
                    self.assertLess(exact['frozen_at'],proposed['known_ms'])
                    self.assertEqual(exact['midpoint'],100.65 if side==1 else 99.35)
                    z=smc.structure_map(series,now,base['tick'],symbol=base['symbol'])
                    picked=ict.nominate(base,series,now,z)
                    self.assertEqual(len(picked),1,picked)
                    c=picked[0];self.assertTrue(ict.registered(c))
                    self.assertEqual(c['setup'],route)
                    self.assertLess(now-c['signal_known_ts'],trigger_age_limit(c['trigger_tf']))
                    expected=(100.3,99.275,102.775) if kind=='breaker' else (100.3,99.575,102.775)
                    if side==-1:expected=tuple(round(200-x,8) for x in expected)
                    self.assertEqual((c['entry'],c['stop'],c['tp']),expected)
                    proof=c[hf.KEY]['target']
                    self.assertEqual(proof['block_range']['version'],ict.BLOCK_RANGE_VERSION)
                    self.assertLessEqual(proof['known'],c['signal_known_ts'])
                    self.assertEqual(proof['range']['frozen_at'],exact['frozen_at'])
                    nearest=levels(c,series,now,z,clean_primary=True,high_freq=True)
                    self.assertEqual(len(nearest),1);self.assertEqual(nearest[0]['tp'],c['tp'])
                    self.assertIsNone(clean.gross_reason(c))
                    # Breaker MID has an intervening >.4% meaningful barrier.
                    if kind=='breaker':
                        self.assertNotEqual(c['entry'],raw[1]['entry'])
                        self.assertIsNone(ict._build(base,series,now,z,raw[1]))
                    # Bounds, gaps, causal source and original quote all fail
                    # closed, not seek another range.
                    m=list(series[0]);b=m[-1]
                    m[-1]=sc.Bar(b.ts,b.open,max(b.high,103.) if side==1 else b.high,
                        b.low if side==1 else min(b.low,97.),b.close,b.volume)
                    self.assertIsNone(risk.prior_block_range(ict.frame_map((m,*series[1:])),side,proposed['ict_tags'],proposed['known_ms'],base,now))
                    self.assertIsNone(risk.prior_block_range(ict.frame_map((series[0][:-1],*series[1:])),side,proposed['ict_tags'],proposed['known_ms'],base,now))
                    # An older boundary can be broken before the newer
                    # opposite pivot is confirmed. Equal adjacent extremes do
                    # not create a new strict pivot; this cannot resurrect
                    # the already broken original range.
                    older=list(series[2]);indices=[i for i,b in enumerate(older) if exact['_block_path']['from_ms']<=b.ts<exact['known']]
                    self.assertGreaterEqual(len(indices),2)
                    touched={older[i].ts for i in indices[:2]}
                    def breach(v):
                        return sc.Bar(v.ts,v.open,v.high if side==1 else 101.6,98.4 if side==1 else v.low,v.close,v.volume) if v.ts//M15*M15 in touched else v
                    older=list(map(breach,older));older1=list(map(breach,series[0]));older5=list(map(breach,series[1]))
                    def grouped(step):
                        groups={}
                        for v in older5:groups.setdefault(v.ts//step*step,[]).append(v)
                        return [sc.Bar(k,v[0].open,max(x.high for x in v),min(x.low for x in v),v[-1].close,sum(x.volume for x in v)) for k,v in groups.items() if len(v)==step//300000 and v[0].ts==k]
                    self.assertIsNone(risk.prior_block_range(ict.frame_map((older1,older5,older,grouped(3600000),grouped(14400000))),side,proposed['ict_tags'],proposed['known_ms'],base,now))
                    fake={**proposed['ict_tags'],'first':{**proposed['ict_tags']['first'],'price':proposed['ict_tags']['first']['price']+.025}}
                    self.assertIsNone(risk.prior_block_range(ict.frame_map(series),side,fake,proposed['known_ms'],base,now))
                    bad=deepcopy(c);bad[hf.KEY]['target']['block_range']['m1_count']+=1
                    self.assertFalse(ict.registered(bad));self.assertFalse(ict.geometry_ok(bad))
                    outside={**c,'bid':proof['range']['high']+.01,'ask':proof['range']['high']+.02}
                    self.assertFalse(ict.registered(outside))
                    self.assertFalse(ict.geometry_ok(outside))

    def test_actual_detector_to_native_funded_phase2_and_rollback(self):
        # Full generated native source path. Only HTTP wire/clock and
        # contract metadata are synthetic; actual detector, structure,
        # target selection, DNA, trend, sizing and final gates run unchanged.
        from copy import deepcopy
        from test_atlas_two_phase import Phase2Finalists
        import mexc_multi_scanner as sc
        import mexc_profit_v168 as engine
        import mexc_asset_dna_v171 as dna
        import mexc_paired_entry_v178 as paired
        import mexc_supertrend_v166 as st
        import mexc_early_v1687 as early
        import mexc_potential_v1684 as potential
        import mexc_signal_gate_v176 as gate
        import mexc_btc_impulse_v175 as pressure
        import alfa_primary_liquidation as liq
        import atlas_intraday as pilot
        import alfa_alt_trend_pilot as trend
        from alfa_alt_trend_research import market_frame,trend_verdict
        import mexc_pending_priority as pending
        for kind,route,target_high in (('breaker','ICT_BREAKER_BLOCK',102.8),('mitigation','ICT_MITIGATION_BLOCK',102.8),('mitigation','ICT_MITIGATION_BLOCK',103.4)):
            for side in (1,-1):
                with self.subTest(route=route,side=side,target_high=target_high):
                    fx=Phase2Finalists(methodName='runTest');fx.setUp()
                    try:
                        q,series,now=fixture_outer(kind,side,target_high=target_high)
                        zones=smc.structure_map(series,now,q['tick'],symbol=q['symbol'])
                        fx.now=fx.fx.now=fx.fx.fx.NOW=now
                        fx.fx.fx.book['_v168_asof']=now
                        book=deepcopy(fx.fx.fx.book)
                        base=fx.fx.candidate('LIMIT',symbol=q['symbol'],side=side)
                        base['contract_spec'].update(contractSize=1.,maxLeverage=10)
                        fx.fx.fx.liquidation_fixture(base)
                        base['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
                        base.update(q,liquidation_mark=liq.capture_mark(dict(symbol=q['symbol'],timestamp=now,
                             bid1=q['bid'],ask1=q['ask'],fairPrice=(q['bid']+q['ask'])/2),now))
                        # Native legacy coexistence and owner-authorized
                        # passive trend/probation policies, not mocked gate.
                        scope={'book':book,'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':now,
                               'two_phase':True,'jit_deals_refresh':True,'radar':(q['symbol'],),
                               'passive_legacy_trend':True,'passive_probation':True}
                        token=pilot._SCOPE.set(scope)
                        try:
                            with patch.dict(os.environ,{**env(route),'ALFA_PAPER_CAT_A_GUARDS':'true',
                                    'ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}),clean.cycle(True),hf.cycle(True):
                                raw,=ict.nominate(base,series,now,zones)
                                self.assertEqual(raw['signal_known_ts'],now-300000)
                                c=engine.prepare(sc,base,raw,[],[],{},now,*series[:4],
                                    sc.instrument_spec(q['symbol']),clean_primary=True)
                                self.assertIsNotNone(c)
                                if target_high>102.8:
                                    self.assertGreater(raw['rr'],4.)
                                    self.assertEqual(raw['target_kind'],'V168_CONFIRMED_SWING')
                                    self.assertFalse(any(x['tp']==c['tp'] and x.get('target_kind')==c['target_kind'] for x in engine.potential_targets(c,series,now,zones)))
                                rows=engine.potential_targets(c,series,now,zones,clean_primary=True,high_freq=True)
                                self.assertEqual(len(rows),1)
                                c=dna.tag(rows[0])
                                self.assertEqual(c['primary_target_origin'],'NATIVE_DETECTOR')
                                self.assertTrue(ict.registered(c))
                                self.assertEqual((c['entry'],c['stop'],c['tp']),(raw['entry'],raw['stop'],raw['tp']))
                                htf=st.context(series[2],series[3],now);local=early.local_context(series[1],series[2],series[3],now)
                                c['v178_origin']=paired.origin(c)
                                # Explicit synthetic neutral BTC / aligned
                                # residual input, same existing native gate.
                                relative={'available':True,'label':'LEADER' if side==1 else 'LAGGARD'}
                                residual={'asof':now//M15*M15,'z30':.3*side,'z60':.5*side,'z240':.8*side,'turn':.1*side}
                                btc={'state':'NEUTRAL','side':0,'pressure':{'level':0,'pressure_side':0}}
                                c['v178_context']=paired.context(htf,local,relative,residual,side,btc)
                                f=market_frame(series[2],now)
                                self.assertEqual(f['status'],'OBSERVED')
                                c['v178_context']['alt_trend_v1']=trend_verdict(f,side,c['v178_context'],now)
                                c['v1685_features']=potential.features(c,series,now)
                                cap=engine.budget(book)
                                ref=engine._size_at_leverage(c,{'_v168_asof':now,'_v167_slots':[]},cap,research=True,clean_reference=True)
                                self.assertIsNotNone(ref,c.get('alpha_execution_reason'))
                                meta=dna.admission(c,ref,[],now,htf,local,btc_macro=btc,rel_alpha=relative,
                                                   btc_pressure=btc['pressure'],passive_probation=True)
                                self.assertTrue(meta['eligible'],meta)
                                c['v167_expected']=meta
                                actual=engine.size(c,book,cap)
                                self.assertIsNotNone(actual,c.get('alpha_execution_reason'))
                                c['sizing']=actual;c['rank_score']=meta['v171_rank']
                                fresh,report=gate.filter_pool([c],{},book,now,defer_flow=True)
                                self.assertEqual(fresh,[c],report)
                                fresh,report=pressure.filter_pool(fresh,btc,book,now)
                                self.assertEqual(fresh,[c],report)
                                fresh,why,report=trend.filter_pool(fresh,{q['symbol']:f},now,active=True)
                                self.assertEqual(fresh,[c],(why,report,c['v178_context']))
                                trend.annotate_pass(c,now)
                                self.assertTrue(pilot.phase_two_authorized(c,now,now+300))
                                # Actual synthetic book levels respect the .025 fixture tick.
                                dt=Decimal(str(q['tick']))
                                depth={'success':True,'data':{'timestamp':now+50,
                                    'bids':[[float(Decimal(str(q['bid']))-i*dt),10,5] for i in range(10)],
                                    'asks':[[float(Decimal(str(q['ask']))+i*dt),10,5] for i in range(10)]}}
                                cycle,calls=fx.cycle(c,authority=pilot.phase_two_authorized,depth=depth,
                                    tape={'success':True,'data':[dict(t=now+50,T=1 if side==1 else 2,M=2,
                                               p=q['ask'] if side==1 else q['bid'],v=1.)]})
                                selected,book,reasons=fx.fx.invoke(c,cycle,old={},clock=now+310,book=book)
                                self.assertEqual(len(selected),1,(reasons,cycle.report()))
                                self.assertEqual(len(calls),2)
                                self.assertIn('/deals/',calls[0]);self.assertIn('/depth/',calls[1])
                                a,=engine.positions(book)
                                self.assertEqual(a['route_name'],route);self.assertEqual(a['entry_profile'],ict.VERSION)
                                self.assertEqual(a['ict_tags'],c['ict_tags'])
                                self.assertEqual(a['expires_ts']-a['placed_ts'],hf.TTL_MS)
                                self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],8.25)
                                self.assertLessEqual(a['sizing']['v168_leverage'],10)
                                self.assertLessEqual(a['sizing']['v168_net_rr_usd'],5.)
                                self.assertEqual(a[hf.KEY]['target']['block_range'],raw[hf.KEY]['target']['block_range'])
                                self.assertTrue(engine._valid_primary_leverage_record(a,a['sizing']))
                            self.assertTrue(engine._valid_primary_leverage_record(a,a['sizing']))
                            self.assertFalse(ict.registered(c));self.assertTrue(hf.retained_limit(a))
                            forged=deepcopy(a);forged[hf.KEY]['target']['block_range']['through_ms']+=60000
                            self.assertFalse(engine._valid_primary_leverage_record(forged,forged['sizing']))
                            record=pending.cancel_record(a,now+120000,'LIMIT_EXPIRED')
                            self.assertEqual(record['route_name'],route);self.assertEqual(record['ict_tags'],a['ict_tags'])
                        finally:pilot._SCOPE.reset(token)
                    finally:fx.doCleanups()


if __name__=='__main__':unittest.main()
