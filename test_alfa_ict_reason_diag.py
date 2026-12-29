"""Passive ICT and sweep failure attribution regression: no trading mutation."""
import copy
import os
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import alfa_ict_reason_diag as diag
import alfa_ict_paper as ict
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean
from test_alfa_ict_reversal_native_bridge import bridge_fixture,env,REJECTION,FALSE_FLAG
import mexc_profit_v167 as prev

class TestICTReasonDiagnostics(unittest.TestCase):
    def run_fixture(self,route,side,flag,*,nearer=False):
        base,series,now,zones=bridge_fixture(route,side,nearer_false_flag_barrier=nearer)
        before=copy.deepcopy((base,series,zones))
        with patch.dict(os.environ,{**env(route),diag.FLAG:flag}),clean.cycle(True),hf.cycle(True):
            c,report=ict.nominate_observed(base,series,now,zones)
        self.assertEqual((base,series,zones),before)
        return c,report

    def test_off_unchanged_and_actual_both_sides_once(self):
        for route in (REJECTION,FALSE_FLAG):
            for side in (1,-1):
                off,none=self.run_fixture(route,side,'false')
                on,report=self.run_fixture(route,side,'true')
                self.assertEqual(off,on)
                self.assertEqual(len(on),1)
                self.assertIsNone(none)
                self.assertEqual(set(report['routes']),{route})
                self.assertEqual(report['observer_errors'],0)
                for label in ('LONG','SHORT'):
                    self.assertEqual(report['routes'][route][label]['invoke'],{'DETECTOR_CALLED':1})
                s=report['routes'][route]['LONG' if side==1 else 'SHORT']
                self.assertEqual(s['proposal'],{'BUILD_ATTEMPT':1})
                self.assertEqual(s['build'],{'GEOMETRY_READY':1})
                self.assertEqual(s['result']['NOMINATED'],1)
                self.assertEqual(s['detector']['PROPOSAL_RETURNED'],1)

    def test_actual_nearer_native_barrier_reason(self):
        for side in (1,-1):
            off,_=self.run_fixture(FALSE_FLAG,side,'false',nearer=True)
            on,r=self.run_fixture(FALSE_FLAG,side,'true',nearer=True)
            self.assertEqual(off,on)
            self.assertEqual(on,[])
            s=r['routes'][FALSE_FLAG]['LONG' if side==1 else 'SHORT']
            self.assertEqual(s['build'],{'NEARER_NATIVE_BARRIER':1})
            self.assertNotIn('NOMINATED',s['result'])

    def test_detector_exception_is_observed_and_not_retried(self):
        base,series,now,zones=bridge_fixture(REJECTION,1)
        with patch.dict(os.environ,{**env(REJECTION),diag.FLAG:'true'}),clean.cycle(True),hf.cycle(True),patch('alfa_ict_reversal_routes.detect',side_effect=ValueError()) as detector:
            c,r=ict.nominate_observed(base,series,now,zones)
        self.assertEqual(c,[])
        self.assertEqual(detector.call_count,2)
        for side in ('LONG','SHORT'):
            self.assertEqual(r['routes'][REJECTION][side]['result'],{'DETECTOR_EXCEPTION':1})

    def test_context_reset_and_unknown_route_ignored(self):
        with patch.dict(os.environ,{diag.FLAG:'true'}),diag.observe((REJECTION,)) as r:
            diag.note(FALSE_FLAG,1,'detector','SHOULD_NOT_RECORD')
            diag.note(REJECTION,1,'detector','FIRST')
        before=copy.deepcopy(r)
        diag.note(REJECTION,1,'detector','AFTER_CONTEXT')
        self.assertEqual(r,before)
        self.assertEqual(set(r['routes']),{REJECTION})

    def test_passive_non_safe_context_denial_unchanged(self):
        candidate={'rejection_codes':['CURRENT_WAVE_OPPOSES','NEAR_LIQUIDITY']}
        with patch.dict(os.environ,{diag.FLAG:'true'}),patch.object(prev.clean_diag,'note') as note:
            self.assertIsNone(prev.passive(None,candidate,None,None,[],[],[],[],0))
        note.assert_called_once_with('PREPARE_PASSIVE_NONSAFE_RAW_REASONS')

    def test_passive_retest_distance_denial_unchanged(self):
        candidate={'rejection_codes':['CHASE_DISTANCE'],'side':1,'tick':.01,'retest_level':100.,'structural_stop':99.}
        bars=[SimpleNamespace(ts=60000*k,open=101.,close=101.1) for k in range(3)]
        with patch.dict(os.environ,{diag.FLAG:'true'}),patch.object(prev.clean_diag,'note') as note:
            c=prev.passive(SimpleNamespace(atr=lambda x:1.),candidate,{'ask':101.},None,bars,bars,bars,[],180000)
        self.assertIsNone(c)
        note.assert_called_once_with('PREPARE_PASSIVE_RETEST_DISTANCE')

    def test_actual_clean_raw_sweep_scope_no_mock_and_off_identity(self):
        import alfa_clean_path_diag as clean_diag
        raw={'symbol':'SOL_USDT','family':'LIQUIDITY_SWEEP','setup':'M5_LIQUIDITY_SWEEP_RECLAIM',
             'order_type':'MARKET','side':1,'signal_id':'sweep-example','signal_event_key':'sweep-event',
             'trigger_tf':'M5','rejection_codes':['CURRENT_WAVE_OPPOSES','NEAR_LIQUIDITY']}
        args=(None,{},raw,[],[],{},900000,[],[],[],[],{}, {})
        off_cycle=clean_diag.Cycle(900000)
        off_rec=off_cycle.begin(7,'SOL_USDT','LIQUIDITY_SWEEP',raw)
        with patch.dict(os.environ,{diag.FLAG:'false'}),clean_diag.scope(off_cycle,off_rec,'prepare'):
            off=prev.prepare(*args,defer_target=True,clean_primary=True)
        self.assertEqual(off_rec['checks']['prepare'],{'PREPARE_PASSIVE_REVALIDATION_FAILED':1})
        cycle=clean_diag.Cycle(900000)
        rec=cycle.begin(7,'SOL_USDT','LIQUIDITY_SWEEP',raw)
        with patch.dict(os.environ,{diag.FLAG:'true'}),clean_diag.scope(cycle,rec,'prepare'):
            on=prev.prepare(*args,defer_target=True,clean_primary=True)
        self.assertIsNone(off)
        self.assertEqual(off,on)
        self.assertEqual(rec['checks']['prepare'],{
            'PREPARE_PASSIVE_NONSAFE_RAW_REASONS':1,
            'PREPARE_PASSIVE_RAW_CURRENT_WAVE_OPPOSES':1,
            'PREPARE_PASSIVE_RAW_NEAR_LIQUIDITY':1,
            'PREPARE_PASSIVE_REVALIDATION_FAILED':1})

    def test_malformed_collector_cannot_break_native(self):
        with patch.dict(os.environ,{diag.FLAG:'true'}):
            token=diag._CONTEXT.set((frozenset([REJECTION]),None))
            try:
                self.assertIsNone(diag.failed(REJECTION,1,'detector','TEST'))
            finally:
                diag._CONTEXT.reset(token)

    def test_conditional_rr_and_target_rows_only_inside_clean_scope_and_on(self):
        rows=[(1,{'_clean_v2_primary_target':True},{'reason':'NO_TP_FIRST'}),
              (1,{}, {'reason':'ALFA_CLEAN_BASELINE_OBSERVATION_ONLY'}),
              (2,{}, {'reason':'RESEARCH_ONLY'})]
        with patch.dict(os.environ,{**env(REJECTION),diag.FLAG:'true'}),clean.cycle(True),hf.cycle(True):
            fields=diag.conditional_rr_fields(2)
            self.assertEqual(fields['clean_conditional_min_gross_rr'],1.7)
            self.assertEqual(fields['clean_conditional_max_cost_r'],.12)
            self.assertEqual(fields['clean_conditional_default_gross_rr'],2)
            self.assertEqual(diag.target_lane_counts(rows),{'stage1_clean_marked_target_rows':1,
                 'stage1_nonclean_target_rows':2,'stage1_baseline_observation_only_rows':1,
                 'stage1_target_lane_status':'OBSERVED_TARGET_ROWS_NOT_ADMISSIONS'})
            with patch.dict(os.environ,{diag.FLAG:'false'}):
                self.assertEqual(diag.conditional_rr_fields(2),{})
                self.assertEqual(diag.target_lane_counts(rows),{})
        with patch.dict(os.environ,{diag.FLAG:'true'}),clean.cycle(False):
            self.assertEqual(diag.conditional_rr_fields(2),{})
            self.assertEqual(diag.target_lane_counts(rows),{})

if __name__=='__main__':unittest.main()

