import unittest,os,tempfile,json,subprocess,types,hashlib,time,contextlib,io
from pathlib import Path
from unittest.mock import patch
from test_economic_source import testsources,mkgen,seed,ident,issue,verify,build
import ordinary_source as a,economic_source as e,source_attestation as sa
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.rows=testsources()
    def test_issuer_endpoint_and_scope(self):
        called=[];env={'ACTIONS_ID_TOKEN_REQUEST_URL':'https://fixture.actions.githubusercontent.com/_apis/run/idtoken?api-version=2.0','ACTIONS_ID_TOKEN_REQUEST_TOKEN':'fixture-secret-only'}
        def get(uri,**kw):
            self.assertIn('audience=urn%3Aalfa%3Ashadow%3Anative%3Av1%3A',uri);self.assertNotIn('fixture-secret-only',uri);called.append(1);return {'value':'fake'}
        self.assertEqual(a.issue(b'stage',env,get),'fake')
        for x in ('https://foreign.invalid/token','https://fixture.actions.githubusercontent.com@foreign.invalid/token','http://fixture.actions.githubusercontent.com/token','https://fixture.actions.githubusercontent.com/a/../b','https://fixture.actions.githubusercontent.com/token?audience=foreign'):
            with self.subTest(x=x),self.assertRaises(e.Hold):a.issue(b'stage',{**env,'ACTIONS_ID_TOKEN_REQUEST_URL':x},get)
        self.assertEqual(called,[1])
    def test_no_duplicate_local_stage_and_no_symlinks(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'RUNNER_TEMP':td,'GITHUB_WORKSPACE':'/tmp/unrelated-repo'}):
            a.save_once(b'first');self.assertEqual(a.load_stage(),b'first')
            fn=Path(td)/'alfa-native-economic-v1'/'native-stage';self.assertEqual(fn.stat().st_mode&0o777,0o600)
            with self.assertRaises(FileExistsError):a.save_once(b'second')
            fn.chmod(0o644)
            with self.assertRaises(e.Hold):a.load_stage()
            fn.unlink();fn.symlink_to('/dev/null')
            with self.assertRaises(OSError):a.load_stage()
    def test_predecessor_confirmation_required_after_realistic_in_progress_writer(self):
        stage,raw,s,tok=self.rows[0];p=seed();s={**s,'run_completed_success':False,'job':1234}
        with self.assertRaises(e.Hold):e.source_record(stage,raw,s,tok,audited_build=build,attest=verify)
        v=e.source_record(stage,raw,s,tok,audited_build=build,attest=verify,phase='postpersist-provisional')
        p=e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=v,source=s)
        self.assertIn('PROVISIONAL',p['source_confirmation']);ps=e.digest(e.encoded(p))
        st,raw2,s2,tok2=self.rows[1];v2=e.source_record(st,raw2,s2,tok2,audited_build=build,attest=verify)
        with self.assertRaisesRegex(e.Hold,'HOLD_PREVIOUS_RUN_UNCONFIRMED'):e.advance_abc(p,expected_prior_sha256=ps,verified_stage=v2,source=s2)
        r={'id':711,'event':'workflow_dispatch','run_attempt':1,'head_sha':build,'head_branch':'main','path':'.github/workflows/alfa-paper.yml','repository':{'id':1503999681},'head_repository':{'id':1503999681},'status':'completed','conclusion':'success'}
        step={'name':'Persist only after a successful, explicitly requested cycle','status':'completed','conclusion':'success'}
        j={'id':1234,'name':'paper','run_id':711,'run_attempt':1,'head_sha':build,'status':'completed','conclusion':'success','steps':[step]};c={'sha':s['commit'],'parents':[{'sha':s['parent']}]}
        with self.assertRaisesRegex(e.Hold,'HOLD_PREDECESSOR_NATIVE_RESULT'):e.confirm_predecessor(p,r,{**j,'conclusion':'cancelled'},c,expected_prior_sha256=ps)
        evidence=e.confirm_predecessor(p,r,j,c,expected_prior_sha256=ps)
        q=e.advance_abc(p,expected_prior_sha256=ps,verified_stage=v2,source=s2,previous_confirmation=evidence);self.assertEqual(q['ordinal'],2)
    def test_memory_counter_gap_holds_even_when_git_parent_matches(self):
        st,raw,s,tok=self.rows[0];p=seed();v=e.source_record(st,raw,s,tok,audited_build=build,attest=verify);p=e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=v,source=s)
        st,raw,s,tok=self.rows[1];s={**s,'lifetime':[s['lifetime'][0],s['lifetime'][1]+1]};v=e.source_record(st,raw,s,tok,audited_build=build,attest=verify)
        with self.assertRaisesRegex(e.Hold,'HOLD_LIFETIME_CURSOR'):e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=v,source=s)
    def test_acquisition_failure_never_reruns_primary(self):
        from contextlib import contextmanager
        @contextmanager
        def bad():raise ValueError('synthetic');yield []
        count=[]
        def runner():count.append(1);return {'primary':'untouched'}
        c=e.capture_one(runner,(),{},ident(1),feed_context=bad);self.assertIsNone(c.stage);self.assertEqual(c.primary,{'primary':'untouched'});self.assertEqual(count,[1])
    def test_wrong_source_header_type_refused(self):
        st,raw,s,tok=self.rows[0];v=e.source_record(st,raw,s,tok,audited_build=build,attest=verify)
        with self.assertRaisesRegex(e.Hold,'HOLD_CHANGED_SOURCE'):e.advance_abc(seed(),expected_prior_sha256=e.digest(e.encoded(seed())),verified_stage=v,source={**s,'job':9})
    def test_legacy_subject_refused_even_with_matching_names(self):
        st,raw,s,_=self.rows[0];bad=issue(e.digest(st),711,sub='repo:'+e.REPO+':environment:'+sa.ENV)
        with self.assertRaises(sa.Invalid):e.source_record(st,raw,s,bad,audited_build=build,attest=verify)
if __name__=='__main__':unittest.main()

