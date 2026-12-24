"""OFF-only writer/CAS and independent-reader integration fixtures."""
import base64,gzip,json,sys,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from pathlib import Path
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_bounded_write as w
import candidate_bounded_verify as v
from test_candidate_bounded_pilot import scenario,NOW,BUILD
from test_candidate_bounded_reader import MockGit,fixture_record,rawrun,lane

class Git(MockGit):
    def _read_checked_leaf(self,head,path,absent):
        if absent and (head,path) not in self.leaves:return None,None
        return super()._read_checked_leaf(head,path,absent)

H=NS(PUB='/repos/fixture/public',PRIVATE='/repos/fixture/private',OLD_REF='refs/heads/old',
     f=NS(FULL='fixture/private',OLD_REPO=111),Q='fixture-CAS',
     check_old=lambda pin,row:None,public_tag=lambda pin:'refs/tags/original-public')
PIN=NS(ref=lambda:'refs/heads/original',tags=lambda src:('refs/tags/original-private',))

class Host:
    def __init__(self,plan,source,old):
        self.pub='pub';self.w='write';self.r='read';self.reader=Git();self.started=False;self.expires=None
        self.wall=lambda:NOW;self.verify_old=lambda:None;self.calls=[];self.graphql_mode='success'
        self.refs={(H.PUB,'refs/heads/alfa-runtime'):source['commit'],
                   (H.PRIVATE,PIN.ref()):old,(H.PUB,H.public_tag(PIN)):p.GEN_BUILD,
                   (H.PRIVATE,PIN.tags(p.GEN_SOURCE)[0]):p.BASELINE}
        self.plan=plan
    def _scope(self,pin):p.exact(pin.build,self.plan['build']);p.exact(pin.old_head,p.BASELINE)
    def _get(self,path,token):
        a=scenario();row=a[2][0]
        return rawrun(row)
    def _ref(self,repo,ref,token):return self.refs.get((repo,ref))
    def _create(self,repo,ref,sha,token,rt):
        p.need((repo,ref) not in self.refs);self.calls.append(('create',repo,ref))
        self.refs[repo,ref]=sha
        if getattr(self,'lose_reservation',False):raise p.Hold('lost ACK')
    def _call(self,method,path,token,body,expected):
        self.calls.append(('cas',path))
        p.exact(method,'POST');p.exact(path,'/graphql')
        data=body['variables']['input'];ref='refs/heads/'+data['branch']['branchName']
        p.exact(self.refs[H.PRIVATE,ref],data['expectedHeadOid'])
        if self.graphql_mode=='failure':raise p.Hold('CAS response lost')
        old=data['expectedHeadOid'];head='b'*40
        additions={x['path']:base64.b64decode(x['contents']) for x in data['fileChanges']['additions']}
        self.reader.add(head,old,additions);self.refs[H.PRIVATE,ref]=head
        return {'data':{'createCommitOnBranch':{'clientMutationId':data['clientMutationId'],
              'ref':{'prefix':'refs/heads/','name':data['branch']['branchName'],'target':{'oid':head},
              'repository':{'databaseId':111,'nameWithOwner':H.f.FULL,'isPrivate':True}},'commit':{'oid':head}}}}

def fixture():
    a=scenario();plan=p.plan(*a);old=a[3]['tip'];g=Git()
    stage={'ident':{'run':plan['run'],'build':BUILD},'decisions':{'fixture':True}}
    source=dict(run=plan['run'],build=BUILD,commit=plan['source'],parent=plan['parent'],
                repo_id=p.REPO,ref='refs/heads/alfa-runtime',run_attempt=1,
                run_completed_success=False,persisted_exact_commit=True)
    class Frame:
        source_sha256=r.digest(p.enc(source).encode());sealed_bytes=p.enc(stage).encode()
    e=NS(VerifiedFrame=Frame,digest=r.digest,encoded=lambda x:p.enc(x).encode(),
         only_safely=json.loads,legal_identity=lambda x:True)
    arc=NS(MAX_RECEIPT=8_000_000,z=lambda x,lim:gzip.compress(p.enc(x).encode(),mtime=0))
    files=w.make_files(plan,Frame(),source,e,arc,lambda x:None)
    host=Host(plan,source,old['head'])
    return a,plan,source,files,host,old['head'],e,arc,Frame

class Test(unittest.TestCase):
    def do(self,x):
        a,plan,source,files,host,old,*_=x
        row=a[2][0];witness=dict(start=a[3]['reader']['updated'],source_listing=[row],
            verifier_listing=[],sources=[],current=row,verified={})
        public=NS(listing=lambda wf,start:[row] if wf==p.WORKFLOW else [],
                  checked_number=lambda rows,number:[x for x in rows if x['number']==number])
        return w.commit_once(host,H,a[0],plan,source,files,PIN,old,NOW,public,witness)
    def test_cas_exact_readback(self):
        x=fixture();host=x[4]
        self.assertEqual(self.do(x),'PRIVATE_BOUNDED_SOURCE_RECEIPT_WRITTEN_AWAIT_INDEPENDENT_VERIFY')
        self.assertEqual([c[0] for c in host.calls],['create','create','create','cas'])
        self.assertEqual(host.refs[H.PRIVATE,r.scope_ref(x[1]['scope'])],'b'*40)
        self.assertEqual(host.refs[H.PRIVATE,PIN.ref()],x[5])
        with self.assertRaises(p.Hold):self.do(x)
        self.assertEqual(len(host.calls),4)
    def test_fresh_witness_before_reserve_and_cas(self):
        x=fixture()
        real=r.revalidate_witness;count=[]
        def check(*args):
            count.append(len(x[4].calls))
            real(*args)
            if len(count)==2:raise p.Hold('late verifier drift')
        with patch.object(r,'revalidate_witness',side_effect=check),self.assertRaises(p.Hold):self.do(x)
        self.assertEqual(count,[0,3])
        self.assertEqual([c[0] for c in x[4].calls],['create','create','create'])
        with self.assertRaises(p.Hold):self.do(x)
    def test_existing_public_reservation(self):
        x=fixture();tag=w.reservation(x[1]['scope'],2,2900)[0]
        x[4].refs[H.PUB,tag]=BUILD
        with self.assertRaises(p.Hold):self.do(x)
        self.assertEqual(x[4].calls,[])
    def test_lost_reservation(self):
        x=fixture();x[4].lose_reservation=True
        with self.assertRaises(p.Hold):self.do(x)
        with self.assertRaises(p.Hold):self.do(x)
        self.assertEqual([c[0] for c in x[4].calls],['create'])
        self.assertNotIn((H.PRIVATE,r.scope_ref(x[1]['scope'])),x[4].refs)
    def test_lost_cas(self):
        x=fixture();x[4].graphql_mode='failure'
        with self.assertRaises(p.Hold):self.do(x)
        with self.assertRaises(p.Hold):self.do(x)
        self.assertEqual([c[0] for c in x[4].calls],['create','create','create','cas'])
    def test_old_anchor_drift(self):
        x=fixture();x[4].refs[H.PRIVATE,PIN.ref()]='0'*40
        with self.assertRaises(p.Hold):self.do(x)
        self.assertFalse(x[4].calls)
    def test_source_frame_mismatch(self):
        x=fixture();a,plan,source,files,host,old,e,arc,Frame=x
        with self.assertRaises(p.Hold):w.make_files(plan,Frame(),{**source,'parent':'0'*40},e,arc,lambda x:None)
    def test_pending_sources_collision(self):
        a=scenario(1);row=a[4][0]['source_listing'][0]
        public=NS(checked_number=lambda listing,n:[row])
        self.assertEqual(v.pending_sources(public,[row],a[0]),[row])
        with self.assertRaises(p.Hold):v.pending_sources(public,[row,{**row,'id':200}],a[0])
        with self.assertRaises(p.Hold):v.pending_sources(public,[{**row,'number':2901}],a[0])
    def test_independent_verifier_full_mock(self):
        a=scenario(1);permit=a[0];permit['verifier_path']=v.VERIFY_PATH
        scope=p.h([p.VERSION,'permit',permit]);gen=a[3];old=gen['tip'];g=Git()
        head,ctrl,rec=fixture_record(g,scope,old,permit['genesis_ack'])
        source=a[4][0]['source_listing'][0]
        vr={**a[4][0]['verifier'],'path':v.VERIFY_PATH,'status':'in_progress','conclusion':None}
        env=lane(permit,scope,vr['id'],vr['number']);env.update(ALFA_CANDIDATE_BOUNDED_MODE='true',ALFA_CANDIDATE_BOUNDED_APPROVED_BUILD=BUILD);env['GITHUB_WORKFLOW_REF']=r.REPO+'/'+v.VERIFY_PATH+'@refs/heads/main'
        publictag,privtag=w.reservation(scope,2,2900)
        h=NS(PUB=r.BASE,PRIVATE='/repos/fixture/private',OLD_REF=H.OLD_REF,
             ref_path=lambda base,ref:base+'/git/matching-refs/'+ref,public_tag=H.public_tag)
        def fetch(url,headers):
            if '/matching-refs/' in url:
                return [{'ref':r.scope_ref(scope),'object':{'type':'commit','sha':head}}]
            if '/workflows/' in url:
                row=source if '/workflows/'+str(p.WORKFLOW)+'/' in url else vr
                return {'total_count':1,'workflow_runs':[rawrun(row)]}
            if '/actions/runs/' in url:
                return rawrun(source if url.endswith('/'+str(source['id'])) else vr)
            raise AssertionError('unexpected request')
        refs={(h.PUB,publictag):BUILD,(h.PRIVATE,privtag):old['head'],(h.PRIVATE,PIN.ref()):old['head'],
              (h.PRIVATE,h.OLD_REF):p.BASELINE,(h.PUB,H.public_tag(PIN)):p.GEN_BUILD,
              (h.PRIVATE,PIN.tags(p.GEN_SOURCE)[0]):p.BASELINE}
        cv=NS(ref=lambda base,ref,token:refs[base,ref],completed_source=lambda pin,rec,env:(None,rec['source']))
        arc=NS(MAX_RECEIPT=8_000_000,unzip=lambda raw,lim:json.loads(gzip.decompress(raw)))
        modules=dict(ordinary_source=NS(once=fetch),candidate_only_verify=cv,candidate_only_entrypoint=NS(),
                     candidate_only_host=h,candidate_only_pilot=NS(),economic_archive=arc)
        with patch.dict(sys.modules,modules),patch.object(r,'read_genesis',return_value=(gen,g,PIN)),patch.object(r.Public,'writer_completed') as witness,patch.object(v.time,'time',return_value=NOW):
            line=v.verify(env)
            witness.assert_called_once()
        t=dict(head=head,control=r.digest(p.enc(ctrl).encode()),receipt=ctrl['record_sha256'],
               source=ctrl['source_commit'],ordinal=2,source_run=100,source_number=2900,build=BUILD,anchor=p.BASELINE)
        self.assertEqual(line,p.ack_line(scope,permit['genesis_ack'],t))
        self.assertNotIn(head,line);self.assertNotIn(ctrl['record'],line)
    def test_verifier_no_write_credentials(self):
        a=scenario(1);permit=a[0];permit['verifier_path']=v.VERIFY_PATH
        env=lane(permit,p.h([p.VERSION,'permit',permit]),200,100);env.update(ALFA_CANDIDATE_BOUNDED_MODE='true',ALFA_CANDIDATE_BOUNDED_APPROVED_BUILD=BUILD);env['GITHUB_WORKFLOW_REF']=r.REPO+'/'+v.VERIFY_PATH+'@refs/heads/main'
        self.assertEqual(v.verifier_lane(env,NOW)[2:],(200,100))
        with self.assertRaises(p.Hold):v.verifier_lane({**env,'PRIVATE_REF_TOKEN':'fixture'},NOW)
    def test_scope_workflow_guards(self):
        base=Path(__file__).resolve().parents[2]/'.github/workflows'
        ordinary=(base/'alfa-paper.yml').read_text()
        verify=(base/'alfa-candidate-bounded-verify.yml').read_text()
        self.assertEqual(ordinary.count('candidate_bounded_write.py publish'),1)
        self.assertEqual(ordinary.count('candidate_bounded_write.py preflight'),1)
        self.assertIn("vars.ALFA_CANDIDATE_BOUNDED_MODE == 'true'",ordinary)
        self.assertEqual(verify.count('permission-contents: read'),1)
        for prohibited in ('permission-contents: write','id-token: write','PRIVATE_REF_TOKEN:', 'scan_once.py', 'schedule:'):
            self.assertNotIn(prohibited,verify)
        self.assertEqual(verify.count('name: Read private receipt'),1)
if __name__=='__main__':unittest.main()
