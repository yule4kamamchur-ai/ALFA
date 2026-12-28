"""Read-only protected preflight for a separately approved single direct successor.

Only current official restored prior; no state writes, market requests, new
tokens, retry, or native decision. Old exact-pointer permit remains unchanged.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import base64,hashlib,io,json,os,re,stat,time,zipfile
from pathlib import Path
from urllib.parse import quote,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
from ops import alfa_persist_receipt as base
from ops import alfa_v2_ordinary_proof as op
import alfa_native_dna_ab_source as src
import alfa_native_dna_ab_v2_scope as old

PERMIT_VERSION='ALFA_NATIVE_DNA_AB_V2_PROSPECTIVE_PERMIT_V2'
PURPOSE='NEW_PROSPECTIVE_V2_ONE_DIRECT_SUCCESSOR_ONLY'
PROTOCOL='OWNER_ONE_DIRECT_SUCCESSOR_V1'
INPUT=op.NEXT_INPUT
REQUEST_FLAG='ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED'
DIR='alfa-v2-successor-permit-v1'
CONTEXT='context.json'
MAX_RUNS=64
MAX_JSON=2*1024*1024
MAX_LOG=512*1024
MAX_ZIP=128*1024
MAX_PUBLIC_STATE=2*1024*1024
MAX_SECONDS=35
OLD_REFUSAL_RUN=op.DENIED_PROOF['run_id']
OLD_REFUSAL_NO=op.DENIED_PROOF['run_number']
OLD_RACE_RUN=51779679648
OLD_RACE_JOB=160075969420
API_ROOT='/repos/'+base.REPO
# Exact legacy protected code, independently compared b98a -> 33b; reject
# unknown changes before typed ordinary companion proof is available.
LEGACY_BLOBS={
    '.github/workflows/alfa-paper.yml':'deaf4ddf5b7fe060f4d6cb75b4c5c0a3b6d9a583',
    'alfa_native_dna_ab_source.py':'b858766de3c985abb19284f509ed43d601f23b88',
    'alfa_native_dna_ab_v2_scope.py':'86e3f84f2b2e3a78b5bb6aa22ae70c2c091aca9f',
    'alfa_native_dna_ab_post_persist.py':'b845696782b240c897f62fd0ff851e689f755515',
    'alfa_runtime.py':'7a4a8b9fd873f72df4dbbeb2189f3df4d47f148e',
    'ops/alfa_persist_receipt.py':'399b0fbffd07a01203b3b9250c5092fe8d327fc2',
    'ops/alfa_private_git.sh':'ad463a84e6a38a51b0a5e2fc4c58cda0a6317672',
    'ops/alfa_state_branch.py':'42cfeeb0a36ffc51be76214514c217198f326850'}
REASONS=frozenset(('V2_OWNER_PROVENANCE','V2_PERMIT_SCOPE','V2_PROVIDER_TIMEOUT','V2_PROVIDER_UNAVAILABLE',
    'V2_PROVIDER_RUN','V2_PROVIDER_JOB','V2_PROVIDER_ARTIFACT','V2_PROVIDER_LOG','V2_PROVIDER_LEGACY_BUILD',
    'V2_LINEAGE_GAP','V2_LINEAGE_CAP','V2_PRIOR_ATTEMPT_PROOF','V2_INTERVENING_ATTEMPT','V2_ANCHOR_PROOF',
    'V2_SUCCESSOR_PARENT','V2_SUCCESSOR_PROOF','V2_PRIMARY_CHANGED','V2_PRIMARY_UNKNOWN','V2_CONTEXT_UNAVAILABLE',
    'V2_HISTORY_SCOPE_MISMATCH','V2_ALREADY_ATTEMPTED','V2_SOURCE_IDENTITY','V2_NOT_FLAT','V2_ORDINARY_SOURCE'))
def require(ok,reason):
    if not ok:raise ValueError(reason)
def safe_reason(exc):
    t=str(exc);return t if t in REASONS else 'V2_PROVIDER_UNAVAILABLE'
def sha(v,n=64):return op.sha(v,n)
def digest(v):return op.digest(v)
def _raw_obj(data):
    try:return old._strict_json(data)
    except Exception:raise ValueError('V2_PROVIDER_UNAVAILABLE')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Provider:
    """Fixed authenticated GitHub GETs only, token never forwarded to storage."""
    def __init__(self,token,deadline=None):
        require(type(token) is str and 0<len(token)<1024,'V2_PROVIDER_UNAVAILABLE')
        self.token=token;self.deadline=time.monotonic()+MAX_SECONDS if deadline is None else deadline
        self.opener=build_opener(NoRedirect())
    def left(self):
        elapsed=self.deadline-time.monotonic()
        require(elapsed>0,'V2_PROVIDER_TIMEOUT')
        return min(6,elapsed)
    def _read(self,response,cap):
        with response:
            data=response.read(cap+1)
        require(0<len(data)<=cap,'V2_PROVIDER_UNAVAILABLE')
        return data
    def get(self,path,cap=MAX_JSON,*,binary=False):
        require(type(path) is str and path.startswith(API_ROOT+'/') and '\n' not in path and
            '\r' not in path and '://' not in path,'V2_PROVIDER_UNAVAILABLE')
        url='https://api.github.com'+path
        headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json',
            'X-GitHub-Api-Version':'2022-11-28','User-Agent':'ALFA-owner-v2-proof'}
        req=Request(url,headers=headers,method='GET')
        try:
            return self._read(self.opener.open(req,timeout=self.left()),cap)
        except HTTPError as exc:
            loc=exc.headers.get('Location','');code=exc.code;exc.close()
            require(binary and code in (302,303,307,308) and 0<len(loc)<=8192,'V2_PROVIDER_UNAVAILABLE')
            host=urlsplit(loc)
            require(host.scheme=='https' and host.username is None and host.password is None and
                host.port in (None,443) and host.hostname and
                (host.hostname.endswith('.blob.core.windows.net') or host.hostname.endswith('.actions.githubusercontent.com') or
                 host.hostname=='objects.githubusercontent.com'),'V2_PROVIDER_UNAVAILABLE')
            # Signed storage URL only: NEVER forward Authorization/cookies.
            req2=Request(loc,headers={'User-Agent':'ALFA-owner-v2-proof'},method='GET')
            try:return self._read(self.opener.open(req2,timeout=self.left()),cap)
            except Exception:raise ValueError('V2_PROVIDER_UNAVAILABLE')
        except (TimeoutError,OSError):raise ValueError('V2_PROVIDER_TIMEOUT')
    def json(self,path):return _raw_obj(self.get(path))
    def runs(self):
        result=self.json(API_ROOT+'/actions/workflows/alfa-paper.yml/runs?per_page=100')
        runs=result.get('workflow_runs') if type(result) is dict else None
        require(type(runs) is list and len(runs)<=100,'V2_LINEAGE_CAP')
        return runs
    def jobs(self,rid):
        j=self.json(API_ROOT+f'/actions/runs/{rid}/jobs?per_page=100')
        require(type(j) is dict and type(j.get('jobs')) is list and j.get('total_count')==len(j['jobs'])<=100,'V2_PROVIDER_JOB')
        return j['jobs']
    def artifact(self,rid,name,file,build):
        x=self.json(API_ROOT+f'/actions/runs/{rid}/artifacts?name='+quote(name,safe='')+'&per_page=100')
        rows=x.get('artifacts') if type(x) is dict else None
        require(type(rows) is list and len(rows)==1 and x.get('total_count')==1,'V2_PROVIDER_ARTIFACT')
        a=rows[0];aid=a.get('id');ds=a.get('digest');wr=a.get('workflow_run') or {}
        require(type(aid) is int and aid>0 and a.get('name')==name and a.get('expired') is False and
            type(a.get('size_in_bytes')) is int and 0<a['size_in_bytes']<=MAX_ZIP and
            type(ds) is str and re.fullmatch(r'sha256:[a-f0-9]{64}',ds) is not None and wr.get('id')==rid and wr.get('head_sha')==build,
            'V2_PROVIDER_ARTIFACT')
        data=self.get(API_ROOT+f'/actions/artifacts/{aid}/zip',MAX_ZIP,binary=True)
        require('sha256:'+hashlib.sha256(data).hexdigest()==ds,'V2_PROVIDER_ARTIFACT')
        try:
            with zipfile.ZipFile(io.BytesIO(data),'r') as z:
                entries=z.infolist()
                require(len(entries)==1 and entries[0].filename==file and not entries[0].is_dir() and
                    0<entries[0].file_size<=16384 and not stat.S_ISLNK(entries[0].external_attr>>16),'V2_PROVIDER_ARTIFACT')
                raw=z.read(entries[0]);require(len(raw)==entries[0].file_size,'V2_PROVIDER_ARTIFACT')
        except Exception:raise ValueError('V2_PROVIDER_ARTIFACT')
        obj=_raw_obj(raw)
        require(type(obj) is dict,'V2_PROVIDER_ARTIFACT')
        return obj,dict(artifact_id=aid,artifact_sha256=ds[7:],content_sha256=hashlib.sha256(raw).hexdigest())
    def state_blob(self,sha1):
        require(sha(sha1,40),'V2_PROVIDER_ARTIFACT')
        reply=_raw_obj(self.get(API_ROOT+'/git/blobs/'+sha1,3*1024*1024))
        require(type(reply) is dict and reply.get('sha')==sha1 and reply.get('encoding')=='base64' and
            type(reply.get('size')) is int and 0<reply['size']<=MAX_PUBLIC_STATE and
            type(reply.get('content')) is str,'V2_PROVIDER_ARTIFACT')
        try:raw=base64.b64decode(reply['content'].replace('\n',''),validate=True)
        except Exception:raise ValueError('V2_PROVIDER_ARTIFACT')
        require(len(raw)==reply['size'] and base.git_blob(raw)==sha1,'V2_PROVIDER_ARTIFACT')
        obj=_raw_obj(raw);require(type(obj) is dict,'V2_PROVIDER_ARTIFACT')
        return obj
    def log(self,jid):
        return self.get(API_ROOT+f'/actions/jobs/{jid}/logs',MAX_LOG,binary=True).decode('utf-8','strict')
    def legacy_build(self,build):
        for path,expected in LEGACY_BLOBS.items():
            r=self.json(API_ROOT+'/contents/'+path+'?ref='+build)
            require(type(r) is dict and r.get('path')==path and r.get('sha')==expected and r.get('type')=='file',
                'V2_PROVIDER_LEGACY_BUILD')

def run_proof(run,*,number=None,build=None):
    require(type(run) is dict,'V2_PROVIDER_RUN')
    rid=run.get('id');n=run.get('run_number');b=run.get('head_sha')
    require(type(rid) is int and rid>0 and type(n) is int and n>0 and
        (number is None or n==number) and sha(b,40) and (build is None or b==build) and
        run.get('name')=='ALFA PAPER market cycle' and run.get('path') in (base.WORKFLOW,base.WORKFLOW+'@refs/heads/main') and
        run.get('event')=='workflow_dispatch' and run.get('head_branch')=='main' and
        run.get('status')=='completed' and run.get('conclusion')=='success' and
        type(run.get('run_attempt')) is int and run['run_attempt']==1 and
        (run.get('repository') or {}).get('id')==base.REPO_ID and
        (run.get('repository') or {}).get('full_name')==base.REPO and
        (run.get('repository') or {}).get('private') is False and
        (run.get('head_repository') or {}).get('id')==base.REPO_ID and
        (run.get('actor') or {}).get('id')==int(base.OWNER_ID) and
        (run.get('triggering_actor') or {}).get('id')==int(base.OWNER_ID),'V2_PROVIDER_RUN')
    return dict(run_id=rid,run_number=n,build_sha=b)

def paper_job(api,run):
    rows=api.jobs(run['run_id'])
    paper=[j for j in rows if j.get('name')=='paper']
    require(len(paper)==1,'V2_PROVIDER_JOB')
    j=paper[0];jid=j.get('id');steps=j.get('steps')
    require(type(jid) is int and jid>0 and j.get('status')=='completed' and j.get('conclusion')=='success' and
        type(steps) is list,'V2_PROVIDER_JOB')
    for name in ('Run exactly one PAPER cycle using public GET data','Persist only after a successful, explicitly requested cycle'):
        found=[s for s in steps if s.get('name')==name]
        require(len(found)==1 and found[0].get('conclusion')=='success','V2_PROVIDER_JOB')
    return jid

def receipt_v1(api,run):
    r,a=api.artifact(run['run_id'],'alfa-paper-persist-receipt-v1','receipt.json',run['build_sha'])
    keys={'version','repository_id','run_id','run_attempt','workflow','build_sha','runtime_sha','runtime_parent',
        'runtime_tree','state_blob','memory_blob','updated_ts'}
    require(set(r)==keys and r['version']=='ALFA_PERSIST_RECEIPT_V1' and r['repository_id']==base.REPO_ID and
        r['run_attempt']==1 and r['workflow']==base.WORKFLOW and r['run_id']==run['run_id'] and
        r['build_sha']==run['build_sha'] and all(sha(r[k],40) for k in
            ('runtime_sha','runtime_parent','runtime_tree','state_blob','memory_blob')) and
        type(r['updated_ts']) is int and r['updated_ts']>0,'V2_PROVIDER_ARTIFACT')
    require(a['content_sha256']==digest(r),'V2_PROVIDER_ARTIFACT')
    return r,a

def typed_proof(api,run):
    # Existing sole V1 provider artifact binds the exact immutable state blob;
    # typed proof is a bounded field of that blob, never another artifact.
    r,a=receipt_v1(api,run)
    state=api.state_blob(r['state_blob'])
    health=state.get('health') or {}
    require(state.get('alfa_runtime')==base.IDENT and state.get('updated_ts')==r['updated_ts'] and
        health.get('source')=='GITHUB_ACTIONS' and health.get('status')=='OK' and
        str(health.get('run_id'))==str(run['run_id']) and str(health.get('run_attempt'))=='1','V2_PROVIDER_ARTIFACT')
    proof=state.get(op.STATE_KEY)
    required={'version','source_identity','ordinary_scope','native_source_sha256','protected_primary',
        'old_history','prior_denied_scope_proof','proof_sha256'}
    require(type(proof) is dict and set(proof)==required and proof['version']==op.VERSION and
        len(op.canonical(proof))<=16384 and proof['proof_sha256']==digest({k:x for k,x in proof.items() if k!='proof_sha256'}) and
        proof['source_identity']==dict(run_id=r['run_id'],build_sha=r['build_sha'],runtime_parent=r['runtime_parent'],updated_ts=r['updated_ts']) and
        proof['prior_denied_scope_proof']==op.DENIED_PROOF and sha(proof['native_source_sha256']),
        'V2_PROVIDER_ARTIFACT')
    meta=((state.get('main_summary') or {}).get('decision_audit') or {}).get('native_dna_ab_source') or {}
    require(meta.get('status')=='SOURCE_STORED_EPHEMERAL' and meta.get('code_build_sha')==r['build_sha'] and
        meta.get('prior_runtime_sha')==r['runtime_parent'] and meta.get('asof_ts')==r['updated_ts'] and
        src.digest(meta)==proof['native_source_sha256'] and op.known_history(state)==proof['old_history'],
        'V2_PROVIDER_ARTIFACT')
    expected=dict(event='workflow_dispatch',owner_actor_id=int(base.OWNER_ID),sender_id=int(base.OWNER_ID),
        run_number=run['run_number'],run_attempt=1,protected_main=True,persist=True,bootstrap=False,reset=False,
        candidate=False,v2_requested=False,private_capture=False)
    f=proof['protected_primary'];hist=proof['old_history']
    require(proof['ordinary_scope']==expected and type(f) is dict and f.get('version')==op.FINGERPRINT and
        f.get('actual_flat') is True and f.get('open_count')==0 and sha(f.get('sha256')) and
        sha(f.get('closure_registry_sha256')) and type(hist) is dict and hist.get('decision_count')==old.OLD_COUNT and
        hist.get('head_sha256')==old.OLD_HEAD and hist.get('failure_head_sha256')==old.FAILURE_HEAD and
        hist.get('retained_v1_delta_sha256')==old.V1_DELTA and hist.get('historical_terminal_count')==12 and
        hist.get('paired_complete')==0 and hist.get('live_nonfatal_refusal_sha256') in
            (None,digest(op.DENIED_PROOF['refusal'])),'V2_PROVIDER_ARTIFACT')
    # Attach previously verified V1 receipt only in private transient result.
    return {**proof,'receipt':r},a

def legacy_log_proof(api,run,*,new_build=False):
    jid=paper_job(api,run)
    log=api.log(jid)
    # The exact reviewed workflow logs the environment of the native scan
    # step, not raw permit inputs. Require unique explicit false entries.
    expected={'ALFA_NATIVE_DNA_V2_REQUESTED':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'true',
        'ALFA_OWNER_SESSION_RESET_V2_APPROVED':'false','ALFA_CANDIDATE_ONLY_REQUESTED':'false',
        'ALFA_CANDIDATE_ONLY_CAPTURE':'false','ALFA_CANDIDATE_AUTO_CAPTURE':'false',
        'ALFA_STAGED_CAPTURE':'false','ALFA_AUDITED_NEW_SEGMENT_CAPTURE':'false'}
    if new_build:expected[REQUEST_FLAG]='false'
    for key,value in expected.items():
        matches=re.findall(r'^\d{4}-\d{2}-\d{2}T[^\r\n ]+Z[ \t]+'+key+r': ([^\r\n]+)$',log,re.M)
        require(matches==[value],'V2_INTERVENING_ATTEMPT')
    shadow=re.findall(r'^\d{4}-\d{2}-\d{2}T[^\r\n ]+Z[ \t]+ALFA_SHADOW_PREPARE: ([^\r\n]+)$',log,re.M)
    require(shadow in (['failure'],['skipped']),'V2_INTERVENING_ATTEMPT')
    # Never export raw runner logs, only exact hash and provider job identity.
    return dict(run_id=run['run_id'],run_number=run['run_number'],build_sha=run['build_sha'],job_id=jid,
        log_sha256=hashlib.sha256(log.encode('utf-8')).hexdigest(),ordinary_no_v2=True)

def denied_proof(api,run):
    require(run['run_id']==OLD_REFUSAL_RUN and run['run_number']==OLD_REFUSAL_NO and
        run['build_sha']==op.DENIED_PROOF['build_sha'],'V2_PRIOR_ATTEMPT_PROOF')
    jid=paper_job(api,run)
    require(jid==op.DENIED_PROOF['job_id'],'V2_PRIOR_ATTEMPT_PROOF')
    r,a=receipt_v1(api,run)
    require(r['runtime_sha']==op.DENIED_PROOF['runtime_sha'] and r['runtime_parent']==op.DENIED_PROOF['actual_prior'] and
        r['state_blob']==op.DENIED_PROOF['state_blob'] and r['updated_ts']==1798199059099,'V2_PRIOR_ATTEMPT_PROOF')
    return dict(prior_denied_scope_sha256=digest(op.DENIED_PROOF),provider_receipt_sha256=a['content_sha256'],
        artifact_id=a['artifact_id'],artifact_sha256=a['artifact_sha256'],updated_ts=r['updated_ts'])

def lineage(api,runs,anchor_no,build,anchor_sha):
    require(type(anchor_no) is int and OLD_REFUSAL_NO<anchor_no<=OLD_REFUSAL_NO+MAX_RUNS,'V2_LINEAGE_CAP')
    by={}
    for raw in runs:
        n=raw.get('run_number')
        if type(n) is int and OLD_REFUSAL_NO<=n<=anchor_no:
            require(n not in by,'V2_LINEAGE_GAP')
            by[n]=run_proof(raw,number=n)
    require(set(by)==set(range(OLD_REFUSAL_NO,anchor_no+1)),'V2_LINEAGE_GAP')
    denied=denied_proof(api,by[OLD_REFUSAL_NO])
    # Check unique legacy build semantics, never trust a log from different
    # executable code. New-build ordinary companions use typed receipts.
    legacy_builds=sorted({r['build_sha'] for n,r in by.items() if n!=OLD_REFUSAL_NO and r['build_sha']!=build})
    for b in legacy_builds:api.legacy_build(b)
    def one(run):
        # For current reviewed build also require the NEW permit flag false.
        # Ordinary flat proof is required only at anchor/C, not at every
        # historical intervening ordinary cycle that may have been nonflat.
        log=legacy_log_proof(api,run,new_build=(run['build_sha']==build))
        r,a=receipt_v1(api,run)
        return {**log,'runtime_sha':r['runtime_sha'],'runtime_parent':r['runtime_parent'],
            'provider_receipt_sha256':a['content_sha256'],'artifact_id':a['artifact_id'],'artifact_sha256':a['artifact_sha256'],
            'updated_ts':r['updated_ts']}
    with ThreadPoolExecutor(max_workers=6) as pool:
        checked=list(pool.map(one,[by[n] for n in sorted(by) if n!=OLD_REFUSAL_NO]))
    require(len(checked)==anchor_no-OLD_REFUSAL_NO and all(r['ordinary_no_v2'] is True for r in checked),
        'V2_LINEAGE_GAP')
    # #3775 was the known ordinary that overtook owner #3774, and is the
    # parent of the immutable refusal rather than its successor. All other
    # verified successful ordinary receipts must form exactly one direct
    # immutable parent chain from the refusal to the newly approved anchor.
    special=[r for r in checked if r['run_number']==OLD_REFUSAL_NO+1]
    require(len(special)==1 and special[0]['run_id']==OLD_RACE_RUN and special[0]['job_id']==OLD_RACE_JOB and
        special[0]['runtime_sha']==op.DENIED_PROOF['actual_prior'] and
        special[0]['runtime_parent']==op.DENIED_PROOF['authorized_prior'] and
        special[0]['updated_ts']<denied['updated_ts'],'V2_LINEAGE_GAP')
    successors=[r for r in checked if r['run_number']!=OLD_REFUSAL_NO+1]
    by_parent={}
    for row in successors:
        parent=row['runtime_parent']
        require(parent not in by_parent and row['runtime_sha']!=parent,'V2_LINEAGE_GAP')
        by_parent[parent]=row
    cursor=op.DENIED_PROOF['runtime_sha'];cursor_ts=denied['updated_ts'];seen=set()
    while cursor in by_parent:
        row=by_parent[cursor]
        require(row['runtime_sha'] not in seen and type(row['updated_ts']) is int and row['updated_ts']>cursor_ts,'V2_LINEAGE_GAP')
        seen.add(row['runtime_sha']);cursor=row['runtime_sha'];cursor_ts=row['updated_ts']
    require(cursor==anchor_sha and len(seen)==len(successors),'V2_LINEAGE_GAP')
    return dict(prior_denied=denied,first_run_number=OLD_REFUSAL_NO+1,last_run_number=anchor_no,
        verified_count=len(checked),lineage_sha256=digest(checked),no_intervening_v2=True,anchor_updated_ts=cursor_ts)

PERMIT_KEYS={'version','purpose','code_build_sha','anchor_runtime_sha','anchor_run_number','expected_run_number',
    'anchor_ordinary_proof_sha256','anchor_primary_fingerprint_sha256','max_successors',
    'issued_ms','expires_ms','nonce','old_proof','prior_denied_scope_proof'}

def provider_owner_event(env):
    event=old._workflow_event(env)
    require(type(event) is dict,'V2_OWNER_PROVENANCE')
    inputs=event.get('inputs') or {}
    raw=inputs.get(INPUT,'')
    require(type(inputs) is dict and type(raw) is str and 0<len(raw.encode())<=old.MAX_PERMIT_BYTES and
        inputs.get(old.INPUT,'')=='' and inputs.get('persist')=='true' and
        all(inputs.get(k,'false')=='false' for k in ('bootstrap','reset_session_v2','candidate_only_v2')) and
        inputs.get('reset_session_v3_parent','')=='' and
        env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and env.get('GITHUB_REPOSITORY')==base.REPO and
        env.get('GITHUB_REPOSITORY_ID')==str(base.REPO_ID) and env.get('GITHUB_ACTOR_ID')==base.OWNER_ID and
        env.get('GITHUB_ACTOR') and env.get('GITHUB_TRIGGERING_ACTOR')==env.get('GITHUB_ACTOR') and
        env.get('GITHUB_REF')=='refs/heads/main' and env.get('GITHUB_REF_PROTECTED')=='true' and
        env.get('GITHUB_WORKFLOW_REF')==old.WORKFLOW and env.get('GITHUB_WORKFLOW_SHA')==env.get('GITHUB_SHA') and
        env.get('GITHUB_RUN_ATTEMPT')=='1' and re.fullmatch(r'[1-9][0-9]{0,19}',env.get('GITHUB_RUN_ID','')) is not None and
        (event.get('repository') or {}).get('id')==base.REPO_ID and (event.get('repository') or {}).get('full_name')==base.REPO and
        (event.get('repository') or {}).get('private') is False and (event.get('sender') or {}).get('id')==int(base.OWNER_ID),
        'V2_OWNER_PROVENANCE')
    return raw

def provider_owner_input(env,now_ms):
    raw=provider_owner_event(env)
    p=old._strict_json(raw)
    require(type(p) is dict and set(p)==PERMIT_KEYS and p['version']==PERMIT_VERSION and p['purpose']==PURPOSE and
        p['old_proof']==old.OLD_PROOF and p['prior_denied_scope_proof']==op.DENIED_PROOF and
        sha(p['code_build_sha'],40) and p['code_build_sha']==env.get('GITHUB_SHA') and sha(p['anchor_runtime_sha'],40) and
        sha(p['anchor_ordinary_proof_sha256']) and sha(p['anchor_primary_fingerprint_sha256']) and
        type(p['max_successors']) is int and p['max_successors']==1 and sha(p['nonce']) and
        type(p['anchor_run_number']) is int and type(p['expected_run_number']) is int and
        p['anchor_run_number']+1==p['expected_run_number'] and
        str(p['expected_run_number'])==env.get('GITHUB_RUN_NUMBER') and
        type(p['issued_ms']) is int and type(p['expires_ms']) is int and
        0<p['issued_ms']<=now_ms<=p['expires_ms'] and 0<p['expires_ms']-p['issued_ms']<=old.MAX_PERMIT_INTERVAL_MS,
        'V2_PERMIT_SCOPE')
    return p

def restored_prior(env,git=base.git_bytes):
    repo=Path(env['RUNNER_TEMP'])/'alfa-transport'
    require(repo.is_dir() and not repo.is_symlink() and repo.resolve()==repo,'V2_SOURCE_IDENTITY')
    actual=env.get('ALFA_RESET_PRIOR_RUNTIME_SHA')
    require(sha(actual,40),'V2_SOURCE_IDENTITY')
    def one(*args):return git(repo,*args).decode('ascii').strip()
    require(one('remote','get-url','origin')=='https://github.com/'+base.REPO+'.git' and
        one('rev-parse','--verify','HEAD')==actual,'V2_SOURCE_IDENTITY')
    # True raw commit header, even when shallow; no rev-list ancestry guess.
    raw=git(repo,'cat-file','commit',actual)
    require(0<len(raw)<=65536 and hashlib.sha1(b'commit '+str(len(raw)).encode()+b'\0'+raw).hexdigest()==actual,
        'V2_SUCCESSOR_PARENT')
    headers=raw.split(b'\n\n',1)[0].splitlines()
    parents=[x[7:].decode('ascii') for x in headers if x.startswith(b'parent ')]
    trees=[x[5:].decode('ascii') for x in headers if x.startswith(b'tree ')]
    require(len(parents)==1 and sha(parents[0],40) and len(trees)==1 and sha(trees[0],40),'V2_SUCCESSOR_PARENT')
    sb=one('rev-parse',actual+':'+base.STATE);mb=one('rev-parse',actual+':'+base.MEMORY)
    require(sha(sb,40) and sha(mb,40),'V2_SOURCE_IDENTITY')
    sr=git(repo,'cat-file','blob',sb);mr=git(repo,'cat-file','blob',mb)
    require(0<len(sr)<=16*1024*1024 and 0<len(mr)<=112*1024*1024 and
        base.git_blob(sr)==sb and base.git_blob(mr)==mb,'V2_SOURCE_IDENTITY')
    state=_raw_obj(sr);memory=_raw_obj(mr);health=state.get('health') or {}
    require(state.get('alfa_runtime')==base.IDENT and health.get('source')=='GITHUB_ACTIONS' and
        health.get('status')=='OK' and str(health.get('run_attempt'))=='1' and
        type(state.get('updated_ts')) is int and state['updated_ts']==memory.get('last_run_ts'),
        'V2_SOURCE_IDENTITY')
    history=op.known_history(state)
    fingerprint=op.protected_fingerprint(state,memory,git(repo,'ls-tree','-r','-z',actual,'closure_events'))
    meta=((state.get('main_summary') or {}).get('decision_audit') or {}).get('native_dna_ab_source') or {}
    require(meta.get('status')=='SOURCE_STORED_EPHEMERAL' and meta.get('code_build_sha')==env.get('GITHUB_SHA') and
        meta.get('prior_runtime_sha')==parents[0] and meta.get('asof_ts')==state['updated_ts'],'V2_ORDINARY_SOURCE')
    try:rid=int(health['run_id'])
    except (ValueError,TypeError,KeyError):raise ValueError('V2_SOURCE_IDENTITY')
    require(rid>0 and str(rid)==str(health['run_id']),'V2_SOURCE_IDENTITY')
    return dict(runtime_sha=actual,runtime_parent=parents[0],runtime_tree=trees[0],state_blob=sb,memory_blob=mb,
        updated_ts=state['updated_ts'],run_id=rid,native_source_sha256=src.digest(meta),
        protected_primary=fingerprint,old_history=history)

def resolve(env,p,api,actual,now_ms):
    runs=api.runs()
    n=p['expected_run_number'];build=p['code_build_sha'];anchor_no=p['anchor_run_number']
    def find(number):
        selected=[r for r in runs if r.get('run_number')==number]
        require(len(selected)==1,'V2_PROVIDER_RUN')
        return run_proof(selected[0],number=number,build=build)
    current=[r for r in runs if r.get('run_number')==n]
    require(len(current)==1,'V2_PROVIDER_RUN')
    current=current[0]
    require(str(current.get('id'))==env['GITHUB_RUN_ID'] and current.get('head_sha')==build and
        current.get('event')=='workflow_dispatch' and current.get('head_branch')=='main' and
        current.get('status')=='in_progress' and current.get('run_attempt')==1 and
        (current.get('actor') or {}).get('id')==int(base.OWNER_ID) and
        (current.get('triggering_actor') or {}).get('id')==int(base.OWNER_ID),'V2_PROVIDER_RUN')
    anchor=find(anchor_no);paper_job(api,anchor);ap,aa=typed_proof(api,anchor)
    require(ap['receipt']['runtime_sha']==p['anchor_runtime_sha'] and
        ap['proof_sha256']==p['anchor_ordinary_proof_sha256'] and
        ap['protected_primary']['sha256']==p['anchor_primary_fingerprint_sha256'],'V2_ANCHOR_PROOF')
    historical=lineage(api,runs,anchor_no,build,p['anchor_runtime_sha'])
    require(historical['anchor_updated_ts']==ap['receipt']['updated_ts'],'V2_LINEAGE_GAP')
    if actual['runtime_sha']==p['anchor_runtime_sha']:
        cp,ca=ap,aa;run=anchor;count=0
    else:
        require(actual['runtime_parent']==p['anchor_runtime_sha'],'V2_SUCCESSOR_PARENT')
        run=find(n+1);paper_job(api,run);cp,ca=typed_proof(api,run);count=1
        require(cp['receipt']['runtime_parent']==p['anchor_runtime_sha'] and
            cp['receipt']['runtime_sha']==actual['runtime_sha'] and
            cp['protected_primary']==ap['protected_primary'] and
            cp['old_history']==ap['old_history'] and cp['receipt']['updated_ts']>ap['receipt']['updated_ts'],
            'V2_PRIMARY_CHANGED')
    # Reject an additional executed/failed attempt after the anchor;
    # a future queued ordinary cannot have changed this restored pointer.
    allowed={n,anchor_no}|({n+1} if count else set())
    for candidate in runs:
        cn=candidate.get('run_number')
        if type(cn) is int and cn>anchor_no and cn not in allowed:
            require(candidate.get('status') in ('queued','pending','requested','waiting') and
                candidate.get('conclusion') is None,'V2_INTERVENING_ATTEMPT')
    require(run['run_id']==actual['run_id'] and all(cp['receipt'][k]==actual[k] for k in
        ('runtime_sha','runtime_parent','runtime_tree','state_blob','memory_blob','updated_ts')) and
        cp['protected_primary']==actual['protected_primary'] and cp['old_history']==actual['old_history'] and
        cp['native_source_sha256']==actual['native_source_sha256'],'V2_SUCCESSOR_PROOF')
    # Reverify official provider ref in the same protected run before sealing.
    # Existing restore/atomic persist also fail closed if any other writer moves.
    receipt=dict(version=old.VERSION,purpose=old.PURPOSE,owner_actor_id=old.OWNER_ID,
        repository_id=old.REPO_ID,workflow_ref=old.WORKFLOW,run_id=env['GITHUB_RUN_ID'],
        run_number=n,run_attempt=1,code_build_sha=build,prior_runtime_sha=actual['runtime_sha'],
        issued_ms=p['issued_ms'],authorized_ms=now_ms,expires_ms=p['expires_ms'],
        permit_sha256=src.digest(p),old_proof=dict(old.OLD_PROOF),
        preflight_verified_ms=now_ms,
        protocol=PROTOCOL,anchor_runtime_sha=p['anchor_runtime_sha'],anchor_run_number=anchor_no,
        anchor_proof_sha256=ap['proof_sha256'],anchor_artifact=aa,actual_prior_proof_sha256=cp['proof_sha256'],
        actual_prior_artifact=ca,actual_prior_run_id=run['run_id'],actual_prior_run_number=run['run_number'],
        actual_parent_sha=actual['runtime_parent'],successor_count=count,protected_primary_sha256=actual['protected_primary']['sha256'],
        prior_denied_scope_proof_sha256=digest(op.DENIED_PROOF),prior_denied_scope_proof=dict(op.DENIED_PROOF),lineage=historical)
    return receipt

def preflight(env,now_ms=None):
    now_ms=time.time_ns()//1_000_000 if now_ms is None else now_ms
    p=provider_owner_input(env,now_ms)
    try:
        actual=restored_prior(env)
        api=Provider(env.get('GH_TOKEN',''))
        receipt=resolve(env,p,api,actual,now_ms)
        repo=Path(env['RUNNER_TEMP'])/'alfa-transport'
        require(base.git_bytes(repo,'ls-remote','--refs','origin',base.REF).decode('ascii').strip()==
            actual['runtime_sha']+'\t'+base.REF,'V2_SOURCE_IDENTITY')
        require(time.time_ns()//1_000_000<=p['expires_ms'],'V2_PERMIT_SCOPE')
        return dict(mode='GENESIS',permit=old._signed(receipt,'preflight_sha256'))
    except Exception as exc:
        return dict(mode='REFUSED',reason=safe_reason(exc),fatal=True,
            attempted_scope_sha256=src.digest(p),run_id=env['GITHUB_RUN_ID'])

def write_context(env,context):
    temp=Path(env['RUNNER_TEMP'])
    require(temp.is_absolute() and temp.resolve()==temp and temp.is_dir(),'V2_CONTEXT_UNAVAILABLE')
    dest=temp/DIR;dest.mkdir(mode=0o700,exist_ok=False)
    raw=src._json_bytes(context);require(0<len(raw)<=12000,'V2_CONTEXT_UNAVAILABLE')
    fd=os.open(dest/CONTEXT,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw)

def owner_context(previous,env,now_ms):
    # Local paper stage: never provider API or market calls. Revalidate the
    # exact original protected owner input and bounded sealed preflight.
    if env.get(REQUEST_FLAG)!='true':return None
    authenticated=False
    try:
        provider_owner_event(env)
        authenticated=True
        p=provider_owner_input(env,now_ms)
        require(env.get(src.FLAG)=='true' and not any(env.get(k,'false').lower() in ('true','success','1') for k in src.PRIVATE_FLAGS),
            'V2_OWNER_PROVENANCE')
        require(old.KEY not in (previous or {}) and
            ((previous or {}).get('v2_launch_refusal') or {}).get('continuity_broken') is not True,'V2_ALREADY_ATTEMPTED')
        hist,_,_=old._historical(previous)
        refusal=(previous or {}).get('v2_launch_refusal')
        require(refusal is None or refusal==op.DENIED_PROOF['refusal'],'V2_ALREADY_ATTEMPTED')
        path=Path(env['RUNNER_TEMP'])/DIR/CONTEXT
        require(path.is_absolute() and path.parent.resolve()==path.parent and not path.is_symlink() and
            path.is_file() and 0<path.stat().st_size<=12000,'V2_CONTEXT_UNAVAILABLE')
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=12000,'V2_CONTEXT_UNAVAILABLE')
            with os.fdopen(fd,'rb',closefd=False) as f:raw=f.read(12001)
            require(len(raw)==st.st_size,'V2_CONTEXT_UNAVAILABLE')
        finally:os.close(fd)
        path.unlink() # consume local hash-only preflight once
        obj=_raw_obj(raw)
        require(type(obj) is dict and obj.get('mode') in ('GENESIS','REFUSED'),'V2_CONTEXT_UNAVAILABLE')
        if obj['mode']=='REFUSED':
            require(obj.get('fatal') is True and obj.get('attempted_scope_sha256')==src.digest(p) and
                obj.get('run_id')==env['GITHUB_RUN_ID'],'V2_CONTEXT_UNAVAILABLE')
            return dict(mode='REFUSED',reason=safe_reason(ValueError(obj.get('reason'))),fatal=True,
                attempted_scope_sha256=src.digest(p),prior_denied_scope_proof_sha256=digest(op.DENIED_PROOF))
        rec=obj.get('permit')
        require(old._verified(rec,'preflight_sha256') and rec.get('protocol')==PROTOCOL and
            rec.get('permit_sha256')==src.digest(p) and rec.get('run_id')==env['GITHUB_RUN_ID'] and
            rec.get('code_build_sha')==env['GITHUB_SHA'] and rec.get('prior_runtime_sha')==env.get('ALFA_RESET_PRIOR_RUNTIME_SHA') and
            rec.get('anchor_runtime_sha')==p['anchor_runtime_sha'] and rec.get('anchor_proof_sha256')==p['anchor_ordinary_proof_sha256'] and
            rec.get('protected_primary_sha256')==p['anchor_primary_fingerprint_sha256'] and rec.get('run_number')==p['expected_run_number'],
            'V2_CONTEXT_UNAVAILABLE')
        require(type(rec.get('preflight_verified_ms')) is int and p['issued_ms']<=rec['preflight_verified_ms']<=now_ms and
            rec.get('authorized_ms')==rec['preflight_verified_ms'],'V2_CONTEXT_UNAVAILABLE')
        rec={k:v for k,v in rec.items() if k!='preflight_sha256'}
        rec={**rec,'authorized_ms':now_ms,'history_sha256':src.digest(hist)}
        return dict(mode='GENESIS',permit=old._signed(rec,'scope_sha256'))
    except Exception as exc:
        # An explicit authenticated scope that cannot verify is consumed by
        # a fatal refusal marker; never silently fall back to exact V1 mode.
        return dict(mode='REFUSED',reason=safe_reason(exc),fatal=authenticated,unauthorized=not authenticated,
            prior_denied_scope_proof_sha256=digest(op.DENIED_PROOF))

def main():
    try:
        context=preflight(os.environ)
        write_context(os.environ,context)
        print('V2_SUCCESSOR_PREFLIGHT_'+('READY' if context['mode']=='GENESIS' else 'HOLD'))
        return 0
    except Exception:
        print('V2_SUCCESSOR_PREFLIGHT_HOLD')
        return 2
if __name__=='__main__':raise SystemExit(main())
