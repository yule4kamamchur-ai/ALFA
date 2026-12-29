"""Synthetic end-to-end M15 detector/causal native target registration fixtures.

All OHLC inputs are invented test candles, not exchange data or performance
observations. M1 and M5 aggregates exactly reproduce the parent candle.
"""
import os
import unittest
from unittest.mock import patch

from test_alfa_ict_reversal_routes import Bar, rejections, flags, mirror, START
from alfa_ict_reversal_routes import REJECTION, FALSE_FLAG, detect
import alfa_ict_paper as ict
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean
import mexc_smc_v1686 as smc

M15=900_000
PRE=[(98.9,99.2,98.6,99.0),(98.9,99.1,98.4,98.8),
     (98.8,99.2,98.1,98.9),(99.0,99.4,98.7,99.3),
     (99.3,99.6,99.0,99.5),(99.5,99.8,99.2,99.7),
     (99.7,100.1,99.4,100.0),(100.0,100.4,99.7,100.3),
     (100.4,100.8,100.2,100.7),(100.7,101.1,100.4,101.0)]


def split(rows,frags):
    # Repeated visits to the parent wick within each complete synthetic
    # subbar preserve exact price extrema, first open and terminal close.
    step=M15//frags
    return [Bar(b.ts+i*step,b.open if i==0 else b.close,b.high,b.low,b.close,b.volume/frags)
            for b in rows for i in range(frags)]


def aggregate(rows,step,source_step=M15):
    groups={}
    for b in rows:
        groups.setdefault(b.ts//step*step,[]).append(b)
    return [Bar(t,bs[0].open,max(x.high for x in bs),min(x.low for x in bs),bs[-1].close,sum(x.volume for x in bs))
            for t,bs in groups.items() if len(bs)==step//source_step and bs[0].ts==t]


def bridge_fixture(route,side,*,nearer_false_flag_barrier=False,end_ms=None,native_history=False):
    pattern=[(b.open,b.high,b.low,b.close) for b in (rejections() if route==REJECTION else flags())]
    if route==FALSE_FLAG and not nearer_false_flag_barrier:
        # Exact same-price native opposing accumulation and body edge.
        # The ordinary 101.7 lower wick creates a nearer live accumulation
        # and MUST reject the 101.8 body target (negative fixture below).
        pattern[1]=(102.3,102.4,101.8,101.8)
    # Older overlapping monotone synthetic history supplies actual native
    # trend coverage; no new causal target or tuned prices.
    warm=[tuple(round(v+i*.05,8) for v in (98.2,98.45,98.,98.22)) for i in range(12)] if native_history else []
    data=warm+PRE+pattern
    start=end_ms-len(data)*M15 if end_ms is not None else START
    r=[Bar(start+i*M15,*v) for i,v in enumerate(data)]
    now=r[-1].ts+M15
    q=99.9 if route==REJECTION else 100.76
    if side==-1:r=mirror(r)
    base={'symbol':'SOL_USDT','tick':.01,'quote_valid':True,'quote_ts':now,
          'analysis_fresh':True,'trend_tick_valid':True,
          'bid':q-.01 if side==1 else round(200-q,2),'ask':q if side==1 else round(200-q+.01,2)}
    series=(split(r,15),split(r,3),r,aggregate(r,3600000),aggregate(r,14400000))
    zones=smc.structure_map(series,now,.01,symbol='SOL_USDT')
    return base,series,now,zones


def env(route):
    return {'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_TARGET10':'false',
            **{flag:('true' if name==route else 'false') for name,flag in ict.ROUTE_FLAGS.items()},
            **{flag:'false' for flag in ict.ENHANCER_FLAGS.values()}}


class TestRealReversalNativeBridge(unittest.TestCase):
    def test_four_actual_detector_paths_with_native_zones(self):
        for route in (REJECTION,FALSE_FLAG):
            for side in (-1,1):
                with self.subTest(route=route,side=side):
                    base,series,now,zones=bridge_fixture(route,side)
                    # No missing M5 or M1 barrier evidence and no future bars.
                    for index,source_step in ((0,60_000),(1,300_000)):
                        grouped=aggregate(series[index],M15,source_step)
                        self.assertEqual([(b.ts,b.open,b.high,b.low,b.close) for b in grouped],
                                         [(b.ts,b.open,b.high,b.low,b.close) for b in series[2]])
                    raw=detect({'M15':series[2],'M1':series[0]},side,base,.01,now)
                    self.assertEqual(len(raw),1)
                    self.assertEqual(raw[0]['route'],route)
                    self.assertEqual(raw[0]['known_ms'],now)
                    with patch.dict(os.environ,env(route)),clean.cycle(True),hf.cycle(True):
                        c=ict.nominate(base,series,now,zones)
                        self.assertEqual(len(c),1)
                        c=c[0]
                        self.assertEqual(c['side'],side)
                        self.assertEqual(c['setup'],route)
                        self.assertEqual(c['signal_known_ts'],base['quote_ts'])
                        self.assertEqual(c[hf.KEY]['anchor_tf'],'M15')
                        self.assertTrue(hf.registered(c))
                        self.assertTrue(ict.geometry_ok(c))
                        self.assertIsNone(clean.gross_reason(c))
                        expected=(99.6,98.72,101.49) if route==REJECTION else (100.4,99.72,101.79)
                        if side==-1:expected=tuple(round(200-x,2) for x in expected)
                        self.assertEqual((c['entry'],c['stop'],c['tp']),expected)
                        self.assertEqual(c['order_type'],'LIMIT')
                        self.assertEqual(c['limit_ttl_min'],60)
                        self.assertEqual(c[hf.KEY]['target']['source']['kind'],'PRIOR_CANDLE_BODY_LIQUIDITY')

    def test_actual_detector_to_native_funded_phase2_and_rollback(self):
        # Full generated native source path. Only HTTP wire/clock and
        # contract metadata are synthetic; actual detector, structure,
        # target selection, DNA, trend, sizing and final gates run unchanged.
        from copy import deepcopy
        from test_atlas_coexist_jit_deals import NOW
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
        for route in (REJECTION,FALSE_FLAG):
            for side in (1,-1):
                with self.subTest(route=route,side=side):
                    fx=Phase2Finalists(methodName='runTest');fx.setUp()
                    try:
                        fx.now=fx.fx.now=fx.fx.fx.NOW=NOW
                        fx.fx.fx.book['_v168_asof']=NOW
                        book=deepcopy(fx.fx.fx.book)
                        q,series,now,zones=bridge_fixture(route,side,end_ms=NOW,native_history=True)
                        base=fx.fx.candidate('LIMIT',symbol=q['symbol'],side=side)
                        base['contract_spec'].update(contractSize=1.,maxLeverage=10)
                        fx.fx.fx.liquidation_fixture(base)
                        base['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
                        base.update(q,liquidation_mark=liq.capture_mark(dict(symbol=q['symbol'],timestamp=NOW,
                             bid1=q['bid'],ask1=q['ask'],fairPrice=(q['bid']+q['ask'])/2),NOW))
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
                                self.assertEqual(raw['signal_known_ts'],now)
                                c=engine.prepare(sc,base,raw,[],[],{},now,*series[:4],
                                    sc.instrument_spec(q['symbol']),clean_primary=True)
                                self.assertIsNotNone(c)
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
                                cycle,calls=fx.cycle(c,authority=pilot.phase_two_authorized,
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
                                self.assertTrue(engine._valid_primary_leverage_record(a,a['sizing']))
                            self.assertTrue(engine._valid_primary_leverage_record(a,a['sizing']))
                            self.assertFalse(ict.registered(c));self.assertTrue(hf.retained_limit(a))
                            record=pending.cancel_record(a,now+120000,'LIMIT_EXPIRED')
                            self.assertEqual(record['route_name'],route);self.assertEqual(record['ict_tags'],a['ict_tags'])
                        finally:pilot._SCOPE.reset(token)
                    finally:fx.doCleanups()

    def test_real_nearer_opposing_zone_rejects_false_flag_both_sides(self):
        for side in (-1,1):
            base,series,now,zones=bridge_fixture(FALSE_FLAG,side,nearer_false_flag_barrier=True)
            witness=101.7 if side==1 else 98.3
            self.assertTrue(any(z['side']==-side and z['kind']=='ACCUMULATION' and
                                abs(z['low' if side==1 else 'high']-witness)<1e-8 for z in zones))
            with patch.dict(os.environ,env(FALSE_FLAG)),clean.cycle(True),hf.cycle(True):
                self.assertEqual(ict.nominate(base,series,now,zones),[])


if __name__=='__main__':unittest.main()
