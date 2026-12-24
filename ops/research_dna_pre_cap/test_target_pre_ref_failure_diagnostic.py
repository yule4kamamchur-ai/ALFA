"""Source diagnostics only: no market request, native order or economics."""
import copy,unittest
from unittest.mock import patch
import test_candidate_target_pre_ref_wiring as old
import alfa_target_pre_ref_receipts as target
import candidate_staged_source as receiver

class TestTargetFailure(unittest.TestCase):
    def check_failure(self,on,dec,*,phase,reason,cap=False):
        o=on["target_pre_ref_v1"];f=o["first_failure"]
        self.assertEqual(o["status"],"UNKNOWN")
        self.assertEqual(o["reason"],"TARGET_SOURCE_CAPTURE_UNKNOWN")
        self.assertEqual(o["rows"],{})
        self.assertEqual(o["calls_by_route"],dict.fromkeys(target.ROUTES,1))
        self.assertEqual(o["missing_fields_status"],"SOURCE_ENVELOPE_UNOBSERVED")
        self.assertEqual(o["missing_fields_histogram"],{"PRE_REFERENCE_SOURCE_UNOBSERVED":3})
        self.assertEqual((f["phase"],f["reason"],f["route"],f["call_index"],f["rows_before_failure"]),
                         (phase,reason,target.ROUTES[0],1,0))
        self.assertEqual(f["byte_cap_exceeded"],cap)
        receiver.validate_optional_target_source(on,{"build":"a"*40,"run":1},old.NOW,dec)
        self.assertEqual(set(f),{"phase","reason","route","call_index","rows_before_failure","charged_bytes_capped","byte_cap_exceeded"})
        return f

    def test_first_cap_phase_exact_no_retry_no_partial(self):
        with patch.object(target,"MAX_BYTES",4096),patch.object(receiver,"TARGET_SOURCE_CAP",4096):
            on,_,calls,_,dec=old.run(True)
            self.assertEqual(calls,[(r,True) for r in target.ROUTES])
            f=self.check_failure(on,dec,phase="PREPARED_INLINE_STORE",reason="BYTE_CAP",cap=True)
            self.assertEqual(f["charged_bytes_capped"],4097)

    def test_schema_error_uses_allowlisted_exact_code_only(self):
        with patch.object(target.dna,"_candidate_parts",side_effect=ValueError("NONJSON_SOURCE")):
            on,_,calls,_,dec=old.run(True)
        self.assertEqual(len(calls),3)
        self.check_failure(on,dec,phase="PREPARED_CANDIDATE",reason="NONJSON_SOURCE")
        bad=copy.deepcopy(on);bad["target_pre_ref_v1"]["first_failure"]["reason"]="SYNTHETIC_ARBITRARY_TEXT"
        with self.assertRaises(ValueError):receiver.validate_optional_target_source(bad,{"build":"a"*40,"run":1},old.NOW,dec)

    def test_unexpected_type_error_has_no_exception_text(self):
        with patch.object(target.dna,"_frame",side_effect=TypeError("PRIVATE_FIXTURE_VALUE_NEVER_EXPORT")):
            on,_,calls,_,dec=old.run(True)
        self.assertEqual(len(calls),3)
        self.check_failure(on,dec,phase="PREPARED_FRAME",reason="TYPE_ERROR")
        self.assertNotIn("PRIVATE_FIXTURE_VALUE_NEVER_EXPORT",str(on["target_pre_ref_v1"]))

    def test_late_failure_retains_only_coverage_counters(self):
        native=target.dna._candidate_parts
        attempt=0
        def second_fails(c,frame):
            nonlocal attempt
            attempt+=1
            if attempt==2:raise ValueError("PREPARED_SOURCE_CAP")
            return native(c,frame)
        with patch.object(target.dna,"_candidate_parts",side_effect=second_fails):
            on,_,calls,_,dec=old.run(True)
        self.assertEqual(attempt,2)
        self.assertEqual(calls,[(r,True) for r in target.ROUTES])
        o=on["target_pre_ref_v1"];f=o["first_failure"]
        self.assertEqual(o["rows"],{})
        self.assertEqual(o["calls_by_route"],dict.fromkeys(target.ROUTES,1))
        self.assertEqual((f["phase"],f["reason"],f["route"],f["call_index"],f["rows_before_failure"]),
                         ("PREPARED_CANDIDATE","PREPARED_SOURCE_CAP",target.ROUTES[1],2,1))
        receiver.validate_optional_target_source(on,{"build":"a"*40,"run":1},old.NOW,dec)
        bad=copy.deepcopy(on);bad["target_pre_ref_v1"]["first_failure"]["rows_before_failure"]=2
        with self.assertRaises(ValueError):receiver.validate_optional_target_source(bad,{"build":"a"*40,"run":1},old.NOW,dec)

    def test_native_status_predicate_is_specific_without_source_values(self):
        setup=old.setup
        def watch(*a,**kw):
            row=setup(*a,**kw)
            row[1]["status"]="WATCH"
            return row
        with patch.object(old,"setup",side_effect=watch):
            on,_,calls,_,dec=old.run(True)
        self.assertEqual(len(calls),3)
        self.check_failure(on,dec,phase="CANDIDATE_IDENTITY",reason="STATUS_NOT_READY")

    def test_valid_source_or_off_never_gets_failure_field(self):
        off,_,a,_,_=old.run(False)
        on,_,b,_,dec=old.run(True)
        self.assertEqual(a,b)
        self.assertNotIn("target_pre_ref_v1",off)
        o=on["target_pre_ref_v1"];self.assertEqual(o["bound_source_fields_count"],3)
        self.assertNotIn("first_failure",o)
        self.assertEqual(o["missing_fields_status"],"RETAINED_SOURCE_ROWS_ONLY")
        self.assertEqual(o["missing_fields_histogram"],dict.fromkeys(target.ALWAYS_UNOBSERVED,3))
        forged=copy.deepcopy(on);forged["target_pre_ref_v1"]["missing_fields_histogram"]["EXECUTABLE_SIZE_UNKNOWN"]=0
        with self.assertRaises(ValueError):receiver.validate_optional_target_source(forged,{"build":"a"*40,"run":1},old.NOW,dec)
        bad=copy.deepcopy(on);bad["target_pre_ref_v1"]["first_failure"]={}
        with self.assertRaises(ValueError):receiver.validate_optional_target_source(bad,{"build":"a"*40,"run":1},old.NOW,dec)

    def test_histogram_dedup_allowlist_and_never_infers_failed_fields(self):
        rows={"a":{"missing_source_fields":["funding_rate","funding_rate","SYNTHETIC_UNRECOGNIZED_TEXT"]}}
        s=target.missing_summary("OBSERVED_TARGET_SOURCE_OBJECTS",rows,dict.fromkeys(target.ROUTES,0))
        want=dict.fromkeys(target.ALWAYS_UNOBSERVED,1);want.update(funding_rate=1,OTHER_MISSING_SOURCE_FIELD_UNKNOWN=1)
        self.assertEqual(s["missing_fields_histogram"],want)
        self.assertNotIn("SYNTHETIC_UNRECOGNIZED_TEXT",str(s))
        empty=target.missing_summary("NO_TARGET_SOURCE_CALLS",{},dict.fromkeys(target.ROUTES,0))
        self.assertEqual(empty,{"missing_fields_status":"NO_TARGET_SOURCE_CALLS","missing_fields_histogram":{}})
        unknown=target.missing_summary("UNKNOWN",{},None)
        self.assertEqual(unknown,{"missing_fields_status":"UNKNOWN_CALL_COVERAGE","missing_fields_histogram":None})
        failed=target.missing_summary("UNKNOWN",{},dict(zip(target.ROUTES,(119,0,58))))
        self.assertEqual(failed["missing_fields_histogram"],{"PRE_REFERENCE_SOURCE_UNOBSERVED":177})

if __name__=="__main__":unittest.main()
