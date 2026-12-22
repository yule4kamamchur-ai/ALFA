import os,sys,json,tempfile,contextlib,io,unittest,time,copy,hashlib
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import economic_source as e,source_attestation as sa
import alfa_runtime as rt,alfa_target10_shadow as n
from test_alfa_runtime import fixture
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt

repo=e.REPO;build='1'*40;seg='2'*64
def ident(i):return dict(repo_id=1503999681,repo=repo,ref=e.MAIN,workflow=repo+'/.github/workflows/alfa-paper.yml@'+e.MAIN,build=build,run=i,attempt=1)
def mkgen():
    return dict(version='ALFA_NEW_INDEPENDENT_SEGMENT_GENESIS_V1',legacy_archive_digest='d'*64,settled_funding=None,funding_provenance='UNKNOWN_UNTIL_NATIVE_SETTLEMENT',d_activation='HOLD_PENDING_INDEPENDENT_NATIVE_FEED_AND_APPROVED_D_MODULE',segment_id=seg,native_abc_genesis=n.new_ledger(),native_cycles=0,separate_from_prior_realized=True,models={k:dict(segment_book_id=e.h([seg,k]),opening_usdt=100,stage='NOT_ADVANCED',economic_results=None) for k in 'ABCD'})
def seed():return e.seed(seg,mkgen(),'a'*40,1791000000000)
def issue(s,i,**kw):
    now=int(time.time());c={'iss':sa.ISSUER,'sub':'repo:yule4kamamchur-ai@286479969/ALFA@1503999681:environment:'+sa.ENV,'aud':sa.audience(s),'exp':now+300,'iat':now,'nbf':now-1,'jti':'test-id',
                'repository':repo,'repository_id':'1503999681','repository_owner_id':sa.OWNER,'repository_visibility':'public','ref':'refs/heads/main',
                'ref_type':'branch','sha':build,'workflow_ref':ident(i)['workflow'],'workflow_sha':build,'run_id':str(i),'run_attempt':'1',
                'event_name':'workflow_dispatch','environment':sa.ENV,'runner_environment':'github-hosted'}
    c.update(kw);return jwt.encode(c,KEY,algorithm='RS256',headers={'kid':'fixture-only'})
KEY=rsa.generate_private_key(public_exponent=65537,key_size=2048)
CLIENT=SimpleNamespace(get_signing_key=lambda kid:SimpleNamespace(key=KEY.public_key()))
def verify(tok,**k):return sa.attest(tok,jwk_client=CLIENT,**k)
def testsources(ret_memory=False,*,cycles=(711,712,713)):
    from uuid import UUID
    with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'GITHUB_ACTIONS':'false','GITHUB_RUN_ATTEMPT':'1'},clear=False):
        root=Path(td)/'.alfa-state';root.mkdir();(root/'identity.json').write_text(json.dumps(dict(rt.IDENTITY,instance='87ce9395a35a493788c238a09162ebd1')))
        out=[];calls=[]
        for i in cycles:
            os.environ['GITHUB_RUN_ID']=str(i)
            def runner(*args,**kw):
                calls.append(i)
                return rt.run_one(*args,**kw)
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                cap=e.capture_one(runner,(root,),dict(bootstrap=i==711,fetcher=fixture),ident(i))
            assert cap.stage is not None,cap.status
            raw=(root/'current'/rt.STATE).read_bytes()
            memory=(root/'current'/rt.MEMORY).read_bytes();book,*_=rt.validate_pair(json.loads(raw),json.loads(memory))
            assert json.loads(raw)==cap.primary and e.KIND.encode() not in raw
            obj=copy.deepcopy(dict(repo_id=1503999681,ref=e.SOURCE,run=i,run_attempt=1,build=build,commit=('%040x'%i),
                parent='a'*40 if i==711 else ('%040x'%(i-1)),git_blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest(),
                bytes_sha256=e.digest(raw),memory_blob=e.hashlib.sha1(b'blob '+str(len(memory)).encode()+b'\0'+memory).hexdigest(),lifetime=[book['started_ts'],book['cycles']],run_completed_success=True,persisted_exact_commit=True))
            out.append((cap.stage,raw,obj,issue(e.digest(cap.stage),i))+((memory,) if ret_memory else ()))
        assert calls==list(cycles)
    return out
class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.rows=testsources()
    def verified(self,t):return e.source_record(t[0],t[1],t[2],t[3],audited_build=build,attest=verify)
    def test_three_native_abc_economic_transitions_generated_only(self):
        p=seed()
        for i,t in enumerate(self.rows,1):
            last=e.digest(e.encoded(p));p=e.advance_abc(p,expected_prior_sha256=last,verified_stage=self.verified(t),source=t[2])
            self.assertEqual(p['ordinal'],i);self.assertEqual(p['previous_sha256'],last)
            self.assertEqual(set(p['abc']['receipts'][-1]['accounts']),set('ABC'));self.assertEqual([b['cycles'] for b in p['abc']['books'].values()],[i]*3)
            self.assertNotIn('D',p['abc']['books'])
            for a in 'ABC':self.assertEqual(p['abc']['receipts'][-1]['accounts'][a]['balance_usdt'],100.0)
    def test_same_counts_price_tamper_blocked_by_oidc(self):
        st,raw,s,tok=self.rows[0];x=e.only_safely(st);m=x['decisions']['market'];first=next(iter(m.values()));first['quote']['bid']+=1
        with self.assertRaises(sa.Invalid):self.verified((e.encoded(x),raw,s,tok))
    def test_source_immutability(self):
        st,raw,s,tok=self.rows[0]
        for k,v in [('git_blob','b'*40),('run_completed_success',False),('persisted_exact_commit',False),('run',555)]:
            with self.subTest(k=k),self.assertRaises(e.Hold):self.verified((st,raw,{**s,k:v},tok))
        with self.assertRaises(e.Hold):self.verified((st,raw+b' ',s,tok))
    def test_bound_ordinary_claims(self):
        st,raw,s,_=self.rows[0];d=e.digest(st)
        for k,v in [('run_attempt','2'),('ref','refs/heads/next'),('runner_environment','self-hosted'),('environment','other'),('workflow_sha','c'*40),('repository_id','1'),('event_name','pull_request'),('aud',sa.audience('f'*64)),('exp',int(time.time())-100)]:
            with self.subTest(k=k),self.assertRaises(sa.Invalid):self.verified((st,raw,s,issue(d,711,**{k:v})))
    def test_prior_state_and_duplicate(self):
        p=seed();row=self.verified(self.rows[0]);s=self.rows[0][2]
        with self.assertRaises(e.Hold):e.advance_abc(p,expected_prior_sha256='e'*64,verified_stage=row,source=s)
        p=e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=row,source=s)
        with self.assertRaises(e.Hold):e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=row,source=s)
    def test_nonempty_seed_refused(self):
        x=mkgen();x['native_abc_genesis']['books']['A']['old_history']=[1]
        with self.assertRaises(e.Hold):e.seed(seg,x,'a'*40,1791000000000)
    def test_confirmed_first_gap_only(self):
        p=seed();row=self.verified(self.rows[0]);s={**self.rows[0][2],'parent':'b'*40}
        with self.assertRaises(e.Hold):e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=row,source=s)
        row=self.verified((self.rows[0][0],self.rows[0][1],s,self.rows[0][3]))
        g=dict(direct_compare_verified=True,base=p['source'],merge_base=p['source'],head=s['parent'],behind=0,ahead=12,receipt_sha256='d'*64)
        p=e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=row,source=s,initial_ancestry=g)
        self.assertIsNone(p['first_gap']['intervening_net_usdt'])
        with self.assertRaises(e.Hold):e.advance_abc(p,expected_prior_sha256=e.digest(e.encoded(p)),verified_stage=self.verified(self.rows[1]),source={**self.rows[1][2],'parent':'b'*40},initial_ancestry=g)
    def test_no_raw_token_in_encoded_state(self):
        t=self.rows[0];row=self.verified(t)
        self.assertNotIn(t[3].encode(),row.sealed_bytes)
if __name__=='__main__':unittest.main()

