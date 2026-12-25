"""Post-persist hash-only receipt. Never scans, mutates ALFA runtime or reads private books."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Mapping

REPO='yule4kamamchur-ai/ALFA'
REPO_ID=1503999681
OWNER_ID='286479969'
REF='refs/heads/alfa-runtime'
WORKFLOW='.github/workflows/alfa-paper.yml'
STATE='state/multi_scanner_state.json'
MEMORY='state/multi_scanner_memory.json'
OUTDIR='alfa-persist-receipt-v1'
IDENT={'project':'ALFA','mode':'PAPER','schema':1,'instance':'87ce9395a35a493788c238a09162ebd1'}
class Hold(RuntimeError):pass

def require(ok, reason):
    if not ok: raise Hold(reason)

def sha(value):
    return type(value) is str and bool(re.fullmatch(r'[a-f0-9]{40}',value))

def git_blob(raw):
    return hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()

def git_bytes(repo, *args):
    # No environment credentials, no shell or write commands. The checkout was
    # created by the existing restore/persist implementation in RUNNER_TEMP.
    env={**os.environ,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_TERMINAL_PROMPT':'0','GIT_NO_REPLACE_OBJECTS':'1','LC_ALL':'C'}
    for key in ('GIT_CONFIG_COUNT','GIT_CONFIG_PARAMETERS','GIT_ASKPASS','SSH_ASKPASS','GH_TOKEN','GITHUB_TOKEN',
                'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL'):
        env.pop(key,None)
    return subprocess.run(['git','-C',str(repo),*args],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8,check=True).stdout

def build_receipt(env: Mapping[str,str], git=git_bytes, *, ordinary_hook=None):
    expected={'GITHUB_REPOSITORY':REPO,'GITHUB_REPOSITORY_ID':str(REPO_ID),'GITHUB_ACTOR_ID':OWNER_ID,
              'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
              'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTIONS':'true','GITHUB_WORKFLOW_REF':REPO+'/'+WORKFLOW+'@refs/heads/main',
              'ACTUAL_PUBLIC_PERSIST_OUTCOME':'success'}
    require(all(env.get(k)==v for k,v in expected.items()) and env.get('GITHUB_ACTOR') and
            env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR'),'HOLD_SOURCE_LANE')
    build=env.get('GITHUB_SHA');run_str=env.get('GITHUB_RUN_ID','')
    require(sha(build) and env.get('GITHUB_WORKFLOW_SHA')==build and re.fullmatch(r'[1-9][0-9]{0,15}',run_str),'HOLD_BUILD_RUN')
    run=int(run_str)
    temp=Path(env['RUNNER_TEMP']);repo=temp/'alfa-transport'
    require(temp.is_absolute() and temp.resolve()==temp and repo.resolve()==repo and repo.is_dir(),'HOLD_RUNNER_SCOPE')
    def one(*args): return git(repo,*args).decode('ascii').strip()
    require(one('remote','get-url','origin')=='https://github.com/'+REPO+'.git','HOLD_REMOTE_SCOPE')
    head=one('rev-parse','--verify','HEAD')
    require(sha(head),'HOLD_RUNTIME_HEAD')
    # Read the official public remote ref after persist. If moved or unavailable,
    # do not produce a receipt or change the original successful PAPER cycle.
    require(one('ls-remote','--refs','origin',REF)==head+'\t'+REF,'HOLD_REMOTE_HEAD')
    parents=one('show','-s','--format=%P',head).split()
    tree=one('rev-parse',head+'^{tree}')
    sb=one('rev-parse',head+':'+STATE);mb=one('rev-parse',head+':'+MEMORY)
    require(len(parents)==1 and parents[0]!=head and all(sha(v) for v in [parents[0],tree,sb,mb]),'HOLD_COMMIT_TREE')
    state_raw=git(repo,'cat-file','blob',sb);mem_raw=git(repo,'cat-file','blob',mb)
    require(0<len(state_raw)<=16*1024*1024 and 0<len(mem_raw)<=112*1024*1024 and git_blob(state_raw)==sb and git_blob(mem_raw)==mb,'HOLD_BLOB_BYTES')
    state=json.loads(state_raw);mem=json.loads(mem_raw)
    health=state.get('health',{});ts=state.get('updated_ts')
    require(state.get('alfa_runtime')==IDENT and health.get('source')=='GITHUB_ACTIONS' and str(health.get('run_id'))==run_str and
            str(health.get('run_attempt'))=='1' and health.get('status')=='OK' and type(ts) is int and ts>0 and mem.get('last_run_ts')==ts,
            'HOLD_NATIVE_TWIN')
    # Return only approved public provenance metadata, never source content.
    receipt={'version':'ALFA_PERSIST_RECEIPT_V1','repository_id':REPO_ID,'run_id':run,'run_attempt':1,'workflow':WORKFLOW,
            'build_sha':build,'runtime_sha':head,'runtime_parent':parents[0],'runtime_tree':tree,
            'state_blob':sb,'memory_blob':mb,'updated_ts':ts}
    if ordinary_hook is not None:
        try:ordinary_hook(env,receipt,state,mem,repo,git)
        except Exception:pass # optional hash-only companion; V1 remains exact
    return receipt

def write_receipt(temp: Path, receipt: dict):
    raw=(json.dumps(receipt,sort_keys=True,separators=(',',':'))+'\n').encode('ascii')
    require(temp.resolve()==temp and temp.is_dir() and 0<len(raw)<=4096,'HOLD_OUTPUT_SCOPE')
    dest=temp/OUTDIR;dest.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(dest/'receipt.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    require(stat.S_IMODE((dest/'receipt.json').stat().st_mode)==0o600,'HOLD_RECEIPT_MODE')
    return hashlib.sha256(raw).hexdigest()

def emit_attestation_output(env:Mapping[str,str], digest:str):
    """Optional exact hash-only lane; never emit market bytes, never mutate receipt."""
    if env.get('ALFA_ATTEST_RECEIPT_ENABLED')!='true':return False
    build=env.get('GITHUB_SHA')
    require(sha(build) and env.get('ALFA_APPROVED_ATTESTATION_BUILD')==build and env.get('GITHUB_WORKFLOW_SHA')==build,
            'HOLD_ATTESTATION_BUILD')
    run=env.get('GITHUB_RUN_ID','')
    require(type(run) is str and bool(re.fullmatch(r'[1-9][0-9]{0,15}',run))
            and env.get('ALFA_APPROVED_ATTESTATION_RUN_ID')==run and env.get('GITHUB_RUN_ATTEMPT')=='1',
            'HOLD_ATTESTATION_RUN_PIN')
    require(type(digest) is str and bool(re.fullmatch(r'[a-f0-9]{64}',digest)),'HOLD_ATTESTATION_DIGEST')
    temp=Path(env['RUNNER_TEMP']);output=Path(env['GITHUB_OUTPUT'])
    require(temp.is_absolute() and temp.resolve()==temp and output.is_absolute() and output.resolve()==output
            and output.parent==temp/'_runner_file_commands' and re.fullmatch(r'set_output_[a-f0-9-]+',output.name),'HOLD_ATTESTATION_OUTPUT')
    fd=os.open(output,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode),'HOLD_ATTESTATION_OUTPUT')
        raw=('receipt_digest=sha256:'+digest+'\n').encode('ascii')
        require(os.write(fd,raw)==len(raw),'HOLD_ATTESTATION_OUTPUT')
    finally:os.close(fd)
    return True

def main():
    try:
        # Import solely from the exact checked-out code. V1 output schema,
        # artifact and attestation remain byte-for-byte unchanged.
        ordinary=None
        try:
            import sys
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from ops.alfa_v2_ordinary_proof import try_emit as ordinary
        except Exception:pass
        receipt=build_receipt(os.environ,ordinary_hook=ordinary);digest=write_receipt(Path(os.environ['RUNNER_TEMP']),receipt)
    except Exception:
        # No exception details or source bytes in public logs; caller continues PAPER.
        print('HOLD_PUBLIC_PERSIST_RECEIPT');return 2
    try:emit_attestation_output(os.environ,digest)
    except Exception:print('HOLD_PUBLIC_ATTESTATION_DIGEST')
    print('PUBLIC_PERSIST_RECEIPT_READY');return 0
if __name__=='__main__':raise SystemExit(main())
