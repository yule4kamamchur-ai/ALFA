import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from ops import alfa_ordinary_revision_guard as guard

SHA = "a" * 40
OLD = "b" * 40

def branch(sha=SHA, **change):
    return dict(name="main", protected=True, commit=dict(sha=sha, url=guard.COMMIT_URL+sha),
                _links={"self":guard.BRANCH_URL}, **change)

class TestOrdinaryRevisionGuard(unittest.TestCase):
    def test_current_and_stale(self):
        self.assertEqual(guard.check(SHA,SHA,"token",lambda _:branch()),(guard.CURRENT,SHA))
        self.assertEqual(guard.check(OLD,OLD,"token",lambda _:branch()),(guard.STALE,SHA))

    def test_invalid_and_unprotected(self):
        for payload in (None, [], {"name":"main"}, {**branch(),"name":"other"},
                        {**branch(),"protected":False},{**branch(),"protected":"true"},
                        {**branch(),"commit":{"sha":"short","url":guard.COMMIT_URL+"short"}},
                        {**branch(),"_links":{"self":"https://not.example/"}},
                        {"name":"main","protected":True,"commit":branch()["commit"],"links":{"self":guard.BRANCH_URL}},
                        {**branch(),"commit":{"sha":SHA,"url":"https://not.example/"}}):
            self.assertEqual(guard.check(SHA,SHA,"secret",lambda _:payload),(guard.UNVERIFIED,None))

    def test_local_checkout_mismatch_never_fetches(self):
        fetch = MagicMock(side_effect=AssertionError("unexpected API call"))
        for event, checkout, token in [(None,SHA,"secret"),(SHA,OLD,"secret"),(SHA,SHA,"")]:
            self.assertEqual(guard.check(event,checkout,token,fetch),(guard.UNVERIFIED,None))
        fetch.assert_not_called()

    def test_exact_observed_get_branch_schema(self):
        # Projection of the immutable 29 Dec observed REST response; no private payload.
        body = {"name":"main","protected":True,"commit":{"sha":"de5178b0619f4335126ddd49e7f6aac15ff81435","url":"https://api.github.com/repos/yule4kamamchur-ai/ALFA/commits/de5178b0619f4335126ddd49e7f6aac15ff81435"},"_links":{"self":"https://api.github.com/repos/yule4kamamchur-ai/ALFA/branches/main","html":"https://github.com/yule4kamamchur-ai/ALFA/tree/main"}}
        self.assertEqual(guard.protected_main(body),body["commit"]["sha"])

    def test_api_unavailable(self):
        fetch = MagicMock(side_effect=TimeoutError("private token"))
        self.assertEqual(guard.check(SHA,SHA,"secret",fetch),(guard.UNVERIFIED,None))

    def test_fixed_request_no_redirect_bounded(self):
        response = MagicMock()
        response.status = 200
        response.geturl.return_value = guard.BRANCH_URL
        response.read.return_value = json.dumps(branch()).encode()
        context = MagicMock()
        context.__enter__.return_value = response
        with patch.object(guard,"build_opener") as make:
            make.return_value.open.return_value = context
            self.assertEqual(guard.fetch_branch("token"),branch())
            req = make.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url,guard.BRANCH_URL)
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(req.headers["Authorization"],"Bearer token")
            self.assertEqual(make.return_value.open.call_args.kwargs["timeout"],guard.TIMEOUT_S)
            response.read.assert_called_once_with(guard.MAX_BYTES+1)
            response.geturl.return_value="https://other.example/"
            self.assertIsNone(guard.fetch_branch("token"))
            response.geturl.return_value=guard.BRANCH_URL
            response.status=304
            self.assertIsNone(guard.fetch_branch("token"))
            response.status=200
            response.read.return_value=b"x"*(guard.MAX_BYTES+1)
            self.assertIsNone(guard.fetch_branch("token"))
        self.assertIsNone(guard.NoRedirect().redirect_request(None,None,302,None,None,"https://other.example/"))

    def test_entrypoint_distinct_status_without_token(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d,"summary")
            for result, code, expected in [(guard.CURRENT,0,SHA),(guard.STALE,78,OLD),(guard.UNVERIFIED,1,None)]:
                with patch.dict(os.environ,{"ALFA_ORDINARY_RUN_SHA":SHA,"GH_TOKEN":"secret",
                                           "GITHUB_STEP_SUMMARY":str(path)},clear=True), \
                     patch.object(guard,"checkout_sha",return_value=SHA), \
                     patch.object(guard,"check",return_value=(result,expected)), \
                     patch("sys.stdout",new_callable=io.StringIO) as stdout:
                    self.assertEqual(guard.main(),code)
                    self.assertIn(result,stdout.getvalue())
                    self.assertNotIn("secret",stdout.getvalue())
                self.assertIn(result,path.read_text())

    def test_workflow_order_scope_and_failure(self):
        # Static wiring: guard is before restore, scanner and persistence.
        s=Path(".github/workflows/alfa-paper.yml").read_text()
        begin=s.index("      - name: Guard ordinary PAPER revision")
        end=s.index("      - name: Verify independent candidate-only permit",begin)
        block=s[begin:end]
        self.assertLess(begin,s.index("      - name: Restore only the verified public ALFA PAPER ledger"))
        self.assertLess(begin,s.index("      - name: Run exactly one PAPER cycle using public GET data"))
        self.assertLess(begin,s.index("      - name: Persist only after a successful, explicitly requested cycle"))
        self.assertNotIn("continue-on-error:",block)
        self.assertIn("success() && inputs.persist && !inputs.bootstrap",block)
        for required in ("!inputs.reset_session_v2","inputs.reset_session_v3_parent == ''",
                         "inputs.clean_profile_cutover == ''","!inputs.candidate_only_v2",
                         "inputs.dna_v2_prospective_permit == ''","inputs.dna_v2_successor_permit == ''",
                         "inputs.shared_off_permit == ''"):
            self.assertIn(required,block)
        # Implicit capture configuration can never exempt a default ordinary run.
        self.assertNotIn("vars.",block)
        for existing in ("ALFA_ECONOMIC_APPROVED_BUILD == github.sha",
                         "ALFA_CANDIDATE_AUTO_APPROVED_BUILD == github.sha",
                         "ALFA_STAGED_APPROVED_BUILD == github.sha"):
            self.assertIn(existing,s[end:])
        self.assertIn("ALFA_ORDINARY_RUN_SHA: ${{ github.sha }}",block)
        self.assertIn("GH_TOKEN: ${{ github.token }}",block)
        self.assertNotIn("secrets.",block)
        self.assertIn("cancel-in-progress: false",s)
        self.assertIn("always() && inputs.shared_off_permit != ''",s)
        self.assertIn("always() && steps.auto_permit.outcome == 'success'",s)

if __name__=="__main__":
    unittest.main()
