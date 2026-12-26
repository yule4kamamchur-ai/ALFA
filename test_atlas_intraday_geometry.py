"""Offline detached geometry experiment; synthetic fixtures are not live evidence."""
import unittest
from copy import deepcopy

import atlas_intraday as pilot
import atlas_intraday_geometry as geometry
import mexc_multi_scanner as sc
from test_atlas_intraday import fixture,NOW


def aggregate(rows, factor, step):
    assert len(rows) % factor == 0
    out=[]
    for i in range(0,len(rows),factor):
        bars=rows[i:i+factor]
        assert bars[0].ts%step==0
        out.append(sc.Bar(bars[0].ts,bars[0].open,max(b.high for b in bars),
                          min(b.low for b in bars),bars[-1].close,100.))
    return out


def market_fixture(side=1,distance=.10,source='M15'):
    b,(m,f,*_)=fixture(side,distance)
    # Earlier price regime offers sufficient prior favorable excursion,
    # but the target remains a distinct untouched observed pivot.
    def bar(ts,o,h,l,c):
        return sc.Bar(ts,o,h,l,c,100.) if side==1 else sc.Bar(ts,200-o,200-l,200-h,200-c,100.)
    f[-20]=bar(f[-20].ts,100.2,100.4,100.,100.1)
    total=576
    old=[bar(NOW-(total-i)*geometry.M5,98.5,100.3,98.4,98.6) for i in range(total-72)]
    idx=-(90 if source=='M15' else 360)
    # Ensure the target is not a target formed inside original six hours.
    j=total+idx
    assert j<len(old)
    old[j]=bar(old[j].ts,98.5,101.75,98.4,98.6)
    f=old+f
    return b,(m,f,aggregate(f,3,geometry.M15),aggregate(f,12,geometry.H1),[])


class GeometryTest(unittest.TestCase):
    def test_native_floor_calm_and_volatile(self):
        spec={'min_stop_pct':.0045}
        a=geometry.stop_width(100,99.9,1,.2,.01,spec,True)
        self.assertAlmostEqual(a,.45)
        self.assertEqual(geometry.stop_width(100,99.9,1,.2,.01,spec,False),.8)
        self.assertGreaterEqual(geometry.stop_width(100,99.9,1,.6,.01,spec,True),.96)
        self.assertGreaterEqual(geometry.stop_width(100,99.1,1,.2,.01,spec,True),.96-1e-12)
        self.assertEqual(geometry.stop_width(100,99.9,1,.2,.01,spec,1),.8)

    def test_full_native_higher_frames_both_sides_routes_and_prefix(self):
        for side in (1,-1):
            for distance,order in ((.10,'MARKET'),(.25,'LIMIT')):
                for source in ('M15','H1'):
                    b,s=market_fixture(side,distance,source)
                    spec=sc.instrument_spec('SUI_USDT')
                    baseline=pilot.detect(b,s,NOW,{},spec)
                    self.assertEqual([],baseline)
                    with geometry.research_scope(True) as receipt:
                        result=pilot.detect(b,s,NOW,{},spec,geometry_research=True)
                    self.assertEqual(len(result),1,(side,order,source,receipt.report()))
                    c=result[0]
                    self.assertEqual((c['side'],c['order_type']),(side,order))
                    self.assertEqual(c['tp'],101.75 if side==1 else 98.25)
                    self.assertGreaterEqual(c['rr'],2)
                    self.assertLessEqual(c['rr'],3.5)
                    self.assertLess(c['risk']/c['entry'],.008)
                    self.assertTrue(c['alpha_limit_strict'])
                    self.assertEqual(c['limit_ttl_min'],15)
                    self.assertFalse(c['tp1_enabled'])
                    self.assertEqual(receipt.report()['counts'][order+'|NOMINATION|'+source],1)
                    proof=next(iter(receipt.report()['target_proofs'].values()))
                    self.assertLess(proof['pivot'],proof['known'])
                    self.assertLessEqual(proof['known'],NOW)
                    self.assertEqual((proof['frame'],proof['price']),(source,c['tp']))
                    future=deepcopy(s)
                    for i,step in enumerate((geometry.MINUTE,geometry.M5,geometry.M15,geometry.H1)):
                        future[i].append(sc.Bar(NOW,100,200,1,180,100))
                    self.assertEqual(result,pilot.detect(b,future,NOW,{},spec,geometry_research=True))
                    self.assertEqual(baseline,pilot.detect(b,s,NOW,{},spec))

    def test_incomplete_or_touched_target_not_used(self):
        b,s=market_fixture(source='M15')
        spec=sc.instrument_spec('SUI_USDT')
        missing=deepcopy(s)
        missing[2].pop(-50)
        missing[3].clear()
        with geometry.research_scope(True) as r:
            self.assertEqual([],pilot.detect(b,missing,NOW,{},spec,geometry_research=True))
        self.assertEqual(r.report()['counts']['MARKET|HIGHER_TARGET|M15_HISTORY_UNKNOWN'],1)
        # A price between the raw off-tick pivot and rounded executable target
        # defeats liveness. Use direct native-frame helper to isolate this edge.
        bars=deepcopy(s)
        idx=-(90//3)
        p=bars[2][idx]
        bars[2][idx]=sc.Bar(p.ts,p.open,101.759,p.low,p.close,100.)
        q=bars[2][idx+3]
        bars[2][idx+3]=sc.Bar(q.ts,q.open,101.75,q.low,q.close,100.)
        q2=bars[2][idx+5]
        bars[2][idx+5]=sc.Bar(q2.ts,q2.open,101.75,q2.low,q2.close,100.)
        bars[3].clear()
        levels,reasons=geometry.higher_targets(bars,NOW,NOW-3*geometry.MINUTE,
                                               240*geometry.MINUTE,1,100.1,100.1,.64,.01)
        self.assertFalse(levels)
        self.assertIn('M15_ROUNDED_TOUCHED',reasons)

    def test_reach_unknown_and_horizon_bounds(self):
        b,s=market_fixture()
        for horizon in (0,25*geometry.MINUTE,245*geometry.MINUTE):
            self.assertIsNone(geometry.favorable_reach(s[1],1,NOW,horizon))
        self.assertIsNone(geometry.favorable_reach(s[1][-48:],1,NOW,240*geometry.MINUTE))
        self.assertGreater(geometry.favorable_reach(s[1],1,NOW-3*geometry.MINUTE,240*geometry.MINUTE),.016)

    def test_h1_receipt_native_unchanged_and_dedup(self):
        b,s=market_fixture()
        spec=sc.instrument_spec('SUI_USDT')
        token=pilot._SCOPE.set({'book':{},'issued':{},'counts':{'MARKET':0,'LIMIT':0,'errors':0}})
        try:
            with geometry.research_scope(True) as r:
                c=pilot.nominate(b,s,NOW,{},spec)[0]
                c['v167_route']='SMC_SWEEP_MSS'
                for h1,expected in ((1,False),(0,False),(-1,True)):
                    verdict=dict(status='OBSERVED',h1_side=h1,relative_conflict=False,m15_side=1)
                    self.assertEqual(pilot.reversal(c,verdict,NOW),expected)
                    self.assertEqual(pilot.reversal(c,verdict,NOW),expected)
            counts=r.report()['counts']
            self.assertEqual(counts['MARKET|H1|SAME_SIDE_BLOCK'],1)
            self.assertEqual(counts['MARKET|H1|NEUTRAL_BLOCK'],1)
            self.assertEqual(counts['MARKET|H1|OPPOSITE_PASS'],1)
            self.assertFalse(geometry.enabled())
            self.assertEqual([],pilot.nominate(b,s,NOW,{},spec))
        finally:
            pilot._SCOPE.reset(token)


    def test_native_sizing_observer_distinguishes_margin_and_venue_caps(self):
        import os
        from unittest.mock import patch
        import mexc_profit_v168 as engine
        import test_alfa_runtime as stock
        from atlas_intraday_geometry_sizing import native_sizing_observer
        fx=stock.TwoRiskSlotsTests(methodName='runTest')
        fx.setUp()
        try:
            def mk(width,rr,maxvol):
                c=fx.candidate('SOL_USDT',1,'MARKET')
                c.update(stop=round(100-width,2),risk=width,tp=round(100+width*rr,2),
                         rr=rr,spread_cost_rate=.0004,fee_rate=.0002,
                         slippage_rate=.00005,funding_rate=0.,trail_atr_m5=.2,
                         v171_entry={'kind':pilot.MODEL})
                c['contract_spec'].update(maxLeverage=10,maxVol=maxvol)
                fx.native_target(c)
                c['liquidation_metadata']['fields']['riskLimitCustom'][0].update(maxLeverage=10,imr=.1)
                return c
            tests=((.45,2,10000,False),(.55,3.5,10,False),(.5,3,10000,True))
            with patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
                for width,rr,maxvol,passes in tests:
                    c=mk(width,rr,maxvol)
                    original=deepcopy(c)
                    b=deepcopy(fx.book)
                    expected=engine.size(c,b,primary_final=True)
                    with geometry.research_scope(True) as r:
                        with native_sizing_observer(detached=True):
                            actual=engine.size(original,deepcopy(fx.book),primary_final=True)
                    self.assertEqual(actual,expected)
                    self.assertEqual(original,c)
                    self.assertEqual(actual is not None,passes)
                    counts=r.report()['counts']
                    self.assertEqual(counts['MARKET|NATIVE_SIZE|EVALUATED'],1)
                    if passes:
                        self.assertEqual(counts['MARKET|NATIVE_SIZE|PASS'],1)
                    else:
                        self.assertEqual(counts['MARKET|NATIVE_SIZE|X10_NET_TP_LT_10'],1)
                        key='X10_MARGIN_BOUND_TP_LT_10' if maxvol==10000 else 'X10_MARGIN_BINDING_UNPROVEN'
                        self.assertEqual(counts['MARKET|NATIVE_SIZE|'+key],1)
                with self.assertRaises(ValueError):
                    with native_sizing_observer(detached=True):
                        pass
        finally:
            fx.doCleanups()

    def test_x10_bound_rejects_stale_last_quantity(self):
        from atlas_intraday_geometry_sizing import _x10_margin_bound
        # Even with economically binding notional, a stale lower/upper native
        # search attempt is not the selected final receipt.
        z=dict(contracts=9.,contract_step=1.,contract_size=1.,qty=9.,notional=900.)
        fields=dict(contracts=8.,step=1.,contract_size=1.,qty=8.,notional=800.,
                    allocation=95.,notional_cap=1000.,reserved_notional=0.,
                    loss_cost_per_unit=.01,net_tp=8.)
        last=(100.,99.55,7.5,949.,.0001,{'maxVol':100},z)
        self.assertFalse(_x10_margin_bound(fields,last))
        fields.update(contracts=9.,qty=9.,notional=900.)
        self.assertTrue(_x10_margin_bound(fields,last))
        fields['net_tp']=10.
        self.assertFalse(_x10_margin_bound(fields,last))
