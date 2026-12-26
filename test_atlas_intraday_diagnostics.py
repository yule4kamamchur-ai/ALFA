import unittest
from unittest.mock import patch
import atlas_intraday as pilot
import mexc_multi_scanner as sc
from test_atlas_intraday import NOW, fixture

class PassiveAdaptiveDiagnostics(unittest.TestCase):
    def test_pass_reject_and_default_off(self):
        import atlas_intraday_diagnostics as diag
        base, series = fixture()
        spec = sc.instrument_spec('SUI_USDT')
        expected = pilot.detect(base,series,NOW,{},spec)
        self.assertEqual(len(expected),1)
        with diag.capture(False) as off:
            self.assertIsNone(off)
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
        with diag.capture(True) as observer:
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            report=observer.report()
            self.assertEqual(report['by_stage']['DETECTION']['DETECTED'],1)
            self.assertEqual(report['unique_candidate_events'],1)
            self.assertEqual(len(report['records']),1)
            self.assertNotIn('entry',report['records'][0])
            self.assertNotIn('stop',report['records'][0])
        self.assertIsNone(diag.current())
        with diag.capture(True) as observer:
            self.assertEqual(pilot.detect(dict(base,quote_ts=NOW-1),series,NOW,{},spec),[])
            self.assertEqual(observer.report()['by_stage']['DETECTION']['QUOTE_CLOCK_INVALID'],1)
            self.assertEqual(observer.report()['unique_candidate_events'],0)

    def test_cooling_active_and_observer_failure(self):
        import atlas_intraday_diagnostics as diag
        base, series = fixture()
        spec=sc.instrument_spec('SUI_USDT')
        for occupied,expected in ((False,'COOLDOWN'),(True,'ACTIVE_POSITION')):
            book={'_v167_slots':['x'],'x_history':[dict(symbol='SUI_USDT',side=1,placed_ts=NOW-1)]}
            if occupied:book['x_active']={'phase':'OPEN'}
            scope={'book':book,'issued':{},'counts':{'MARKET':0,'LIMIT':0,'errors':0}}
            token=pilot._SCOPE.set(scope)
            try:
                with diag.capture(True) as observer:
                    self.assertEqual(pilot.nominate(base,series,NOW,{},spec),[])
                    self.assertEqual(observer.report()['by_stage']['NOMINATION'][expected],1)
                    self.assertEqual(scope['issued'],{})
            finally:pilot._SCOPE.reset(token)
        expected=pilot.detect(base,series,NOW,{},spec)
        with diag.capture(True),patch.object(diag.Observer,'record',side_effect=ValueError('observer')):
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)

    def test_bounded_conflicts_no_raw_fields_and_scope_reset(self):
        import atlas_intraday_diagnostics as diag
        with self.assertRaises(ValueError):
            with diag.capture(True) as observer:
                for i in range(diag.MAX_OBSERVATIONS+3):
                    diag.observe('DETECTION','QUOTE_CLOCK_INVALID',{'symbol':'SUI_USDT','secret':'raw'},NOW+i)
                diag.observe('DETECTION','ATR_UNAVAILABLE',{'symbol':'SUI_USDT'},NOW)
                report=observer.report()
                self.assertEqual(report['observations'],diag.MAX_OBSERVATIONS)
                self.assertEqual(report['overflow_observations'],3)
                self.assertEqual(report['conflicting_observations'],1)
                self.assertNotIn('secret',repr(report))
                self.assertNotIn('raw',repr(report))
                self.assertLessEqual(len(report['records']),diag.MAX_RECORDS)
                raise ValueError('scope fixture')
        self.assertIsNone(diag.current())

    def test_true_only_and_legacy_nomination_outside_scope(self):
        import atlas_intraday_diagnostics as diag
        base,series=fixture()
        spec=sc.instrument_spec('SUI_USDT')
        with diag.capture('true') as off:
            self.assertIsNone(off)
        with diag.capture(True) as observer:
            self.assertEqual(pilot.nominate(base,series,NOW,{},spec),[])
            self.assertEqual(observer.report()['observations'],0)
            # Prefix extension never changes the diagnostic or signal.
            expected=pilot.detect(base,series,NOW,{},spec)
            before=observer.report()
            series[0].append(sc.Bar(NOW,100.,1000.,10.,20.,10.))
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            self.assertEqual(observer.report(),before)
