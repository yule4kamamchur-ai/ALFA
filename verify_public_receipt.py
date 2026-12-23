"""Read-only verifier of ONE known public hash-only receipt and detached signer.
Never reads private data, creates an attestation, runs scanner, or writes custody.
No credentials; all network requests are bounded anonymous public GET.
"""
from __future__ import annotations
import hashlib,io,json,os,re,subprocess,tarfile,tempfile
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.parse import urlsplit
from urllib.error import HTTPError,URLError
REPO='yule4kamamchur-ai/ALFA'
REPO_ID=1503999681
OWNER_ID=286479969
SOURCE_RUN=51293218049
SIGNER_RUN=51294164040
SOURCE_BUILD='1de5e5469adbf8f4d529f069328f48f1d28db016'
SIGNER_BUILD='42a042765baec66f01bfe0525ae4ffd704c0a8c9'
RECEIPT_DIGEST='9c83155600f820281dfa4368035c5918e103fcaa0d23427f5b2d76e6a939def2'
SOURCE_WORKFLOW='.github/workflows/alfa-paper.yml'
SIGNER_WORKFLOW='.github/workflows/alfa-receipt-attest.yml'
SUBJECT='alfa-paper-persist-receipt-v1/receipt.json'
SOURCE_URI='https://github.com/'+REPO
SIGNER_URI=SOURCE_URI+'/'+SIGNER_WORKFLOW+'@refs/heads/main'
RUN_URI=SOURCE_URI+f'/actions/runs/{SIGNER_RUN}/attempts/1'
ROOT='https://api.github.com/repos/'+REPO
GH_VERSION='2.108.0'
GH_ARCHIVE='09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e'
GH_URL='https://github.com/cli/cli/releases/download/v2.108.0/gh_2.108.0_linux_amd64.tar.gz'
RECEIPT={"build_sha":"1de5e5469adbf8f4d529f069328f48f1d28db016","memory_blob":"3c1ef3971f9a5ce7ed88c613b86d784400416bfe","repository_id":1503999681,"run_attempt":1,"run_id":51293218049,"runtime_parent":"d630aeb93031d420beb1e2f86c09ef218d83be65","runtime_sha":"c173a1c9e2e3df9d269049668f589ced6ae046b9","runtime_tree":"2cb9fa4753651a9b068836da70e769cc8c518bfb","state_blob":"fa1264ed1c9b435dc6c9821c7cc940ce3a97852f","updated_ts":1798016622916,"version":"ALFA_PERSIST_RECEIPT_V1","workflow":SOURCE_WORKFLOW}
class Hold(RuntimeError):pass
class DiagnosticHold(Hold):pass
# Only bounded stage/category enums leave the process. Never print a provider
# exception, response body, signed URL, CLI stdout/stderr, or environment.
STAGES=frozenset(('RECEIPT','ORIGIN','ORIGIN_REPO','ORIGIN_SOURCE_RUN','ORIGIN_SIGNER_RUN',
                  'ORIGIN_COMMIT','ORIGIN_TREE','ATTESTATION_API','BUNDLE',
                  'GH_ARCHIVE_FETCH','GH_ARCHIVE_EXTRACT','GH_VERIFY','RESULT'))
DETAILS=frozenset(('HOLD_PUBLIC_FETCH','HOLD_PUBLIC_REDIRECT','HOLD_PUBLIC_RESPONSE',
 'HOLD_HTTP_401','HOLD_HTTP_403','HOLD_HTTP_404','HOLD_HTTP_429','HOLD_HTTP_OTHER',
 'HOLD_RECEIPT_HASH','HOLD_RUN_PROVENANCE','HOLD_RUN_CLOCK','HOLD_REPOSITORY_ID',
 'HOLD_SOURCE_SIGNER_CLOCK','HOLD_RUNTIME_COMMIT','HOLD_RUNTIME_TREE','HOLD_RUNTIME_BLOB',
 'HOLD_ATTESTATION_COUNT_OR_REPO','HOLD_BUNDLE_SCHEMA','HOLD_BUNDLE_URL',
 'HOLD_BUNDLE_SNAPPY_HEADER','HOLD_BUNDLE_SNAPPY_SIZE','HOLD_BUNDLE_SNAPPY_TRUNCATED',
 'HOLD_BUNDLE_SNAPPY_OVERRUN','HOLD_BUNDLE_SNAPPY_OFFSET','HOLD_BUNDLE_SNAPPY_TRAILING',
 'HOLD_GH_ARCHIVE_HASH','HOLD_GH_ARCHIVE_MEMBER','HOLD_GH_BINARY_SIZE',
 'HOLD_SIGNATURE_CRYPTOGRAPHY','HOLD_GH_AUTH_REQUIRED','HOLD_GH_CLI_ARGS','HOLD_GH_TRUST_ROOT',
 'HOLD_GH_BUNDLE_INPUT','HOLD_VERIFIED_COUNT','HOLD_VERIFIED_CERTIFICATE','HOLD_VERIFIED_SUBJECT',
 'HOLD_VERIFIED_TRANSPARENCY_TIME'))

def http_category(code):
    return 'HOLD_HTTP_'+(str(code) if code in (401,403,404,429) else 'OTHER')

def stage(name,fn,*args,**kwargs):
    if name not in STAGES:raise DiagnosticHold('HOLD_PUBLIC_UNKNOWN_STAGE')
    try:return fn(*args,**kwargs)
    except DiagnosticHold:raise
    except Hold as ex:
        reason=str(ex);category=reason[5:] if reason in DETAILS else 'CHECK_HOLD'
    except HTTPError as ex:category=http_category(ex.code)[5:]
    except URLError:category='TRANSPORT'
    except (subprocess.TimeoutExpired,TimeoutError):category='TIMEOUT'
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,UnicodeError):category='SCHEMA'
    except OSError:category='IO'
    except Exception:category='UNAVAILABLE'
    raise DiagnosticHold('HOLD_'+name+'_'+category) from None

def require(ok,why):
    if not ok:raise Hold(why)
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return (json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)+'\n').encode('ascii')
def utc(x):return datetime.fromisoformat(x.replace('Z','+00:00')).astimezone(timezone.utc)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def read(url,limit,*,redirect_host=None,opener=None):
    op=opener or build_opener(NoRedirect())
    req=Request(url,headers={'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2026-03-10','User-Agent':'ALFA-public-receipt-verification'})
    try:r=op.open(req,timeout=18)
    except HTTPError as ex:
        if ex.code not in (301,302,307,308) or redirect_host is None:raise Hold(http_category(ex.code)) from None
        dest=ex.headers.get('Location','');u=urlsplit(dest);ex.close()
        require(u.scheme=='https' and u.hostname==redirect_host and u.netloc==u.hostname and not u.fragment,'HOLD_PUBLIC_REDIRECT')
        # The first GET carries no Authorization; never transmit credentials.
        r=op.open(Request(dest,headers={'User-Agent':'ALFA-public-receipt-verification'}),timeout=18)
    with r:
        raw=r.read(limit+1)
        require(r.status==200 and 0<len(raw)<=limit and not r.headers.get('Link'),'HOLD_PUBLIC_RESPONSE')
        return raw

def api(suffix):return json.loads(read(ROOT+suffix,2*1024*1024))

def verify_run(row,run,build,workflow):
    require(row.get('id')==run and row.get('run_attempt')==1 and row.get('head_sha')==build and
            row.get('head_branch')=='main' and row.get('event')=='workflow_dispatch' and
            row.get('path')==workflow and row.get('status')=='completed' and row.get('conclusion')=='success' and
            row.get('repository',{}).get('id')==REPO_ID and row.get('head_repository',{}).get('id')==REPO_ID and
            row.get('actor',{}).get('id')==OWNER_ID and row.get('triggering_actor',{}).get('id')==OWNER_ID,
            'HOLD_RUN_PROVENANCE')
    created,updated=utc(row['created_at']),utc(row['updated_at'])
    require(created<=updated,'HOLD_RUN_CLOCK');return created,updated

def verify_origin(get=api):
    repo=stage('ORIGIN_REPO',get,'');require(repo.get('id')==REPO_ID and repo.get('private') is False and
                          repo.get('full_name')==REPO and repo.get('owner',{}).get('id')==OWNER_ID,'HOLD_REPOSITORY_ID')
    a,b=verify_run(stage('ORIGIN_SOURCE_RUN',get,f'/actions/runs/{SOURCE_RUN}'),SOURCE_RUN,SOURCE_BUILD,SOURCE_WORKFLOW)
    c,d=verify_run(stage('ORIGIN_SIGNER_RUN',get,f'/actions/runs/{SIGNER_RUN}'),SIGNER_RUN,SIGNER_BUILD,SIGNER_WORKFLOW)
    t=datetime.fromtimestamp(RECEIPT['updated_ts']/1000,timezone.utc)
    require(a<=t<=b<=c<=d,'HOLD_SOURCE_SIGNER_CLOCK')
    commit=stage('ORIGIN_COMMIT',get,'/git/commits/'+RECEIPT['runtime_sha'])
    require(commit.get('sha')==RECEIPT['runtime_sha'] and commit.get('tree',{}).get('sha')==RECEIPT['runtime_tree']
            and [x.get('sha') for x in commit.get('parents',[])]==[RECEIPT['runtime_parent']],'HOLD_RUNTIME_COMMIT')
    tree=stage('ORIGIN_TREE',get,'/git/trees/'+RECEIPT['runtime_tree']+'?recursive=1')
    require(tree.get('sha')==RECEIPT['runtime_tree'] and tree.get('truncated') is False,'HOLD_RUNTIME_TREE')
    paths={'state/multi_scanner_state.json':RECEIPT['state_blob'],'state/multi_scanner_memory.json':RECEIPT['memory_blob']}
    for path,h in paths.items():
        rows=[x for x in tree['tree'] if x.get('path')==path]
        require(len(rows)==1 and rows[0].get('type')=='blob' and rows[0].get('sha')==h,'HOLD_RUNTIME_BLOB')
    return c,d

MAX_BUNDLE_BYTES=2*1024*1024

def decode_raw_snappy(raw):
    """Decode the documented Snappy raw/block format (not framed streams).
    GitHub REST bundle_url returns Snappy blocks, as the pinned gh v2.108.0
    client getBundle decodes before protojson.Unmarshal. Bound both input and
    claimed output before allocating. No external compressor/dependency.
    Format: https://github.com/google/snappy/blob/main/format_description.txt
    """
    require(type(raw) is bytes and 0<len(raw)<=MAX_BUNDLE_BYTES,'HOLD_BUNDLE_SNAPPY_SIZE')
    pos=0;expected=0
    # Raw block starts with uint32 varint uncompressed length, max five bytes.
    for i in range(5):
        require(pos<len(raw),'HOLD_BUNDLE_SNAPPY_HEADER')
        byte=raw[pos];pos+=1
        require(i<4 or byte<=15,'HOLD_BUNDLE_SNAPPY_HEADER')
        expected|=(byte&127)<<(7*i)
        if byte<128:break
    else:raise Hold('HOLD_BUNDLE_SNAPPY_HEADER')
    require(0<expected<=MAX_BUNDLE_BYTES,'HOLD_BUNDLE_SNAPPY_SIZE')
    out=bytearray()
    while len(out)<expected:
        require(pos<len(raw),'HOLD_BUNDLE_SNAPPY_TRUNCATED')
        tag=raw[pos];pos+=1;kind=tag&3;hi=tag>>2
        if kind==0:
            if hi<60:length=hi+1
            else:
                count=hi-59
                require(pos+count<=len(raw),'HOLD_BUNDLE_SNAPPY_TRUNCATED')
                length=int.from_bytes(raw[pos:pos+count],'little')+1;pos+=count
            require(length<=expected-len(out),'HOLD_BUNDLE_SNAPPY_OVERRUN')
            require(pos+length<=len(raw),'HOLD_BUNDLE_SNAPPY_TRUNCATED')
            out.extend(raw[pos:pos+length]);pos+=length
        else:
            if kind==1:
                require(pos<len(raw),'HOLD_BUNDLE_SNAPPY_TRUNCATED')
                length=4+((tag>>2)&7)
                offset=((tag&0xe0)<<3)|raw[pos];pos+=1
            else:
                count=2 if kind==2 else 4
                require(pos+count<=len(raw),'HOLD_BUNDLE_SNAPPY_TRUNCATED')
                length=hi+1;offset=int.from_bytes(raw[pos:pos+count],'little');pos+=count
            require(0<offset<=len(out),'HOLD_BUNDLE_SNAPPY_OFFSET')
            require(length<=expected-len(out),'HOLD_BUNDLE_SNAPPY_OVERRUN')
            # Backreferences may overlap. Copy a pattern of min(offset,len)
            # bytes (len<=64), avoiding quadratic copies or extra allocation.
            start=len(out)-offset
            pattern=out[start:start+min(offset,length)]
            out.extend((pattern*((length+len(pattern)-1)//len(pattern)))[:length])
    require(pos==len(raw),'HOLD_BUNDLE_SNAPPY_TRAILING')
    return bytes(out)

def bundle_from_list(data,loader=read):
    rows=data.get('attestations')
    require(type(rows) is list and len(rows)==1 and rows[0].get('repository_id')==REPO_ID,'HOLD_ATTESTATION_COUNT_OR_REPO')
    a=rows[0];bundle=a.get('bundle')
    if bundle is not None:
        require(type(bundle) is dict,'HOLD_BUNDLE_SCHEMA');return bundle
    url=a.get('bundle_url','');u=urlsplit(url)
    require(u.scheme=='https' and u.hostname and u.hostname.endswith('.blob.core.windows.net') and
            u.netloc==u.hostname and not u.fragment and '/attestations/'+str(REPO_ID)+'/' in u.path,'HOLD_BUNDLE_URL')
    # Signed public-storage URL is never printed or passed credentials.
    b=json.loads(decode_raw_snappy(loader(url,MAX_BUNDLE_BYTES)))
    require(type(b) is dict,'HOLD_BUNDLE_SCHEMA');return b

def install_gh(work,loader=read):
    raw=stage('GH_ARCHIVE_FETCH',loader,GH_URL,40*1024*1024,redirect_host='release-assets.githubusercontent.com')
    require(sha(raw)==GH_ARCHIVE,'HOLD_GH_ARCHIVE_HASH')
    name=f'gh_{GH_VERSION}_linux_amd64/bin/gh'
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as f:
        files=[x for x in f.getmembers() if x.name==name]
        require(len(files)==1 and files[0].isfile() and 0<files[0].size<=100*1024*1024,'HOLD_GH_ARCHIVE_MEMBER')
        b=f.extractfile(files[0]).read(files[0].size+1)
        require(len(b)==files[0].size,'HOLD_GH_BINARY_SIZE')
    target=work/'gh';target.write_bytes(b);target.chmod(0o700);return target

def safe_env(work):
    # Explicit environment; no inherited credential variables or credential store.
    return {'HOME':str(work),'XDG_CACHE_HOME':str(work/'cache'),'GH_CONFIG_DIR':str(work/'ghconfig'),
            'PATH':'/usr/bin:/bin','GH_PROMPT_DISABLED':'1','GH_NO_UPDATE_NOTIFIER':'1','NO_COLOR':'1','LANG':'C.UTF-8'}

def run_gh(work,binary,receipt,bundle):
    require(sha(receipt)==RECEIPT_DIGEST,'HOLD_RECEIPT_HASH')
    r=work/'receipt.json';r.write_bytes(receipt);p=work/'bundle.json';p.write_bytes(canon(bundle))
    cmd=[str(binary),'attestation','verify',str(r),'--bundle',str(p),'--repo',REPO,
         '--signer-workflow',REPO+'/'+SIGNER_WORKFLOW,'--signer-digest',SIGNER_BUILD,
         '--source-digest',SIGNER_BUILD,'--source-ref','refs/heads/main',
         '--cert-oidc-issuer','https://token.actions.githubusercontent.com',
         '--deny-self-hosted-runners','--predicate-type','https://slsa.dev/provenance/v1','--format','json']
    # Signer digest refers to the detached job, not original source run.
    result=subprocess.run(cmd,capture_output=True,timeout=60,env=safe_env(work),cwd=work)
    if result.returncode!=0:
        # Classify only a few fixed diagnostic categories. Do not emit stderr
        # or claim a cryptographically bad signature from an invocation error.
        err=result.stderr[:65536].decode('utf-8',errors='ignore').lower()
        if 'gh auth login' in err or 'gh_token' in err or 'authentication required' in err:
            raise Hold('HOLD_GH_AUTH_REQUIRED')
        if 'unknown flag' in err or 'mutually exclusive' in err:
            raise Hold('HOLD_GH_CLI_ARGS')
        if ('trusted root' in err or 'tuf' in err or 'trust root' in err) and ('fail' in err or 'error' in err):
            raise Hold('HOLD_GH_TRUST_ROOT')
        if 'bundle' in err and ('parse' in err or 'load' in err or 'invalid' in err):
            raise Hold('HOLD_GH_BUNDLE_INPUT')
        raise Hold('HOLD_SIGNATURE_CRYPTOGRAPHY')
    require(0<len(result.stdout)<=8*1024*1024,'HOLD_SIGNATURE_CRYPTOGRAPHY')
    return stage('RESULT',json.loads,result.stdout)

def check_verified(result,begin,end):
    require(type(result) is list and len(result)==1,'HOLD_VERIFIED_COUNT')
    v=result[0]['verificationResult'];cert=v['signature']['certificate'];st=v['statement']
    expected={'issuer':'https://token.actions.githubusercontent.com','buildSignerURI':SIGNER_URI,'buildSignerDigest':SIGNER_BUILD,
              'runnerEnvironment':'github-hosted','sourceRepositoryURI':SOURCE_URI,'sourceRepositoryDigest':SIGNER_BUILD,
              'sourceRepositoryRef':'refs/heads/main','sourceRepositoryIdentifier':str(REPO_ID),
              'sourceRepositoryOwnerURI':'https://github.com/yule4kamamchur-ai','sourceRepositoryOwnerIdentifier':str(OWNER_ID),
              'buildConfigURI':SIGNER_URI,'buildConfigDigest':SIGNER_BUILD,'buildTrigger':'workflow_dispatch',
              'runInvocationURI':RUN_URI,'subjectAlternativeName':SIGNER_URI}
    # Official pinned sigstore-go v1.4.2 certificate Summary uses a string SAN.
    # Only hardcoded field names and fixed failure categories may leave this check.
    if type(cert) is not dict:raise DiagnosticHold('HOLD_RESULT_VERIFIED_CERTIFICATE_SCHEMA')
    for key,want in expected.items():
        category='HOLD_RESULT_VERIFIED_CERTIFICATE_'+key.upper()
        if key not in cert:raise DiagnosticHold(category+'_MISSING')
        if type(cert[key]) is not str or cert[key]!=want:raise DiagnosticHold(category+'_MISMATCH')
    require(st.get('_type')=='https://in-toto.io/Statement/v1' and st.get('predicateType')=='https://slsa.dev/provenance/v1'
            and st.get('subject')==[{'name':SUBJECT,'digest':{'sha256':RECEIPT_DIGEST}}],'HOLD_VERIFIED_SUBJECT')
    times=v.get('verifiedTimestamps')
    require(type(times) is list and bool(times) and any(x.get('type')=='Tlog' and begin<=utc(x['timestamp'])<=end for x in times),
            'HOLD_VERIFIED_TRANSPARENCY_TIME')
    return True

def main():
    try:
        receipt=stage('RECEIPT',canon,RECEIPT);stage('RECEIPT',require,sha(receipt)==RECEIPT_DIGEST,'HOLD_RECEIPT_HASH')
        begin,end=stage('ORIGIN',verify_origin)
        data=stage('ATTESTATION_API',api,'/attestations/sha256:'+RECEIPT_DIGEST+'?per_page=2')
        bundle=stage('BUNDLE',bundle_from_list,data)
        with tempfile.TemporaryDirectory(prefix='alfa-public-attest-') as tmp:
            work=Path(tmp);binary=stage('GH_ARCHIVE_EXTRACT',install_gh,work)
            verified=stage('GH_VERIFY',run_gh,work,binary,receipt,bundle)
            stage('RESULT',check_verified,verified,begin,end)
        print('PUBLIC_DETACHED_SIGNATURE_VERIFIED');return 0
    except DiagnosticHold as exc:
        print(str(exc));return 3
    except Exception:
        print('HOLD_PUBLIC_UNKNOWN_STAGE');return 3
if __name__=='__main__':raise SystemExit(main())
