"""Paired real Adaptive detector-to-probe path, clean PAPER observer isolation."""
import copy
import unittest
from unittest.mock import patch
import alfa_clean_profile as clean
import atlas_intraday as pilot
import mexc_profit_v168 as engine
import mexc_multi_scanner as scanner
import mexc_asset_dna_v171 as dna
from test_atlas_persistent_coexistence import native, ts
import test_atlas_intraday as inputs

from mexc_opportunity import cost_r
def prev_cost(c):return cost_r(c,c['stop'],partial=False)

NOW=ts(28,12)

def without_baseline_marker(c):
    return {k:v for k,v in c.items() if k!='_clean_v2_adaptive_baseline'}

class AdaptiveIsolation(unittest.TestCase):
    def snapshot(self,*,enabled,side,dist,near):
        with patch.object(inputs,'NOW',NOW):
            base,series=inputs.fixture(side,dist)
        m,f,*_=series
        if near is not None:
            b=f[-10];p=100+side*near
            f[-10]=scanner.Bar(b.ts,b.open,p if side==1 else b.high,b.low if side==1 else p,b.close,b.volume)
        before=copy.deepcopy((base,series))
        spec=scanner.instrument_spec(base['symbol'])
        result={}
        def inspect(*args,**kwargs):
            scope=pilot._SCOPE.get()
            self.assertTrue(scope['two_phase'])
            rows=pilot.nominate(base,series,NOW,{},spec)
            baseline=[c for c in rows if c.get('_clean_v2_adaptive_baseline') is True] if enabled else rows
            primary=[c for c in rows if c.get('_clean_v2_adaptive_primary') is True]
            self.assertEqual(len(baseline),1)
            result['raw']=without_baseline_marker(baseline[0])
            result['primary']=len(primary)
            self.assertEqual(len(scope['issued']),len(primary) if enabled else 1)
            if enabled:
                self.assertEqual(len(scope['baseline_issued']),1)
                self.assertEqual(len({c['signal_event_key'] for c in rows}),1)
                self.assertEqual(len({c['signal_id'] for c in primary}),len(primary))
            # Real prepare + DNA + targets and existing probe persistence,
            # never fake a detector receipt or enter a capital-bearing path.
            book={}
            old=[]
            for raw in baseline:
                c=engine.prepare(scanner,base,raw,[],[],{},NOW,m,f,series[2],series[3],spec)
                self.assertIsNotNone(c)
                self.assertTrue(pilot.verified(c,NOW))
                c['v178_context']={'intraday_filter':pilot.MODEL}
                self.assertEqual(pilot.final_coexistence_model(c,NOW,NOW,NOW),None if enabled else pilot.MODEL)
                self.assertEqual(pilot.phase_two_authorized(c,NOW,NOW),not enabled)
                self.assertFalse(pilot.legacy_deals_authorized(c,NOW,NOW))
                if enabled:
                    # Baseline must fail before any native sizing invocation.
                    with patch.object(engine,'_size_at_leverage',side_effect=AssertionError('capital sizing reached')) as sizing:
                        trial=copy.deepcopy(c)
                        self.assertIsNone(engine.size(trial,{},primary_final=True))
                        self.assertEqual(trial['alpha_execution_reason'],'ALFA_CLEAN_BASELINE_OBSERVATION_ONLY')
                        sizing.assert_not_called()
                displaced,_=dna.displaced(c,series,[],NOW)
                market,_=dna.market_variant_reason(c,series,NOW)
                entries=displaced+([market] if market is not None else [])
                self.assertEqual(len(entries),1)
                targets=[v for x in entries for v in engine.potential_targets(x,series,NOW)]
                self.assertTrue(targets)
                for target in targets:
                    target=dna.tag(target)
                    target=engine.gate.apply_ttl(target)
                    old.append(without_baseline_marker(target))
                    engine.probe_start(book,target,NOW)
                    saved=copy.deepcopy(book)
                    engine.probe_start(book,target,NOW)
                    self.assertEqual(book,saved)
            result['targets']=old
            result['probes']=copy.deepcopy(book)
            self.assertTrue(book['v168_probes'])
            for raw in primary:
                issued=dict(raw,v167_route='SMC_SWEEP_MSS',v178_context={'intraday_filter':pilot.MODEL})
                self.assertTrue(pilot.verified(issued,NOW))
                self.assertTrue(pilot.phase_two_authorized(issued,NOW,NOW))
                c=engine.prepare(scanner,base,raw,[],[],{},NOW,m,f,series[2],series[3],spec,clean_primary=True)
                if c is None:
                    # Existing native prep cost gate may reject e.g. gross
                    # 1.75R and thin-stop high-cost MARKET. A genuine raw
                    # receipt is not a funded admission.
                    self.assertLess(raw['net_rr'],1.5*(1+prev_cost(raw)))
                    continue
                self.assertTrue(pilot.verified(c,NOW))
                c['v178_context']={'intraday_filter':pilot.MODEL}
                self.assertEqual(pilot.final_coexistence_model(c,NOW,NOW,NOW),pilot.MODEL)
                self.assertTrue(pilot.phase_two_authorized(c,NOW,NOW))
                self.assertFalse(pilot.legacy_deals_authorized(c,NOW,NOW))
                forged=dict(c,tp=c['tp']+side*.01)
                self.assertFalse(pilot.verified(forged,NOW))
                self.assertFalse(pilot.phase_two_authorized(forged,NOW,NOW))
            return {}
        with clean.cycle(enabled):
            native(NOW,{},inspect,extra={clean.ECONOMICS_V2:'true' if enabled else 'false'})
        self.assertEqual((base,series),before)
        self.assertIsNone(pilot._SCOPE.get())
        return result

    def test_old_detector_watch_and_probe_equal_baseline_only_or_new_variant(self):
        for side in (1,-1):
            for dist in (.1,.25):
                for near in (None,1.3,1.5,1.65):
                    with self.subTest(side=side,dist=dist,near=near):
                        off=self.snapshot(enabled=False,side=side,dist=dist,near=near)
                        on=self.snapshot(enabled=True,side=side,dist=dist,near=near)
                        self.assertEqual(off.pop('primary'),0)
                        count=on.pop('primary')
                        self.assertIn(count,(0,1))
                        self.assertEqual(off,on)

if __name__=='__main__':unittest.main()
