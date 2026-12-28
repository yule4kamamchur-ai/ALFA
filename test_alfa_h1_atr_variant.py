"""Actual native DNA geometry and nearest-target variant, never funding."""
import copy
import unittest
import os
from unittest.mock import patch
import alfa_clean_profile as clean
import alfa_primary_alt_horizon as horizon
import mexc_asset_dna_v171 as dna
import mexc_profit_v168 as engine
import mexc_signal_gate_v176 as gate
import test_alfa_primary_alt_horizon as alt_fixtures
from test_dna_limit_reachability import fixture as dna_fixture, bar
from alfa_h1_atr_variant import build_alternate

def fixture(side=1,order='MARKET'):
    c,series,z,now=dna_fixture(side=side,dip=.0012 if side==-1 else .0009)
    quote=c['entry']
    c.update(setup='SMC_ORDER_BLOCK',family='BREAKOUT_RETEST',v167_route='SMC_ORDER_BLOCK',
             signal_event_key='NATIVE-EVENT-'+str(side),signal_known_ts=now-1,
             trigger_tf='M5',status='READY',rejection_codes=[],quote_valid=True,quote_ts=now,
             target_kind='SMC_PLACEHOLDER',tp=quote+side*.02,risk=abs(quote-c['stop']),
             fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0001)
    start=now//900000*900000-24*900000
    target=quote+side*.019
    fifteen=[bar(start+i*900000,quote,target if side==1 and i==8 else quote+.0004,
                  target if side==-1 and i==8 else quote-.0004,quote) for i in range(24)]
    series=(series[0],series[1],fifteen,series[3],[])
    if order=='MARKET':
        entry,why=dna.market_variant_reason(c,series,now,clean_primary=True)
        if entry is None:raise AssertionError(why)
    else:
        rows,why=dna.displaced(c,series,z,now,clean_primary=True)
        if not rows:raise AssertionError(why)
        entry=rows[0]
    targets=engine.potential_targets(entry,series,now,z,clean_primary=True)
    if not targets:raise AssertionError('No native target')
    baseline=gate.apply_ttl(dna.tag(targets[0]))
    return baseline,entry,c,series,z,now

class ATRVariant(unittest.TestCase):
    def test_same_native_tp_and_pivot_both_sides_orders(self):
        with clean.cycle(True),patch.dict(os.environ,{clean.ECONOMICS_V2:'true'}):
            for side in (-1,1):
                for order in ('MARKET','LIMIT'):
                    with self.subTest(side=side,order=order):
                        base,entry,raw,series,z,now=fixture(side,order)
                        before=copy.deepcopy((base,entry,raw,series,z))
                        result,why=build_alternate(base,series,z,now,.8,original_entry_variant=entry,original_detector_candidate=raw)
                        wider,w_reason=build_alternate(base,series,z,now,1.2,original_entry_variant=entry,original_detector_candidate=raw)
                        self.assertIsNotNone(result,why)
                        self.assertIsNotNone(wider,w_reason)
                        self.assertLess(side*(wider['stop']-base['stop']),0)
                        self.assertEqual(wider['tp'],base['tp'])
                        self.assertEqual(result['tp'],base['tp'])
                        self.assertEqual(result['entry'],base['entry'])
                        self.assertEqual(result['v171_entry'],base['v171_entry'])
                        self.assertEqual(result['signal_event_key'],base['signal_event_key'])
                        self.assertEqual(result['primary_target_origin'],base['primary_target_origin'])
                        self.assertNotEqual(result['stop'],base['stop'])
                        self.assertGreater(side*(result['stop']-base['stop']),0)
                        self.assertEqual(result['primary_target_frozen'],[result[k] for k in engine.PRIMARY_TARGET_ID_FIELDS])
                        self.assertNotEqual(result['primary_target_frozen'],base['primary_target_frozen'])
                        self.assertNotIn('sizing',result)
                        self.assertEqual((base,entry,raw,series,z),before)

    def test_real_alt_source_reissued_and_cannot_copy_old_digest(self):
        old,m15,h1,now=alt_fixtures.PricePath().fixture()
        # Keep the original audited causal history; create one real opposing
        # M15 pivot and a distinct unbroken native H1 invalidation pivot.
        m15[40][2]=104.;h1[12][3]=98.4
        for side in (1,-1):
            def bars(rows):
                if side==-1:rows=[[t,200-o,200-l,200-h,200-c] for t,o,h,l,c in rows]
                return [bar(*r) for r in rows]
            end=now//300000*300000
            five=[bar(end-(20-i)*300000,100.,100.3,99.7,100.) for i in range(20)]
            series=([],five,bars(m15),bars(h1),[])
            raw=dict(symbol='LTC_USDT',signal_id='sig',signal_event_key='evt',side=side,entry=100.,
                stop=100.-side,risk=1.,tp=100.+side*5,tick=.01,order_type='MARKET',status='READY',
                rejection_codes=[],v167_route='LIQUIDITY_SWEEP',setup='M5_LIQUIDITY_SWEEP_RECLAIM',
                family='LIQUIDITY_SWEEP',signal_known_ts=old['signal_known_ts'],target_kind='CONFIRMED_LIQUIDITY',
                structural_stop=100.-side*.8,bid=99.99 if side==1 else 100.,ask=100. if side==1 else 100.01,
                quote_ts=now-1,quote_valid=True,fee_rate=.0002,slippage_rate=.0001,spread_cost_rate=.0001)
            with clean.cycle(True),patch.dict(os.environ,{clean.ECONOMICS_V2:'true'}),horizon.cycle(now,[{'symbol':raw['symbol'],horizon.READY:old[horizon.READY]}],True):
                entry,why=dna.market_variant_reason(raw,series,now,clean_primary=True)
                self.assertIsNotNone(entry,why)
                base=gate.apply_ttl(dna.tag(engine.potential_targets(entry,series,now,[],clean_primary=True)[0]))
                self.assertEqual(base['primary_target_origin'],'ALTERNATIVE_BASE')
                self.assertTrue(horizon.live_verified(base))
                for factor in (.8,1.2):
                    alt,why=build_alternate(base,series,[],now,factor,original_entry_variant=entry,original_detector_candidate=raw)
                    self.assertIsNotNone(alt,why)
                    self.assertTrue(horizon.live_verified(alt))
                    self.assertTrue(horizon.live_verified(base))
                    self.assertEqual(alt[horizon.PROOF]['source'],base[horizon.PROOF]['source'])
                    self.assertNotEqual(alt[horizon.DIGEST],base[horizon.DIGEST])
                    self.assertEqual(alt['tp'],base['tp'])
                    copied=dict(alt,**{horizon.PROOF:base[horizon.PROOF],horizon.DIGEST:base[horizon.DIGEST]})
                    self.assertFalse(horizon.live_verified(copied))

    def test_original_market_stop_and_future_prefix_ownership(self):
        with clean.cycle(True),patch.dict(os.environ,{clean.ECONOMICS_V2:'true'}):
            base,entry,raw,series,z,now=fixture()
            raw['stop']=base['stop']
            entry,why=dna.market_variant_reason(raw,series,now,clean_primary=True)
            self.assertIsNotNone(entry,why)
            base=gate.apply_ttl(dna.tag(engine.potential_targets(entry,series,now,z,clean_primary=True)[0]))
            self.assertEqual(build_alternate(base,series,z,now,.8,original_entry_variant=entry,original_detector_candidate=raw)[1],'ATR_ORIGINAL_MARKET_STOP')
            x,why=build_alternate(base,series,z,now,1.2,original_entry_variant=entry,original_detector_candidate=raw)
            self.assertIsNotNone(x,why)
            extended=(*series[:3],series[3]+[bar(now//3600000*3600000,.3554,.5,.1,.3554)],*series[4:])
            x2,why=build_alternate(base,extended,z,now,1.2,original_entry_variant=entry,original_detector_candidate=raw)
            self.assertEqual(x2,x,why)

    def test_missing_or_changed_evidence_fails_closed(self):
        with clean.cycle(True),patch.dict(os.environ,{clean.ECONOMICS_V2:'true'}):
            base,entry,raw,series,z,now=fixture()
            self.assertIsNone(build_alternate(base,series,z,now,.8)[0])
            self.assertIsNone(build_alternate(base,series,z,now,1.,original_entry_variant=entry,original_detector_candidate=raw)[0])
            for field in ('entry','stop','tp','quote_ts','signal_event_key'):
                wrong=copy.deepcopy(entry)
                wrong[field]=wrong[field]+1 if isinstance(wrong[field],(int,float)) else 'unrelated'
                self.assertIsNone(build_alternate(base,series,z,now,.8,original_entry_variant=wrong,original_detector_candidate=raw)[0])
            forged=copy.deepcopy(base);forged['primary_target_origin']='ALTERNATIVE_EXT'
            self.assertIsNone(build_alternate(forged,series,z,now,.8,original_entry_variant=entry,original_detector_candidate=raw)[0])
            limit,limit_src,limit_raw,limit_series,limit_z,limit_now=fixture(1,'LIMIT')
            limit['limit_ttl_min']=30
            self.assertEqual(build_alternate(limit,limit_series,limit_z,limit_now,.8,original_entry_variant=limit_src,original_detector_candidate=limit_raw)[1],'ATR_BASE_LIMIT_POLICY')
            invalid=copy.deepcopy(raw);invalid['structural_stop']=base['stop']
            self.assertIsNone(build_alternate(base,series,z,now,.8,original_entry_variant=entry,original_detector_candidate=invalid)[0])

if __name__=='__main__':unittest.main()
