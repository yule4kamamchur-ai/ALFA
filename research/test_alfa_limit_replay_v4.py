
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from research import _alfa_limit_classifier_v4 as core
from research.alfa_limit_replay_v4 import command, MAX_BYTES, PUBLIC_SOURCE

class ReplayCommandContract(unittest.TestCase):
    def run_cli(self,args,raw=b""):
        out,err=io.StringIO(),io.StringIO()
        rc=command(args,stream=io.BytesIO(raw),out=out,err=err)
        return rc,json.loads(out.getvalue()) if out.getvalue() else None,json.loads(err.getvalue()) if err.getvalue() else None

    def doc(self,records,source=None):
        if source is None:
            source={**PUBLIC_SOURCE,"commit":"1"*40}
        return json.dumps({"schema":1,"source":source,"records":records},sort_keys=True,separators=(",",":")).encode()

    def inspect(self,raw,expected=None):
        return self.run_cli(["--inspect-public-envelope","--expected-byte-sha256",
                             expected or hashlib.sha256(raw).hexdigest()],raw)

    def test_default_off_reads_nothing(self):
        class NoInput:
            def read(self,*a):
                raise AssertionError("default invoked stdin")
        out=io.StringIO()
        with patch("research.alfa_limit_replay_v4.synthetic_demo", side_effect=AssertionError("default invoked classifier")):
            self.assertEqual(command([],stream=NoInput(),out=out),0)
        self.assertEqual(json.loads(out.getvalue()),{"status":"DISABLED"})

    def test_unverified_receipt_never_reads_payload(self):
        class NoInput:
            def read(self,*a):
                raise AssertionError("receipt gate read stdin")
        err=io.StringIO()
        self.assertEqual(command(["--inspect-public-envelope"],stream=NoInput(),err=err),2)
        self.assertEqual(json.loads(err.getvalue())["reason"],"UNVERIFIED_RECEIPT")

    def test_exact_byte_mismatch_including_whitespace(self):
        data=self.doc([{"attempt":{}}])
        rc,out,err=self.inspect(data+b"\n",hashlib.sha256(data).hexdigest())
        self.assertEqual((rc,out,err["reason"]),(2,None,"INPUT_SHA_MISMATCH"))

    def test_provenance_flags_cannot_create_real_evidence(self):
        fake={"attempt":{"confirmed":True},"coverage":{"complete":True,"scan_count":0}}
        rc,out,err=self.inspect(self.doc([fake,{"attempt":{}}]))
        self.assertEqual((rc,err),(0,None))
        self.assertEqual(out["verified_empirical_terminal_cases"],0)
        self.assertFalse(out["source_authenticated"])
        self.assertEqual(out["results"],[{"index":0,"status":"UNKNOWN","reason":"UNVERIFIED_RECEIPT"},
                                         {"index":1,"status":"UNKNOWN","reason":"MISSING_COVERAGE"}])

    def test_foreign_or_raw_memory_cannot_enter_contract(self):
        for k,v in (("repository","other/repo"),("path","state/multi_scanner_memory.json"),("ref","refs/heads/main")):
            raw=self.doc([{"attempt":{}}],{**PUBLIC_SOURCE,"commit":"1"*40,k:v})
            rc,out,err=self.inspect(raw)
            self.assertEqual((rc,out,err["reason"]),(2,None,"UNVERIFIED_SOURCE"))

    def test_artifact_caps_and_duplicate_json_keys(self):
        rc,out,err=self.inspect(b'{"schema":1,"schema":1}')
        self.assertEqual((rc,out,err["reason"]),(2,None,"DUPLICATE_KEY"))
        rc,out,err=self.inspect(b' '*(MAX_BYTES+1))
        self.assertEqual((rc,out,err["reason"]),(2,None,"INPUT_BYTE_LIMIT"))

    def test_demo_never_promotes_synthetic_results(self):
        rc,out,err=self.run_cli(["--synthetic-demo"])
        self.assertEqual((rc,err),(0,None))
        self.assertEqual(out["source_kind"],"SYNTHETIC_FIXTURE")
        self.assertEqual((out["synthetic_cases"],out["verified_empirical_terminal_cases"]),(5,0))

    def test_core_only_runs_under_synthetic_demo_and_reports_no_terminal_labels(self):
        out=io.StringIO()
        self.assertEqual(command(["--synthetic-demo"],out=out),0)
        result=json.loads(out.getvalue())
        self.assertEqual((result["synthetic_cases"],result["verified_empirical_terminal_cases"]),(5,0))
        rows={x["case"]:x for x in result["results"]}
        self.assertEqual(rows["short_window"]["m1_eligibility"],"PLACED_NO_CLOSABLE_M1")
        self.assertEqual(rows["later_bar_eligible"]["m1_eligibility"],"M1_BAR_CLOCK_ELIGIBLE")
        self.assertEqual(rows["same_pin_altered_cursor"]["disposition"],"UNKNOWN")
        self.assertEqual(rows["missing_feed"]["observation"],"SCAN_NO_FEED")
        self.assertEqual(rows["unknown_coverage"]["observation"],"OBSERVATION_MISSING")
        self.assertTrue(all(row["terminal"]=="UNKNOWN_UNSUPPORTED" for row in rows.values()))

    def placement(self,raw):
        return self.run_cli(["--reviewed-placement","--expected-byte-sha256",hashlib.sha256(raw).hexdigest()],raw)

    def test_read_only_reviewed_placement_can_never_report_a_terminal_result(self):
        sample=(Path(__file__).parent/"fixtures"/"alfa_limit_reviewed_placement.json").read_bytes()
        rc,ok,err=self.placement(sample)
        self.assertEqual((rc,err),(0,None))
        self.assertZeroTerminal(ok)
        self.assertEqual(ok["reviewed_placement_count"],1)
        self.assertEqual(ok["result"]["disposition"],"PLACED")
        self.assertEqual(ok["result"]["m1_eligibility"],"PLACED_NO_CLOSABLE_M1")
        self.assertEqual(ok["result"]["quote_eligibility"],"OBSERVATION_MISSING")
        self.assertEqual(ok["result"]["terminal"],"UNKNOWN_UNSUPPORTED")

    def assertZeroTerminal(self,result):
        self.assertEqual(result["verified_empirical_terminal_cases"],0)

    def test_reviewed_projection_pin_cannot_be_replaced_by_matching_caller_byte_hash(self):
        sample=(Path(__file__).parent/"fixtures"/"alfa_limit_reviewed_placement.json").read_bytes()
        changed=json.loads(sample)
        changed["placement"]["cursor_at_placement_ms"]-=1
        rc,ok,err=self.placement(json.dumps(changed).encode())
        self.assertEqual((rc,ok,err["reason"]),(2,None,"REVIEWED_PROJECTION_MISMATCH"))

    def test_terminal_attack_rejected_before_core(self):
        sample=(Path(__file__).parent/"fixtures"/"alfa_limit_reviewed_placement.json").read_bytes()
        for attempted in ("FILLED","EXPIRED_PLACED","LIMIT_MISSED_TARGET","EXPIRED_UNPLACED","PENDING"):
            changed=json.loads(sample)
            changed["placement"]["observed_decision"]=attempted
            rc,ok,err=self.placement(json.dumps(changed).encode())
            self.assertEqual((rc,ok,err["reason"]),(2,None,"UNSUPPORTED_TERMINAL_OR_RECEIPT"))

    def test_reviewed_source_manifest_cannot_switch_sha(self):
        sample=(Path(__file__).parent/"fixtures"/"alfa_limit_reviewed_placement.json").read_bytes()
        changed=json.loads(sample)
        changed["source"]["memory_blob"]="2"*40
        rc,ok,err=self.placement(json.dumps(changed).encode())
        self.assertEqual((rc,ok,err["reason"]),(2,None,"UNVERIFIED_RECEIPT"))

    def core_receipt(self):
        sample=Path(__file__).parent/"fixtures"/"alfa_limit_reviewed_placement.json"
        return json.loads(sample.read_bytes())["placement"]

    def test_direct_import_has_no_terminal_verdict_even_for_byte_matched_pins(self):
        row=self.core_receipt()
        for label in ("FILLED", "EXPIRED_PLACED", "LIMIT_MISSED_TARGET",
                      "EXPIRED_UNPLACED", "PENDING", "WAIT", "NO_FILL", None):
            with self.subTest(label=label):
                changed={**row,"observed_decision":label}
                result=core.classify_placement(changed,expected_attempt_bytes=core.detached_bytes(changed))
                self.assertEqual(result["terminal"],"UNKNOWN_UNSUPPORTED")
                self.assertEqual(result["disposition"],"OBSERVATION_MISSING")
                self.assertIsNone(result["next_m1_close_ms"])
        for legacy in ("classify", "verify_outcome", "no_scan", "unique_scan",
                       "admitted_order_key", "admitted_order_keys"):
            self.assertFalse(hasattr(core,legacy),legacy)

    def test_direct_import_rejects_terminal_fields_and_later_evaluation(self):
        row=self.core_receipt()
        cases=({"fill_evidence":{"fill_ms":row["placed_ms"]+1}},
               {"decision_evidence":{"reason":"LIMIT_EXPIRED"}},
               {"pending_cursor_ms":row["expiry_ms"]},
               {"pending_fill_scan_observed":True},
               {"scan_ms":row["placed_ms"]+1})
        for changes in cases:
            with self.subTest(changes=changes):
                changed={**row,**changes}
                result=core.classify_placement(changed,expected_attempt_bytes=core.detached_bytes(changed))
                self.assertEqual(result["terminal"],"UNKNOWN_UNSUPPORTED")
                self.assertEqual(result["disposition"],"OBSERVATION_MISSING")
                self.assertIsNone(result["next_m1_close_ms"])

    def test_direct_import_has_no_coverage_fallback_and_requires_exact_bytes(self):
        row=self.core_receipt()
        pin=core.detached_bytes(row)
        self.assertEqual(core.classify_placement(row)["disposition"],"OBSERVATION_MISSING")
        self.assertIsNone(core.classify_placement(row,expected_attempt_bytes=pin+b"\n")["next_m1_close_ms"])
        with self.assertRaises(TypeError):
            core.classify_placement(None,coverage={"complete":True,"scan_count":0})
        placed=core.classify_placement(row,expected_attempt_bytes=pin)
        self.assertEqual(placed["disposition"],"PLACED")
        self.assertEqual(placed["terminal"],"UNKNOWN_UNSUPPORTED")
        self.assertEqual(placed["quote_clock"],"OBSERVATION_MISSING")

    def test_first_complete_minute_boundary_is_eligibility_only(self):
        row=self.core_receipt()
        close=(row["placed_ms"]//60000+1)*60000
        row={**row,"expiry_ms":close}
        placement=core.classify_placement(row,expected_attempt_bytes=core.detached_bytes(row))
        self.assertEqual(placement["next_m1_close_ms"],close)
        self.assertEqual(placement["disposition"],"PLACED")
        self.assertEqual(placement["m1"],"M1_BAR_CLOCK_ELIGIBLE")
        self.assertEqual(placement["terminal"],"UNKNOWN_UNSUPPORTED")
