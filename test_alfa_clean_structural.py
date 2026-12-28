"""Clean-scope structural geometry: financial filters cannot pick the next TP."""
import copy
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import mexc_potential_v1684 as p
import mexc_profit_v167 as prev
import mexc_asset_dna_v171 as dna
import atlas_intraday as pilot
from test_atlas_intraday import fixture as adaptive_fixture, NOW
from test_dna_limit_reachability import fixture as dna_fixture

def candidate(side=1,kind='SMC_PLACEHOLDER'):
    return dict(symbol='SUI_USDT',side=side,entry=100.,stop=100.-side*2,risk=2.,tick=.01,
        tp=100.+side*5,order_type='MARKET',target_kind=kind,v167_route='LIQUIDITY_SWEEP',
        setup='M5_LIQUIDITY_SWEEP_RECLAIM',family='LIQUIDITY_SWEEP',model_schema=prev.LEGACY_SCHEMA,
        ask=100.01,bid=99.99,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0001)

def zone(dist):
    return dict(distance=dist,strength=3600000,touches=1,untouched=True)

class CleanStructural(unittest.TestCase):
    def test_nearest_below_rr_not_replaced(self):
        for side in (-1,1):
            for dist in (3.,3.4,3.5):
                c=candidate(side)
                with patch.object(p,'zones',return_value=[zone(dist),zone(5.)]):
                    baseline=p.levels(c,([],[],[],[]),NOW)
                    clean=p.levels(c,([],[],[],[]),NOW,clean_primary=True)
                self.assertEqual([v['tp'] for v in baseline],[100.+side*5.])
                self.assertEqual([v['tp'] for v in clean],[100.+side*dist])
                self.assertEqual(clean[0]['target_kind'],'V1684_CONFIRMED_ZONE')

    def test_projection_not_native_and_no_fallback(self):
        for side in (-1,1):
            c=candidate(side,'VOLATILITY_PROJECTION')
            with patch.object(p,'zones',return_value=[]):
                self.assertEqual(p.levels(c,([],[],[],[]),NOW,clean_primary=True),[])
                self.assertEqual(len(p.levels(c,([],[],[],[]),NOW)),1)
            c['target_kind']='CONFIRMED_LIQUIDITY'
            with patch.object(p,'zones',return_value=[zone(3.)]):
                x=p.levels(c,([],[],[],[]),NOW,clean_primary=True)
                self.assertEqual([v['tp'] for v in x],[100.+side*3.])

    def test_prepare_exit_policy_no_synthetic_cap(self):
        for side in (-1,1):
            c=candidate(side,'CONFIRMED_LIQUIDITY')
            c['tp']=100.+side*7
            old=prev.exit_policy(copy.deepcopy(c))
            clean=prev.exit_policy(copy.deepcopy(c),clean_primary=True)
            self.assertNotEqual(old['tp'],c['tp'])
            self.assertEqual(clean['tp'],c['tp'])
            self.assertEqual(clean['tp'],100.+side*7)

    def test_generic_limit_respects_original_anchor(self):
        for side in (-1,1):
            c,series,z,now=dna_fixture(side=side,zone=False)
            c.update(v167_route='LIQUIDITY_SWEEP',setup='M5_LIQUIDITY_SWEEP_RECLAIM',
                     structural_stop=.34 if side==1 else .37)
            old=dna.displaced(c,series,z,now)[0]
            self.assertTrue(old)
            self.assertFalse(dna.displaced(c,series,z,now,clean_primary=True)[0])
            c['structural_stop']=c['entry']-side*.001
            self.assertEqual(dna.displaced(c,series,z,now,clean_primary=True)[0],
                             dna.displaced(c,series,z,now)[0])

    def test_market_small_tp_stays_detector_target_and_invalidation(self):
        for side in (-1,1):
            c,series,z,now=dna_fixture(side=side,zone=False)
            c.update(status='READY',rejection_codes=[],tp=c['entry']+side*.006,
                     target_kind='CONFIRMED_LIQUIDITY',structural_stop=c['entry']-side*.001)
            old,why=dna.market_variant_reason(c,series,now)
            self.assertEqual(why,'OK')
            self.assertEqual(old['target_kind'],'SMC_PLACEHOLDER')
            clean,why=dna.market_variant_reason(c,series,now,clean_primary=True)
            self.assertEqual(why,'OK')
            self.assertEqual(clean['target_kind'],'CONFIRMED_LIQUIDITY')
            self.assertEqual(clean['tp'],c['tp'])
            c['structural_stop']=.34 if side==1 else .37
            self.assertIsNone(dna.market_variant_reason(c,series,now,clean_primary=True)[0])

    def test_real_prefix_no_future_source_and_near_alt_provenance(self):
        for side in (-1,1):
            c=candidate(side)
            past={'kind':'ORDER_BLOCK','side':-side,'low':103.5 if side==1 else 95.5,
                  'high':104.5 if side==1 else 96.5,'step':3600000,'touches':0,'known':NOW-3600000}
            future={**past,'low':101. if side==1 else 98.5,'high':101.5 if side==1 else 99.,
                    'known':NOW+1}
            with patch('alfa_primary_alt_horizon.opposing_zone_enabled',return_value=True):
                clean=p.levels(c,([],[],[],[]),NOW,[past],capture_alt=True,clean_primary=True)
                extended=p.levels(c,([],[],[],[]),NOW,[past,future],capture_alt=True,clean_primary=True)
            self.assertEqual(clean,extended)
            self.assertEqual(clean[0]['tp'],100.+side*3.5)
            self.assertEqual(clean[0]['_primary_alt_source']['zone'],past)

    def test_adaptive_nearest_target_never_skip(self):
        for side in (-1,1):
            base,series=adaptive_fixture(side)
            m,f,*_=series
            # Existing unbroken global extreme stays farther; insert nearer
            # earlier confirmed pivot not exceeded by later bars except that
            # earlier farther pivot. Adaptive's causally unbroken predicate
            # accepts both on distinct chronology.
            idx=-10; b=f[idx]
            import mexc_multi_scanner as sc
            px=100+side*1.3
            f[idx]=sc.Bar(b.ts,b.open,px if side==1 else b.high,b.low if side==1 else px,b.close,b.volume)
            spec=sc.instrument_spec('SUI_USDT')
            self.assertTrue(pilot.detect(base,series,NOW,{},spec))
            self.assertFalse(pilot.detect(base,series,NOW,{},spec,clean_primary=True))

if __name__=='__main__':unittest.main()
