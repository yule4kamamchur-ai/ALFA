"""Owner-bound one-shot shared OFF source custody. Default empty; no market or state writer."""
from __future__ import annotations
import hashlib,json,os,re,stat,subprocess,time,sys
from pathlib import Path

VERSION='ALFA_SHARED_OFF_PERMIT_V1'
REPO='yule4kamamchur-ai/ALFA'
REPO_ID=1503999681
OWNER='yule4kamamchur-ai'
OWNER_ID=286479969
WORKFLOW=REPO+'/.github/workflows/alfa-paper.yml@refs/heads/main'
ROOT_NAME='shared-off-one-shot-v1'
HS='permit.json'
RETAINED='retained.json'
USED='consumed.json'
FILES=(HS,RETAINED,USED,'native-dna-ab-input-v1.json','native-dna-ab-source-v1.json')
CAP=6*1024*1024
MAX_PERMIT_AGE_MS=300000
MAX_AFTER_NATIVE_MS=60000
MAX_CHILD_S=6
HEX40=re.compile(r'[a-f0-9]{40}\Z')
HEX64=re.compile(r'[a-f0-9]{64}\Z')
ALLOWED_INPUTS={'bootstrap','reset_session_v2','candidate_only_v2','dna_v2_prospective_permit','dna_v2_successor_permit','persist','shared_off_permit','reset_session_v3_parent'}

class Hold(RuntimeError):pass

def need(ok,code):
    if not ok:raise Hold(code)

def clock():return time.time_ns()//1000000
def canonical(v):return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
def digest(v):return hashlib.sha256(canonical(v)).hexdigest()
def sha(v):return type(v) is str and HEX40.fullmatch(v) is not None
def hash64(v):return type(v) is str and HEX64.fullmatch(v) is not None
def owned(path,*,directory=False):
    try:
        st=path.lstat()
        return st.st_uid==os.getuid() and not st.st_mode&0o077 and (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))
    except OSError:return False

def root():
    t=Path(os.environ.get('RUNNER_TEMP',''))
    need(t.is_absolute() and t.is_dir() and not t.is_symlink(),'SHARED_OFF_RUNNER_ROOT')
    p=t/'alfa-private'
    need(owned(p,directory=True),'SHARED_OFF_PRIVATE_ROOT')
    return p

def spool():
    p=root()/ROOT_NAME
    need(owned(p,directory=True),'SHARED_OFF_CUSTODY_ROOT')
    return p

def read(p,cap):
    need(owned(p) and 0<p.stat().st_size<=cap,'SHARED_OFF_CUSTODY_FILE')
    fd=os.open(p,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and not st.st_mode&0o077,'SHARED_OFF_CUSTODY_FILE')
        b=f.read(cap+1)
    need(0<len(b)<=cap,'SHARED_OFF_CUSTODY_FILE')
    return b

def write(p,obj):
    data=canonical(obj)
    need(len(data)<=8192,'SHARED_OFF_RECEIPT_CAP')
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(fd,'wb') as f:f.write(data)

def clean():
    # Fixed owner directory only, never follow symlinks or remove other state.
    try:
        p=root()/ROOT_NAME
        if not owned(p,directory=True):return
        for name in FILES:
            q=p/name
            try:q.unlink(missing_ok=True)
            except OSError:pass
        try:p.rmdir()
        except OSError:pass
    except Exception:pass

def _bool_input(value,expected):
    return value is expected or (type(value) is str and value==('true' if expected else 'false'))

def _repo(x):
    return (type(x) is dict and type(x.get('id')) is int and x['id']==REPO_ID
        and x.get('full_name')==REPO and x.get('private') is False
        and (x.get('owner') or {}).get('id')==OWNER_ID and (x.get('owner') or {}).get('login')==OWNER)

def authorize(event,env,expected_prior,now):
    # Provider event (not arbitrary env switch) and immutable owner/build/run scope.
    need(env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REPOSITORY')==REPO
        and env.get('GITHUB_REPOSITORY_ID')==str(REPO_ID) and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
        and env.get('GITHUB_REF')=='refs/heads/main' and env.get('GITHUB_REF_PROTECTED')=='true'
        and env.get('GITHUB_ACTOR')==OWNER and env.get('GITHUB_ACTOR_ID')==str(OWNER_ID)
        and env.get('GITHUB_TRIGGERING_ACTOR')==OWNER and env.get('GITHUB_RUN_ATTEMPT')=='1'
        and env.get('GITHUB_WORKFLOW_REF')==WORKFLOW and env.get('GITHUB_WORKFLOW_SHA')==env.get('GITHUB_SHA')
        and sha(env.get('GITHUB_SHA')) and sha(expected_prior),'SHARED_OFF_PROVIDER_SCOPE')
    need(type(event) is dict and _repo(event.get('repository')) and event.get('ref') in ('main','refs/heads/main')
        and (event.get('sender') or {}).get('login')==OWNER and (event.get('sender') or {}).get('id')==OWNER_ID,
        'SHARED_OFF_OWNER_EVENT')
    inp=event.get('inputs')
    need(type(inp) is dict and set(inp)<=ALLOWED_INPUTS and _bool_input(inp.get('persist'),True)
        and all(_bool_input(inp.get(k),False) for k in ('bootstrap','reset_session_v2','candidate_only_v2'))
        and all(inp.get(k,'')=='' for k in ('dna_v2_prospective_permit','dna_v2_successor_permit','reset_session_v3_parent')),
        'SHARED_OFF_CONFLICTING_SCOPE')
    raw=inp.get('shared_off_permit')
    need(type(raw) is str and 0<len(raw)<=2048,'SHARED_OFF_PERMIT_MISSING')
    from alfa_native_dna_ab_v2_scope import _strict_json
    permit=_strict_json(raw)
    need(type(permit) is dict and set(permit)=={'version','build_sha','prior_runtime_sha','run_number','expires_ms'}
        and permit['version']==VERSION and permit['build_sha']==env['GITHUB_SHA'] and permit['prior_runtime_sha']==expected_prior
        and type(permit['run_number']) is int and permit['run_number']>0 and str(permit['run_number'])==env.get('GITHUB_RUN_NUMBER')
        and type(permit['expires_ms']) is int and type(now) is int and 0<permit['expires_ms']-now<=MAX_PERMIT_AGE_MS
        and type(env.get('GITHUB_RUN_ID')) is str and re.fullmatch('[1-9][0-9]{0,19}',env['GITHUB_RUN_ID']) is not None,'SHARED_OFF_PERMIT_SCOPE')
    return dict(permit=permit,run_id=env['GITHUB_RUN_ID'],attempt=1,scope_sha256=digest(permit))

def _event():
    p=Path(os.environ.get('GITHUB_EVENT_PATH',''))
    need(p.is_absolute() and p.is_file() and not p.is_symlink() and p.stat().st_size<=65536,'SHARED_OFF_OWNER_EVENT')
    from alfa_native_dna_ab_v2_scope import _strict_json
    return _strict_json(p.read_bytes())

def _git_env():
    # Explicit no credentials, askpass, global config, hooks, or network.
    return {'PATH':'/usr/bin:/bin','LC_ALL':'C','GIT_TERMINAL_PROMPT':'0',
        'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_OPTIONAL_LOCKS':'0','GIT_NO_REPLACE_OBJECTS':'1','GIT_NO_LAZY_FETCH':'1'}

def git(*args,cap=4096):
    p=Path(os.environ.get('RUNNER_TEMP',''))/'alfa-transport'
    need(p.is_absolute() and p.is_dir() and not p.is_symlink() and not (p/'.git').is_symlink(),'SHARED_OFF_TRANSPORT')
    # Local object queries must not lazily fetch promisor objects or use any
    # transport protocol; sole remote read is separate provider_runtime_head.
    deny=[v for proto in ('https','http','ssh','git','file','ext') for v in ('-c','protocol.'+proto+'.allow=never')]
    result=subprocess.run(['/usr/bin/git','--no-replace-objects','-c','protocol.allow=never',*deny,'-C',str(p),*args],env=_git_env(),capture_output=True,timeout=2,check=True)
    need(len(result.stdout)<=cap,'SHARED_OFF_GIT_CAP')
    return result.stdout

def provider_runtime_head():
    # One bounded, anonymous provider metadata read AFTER successful push.
    # Never called by the detached child; no writer token or retry.
    ref='refs/heads/alfa-runtime'
    r=subprocess.run(['/usr/bin/git','-c','credential.helper=','-c','http.extraHeader=','ls-remote','--exit-code','--refs','https://github.com/'+REPO+'.git',ref],
        cwd=str(root()),env=_git_env(),capture_output=True,timeout=3,check=True)
    rows=r.stdout.decode('ascii').splitlines()
    need(len(rows)==1,'SHARED_OFF_PROVIDER_REF_UNKNOWN')
    parts=rows[0].split()
    need(len(parts)==2 and sha(parts[0]) and parts[1]==ref,'SHARED_OFF_PROVIDER_REF_UNKNOWN')
    return parts[0]


def object_hash(kind,data):
    return hashlib.sha1(kind.encode('ascii')+b' '+str(len(data)).encode('ascii')+b'\0'+data).hexdigest()


def git_json(commit,name,cap):
    need(sha(commit) and name in ('multi_scanner_state.json','multi_scanner_memory.json','multi_scanner_events.json'),'SHARED_OFF_GIT_PATH')
    ref=commit+':state/'+name
    size=int(git('cat-file','-s',ref))
    need(0<size<=cap,'SHARED_OFF_GIT_CAP')
    blob=git('rev-parse',ref).decode('ascii').strip()
    data=git('cat-file','blob',ref,cap=cap)
    need(sha(blob) and len(data)==size and object_hash('blob',data)==blob,'SHARED_OFF_GIT_BLOB')
    return json.loads(data)

def _held(state):
    from alfa_native_dna_ab_source import RUNTIME_KEY
    import alfa_native_dna_ab_v2_scope as v2
    outer=state.get(RUNTIME_KEY)
    v=(outer or {}).get(v2.KEY)
    need(type(outer) is dict and v2._verified(v) and v.get('status')=='HOLD'
        and v2.continuation_context(outer)=={'mode':'HOLD'},'SHARED_OFF_B_NOT_EXACT_HOLD')
    return digest(outer)

def prepare():
    prior=os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA')
    scope=authorize(_event(),os.environ,prior,clock())
    need(git('rev-parse','HEAD').decode().strip()==prior,'SHARED_OFF_PRIOR_MOVED')
    state=git_json(prior,'multi_scanner_state.json',16*1024*1024)
    from ops.alfa_persist_receipt import IDENT
    need(state.get('alfa_runtime')==IDENT and (state.get('health') or {}).get('source')=='GITHUB_ACTIONS'
        and type(state.get('updated_ts')) is int and 0<=clock()-state['updated_ts']<=180000
        and state.get('main_status')=='OK' and (state.get('health') or {}).get('status')=='OK','SHARED_OFF_PRIOR_STALE')
    scope['held_b_sha256']=_held(state)
    p=root()/ROOT_NAME
    p.mkdir(mode=0o700,exist_ok=False)
    try:write(p/HS,scope)
    except Exception:clean();raise

def verify_scope():
    p=spool();stored=json.loads(read(p/HS,8192))
    # Recheck exact event, build, prior, run and wall before every phase.
    original=authorize(_event(),os.environ,os.environ.get('ALFA_RESET_PRIOR_RUNTIME_SHA'),clock())
    need(type(stored) is dict and set(stored)==set(original)|{'held_b_sha256'}
        and all(stored[k]==v for k,v in original.items()) and hash64(stored.get('held_b_sha256')),'SHARED_OFF_SCOPE_CHANGED')
    need(not (p/USED).exists(),'SHARED_OFF_ALREADY_CONSUMED')
    return p,stored

def retain_from_ordinary(source_root,state,previous,context,owner_context):
    """Only existing B HOLD cleanup: move exact already-written files, no state edits."""
    from alfa_native_dna_ab_source import SOURCE_NAME,META_NAME,digest as source_digest
    try:
        p,scope=verify_scope()
        need(source_root==root() and owner_context is None and context=={'mode':'HOLD'}
            and _held(state)==scope['held_b_sha256'] and digest(previous)==scope['held_b_sha256'],
            'SHARED_OFF_B_NOT_EXACT_HOLD')
        da=state['main_summary']['decision_audit'];meta=da['native_dna_ab_source']
        raw=read(source_root/SOURCE_NAME,CAP);original=json.loads(read(source_root/META_NAME,8192))
        need(meta==original and meta.get('status')=='SOURCE_STORED_EPHEMERAL'
            and meta.get('code_build_sha')==scope['permit']['build_sha'] and meta.get('prior_runtime_sha')==scope['permit']['prior_runtime_sha']
            and meta.get('asof_ts')==state.get('updated_ts') and type(meta.get('asof_ts')) is int
            and len(raw)==meta.get('frame_bytes') and hashlib.sha256(raw).hexdigest()==meta.get('frame_sha256')
            and source_digest(da.get('native_dna_ab_receipts'))==meta.get('baseline_receipt_sha256')
            and hash64(meta.get('prior_book_sha256')) and (state['main_summary'].get('primary_depth_final_gate') or {}).get('status')=='OBSERVED',
            'SHARED_OFF_SOURCE_UNSEALED')
        del raw
        for name in (SOURCE_NAME,META_NAME):
            need(not (p/name).exists(),'SHARED_OFF_SOURCE_DUPLICATE')
            os.rename(source_root/name,p/name)
        write(p/RETAINED,dict(asof_ts=meta['asof_ts'],frame_sha256=meta['frame_sha256'],
            baseline_receipt_sha256=meta['baseline_receipt_sha256'],held_b_sha256=scope['held_b_sha256']))
        return True
    except Exception:
        # Ordinary cleanup still executes; no research exception escapes.
        clean()
        return False

def consume_after_push():
    p,scope=verify_scope()
    need(os.environ.get('ACTUAL_PUBLIC_PERSIST_OUTCOME')=='success','SHARED_OFF_PROVIDER_PERSIST_NOT_CONFIRMED')
    retained=json.loads(read(p/RETAINED,8192))
    actual=git('rev-parse','HEAD').decode().strip()
    prior=scope['permit']['prior_runtime_sha']
    need(sha(actual) and actual!=prior,'SHARED_OFF_PROVIDER_COMMIT_PARENT')
    raw_commit=git('cat-file','commit',actual,cap=16384)
    need(object_hash('commit',raw_commit)==actual,'SHARED_OFF_PROVIDER_COMMIT_HASH')
    header=raw_commit.split(b'\n\n',1)[0].splitlines()
    parents=[x[7:].decode('ascii') for x in header if x.startswith(b'parent ')]
    trees=[x[5:].decode('ascii') for x in header if x.startswith(b'tree ')]
    need(parents==[prior] and len(trees)==1 and sha(trees[0]),'SHARED_OFF_PROVIDER_COMMIT_PARENT')
    # Verify current local public transport remote is exact; no remote/network read.
    need(git('remote','get-url','origin').decode().strip()=='https://github.com/'+REPO+'.git','SHARED_OFF_TRANSPORT_ORIGIN')
    need(provider_runtime_head()==actual,'SHARED_OFF_PROVIDER_REF_MISMATCH')
    state=git_json(actual,'multi_scanner_state.json',16*1024*1024)
    from ops.alfa_persist_receipt import IDENT
    health=state.get('health') or {}
    need(state.get('alfa_runtime')==IDENT and health.get('source')=='GITHUB_ACTIONS'
        and str(health.get('run_id'))==scope['run_id'] and str(health.get('run_attempt'))=='1','SHARED_OFF_NATIVE_RUN_IDENTITY')
    need(_held(state)==scope['held_b_sha256']==retained.get('held_b_sha256')
        and type(state.get('updated_ts')) is int and state['updated_ts']==retained.get('asof_ts')
        and 0<=clock()-state['updated_ts']<=MAX_AFTER_NATIVE_MS
        and state.get('main_status')=='OK' and (state.get('health') or {}).get('status')=='OK'
        and scope['permit']['expires_ms']-clock()>=MAX_CHILD_S*1000,'SHARED_OFF_AFTER_PUSH_SCOPE')
    da=state['main_summary']['decision_audit'];meta=da['native_dna_ab_source']
    need(meta.get('frame_sha256')==retained.get('frame_sha256')
        and meta.get('baseline_receipt_sha256')==retained.get('baseline_receipt_sha256')
        and json.loads(read(p/'native-dna-ab-source-v1.json',8192))==meta,'SHARED_OFF_PROVIDER_SOURCE_IDENTITY')
    write(p/USED,dict(actual_runtime_sha=actual,scope_sha256=scope['scope_sha256']))
    return p,scope,actual,prior

def _child_env():
    # No GH_TOKEN, OIDC, GITHUB_ENV/OUTPUT, askpass, inherited PYTHONPATH or writer.
    return {'RUNNER_TEMP':os.environ['RUNNER_TEMP'],'PATH':'/usr/bin:/bin',
        'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1','LC_ALL':'C'}


def after_push():
    # Parent has trusted provider step outcome; child receives only owned
    # source and immutable local Git object identities. No stdout on failure.
    try:
        p,scope,actual,prior=consume_after_push()
        call=subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve().parent/'ops'/'alfa_shared_off_replay.py'),
            actual,prior,scope['scope_sha256']],env=_child_env(),capture_output=True,timeout=MAX_CHILD_S,check=True)
        need(0<len(call.stdout)<=8192 and not call.stderr,'SHARED_OFF_CHILD_OUTPUT')
        result=json.loads(call.stdout)
        from ops.alfa_shared_off_replay import validate_public
        need(validate_public(result,actual,prior,scope['scope_sha256']),'SHARED_OFF_CHILD_OUTPUT')
        print(json.dumps(result,sort_keys=True,allow_nan=False,separators=(',',':')))
    except Exception:
        # Failed push, stale/expired, unsealed, or child failure: no research
        # evidence is released. Fixed generic message only; ordinary succeeded
        # or failed on its own authority and is never rerun.
        print('SHARED_OFF_HOLD_NO_RESULT')
    finally:clean()


if __name__=='__main__':
    try:
        if sys.argv[1:]==['prepare']:
            prepare();print('SHARED_OFF_PERMIT_PREPARED')
        elif sys.argv[1:]==['after-push']:
            after_push()
        else:raise Hold('SHARED_OFF_ARGS')
    except Exception:
        clean();print('SHARED_OFF_HOLD_NO_RESULT')
