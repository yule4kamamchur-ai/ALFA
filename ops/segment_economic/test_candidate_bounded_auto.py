"""Focused AUTO boundary fixtures. No live GitHub or scanner."""
import builtins,json,tempfile,unittest,sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_bounded_auto as a
import candidate_bounded_verify as v
from test_candidate_bounded_pilot import scenario,NOW,BUILD
from test_candidate_bounded_reader import lane,rawrun,rawjob,log,TOKEN

def setup(k=0):
    x=scenario(k);permit=x[0];permit.update(mode=p.AUTO,verifier_path=v.AUTO_VERIFY_PATH)
    scope=p.h([p.VERSION,'permit',permit]);previous=permit['genesis_ack']
    for item in x[4]:
        t=item['tip'];ver=item['verifier']
        ver.update(path=v.AUTO_VERIFY_PATH,event='workflow_run',auto_source_run=t['source_run'],
                   auto_source_number=t['source_number'])
        item['log']=p.ack_line(scope,previous,t)
        previous=p.ack_value(scope,previous,t)
    x[1]=scope
    env=lane(permit,scope,x[2][0]['id'],x[2][0]['number'])
    env.update(ALFA_CANDIDATE_AUTO_MODE='true',ALFA_CANDIDATE_AUTO_APPROVED_BUILD=BUILD)
    return x,env

class Public:
    def __init__(self,x):
        self.x=x;self.sources=[y['source_listing'][0] for y in x[4]]+x[2]
        self.verifiers=[y['verifier'] for y in x[4]]
    def run(self,id,**kw):
        pool=self.sources+self.verifiers+[self.x[3]['reader'],self.x[3]['source']]
        match=[row for row in pool if row['id']==id]
        p.need(len(match)==1);return match[0]
    def listing(self,wf,start,**kw):
        return self.sources if wf==p.WORKFLOW else self.verifiers
    def checked_number(self,rows,number):
        match=[row for row in rows if row['number']==number]
        p.need(len(match)==1);p.exact(self.run(match[0]['id']),match[0]);return match
    def verifier(self,row,step):
        item=next(y for y in self.x[4] if y['verifier']['id']==row['id'])
        return item['job'],item['log'],r.parse_json(item['log'][len(p.ACK_PREFIX):])

class Test(unittest.TestCase):
    def test_exact_auto_verifier_event_actor_and_source(self):
        x,_=setup(1);vr=x[4][0]['verifier']
        p.verifier_run(vr,x[0],completed=True,source_run=100,source_number=2900)
        for k,value in [('event','workflow_dispatch'),('actor',1),('trigger',1),('attempt',2),
                        ('auto_source_run',999),('auto_source_number',2901)]:
            with self.subTest(k=k),self.assertRaises(p.Hold):
                p.verifier_run({**vr,k:value},x[0],completed=True,source_run=100,source_number=2900)
    def test_auto_title_identity(self):
        x,_=setup(1);vr=x[4][0]['verifier'];raw=rawrun(vr)
        raw['display_title']='ALFA_AUTO_SOURCE_100_2900'
        self.assertEqual(r.normalize_run(raw,auto=True),vr)
        raw['display_title']='arbitrary'
        with self.assertRaises(p.Hold):r.normalize_run(raw,auto=True)
    def test_outside_run_only_ignored_with_provider_identity(self):
        x,_=setup(1);public=Public(x)
        outside={**public.sources[-1],'id':999,'number':2909}
        public.sources.append(outside)
        other={**public.verifiers[0],'id':998,'auto_source_run':999,'auto_source_number':2909}
        public.verifiers.append(other)
        ss,vv=r.scoped_listings(public,x[0],x[3]['reader']['updated'])
        self.assertEqual({row['id'] for row in ss},{100,101})
        self.assertEqual(len(vv),1)
        other['auto_source_number']=2910
        with self.assertRaises(p.Hold):r.scoped_listings(public,x[0],x[3]['reader']['updated'])
    def test_auto_gate_uses_existing_chain(self):
        x,_=setup(1)
        result=p.plan(*x)
        self.assertEqual(result['ordinal'],3)
        x[4][0]['verifier']['event']='workflow_dispatch'
        with self.assertRaises(p.Hold):p.plan(*x)
    def test_preflight_first_and_successor(self):
        for k in (0,1,2):
            with self.subTest(k=k):
                x,env=setup(k);public=Public(x)
                mark=a.preflight_evidence(env,public,NOW)
                self.assertEqual(mark['number'],2900+k)
    def test_preflight_missing_late_or_duplicate_ack(self):
        x,env=setup(1);public=Public(x)
        prior=public.verifiers.pop()
        with self.assertRaises(p.Hold):a.preflight_evidence(env,public,NOW)
        public.verifiers=[{**prior,'created':x[2][0]['created']+1}]
        with self.assertRaises(p.Hold):a.preflight_evidence(env,public,NOW)
        public.verifiers=[prior,{**prior,'id':999}]
        with self.assertRaises(p.Hold):a.preflight_evidence(env,public,NOW)
    def test_preflight_cap_future_collision(self):
        x,env=setup();public=Public(x)
        public.sources.append({**public.sources[0],'id':999,'number':2901})
        with self.assertRaises(p.Hold):a.preflight_evidence(env,public,NOW)
        with self.assertRaises(p.Hold):a.preflight_evidence({**env,'GITHUB_RUN_NUMBER':'2903'},public,NOW)
    def test_primary_only_once_when_no_permission_or_marker(self):
        called=[]
        for ready in (False,True):
            called.clear()
            def runner(root):called.append(root)
            with patch.object(a,'marker_read',side_effect=p.Hold('no marker')):
                self.assertEqual(a.capture_once('ROOT',runner,None,None,None,ready,{}),'PRIMARY_ONLY_AUTO_HOLD')
            self.assertEqual(called,['ROOT'])
    def test_capture_stage_failure_never_retries_primary(self):
        called=[];mark=dict(scope='a'*64,run=100,number=2900,build=BUILD)
        env={'GITHUB_RUN_NUMBER':'2900','ALFA_CANDIDATE_AUTO_APPROVED_BUILD':BUILD,a.AUTO_CAPTURE:'true'}
        def runner(root):called.append(root)
        def observer(run,args,kw,ident):
            run(*args,**kw);return NS(stage=b'fixture')
        with patch.object(a,'marker_read',return_value=mark):
            result=a.capture_once('ROOT',runner,observer,lambda:dict(run=100,build=BUILD),
                                  lambda stage:(_ for _ in ()).throw(ValueError('save fail')),True,env)
        self.assertEqual(result,'PRIMARY_COMMITTED_AUTO_STAGE_UNAVAILABLE');self.assertEqual(called,['ROOT'])
    def test_primary_exception_not_retried(self):
        calls=[];mark=dict(scope='a'*64,run=100,number=2900,build=BUILD)
        env={'GITHUB_RUN_NUMBER':'2900','ALFA_CANDIDATE_AUTO_APPROVED_BUILD':BUILD,a.AUTO_CAPTURE:'true'}
        def runner(root):calls.append(root);raise RuntimeError('primary')
        with patch.object(a,'marker_read',return_value=mark),self.assertRaises(RuntimeError):
            a.capture_once('ROOT',runner,lambda run,args,kw,ident:run(*args,**kw),
                           lambda:dict(run=100,build=BUILD),None,True,env)
        self.assertEqual(calls,['ROOT'])
    def test_scan_optional_import_failure_invokes_primary_once(self):
        calls=[]
        real_import=builtins.__import__
        def import_fail(name,*args,**kwargs):
            if name=='ordinary_source':raise ImportError('optional source unavailable')
            return real_import(name,*args,**kwargs)
        with tempfile.TemporaryDirectory() as td,patch.dict(sys.modules,{'alfa_runtime':NS(run_one=lambda root:calls.append(root))}),patch.object(builtins,'__import__',side_effect=import_fail):
            result=a.scan({'RUNNER_TEMP':td,a.AUTO_CAPTURE:'true'})
        self.assertEqual(result,'PRIMARY_ONLY_AUTO_HOLD')
        self.assertEqual(calls,[Path(td)/'alfa-private'/'.alfa-state'])
    def test_marker_scope_readback(self):
        with tempfile.TemporaryDirectory() as td:
            env={'RUNNER_TEMP':td};mark=dict(scope='a'*64,run=100,number=2900,build=BUILD)
            a.marker_write(env,mark);self.assertEqual(a.marker_read(env),mark)
            with self.assertRaises(FileExistsError):a.marker_write(env,mark)
            a.permit_path(env).chmod(0o644)
            with self.assertRaises(p.Hold):a.marker_read(env)
    def test_auto_masked_writer_requires_both_exact_markers(self):
        source=dict(job=555,run=100,build=BUILD)
        job=dict(id=555,run_id=100,attempt=1,build=BUILD,name='paper',status='completed',conclusion='success',
                 started=NOW-20,completed=NOW-5,steps=[
                    dict(name=r.AUTO_WRITER_STEP,status='completed',conclusion='success'),
                    dict(name=r.AUTO_OUTCOME_STEP,status='completed',conclusion='success')])
        data=log(r.WRITER_MARKER,NOW-10)+log(r.AUTO_OUTCOME_MARKER,NOW-9)
        def http(url,headers,limit):
            if url.startswith(r.API):return 302,{'Location':'https://fixture.actions.githubusercontent.com/log'},b''
            return 200,{},data.encode()
        public=r.Public(TOKEN,lambda *args,**kw:rawjob(job),http=http)
        public.writer_completed(source,auto=True)
        data=log(r.WRITER_MARKER,NOW-10)
        with self.assertRaises(p.Hold):public.writer_completed(source,auto=True)
        self.assertNotEqual(a.outcome({'AUTO_WRITER_OUTCOME':'failure'}),r.AUTO_OUTCOME_MARKER)
        self.assertEqual(a.outcome({'AUTO_WRITER_OUTCOME':'success'}),r.AUTO_OUTCOME_MARKER)
    def test_workflow_run_payload_independent_source(self):
        x,_=setup(1);source=x[4][0]['source_listing'][0]
        payload=dict(action='completed',repository=dict(id=p.REPO),workflow_run=rawrun(source))
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'event.json';path.write_text(json.dumps(payload))
            env={'GITHUB_EVENT_PATH':str(path)};public=NS(run=lambda id:source)
            self.assertEqual(v.auto_event_source(env,x[0],public),source)
            payload['workflow_run']['actor']['id']=123;path.write_text(json.dumps(payload))
            with self.assertRaises(p.Hold):v.auto_event_source(env,x[0],public)
            payload['workflow_run']['actor']['id']=p.OWNER;path.write_text(json.dumps(payload))
            public.run=lambda id:{**source,'attempt':2}
            with self.assertRaises(p.Hold):v.auto_event_source(env,x[0],public)
    def test_off_workflow_isolation(self):
        base=Path(__file__).resolve().parents[2]/'.github/workflows'
        paper=(base/'alfa-paper.yml').read_text()
        verify=(base/'alfa-candidate-bounded-auto-verify.yml').read_text()
        self.assertIn('timeout 12s python3',paper)
        self.assertIn("steps.auto_permit.outcome == 'success'",paper)
        self.assertIn("steps.auto_writer.outcome",paper)
        self.assertEqual(paper.count('candidate_bounded_auto.py scan'),1)
        self.assertEqual(paper.count('ops/segment_economic/scan_once.py'),1)
        self.assertIn('workflow_run:',verify)
        self.assertIn("types: [completed]",verify)
        self.assertIn("permission-contents: read",verify)
        self.assertNotIn('permission-contents: write',verify)
        self.assertNotIn('download-artifact',verify)
        self.assertNotIn('schedule:',verify)
        self.assertNotIn('workflow_dispatch:',verify)
if __name__=='__main__':unittest.main()
