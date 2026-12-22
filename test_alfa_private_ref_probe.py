from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import base64,hashlib,json,re,threading,unittest
from ops import alfa_private_ref_probe as m

class NativeMock:
    def __init__(self):
        self.t=1797919200;self.conf={'reviewed':'a'*40,'target':'b'*40,'anchor':'c'*40,'expires':self.t+600,'bot_id':91,'synthetic_events_approved':True,'epoch':'d'*32}
        self.env={'GITHUB_ACTOR_ID':'286479969','GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':m.SRC,'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_RUN_ATTEMPT':'1',
                  'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_WORKFLOW_REF':m.WF,
                  'GITHUB_RUN_ID':'123','GITHUB_WORKFLOW_SHA':self.conf['reviewed'],'GITHUB_SHA':self.conf['reviewed'],'REVIEWED_HEAD':self.conf['reviewed']}
        self.refs={'refs/heads/main':self.conf['anchor'],'refs/heads/permissions-canary-v1':self.conf['target']}
        self.comments=[];self.log=[];self.private=True;self.scope=1;self.workflows=False;self.fault=None;self.prepare=None
        self.mu=threading.RLock()
    def ref(self,name):return {'ref':name,'object':{'type':'commit','sha':self.refs[name]}}
    def op(self,kind,method,path,data):
        with self.mu:
            self.log.append((kind,method,path))
            if self.fault:
                f=self.fault(kind,method,path,data)
                if f is not None:return f
            repo={'id':m.SID,'full_name':m.NAME,'private':self.private,'visibility':'private','default_branch':'main','archived':False}
            v=None
            if method=='GET':
                if path==m.BASE:v=repo
                elif path==m.LIST:v={'total_count':self.scope,'repositories':[repo]}
                elif path==m.LAST:return 200,self.comments[:1],('upstream-pagination' if len(self.comments)>1 else '')
                elif path.startswith(m.BASE+'/git/matching-refs/'):
                    name='refs/'+path.split('/git/matching-refs/')[1];v=[self.ref(n) for n in self.refs if n.startswith(name)]
                elif path.startswith(m.BASE+'/git/ref/'):v=self.ref('refs/'+path.split('/git/ref/')[1])
                elif path.startswith(m.BASE+'/git/commits/'):
                    sh=path.split('/')[-1];v={'sha':sh,'tree':{'sha':'e'*40}}
                elif path.startswith(m.BASE+'/git/trees/'):v={'sha':'e'*40,'truncated':False,'tree':[{'path':'.github/workflows/x.yml'}] if self.workflows else []}
                elif path.startswith(m.BASE+'/comments/'):
                    v=next(o for o in self.comments if str(o['id'])==path.split('/')[-1])
                else:raise AssertionError('Unexpected read')
                return 200,v,''
            if method=='POST' and kind=='W' and path==m.BASE+'/git/refs':
                if data['ref'] in self.refs:return 422,{},''
                self.refs[data['ref']]=data['sha'];v=self.ref(data['ref'])
            elif method=='POST' and kind=='R' and path==m.BASE+'/commits/'+self.conf['anchor']+'/comments':
                stamp=datetime.fromtimestamp(self.t,tz=timezone.utc).isoformat().replace('+00:00','Z')
                v={'id':len(self.comments)+1,'body':data['body'],'commit_id':self.conf['anchor'],'path':None,
                   'user':{'type':'Bot','id':91},'created_at':stamp,'updated_at':stamp};self.comments.append(v.copy())
            else:raise AssertionError('Unexpected mutation')
            return 201,v,''
    def run(self):return m.run(lambda *x:self.op('W',*x),lambda *x:self.op('R',*x),self.env,self.conf,lambda:self.t)
    def posts(self):return [x for x in self.log if x[1]=='POST']
class Scope(unittest.TestCase):
    def test_one_pair_then_private_pre_dispatch_comment_immutable_commit(self):
        x=NativeMock();self.assertEqual(x.run(),1);self.assertEqual([a[0] for a in x.posts()],['W','W','R'])
        self.assertEqual([v for k,v in x.refs.items() if 'tags/' in k],[x.conf['target']]*2)
        self.assertEqual(x.comments[0]['commit_id'],x.conf['anchor'])
        self.assertEqual({r[1] for r in x.log},{'GET','POST'})
    def test_any_old_tags_prevent_republish(self):
        x=NativeMock();x.run();x.comments=[] # synthetic storage plane deliberately unavailable
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),3)
    def test_rewind_both_tags_and_simulated_branch_witness_still_holds(self):
        x=NativeMock();x.run()
        for k in list(x.refs):
            if 'tags/' in k:del x.refs[k]
        # Synthetic conformance does not inspect/modify the trading branch. Dropping both refs
        # is enough to demonstrate independent witness holding on a fresh process.
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),3)
    def test_rewind_anchor_ref_denies_before_write(self):
        x=NativeMock();x.refs['refs/heads/main']='f'*40
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),0)
    def test_all_planes_erased_is_outside_guarantee(self):
        x=NativeMock();x.run();x.comments=[]
        x.refs={k:v for k,v in x.refs.items() if not 'tags/' in k}
        self.assertEqual(x.run(),1);self.assertEqual(len(x.posts()),6)
    def test_direct_wrong_input_or_retry_denied(self):
        for field,val in [('GITHUB_ACTOR_ID','0'),('GITHUB_RUN_ATTEMPT','2'),('GITHUB_REF_PROTECTED','false'),('GITHUB_WORKFLOW_SHA','e'*40),('REVIEWED_HEAD','d'*40),('GITHUB_EVENT_NAME','push')]:
            x=NativeMock();x.env[field]=val
            with self.assertRaises(ValueError):x.run()
            self.assertFalse(x.log)
    def test_scope_visibility_and_workflow_presence_hold(self):
        for field,val in [('private',False),('scope',2),('workflows',True)]:
            x=NativeMock();setattr(x,field,val)
            with self.assertRaises(ValueError):x.run()
            self.assertFalse(x.posts())
    def test_hold_on_conflict_404_409_422_and_ambiguous_ack(self):
        for status in (404,409,422,500):
            x=NativeMock()
            x.fault=lambda k,meth,path,data: (status,{},'') if meth=='POST' else None
            with self.assertRaises(ValueError):x.run()
            self.assertEqual(len(x.posts()),1);self.assertFalse(x.comments)
        x=NativeMock()
        def lost(k,met,p,d):
            if met=='POST':
                x.refs[d['ref']]=d['sha'];raise TimeoutError()
        x.fault=lost
        with self.assertRaises(TimeoutError):x.run()
        x.fault=None
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),1);self.assertFalse(x.comments)
    def test_wrong_receipt_or_mismatched_author_holds(self):
        x=NativeMock();x.conf['bot_id']=999
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),3) # private witness persisted, never reattempted
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),3)
    def test_ref_readback_mismatch_cannot_emit_private_comment(self):
        x=NativeMock()
        def bad(k,met,p,d):
            if met=='GET' and '/git/ref/tags/' in p:return 200,{'ref':'wrong','object':{'type':'commit','sha':x.conf['target']}},''
        x.fault=bad
        with self.assertRaises(ValueError):x.run()
        self.assertEqual(len(x.posts()),1)
    def test_foreign_comment_or_pagination_is_not_empty(self):
        for n in (1,2):
            x=NativeMock();x.comments=[{'id':i+10} for i in range(n)]
            with self.assertRaises(ValueError):x.run()
            self.assertEqual(len(x.posts()),0)
    def test_two_concurrent_attempts_only_one_pass(self):
        x=NativeMock();barrier=threading.Barrier(2)
        def start(i):
            barrier.wait()
            try:return x.run()
            except ValueError:return None
        with ThreadPoolExecutor(2) as pool: results=list(pool.map(start,range(2)))
        self.assertEqual(results.count(1),1);self.assertEqual(len(x.comments),1)
        self.assertEqual(len([k for k in x.refs if 'tags/' in k]),2)
    def test_no_expired_unreviewed_manifest(self):
        for field,val in [('expires',0),('synthetic_events_approved',False),('epoch','0'*32),('target','0'*40)]:
            x=NativeMock();x.conf[field]=val
            with self.assertRaises(ValueError):x.run()
            self.assertFalse(x.log)

class Bootstrap(unittest.TestCase):
    def fixture(self):
        x=NativeMock();x.env['APP_SLUG']='synthetic-app'
        raw=m.enc(dict(version='ALFA_MANUAL_APP_CONTENTS_PROOF_V1',synthetic=True,contains_market_or_trade_data=False,head=m.PRIOR_MAIN,run_id=m.PRIOR_RUN,attempt=1,nonce='d'*32))
        p='checks/app-contents-v1/run-'+str(m.PRIOR_RUN)+'.json'; sh=x.conf['target'];base=x.conf['anchor']
        docs={m.BASE+'/commits/'+sh:{'sha':sh,'parents':[{'sha':base}],'files':[{'filename':p,'status':'added'}],'author':{'type':'Bot','login':'synthetic-app[bot]','id':91},
           'commit':{'message':'Synthetic private App write proof [skip ci]','verification':{'verified':True,'reason':'valid'},'author':{'date':m.PRIOR_START},'committer':{'date':m.PRIOR_END}}},
           m.BASE+'/commits?sha=permissions-canary-v1&path='+p+'&per_page=2':[{'sha':sh}],
           m.BASE+'/contents/'+p+'?ref='+sh:{'size':len(raw),'path':p,'type':'file','encoding':'base64','sha':hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw,usedforsecurity=False).hexdigest(),'content':base64.b64encode(raw).decode()}}
        def read(k,met,path,data):
            if path in docs: return 200,docs[path],''
        x.fault=read
        return x,docs
    def test_without_external_config_original_canary_readonly(self):
        x,docs=self.fixture();c=m.derive_fixture(lambda *a:x.op('R',*a),x.env,lambda:m.FRESH_UNTIL-100)
        self.assertEqual((c['anchor'],c['target'],c['bot_id'],c['epoch']),(x.conf['anchor'],x.conf['target'],91,'d'*32))
        self.assertFalse(x.posts())
    def test_changed_author_date_signature_parent_extra_changed_file_or_replaced_source_ref_holds_without_mutation(self):
        for field in ('author','date','signature','parent','extra','history'):
            x,d=self.fixture();o=d[m.BASE+'/commits/'+x.conf['target']]
            if field=='author':o['author']['login']='unknown[bot]'
            elif field=='date':o['commit']['author']['date']='2026-12-22T06:00:00Z'
            elif field=='signature':o['commit']['verification']['verified']=False
            elif field=='parent':o['parents'][0]['sha']='d'*40
            elif field=='extra':o['files'].append({})
            else:next(v for v in d.values() if type(v) is list).append({'sha':'b'*40})
            with self.assertRaises(ValueError):m.derive_fixture(lambda *a:x.op('R',*a),x.env,lambda:m.FRESH_UNTIL-100)
            self.assertFalse(x.posts())
    def test_missing_original_digest_or_epoch_rejects(self):
        x,d=self.fixture();o=next(v for k,v in d.items() if '/contents/' in k);o['sha']='9'*40
        with self.assertRaises(ValueError):m.derive_fixture(lambda *a:x.op('R',*a),x.env,lambda:m.FRESH_UNTIL-100)
        self.assertFalse(x.posts())
    def test_native_deadline_passed_is_hard_hold(self):
        x,d=self.fixture()
        with self.assertRaises(ValueError):m.derive_fixture(lambda *a:x.op('R',*a),x.env,lambda:m.FRESH_UNTIL+1)
        self.assertFalse(x.log)

    def test_wrong_owner_before_any_bootstrap_read(self):
        x,d=self.fixture();x.env['GITHUB_ACTOR_ID']='123456'
        with self.assertRaises(ValueError):m.derive_fixture(lambda *a:x.op('R',*a),x.env,lambda:m.FRESH_UNTIL-100)
        self.assertFalse(x.log)
    def test_comment_body_only_opaque_synthetic_fields(self):
        x=NativeMock();x.run();v=json.loads(x.comments[0]['body'])
        self.assertEqual(set(v),{'v','synthetic','no_market_data','ordinal','seal'})
        self.assertRegex(v['seal'],r'^[0-9a-f]{64}$')
        for value in (x.conf['anchor'],x.conf['target'],x.conf['reviewed'],x.conf['epoch']):
            self.assertNotIn(value,x.comments[0]['body'])
if __name__=='__main__':unittest.main(verbosity=2)
