"""Generated OFF-only stage custody/adapter fixtures. No provider/credential IO.
Native source decision schema is already covered in its existing tests; this
module mocks ONLY that validation seam to exercise the source transport codec.
"""
import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_staged_pilot as s
import candidate_staged_source as stage
import candidate_staged_adapter as adapter
from test_candidate_staged_pilot import fixture,oid
from test_candidate_bounded_reader import rawrun
from test_candidate_bounded_integration import Host as OldHost,Git as OldGit,H,PIN


class Git(OldGit):
    clock=staticmethod(lambda:0)
    deadline=100


def source_fixture():
    f=fixture();row=f['stages'][0];run=deepcopy(row['source']);run.update(status='in_progress',conclusion=None)
    now=run['created']+40;run['updated']=now
    st=b'public synthetic state';mem=b'public synthetic memory'
    source=dict(repo_id=p.REPO,ref=stage.e.SOURCE,run=run['id'],run_attempt=1,build=run['build'],
                commit=row['manifest']['source'],parent=f['genesis']['tip']['source'],
                git_blob=stage.a.git_blob(st),bytes_sha256=stage.e.digest(st),memory_blob=stage.a.git_blob(mem),
                lifetime=[100,200],run_completed_success=False,persisted_exact_commit=True,job=row['writer']['id'])
    ident=dict(repo_id=p.REPO,repo=r.REPO,ref='refs/heads/main',workflow=r.REPO+'/'+p.PATH+'@refs/heads/main',
               build=run['build'],run=run['id'],attempt=1)
    native=dict(kind=stage.e.KIND,ident=ident,ts=(run['created']+10)*1000+123,profile_sha256=oid(800),
                public_state_sha256=oid(801),frame=[],decisions={},d_typed_inputs=None,market_provenance=None)
    frame=stage.e.VerifiedFrame(stage.e.encoded(native),stage.e.digest(stage.e.encoded(source)),False)
    return f,run,now,source,frame,st,mem


class Host(OldHost):
    def __init__(self,f,run,now,source):
        super().__init__(dict(build=run['build']),source,f['genesis']['tip']['head'])
        self.reader=Git();self.wall=lambda:now;self.run=run
        self.verify_original=lambda:None
        self.verify_old=lambda:(_ for _ in ()).throw(AssertionError('no old archive walk during stage'))
    def _get(self,path,token):return rawrun(self.run)


def cas_fixture():
    f,run,now,source,frame,st,mem=source_fixture()
    host=Host(f,run,now,source)
    public=NS(listing=lambda wf,start:[run],checked_number=lambda rows,num:[x for x in rows if x['number']==num])
    return f,run,now,source,frame,st,mem,host,public


class Test(unittest.TestCase):
    def do(self,x):
        f,run,now,source,frame,st,mem,host,public=x
        return stage.stage_commit_once(host,H,f['permit'],f['digest'],frame,source,st,mem,PIN,
                                       f['genesis']['tip'],public,run['number'])

    def test_stage_two_files_and_readback_corruption(self):
        f,run,now,source,frame,st,mem=source_fixture()
        with patch.object(stage,'validate_stage_v2',return_value=None):
            m,files=stage.build_stage(f['permit'],f['digest'],run,frame,source,st,mem,now)
            self.assertEqual(len(files),2)
            self.assertEqual(m['memory_sha256'],stage.e.digest(mem))
            self.assertEqual(m['known'],run['created']+10)
            g=Git();head=oid(901,40);parent=f['genesis']['tip']['head']
            g.add(head,parent,files)
            m2,receipt,actual=stage.read_stage(g,head,parent,f['digest'],2)
            self.assertEqual((m2,actual),(m,files));self.assertIsNone(receipt['financial_results'])
            with self.assertRaises(p.Hold):stage.read_stage(g,head,oid(999,40),f['digest'],2)
            path=[k for k in files if k.endswith('.gz')][0]
            g.leaves[head,path]=(r.blob(b'altered'),b'altered')
            with self.assertRaises(p.Hold):stage.read_stage(g,head,parent,f['digest'],2)

    def test_native_ms_explicit_normalization_and_raw_preserved(self):
        f,run,now,source,frame,st,mem=source_fixture()
        with patch.object(stage,'validate_stage_v2',return_value=None):
            m,files=stage.build_stage(f['permit'],f['digest'],run,frame,source,st,mem,now)
            rec=stage.a.unzip(next(b for k,b in files.items() if k.endswith('.gz')),stage.a.MAX_RECEIPT)
            self.assertEqual(m['known'],run['created']+10)
            self.assertEqual(rec['ordinary_native_stage']['ts'],(run['created']+10)*1000+123)
            native=deepcopy(rec['ordinary_native_stage'])
            for wrong in (run['created']+10,True,(run['created']+10)*1000.0):
                native['ts']=wrong
                altered=stage.e.VerifiedFrame(stage.e.encoded(native),frame.source_sha256,False)
                with self.assertRaises(p.Hold):
                    stage.build_stage(f['permit'],f['digest'],run,altered,source,st,mem,now)

    def test_stage_source_binding_and_memory_hash(self):
        f,run,now,source,frame,st,mem=source_fixture()
        with patch.object(stage,'validate_stage_v2',return_value=None):
            for wrong in (b'wrong',b''):
                with self.assertRaises(p.Hold):
                    stage.build_stage(f['permit'],f['digest'],run,frame,source,st,wrong,now)
            changed={**source,'job':999}
            with self.assertRaises(p.Hold):
                stage.build_stage(f['permit'],f['digest'],run,frame,changed,st,mem,now)
            m,files=stage.build_stage(f['permit'],f['digest'],run,frame,source,st,mem,now)
            rec=stage.a.unzip(next(b for k,b in files.items() if k.endswith('.gz')),stage.a.MAX_RECEIPT)
            cv=NS(completed_source=lambda *a,**kw:(frame,source))
            stage.completed_material(cv,{},run,m,rec,memory_reader=lambda _:mem)
            with self.assertRaises(p.Hold):
                stage.completed_material(cv,{},run,m,rec,memory_reader=lambda _:b'altered')

    def test_stage_cas_create_only_and_no_retry(self):
        with patch.object(stage,'validate_stage_v2',return_value=None):
            x=cas_fixture();f,run,*_,host,public=x
            marker=self.do(x);self.assertTrue(marker.startswith(s.STAGE_MARK))
            self.assertEqual([c[0] for c in host.calls],['create','create','create','cas'])
            pub,priv,ref=stage.stage_refs(f['digest'],2,run['number'])
            self.assertEqual(host.refs[H.PRIVATE,PIN.ref()],f['genesis']['tip']['head'])
            self.assertEqual(host.refs[H.PRIVATE,priv],f['genesis']['tip']['head'])
            self.assertEqual(host.refs[H.PRIVATE,ref],'b'*40)
            with self.assertRaises(p.Hold):self.do(x)
            self.assertEqual(len(host.calls),4)
            x=cas_fixture();host=x[-2];host.lose_reservation=True
            with self.assertRaises(p.Hold):self.do(x)
            with self.assertRaises(p.Hold):self.do(x)
            self.assertEqual([c[0] for c in host.calls],['create'])
            x=cas_fixture();host=x[-2];host.graphql_mode='failure'
            with self.assertRaises(p.Hold):self.do(x)
            with self.assertRaises(p.Hold):self.do(x)
            self.assertEqual([c[0] for c in host.calls],['create','create','create','cas'])

    def test_stage_marker_timestamp_not_echo_or_duplicate(self):
        prefix=s.STAGE_MARK;seal=oid(501);job={'started':100,'completed':120}
        good='1970-01-01T00:01:50Z '+prefix+seal
        self.assertEqual(stage.marker_from_log(good,prefix,seal,job),(prefix+seal,110))
        for bad in (good+'\n'+good,good+' extra','1970-01-01T00:02:01Z '+prefix+seal,'echo '+prefix+seal):
            with self.assertRaises(p.Hold):stage.marker_from_log(bad,prefix,seal,job)

    def test_sealer_entrypoint_resolves_stage_and_pre_mint_shape(self):
        f=fixture();row=f['stages'][0];source=row['source'];j=row['writer'];g=NS(clock=lambda:0,deadline=100)
        # Use isolated in-process port mocks. A real adapter may only receive
        # these values from protected workflow context and authenticated APIs.
        rawrun_job=dict(id=j['id'],run_id=j['run_id'],run_attempt=j['attempt'],head_sha=j['build'],
             name=j['name'],status=j['status'],conclusion=j['conclusion'],
             started_at='1970-01-01T00:00:01Z',completed_at='1970-01-01T00:00:02Z',steps=j['steps'])
        public=NS(get=lambda *_:dict(total_count=1,jobs=[rawrun_job]),job=lambda _:j)
        env={r.READ_ENV:'true','PUBLIC_SOURCE_READ_TOKEN':'fixture-token'}
        port=(f['permit'],f['digest'],9999,10)
        with patch.object(adapter,'lane',return_value=port),patch.object(adapter,'sealer_source',return_value=source),             patch.object(r,'Public',return_value=public),patch.object(r,'normalize_job',return_value=j),             patch.object(adapter.time,'time',return_value=f['now']),             patch.object(r,'read_genesis',return_value=(f['genesis'],g,NS(),lambda:(g,lambda:None))),             patch.object(stage,'independent_stage_readback',return_value=dict(seal_commitment=row['seal_commitment'])):
            self.assertEqual(adapter.seal_stage(env),s.SEAL_MARK+row['seal_commitment'])
            import datetime
            stamp=datetime.datetime.fromtimestamp(row['writer_marker_ts'],datetime.timezone.utc).isoformat().replace('+00:00','Z')
            with patch.object(r,'download_log',return_value=stamp+' '+row['writer_log']):
                self.assertEqual(adapter.sealer_preflight(env),'STAGED_SEALER_PREFLIGHT_ELIGIBLE')
            with patch.object(r,'download_log',return_value='masked writer outcome, no opaque marker'):
                with self.assertRaises(p.Hold):adapter.sealer_preflight(env)

    def test_capture_fallback_once_no_retry_after_primary(self):
        calls=[];runner=lambda state:calls.append(state)
        env={adapter.BUILD:'a'*40,adapter.CAPTURE:'true','GITHUB_RUN_NUMBER':'4000'}
        ident={'run':1,'build':'a'*40}
        def observer(fn,args,kw,identity):
            fn(*args,**kw);return NS(stage=b'private fixture')
        def save(_):raise ValueError('local private failure')
        with patch.object(adapter,'read_marker',side_effect=OSError):
            self.assertEqual(adapter.capture_once('root',runner,observer,lambda:ident,save,True,env,output=lambda *x:None),
                             'PRIMARY_ONLY_STAGED_HOLD')
        self.assertEqual(calls,['root']);calls.clear()
        mark=dict(scope=oid(1),run=1,number=4000,build='a'*40)
        with patch.object(adapter,'read_marker',return_value=mark):
            self.assertEqual(adapter.capture_once('root',runner,observer,lambda:ident,save,True,env,output=lambda *x:None),
                             'PRIMARY_COMMITTED_STAGED_UNAVAILABLE')
        self.assertEqual(calls,['root']);calls.clear()
        def failing(state):calls.append(state);raise RuntimeError('primary')
        with patch.object(adapter,'read_marker',return_value=mark),self.assertRaises(RuntimeError):
            adapter.capture_once('root',failing,observer,lambda:ident,save,True,env,output=lambda *x:None)
        self.assertEqual(calls,['root'])

if __name__=='__main__':unittest.main()
