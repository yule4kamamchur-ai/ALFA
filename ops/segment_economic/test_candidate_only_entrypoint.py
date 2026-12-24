import json,os,unittest,sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import candidate_only_entrypoint as c,candidate_only_pilot as p,economic_source as e
from test_candidate_only_pilot import fixture
def env():
    pn,fr,s,g=fixture();ident=e.only_safely(fr.sealed_bytes)['ident']
    return dict(ALFA_CANDIDATE_ONLY_CAPTURE='true',ALFA_CANDIDATE_ONLY_APPROVED_BUILD=pn.build,GITHUB_SHA=pn.build,GITHUB_WORKFLOW_SHA=pn.build,
        GITHUB_ACTIONS='true',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_RUN_ATTEMPT='1',GITHUB_ACTOR_ID='286479969',
        GITHUB_ACTOR='owner',GITHUB_TRIGGERING_ACTOR='owner',ALFA_ECONOMIC_APPROVED_BUILD=pn.build,ACTUAL_PUBLIC_PERSIST_OUTCOME='success'),ident,pn
def raw_pin(pn):
    d={k:getattr(pn,k) for k in ('old_head','old_control','old_source','old_clock','old_seal','build','nonce','expires_unix','repository_id','installation_id','actor_id')}
    d.update(v=p.VERSION,old_lifetime=list(pn.old_lifetime),authorization_sha256=pn.commitment(),public_ruleset_id=123)
    return e.encoded(d).decode()
class Tests(unittest.TestCase):
    def test_protected_owner_build_and_reset_exclusion(self):
        v,i,pn=env();self.assertTrue(c.lane(v,i))
        for k,x in [('ALFA_CANDIDATE_ONLY_CAPTURE','false'),('ALFA_CANDIDATE_ONLY_APPROVED_BUILD','a'*40),('GITHUB_REF_PROTECTED','false'),
                    ('GITHUB_RUN_ATTEMPT','2'),('GITHUB_ACTOR_ID','1'),('GITHUB_TRIGGERING_ACTOR','other'),('ALFA_OWNER_SESSION_RESET_V2_APPROVED','true')]:
            with self.subTest(k=k):self.assertFalse(c.lane({**v,k:x},i))
        self.assertEqual(c.exact_pin(raw_pin(pn),i),(pn,pn.commitment(),123))
        d=json.loads(raw_pin(pn));d['installation_id']=44
        with self.assertRaises(e.Hold):c.exact_pin(e.encoded(d).decode(),i)
    def test_scanner_once_explicit_or_primary_only(self):
        v,i,pn=env()
        class Root:
            def __truediv__(self,other):return self
            def exists(self):return False
        for wanted in (True,False):
            with patch.dict(os.environ,{**v,'ALFA_CANDIDATE_ONLY_CAPTURE':'true' if wanted else 'false'},clear=True),patch.object(c.src,'scope',return_value=(Root(),'state',None)),patch.object(c.src,'profile',return_value=i),patch.object(c.src,'run_one') as run,patch.object(c.e,'capture_one',return_value=SimpleNamespace(stage=b'x')) as cap,patch.object(c.src,'save_once') as save:
                if wanted:
                    c.scan();cap.assert_called_once_with(run,('state',),{},i,observer=c.observe_one_v2);run.assert_not_called();save.assert_called_once_with(b'x')
                else:
                    with self.assertRaises(e.Hold):c.scan()
                    run.assert_not_called();cap.assert_not_called();save.assert_not_called()
    def test_public_rule_missing_bypass_or_delete_hold(self):
        rule=dict(id=123,target='tag',enforcement='active',bypass_actors=[],conditions={'ref_name':{'include':['refs/tags/alfa-v2-once-*'],'exclude':[]}},rules=[{'type':'deletion'},{'type':'update'}])
        c.tag_policy({'PUBLIC_SOURCE_READ_TOKEN':'fixture'},123,lambda url,headers:rule)
        for change in ({'enforcement':'disabled'},{'bypass_actors':[{'actor_id':1}]},{'rules':[{'type':'deletion'}]},
                       {'conditions':{'ref_name':{'include':['~ALL'],'exclude':['refs/tags/alfa-v2-once-*']}}}):
            with self.assertRaises(e.Hold):c.tag_policy({'PUBLIC_SOURCE_READ_TOKEN':'fixture'},123,lambda url,headers:{**rule,**change})
        missing={k:v for k,v in rule.items() if k!='bypass_actors'}
        with self.assertRaises(e.Hold):c.tag_policy({'PUBLIC_SOURCE_READ_TOKEN':'fixture'},123,lambda url,headers:missing)
    def test_workflow_default_off_scanner_and_legacy_exclusions(self):
        w=(Path(__file__).resolve().parents[2]/'.github/workflows/alfa-paper.yml').read_text()
        self.assertIn('candidate_only_v2:\n        type: boolean\n        default: false',w)
        self.assertEqual(w.count('ops/segment_economic/scan_once.py'),1)
        self.assertIn('source_args+=(candidate-only-v2)',w)
        self.assertIn('scan_once.py "${source_args[@]}"',w)
        self.assertIn('!inputs.candidate_only_v2 && inputs.persist',w)
        self.assertEqual(w.count('uses: actions/create-github-app-token@29824'),2)
        self.assertEqual(w.count('ALFA_CANDIDATE_ONLY_PINS:'),3)
        staged=w.split('Seal immutable private native source stage',1)[1].split('        run:',1)[0]
        self.assertIn('ALFA_CANDIDATE_ONLY_PINS: ${{ secrets.ALFA_CANDIDATE_ONLY_PINS }}',staged)
        self.assertIn("steps.paper_persist.outcome == 'success'",staged)
        self.assertIn("steps.staged_permit.outcome == 'success'",staged)
        pre=w.split('id: candidate_permit',1)[1].split('      - name: Restore',1)[0]
        self.assertNotIn('continue-on-error',pre)
        self.assertIn('ALFA_CANDIDATE_ONLY_PINS: ${{ secrets.ALFA_CANDIDATE_ONLY_PINS }}',pre)
        self.assertIn('candidate_only_entrypoint.py preflight',pre)
        self.assertNotIn('ALFA_CANDIDATE_ONLY_PINS:',w.split('      - name: Restore',1)[1].split('Attach one private candidate-only receipt',1)[0])
        self.assertEqual(w.count("steps.candidate_permit.outcome == 'success'"),5)
        self.assertLess(w.index('id: candidate_permit'),w.index('id: restore'))
        self.assertIn('[[ "$ALFA_CANDIDATE_ONLY_CAPTURE" == true && "$ALFA_NEW_LEDGER" == false ]]',w)
        self.assertEqual(w.count('candidate_only_entrypoint.py publish'),1)

"""Focused regressions for exact optional run-number permit; no live API calls."""
import json,time,unittest
from dataclasses import replace
from unittest.mock import patch
import candidate_only_entrypoint as ce,candidate_only_pilot as p,candidate_only_host as h,economic_source as e

class NumberPermit(unittest.TestCase):
    def setUp(self):
        self.env,self.ident,self.base=env()
        self.pin=replace(self.base,permit_run_number=34567,expires_unix=int(time.time())+300)
        self.doc=json.loads(raw_pin(self.pin))
        self.doc.pop('public_ruleset_id')
        self.doc.update(permit_mode='RUN_NUMBER_ONCE_V1',permit_run_number=self.pin.permit_run_number,
                        permit_workflow_id=p.PUBLIC_WORKFLOW_ID,permit_workflow_path=p.PUBLIC_WORKFLOW_PATH)
        self.env.update(ALFA_CANDIDATE_ONLY_PINS=e.encoded(self.doc).decode(),PUBLIC_SOURCE_READ_TOKEN='fixture',
                        GITHUB_RUN_NUMBER=str(self.pin.permit_run_number),GITHUB_RUN_ID=str(self.pin.run))
        self.run=dict(id=self.pin.run,workflow_id=p.PUBLIC_WORKFLOW_ID,run_number=self.pin.permit_run_number,run_attempt=1,
                      repository={'id':p.PUBLIC_REPO_ID},head_repository={'id':p.PUBLIC_REPO_ID},actor={'id':h.OWNER},
                      triggering_actor={'id':h.OWNER},event='workflow_dispatch',head_branch='main',
                      path=p.PUBLIC_WORKFLOW_PATH,head_sha=self.pin.build,status='in_progress',conclusion=None)
    def test_exact_schema_and_domain_separation(self):
        self.assertEqual(ce.exact_pin(self.env['ALFA_CANDIDATE_ONLY_PINS'],self.ident),(self.pin,self.pin.commitment(),None))
        self.assertNotEqual(self.pin.commitment(),replace(self.pin,permit_run_number=0).commitment())
        self.assertNotEqual(self.pin.commitment(),replace(self.pin,permit_run_number=self.pin.permit_run_number+1).commitment())
        # Run ID can only be selected by unique reserved run number, and is subsequently bound to the signed source.
        for change in ({'permit_run_number':True},{'permit_run_number':0},{'permit_run_number':'34567'},
                       {'permit_workflow_id':True},{'permit_workflow_id':p.PUBLIC_WORKFLOW_ID+1},
                       {'permit_workflow_path':'.github/workflows/other.yml'},{'permit_mode':'TAG'},
                       {'public_ruleset_id':123},{'authorization_sha256':'0'*64}):
            with self.subTest(change=change),self.assertRaises(e.Hold):
                ce.exact_pin(e.encoded(dict(self.doc,**change)).decode(),self.ident)
        d=self.doc.copy();del d['permit_workflow_id']
        with self.assertRaises(e.Hold):ce.exact_pin(e.encoded(d).decode(),self.ident)
    def test_live_run_strict_identity(self):
        self.assertTrue(h.verify_number_run(self.pin,self.run))
        for change in ({'id':True},{'id':self.pin.run+1},{'run_number':self.pin.permit_run_number+1},
                       {'run_number':str(self.pin.permit_run_number)},{'workflow_id':p.PUBLIC_WORKFLOW_ID+1},
                       {'run_attempt':True},{'run_attempt':2},{'head_sha':'0'*40},{'head_branch':'other'},
                       {'repository':{'id':True}},{'head_repository':{'id':1}},{'actor':{'id':1}},
                       {'triggering_actor':{'id':1}},{'path':'other'},{'event':'schedule'},
                       {'status':'completed'},{'conclusion':'success'}):
            with self.subTest(change=change),self.assertRaises(e.Hold):h.verify_number_run(self.pin,dict(self.run,**change))
        d=self.run.copy();del d['triggering_actor']
        with self.assertRaises(e.Hold):h.verify_number_run(self.pin,d)
    def test_preflight_before_any_private_work_and_deny_consumed_number(self):
        real_policy=ce.permit_policy
        with patch.object(ce.src,'profile',return_value=self.ident),patch.object(ce,'permit_policy',side_effect=lambda env,pin,rid:real_policy(env,pin,rid,fetch=lambda *a,**k:self.run)):
            self.assertTrue(ce.preflight(self.env))
        for change in ({'GITHUB_RUN_NUMBER':str(self.pin.permit_run_number+1)},{'GITHUB_RUN_NUMBER':'034567'},{'GITHUB_RUN_ID':str(self.pin.run+1)}):
            with self.subTest(change=change),self.assertRaises(e.Hold):
                ce.permit_policy(dict(self.env,**change),self.pin,None,fetch=lambda *a,**k:self.run)
        self.assertTrue(ce.permit_policy(self.env,self.pin,None,fetch=lambda *a,**k:self.run))
        with self.assertRaises(e.Hold):
            ce.permit_policy(self.env,replace(self.pin,expires_unix=int(time.time())-1),None,fetch=lambda *a,**k:self.run)
        with self.assertRaises(e.Hold):ce.permit_policy(self.env,self.pin,123,fetch=lambda *a,**k:self.run)
    def test_independent_completed_readback_does_not_authorize_retry(self):
        done=dict(self.run,status='completed',conclusion='success')
        self.assertTrue(ce.permit_policy(self.env,self.pin,None,completed=True,fetch=lambda *a,**k:done))
        with self.assertRaises(e.Hold):ce.permit_policy(self.env,self.pin,None,completed=True,fetch=lambda *a,**k:dict(done,run_attempt=2))
        with self.assertRaises(e.Hold):ce.permit_policy(self.env,self.pin,None,completed=True,fetch=lambda *a,**k:dict(done,conclusion='failure'))
        with self.assertRaises(e.Hold):ce.permit_policy(self.env,self.pin,None,completed=True,fetch=lambda *a,**k:None)
        with self.assertRaises(e.Hold):ce.permit_policy(self.env,self.pin,None,fetch=lambda *a,**k:done)

if __name__=='__main__':unittest.main()
