"""Regression for ordinal3/4 active-provider job clock, no real network.
Completed-job parser remains strictly complete; active reader uses an exact
separate schema and actual source persist/active stage step.
"""
import datetime as dt
import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_staged_pilot as s
import candidate_staged_source as stage
from test_candidate_staged_pilot import fixture,oid
from test_candidate_staged_source import Host


def iso(sec):return dt.datetime.fromtimestamp(sec,dt.timezone.utc).isoformat().replace('+00:00','Z')


def stage_fixture(index):
    f=fixture();row=f['stages'][index];run=deepcopy(row['source'])
    now=run['created']+40;run.update(status='in_progress',conclusion=None,updated=now)
    st=('public fixture state '+str(index)).encode();mem=('public fixture memory '+str(index)).encode()
    parent=f['genesis']['tip']['source'] if index==0 else f['stages'][index-1]['manifest']['source']
    source=dict(repo_id=p.REPO,ref=stage.e.SOURCE,run=run['id'],run_attempt=1,build=run['build'],
                commit=row['manifest']['source'],parent=parent,git_blob=stage.a.git_blob(st),
                bytes_sha256=stage.e.digest(st),memory_blob=stage.a.git_blob(mem),
                lifetime=[100,200+index],run_completed_success=False,persisted_exact_commit=True,job=row['writer']['id'])
    ident=dict(repo_id=p.REPO,repo=r.REPO,ref='refs/heads/main',workflow=r.REPO+'/'+p.PATH+'@refs/heads/main',
               build=run['build'],run=run['id'],attempt=1)
    native=dict(kind=stage.e.KIND,ident=ident,ts=(run['created']+10)*1000+123,profile_sha256=oid(800),
                public_state_sha256=oid(801),frame=[],decisions={},d_typed_inputs=None,market_provenance=None)
    frame=stage.e.VerifiedFrame(stage.e.encoded(native),stage.e.digest(stage.e.encoded(source)),False)
    job=dict(id=source['job'],run_id=run['id'],run_attempt=1,head_sha=run['build'],name='paper',
             status='in_progress',conclusion=None,started_at=iso(run['created']+1),completed_at=None,
             steps=[dict(name='Persist only after a successful, explicitly requested cycle',status='completed',conclusion='success'),
                    dict(name=s.STAGE_STEP,status='in_progress',conclusion=None)])
    return f,run,now,source,frame,st,mem,job


def public_job(job,detail=None,extra=None):
    rows=[deepcopy(job)]+([] if extra is None else [extra])
    def get(path):
        if '/attempts/1/jobs?' in path:return dict(total_count=len(rows),jobs=rows)
        return deepcopy(job if detail is None else detail)
    return NS(get=get)


class Test(unittest.TestCase):
    def test_old_completed_reader_red_active_exact_green(self):
        for index in (1,2):
            _,run,now,source,_,_,_,raw=stage_fixture(index)
            with self.subTest(ordinal=index+2):
                with self.assertRaises(p.Hold):r.normalize_job(raw)
                out=stage.current_source_job(public_job(raw),run,source['job'],now)
                self.assertEqual(out['status'],'in_progress')
                self.assertEqual(out['started'],run['created']+1)
                self.assertEqual(out['persist_step']['conclusion'],'success')
                self.assertNotIn('completed',out)

    def test_current_job_adverse_rejected(self):
        _,run,now,source,_,_,_,raw=stage_fixture(1)
        for key,value in (('completed_at',iso(now)),('conclusion','success'),('status','completed'),
                          ('run_attempt',2),('head_sha',oid(999,40)),('run_id',999),('id',999),
                          ('started_at',iso(now+1))):
            job={**raw,key:value}
            with self.subTest(key=key),self.assertRaises(p.Hold):
                stage.current_source_job(public_job(job),run,source['job'],now)
        bad=deepcopy(raw);bad['steps'][0]['conclusion']='failure'
        with self.assertRaises(p.Hold):stage.current_source_job(public_job(bad),run,source['job'],now)
        bad=deepcopy(raw);bad['steps'][1]['status']='queued'
        with self.assertRaises(p.Hold):stage.current_source_job(public_job(bad),run,source['job'],now)
        with self.assertRaises(p.Hold):stage.current_source_job(public_job(raw,extra=raw),run,source['job'],now)
        with self.assertRaises(p.Hold):stage.current_source_job(public_job(raw,detail={**raw,'started_at':iso(now)}),run,source['job'],now)

    def test_ordinal3_4_actual_stage_commit_path_with_prior_immutable_stages(self):
        # Generated private Git and authenticated-provider fixture ports; actual
        # stage CAS/readback code executes. Marker evidence seam is mocked only
        # to avoid provider access; completed-job normalization stays strict.
        from test_candidate_bounded_integration import H,PIN
        for index in (1,2):
            f,run,now,source,frame,state,memory,job=stage_fixture(index);scope=f['digest']
            host=Host(f,run,now,source)
            # Mock host returns same head in separate independent test cases;
            # earlier stage heads are distinct immutable fixture commits.
            completed=[];prior_evidence={}
            with patch.object(stage,'validate_stage_v2',return_value=None):
                for i in range(index):
                    _,prior_live,prior_now,prior_source,prior_frame,prior_state,prior_memory,_=stage_fixture(i)
                    manifest,files=stage.build_stage(f['permit'],scope,prior_live,prior_frame,
                                                      prior_source,prior_state,prior_memory,prior_now)
                    prev=f['stages'][i]['source'];completed.append(prev)
                    head=oid(850+i,40);origin=f['genesis']['tip']['head'];host.reader.add(head,origin,files)
                    pub,priv,ref=stage.stage_refs(scope,i+2,prev['number'])
                    host.refs[H.PUB,pub]=f['permit']['build'];host.refs[H.PRIVATE,priv]=origin;host.refs[H.PRIVATE,ref]=head
                    prior_evidence[prev['id']]=f['stages'][i]['writer']
                jobport=public_job(job)
                def writer_evidence(public,token,prior,manifest,receipt,seal,wall):
                    j=prior_evidence[prior['id']]
                    p.exact(receipt['source']['job'],j['id'])
                    return j,s.STAGE_MARK+seal,j['completed']
                public=NS(listing=lambda wf,start:completed+[run],
                          checked_number=lambda rows,num:[x for x in rows if x['number']==num],
                          get=jobport.get,
                          job=lambda jid:(_ for _ in ()).throw(AssertionError('must not use completed-job parser for active source')))
                with patch.object(stage,'writer_evidence',side_effect=writer_evidence):
                    marker=stage.stage_commit_once(host,H,f['permit'],scope,frame,source,state,memory,PIN,
                                                  f['genesis']['tip'],public,run['number'])
                self.assertTrue(marker.startswith(s.STAGE_MARK))
                self.assertEqual([c[0] for c in host.calls],['create','create','create','cas'])
                _,_,ref=stage.stage_refs(scope,index+2,run['number'])
                self.assertEqual(host.refs[H.PRIVATE,ref],'b'*40)
                self.assertEqual(host.refs[H.PRIVATE,PIN.ref()],f['genesis']['tip']['head'])

if __name__=='__main__':unittest.main()
