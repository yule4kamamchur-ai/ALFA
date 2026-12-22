"""Bounded manual isolated private source receipt and new segment genesis; no scanner, trade or promotion.
No background schedule, no branch rewrite, no economic outcome across the old gap.
"""
import base64,hashlib,json,os,re,sys,time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,build_opener,HTTPRedirectHandler
ROOT=Path(__file__).resolve().parents[2]
if str(Path(__file__).resolve().parent) not in sys.path:sys.path.insert(0,str(Path(__file__).resolve().parent))
if str(ROOT) not in sys.path:sys.path.append(str(ROOT))
from private_fence import Scope,Step,h,hx,Hold,check,index,Witness,Tail,scope_tuple
import github_prepare_segment as gp, github_witness_tail as gt
from segmented_cutover import Pins,OLD_REPO,SOURCE_REPO,NEW,PILOT,encode,sha,git_oid,ipos
from alfa_target10_shadow import new_ledger
BASE=gp.DBASE;REF=NEW.removeprefix('refs/heads/');FULL=BASE[7:]
OWNER='286479969';PUB=gp.SBASE[7:]
WF='.github/workflows/alfa-private-segment-first.yml'
Q='mutation Segment($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){clientMutationId commit{oid} ref{name prefix target{oid} repository{databaseId nameWithOwner isPrivate}}}}'
MAX_END=1797922800  # 22 Dec 2026 07:00 UTC / 09:00 Kyiv
def exact_config(raw):
    check(type(raw) is str and len(raw)<=6000,'HOLD_CONFIG')
    d=json.loads(raw)
    required={'v','pilot_commit','pilot_blob','pilot_envelope_sha256','pilot_inner_sha256','book_sha256','anchor_commit',
      'baseline_comment_id','baseline_comment_body_sha256','bot_id','installation_id','source_commit','source_run_id','expires_unix'}
    check(type(d) is dict and set(d)==required and raw==encode(d).decode() and d['v']=='ALFA_PRIVATE_SEGMENT_EPOCH_V1','HOLD_CONFIG')
    check(all(hx(d[k],40) for k in ('pilot_commit','pilot_blob','anchor_commit','source_commit')) and
          all(hx(d[k],64) for k in ('pilot_envelope_sha256','pilot_inner_sha256','baseline_comment_body_sha256')) and
          all(ipos(d[k]) for k in ('baseline_comment_id','bot_id','installation_id','source_run_id','expires_unix')) and
          type(d['book_sha256']) is dict and set(d['book_sha256'])==set('ABC') and all(hx(x,64) for x in d['book_sha256'].values()),
          'HOLD_CONFIG_PIN_TYPE')
    check(d['anchor_commit']!=d['pilot_commit'] and d['expires_unix']<=MAX_END,'HOLD_CONFIG_DEADLINE')
    return d
def owner_gate(e,cfg,now):
    ck={'GITHUB_ACTOR_ID':OWNER,'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':PUB,'GITHUB_REPOSITORY_ID':str(SOURCE_REPO),
        'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_RUN_ATTEMPT':'1','GITHUB_WORKFLOW_REF':PUB+'/'+WF+'@refs/heads/main'}
    check(all(e.get(k)==v for k,v in ck.items()) and e.get('GITHUB_TRIGGERING_ACTOR')==e.get('GITHUB_ACTOR') and
        type(e.get('GITHUB_ACTOR')) is str and bool(e['GITHUB_ACTOR']) and
        hx(e.get('REVIEWED_HEAD'),40) and e['REVIEWED_HEAD']==e.get('GITHUB_SHA')==e.get('GITHUB_WORKFLOW_SHA')
        and type(e.get('GITHUB_RUN_ID')) is str and re.fullmatch('[1-9][0-9]{0,17}',e['GITHUB_RUN_ID'])
        and e.get('WRITER_INSTALLATION_ID')==e.get('WITNESS_INSTALLATION_ID')==str(cfg['installation_id']) and
        now()<cfg['expires_unix']<=now()+7200 and e.get('SOURCE_COMMIT')==cfg['source_commit']
        and e.get('SOURCE_RUN_ID')==str(cfg['source_run_id']),'HOLD_OWNER_BUILD_OR_SCOPE')
def scope_from(d):
    # Fixed authorization material only; changing an operator deadline/source input must not generate a fresh grant.
    material=[OLD_REPO,NEW,d['pilot_commit'],d['pilot_blob'],d['pilot_envelope_sha256'],d['pilot_inner_sha256'],d['book_sha256'],
              d['anchor_commit'],d['baseline_comment_id'],d['baseline_comment_body_sha256'],d['bot_id'],d['installation_id']]
    return Scope(OLD_REPO,d['installation_id'],d['bot_id'],h(['epoch',material])[:32],d['anchor_commit'],d['pilot_commit'],0,h(['baseline',material]),d['pilot_envelope_sha256'])
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a):return None
def bounded_graphql(obj,expected):
    if type(obj) is not dict or set(obj)!={'query','variables'} or obj.get('query')!=Q:return False
    x=obj.get('variables');i=(x or {}).get('input') if type(x) is dict else None
    if type(x) is not dict or set(x)!={'input'} or type(i) is not dict or set(i)!={'branch','expectedHeadOid','message','clientMutationId','fileChanges'}:return False
    ch=i['fileChanges']
    if (i['branch']!={'repositoryNameWithOwner':FULL,'branchName':REF} or i['expectedHeadOid']!=expected or
        i['message']!={'headline':'Private observation segment: first audited source receipt'} or not hx(i['clientMutationId'],64)
        or type(ch) is not dict or set(ch)!={'additions'} or type(ch['additions']) is not list or len(ch['additions'])!=4):return False
    paths=set()
    for a in ch['additions']:
        if type(a) is not dict or set(a)!={'path','contents'} or type(a['path']) is not str or type(a['contents']) is not str or len(a['contents'])>80000:return False
        try:b=base64.b64decode(a['contents'],validate=True)
        except ValueError:return False
        if not b or base64.b64encode(b).decode()!=a['contents']:return False
        p=a['path']
        if p in paths or not (p in ('decision-observation/v1/baseline.json','decision-observation/v1/new-segment-genesis.json','decision-observation/v1/first-control.json') or re.fullmatch(r'decision-observation/v1/records/[a-f0-9]{64}\.json',p)):return False
        paths.add(p)
    return {'decision-observation/v1/baseline.json','decision-observation/v1/new-segment-genesis.json','decision-observation/v1/first-control.json'}<=paths
def actual_lane(token,lane,until,expected,anchor):
    check(type(token) is str and 0<len(token)<=4000 and lane in ('refs','witness','readonly') and hx(expected,40) and hx(anchor,40),'HOLD_TOKEN')
    op=build_opener(NoRedirect())
    def call(method,path,body=None):
        check(time.monotonic()<until,'HOLD_DEADLINE')
        # Git ref/tag/branch and review-anchored opaque witness only. GraphQL accepts a single exact mutation shape below.
        allowed=(method=='GET' and body is None and (path==BASE or path.startswith(BASE+'/') or path=='/installation/repositories?per_page=100'))
        if method=='POST':
            allowed=(lane=='refs' and path==BASE+'/git/refs' and type(body) is dict and set(body)=={'ref','sha'} and body.get('sha')==expected
                   and (body.get('ref')==NEW or re.fullmatch(r'refs/tags/alfa-fence-[a-f0-9]{64}',str(body.get('ref'))))) or (
                lane=='witness' and path==BASE+'/commits/'+anchor+'/comments' and type(body) is dict
                and set(body)=={'body'} and re.fullmatch(r'\{"ordinal":1,"seal":"[0-9a-f]{64}","v":"ALFA_PR13_PRE_V1"\}',str(body['body']))) or (
                lane=='refs' and path=='/graphql' and bounded_graphql(body,expected))
        check(allowed and len(path)<500 and '..' not in path and re.fullmatch(r'[/A-Za-z0-9_?=&.\-]+',path),'HOLD_PROVIDER_ROUTE')
        request=Request('https://api.github.com'+path,method=method,data=None if body is None else encode(body),headers={
            'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','Content-Type':'application/json',
            'User-Agent':'ALFA-bounded-private-segment','X-GitHub-Api-Version':'2022-11-28'})
        with op.open(request,timeout=min(7,max(.1,until-time.monotonic()))) as response:
            out=response.read(1550001);status=response.status;link=response.headers.get('Link','')
        check(len(out)<=1550000 and time.monotonic()<until,'HOLD_DEADLINE_OR_BYTES')
        return status,json.loads(out),link
    return call
class Provider:
    def __init__(self,r,w,s,deadline):self.r,self.w,self.s,self.deadline=r,w,s,deadline
    def call(self,l,m,p,b=None,expected=200):
        check(time.monotonic()<self.deadline,'HOLD_TOTAL_DEADLINE');status,obj,links=l(m,p,b)
        check(status==expected,'HOLD_PROVIDER_RESPONSE');return obj,links
    def get(self,p):return self.call(self.r,'GET',p)[0]
    def checked_scope(self):
        for l in (self.r,self.w):
            def g(p):return self.call(l,'GET',p)[0]
            gp.ensure_meta(g,BASE,OLD_REPO,True)
            x=g('/installation/repositories?per_page=100')
            a=x.get('repositories',[]);check(x.get('total_count')==1 and len(a)==1 and a[0].get('id')==OLD_REPO and
                a[0].get('private') is True and a[0].get('full_name')==FULL,'HOLD_APP_SCOPE')
    def ref(self,name):
        a,links=self.call(self.r,'GET',BASE+'/git/matching-refs/'+name.removeprefix('refs/'))
        check(type(a) is list and len(a)<=1 and not links,'HOLD_AMBIGUOUS_REF')
        if not a:return None
        x=a[0];check(x.get('ref')==name and x.get('object',{}).get('type')=='commit' and hx(x['object'].get('sha'),40),'HOLD_REF')
        return x['object']['sha']
    def create(self,name,oid):
        x,links=self.call(self.w,'POST',BASE+'/git/refs',{'ref':name,'sha':oid},201)
        check(not links and x.get('ref')==name and x.get('object',{}).get('sha')==oid and x['object'].get('type')=='commit' and
              self.ref(name)==oid,'HOLD_FRESH_REF_ACK')
    def tail(self,b):
        return gt.tail_reader(self.s,b,lambda path:self.r('GET',path))
    def comment(self,msg):
        x,_=self.call(self.r,'POST',BASE+'/commits/'+self.s.anchor+'/comments',{'body':encode(msg).decode()},201)
        check(ipos(x.get('id')) and x.get('commit_id')==self.s.anchor and x.get('body')==encode(msg).decode() and
            x.get('user',{}).get('id')==self.s.actor_id and x['user'].get('type')=='Bot' and x.get('created_at')==x.get('updated_at'),'HOLD_FRESH_WITNESS_ACK')
        return x['id']
    def leaves(self,oid):
        g=self.get(BASE+'/git/commits/'+oid);tree=g.get('tree',{}).get('sha')
        check(g.get('sha')==oid and hx(tree,40),'HOLD_IMMUTABLE_TREE')
        a=self.get(BASE+'/git/trees/'+tree+'?recursive=1')
        check(a.get('sha')==tree and a.get('truncated') is False and type(a.get('tree')) is list and len(a['tree'])<=1000,'HOLD_TREE_COVERAGE')
        out={}
        for v in a['tree']:
            k=v.get('path');t=v.get('type')
            check(type(k) is str and k and len(k)<=250 and not k.casefold().startswith('.github/workflows/') and '..' not in k and
                  t in ('tree','blob') and hx(v.get('sha'),40) and k not in out,'HOLD_PRIVATE_TREE')
            if t=='blob':check(v.get('mode')=='100644','HOLD_UNSUPPORTED_FILE');out[k]=v['sha']
        return g,out
    def read(self,blob):
        o=self.get(BASE+'/git/blobs/'+blob);b=base64.b64decode(''.join(o['content'].splitlines()),validate=True)
        check(o.get('sha')==blob and o.get('encoding')=='base64' and o.get('size')==len(b) and len(b)<=1000000 and
              git_oid(b)==blob,'HOLD_IMMUTABLE_BLOB');return b
    def mutation(self,expected,step,files):
        ids=sha(encode([self.s.fields(),expected,step.seal(self.s),[(p,sha(b)) for p,b in sorted(files.items())]]))
        d={'branch':{'repositoryNameWithOwner':FULL,'branchName':REF},'expectedHeadOid':expected,
           'message':{'headline':'Private observation segment: first audited source receipt'},'clientMutationId':ids,
           'fileChanges':{'additions':[{'path':p,'contents':base64.b64encode(b).decode()} for p,b in sorted(files.items())]}}
        q={'query':Q,'variables':{'input':d}}
        check(len(encode(q))<=100000,'HOLD_FRAME_BOUND')
        ans,links=self.call(self.w,'POST','/graphql',q,200)
        check(type(ans) is dict and 'errors' not in ans and not links,'HOLD_AMBIGUOUS_GRAPHQL')
        v=ans['data']['createCommitOnBranch'];f=v['ref'];rep=f['repository'];oid=v['commit']['oid']
        check(hx(oid,40) and oid!=expected and v['clientMutationId']==ids and f['prefix']+f['name']==NEW and
              f['target']['oid']==oid and rep['databaseId']==OLD_REPO and rep['nameWithOwner']==FULL and rep['isPrivate'] is True,
              'HOLD_AMBIGUOUS_GRAPHQL')
        return oid
def compile_files(cfg,s,pr):
    cat=json.loads(pr.catalog);obs=json.loads(pr.observations)
    check(pr.private_branch==NEW and pr.file_paths[0]=='decision-observation/v1/baseline.json' and
       re.fullmatch(r'decision-observation/v1/records/[a-f0-9]{64}\.json',pr.file_paths[1]) and
       obs.get('kind')=='PUBLIC_SOURCE_RECEIPT_ONLY' and obs.get('net_pnl') is None and obs.get('candidates') is None and obs.get('ordinary_run')==cfg['source_run_id']
       and obs.get('source_commit')==cfg['source_commit'] and obs.get('catalog_sha256')==sha(pr.catalog) and
       all(cat['books_at_cutoff'][k]['book_bytes_sha256']==cfg['book_sha256'][k] for k in 'ABC'),'HOLD_PRIVATE_MIGRATION_PROOF')
    fresh=new_ledger()
    check(set(fresh.get('books',{}))==set('ABC') and all(fresh['books'][k]=={} for k in 'ABC') and fresh.get('receipts')==[] and fresh.get('last_ts') is None,
          'HOLD_NATIVE_GENESIS')
    # New private segments have separate names & model books, not actual portfolio capital.
    # D's validated native adapter is integrated later; this is only its separate opening allocation.
    epoch_id=h(['ALFA-SHADOW-SEGMENT',s.fields()])
    gen={'version':'ALFA_NEW_INDEPENDENT_SEGMENT_GENESIS_V1','segment_id':epoch_id,'legacy_archive_digest':cfg['pilot_envelope_sha256'],
         'separate_from_prior_realized':True,'native_abc_genesis':fresh,'native_cycles':0,
         'settled_funding':None,'funding_provenance':'UNKNOWN_UNTIL_NATIVE_SETTLEMENT',
         'd_activation':'HOLD_PENDING_INDEPENDENT_NATIVE_FEED_AND_APPROVED_D_MODULE','models':{
             name:{'segment_book_id':h([epoch_id,name]),'opening_usdt':100,'stage':'NOT_ADVANCED','economic_results':None} for name in 'ABCD'}}
    files={pr.file_paths[0]:pr.catalog,pr.file_paths[1]:pr.observations,'decision-observation/v1/new-segment-genesis.json':encode(gen)}
    state_hash=sha(encode([[p,sha(b)] for p,b in sorted(files.items())]))
    st=Step(1,cfg['pilot_commit'],s.baseline_seal,h([SOURCE_REPO,cfg['source_commit'],cfg['source_run_id']]),
            cfg['source_commit'],h([obs['public_state_blob'],obs['source_sha256'],sha(pr.catalog),state_hash]),s.baseline_data_digest,state_hash)
    files['decision-observation/v1/first-control.json']=encode({'v':'ALFA_SEGMENT_FIRST_FENCE_V1','record':st.__dict__,
         'receipt_scope':'SOURCE_ONLY','tag_reservation':st.tags(s),'seal':st.seal(s)})
    return files,st
def last_proof(p,cfg,files,step,b,old,ready):
    # Read-only, unknown on incomplete reservation; never adopts a previous PRE to send.
    ks=step.tags(p.s);w=p.tail(b).latest;head=p.ref(NEW)
    check(ready() and type(w) is Witness and w.marker==step.marker(p.s) and head is not None and head!=cfg['pilot_commit']
          and all(p.ref(k)==cfg['pilot_commit'] for k in ks),'HOLD_INCOMPLETE_OR_REWOUND')
    g,leaves=p.leaves(head)
    check([x.get('sha') for x in g['parents']]==[cfg['pilot_commit']] and leaves=={**old,**{k:git_oid(v) for k,v in files.items()}}
         and all(p.read(leaves[k])==buf for k,buf in files.items()) and sha(p.read(leaves['target10/checkpoint.json']))==cfg['pilot_envelope_sha256'],
       'HOLD_IMMUTABLE_READBACK')
    cm=p.get(BASE+'/commits/'+head)
    check(cm.get('sha')==head and cm.get('author',{}).get('id')==cfg['bot_id'] and cm['author'].get('type')=='Bot','HOLD_APP_AUTHOR')
    w2=p.tail(b).latest
    check(w==w2 and p.ref(NEW)==head and ready() and all(p.ref(k)==cfg['pilot_commit'] for k in ks),'HOLD_RECOVERY_DRIFT')
    return head

def run(cfg,e,provider,public,now=time.time,*,read_only=False):
    owner_gate(e,cfg,now);s=scope_from(cfg);check(s==provider.s,'HOLD_AUTHORIZATION_BINDING')
    provider.checked_scope()
    b=gt.Baseline(cfg['baseline_comment_id'],cfg['baseline_comment_body_sha256'])
    def source_old():
        return gp.verify(Pins(OLD_REPO,PILOT,cfg['pilot_commit'],cfg['pilot_blob'],cfg['pilot_envelope_sha256'],cfg['pilot_inner_sha256']),
            cfg['source_commit'],cfg['source_run_id'],provider.get,public)
    prepared=source_old();files,step=compile_files(cfg,s,prepared);keys=step.tags(s)
    before,old=provider.leaves(cfg['pilot_commit'])
    check(old.get('target10/checkpoint.json')==cfg['pilot_blob'] and not any(p.startswith('decision-observation/') for p in old),'HOLD_EXISTING_PRIVATE_NAMESPACE')
    baseline=lambda:provider.ref(PILOT)==cfg['pilot_commit'] and provider.ref('refs/heads/main')==cfg['anchor_commit']
    def ready():return now()<cfg['expires_unix'] and baseline()
    check(ready(),'HOLD_SCOPE_OR_DEADLINE')
    if read_only:
        head=last_proof(provider,cfg,files,step,b,old,ready)
        # Deliberately present ONLY a stale read view (no state change on GitHub).
        # Real independently fetched PRE witness remains visible. Both must freeze.
        class Stale:
            def __init__(self,base,joint):self.parent=base;self.joint=joint;self.s=base.s
            def ref(self,key):
                if key==NEW:return cfg['pilot_commit']
                if self.joint and key in keys:return None
                return self.parent.ref(key)
            def tail(self,baseline):return self.parent.tail(baseline)
        for joint in (False,True):
            try:last_proof(Stale(provider,joint),cfg,files,step,b,old,ready)
            except Hold as ex:check(str(ex)=='HOLD_INCOMPLETE_OR_REWOUND','HOLD_UNEXPECTED_REPLAY_RESULT')
            else:raise Hold('HOLD_REWIND_PASSED')
        check(provider.ref(NEW)==head and ready(),'HOLD_CHANGED_AFTER_READONLY_REPLAY')
        return 'PRIVATE_EXISTING_RECEIPT_CONFIRMED_FRESH_RUNNER_NO_WRITES'
    check(provider.tail(b).latest is None and all(provider.ref(k) is None for k in keys) and provider.ref(NEW) is None,'HOLD_CONSUMED_OR_PARTIAL')
    # Never adopt an earlier created head or prior tags, even when HEAD looks pristine. Root must reconcile a partial commit out of band.
    provider.create(NEW,cfg['pilot_commit'])
    for k in keys:
        check(ready() and provider.ref(NEW)==cfg['pilot_commit'],'HOLD_PRE_CLAIM_DRIFT');provider.create(k,cfg['pilot_commit'])
    check(ready() and provider.tail(b).latest is None and all(provider.ref(k)==cfg['pilot_commit'] for k in keys),'HOLD_PRE_WITNESS_DRIFT')
    cid=provider.comment(dict(v='ALFA_PR13_PRE_V1',ordinal=1,seal=step.seal(s)))
    def latest():
        w=provider.tail(b).latest;return type(w) is Witness and w.id==cid and w.marker==step.marker(s)
    check(ready() and latest() and provider.ref(NEW)==cfg['pilot_commit'] and all(provider.ref(k)==cfg['pilot_commit'] for k in keys),'HOLD_BEFORE_ATOMIC_WRITE')
    oid=provider.mutation(cfg['pilot_commit'],step,files)  # exactly once; no retries on unknown or lost ACK
    check(last_proof(provider,cfg,files,step,b,old,ready)==oid,'HOLD_UNMATCHED_ACK')
    provider.checked_scope()
    return 'PRIVATE_SEGMENT_INITIAL_RECEIPT_CONFIRMED_NO_ABCD_EXECUTIONS'
def main():
    cfg=exact_config(os.environ['ALFA_SEGMENT_EPOCH_PINS']);owner_gate(os.environ,cfg,time.time)
    end=time.monotonic()+min(125,cfg['expires_unix']-time.time())
    mode=os.environ['STAGE1_MODE'];check(mode in ('first','read-only'),'HOLD_MODE');ro=mode=='read-only'
    r=actual_lane(os.environ['PRIVATE_WITNESS_TOKEN'],'readonly' if ro else 'witness',end,cfg['pilot_commit'],cfg['anchor_commit'])
    w=r if ro else actual_lane(os.environ['PRIVATE_REF_TOKEN'],'refs',end,cfg['pilot_commit'],cfg['anchor_commit'])
    p=Provider(r,w,scope_from(cfg),end)
    pub=gp.read_only_client(os.environ['PUBLIC_SOURCE_READ_TOKEN'],gp.SBASE,end)
    print(run(cfg,os.environ,p,pub,read_only=ro))
if __name__=='__main__':
    try:main()
    except Exception:
        print('PRIVATE_SEGMENT_FIRST_HOLD_NO_RETRY',file=sys.stderr);sys.exit(2)
