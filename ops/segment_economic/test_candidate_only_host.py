"""All fake provider transport; no external writes/credentials."""
import base64,copy,unittest
from dataclasses import replace
from types import SimpleNamespace
import candidate_only_host as h,candidate_only_pilot as p,economic_source as e
from test_candidate_only_pilot import fixture
PT='public-fixture-token';WT='private-writer-fixture';RT='private-reader-fixture';NEW='9'*40
class Fake:
    def __init__(self,pin):
        self.pin=pin;self.s=SimpleNamespace(repository_id=h.f.OLD_REPO,actor_id=42,installation_id=43);self.refs={(h.PUB,'refs/heads/main'):pin.build,(h.PRIVATE,h.OLD_REF):pin.old_head}
        self.posts=[];self.files={};self.diff=[];self.lose=None;self.bad_blob=False;self.drift=False;self.race=False
    def wire(self,method,path,token,body,deadline):
        def resp(x,status=200):return status,x,''
        if method=='GET':
            if path==h.PUB:return resp(dict(id=1503999681,full_name='yule4kamamchur-ai/ALFA',private=False,archived=False))
            if path==h.PRIVATE:return resp(dict(id=h.f.OLD_REPO,full_name=h.f.FULL,private=True,archived=False))
            if path=='/installation/repositories?per_page=100':return resp(dict(total_count=1,repositories=[dict(id=h.f.OLD_REPO,private=True,full_name=h.f.FULL)]))
            if path.startswith(h.PUB+'/actions/runs/'):
                return resp(dict(id=int(path.rsplit('/',1)[1]),run_attempt=1,event='workflow_dispatch',head_branch='main',path='.github/workflows/alfa-paper.yml',
                head_sha=self.pin.build,status='in_progress',repository={'id':1503999681},head_repository={'id':1503999681},actor={'id':286479969},triggering_actor={'id':286479969}))
            base,ref=path.split('/git/matching-refs/');ref='refs/'+ref;sha=self.refs.get((base,ref))
            return resp([] if sha is None else [{'ref':ref,'object':{'type':'commit','sha':sha}}])
        self.posts.append((path,token,copy.deepcopy(body)))
        if path.endswith('/git/refs'):
            base=path.removesuffix('/git/refs');ref=body['ref'];sha=body['sha']
            if (base,ref) in self.refs:return resp({},422)
            self.refs[base,ref]=sha
            if self.race and base==h.PUB:return resp({},422)
            if self.lose=='public' and base==h.PUB:raise TimeoutError
            if self.lose=='private' and base==h.PRIVATE:raise TimeoutError
            if self.drift and base==h.PUB:self.refs[h.PRIVATE,h.OLD_REF]='8'*40
            return resp({'ref':ref,'object':{'type':'commit','sha':sha}},201)
        d=body['variables']['input'];ref='refs/heads/'+d['branch']['branchName']
        assert self.refs[h.PRIVATE,ref]==d['expectedHeadOid']
        self.files={a['path']:base64.b64decode(a['contents']) for a in d['fileChanges']['additions']}
        self.diff=[dict(filename=k,status='added',sha=h.sink.a.git_blob(v)) for k,v in self.files.items()]
        self.refs[h.PRIVATE,ref]=NEW
        if self.lose=='cas':raise TimeoutError
        return resp({'data':{'createCommitOnBranch':{'clientMutationId':d['clientMutationId'],'commit':{'oid':NEW},
             'ref':{'prefix':'refs/heads/','name':ref.removeprefix('refs/heads/'),'target':{'oid':NEW},'repository':{'databaseId':h.f.OLD_REPO,'nameWithOwner':h.f.FULL,'isPrivate':True}}}}})
    def _read_checked_leaf(self,head,path,allow):
        if head==self.pin.old_head:return None,None
        v=self.files[path];return ('7'*40 if self.bad_blob else h.sink.a.git_blob(v)),v
    def commit_info(self,head):return self.pin.old_head,self.diff
    def old(self):
        p=self.pin;return h.OldReadback(p.old_head,p.old_control,p.old_source,p.old_clock,p.old_lifetime,p.old_seal,67,(20,40,60))
    def host(self):return h.Host(public_token=PT,writer_token=WT,reader_token=RT,writer_installation_id=43,reader_installation_id=43,old_reader=self,verify_old=self.old,wire=self.wire,wall=lambda:500)
def prepared():
    pin,frame,source,ancestry=fixture();source.update(persisted_exact_commit=True,run_completed_success=False)
    frame=e.VerifiedFrame(frame.sealed_bytes,e.digest(e.encoded(source)),False)
    return pin,frame,source,ancestry
def invoke(host,pin,frame,source,ancestry):return host.execute(pin,frame,source,ancestry,approved_commitment=pin.commitment(),explicit_owner_lane=True)
class Tests(unittest.TestCase):
    def test_single_write_public_permit_first_private_only_exact_paths(self):
        p0,f,s,g=prepared();io=Fake(p0);res=invoke(io.host(),p0,f,s,g)
        self.assertEqual(res[0],'SOURCE_ONLY_PRIVATE_READBACK_PASS')
        self.assertEqual(len(io.posts),5);self.assertEqual(io.posts[0],(h.PUB+'/git/refs',PT,{'ref':h.public_tag(p0),'sha':p0.build}))
        self.assertTrue(all(tok==WT for _,tok,_ in io.posts[1:]))
        self.assertTrue(all('comments' not in path for path,_,_ in io.posts))
        self.assertEqual(len(io.files),2);self.assertTrue(all(k.startswith(p.PREFIX) for k in io.files))
        self.assertEqual(io.refs[h.PRIVATE,h.OLD_REF],p0.old_head)
        # Fresh owner run same nonce cannot obtain a second public permit.
        p2=replace(p0,run=43);d=e.only_safely(f.sealed_bytes);d['ident']['run']=43;s2={**s,'run':43}
        f2=e.VerifiedFrame(e.encoded(d),e.digest(e.encoded(s2)),False)
        with self.assertRaises(e.Hold):invoke(io.host(),p2,f2,s2,g)
        self.assertEqual(len(io.posts),5)
    def test_lost_public_response_no_private_writes_no_retry(self):
        p0,f,s,g=prepared();io=Fake(p0);io.lose='public';host=io.host()
        with self.assertRaises(e.Hold):invoke(host,p0,f,s,g)
        self.assertEqual(len(io.posts),1)
        for new in (host,io.host()):
            with self.assertRaises(e.Hold):invoke(new,p0,f,s,g)
        self.assertEqual(len(io.posts),1)
    def test_concurrent_public_ref_422_terminal_no_private_write(self):
        p0,f,s,g=prepared();io=Fake(p0);io.race=True
        with self.assertRaises(e.Hold):invoke(io.host(),p0,f,s,g)
        self.assertEqual(len(io.posts),1);self.assertEqual(io.posts[0][0],h.PUB+'/git/refs')
        with self.assertRaises(e.Hold):invoke(io.host(),p0,f,s,g)
        self.assertEqual(len(io.posts),1)
    def test_private_lost_response_stale_ref_and_bad_blob(self):
        p0,f,s,g=prepared()
        for mode,expected in [('private',2),('cas',5),('drift',1),('blob',5)]:
            io=Fake(p0)
            if mode in ('private','cas'):io.lose=mode
            elif mode=='drift':io.drift=True
            else:io.bad_blob=True
            with self.assertRaises(e.Hold):invoke(io.host(),p0,f,s,g)
            self.assertEqual(len(io.posts),expected)
            with self.assertRaises(e.Hold):invoke(io.host(),p0,f,s,g)
            self.assertEqual(len(io.posts),expected)
    def test_wrong_shared_installation_and_actor_bindings_hold_before_wire(self):
        p0,f,s,g=prepared()
        for fake in (replace(p0,installation_id=44),replace(p0,actor_id=44)):
            io=Fake(p0)
            with self.assertRaises(e.Hold):invoke(io.host(),fake,f,s,g)
            self.assertEqual(io.posts,[])
    def test_bad_source_signed_binding_no_writes(self):
        p0,f,s,g=prepared()
        for altered in ({**s,'run':43},{**s,'persisted_exact_commit':False},{**s,'commit':'4'*40}):
            io=Fake(p0)
            with self.assertRaises(e.Hold):invoke(io.host(),p0,f,altered,g)
            self.assertEqual(io.posts,[])
if __name__=='__main__':unittest.main()
