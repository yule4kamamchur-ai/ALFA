"""Diagnostic-only fixtures; no real provider or scanner invocation."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_bounded_write as w
import candidate_bounded_auto as a
from test_candidate_bounded_auto import setup,Public
from test_candidate_bounded_integration import fixture,H,PIN
from test_candidate_bounded_pilot import NOW

class Test(unittest.TestCase):
    def test_fixed_enums_never_expose_raw_exception_and_manual_unchanged(self):
        raw=RuntimeError('synthetic-private-value-not-for-output')
        with self.assertRaises(p.AutoHold) as got:p.stage_error(True,'AUTO_READER_GENESIS_CHECK',raw)
        self.assertEqual(got.exception.code,'AUTO_READER_GENESIS_CHECK')
        self.assertEqual(str(got.exception),'HOLD_CANDIDATE_AUTO_NO_RETRY')
        self.assertNotIn('synthetic-private-value',str(got.exception))
        self.assertEqual(p.AutoHold('untrusted private string').code,'AUTO_UNKNOWN')
        with self.assertRaises(RuntimeError) as original:p.stage_error(False,'AUTO_UNKNOWN',raw)
        self.assertIs(original.exception,raw)

    def test_future_source_and_pre_reservation_drift_distinct(self):
        # Synthetic metadata mirrors observed ordering of eligible #2940 and
        # subsequent #2941 creation; not a replay or proof of historical cause.
        # Any later eligible source row observed at this exact guard is fatal.
        x,env=setup();public=Public(x)
        public.sources.append({**public.sources[0],'id':999,'number':2901})
        with self.assertRaises(p.AutoHold) as got:a.preflight_evidence(env,public,NOW)
        self.assertEqual(got.exception.code,'AUTO_FUTURE_SOURCE_CREATED')
        permit={'mode':p.AUTO,'first_number':2940}
        current={'id':51540371583,'number':2940}
        future={'id':51540633822,'number':2941}
        plan={'run':current['id'],'run_number':2940,'ordinal':2}
        witness=dict(start=1,source_listing=[current],verifier_listing=[],sources=[],current=current,verified={})
        with patch.object(r,'scoped_listings',return_value=([current,future],[])):
            for phase in ('BEFORE_RESERVE','BEFORE_CAS'):
                with self.subTest(phase=phase),self.assertRaises(p.AutoHold) as drift:
                    r.revalidate_witness(NS(),permit,plan,witness,phase=phase)
                self.assertEqual(drift.exception.code,'AUTO_'+phase+'_SOURCE_LIST_DRIFT')

    def test_reservation_and_cas_ambiguous_attempts_are_terminal(self):
        for failure,code in [('reservation','AUTO_PUBLIC_RESERVATION_ATTEMPT_UNKNOWN'),
                             ('cas','AUTO_CAS_ATTEMPT_UNKNOWN')]:
            with self.subTest(failure=failure):
                x,plan,source,files,host,old,*_=fixture()
                permit=x[0];permit['mode']=p.AUTO
                plan['scope']=p.h([p.VERSION,'permit',permit])
                # Expose the newly required fresh original-proof port in this
                # isolated mutation-response fixture. No real reader/IO.
                host.verify_original=lambda:None
                host.refs[H.PRIVATE,H.OLD_REF]=p.BASELINE
                if failure=='reservation':host.lose_reservation=True
                else:host.graphql_mode='failure'
                with patch.object(r,'revalidate_witness',return_value=None):
                    with self.assertRaises(p.AutoHold) as caught:
                        w.commit_once(host,H,permit,plan,source,files,PIN,old,NOW,NS(),{})
                    self.assertEqual(caught.exception.code,code)
                    calls=list(host.calls)
                    with self.assertRaises(p.AutoHold):
                        w.commit_once(host,H,permit,plan,source,files,PIN,old,NOW,NS(),{})
                    self.assertEqual(host.calls,calls)
                    self.assertEqual(len(calls),1 if failure=='reservation' else 4)
if __name__=='__main__':unittest.main()
