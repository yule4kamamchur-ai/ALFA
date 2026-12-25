import json
import time
import unittest

import alfa_decision_audit as audit
import alfa_v171_existing_a_observer_off as observer
import mexc_asset_dna_v171 as dna
import test_v171_source_gate_off_ab as fixture
from test_v171_source_gate_off_ab import NOW, FRAME, bars


class ExistingAObserverTests(unittest.TestCase):
    def fixture(self):
        args,kw=fixture.SourceGateAudit().fixture()
        c,z,history,now,f,m,h,htf,local=args
        return c,z,history,now,(bars(60000,16),f,m,h,[]),htf,local,kw

    def call(self,c,z,history,now,htf,local):
        return dna.admission(c,z,history,now,htf,local,
                             evidence_cache=dna.EvidenceCache(history,now))

    def symbol(self,c,now,series):
        audit.CycleAudit(now).symbol(c['symbol'],{},series,{})

    def test_one_existing_native_a_unchanged_and_unique(self):
        c,z,hist,now,series,htf,local,kw=self.fixture()
        original=dna.admission
        expected=self.call(c,z,hist,now,htf,local)
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5,max_events=1)
        self.assertFalse(observer.enabled())
        with o.observe_existing_a():
            self.symbol(c,now,series)
            self.assertEqual(self.call(c,z,hist,now,htf,local),expected)
            self.assertEqual(self.call(c,z,hist,now,htf,local),expected)
        self.assertIs(dna.admission,original)
        c['entry']=999. # original later mutated; observer used frozen native inputs
        out=o.finish(exact_a_receipt_verified=True)
        self.assertEqual(out['status'],'OBSERVED')
        self.assertEqual(out['targeted_native_gate_observations'],2)
        self.assertEqual(out['known_unique_events_lower_bound'],1)
        self.assertEqual(out['sampled_unique_events'],1)
        self.assertEqual(out['source_compared_unique_events'],1)
        self.assertEqual(out['source_match_events'],1)
        self.assertEqual(len(out['observation_rows_sha256']),64)
        self.assertNotIn('observed_rows',out)
        self.assertFalse(out['final_admission_evaluated'])
        self.assertFalse(out['execution_evaluated'])
        encoded=json.dumps(out)
        self.assertNotIn('LINK_USDT',encoded)
        self.assertNotIn('synthetic-native-source-fixture',encoded)
        self.assertIsNone(o._history); self.assertFalse(o._samples)
        self.assertEqual(o.finish(exact_a_receipt_verified=True)['reason'],'SCOPE_ALREADY_CONSUMED')

    def test_unverified_a_does_not_release_result(self):
        c,z,hist,now,series,htf,local,kw=self.fixture()
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5)
        with o.observe_existing_a():
            self.symbol(c,now,series)
            self.call(c,z,hist,now,htf,local)
        out=o.finish(exact_a_receipt_verified=False)
        self.assertEqual(out['reason'],'EXACT_A_NOT_VERIFIED')
        self.assertNotIn('observed_rows',out); self.assertIsNone(o._history)

    def test_unknown_first_sample_not_replaced_and_deadline(self):
        c,z,hist,now,series,htf,local,kw=self.fixture()
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5,max_events=1)
        with o.observe_existing_a():
            self.call(c,z,hist,now,htf,local) # no symbol origin source
            self.symbol(c,now,series)
            self.call(c,z,hist,now,htf,local) # duplicate not replacement
        out=o.finish(exact_a_receipt_verified=True)
        self.assertEqual(out['status'],'UNKNOWN')
        self.assertEqual(out['sampled_unique_events'],1)
        self.assertEqual(out['unknown_sample_events'],1)
        self.assertEqual(out['source_compared_unique_events'],0)
        self.assertEqual(out['capture_unknown_observations'],1)
        o=observer.ExistingAObserver(FRAME,time.perf_counter()-1,max_events=1)
        with o.observe_existing_a():
            self.symbol(c,now,series);self.call(c,z,hist,now,htf,local)
        out=o.finish(exact_a_receipt_verified=True)
        self.assertTrue(out['deadline_hit'])
        self.assertEqual(out['source_compared_unique_events'],0)

    def test_all_comparison_rows_unknown_and_explicit_discard(self):
        c,z,hist,now,series,htf,local,kw=self.fixture()
        # Original native context remains actual; the exact H1 frame is absent.
        series=(series[0],series[1],series[2],[],series[4])
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5)
        with o.observe_existing_a():
            self.symbol(c,now,series);self.call(c,z,hist,now,htf,local)
        out=o.finish(exact_a_receipt_verified=True)
        self.assertEqual(out['status'],'UNKNOWN')
        self.assertEqual(out['sampled_unique_events'],1)
        self.assertEqual(out['unknown_sample_events'],1)
        self.assertEqual(out['source_compared_unique_events'],0)
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5)
        with o.observe_existing_a():
            self.symbol(c,now,series);self.call(c,z,hist,now,htf,local)
        o.discard()
        self.assertIsNone(o._history); self.assertFalse(o._samples)
        self.assertEqual(o.finish(exact_a_receipt_verified=True)['reason'],'SCOPE_ALREADY_CONSUMED')

    def test_failed_native_scope_cleans_and_restores(self):
        original=dna.admission
        o=observer.ExistingAObserver(FRAME,time.perf_counter()+5)
        with self.assertRaises(RuntimeError):
            with o.observe_existing_a():
                raise RuntimeError('native fixture abort')
        self.assertIs(dna.admission,original)
        self.assertEqual(o.finish(exact_a_receipt_verified=True)['reason'],'EXACT_A_NOT_VERIFIED')
        self.assertIsNone(o._history)


if __name__=='__main__':
    unittest.main()
