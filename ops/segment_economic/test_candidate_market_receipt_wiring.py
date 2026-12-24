"""OFF staged-market source wiring fixtures only; no native market fetch/provider."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import candidate_staged_adapter as ad
import candidate_bounded_pilot as p

BUILD="a"*40
RUN=123456789
NUMBER=987654
ROOT=Path("/fixture/.alfa-state")
IDENT=dict(run=RUN,build=BUILD,attempt=1)
MARK=dict(scope="b"*64,run=RUN,number=NUMBER,build=BUILD)

def env():
    return {ad.CAPTURE:"true",ad.BUILD:BUILD,ad.MARKET_CAPTURE:"true",ad.MARKET_BUILD:BUILD,
            "GITHUB_SHA":BUILD,"GITHUB_WORKFLOW_SHA":BUILD,
            "GITHUB_ACTIONS":"true","GITHUB_REF_PROTECTED":"true","GITHUB_EVENT_NAME":"workflow_dispatch",
            "GITHUB_RUN_ATTEMPT":"1","GITHUB_REF":"refs/heads/main","GITHUB_REPOSITORY_ID":str(p.REPO),
            "GITHUB_ACTOR_ID":str(p.OWNER),"GITHUB_ACTOR":"owner","GITHUB_TRIGGERING_ACTOR":"owner",
            "GITHUB_RUN_ID":str(RUN),"GITHUB_RUN_NUMBER":str(NUMBER)}

class TestMarketReceiptWiring(unittest.TestCase):
    def test_normal_primary_or_bad_marker_has_no_observer_private_save(self):
        for ready,marker in ((False,MARK),(True,{**MARK,"build":"c"*40})):
            with self.subTest(ready=ready):
                runner=Mock(return_value="primary")
                observe=Mock(side_effect=AssertionError("optional observer must not run"))
                identify=Mock(return_value=IDENT)
                save=Mock();output=Mock()
                with patch.object(ad,"read_marker",return_value=marker) as read:
                    status=ad.capture_once(ROOT,runner,observe,identify,save,ready,env(),output=output)
                self.assertEqual(status,"PRIMARY_ONLY_STAGED_HOLD")
                runner.assert_called_once_with(ROOT)
                observe.assert_not_called();save.assert_not_called();output.assert_not_called()
                if not ready:
                    read.assert_not_called();identify.assert_not_called()
    def test_exact_future_build_only_isolated_capture_and_no_retry(self):
        for mode in ("off","wrong_build","wrong_actor","missing_module","exact","primary_exception"):
            with self.subTest(mode=mode):
                e=env();runner=Mock(return_value="primary");save=Mock();output=Mock();native_observer=object()
                def native_capture(fn,args,kw,ident,observer):
                    self.assertIs(observer,native_observer)
                    fn(*args,**kw)
                    return NS(stage=b"ordinary-v2")
                def market_capture(fn,args,kw,ident,enabled=False):
                    self.assertTrue(enabled)
                    self.assertEqual(ident,IDENT)
                    fn(*args,**kw)
                    if mode=="primary_exception":
                        raise RuntimeError("fixture primary failure")
                    return NS(stage=b"private-market-v2")
                native=Mock(side_effect=native_capture)
                market=Mock(side_effect=market_capture)
                if mode=="off":e[ad.MARKET_CAPTURE]="false"
                if mode=="wrong_build":e[ad.MARKET_BUILD]="c"*40
                if mode=="wrong_actor":e["GITHUB_TRIGGERING_ACTOR"]="other"
                module=None if mode=="missing_module" else NS(capture_native_v2=market)
                def observer(fn,args,kw,ident):
                    return ad.capture_market_or_native(fn,args,kw,ident,e,
                        native_capture=native,native_observer=native_observer)
                with patch.dict(sys.modules,{"alfa_market_receipt_provenance":module}),patch.object(ad,"read_marker",return_value=MARK):
                    if mode=="primary_exception":
                        with self.assertRaisesRegex(RuntimeError,"fixture primary failure"):
                            ad.capture_once(ROOT,runner,observer,lambda:IDENT,save,True,e,output=output)
                    else:
                        result=ad.capture_once(ROOT,runner,observer,lambda:IDENT,save,True,e,output=output)
                        self.assertEqual(result,"PRIMARY_COMMITTED_STAGED_READY")
                runner.assert_called_once_with(ROOT)
                if mode in ("exact","primary_exception"):
                    market.assert_called_once()
                    native.assert_not_called()
                else:
                    market.assert_not_called()
                    native.assert_called_once()
                if mode=="primary_exception":
                    save.assert_not_called();output.assert_not_called()
                else:
                    save.assert_called_once_with(b"private-market-v2" if mode=="exact" else b"ordinary-v2")
                    output.assert_called_once_with(e,"stage_ready")
    def test_workflow_off_flag_is_narrow_and_no_new_private_authority(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/alfa-paper.yml").read_text()
        lines=[x for x in workflow.splitlines() if x.strip().startswith(ad.MARKET_CAPTURE+":")]
        self.assertEqual(len(lines),1);line=lines[0]
        for part in ("steps.staged_permit.outcome == 'success'","steps.staged_permit.outputs.eligible == 'true'",
                     "vars.ALFA_STAGED_MARKET_RECEIPTS_MODE == 'true'",
                     "vars.ALFA_STAGED_MARKET_RECEIPTS_APPROVED_BUILD == github.sha",
                     "vars.ALFA_STAGED_APPROVED_BUILD == github.sha"):
            self.assertIn(part,line)
        self.assertNotIn("secrets.",line)
        self.assertEqual(workflow.count("candidate_staged_cli.py scan"),1)

if __name__=="__main__":unittest.main()
