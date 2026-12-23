"""Same-repo bounded read-only evidence export; no private data or signature creation.
Exports only exact public receipt bytes, verified public provenance fields and
canonical Sigstore bundle bytes passed to the pinned V5 verifier.
"""
from __future__ import annotations
import base64,hashlib,json,os,re,tempfile
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.request import Request,build_opener
import verify_next_public_receipts as v

BRANCH='refs/heads/research/target10-next-pair-evidence-20261223'
VERSION='ALFA_SIGNED_PUBLIC_PAIR_EVIDENCE_V1'
MAX_EVIDENCE=8*1024*1024
class EvidenceHold(v.DiagnosticHold):pass

def require(ok,reason):
    if not ok:raise EvidenceHold(reason)
def lane(env):
    expected={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':v.REPO,'GITHUB_REPOSITORY_ID':str(v.REPO_ID),
              'GITHUB_REF':BRANCH,'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
              'GITHUB_ACTOR_ID':str(v.OWNER_ID),'APPROVE_PAIR_EVIDENCE_EXPORT':'true',
              'GITHUB_WORKFLOW_REF':v.REPO+'/.github/workflows/alfa-ci.yml@'+BRANCH}
    require(all(env.get(k)==val for k,val in expected.items()) and env.get('GITHUB_ACTOR') and
            env['GITHUB_ACTOR']==env.get('GITHUB_TRIGGERING_ACTOR') and
            bool(re.fullmatch('[a-f0-9]{40}',env.get('GITHUB_SHA',''))) and
            env['GITHUB_SHA']==env.get('GITHUB_WORKFLOW_SHA')==env.get('REVIEWED_EVIDENCE_BUILD') and
            bool(re.fullmatch('[1-9][0-9]{0,15}',env.get('GITHUB_RUN_ID',''))),
            'HOLD_EVIDENCE_LANE')

def allowed_paths():
    out={''}
    for p in v.APPROVED_PINS:
        r=p.receipt()
        out.update((f'/actions/runs/{p.source_run()}',f'/actions/runs/{p.signer_run}',
                    '/git/commits/'+r['runtime_sha'],'/git/trees/'+r['runtime_tree']+'?recursive=1',
                    '/attestations/sha256:'+p.receipt_digest+'?per_page=2'))
    return frozenset(out)
def api_read(path,token,opener):
    # Same repository's ephemeral actions token, never a private custody token.
    # Exact pre-pinned paths only; no redirects and never forwards auth to storage.
    require(path in allowed_paths() and type(token) is str and 12<=len(token)<=4096,'HOLD_EVIDENCE_API_SCOPE')
    req=Request(v.ROOT+path,headers={'Accept':'application/vnd.github+json',
                'X-GitHub-Api-Version':'2026-03-10','User-Agent':'ALFA-public-evidence-export',
                'Authorization':'Bearer '+token})
    try:
        with opener.open(req,timeout=18) as res:
            raw=res.read(2*1024*1024+1)
            require(res.status==200 and 0<len(raw)<=2*1024*1024 and not res.headers.get('Link'),'HOLD_EVIDENCE_API_RESPONSE')
    except HTTPError as exc:
        status=exc.code;headers=exc.headers or {}
        if status in (403,429) and headers.get('X-RateLimit-Remaining')=='0':
            raise EvidenceHold('HOLD_EVIDENCE_PRIMARY_RATE_LIMIT') from None
        if status in (403,429) and headers.get('Retry-After') is not None:
            raise EvidenceHold('HOLD_EVIDENCE_RETRY_LATER') from None
        if status in (301,302,303,307,308):raise EvidenceHold('HOLD_EVIDENCE_API_REDIRECT') from None
        raise EvidenceHold('HOLD_EVIDENCE_HTTP_'+(str(status) if status in (401,403,404,429) else 'OTHER')) from None
    except URLError:raise EvidenceHold('HOLD_EVIDENCE_TRANSPORT') from None
    return json.loads(raw)

RUN_FIELDS=('id','run_attempt','head_sha','head_branch','event','path','status','conclusion','created_at','updated_at')
ID_FIELDS=('repository','head_repository','actor','triggering_actor')
STATE_PATHS={'state/multi_scanner_state.json','state/multi_scanner_memory.json'}
def minimal(path,obj):
    # Never copy arbitrary API response bodies or retain signed storage URLs.
    if path=='':return {'id':obj['id'],'private':obj['private'],'full_name':obj['full_name'],'owner':{'id':obj['owner']['id']}}
    if path.startswith('/actions/runs/'):
        return {**{k:obj[k] for k in RUN_FIELDS},**{k:{'id':obj[k]['id']} for k in ID_FIELDS}}
    if path.startswith('/git/commits/'):
        return {'sha':obj['sha'],'tree':{'sha':obj['tree']['sha']},'parents':[{'sha':x['sha']} for x in obj['parents']]}
    if path.startswith('/git/trees/'):
        return {'sha':obj['sha'],'truncated':obj['truncated'],'tree':[{k:x[k] for k in ('path','type','sha')} for x in obj['tree'] if x['path'] in STATE_PATHS]}
    raise EvidenceHold('HOLD_EVIDENCE_METADATA_SCOPE')

def collect(pin,token,opener):
    v.require_pin(pin)
    metadata={}
    def get(path):
        obj=api_read(path,token,opener)
        metadata[path]=minimal(path,obj)
        return obj
    begin,end=v.verify_origin(pin,get)
    # Confirm reduced metadata preserves exactly the existing verifier's checks.
    require(v.verify_origin(pin,lambda path:metadata[path])==(begin,end),'HOLD_EVIDENCE_METADATA_REDUCTION')
    attest=api_read('/attestations/sha256:'+pin.receipt_digest+'?per_page=2',token,opener)
    # v.bundle_from_list validates repository ID, URL scope and bounded Snappy.
    # Its default loader is anonymous v.read: no auth ever sent to storage.
    bundle=v.bundle_from_list(attest)
    braw=v.canon(bundle)
    require(0<len(braw)<=2*1024*1024,'HOLD_EVIDENCE_BUNDLE_SIZE')
    with tempfile.TemporaryDirectory(prefix='alfa-evidence-public-') as tmp:
        work=Path(tmp);binary=v.install_gh(work)
        result=v.run_gh(work,binary,pin.raw_receipt,bundle,pin)
        v.check_verified(result,begin,end,pin)
    return {'receipt_b64':base64.b64encode(pin.raw_receipt).decode('ascii'),'receipt_sha256':pin.receipt_digest,
            'signer_run':pin.signer_run,'signer_build':pin.signer_build,'metadata':metadata,
            'bundle_b64':base64.b64encode(braw).decode('ascii'),'bundle_sha256':v.sha(braw)}

def export(env,opener=None):
    lane(env);v.require_pair(v.APPROVED_PINS)
    token=env.get('ALFA_EVIDENCE_READ_TOKEN','')
    require(type(token) is str and 12<=len(token)<=4096,'HOLD_EVIDENCE_TOKEN')
    opener=opener or build_opener(v.NoRedirect())
    records=[collect(pin,token,opener) for pin in v.APPROVED_PINS]
    raw=v.canon({'version':VERSION,'repository_id':v.REPO_ID,'proof_build':env['GITHUB_SHA'],'proof_run':int(env['GITHUB_RUN_ID']),
                 'records':records})
    require(0<len(raw)<=MAX_EVIDENCE,'HOLD_EVIDENCE_SIZE')
    temp=Path(env['RUNNER_TEMP']);require(temp.is_absolute() and temp.resolve()==temp and temp.is_dir(),'HOLD_EVIDENCE_PATH')
    out=temp/'alfa-signed-public-evidence';out.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(out/'signed-pair.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())

SAFE=frozenset(('HOLD_EVIDENCE_LANE','HOLD_EVIDENCE_API_SCOPE','HOLD_EVIDENCE_API_RESPONSE',
 'HOLD_EVIDENCE_PRIMARY_RATE_LIMIT','HOLD_EVIDENCE_RETRY_LATER','HOLD_EVIDENCE_API_REDIRECT',
 'HOLD_EVIDENCE_HTTP_401','HOLD_EVIDENCE_HTTP_403','HOLD_EVIDENCE_HTTP_404','HOLD_EVIDENCE_HTTP_429','HOLD_EVIDENCE_HTTP_OTHER',
 'HOLD_EVIDENCE_TRANSPORT','HOLD_EVIDENCE_METADATA_SCOPE','HOLD_EVIDENCE_METADATA_REDUCTION',
 'HOLD_EVIDENCE_BUNDLE_SIZE','HOLD_EVIDENCE_TOKEN','HOLD_EVIDENCE_SIZE','HOLD_EVIDENCE_PATH'))
def main():
    try:export(os.environ)
    except EvidenceHold as exc:print(str(exc) if str(exc) in SAFE else 'HOLD_PUBLIC_EVIDENCE_EXPORT');return 3
    except v.DiagnosticHold as exc:print(str(exc));return 3
    except Exception:print('HOLD_PUBLIC_EVIDENCE_EXPORT');return 3
    print('PUBLIC_SIGNED_PAIR_EVIDENCE_READY');return 0
if __name__=='__main__':raise SystemExit(main())
