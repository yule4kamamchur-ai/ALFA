"""Offline fixtures and recovery tests for one restricted operation. No token/network/scanner."""
import base64,copy,gzip,json,re,sys,threading,unittest,time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch,Mock
D=Path(__file__).resolve().parent/'ops/segment_checkpoint'
sys.path.insert(0,str(D))
import first_writer as f
from private_fence import Hold
from segmented_cutover import encode,git_oid,sha,OLD_VERSION
now=lambda:f.MAX_END-3000
class Wire:
    def __init__(self):
        self.old='a'*40;self.anchor='e'*40;self.base='b'*40;self.source='c'*40;self.build='d'*40;self.uid=351;self.id_=713
        self.lock=threading.Lock();self.writes=[];self.split=None;self.fail=None;self.timer=0
        b=dict(cycles=3,started_ts=1000,last_run_ts=3000,_v168_asof=3000,_v167_slots=['v168_fixture'],v168_fixture_active={'phase':'OPEN'})
        books={k:copy.deepcopy(b) for k in 'ABC'}
        l=dict(books=books,version='ALFA_TARGET10_SHADOW_V1',last_ts=3000,receipts=[dict(asof_ts=1000,previous_ts=None),dict(asof_ts=2000,previous_ts=1000),dict(asof_ts=3000,previous_ts=2000)])
        inn=encode(l);self.pilot=encode({'version':OLD_VERSION,'source':{'public_commit':self.base,'public_parent':'6'*40,'asof_ts':3000,'run_id':12},
            'sha256':sha(inn),'ledger_gzip_b64':base64.b64encode(gzip.compress(inn,mtime=0)).decode()})
        self.refs={f.PILOT:self.old,'refs/heads/main':self.anchor}
        self.source_state=encode(dict(main_status='OK',updated_ts=4000,health={'run_id':'99','run_attempt':'1','source':'GITHUB_ACTIONS'},
            alfa_runtime={'mode':'PAPER','instance':'87ce9395a35a493788c238a09162ebd1'}))
        self.oid=git_oid(self.pilot);self.source_oid=git_oid(self.source_state);self.blobs={self.oid:self.pilot}
        self.commits={self.old:('7'*40,{'target10/checkpoint.json':self.oid})}
        self.comments=[self.mkcomment(501,encode({'v':'ALFA_PRIVATE_REF_FENCE_FIXTURE_V1','ordinal':1,'seal':'5'*64,'synthetic':True,'no_market_data':True}).decode())]
        self.cfg=dict(v='ALFA_PRIVATE_SEGMENT_EPOCH_V1',pilot_commit=self.old,pilot_blob=self.oid,pilot_envelope_sha256=sha(self.pilot),
            pilot_inner_sha256=sha(inn),book_sha256={k:sha(encode(v)) for k,v in books.items()},anchor_commit=self.anchor,
            baseline_comment_id=501,baseline_comment_body_sha256=sha(self.comments[0]['body'].encode()),bot_id=self.uid,installation_id=self.id_,
            source_commit=self.source,source_run_id=99,expires_unix=f.MAX_END)
        self.cfg=f.exact_config(encode(self.cfg).decode());self.s=f.scope_from(self.cfg)
        self.e={'GITHUB_ACTOR_ID':f.OWNER,'GITHUB_ACTOR':'test-owner','GITHUB_TRIGGERING_ACTOR':'test-owner','GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':f.PUB,
          'GITHUB_REPOSITORY_ID':str(f.SOURCE_REPO),'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
          'GITHUB_RUN_ATTEMPT':'1','GITHUB_WORKFLOW_REF':f.PUB+'/'+f.WF+'@refs/heads/main','GITHUB_SHA':'2'*40,'GITHUB_WORKFLOW_SHA':'2'*40,
          'REVIEWED_HEAD':'2'*40,'GITHUB_RUN_ID':'112','WRITER_INSTALLATION_ID':str(self.id_),'WITNESS_INSTALLATION_ID':str(self.id_),
          'SOURCE_COMMIT':self.source,'SOURCE_RUN_ID':'99'}
    def mkcomment(self,i,body):
        return dict(id=i,body=body,commit_id=self.anchor,user={'id':self.uid,'type':'Bot'},path=None,created_at='2026-12-22T05:50:00Z',updated_at='2026-12-22T05:50:00Z')
    @staticmethod
    def link(n,rel):return '<https://api.github.com/repositories/'+str(f.OLD_REPO)+'/comments?per_page=1&page='+str(n)+'>; rel="'+rel+'"'
    def public(self,path):
        p=path.removeprefix(f.gp.SBASE)
        if p=='':return dict(id=f.SOURCE_REPO,full_name=f.PUB,private=False,visibility='public',archived=False)
        if p=='/git/commits/'+self.source:return dict(sha=self.source,tree={'sha':'4'*40},parents=[{'sha':'3'*40}])
        if p.startswith('/git/trees/'):
            i=p.split('/')[-1];leaf=i=='5'*40
            return dict(sha=i,truncated=False,tree=[dict(path='multi_scanner_state.json' if leaf else 'state',mode='100644' if leaf else '040000',type='blob' if leaf else 'tree',sha=self.source_oid if leaf else '5'*40)])
        if p=='/git/blobs/'+self.source_oid:return self.blob(self.source_oid,self.source_state)
        if p=='/git/ref/heads/alfa-runtime':return self.refout('refs/heads/alfa-runtime',self.source)
        if p=='/actions/runs/99':return dict(id=99,head_repository=dict(id=f.SOURCE_REPO,private=False),repository=dict(id=f.SOURCE_REPO),
            event='workflow_dispatch',run_attempt=1,path='.github/workflows/alfa-paper.yml',head_sha=self.build,status='completed',conclusion='success',head_branch='main')
        if p=='/actions/runs/99/jobs?filter=latest&per_page=20':return dict(total_count=1,jobs=[dict(run_id=99,run_attempt=1,name='paper',status='completed',conclusion='success',head_sha=self.build,
            steps=[dict(name='Persist only after a successful, explicitly requested cycle',status='completed',conclusion='success')])])
        if p=='/compare/'+self.base+'...'+self.source+'?per_page=1&page=2':return dict(status='ahead',base_commit={'sha':self.base},merge_base_commit={'sha':self.base},ahead_by=270,behind_by=0)
        raise AssertionError('unknown public route')
    def blob(self,oid,b):return dict(sha=oid,size=len(b),encoding='base64',content=base64.b64encode(b).decode())
    def refout(self,name,oid):return {'ref':name,'object':{'type':'commit','sha':oid}}
    def cut(self,k):
        if self.fail==k:raise TimeoutError('synthetic interruption')
    def idtree(self,c):return sha(('tree'+c).encode())[:40]
    def get(self,p):
        if p=='/installation/repositories?per_page=100':return {'total_count':1,'repositories':[{'id':f.OLD_REPO,'full_name':f.FULL,'private':True}]},''
        path=p.removeprefix(f.BASE)
        if not path:return dict(id=f.OLD_REPO,full_name=f.FULL,private=True,visibility='private',archived=False),''
        if path.startswith('/git/matching-refs/'):
            name='refs/'+path.removeprefix('/git/matching-refs/')
            return [self.refout(k,v) for k,v in self.refs.items() if k.startswith(name)],''
        if path.startswith('/git/ref/'):
            name='refs/'+path.removeprefix('/git/ref/');return self.refout(name,self.refs[name]),''
        if path.startswith('/git/commits/'):
            c=path.split('/')[-1];return dict(sha=c,tree={'sha':self.idtree(c)},parents=[{'sha':self.commits[c][0]}]),''
        if path.startswith('/commits/'):
            c=path.split('/')[-1];return dict(sha=c,author={'id':self.uid,'type':'Bot'}),''
        if path.startswith('/git/trees/'):
            t=path.split('/')[-1].split('?')[0]
            if t=='8'*40:return dict(sha=t,truncated=False,tree=[dict(path='checkpoint.json',mode='100644',type='blob',sha=self.oid)]),''
            c=next(c for c in self.commits if self.idtree(c)==t)
            if '?' not in path:return dict(sha=t,truncated=False,tree=[dict(path='target10',mode='040000',type='tree',sha='8'*40)]),''
            return dict(sha=t,truncated=False,tree=[dict(path=k,mode='100644',type='blob',sha=v) for k,v in self.commits[c][1].items()]),''
        if path.startswith('/git/blobs/'):
            i=path.split('/')[-1];return self.blob(i,self.blobs[i]),''
        if path.startswith('/comments?'):
            i=int(path.rsplit('=',1)[-1]);n=len(self.comments);links=[]
            if i>1:links=[self.link(1,'first'),self.link(i-1,'prev')]
            if i<n:links.extend([self.link(i+1,'next'),self.link(n,'last')])
            return self.comments[i-1:i],', '.join(links)
        if path.startswith('/comments/'):return next(c for c in self.comments if c['id']==int(path.split('/')[-1])),''
        raise AssertionError('unexpected read')
    def lane(self,m,p,data=None):
        if m=='GET':
            v,links=self.get(p);return 200,v,links
        self.writes.append((p,data))
        if p==f.BASE+'/git/refs':
            n,s=data['ref'],data['sha']
            if n==f.NEW and self.split:self.split.wait(timeout=5)
            with self.lock:
                if n in self.refs:return 422,{},''
                self.refs[n]=s
                self.cut('after_branch' if n==f.NEW else 'after_tag')
            return 201,self.refout(n,s),''
        if p==f.BASE+'/commits/'+self.anchor+'/comments':
            self.comments.append(self.mkcomment(502,data['body']));self.cut('after_witness');return 201,self.comments[-1],''
        if p=='/graphql':
            self.cut('before_body');x=data['variables']['input']
            if not f.bounded_graphql(data,self.old) or self.refs[f.NEW]!=x['expectedHeadOid']:return 200,{'errors':['fixture']},''
            out=dict(self.commits[self.old][1])
            for add in x['fileChanges']['additions']:
                buf=base64.b64decode(add['contents']);oid=git_oid(buf);self.blobs[oid]=buf;out[add['path']]=oid
            new=sha(encode(out))[:40];self.commits[new]=(self.old,out);self.refs[f.NEW]=new
            self.cut('after_body')
            return 200,{'data':{'createCommitOnBranch':{'clientMutationId':x['clientMutationId'],'commit':{'oid':new},
                'ref':{'name':f.REF,'prefix':'refs/heads/','target':{'oid':new},'repository':{'databaseId':f.OLD_REPO,'nameWithOwner':f.FULL,'isPrivate':True}}}}},''
        raise AssertionError('unexpected write')
    def fresh(self,readonly=False):
        def read_only(m,p,d=None):
            if m!='GET':raise AssertionError('readonly attempted mutation')
            return self.lane(m,p,d)
        reader=read_only if readonly else self.lane
        return f.Provider(reader,reader,self.s,time.monotonic()+60)
    def execute(self,ro=False):return f.run(self.cfg,self.e,self.fresh(ro),self.public,now,read_only=ro)
class Test(unittest.TestCase):
    def setUp(self):self.a=Wire()
    def test_exact_one_private_source_record_and_unmodified_old_pilot(self):
        a=self.a;before=copy.deepcopy(a.commits[a.old]);self.assertTrue(a.execute().startswith('PRIVATE_SEGMENT_INITIAL'))
        self.assertEqual([p for p,_ in a.writes],[f.BASE+'/git/refs']*3+[f.BASE+'/commits/'+a.anchor+'/comments','/graphql'])
        self.assertEqual((a.refs[f.PILOT],a.commits[a.old],a.blobs[a.oid]),(a.old,before,a.pilot))
        end=a.commits[a.refs[f.NEW]][1];files={p:json.loads(a.blobs[oid]) for p,oid in end.items() if p.startswith('decision-observation/')}
        self.assertEqual(len(files),4);gen=files['decision-observation/v1/new-segment-genesis.json'];self.assertEqual(gen['native_cycles'],0)
        self.assertEqual(gen['native_abc_genesis']['books'],{'A':{},'B':{},'C':{}})
        self.assertEqual({x['opening_usdt'] for x in gen['models'].values()},{100});self.assertEqual(len({x['segment_book_id'] for x in gen['models'].values()}),4)
        cat=files['decision-observation/v1/baseline.json'];self.assertEqual([cat['books_at_cutoff'][k]['open_at_cutoff'] for k in 'ABC'],[1,1,1])
        data=next(v for p,v in files.items() if '/records/' in p);self.assertEqual(data['kind'],'PUBLIC_SOURCE_RECEIPT_ONLY');self.assertIsNone(data['net_pnl'])
    def test_clean_readonly_restart_zero_writes_and_reissue_holds(self):
        a=self.a;a.execute();n=len(a.writes);self.assertIn('FRESH_RUNNER',a.execute(True));self.assertEqual(len(a.writes),n)
        with self.assertRaises(Hold):a.execute()
        self.assertEqual(len(a.writes),n)
    def test_lost_ack_recovers_without_second_write(self):
        a=self.a;a.fail='after_body'
        with self.assertRaises(TimeoutError):a.execute()
        a.fail=None;self.assertIn('CONFIRMED',a.execute(True));self.assertEqual(sum(p=='/graphql' for p,v in a.writes),1)
    def test_incomplete_pre_or_branch_never_grant_or_overwrite(self):
        for mode in ('after_branch','after_tag','after_witness','before_body'):
            a=Wire();a.fail=mode
            with self.subTest(mode=mode):
                self.assertRaises(TimeoutError,a.execute);n=len(a.writes);a.fail=None
                self.assertRaises(Hold,a.execute,True);self.assertRaises(Hold,a.execute);self.assertEqual(len(a.writes),n)
    def test_joint_rewind_detected_by_untouched_witness(self):
        a=self.a;a.execute();a.refs={f.PILOT:a.old,'refs/heads/main':a.anchor};n=len(a.writes)
        self.assertRaises(Hold,a.execute);self.assertRaises(Hold,a.execute,True);self.assertEqual(len(a.writes),n)
    def test_inserted_leaf_refuses_actual_readback(self):
        a=self.a;a.execute();commit=a.refs[f.NEW];p,m=a.commits[commit];m['alien.json']=a.oid
        self.assertRaises(Hold,a.execute,True)
    def test_two_contenders_only_one_fresh_commit(self):
        a=self.a;a.split=threading.Barrier(2)
        def one(i):
            try:a.execute();return 1
            except Hold:return 0
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(sum(pool.map(one,range(2))),1)
        self.assertEqual(sum(p=='/graphql' for p,v in a.writes),1)
    def test_private_authorization_and_old_books(self):
        for field,n in [('GITHUB_ACTOR_ID','99'),('REVIEWED_HEAD','9'*40),('GITHUB_TRIGGERING_ACTOR','foreign'),('SOURCE_COMMIT','4'*40),('WRITER_INSTALLATION_ID','615')]:
            a=Wire();a.e[field]=n;self.assertRaises(Hold,a.execute);self.assertEqual(a.writes,[])
        a=Wire();a.cfg['book_sha256']['A']='5'*64;self.assertRaises(Hold,a.execute);self.assertEqual(a.writes,[])
    def test_dest_foreign_ref_or_app_disallowed_before_write(self):
        a=self.a;a.refs[f.NEW]=a.anchor;self.assertRaises(Hold,a.execute);self.assertEqual(a.writes,[])
    def test_pins_canonical_and_stable_epoch_not_reset_by_changing_source_or_deadline(self):
        a=self.a;d=a.cfg
        self.assertRaises(Hold,f.exact_config,json.dumps(d));self.assertRaises(Hold,f.exact_config,encode({**d,'extra':1}).decode())
        self.assertEqual(f.scope_from(d),f.scope_from({**d,'source_run_id':44,'expires_unix':300}))
    def test_graphql_capability_only_approved_paths_and_expected_parent(self):
        a=self.a;a.execute();q=next(d for p,d in a.writes if p=='/graphql');self.assertTrue(f.bounded_graphql(q,a.old))
        for mut in (lambda i:i['branch'].update(branchName='main'),lambda i:i.update(expectedHeadOid='f'*40),
           lambda i:i['fileChanges']['additions'][0].update(path='target10/checkpoint.json'),lambda i:i['fileChanges'].update(deletions=[{'path':'a'}]),
           lambda i:i.update(message={'headline':'unreviewed'})):
            z=copy.deepcopy(q);mut(z['variables']['input']);self.assertFalse(f.bounded_graphql(z,a.old))
    def test_secret_free_pr_and_independent_read_only_recovery_runner(self):
        w=(D.parents[1]/'.github/workflows/alfa-private-segment-first.yml').read_text()
        self.assertIn('  workflow_dispatch:',w);self.assertIn('  pull_request:',w);self.assertNotIn('  push:',w);self.assertNotIn('  schedule:',w)
        o,j=w.split('  first:\n',1);a,b=j.split('  recover:\n',1)
        self.assertNotIn('environment:',o)
        for job in (a,b):
            self.assertIn("github.actor_id == '286479969'",job);self.assertIn("github.sha == inputs.reviewed_head",job)
        self.assertIn('permission-contents: write',a);self.assertNotIn('permission-contents: write',b)
        self.assertIn('STAGE1_MODE: read-only',b);self.assertNotIn('PRIVATE_REF_TOKEN:',b);self.assertIn('needs: [offline, first]',b)
    def test_no_app_mutation_via_read_only_http_even_if_called_directly(self):
        with patch('first_writer.build_opener') as op:
            c=f.actual_lane('fixture','readonly',time.monotonic()+3,self.a.old,self.a.anchor)
            with self.assertRaises(Hold):c('POST',f.BASE+'/git/refs',{'ref':f.NEW,'sha':self.a.old})
            self.assertFalse(op.return_value.open.called)
if __name__=='__main__':unittest.main()
