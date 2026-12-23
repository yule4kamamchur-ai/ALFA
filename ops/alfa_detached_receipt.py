"""Manual read-only hash receipt verification, no scanner/private credentials.

Only the original same-repo Actions:read token is used for exact artifact API
routes. Runtime objects are read anonymously by immutable SHA. Public output
is one SHA-256 digest; no source/market data, URL, token or exception detail.
"""
from __future__ import annotations
import hashlib,io,json,os,re,stat,subprocess,tempfile,zipfile
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from alfa_persist_receipt import REPO,REPO_ID,OWNER_ID,WORKFLOW,STATE,MEMORY,IDENT,git_blob,sha,require,Hold

DETACHED=".github/workflows/alfa-receipt-attest.yml"
NAME="alfa-paper-persist-receipt-v1"
API="https://api.github.com/repos/"+REPO
RECEIPT_KEYS={"version","repository_id","run_id","run_attempt","workflow","build_sha","runtime_sha","runtime_parent","runtime_tree","state_blob","memory_blob","updated_ts"}
class DiagnosticHold(Hold):pass
# Only these locally defined stage/reason names can reach the public log.
STAGES=frozenset(('INPUT','TOKEN','SOURCE_RUN','ARTIFACT_META','ARTIFACT_DOWNLOAD',
                  'RECEIPT_DECODE','ANCESTRY','GIT_INIT','GIT_FETCH','GIT_HEAD',
                  'NATIVE_BYTES','OUTPUT'))
REASONS=frozenset((
    'HOLD_ACTIONS_READ_TOKEN',
    'HOLD_API_CAP',
    'HOLD_API_SCOPE',
    'HOLD_ARTIFACT_COUNT',
    'HOLD_ARTIFACT_META',
    'HOLD_ARTIFACT_REDIRECT',
    'HOLD_DETACHED_INPUTS',
    'HOLD_DETACHED_LANE',
    'HOLD_DOWNLOAD_SCOPE',
    'HOLD_EXPECTED_REDIRECT',
    'HOLD_NATIVE_BLOB_BYTES',
    'HOLD_NATIVE_BLOB_IDS',
    'HOLD_NATIVE_COMMIT',
    'HOLD_NATIVE_HEAD',
    'HOLD_NATIVE_PARENT_TREE',
    'HOLD_NATIVE_TWIN',
    'HOLD_OUTPUT_DIGEST',
    'HOLD_OUTPUT_SCOPE',
    'HOLD_RECEIPT_PIN',
    'HOLD_RECEIPT_SCHEMA',
    'HOLD_RUNTIME_ANCESTRY',
    'HOLD_SOURCE_RUN',
    'HOLD_ZIP_DIGEST',
    'HOLD_ZIP_MEMBERS'))
def stage(name,fn,*args,**kw):
    if name not in STAGES:raise DiagnosticHold('HOLD_DETACHED_UNKNOWN_STAGE')
    try:return fn(*args,**kw)
    except DiagnosticHold:raise
    except Hold as exc:
        reason=str(exc);category=reason[5:] if reason in REASONS else 'CHECK_HOLD'
    except HTTPError as exc:category='HTTP_'+(str(exc.code) if exc.code in (401,403,404,429,500,502,503,504) else 'OTHER')
    except URLError:category='TRANSPORT'
    except (subprocess.TimeoutExpired,TimeoutError):category='TIMEOUT'
    except subprocess.CalledProcessError:category='GIT_EXIT'
    except zipfile.BadZipFile:category='ZIP_SCHEMA'
    except (KeyError,TypeError,ValueError,AttributeError,IndexError,UnicodeError):category='SCHEMA'
    except OSError:category='IO'
    except Exception:category='UNAVAILABLE'
    raise DiagnosticHold('HOLD_DETACHED_'+name+'_'+category) from None

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def inputs(env):
    expected={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":REPO,"GITHUB_REPOSITORY_ID":str(REPO_ID),"GITHUB_REF":"refs/heads/main",
              "GITHUB_REF_PROTECTED":"true","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_RUN_ATTEMPT":"1","GITHUB_ACTOR_ID":OWNER_ID,
              "GITHUB_WORKFLOW_REF":REPO+"/"+DETACHED+"@refs/heads/main","APPROVE_DETACHED":"true"}
    require(all(env.get(k)==v for k,v in expected.items()) and env.get("GITHUB_ACTOR") and env.get("GITHUB_ACTOR")==env.get("GITHUB_TRIGGERING_ACTOR"),
            "HOLD_DETACHED_LANE")
    signer=env.get("GITHUB_SHA");run=env.get("SOURCE_RUN","");build=env.get("SOURCE_BUILD");digest=env.get("RECEIPT_DIGEST","")
    require(sha(signer) and signer==env.get("GITHUB_WORKFLOW_SHA")==env.get("REVIEWED_SIGNER")
            and bool(re.fullmatch(r"[1-9][0-9]{0,15}",run)) and bool(re.fullmatch(r"[1-9][0-9]{0,15}",env.get("GITHUB_RUN_ID","")))
            and run!=env.get("GITHUB_RUN_ID") and sha(build) and bool(re.fullmatch(r"[a-f0-9]{64}",digest)),"HOLD_DETACHED_INPUTS")
    return int(run),build,digest

def get_json(opener,path,token=None,limit=1_000_000):
    # All token-authorized GETs are fixed full endpoint families, no URLs from payload.
    allowed=bool(re.fullmatch(r"/actions/runs/[1-9][0-9]{0,15}(?:/artifacts\?name=alfa-paper-persist-receipt-v1&per_page=2)?",path))
    public=path=="/compare/"+path.split("/compare/")[-1] and bool(re.fullmatch(r"/compare/[a-f0-9]{40}\.\.\.alfa-runtime\?per_page=1",path))
    require((allowed and token) or (public and token is None),"HOLD_API_SCOPE")
    headers={"Accept":"application/vnd.github+json","User-Agent":"ALFA-detached-hash-proof","X-GitHub-Api-Version":"2022-11-28"}
    if token:headers["Authorization"]="Bearer "+token
    with opener.open(Request(API+path,headers=headers),timeout=10) as resp:
        raw=resp.read(limit+1);require(len(raw)<=limit,"HOLD_API_CAP")
        return json.loads(raw)

def source_run(r,run,build):
    require(r.get("id")==run and r.get("repository",{}).get("id")==REPO_ID and r.get("head_repository",{}).get("id")==REPO_ID
            and r.get("head_branch")=="main" and r.get("event")=="workflow_dispatch" and r.get("path")==WORKFLOW
            and r.get("run_attempt")==1 and r.get("status")=="completed" and r.get("conclusion")=="success" and r.get("head_sha")==build
            and str(r.get("actor",{}).get("id"))==OWNER_ID and str(r.get("triggering_actor",{}).get("id"))==OWNER_ID,"HOLD_SOURCE_RUN")

def artifact_meta(obj,run,build):
    require(obj.get("total_count")==1 and type(obj.get("artifacts")) is list and len(obj["artifacts"])==1,"HOLD_ARTIFACT_COUNT")
    a=obj["artifacts"][0];ar=a.get("workflow_run",{});size=a.get("size_in_bytes");aid=a.get("id");d=a.get("digest")
    require(a.get("name")==NAME and a.get("expired") is False and type(aid) is int and 0<aid<10**16
            and type(size) is int and 0<size<=65536 and type(d) is str and bool(re.fullmatch(r"sha256:[a-f0-9]{64}",d))
            and ar.get("id")==run and ar.get("repository_id")==REPO_ID and ar.get("head_repository_id")==REPO_ID
            and ar.get("head_branch")=="main" and ar.get("head_sha")==build,"HOLD_ARTIFACT_META")
    return aid,d,size

def download(opener,token,aid):
    require(type(aid) is int and 0<aid<10**16 and type(token) is str and bool(token),"HOLD_DOWNLOAD_SCOPE")
    headers={"Accept":"application/vnd.github+json","Authorization":"Bearer "+token,"User-Agent":"ALFA-detached-hash-proof"}
    try:
        opener.open(Request(API+f"/actions/artifacts/{aid}/zip",headers=headers),timeout=10).close()
        raise Hold("HOLD_EXPECTED_REDIRECT")
    except HTTPError as err:
        require(err.code==302,"HOLD_EXPECTED_REDIRECT");dest=err.headers.get("Location","");err.close()
    u=urlsplit(dest)
    require(u.scheme=="https" and u.hostname and u.hostname.endswith(".blob.core.windows.net") and u.netloc==u.hostname and not u.fragment,
            "HOLD_ARTIFACT_REDIRECT")
    # No credential forwarded to signed storage URL.
    with opener.open(Request(dest,headers={"Accept":"application/zip"}),timeout=10) as resp:return resp.read(65537)

def decode_receipt(raw,meta,run,build,digest):
    aid,zip_digest,size=meta
    require(type(raw) is bytes and len(raw)==size<=65536 and "sha256:"+hashlib.sha256(raw).hexdigest()==zip_digest,"HOLD_ZIP_DIGEST")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        rows=z.infolist();require(len(rows)==1 and rows[0].filename=="receipt.json" and not rows[0].is_dir() and 0<rows[0].file_size<=4096,"HOLD_ZIP_MEMBERS")
        data=z.read(rows[0])
    require(hashlib.sha256(data).hexdigest()==digest,"HOLD_RECEIPT_PIN")
    d=json.loads(data)
    require(type(d) is dict and set(d)==RECEIPT_KEYS and (json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode("ascii")==data
            and d["version"]=="ALFA_PERSIST_RECEIPT_V1" and type(d["repository_id"]) is int and d["repository_id"]==REPO_ID
            and type(d["run_id"]) is int and d["run_id"]==run and type(d["run_attempt"]) is int and d["run_attempt"]==1
            and d["workflow"]==WORKFLOW and d["build_sha"]==build and all(sha(d[k]) for k in ("runtime_sha","runtime_parent","runtime_tree","state_blob","memory_blob"))
            and d["runtime_sha"]!=d["runtime_parent"] and type(d["updated_ts"]) is int and d["updated_ts"]>0,"HOLD_RECEIPT_SCHEMA")
    return d

def git_read(repo,*args):
    env={k:v for k,v in os.environ.items() if k not in ("GH_TOKEN","GITHUB_TOKEN","ALFA_SOURCE_READ_TOKEN","ACTIONS_ID_TOKEN_REQUEST_URL","ACTIONS_ID_TOKEN_REQUEST_TOKEN","GIT_DIR","GIT_WORK_TREE","GIT_CONFIG_COUNT","GIT_CONFIG_PARAMETERS","GIT_ALTERNATE_OBJECT_DIRECTORIES","GIT_OBJECT_DIRECTORY","GIT_REPLACE_REF_BASE")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null",GIT_TERMINAL_PROMPT="0",GIT_NO_REPLACE_OBJECTS="1",GIT_ASKPASS="/bin/false")
    return subprocess.run(["git","-C",str(repo),*args],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=45,check=True).stdout

def native_bytes(d,git,repo):
    head=d["runtime_sha"]
    require(git(repo,"rev-parse","--verify","HEAD").decode().strip()==head,"HOLD_NATIVE_HEAD")
    raw=git(repo,"cat-file","commit",head)
    require(hashlib.sha1(b"commit "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==head,"HOLD_NATIVE_COMMIT")
    header=raw.split(b"\n\n",1)[0].splitlines()
    parents=[l[7:].decode("ascii") for l in header if l.startswith(b"parent ")]
    trees=[l[5:].decode("ascii") for l in header if l.startswith(b"tree ")]
    require(parents==[d["runtime_parent"]] and trees==[d["runtime_tree"]],"HOLD_NATIVE_PARENT_TREE")
    sb=git(repo,"rev-parse",head+":"+STATE).decode().strip();mb=git(repo,"rev-parse",head+":"+MEMORY).decode().strip()
    require(sb==d["state_blob"] and mb==d["memory_blob"],"HOLD_NATIVE_BLOB_IDS")
    sraw=git(repo,"cat-file","blob",sb);mraw=git(repo,"cat-file","blob",mb)
    require(0<len(sraw)<=16*1024*1024 and 0<len(mraw)<=112*1024*1024 and git_blob(sraw)==sb and git_blob(mraw)==mb,"HOLD_NATIVE_BLOB_BYTES")
    s=json.loads(sraw);m=json.loads(mraw);h=s.get("health",{})
    require(s.get("alfa_runtime")==IDENT and s.get("updated_ts")==d["updated_ts"]==m.get("last_run_ts")
            and h.get("source")=="GITHUB_ACTIONS" and str(h.get("run_id"))==str(d["run_id"])
            and str(h.get("run_attempt"))=="1" and h.get("status")=="OK","HOLD_NATIVE_TWIN")

def verify_native(d,opener):
    c=stage("ANCESTRY",get_json,opener,"/compare/"+d["runtime_sha"]+"...alfa-runtime?per_page=1")
    stage("ANCESTRY",require,c.get("status") in ("ahead","identical") and c.get("merge_base_commit",{}).get("sha")==d["runtime_sha"],"HOLD_RUNTIME_ANCESTRY")
    with tempfile.TemporaryDirectory(prefix="alfa-receipt-read-") as p:
        stage("GIT_INIT",git_read,p,"init","--quiet")
        stage("GIT_INIT",git_read,p,"remote","add","origin","https://github.com/"+REPO+".git")
        stage("GIT_FETCH",git_read,p,"fetch","--depth=1","--no-tags","origin",d["runtime_sha"])
        # Keep runtime data in objects, never materialize a checkout.
        stage("GIT_HEAD",git_read,p,"update-ref","HEAD",d["runtime_sha"])
        stage("NATIVE_BYTES",native_bytes,d,git_read,p)

def verify(env,opener=None):
    run,build,digest=stage("INPUT",inputs,env);token=env.get("ALFA_SOURCE_READ_TOKEN","")
    stage("TOKEN",require,type(token) is str and 12<=len(token)<=4096,"HOLD_ACTIONS_READ_TOKEN")
    opener=opener or build_opener(NoRedirect())
    stage("SOURCE_RUN",source_run,stage("SOURCE_RUN",get_json,opener,f"/actions/runs/{run}",token),run,build)
    meta=stage("ARTIFACT_META",artifact_meta,stage("ARTIFACT_META",get_json,opener,f"/actions/runs/{run}/artifacts?name={NAME}&per_page=2",token),run,build)
    d=stage("RECEIPT_DECODE",decode_receipt,stage("ARTIFACT_DOWNLOAD",download,opener,token,meta[0]),meta,run,build,digest)
    stage("NATIVE_BYTES",verify_native,d,opener)
    return "sha256:"+digest

def emit(env,digest):
    require(bool(re.fullmatch(r"sha256:[a-f0-9]{64}",digest)),"HOLD_OUTPUT_DIGEST")
    temp=Path(env["RUNNER_TEMP"]);out=Path(env["GITHUB_OUTPUT"])
    require(temp.is_absolute() and temp.resolve()==temp and out.is_absolute() and out.resolve()==out
            and out.parent==temp/"_runner_file_commands" and re.fullmatch(r"set_output_[a-f0-9-]+",out.name),"HOLD_OUTPUT_SCOPE")
    fd=os.open(out,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode),"HOLD_OUTPUT_SCOPE")
        raw=("receipt_digest="+digest+"\n").encode("ascii")
        require(os.write(fd,raw)==len(raw),"HOLD_OUTPUT_SCOPE")
    finally:os.close(fd)
def main():
    try:stage("OUTPUT",emit,os.environ,verify(os.environ))
    except DiagnosticHold as exc:print(str(exc));return 3
    except Exception:print("HOLD_DETACHED_UNKNOWN_STAGE");return 3
    print("DETACHED_RECEIPT_VERIFIED");return 0
if __name__=="__main__":raise SystemExit(main())
