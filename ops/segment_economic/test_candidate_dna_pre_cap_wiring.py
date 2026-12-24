"""Focused OFF wiring/receiver tests for PRE_CAP source mode only.
No native market fetch, scanner, provider service, sizing, or trading outcomes.
"""
import copy,sys,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import candidate_staged_adapter as ad
import candidate_staged_source as source
import candidate_bounded_pilot as p
from alfa_dna_pre_cap_join import link,_digest

BUILD="a"*40
RUN=123456789
NUMBER=987654
ROOT=Path("/fixture/.alfa-state")
IDENT=dict(run=RUN,build=BUILD,attempt=1)
MARK=dict(scope="b"*64,run=RUN,number=NUMBER,build=BUILD)
DNA_CAPTURE="ALFA_STAGED_DNA_PRE_CAP_CAPTURE"
DNA_BUILD="ALFA_STAGED_DNA_PRE_CAP_APPROVED_BUILD"

def env():
    return {ad.CAPTURE:"true",ad.BUILD:BUILD,ad.MARKET_CAPTURE:"true",ad.MARKET_BUILD:BUILD,
            DNA_CAPTURE:"true",DNA_BUILD:BUILD,
            "GITHUB_SHA":BUILD,"GITHUB_WORKFLOW_SHA":BUILD,"GITHUB_ACTIONS":"true",
            "GITHUB_REF_PROTECTED":"true","GITHUB_EVENT_NAME":"workflow_dispatch",
            "GITHUB_RUN_ATTEMPT":"1","GITHUB_REF":"refs/heads/main","GITHUB_REPOSITORY_ID":str(p.REPO),
            "GITHUB_ACTOR_ID":str(p.OWNER),"GITHUB_ACTOR":"owner","GITHUB_TRIGGERING_ACTOR":"owner",
            "GITHUB_RUN_ID":str(RUN),"GITHUB_RUN_NUMBER":str(NUMBER)}

def siblings():
    now=1798105666268;symbol="LINK_USDT";key=f"{now}:{symbol}:raw:1";sha="b"*64
    d=dict(raw_id=key,native_asof=now,symbol=symbol,side=1,event_id="LINK_USDT:1:EVENT:1",
           prepared_candidate_sha256=sha,status="OBSERVED_PREPARED_SOURCE_FIELDS_ONLY")
    d["row_sha256"]=_digest(d)
    dna=dict(version="ALFA_PRIVATE_DNA_PRE_CAP_V1",source_build=BUILD,source_run=RUN,
             status="OBSERVED_PRE_CAP_OBJECTS",observed_pre_cap_calls=1,source_fields_complete_count=1,rows={key:d})
    book={"_v168_asof":now};bid=_digest(book)
    f=dict(raw_id=key,asof=now,symbol=symbol,prepared_candidate_sha256=sha,book_sha256=bid,
           status="OBSERVED_SOURCE_ONLY",book_scope="DIRECT_PRECAP_PREVIEW")
    funded=dict(version="ALFA_PRIVATE_DNA_PRECAP_FUNDED_V2",status="OBSERVED_SOURCE_ONLY",rows=[f],books={bid:book})
    return now,{"dna_pre_cap_v1":dna,"dna_funded_pre_cap_v1":funded,"dna_pre_cap_join_v1":link(dna,funded)}

class TestDnaPreCapWiring(unittest.TestCase):
    def test_exact_DNA_opt_in_only_inside_market_permit_no_retry(self):
        cases=[("exact",{},True,True),("missing_flags",{DNA_CAPTURE:None,DNA_BUILD:None},True,False),
               ("off",{DNA_CAPTURE:"false"},True,False),("wrong_dna_build",{DNA_BUILD:"c"*40},True,False),
               ("wrong_market_build",{ad.MARKET_BUILD:"c"*40},False,False),
               ("wrong_owner",{"GITHUB_TRIGGERING_ACTOR":"other"},False,False),
               ("not_permitted",{ad.CAPTURE:"false"},False,False),
               ("wrong_attempt",{"GITHUB_RUN_ATTEMPT":"2"},False,False),
               ("wrong_workflow_sha",{"GITHUB_WORKFLOW_SHA":"c"*40},False,False)]
        for name,updates,market_ok,dna_ok in cases:
            with self.subTest(name=name):
                e=env();e.update(updates);runner=Mock(return_value="primary");observer=object()
                def invoke(fn,args,kw,ident,**flags):
                    fn(*args,**kw);return NS(stage=b"synthetic")
                m=Mock(side_effect=invoke);n=Mock(side_effect=invoke)
                with patch.dict(sys.modules,{"alfa_market_receipt_provenance":NS(capture_native_v2=m)}):
                    result=ad.capture_market_or_native(runner,(ROOT,),{},IDENT,e,native_capture=n,native_observer=observer)
                self.assertEqual(result.stage,b"synthetic");runner.assert_called_once_with(ROOT)
                if market_ok:
                    m.assert_called_once();n.assert_not_called()
                    self.assertEqual(m.call_args.kwargs,{"enabled":True,**({"dna_pre_cap_enabled":True} if dna_ok else {})})
                else:m.assert_not_called();n.assert_called_once()
        e=env();runner=Mock();save=Mock();output=Mock();observe=Mock()
        with patch.object(ad,"read_marker",return_value={**MARK,"build":"c"*40}):
            result=ad.capture_once(ROOT,runner,observe,lambda:IDENT,save,True,e,output=output)
        self.assertEqual(result,"PRIMARY_ONLY_STAGED_HOLD")
        runner.assert_called_once_with(ROOT);observe.assert_not_called();save.assert_not_called();output.assert_not_called()
        runner=Mock()
        def fail(fn,args,kw,ident,**flags):
            fn(*args,**kw);raise RuntimeError("fixture primary failure")
        with patch.dict(sys.modules,{"alfa_market_receipt_provenance":NS(capture_native_v2=fail)}):
            with self.assertRaisesRegex(RuntimeError,"fixture primary failure"):
                ad.capture_market_or_native(runner,(ROOT,),{},IDENT,env(),native_capture=Mock(),native_observer=object())
        runner.assert_called_once_with(ROOT)

    def test_private_sibling_caps_and_exact_linkage_legacy_unchanged(self):
        now,payload=siblings()
        for legacy in (None,{},{"bar_receipts_v1":{"old":True},"alt_target_receipts_v1":{"old":True}}):
            source.validate_optional_dna_siblings(legacy,IDENT,now)
        self.assertEqual(payload["dna_pre_cap_join_v1"]["status"],"BOUND_SOURCE_FIELDS_ONLY")
        source.validate_optional_dna_siblings(payload,IDENT,now)
        for mutation in ("structural_cap","funded_cap","join_cap","forged_complete","wrong_build","wrong_clock","missing_join","wrong_type"):
            with self.subTest(mutation=mutation):
                q=copy.deepcopy(payload)
                if mutation=="structural_cap":q["dna_pre_cap_v1"]["pad"]="x"*(1024*1024)
                elif mutation=="funded_cap":q["dna_funded_pre_cap_v1"]["pad"]="x"*524288
                elif mutation=="join_cap":q["dna_pre_cap_join_v1"]["pad"]="x"*4096
                elif mutation=="forged_complete":q["dna_pre_cap_join_v1"]["admissions"]=1
                elif mutation=="wrong_build":q["dna_pre_cap_v1"]["source_build"]="c"*40
                elif mutation=="wrong_clock":next(iter(q["dna_pre_cap_v1"]["rows"].values()))["native_asof"]=now+1
                elif mutation=="missing_join":q.pop("dna_pre_cap_join_v1")
                elif mutation=="wrong_type":q["dna_funded_pre_cap_v1"]=[]
                with self.assertRaises((ValueError,TypeError,KeyError)):
                    source.validate_optional_dna_siblings(q,IDENT,now)
        # Existing source remains useful if optional DNA capture was unavailable:
        # UNKNOWN linkage is preserved, never promoted or interpreted as zero.
        q={"dna_funded_pre_cap_v1":None,"dna_pre_cap_join_v1":link(None,None)}
        source.validate_optional_dna_siblings(q,IDENT,now)
        self.assertEqual(q["dna_pre_cap_join_v1"]["status"],"UNKNOWN")

    def test_workflow_only_explicit_exact_build_and_existing_permit(self):
        workflow=globals().get("WORKFLOW_TEXT")
        if workflow is None:workflow=(Path(__file__).resolve().parents[2]/".github/workflows/alfa-paper.yml").read_text()
        lines=[x for x in workflow.splitlines() if x.strip().startswith(DNA_CAPTURE+":")]
        self.assertEqual(len(lines),1);line=lines[0]
        for part in ("steps.staged_permit.outcome == 'success'","steps.staged_permit.outputs.eligible == 'true'",
                     "vars.ALFA_STAGED_MARKET_RECEIPTS_MODE == 'true'","vars.ALFA_STAGED_MARKET_RECEIPTS_APPROVED_BUILD == github.sha",
                     "vars.ALFA_STAGED_APPROVED_BUILD == github.sha",
                     "vars.ALFA_STAGED_DNA_PRE_CAP_MODE == 'true'","vars.ALFA_STAGED_DNA_PRE_CAP_APPROVED_BUILD == github.sha"):
            self.assertIn(part,line)
        self.assertNotIn("secrets.",line)
        self.assertEqual(workflow.count("candidate_staged_cli.py scan"),1)

if __name__=="__main__":unittest.main()
