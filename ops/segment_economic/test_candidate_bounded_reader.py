"""Focused mock/fixture tests: no live GitHub calls or scanner."""
import gzip,json,unittest,sys
from unittest.mock import patch
from types import SimpleNamespace as NS
import candidate_bounded_reader as r
import candidate_bounded_pilot as p
from test_candidate_bounded_pilot import scenario,NOW,BUILD
TOKEN='fixture-public-read-token'
STEP='Read private receipt'
def rawrun(d):
    return dict(id=d['id'],run_number=d['number'],head_sha=d['build'],workflow_id=d['workflow'],
        path=d['path'],run_attempt=d['attempt'],event=d['event'],head_branch=d['branch'],
        status=d['status'],conclusion=d['conclusion'],repository={'id':d['repo']},
        head_repository={'id':d['head_repo']},actor={'id':d['actor']},triggering_actor={'id':d['trigger']},
        created_at=r.iso(d['created']),updated_at=r.iso(d['updated']))
def rawjob(d):
    return dict(id=d['id'],run_id=d['run_id'],run_attempt=d['attempt'],head_sha=d['build'],
        name=d['name'],status=d['status'],conclusion=d['conclusion'],started_at=r.iso(d['started']),
        completed_at=r.iso(d['completed']),steps=d['steps'])
def log(line,t=NOW-470):return r.iso(t)+' '+line+'\n'
class MockGit:
    def __init__(self):self.commits={};self.leaves={}
    def commit_info(self,head):return self.commits[head]
    def _read_checked_leaf(self,head,path,absent):return self.leaves[head,path]
    def leaf(self,head,path,raw):
        self.leaves[head,path]=(r.blob(raw),raw);return self.leaves[head,path][0]
    def add(self,head,parent,entries):
        self.commits[head]=(parent,[dict(filename=k,sha=self.leaf(head,k,b),status='added') for k,b in entries.items()])
def fixture_record(g,scope,old,previous_ack):
    ord=old['ordinal']+1;head='c'*40;prefix=r.path_prefix(scope,ord)
    source=dict(repo_id=p.REPO,ref='refs/heads/alfa-runtime',run=100,run_attempt=1,build=BUILD,
        commit='d'*40,parent=old['source'],run_completed_success=False,persisted_exact_commit=True)
    rec=dict(version=p.VERSION,scope=scope,ordinal=ord,source=source,stage_sha256='e'*64,
             ordinary_native_stage={'fixture':1},model_executions=None,financial_results=None)
    rb=gzip.compress(p.enc(rec).encode(),mtime=0)
    ctrl=dict(version=p.VERSION,scope=scope,ordinal=ord,expected_parent=old['head'],
         parent_control_sha256=old['control'],parent_receipt_sha256=old['receipt'],previous_ack=previous_ack,
         source_commit=source['commit'],source_build=BUILD,source_run=100,source_number=2900,
         record=prefix+'receipt-'+r.digest(rb)+'.json.gz',record_sha256=r.digest(rb),
         record_git_blob=r.blob(rb),stage_sha256=rec['stage_sha256'])
    g.add(head,old['head'],{prefix+'control.json':p.enc(ctrl).encode(),ctrl['record']:rb})
    return head,ctrl,rec
def lane(permit,scope,rid=100,n=2900):
    return {'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':str(p.OWNER),'GITHUB_REPOSITORY':r.REPO,
        'GITHUB_REPOSITORY_ID':str(p.REPO),'GITHUB_REF':'refs/heads/main',
        'GITHUB_WORKFLOW_REF':r.REPO+'/'+p.PATH+'@refs/heads/main','GITHUB_SHA':BUILD,
        'GITHUB_WORKFLOW_SHA':BUILD,'GITHUB_ACTOR':'owner','GITHUB_TRIGGERING_ACTOR':'owner',
        r.READ_ENV:'true',r.PERMIT_ENV:p.enc(permit),r.DIGEST_ENV:scope,
        'GITHUB_RUN_NUMBER':str(n),'GITHUB_RUN_ID':str(rid),
        'ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID':str(p.GEN_RUN),'ALFA_CANDIDATE_ONLY_ACK':permit['genesis_ack'],
        'PUBLIC_SOURCE_READ_TOKEN':TOKEN,'PRIVATE_WITNESS_TOKEN':'fixture-read-token-private'}
class Test(unittest.TestCase):
    def test_metadata_strict(self):
        a=scenario();raw=rawrun(a[2][0]);self.assertEqual(r.normalize_run(raw),a[2][0])
        raw['run_attempt']=True
        with self.assertRaises(p.Hold):r.normalize_run(raw)
        self.assertEqual(r.normalize_job(rawjob(a[3]['job'])),a[3]['job'])
    def test_log_exact(self):
        x=scenario(1)[4][0]
        self.assertEqual(r.ack_from_log(log(x['log']),x['job'])[0],x['log'])
    def test_log_duplicate_uncanonical(self):
        line=scenario(1)[4][0]['log']
        for value in (log(line)+log(line),log('echo '+line),log(line+' '),line,
                      log(line.replace('"ordinal":2','"ordinal":2,"ordinal":2'))):
            with self.subTest(value=value[:30]),self.assertRaises(p.Hold):r.ack_from_log(value)
    def test_log_outside_job(self):
        x=scenario(1)[4][0]
        with self.assertRaises(p.Hold):r.ack_from_log(log(x['log'],NOW),x['job'])
    def test_redirect_no_auth(self):
        calls=[]
        def http(url,headers,limit):
            calls.append((url,headers,limit))
            if len(calls)==1:return 302,{'Location':'https://fixture.actions.githubusercontent.com/log?sig=fixture'},b''
            return 200,{},b'fixture'
        self.assertEqual(r.download_log(TOKEN,20,http=http),'fixture')
        self.assertEqual(calls[0][1]['Authorization'],'Bearer '+TOKEN)
        self.assertNotIn('Authorization',calls[1][1]);self.assertNotIn('Cookie',calls[1][1])
    def test_redirect_host_and_second_redirect(self):
        for u in ('http://fixture.actions.githubusercontent.com/log','https://evil.example/a',
                  'https://fixture.actions.githubusercontent.com.evil.example/a',
                  'https://fixture.actions.githubusercontent.com:444/a'):
            with self.subTest(u=u),self.assertRaises(p.Hold):
                r.download_log(TOKEN,20,http=lambda *args:(302,{'Location':u},b''))
        with self.assertRaises(p.Hold):
            r.download_log(TOKEN,20,http=lambda *args:(302,{'Location':'https://fixture.actions.githubusercontent.com/a'},b''))
    def test_listing_detail(self):
        row=scenario()[2][0];calls=[]
        def fetch(url,headers):
            calls.append(url);self.assertEqual(headers['Authorization'],'Bearer '+TOKEN)
            if '/workflows/' in url:return {'total_count':1,'workflow_runs':[rawrun(row)]}
            return rawrun(row)
        pub=r.Public(TOKEN,fetch);rows=pub.listing(p.WORKFLOW,NOW-100)
        self.assertEqual(pub.checked_number(rows,2900),[row]);self.assertEqual(len(calls),2)
    def test_listing_missing_or_duplicate(self):
        row=scenario()[2][0]
        for payload in ({'total_count':1,'workflow_runs':[]},
                        {'total_count':2,'workflow_runs':[rawrun(row),rawrun(row)]},
                        {'total_count':901,'workflow_runs':[]}):
            pub=r.Public(TOKEN,lambda *args,**kw:payload)
            with self.subTest(payload=payload['total_count']),self.assertRaises(p.Hold):pub.listing(p.WORKFLOW,NOW-100)
    def test_run_listing_collision_and_detail_drift(self):
        row=scenario()[2][0];pub=r.Public(TOKEN,lambda *args,**kw:rawrun({**row,'attempt':2}))
        with self.assertRaises(p.Hold):pub.checked_number([row,{**row,'id':row['id']+1}],2900)
        with self.assertRaises(p.Hold):pub.checked_number([row],2900)
    def test_verifier_endpoint_job(self):
        x=scenario(1)[4][0];v=x['verifier'];j=x['job']
        def fetch(url,headers):
            if '/attempts/1/jobs' in url:return {'total_count':1,'jobs':[rawjob(j)]}
            if '/actions/jobs/' in url:return rawjob(j)
            return rawrun(v)
        def http(url,headers,limit):
            if url.startswith(r.API):return 302,{'Location':'https://fixture.actions.githubusercontent.com/log'},b''
            return 200,{},log(x['log']).encode()
        out=r.Public(TOKEN,fetch,http=http).verifier(v,STEP)
        self.assertEqual(out[0],j);self.assertEqual(out[1],x['log'])
    def test_verifier_selection_ambiguous(self):
        a=scenario(1);x=a[4][0];v=x['verifier'];source=x['source_listing'][0];current=a[2][0]
        pub=NS(verifier=lambda row,step:(x['job'],x['log'],r.ack_from_log(log(x['log']))[1]))
        self.assertEqual(set(r.select_verifiers(pub,a[0],[v],[source],current)),{source['id']})
        with self.assertRaises(p.Hold):r.select_verifiers(pub,a[0],[v,{**v,'id':v['id']+1}],[source],current)
        with self.assertRaises(p.Hold):r.select_verifiers(pub,a[0],[],[source],current)
    def test_verifier_post_creation_duplicate(self):
        a=scenario(1);x=a[4][0];v=x['verifier'];source=x['source_listing'][0];current=a[2][0]
        pub=NS(verifier=lambda row,step:(x['job'],x['log'],r.ack_from_log(log(x['log']))[1]))
        later={**v,'id':999,'created':current['created']+1}
        with self.assertRaises(p.Hold):r.select_verifiers(pub,a[0],[v,later],[source],current)
        with self.assertRaises(p.Hold):r.select_verifiers(pub,a[0],[later],[],current)
    def test_listing_drift(self):
        row=scenario()[2][0]
        pub=NS(listing=lambda workflow,start:[{**row,'attempt':2}])
        with self.assertRaises(p.Hold):r.compare_listing(pub,[row],p.WORKFLOW,NOW-60)
    def test_lane_digest_writer_credentials(self):
        a=scenario();env=lane(a[0],a[1]);self.assertEqual(r.load_lane(env,NOW)[2:],(100,2900))
        for k,value in ((r.DIGEST_ENV,'0'*64),('PRIVATE_REF_TOKEN','fixture'),('GITHUB_RUN_ATTEMPT','2')):
            with self.subTest(k=k),self.assertRaises(p.Hold):r.load_lane({**env,k:value},NOW)
    def test_walk_receipt_bytes_parent(self):
        a=scenario();old=a[3]['tip'];g=MockGit();head,ctrl,rec=fixture_record(g,a[1],old,a[0]['genesis_ack'])
        rows=r.walk(g,head,a[1],1,old)
        archive=NS(MAX_RECEIPT=8_000_000,unzip=lambda raw,limit:json.loads(gzip.decompress(raw)))
        cv=NS(completed_source=lambda pin,rec,env:(None,rec['source']))
        t=r.verify_receipt(rows[0],old,a[1],a[0]['genesis_ack'],{},cv,archive,None)
        self.assertEqual(t['head'],head);self.assertEqual(t['receipt'],ctrl['record_sha256'])
        with self.assertRaises(p.Hold):r.walk(g,head,a[1],0,old)
        g.commits[head]=('9'*40,g.commits[head][1])
        with self.assertRaises(p.Hold):r.walk(g,head,a[1],1,old)
        g.commits[head]=(old['head'],g.commits[head][1]);g.leaves[head,ctrl['record']]=(r.blob(b'altered'),b'altered')
        with self.assertRaises(p.Hold):r.walk(g,head,a[1],1,old)
    def test_native_compare(self):
        a=scenario();base=a[3]['tip']['source'];source=dict(parent='7'*40,commit='8'*40,run=100,build=BUILD)
        api=NS(get=lambda suffix:dict(status='ahead',base_commit={'sha':base},merge_base_commit={'sha':base},behind_by=0,ahead_by=3))
        self.assertEqual(r.ancestry(base,source,api)['ahead'],3)
        api.get=lambda suffix:dict(status='diverged',base_commit={'sha':base},merge_base_commit={'sha':base},behind_by=1,ahead_by=3)
        with self.assertRaises(p.Hold):r.ancestry(base,source,api)
    def test_first_host_entrypoint_mocked(self):
        a=scenario();old=a[3]['tip'];g=MockGit();pin=NS(commitment=lambda:'f'*64,
            ref=lambda:'refs/heads/original',tags=lambda source:('refs/tags/orig-once','refs/tags/orig-source'))
        oldver='ORIGINAL_FIXTURE';prefix='decision-observation/v2/candidate-only/'+pin.commitment()+'/'
        rb=b'fixture-immutable-old-receipt';rp=prefix+'receipt.json.gz'
        cb=p.enc(dict(record=rp,record_sha256=r.digest(rb),record_git_blob=r.blob(rb))).encode()
        g.leaf(old['head'],prefix+'control.json',cb);g.leaf(old['head'],rp,rb)
        old.update(control=r.digest(cb),receipt=r.digest(rb));proof=p.h([oldver,pin.commitment(),old['head'],old['control']])
        permit=a[0];permit.update(genesis_ack=proof,genesis_tip_commitment=p.tip_commitment(old))
        scope=p.h([p.VERSION,'permit',permit]);env=lane(permit,scope);calls=[]
        meta={x['id']:x for x in (a[2][0],a[3]['source'],a[3]['reader'])}
        h=NS(PRIVATE='/repos/fixture/private',PUB=r.BASE,OLD_REF='refs/heads/old',
             ref_path=lambda base,ref:base+'/git/matching-refs/'+ref,public_tag=lambda pin:'refs/tags/old-public')
        def fetch(url,headers):
            calls.append(url)
            if '/matching-refs/' in url:return []
            if '/workflows/' in url:
                return {'total_count':1,'workflow_runs':[rawrun(a[2][0])]} if '/workflows/'+str(p.WORKFLOW)+'/' in url else {'total_count':0,'workflow_runs':[]}
            if '/actions/runs/' in url:return rawrun(meta[int(url.rsplit('/',1)[1])])
            if '/actions/jobs/' in url:return rawjob(a[3]['job'])
            if '/compare/' in url:return dict(status='ahead',base_commit={'sha':old['source']},
                 merge_base_commit={'sha':old['source']},behind_by=0,ahead_by=7)
            raise AssertionError('unexpected URL')
        cv=NS(verify_receipt=lambda env,**kw:(proof,pin,{'commit':old['source'],'run':old['source_run'],'build':old['build']},old['control']),
              ref=lambda base,ref,token:(old['head'] if ref==pin.ref() else p.GEN_BUILD if ref=='refs/tags/old-public' else p.BASELINE))
        ce=NS(old_reader=lambda env,pin,**kw:(g,None));source=dict(run=100,build=BUILD,parent='7'*40,commit='9'*40)
        src=NS(once=fetch,current_source=lambda env,get:(b'fixture',source),get_public=lambda path,env:None)
        modules=dict(ordinary_source=src,candidate_only_verify=cv,candidate_only_entrypoint=ce,
                     candidate_only_host=h,candidate_only_pilot=NS(PREFIX='decision-observation/v2/candidate-only/',VERSION=oldver),
                     economic_archive=NS())
        with patch.dict(sys.modules,modules),patch.object(r.time,'time',return_value=NOW):out=r.read(env)
        self.assertEqual(out['ordinal'],2);self.assertEqual(out['expected_head'],old['head'])
        self.assertEqual(out['gap']['status'],'UNKNOWN_NOT_BACKFILLED');self.assertTrue(calls)
if __name__=='__main__':unittest.main()
