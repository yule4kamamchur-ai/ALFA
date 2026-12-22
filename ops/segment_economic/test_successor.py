"""Synthetic provider/issuer + unchanged native PAPER scanner, no real dispatch. No production IDs or payloads."""
import copy,json,unittest
from unittest.mock import patch
import economic_source as e,economic_archive as a,economic_d_bridge as d,epoch_sink as es,epoch_gate as gate,epoch_entry as EE
from test_economic_d_join import Bootstrap,Host,P,git_oid,encode,TickerWitness
from test_economic_source import testsources,verify,build
class Fixture:
 def __init__(self,events):
    self.ev=events
    original=Bootstrap.__init__;oldts=json.loads(events[0][0])['ts']-120000
    def timed(w):
        original(w);s=json.loads(w.source_state);s['updated_ts']=oldts;w.source_state=encode(s);w.source_oid=git_oid(w.source_state)
    with patch.object(Bootstrap,'__init__',timed):self.h=Host()
    for t in self.ev[:3]:
        g=self.h.provider();cp,_,_=P.consistent(g,g.s);ct=g.payloads[cp.head];prior=ct['prior'];st,pb,ss,tok=t
        src={**ss,'parent':prior['source']};v=e.source_record(st,pb,src,tok,audited_build=build,attest=verify);full=self.abc(prior,v,src,None)
        dm,dc=d.adapt(g,ct,full,v,src,None)
        rec=a.make_receipt(prior,full,v,src,dm);ch,_=a.append(ct['private_journal'],full,rec,dc);self.old=g.deliver(cp,ch,full,v)
    self.oldfiles=copy.deepcopy(self.h.commits[self.old][1]);cap=self.ev[3][2];self.job=777
    self.pin=dict(v='ALFA_PILOT_GAP_PIN_V1',old_private_head=self.old,first_cap_source=cap['commit'],first_cap_run=cap['run'],first_cap_job=self.job,cap_marker_binding_sha256=e.h(['ALFA_NATIVE_PILOT_CAP_V1',cap['run'],self.job,cap['commit'],gate.MARKER]))
 def provider(self,mode='economic'):
    b=self.h.b;return es.Epoch(b.cfg,self.h.head,'write-fixture-placeholder','read-fixture-placeholder',b.id_,wire_fn=self.h.call,mode=mode).initialize().configure(gate.exact_pin(encode(self.pin).decode()))
 def abc(self,p,v,s,gap):return e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=v,source=s,initial_ancestry=gap)
 def load(self,i):
    stage,pub,src,tok=self.ev[i];v=e.source_record(stage,pub,src,tok,audited_build=build,attest=verify);return v,src
 def authorities(self,g,src,v):
    cap=self.ev[3][2];k=g.payloads[self.old]['prior'];step=lambda s:{'name':s,'status':'completed','conclusion':'success'}
    r={'id':cap['run'],'status':'completed','conclusion':'success','run_attempt':1,'head_branch':'main','event':'workflow_dispatch','path':'.github/workflows/alfa-paper.yml','repository':{'id':1503999681},'head_repository':{'id':1503999681},'actor':{'id':286479969},'head_sha':build}
    j=dict(id=self.job,run_id=r['id'],run_attempt=1,name='paper',head_sha=build,status='completed',conclusion='success',steps=[step('Persist only after a successful, explicitly requested cycle'),step('Attach private modeled receipt to exact successful ordinary persist')])
    pc=dict(sha=cap['commit'],parents=[{'sha':k['source']}]);st=json.loads(self.ev[3][1]);st['health']['source']='GITHUB_ACTIONS' # fixture fetcher is marked LOCAL; leave production requirement strict.
    n=src['lifetime'][1]-k['lifetime'][1]-1;gap=dict(direct_compare_verified=True,base=k['source'],merge_base=k['source'],head=src['parent'],behind=0,ahead=n,receipt_sha256=e.h([k['source'],src['parent'],k['source'],n,0]))
    return [{**src,'asof_ms':json.loads(v.sealed_bytes)['ts']},gap,r,j,pc,st]
 def prep(self,g,i):
    cp,n,_=P.consistent(g,g.s);v,src=self.load(i)
    if cp.head==self.old:
        args=self.authorities(g,src,v);bound=gate.first(g,*args);g.set_boundary(bound);gap=args[1];prior=gate.seed(g,bound);ct={'prior':prior,'d_checkpoint':None,'private_journal':a.zeros()}
    else:ct=g.payloads[cp.head];prior=ct['prior'];gap=None
    full=self.abc(prior,v,src,gap);dm,dc=d.adapt(g,ct,full,v,src,gap)
    rec=a.make_receipt(prior,full,v,src,dm);ch,nct=a.append(ct['private_journal'],full,rec,dc);return cp,ch,full,v,nct,dm
class Cutover(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    original=e.capture_one
    def capture(runner,args,kw,ident,**opt):
        w=TickerWitness(kw['fetcher']);return original(runner,args,{**kw,'fetcher':w},ident,typed_fetch=w,**opt)
    with patch.object(e,'capture_one',capture):cls.ev=testsources(cycles=tuple(range(711,718)))
    cls.fixture=Fixture(cls.ev)
 def setUp(self):
    self.f=copy.copy(self.fixture);self.f.h=copy.copy(self.fixture.h);h=self.f.h;h.b=copy.copy(h.b);h.b.refs=copy.deepcopy(h.b.refs);h.b.comments=copy.deepcopy(h.b.comments)
    h.b.commits=h.commits=copy.deepcopy(h.commits);h.b.blobs=h.blobs=copy.deepcopy(h.blobs);h.diff=copy.deepcopy(h.diff);h.trees={};h.posts=[]
 def test_first_and_next_are_distinct_new_finances_but_monotonic_history(self):
    f=self.f;oid=f.old
    for i in (5,6):
        g=f.provider();cp,ch,full,v,nct,dm=f.prep(g,i);self.assertEqual(cp.head,oid);oid=g.deliver(cp,ch,full,v)
        q=f.provider('readonly');c,n,_=P.consistent(q,q.s);self.assertEqual(c.head,oid);self.assertEqual(n,i);self.assertEqual(nct,q.payloads[oid])
        self.assertEqual(full['ordinal'],i-4);self.assertEqual(dm['ordinal'],i-4);self.assertEqual(dm['status'],'D_MODEL_EVALUATED')
        self.assertIsNone(dm['actual_settled_pnl_usdt']);self.assertEqual(q.boundary['gap'],dict(status='UNKNOWN_NOT_BACKFILLED',sources_between=2,unobserved_outcomes=None))
        for k,bid in f.oldfiles.items():self.assertEqual(f.h.commits[oid][1][k],bid)
        self.assertTrue(all(k.startswith(g.prefix) for k in f.h.diff[oid]));self.assertEqual((g.boundpath in f.h.diff[oid]), i==5)
        self.assertNotEqual(q.sid,q.initial[1]['prior']['segment']);self.assertEqual(q.boundary['old_status'],'FROZEN_NO_DISPOSITION')
        self.assertEqual(len(set(q.boundary['model_ids'].values())),4)
 def test_wrong_cap_source_run_scope_time_or_lifetime_rejects_without_posts(self):
    f=self.f;g=f.provider();v,src=f.load(5);arg=f.authorities(g,src,v)
    for a,k,w in [(0,'commit',f.pin['first_cap_source']),(0,'lifetime',[123,11]),(0,'asof_ms',1),(1,'ahead',0),(2,'conclusion','failure'),(3,'id',999),(4,'parents',[{'sha':'c'*40}]),(5,'health',{})]:
        d=copy.deepcopy(arg);d[a][k]=w
        with self.subTest(a=a,k=k),self.assertRaises((ValueError,KeyError)):gate.first(g,*d)
    self.assertEqual(f.h.posts,[])
 def test_joint_interruption_and_replay_no_second_send(self):
    f=self.f;g=f.provider();cp,ch,full,v,nct,_=f.prep(g,5);f.h.cut='after-cas'
    with self.assertRaises(TimeoutError):g.deliver(cp,ch,full,v)
    q=f.provider('readonly');tip,n,_=P.consistent(q,q.s);self.assertEqual((n,q.payloads[tip.head]),(5,nct))
    q=f.provider();q.set_boundary(g.boundary)
    with self.assertRaises((ValueError,P.Hold)):q.deliver(cp,ch,full,v)
    self.assertEqual(f.h.posts.count('/graphql'),1)
 def test_missing_pins_and_changed_boundaries_reject(self):
    f=self.f;g=f.provider();v,src=f.load(5);b=gate.first(g,*f.authorities(g,src,v));b['old_book_sha256']['C']='0'*64
    with self.assertRaises(e.Hold):g.set_boundary(b)
    for z in (None,'{}',' '+encode(f.pin).decode()):
        with self.assertRaises((e.Hold,TypeError)):gate.exact_pin(z)
    self.assertEqual(f.h.posts,[])
 def test_public_cap_ancestry_checks_both_branches(self):
    f=self.f;g=f.provider();v,src=f.load(5);args=f.authorities(g,src,v);_,gap,r,j,pc,st=args
    urls=[]
    def rd(path,env):
        urls.append(path)
        if '/compare/' in path:
            base=path.split('/compare/')[1][:40];return dict(status='ahead',base_commit={'sha':base},merge_base_commit={'sha':base},ahead_by=1 if base==f.pin['first_cap_source'] else 2,behind_by=0)
        return r if '/actions/runs/' in path else j if '/actions/jobs/' in path else pc
    with patch.object(EE.ep,'public_get',rd),patch.object(EE,'cap_state',return_value=st):
        b,_=EE.verify_old_public(g,src,v,{});self.assertEqual(b['gap']['sources_between'],2)
    self.assertEqual(sum('/compare/' in x for x in urls),2)
    def wrong(path,env):
        x=rd(path,env)
        if '/compare/'+f.pin['first_cap_source'] in path:x['merge_base_commit']['sha']='f'*40
        return x
    with patch.object(EE.ep,'public_get',wrong),patch.object(EE,'cap_state',return_value=st),self.assertRaises(e.Hold):EE.verify_old_public(g,src,v,{})

 def test_entrypoint_first_authorized_receipt_and_fresh_reader(self):
    f=self.f
    def capture():return f.load(5)
    def verify_cap(g,src,v,env):
        args=f.authorities(g,src,v);return gate.first(g,*args),args[1]
    with patch.object(EE.ep,'get_approved'),patch.object(EE.ep,'pin_oidc_wheel'),patch.object(EE.src,'read_verified_current',capture),patch.object(EE,'connect',lambda env,mode:f.provider(mode)),patch.object(EE,'verify_old_public',verify_cap),patch.object(EE.ep,'confirm') as confirm:
        self.assertEqual(EE.publish({}),'PRIVATE_NORMAL_MODEL_SOURCE_PENDING_FRESH_PUBLIC_COMPLETION')
        self.assertEqual(EE.verify({}),'PRIVATE_NORMAL_MODEL_SOURCE_CONFIRMED_READ_ONLY')
        self.assertEqual(confirm.call_count,2)
    self.assertEqual(f.h.posts.count('/graphql'),1)
 def test_old_nonempty_snapshot_is_hashed_not_copied(self):
    f=self.f;g=f.provider();ct=g.payloads[f.old];v,src=f.load(5);args=f.authorities(g,src,v)
    for role in 'ABC':
        ct['prior']['abc']['books'][role]['_pending_fixture_only']=[{'state':'PENDING_LIMIT','filled':None}]
    b=gate.first(g,*args);new=gate.seed(g,b);self.assertEqual(new['abc']['books'],{a:{} for a in 'ABC'})
    for role in 'ABC':
        old=ct['prior']['abc']['books'][role];self.assertEqual(b['old_book_sha256'][role],e.h(old));self.assertEqual(old['_pending_fixture_only'][0]['state'],'PENDING_LIMIT')
    self.assertIsNone(b['previous_period_outcomes']);self.assertEqual(f.h.posts,[])
