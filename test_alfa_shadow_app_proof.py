import base64,hashlib,json,types,unittest
from importlib import import_module
from ops import alfa_shadow_app_proof as p
HEAD='a'*40; COMMIT='b'*40; NONCE='d'*32
ctx={'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681','GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1','GITHUB_WORKFLOW_REF':'yule4kamamchur-ai/ALFA/.github/workflows/alfa-shadow-app-proof.yml@refs/heads/main','GITHUB_SHA':HEAD,'GITHUB_RUN_ID':'314159','GITHUB_ACTIONS':'true','REVIEWED_HEAD':HEAD}
class Fake:
 def __init__(self):
  self.calls=[];self.blob=None;self.repository_count=1;self.is_private=True;self.bad_oid=False;self.lost=False;self.absent_when_lost=False;self.readonly=False;self.collision=False;self.corrupt=False;self.head_mismatch=False;self.bad_meta=False;self.partial=False;self.conflict=False
 def __call__(self,m,path,payload=None):
  self.calls.append((m,path))
  own='/repos/yule4kamamchur-ai/ALFA-SHADOW-LOG'
  leaf='checks/app-contents-v1/run-314159.json'
  if path==own and m=='GET':return dict(id=1505167913,full_name='yule4kamamchur-ai/ALFA-SHADOW-LOG',private=self.is_private,visibility='private')
  if path=='/installation/repositories?per_page=100' and m=='GET':return dict(total_count=self.repository_count,repositories=[dict(id=1505167913,full_name='yule4kamamchur-ai/ALFA-SHADOW-LOG',private=True)])
  if path==own+'/contents/'+leaf and m=='PUT':
   if self.readonly:raise p.HTTPError('',403,'',{},None)
   if self.conflict:raise p.HTTPError('',409,'',{},None)
   assert set(payload)=={'branch','message','content'} and payload['branch']=='permissions-canary-v1'
   self.blob=base64.b64decode(payload['content'])
   if self.lost:
    if self.absent_when_lost:self.blob=None
    raise TimeoutError('fixture')
   return {'commit':{'sha':COMMIT},'content':{'path':leaf,'sha':p.oid(self.blob),'type':'file'}}
  if path.startswith(own+'/commits?') and m=='GET':
   assert 'permissions-canary-v1' in path and '314159' in path
   return [] if self.blob is None else [{'sha':COMMIT}]
  if path.startswith(own+'/contents/'+leaf+'?ref=') and m=='GET':
   if self.blob is None and not self.collision:raise p.HTTPError('',404,'',{},None)
   blob=b'existing' if self.blob is None else self.blob
   if self.corrupt and 'permissions-canary-v1' not in path:blob+=b'bad'
   return dict(type='file',path=leaf,size=len(blob),encoding='base64',sha='5'*40 if self.bad_oid else p.oid(blob),content=base64.b64encode(blob).decode())
  if path==own+'/commits/'+COMMIT and m=='GET':
   return dict(sha=COMMIT,parents=[{'sha':'e'*40}],files=[dict(filename=leaf,status='modified' if self.bad_meta else 'added')])
  raise AssertionError('unexpected endpoint: '+str((m,path)))
def proof(f,**overrides):
 env={**ctx,**overrides};return p.prove(f,env,lambda:NONCE)
class AppProofTests(unittest.TestCase):
 def test_fresh_exact_one_write_immutable_read(self):
  f=Fake();proof(f);self.assertEqual(sum(m=='PUT' for m,_ in f.calls),1);self.assertIn('?ref='+COMMIT,' '.join(x[1] for x in f.calls));self.assertTrue(all('checkpoint' not in s and 'alfa-runtime' not in s for _,s in f.calls))
  v=json.loads(f.blob);self.assertIs(v['synthetic'],True);self.assertIs(v['contains_market_or_trade_data'],False)
 def test_prior_file_is_not_new_write(self):
  f=Fake();f.collision=True
  with self.assertRaises(Exception):proof(f)
  self.assertEqual(sum(m=='PUT' for m,_ in f.calls),0)
 def test_wrong_scope_or_public(self):
  for attr,val in [('repository_count',2),('is_private',False)]:
   f=Fake();setattr(f,attr,val)
   with self.assertRaises(Exception):proof(f)
   self.assertFalse(any(m=='PUT' for m,_ in f.calls))
 def test_wrong_dispatch_no_network(self):
  for k,v in [('GITHUB_RUN_ATTEMPT','2'),('GITHUB_REPOSITORY_ID','0'),('GITHUB_REF','refs/heads/test'),('REVIEWED_HEAD','c'*40),('GITHUB_EVENT_NAME','pull_request'),('GITHUB_RUN_ID','0')]:
   f=Fake()
   with self.assertRaises(Exception):proof(f,**{k:v})
   self.assertEqual(f.calls,[])
 def test_lost_ack_only_single_put(self):
  f=Fake();f.lost=True;proof(f);self.assertEqual(sum(m=='PUT' for m,_ in f.calls),1);self.assertIn('?ref='+COMMIT,' '.join(x[1] for x in f.calls))
 def test_lost_ack_but_missing_file_never_passes(self):
  f=Fake();f.lost=True;f.absent_when_lost=True
  with self.assertRaises(Exception):proof(f)
  self.assertEqual(sum(m=='PUT' for m,_ in f.calls),1)
 def test_auth_concurrency_do_not_pass(self):
  for attr in ['readonly','conflict']:
   f=Fake();setattr(f,attr,True)
   with self.assertRaises(Exception):proof(f)
   self.assertEqual(sum(m=='PUT' for m,_ in f.calls),1)
 def test_immutable_read_metadata_and_commit(self):
  for attr in ['bad_oid','bad_meta','corrupt']:
   f=Fake();setattr(f,attr,True)
   with self.assertRaises(Exception):proof(f)
   self.assertEqual(sum(m=='PUT' for m,_ in f.calls),1)

if __name__=='__main__':unittest.main()
