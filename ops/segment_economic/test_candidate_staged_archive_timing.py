"""Offline mocks; existing unittest discover -p test_*.py picks this up.
No network, real credentials, workflow, artifacts, or private data.
"""
import unittest
from unittest.mock import patch
import candidate_staged_archive_timing as lane
import candidate_staged_archive_timing_harness as h

START='2026-12-24T10:00:00Z'
OLDER='2026-12-24T09:00:00Z'
OLDEST='2026-12-24T08:00:00Z'
ROTATED='2026-12-24T09:30:00Z'

class ArchiveControlTests(unittest.TestCase):
    def setUp(self):
        self.build='a'*40;self.own=123
        self.env={'GITHUB_SHA':self.build,'GITHUB_RUN_ID':str(self.own),
          'ALFA_CONTROL_READ_TOKEN':'CONTROL_MOCK_TOKEN','PUBLIC_SOURCE_READ_TOKEN':'PUBLIC_MOCK_TOKEN',
          'PRIVATE_WITNESS_TOKEN':'PRIVATE_MOCK_TOKEN'}
        self.mode={};self.calls=[]
    def fixture(self,url,**kwargs):
        self.assertTrue(url.startswith(lane.API));self.assertEqual(set(kwargs),{'headers'})
        path=url[len(lane.API):];self.calls.append(path)
        auth=kwargs['headers']['Authorization']
        if path=='':return dict(id=1503999681,full_name=lane.REPO,private=False,archived=False)
        if path=='/git/ref/heads/main':return {'ref':'refs/heads/main','object':{'type':'commit','sha':self.build}}
        if path==f'/actions/runs/{self.own}':
            self.assertEqual(auth,'Bearer '+self.env['PUBLIC_SOURCE_READ_TOKEN'])
            return dict(id=self.own,run_number=99,head_sha=self.build,workflow_id=lane.WORKFLOW,
              path='.github/workflows/alfa-private-economic.yml',run_attempt=1,event='workflow_dispatch',
              head_branch='main',status='in_progress',conclusion=None,
              repository={'id':1503999681},head_repository={'id':1503999681},
              actor={'id':self.mode.get('actor',286479969)},triggering_actor={'id':286479969},
              created_at=OLDEST,updated_at=START)
        if path==f'/actions/runs/{self.own}/attempts/1/jobs?per_page=100':
            self.assertEqual(auth,'Bearer '+self.env['PUBLIC_SOURCE_READ_TOKEN'])
            return dict(total_count=1,jobs=[dict(id=789,run_id=self.own,run_attempt=1,head_sha=self.build,
              name='archive_readonly_timing',status='in_progress',conclusion=None,started_at=START)])
        if '/variables/' in path:
            self.assertEqual(auth,'Bearer '+self.env['ALFA_CONTROL_READ_TOKEN'])
            name=path.rsplit('/',1)[1];value=h.CONTROL_DISABLED[name]
            if self.mode.get('error') and '/environments/' in path:raise RuntimeError(self.mode['error'])
            if self.mode.get('override') and '/environments/' in path and name=='ALFA_CANDIDATE_AUTO_ENABLED':value='true'
            if self.mode.get('manual') and name=='ALFA_CANDIDATE_ONLY_APPROVED_BUILD':value=self.build
            updated=ROTATED if self.mode.get('variable_rotated') and name=='ALFA_STAGED_PREFILTER' else OLDER
            return dict(name=name,value=value,created_at=OLDEST,updated_at=updated)
        if '/secrets/' in path:
            self.assertEqual(auth,'Bearer '+self.env['ALFA_CONTROL_READ_TOKEN'])
            self.assertTrue(path.startswith('/environments/'+lane.ENVIRONMENT+'/secrets/'))
            name=path.rsplit('/',1)[1];self.assertIn(name,lane.METADATA_KEYS)
            if self.mode.get('secret_missing'):raise RuntimeError('404')
            update=START if self.mode.get('same_second') else ROTATED if self.mode.get('secret_rotated') else OLDER
            return dict(name=name,created_at=OLDEST,updated_at=update)
        self.assertTrue(path.startswith('/actions/runs?'))
        self.assertEqual(auth,'Bearer '+self.env['PUBLIC_SOURCE_READ_TOKEN'])
        status=path.split('status=')[1].split('&')[0];rows=[]
        if status=='in_progress':
            rows.append(dict(id=self.own,workflow_id=lane.WORKFLOW,event='workflow_dispatch',head_sha=self.build,run_attempt=1,status=status))
            if self.mode.get('active'):rows.append(dict(id=456,workflow_id=999999,event='workflow_run',status=status))
        return dict(total_count=len(rows),workflow_runs=rows)
    def run_with(self,fn):
        with patch.object(lane.src,'once',side_effect=self.fixture),patch.object(lane.cv,'verify_lane'),patch.object(lane.st,'read_barrier',side_effect=lambda checks:[f() for f in checks]),patch.object(lane.permit_snapshot,'validate_expired_job_start_permits',return_value={'status':'PROTECTED_JOB_START_ALL_THREE_EXPIRED','current_scope_authority':'UNKNOWN'}) as validator:
            return fn(validator)
    def test_scope_version_sample_not_atomic(self):
        def run(v):
            c=lane.ControlPlane(self.env);s=c.snapshot();v.assert_called_once_with(self.env,lane.utc(START))
            self.assertEqual(s['repo_flags'],h.CONTROL_DISABLED);self.assertEqual(s['protected_flags'],h.CONTROL_DISABLED)
            self.assertEqual(s['active_other_workflow_runs'],0);self.assertEqual(s['scope_authority'],'SAMPLED_PROTECTED_JOB_CONTEXT')
            h.require_authoritative_off(lambda:s,{'GITHUB_SHA':self.build},s['observed_ms'])
            self.assertEqual(c.snapshot()['scope_authority'],'SAMPLED_PROTECTED_JOB_CONTEXT')
            self.assertEqual(sum('/secrets/' in x for x in self.calls),3*len(lane.METADATA_KEYS))
            self.assertFalse(any('CONTROL_MOCK' in x for x in self.calls))
        self.run_with(run)
    def test_metadata_missing_same_second_wrong_actor(self):
        for kind,val in [('secret_missing',True),('same_second',True),('actor',1)]:
            self.mode={kind:val}
            with self.assertRaises(lane.LaneHold) as err:self.run_with(lambda _:lane.ControlPlane(self.env))
            self.assertEqual(err.exception.phase,'METADATA_AUTHORITY')
            self.assertEqual(str(err.exception),'HOLD_ARCHIVE_READONLY_TIMING')
    def test_pre_post_rotation_rejected_even_if_flag_value_same(self):
        for key in ('variable_rotated','secret_rotated'):
            self.mode={}
            def run(_):
                c=lane.ControlPlane(self.env);c.snapshot()
                self.mode[key]=True
                with self.assertRaises(Exception):c.snapshot()
            self.run_with(run)
    def test_environment_override_and_manual_and_active(self):
        for key in ('override','manual','active'):
            self.mode={key:True}
            def run(_):
                c=lane.ControlPlane(self.env);s=c.snapshot()
                with self.assertRaises(RuntimeError):h.require_authoritative_off(lambda:s,{'GITHUB_SHA':self.build},s['observed_ms'])
            self.run_with(run)
    def test_permission_or_absence_never_off(self):
        for reason in ('403','404','transport'):
            self.mode={'error':reason}
            with self.assertRaises(RuntimeError):self.run_with(lambda _:lane.ControlPlane(self.env).snapshot())
    def test_current_permit_unknown_never_bound(self):
        def run(v):
            v.return_value={'status':'HOLD_PERMIT_SNAPSHOT_UNKNOWN','current_scope_authority':'UNKNOWN'}
            with self.assertRaises(lane.LaneHold) as err:lane.ControlPlane(self.env)
            self.assertEqual(err.exception.phase,'PERMIT_SNAPSHOT')
            self.assertEqual(str(err.exception),'HOLD_ARCHIVE_READONLY_TIMING')
        self.run_with(run)
    def test_duplicate_non_skipped_terminal(self):
        class Public:
            def listing(self,*args):return [{'id':123,'event':'workflow_dispatch'},{'id':122,'event':'workflow_dispatch'}]
            def get(self,path):
                if path!='/actions/runs/122/attempts/1/jobs?per_page=100':raise AssertionError('unexpected GET')
                return dict(total_count=1,jobs=[dict(name='archive_readonly_timing',conclusion='failure')])
        with self.assertRaises(Exception):lane.unique_readonly_benchmark({'GITHUB_RUN_ID':'123'},Public())
    def test_public_hold_phase_is_allowlisted_no_exception_data(self):
        import io,contextlib,os,json
        for error,expected in ((lane.LaneHold('METADATA_AUTHORITY'),'METADATA_AUTHORITY'),
                  (lane.LaneHold('secret-should-not-appear'),'LANE_GUARD'),
                  (RuntimeError('secret-should-not-appear'),'LANE_GUARD')):
            with patch.dict(os.environ,{'GITHUB_JOB':'archive_readonly_timing'},clear=False),patch.object(lane.cv,'verify_lane'),patch.object(lane,'ControlPlane',side_effect=error):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):self.assertEqual(lane.main(),2)
                self.assertEqual(json.loads(out.getvalue()),{'status':'HOLD_ARCHIVE_READONLY_TIMING','phase':expected,'full_chain_65s_proven':False})
                self.assertNotIn('secret-should-not-appear',out.getvalue())
    def test_prior_skipped_not_counted(self):
        class Public:
            def listing(self,*args):return [{'id':123,'event':'workflow_dispatch'},{'id':122,'event':'workflow_dispatch'}]
            def get(self,path):return dict(total_count=1,jobs=[dict(name='archive_readonly_timing',conclusion='skipped')])
        lane.unique_readonly_benchmark({'GITHUB_RUN_ID':'123'},Public())

if __name__=='__main__':unittest.main()
