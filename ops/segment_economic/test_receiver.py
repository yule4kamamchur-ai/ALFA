"""App shape fixtures only: no GitHub access, no real funds or secrets."""
import base64,copy,hashlib,json,threading,unittest,time
import github_economic_sink as S, economic_archive as A,economic_source as E
from test_alfa_private_segment_first import Wire as Bootstrap
from test_economic_source import testsources,verify,build
import private_fence as P
class Host:
 def __init__(self):
    b=self.b=Bootstrap();b.execute()
    self.head=b.refs[S.NEW];self.commits=b.commits;self.blobs=b.blobs;self.diff={};self.trees={};self.posts=[];self.lock=threading.Lock();self.cut=None
    self.diff[self.head]=set(self.commits[self.head][1])-set(self.commits[b.old][1]);self.fpath=None
 def tree(self,files):
    node={}
    for k,v in files.items():
        out=node;segs=k.split('/')
        for c in segs[:-1]:out=out.setdefault(c,{})
        out[segs[-1]]=v
    def put(obj):
        rows=[dict(path=k,mode='040000' if type(v) is dict else '100644',type='tree' if type(v) is dict else 'blob',sha=put(v) if type(v) is dict else v) for k,v in sorted(obj.items())]
        oid=E.digest(E.encoded(rows))[:40];self.trees[oid]={'sha':oid,'truncated':False,'tree':rows};return oid
    return put(node)
 def provider(self,mode='economic'):
    return S.Private(self.b.cfg,self.head,'write-fixture-placeholder','read-fixture-placeholder',self.b.id_,wire_fn=self.call,mode=mode).initialize()
 def call(self,method,path,token,body=None,deadline=None):
    b=self.b
    if method=='GET':
        tail=path.removeprefix(S.BASE)
        if tail.startswith('/git/commits/'):
            c=tail.split('/')[-1];pr,files=self.commits[c];return 200,dict(sha=c,parents=[{'sha':pr}],tree={'sha':self.tree(files)}),''
        if tail.startswith('/git/trees/'):return 200,self.trees[tail.split('/')[-1]],''
        if tail.startswith('/commits/') and '?per_page=20' in tail:
            c=tail.split('/')[-1].split('?')[0];pa,files=self.commits[c];rows=self.diff.get(c,set());base=self.commits.get(pa,(None,{}))[1]
            return 200,dict(sha=c,author={'id':b.uid,'type':'Bot'},files=[{'filename':k,'sha':files[k],'status':'modified' if k in base else 'added'} for k in rows]),''
        o,h=b.get(path);return 200,o,h
    self.posts.append(path)
    if path==S.BASE+'/git/refs':
        key,oid=body['ref'],body['sha']
        with self.lock:
            if key in b.refs:return 422,{},''
            b.refs[key]=oid
        if self.cut=='first-tag':raise TimeoutError('local interruption')
        return 201,b.refout(key,oid),''
    if '/commits/' in path and path.endswith('/comments'):
        assert token=='read-fixture-placeholder'
        next=b.comments[-1]['id']+1
        x=b.mkcomment(next,body['body']);b.comments.append(x)
        if self.cut=='pre':raise TimeoutError('local interruption')
        return 201,x,''
    if path=='/graphql':
        if self.cut=='before-cas':raise TimeoutError('local ambiguous delivery')
        v=body['variables']['input'];pa=b.refs[S.NEW];assert v['expectedHeadOid']==pa
        assert set(v['fileChanges'])=={'additions'} and body['query']==S.Q
        new=dict(self.commits[pa][1]);changed=set()
        for row in v['fileChanges']['additions']:
            k=row['path'];rb=base64.b64decode(row['contents']);bid=A.git_blob(rb);new[k]=bid;self.blobs[bid]=rb;changed.add(k)
        h=E.digest(E.encoded([pa,new]))[:40];self.commits[h]=(pa,new);self.diff[h]=changed;b.refs[S.NEW]=h
        if self.cut=='after-cas':raise TimeoutError('local lost acknowledgement')
        return 200,{'data':{'createCommitOnBranch':{'clientMutationId':v['clientMutationId'],'commit':{'oid':h},'ref':{'prefix':'refs/heads/','name':S.f.REF,'target':{'oid':h},'repository':{'databaseId':S.f.OLD_REPO,'nameWithOwner':S.f.FULL,'isPrivate':True}}}}},''
    raise AssertionError('Unexpected destination')
def next_step(g,t):
    cp,_,_=P.consistent(g,g.s);current=g.payloads[cp.head];prior=current['prior'];st,public,ss,tok=t
    src={**ss,'parent':prior['source']};v=E.source_record(st,public,src,tok,audited_build=build,attest=verify)
    full=E.advance_abc(prior,expected_prior_sha256=E.digest(E.encoded(prior)),verified_stage=v,source=src)
    receipt=A.make_receipt(prior,full,v,src,{'status':'NOT_EVALUATED','settled_net':None})
    changes,nxt=A.append(current['private_journal'],full,receipt,None);return cp,changes,full,v,nxt
class T(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.events=testsources()
 def test_3_full_app_shape_commits_readback_real_native_fixture_only(self):
    wire=Host();old=copy.deepcopy(wire.commits[wire.b.old]);oids=[]
    for i,t in enumerate(self.events,1):
        g=wire.provider();cp,changes,full,v,n=next_step(g,t);oid=g.deliver(cp,changes,full,v);oids.append(oid)
        q=wire.provider('readonly');checked,order,_=P.consistent(q,q.s);self.assertEqual((checked.head,order),(oid,i+1));self.assertEqual(q.payloads[oid],n)
        self.assertEqual(n['prior']['ordinal'],i);self.assertEqual(n['private_journal']['records'],i)
        self.assertEqual(set(n['prior']['abc']['receipts'][-1]),{'asof_ts','previous_ts'})
        self.assertEqual(wire.commits[wire.b.old],old)
    self.assertEqual(len(set(oids)),3);self.assertEqual(wire.posts.count('/graphql'),3)
    for p in wire.posts:self.assertTrue(p=='/graphql' or p.endswith('/git/refs') or p.endswith('/comments'))
 def test_ambiguous_body_fresh_reader_no_second_dispatch(self):
    w=Host();g=w.provider();cp,changes,full,v,n=next_step(g,self.events[0]);w.cut='after-cas'
    with self.assertRaises(TimeoutError):g.deliver(cp,changes,full,v)
    q=w.provider('readonly');last,order,_=P.consistent(q,q.s);self.assertEqual(order,2)
    self.assertEqual(q.payloads[last.head]['prior']['run'],711);self.assertEqual(w.posts.count('/graphql'),1)
    q=w.provider()
    with self.assertRaises((E.Hold,P.Hold)):q.deliver(cp,changes,full,v)
    self.assertEqual(w.posts.count('/graphql'),1)
 def test_partial_tag_or_pre_requires_reconciliation_zero_more_posts(self):
    for m in ('first-tag','pre','before-cas'):
        w=Host();g=w.provider();cp,changes,full,v,n=next_step(g,self.events[0]);w.cut=m
        with self.assertRaises(TimeoutError):g.deliver(cp,changes,full,v)
        before=len(w.posts);q=w.provider()
        with self.assertRaises((E.Hold,P.Hold)):q.deliver(cp,changes,full,v)
        self.assertEqual(len(w.posts),before);self.assertEqual(w.b.refs[S.NEW],w.head)
 def test_branch_plus_tags_rewind_independent_pre_holds(self):
    w=Host();g=w.provider();cp,changes,full,v,n=next_step(g,self.events[0]);oid=g.deliver(cp,changes,full,v)
    w.b.refs[S.NEW]=w.head
    for k in g.fresh.tags(g.s):del w.b.refs[k]
    ro=w.provider('readonly')
    with self.assertRaisesRegex(P.Hold,'REWOUND'):P.consistent(ro,ro.s)
    self.assertEqual(w.posts.count('/graphql'),1)
 def test_malformed_genesis_false_missing_cost_never_ready(self):
    from test_economic_source import mkgen,seg
    for k,val in [('native_cycles',False),('funding_provenance','SETTLED'),('settled_funding',0),('version','old')]:
        with self.subTest(k=k),self.assertRaises(E.Hold):E.seed(seg,{**mkgen(),k:val},'a'*40,1791000000000)
 def test_trace_unlinked_target_is_not_evidence(self):
    tr={'raw_candidates':[{'id':'r1'}],'targets':[{'raw_id':'r1'},{'raw_id':None}]};a=A.link_coverage(tr)
    self.assertEqual(a['unlinked_targets'],1);self.assertFalse(a['paired_metrics_eligible'])
if __name__=='__main__':unittest.main()

