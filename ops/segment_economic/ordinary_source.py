"""Trusted ordinary-source side only. No mutation to GitHub or primary runtime; no second market scan.
Default OFF. GitHub private sender must call read_verified_current in a separate post-persist step.
If sender does not run, 0600 volatile staging dies with runner, no delivery is claimed.
"""
import base64,contextlib,hashlib,http.client,io,json,os,re,stat,subprocess,time
from pathlib import Path
from urllib.parse import parse_qsl,urlsplit,urlunsplit,urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
import economic_source as e
import source_attestation as trust
from ops.alfa_shadow_transport import scope
from alfa_runtime import STATE,MEMORY,validate_pair,run_one,fetch_public_market
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a):return None
def once(path,method='GET',headers=None):
    req=Request(path,method=method,headers={'User-Agent':'ALFA-private-economic-source','Accept':'application/json',**(headers or {})})
    with build_opener(NoRedirect()).open(req,timeout=7) as r:
        e.ok(r.status==200,'HOLD_AUTHORITY_HTTP');b=r.read(2_000_001)
        e.ok(len(b)<=2_000_000,'HOLD_AUTHORITY_BYTES');return json.loads(b)
def profile(env=os.environ):
    e.ok(env['GITHUB_ACTIONS']=='true' and env['GITHUB_REF_PROTECTED']=='true' and env['GITHUB_EVENT_NAME']=='workflow_dispatch' and
         env['GITHUB_RUN_ATTEMPT']=='1' and env['GITHUB_SHA']==env['GITHUB_WORKFLOW_SHA'],'HOLD_ORDINARY_LANE')
    ident=dict(repo_id=int(env['GITHUB_REPOSITORY_ID']),repo=env['GITHUB_REPOSITORY'],ref=env['GITHUB_REF'],
         workflow=env['GITHUB_WORKFLOW_REF'],build=env['GITHUB_SHA'],run=int(env['GITHUB_RUN_ID']),attempt=1)
    e.ok(e.legal_identity(ident),'HOLD_ORDINARY_LANE');return ident
def stage_dir(create=False):
    temp=Path(os.environ['RUNNER_TEMP'])
    e.ok(temp.is_absolute() and not temp.is_symlink() and temp.resolve()==temp and temp.is_dir() and
         temp!=Path(os.environ['GITHUB_WORKSPACE']).resolve() and not temp.is_relative_to(Path(os.environ['GITHUB_WORKSPACE']).resolve()),'HOLD_PRIVATE_STAGE_PATH')
    d=temp/'alfa-native-economic-v1'
    if create:d.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(d,os.O_DIRECTORY|os.O_NOFOLLOW|os.O_RDONLY)
    info=os.fstat(fd)
    if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
        os.close(fd);raise e.Hold('HOLD_PRIVATE_STAGE_MODE')
    return fd
def save_once(data):
    fd=stage_dir(True)
    try:
        leaf=os.open('native-stage',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_EXCL,0o600,dir_fd=fd)
        with os.fdopen(leaf,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.fsync(fd)
    finally:os.close(fd)
def load_stage():
    d=stage_dir()
    try:
        f=os.open('native-stage',os.O_NOFOLLOW|os.O_RDONLY|os.O_NONBLOCK,dir_fd=d)
        with os.fdopen(f,'rb') as fp:
            s=os.fstat(fp.fileno());e.ok(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o600 and 0<s.st_size<=e.LIMIT,'HOLD_STAGE_READ')
            b=fp.read(e.LIMIT+1);e.ok(len(b)==s.st_size,'HOLD_STAGE_READ');return b
    finally:os.close(d)
def scan():
    # Replaces *only* legacy scan invocation in workflow IF new namespace was independently admitted.
    # A live legacy pilot's prior must never be diverted or counted as new segment.
    from ops.alfa_shadow_transport import scan as old_scan
    root,state_root,_=scope()
    if os.getenv('ALFA_AUDITED_NEW_SEGMENT_CAPTURE')!='true' or (root/'prior').exists() or (root/'sha').exists():return old_scan()
    try:ident=profile()
    except Exception:return old_scan()
    # OIDC and App creds are not required to scan. Remove them even on the legacy path via workflow env -u.
    kwargs={};wire=None
    try:
        from alfa_target10_d_offline import TickerWitness
        wire=TickerWitness(fetch_public_market);kwargs['fetcher']=wire
    except Exception:wire=None;kwargs={} # observer must not block primary nor independent ABC
    mw=None
    try:
        from market_wire import Witness
        mw=Witness(kwargs.get('fetcher',fetch_public_market),enabled=True);kwargs['fetcher']=mw
    except Exception:pass
    cap=e.capture_one(run_one,(state_root,),kwargs,ident,typed_fetch=wire,market_witness=mw)
    if cap.stage is None:print('PRIMARY_COMMITTED_PRIVATE_ECONOMIC_STAGE_UNAVAILABLE');return
    try:save_once(cap.stage)
    except Exception:print('PRIMARY_COMMITTED_PRIVATE_ECONOMIC_STAGE_UNAVAILABLE');return
    print('PRIMARY_COMMITTED_PRIVATE_ECONOMIC_STAGE_READY')
def issue(stage,env=os.environ,fetch=once):
    # Request through trusted platform-injected URL; never follow redirects or a caller-provided issuer.
    u=urlsplit(env['ACTIONS_ID_TOKEN_REQUEST_URL'])
    e.ok(u.scheme=='https' and u.netloc==u.hostname and not u.fragment and type(u.hostname) is str and
         u.hostname.endswith('.actions.githubusercontent.com') and re.fullmatch('[a-z0-9.-]+',u.hostname) and
         u.path.startswith('/') and '..' not in u.path and re.fullmatch('[/a-zA-Z0-9._-]+',u.path),'HOLD_OIDC_ENDPOINT')
    items=parse_qsl(u.query,keep_blank_values=True,strict_parsing=True)
    e.ok(len(items)<=8 and len(dict(items))==len(items) and 'audience' not in dict(items),'HOLD_OIDC_QUERY')
    token=env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'];e.ok(type(token) is str and len(token)>10,'HOLD_NO_ISSUER')
    uri=urlunsplit((u.scheme,u.netloc,u.path,urlencode(items+[('audience',trust.audience(e.digest(stage)))]),''))
    d=fetch(uri,headers={'Authorization':'Bearer '+token})
    e.ok(type(d) is dict and type(d.get('value')) is str and len(d['value'])<=16384,'HOLD_ISSUER_RESPONSE')
    return d['value']
def get_public(path,env=os.environ,fetch=once):
    e.ok(re.fullmatch(r'/repos/yule4kamamchur-ai/ALFA/(?:git/commits/[a-f0-9]{40}|git/ref/heads/alfa-runtime|actions/runs/[1-9][0-9]{0,16}(?:/jobs\?filter=latest&per_page=20)?)',path),'HOLD_PUBLIC_SOURCE_ROUTE')
    return fetch('https://api.github.com'+path,headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
def git_read(path,*args):
    return subprocess.run(['git','-C',str(path),*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4,check=True).stdout
def current_source(env=os.environ,get=get_public,git=git_read):
    # No public writes. Current normal market job is still running *after* persist. Read public ref and
    # immutable commit/state and inspect exact persist job step. Later reader requires completed job.
    ident=profile(env);_,state_dir,work=scope()
    e.ok(env.get('ACTUAL_PUBLIC_PERSIST_OUTCOME')=='success','HOLD_PUBLIC_PERSIST_STEP')
    head=git(work,'rev-parse','--verify','HEAD').decode('ascii').strip()
    e.ok(e.oid(head,40),'HOLD_HEAD')
    b=git(work,'show',head+':state/multi_scanner_state.json')
    e.ok(0<len(b)<=e.LIMIT and b==(state_dir/'current'/STATE).read_bytes(),'HOLD_PUBLIC_TWIN_BYTES')
    prefix='/repos/'+e.REPO
    ref=get(prefix+'/git/ref/heads/alfa-runtime')
    e.ok(ref.get('ref')==e.SOURCE and ref['object']=={**ref['object'],'type':'commit','sha':head},'HOLD_SOURCE_NOT_CURRENT')
    c=get(prefix+'/git/commits/'+head)
    e.ok(c.get('sha')==head and len(c['parents'])==1 and e.oid(c['parents'][0]['sha'],40) and c['parents'][0]['sha']!=head,'HOLD_PUBLIC_COMMIT')
    loc=git(work,'rev-parse',head+':state/multi_scanner_state.json').decode('ascii').strip()
    e.ok(e.oid(loc,40) and loc==hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest() and git(work,'rev-parse',head+'^{tree}').decode('ascii').strip()==c['tree']['sha'],'HOLD_PUBLIC_TREE')
    memory=git(work,'show',head+':state/'+MEMORY)
    e.ok(0<len(memory)<=112*1024*1024,'HOLD_MEMORY_BOUNDS')
    mblob=git(work,'rev-parse',head+':state/'+MEMORY).decode('ascii').strip()
    e.ok(mblob==hashlib.sha1(b'blob '+str(len(memory)).encode()+b'\0'+memory).hexdigest(),'HOLD_MEMORY_TREE')
    book,*_=validate_pair(json.loads(b),json.loads(memory));life=[book['started_ts'],book['cycles']]
    run=get(prefix+'/actions/runs/'+str(ident['run']))
    e.ok(run.get('id')==ident['run'] and run.get('run_attempt')==1 and run.get('event')=='workflow_dispatch' and run.get('head_branch')=='main' and
         run.get('path')=='.github/workflows/alfa-paper.yml' and run['repository']['id']==1503999681 and run['head_repository']['id']==1503999681 and
         run.get('head_sha')==ident['build'] and run.get('status')=='in_progress','HOLD_RUNNING_SOURCE')
    js=get(prefix+'/actions/runs/'+str(ident['run'])+'/jobs?filter=latest&per_page=20')
    jobs=[j for j in js.get('jobs',[]) if j.get('name')=='paper'];e.ok(len(jobs)==1,'HOLD_SOURCE_JOB')
    job=jobs[0];steps=[s for s in job.get('steps',[]) if s.get('name')=='Persist only after a successful, explicitly requested cycle']
    e.ok(job.get('run_id')==ident['run'] and job.get('run_attempt')==1 and job.get('head_sha')==ident['build'] and job.get('status')=='in_progress'
         and len(steps)==1 and steps[0].get('status')=='completed' and steps[0].get('conclusion')=='success','HOLD_SOURCE_PERSIST_UNCONFIRMED')
    return b,dict(repo_id=1503999681,ref=e.SOURCE,run=ident['run'],run_attempt=1,build=ident['build'],commit=head,parent=c['parents'][0]['sha'],
            git_blob=loc,bytes_sha256=e.digest(b),memory_blob=mblob,lifetime=life,run_completed_success=False,persisted_exact_commit=True,job=job['id'])
def read_verified_current():
    # No call to a private backend. Pass result only in-process to separately reviewed private writer.
    stage=load_stage();ident=profile();approved=os.environ.get('ALFA_ECONOMIC_APPROVED_BUILD')
    e.ok(e.oid(approved,40) and approved==ident['build'],'HOLD_NO_INDEPENDENT_DEPLOYMENT_PIN')
    public,source=current_source();tok=issue(stage)
    v=e.source_record(stage,public,source,tok,audited_build=approved,attest=trust.attest,phase='postpersist-provisional')
    return v,source
if __name__=='__main__':scan()

