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
                c.scan()
                if wanted:
                    cap.assert_called_once_with(run,('state',),{},i,observer=c.observe_one_v2);run.assert_not_called();save.assert_called_once_with(b'x')
                else:run.assert_called_once_with('state');cap.assert_not_called();save.assert_not_called()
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
        self.assertEqual(w.count('ALFA_CANDIDATE_ONLY_PINS:'),1)
        self.assertNotIn('ALFA_CANDIDATE_ONLY_PINS:',w.split('Attach one private candidate-only receipt',1)[0])
        self.assertEqual(w.count('candidate_only_entrypoint.py publish'),1)
if __name__=='__main__':unittest.main()
