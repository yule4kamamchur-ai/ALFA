"""Private GitHub read-only, zero external mutations. Bound endpoints, no redirects, no IDs in logs.
This module verifies operator-pinned old blobs & explicit source/run and prepares the in-memory
first *observation*, not a recovery of three active positions and not permission to send it.
The caller should use service-supplied bounded GETs, never use an arbitrary input URL.
"""
from base64 import b64decode
from urllib.request import build_opener,HTTPRedirectHandler,Request
from urllib.parse import quote
import time,re
from segmented_cutover import *
SBASE='/repos/yule4kamamchur-ai/ALFA'
DBASE='/repos/yule4kamamchur-ai/ALFA-SHADOW-LOG'
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a):return None
def read_only_client(token,repo,until):
    check(repo in (SBASE,DBASE) and ((type(token) is str and 0<len(token)<=4000) or (token is None and repo==SBASE)),'HOLD_TOKEN_SCOPE')
    op=build_opener(NoRedirect())
    def get(route):
        check(route.startswith(repo+'/') or route==repo or (repo==DBASE and route=='/installation/repositories?per_page=100'),'HOLD_DEST')
        check(len(route)<500 and re.fullmatch(r'[/a-zA-Z0-9._?=&-]+',route) and ('..' not in route or (repo==SBASE and re.fullmatch(re.escape(SBASE)+r'/compare/[a-f0-9]{40}\.\.\.[a-f0-9]{40}\?per_page=1&page=2',route))) and time.monotonic()<until,'HOLD_PATH')
        request=Request('https://api.github.com'+route,method='GET',headers={'User-Agent':'ALFA-private-readback',
          **({'Authorization':'Bearer '+token} if token is not None else {}),'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
        with op.open(request,timeout=min(8,max(.1,until-time.monotonic()))) as resp:
            check(resp.status==200,'HOLD_PROVIDER_GET');raw=resp.read(1500001)
        check(len(raw)<=1500000 and time.monotonic()<until,'HOLD_PROVIDER_BOUNDS')
        return json.loads(raw)
    return get
def ensure_meta(get,base,id_,private):
    o=get(base);check(o.get('id')==id_ and o.get('full_name')==base[7:] and o.get('private') is private and
                      o.get('visibility')==('private' if private else 'public') and o.get('archived') is False,'HOLD_REPO_OR_VISIBILITY')
def exact_file(get,base,commit,path,pinned=None):
    check(hx(commit,40) and path in ('target10/checkpoint.json','state/multi_scanner_state.json'),'HOLD_SOURCE_GIT')
    g=get(base+'/git/commits/'+commit)
    check(g.get('sha')==commit and type(g.get('tree')) is dict and hx(g['tree'].get('sha'),40) and
          type(g.get('parents')) is list and len(g['parents'])==1 and hx(g['parents'][0].get('sha'),40),'HOLD_COMMIT_OR_PARENT')
    tree=g['tree']['sha']
    for i,name in enumerate(path.split('/')):
        t=get(base+'/git/trees/'+tree)
        check(t.get('sha')==tree and t.get('truncated') is False and type(t.get('tree')) is list,'HOLD_GIT_TREE')
        matches=[v for v in t['tree'] if type(v) is dict and v.get('path')==name]
        check(len(matches)==1,'HOLD_PATH_PROOF');row=matches[0]
        is_last=i==len(path.split('/'))-1
        check(row.get('type')==('blob' if is_last else 'tree') and row.get('mode')==('100644' if is_last else '040000') and hx(row.get('sha'),40),'HOLD_TREE_KIND')
        tree=row['sha']
    check(pinned is None or tree==pinned,'HOLD_PRIVATE_BLOB_PIN')
    j=get(base+'/git/blobs/'+tree)
    check(j.get('sha')==tree and j.get('encoding')=='base64' and type(j.get('size')) is int and
          0<j['size']<=1000000 and type(j.get('content')) is str,'HOLD_BLOB_API')
    content=b64decode(''.join(j['content'].splitlines()),validate=True)
    check(len(content)==j['size'] and git_oid(content)==tree,'HOLD_GIT_BLOB_HASH')
    return content,tree,g['parents'][0]['sha']
def verify(pins,public_source_commit,run_id,private,public):
    pins.validate();check(hx(public_source_commit,40) and ipos(run_id),'HOLD_CUTOVER_INPUT')
    ensure_meta(private,DBASE,OLD_REPO,True);ensure_meta(public,SBASE,SOURCE_REPO,False)
    installation=private('/installation/repositories?per_page=100')
    repos=installation.get('repositories')
    check(installation.get('total_count')==1 and type(repos) is list and len(repos)==1 and
          repos[0].get('id')==OLD_REPO and repos[0].get('full_name')==DBASE[7:] and repos[0].get('private') is True,'HOLD_INSTALLATION_SCOPE')
    def prior_ref():
        ref=private(DBASE+'/git/ref/heads/'+PILOT.split('/')[-1])
        check(ref.get('ref')==PILOT and ref.get('object',{}).get('type')=='commit' and ref['object'].get('sha')==pins.commit,'HOLD_PILOT_MOVED')
    prior_ref()
    raw,_,_=exact_file(private,DBASE,pins.commit,'target10/checkpoint.json',pins.git_blob)
    old,_=proof_pilot(raw,pins)
    state,blob,parent=exact_file(public,SBASE,public_source_commit,'state/multi_scanner_state.json')
    run=public(SBASE+'/actions/runs/'+str(run_id))
    check(run.get('id')==run_id and run.get('head_repository',{}).get('id')==SOURCE_REPO and run.get('head_repository',{}).get('private') is False,
          'HOLD_NOT_ORDINARY_SOURCE_RUN')
    # Verify membership of this immutable source in the actual canonical runtime branch.
    rref=public(SBASE+'/git/ref/heads/alfa-runtime')
    check(rref.get('ref')==SOURCE_REF and rref.get('object',{}).get('type')=='commit' and hx(rref['object'].get('sha'),40),'HOLD_RUNTIME_REF')
    tip=rref['object']['sha']
    if tip!=public_source_commit:
        anc=public(SBASE+'/compare/'+public_source_commit+'...'+tip+'?per_page=1&page=2')
        check(anc.get('status')=='ahead' and anc.get('merge_base_commit',{}).get('sha')==public_source_commit and
              anc.get('base_commit',{}).get('sha')==public_source_commit and anc.get('behind_by')==0 and ipos(anc.get('ahead_by')),'HOLD_RUNTIME_ANCESTRY')
    js=public(SBASE+'/actions/runs/'+str(run_id)+'/jobs?filter=latest&per_page=20')
    check(js.get('total_count')==1 and type(js.get('jobs')) is list and len(js['jobs'])==1,'HOLD_PRIMARY_JOB')
    job=js['jobs'][0]
    check(job.get('run_id')==run_id and job.get('run_attempt')==1 and job.get('name')=='paper' and job.get('status')=='completed' and
          job.get('conclusion')=='success' and job.get('head_sha')==run.get('head_sha') and type(job.get('steps')) is list,'HOLD_PRIMARY_JOB')
    step=[x for x in job['steps'] if x.get('name')=='Persist only after a successful, explicitly requested cycle']
    check(len(step)==1 and step[0].get('status')=='completed' and step[0].get('conclusion')=='success','HOLD_PRIMARY_PERSIST')
    frame=PublicFrame(public_source_commit,parent,blob,state,run_id,run['repository']['id'],run['event'],run['run_attempt'],
        run['path'],run['head_sha'],run['status'],run['conclusion'],run['head_branch'])
    # Need exact ancestry, but do not fetch large file lists; page 2 avoids GitHub's first-page-only files.
    compare=public(SBASE+'/compare/'+old['public_commit']+'...'+public_source_commit+'?per_page=1&page=2')
    check(compare.get('status')=='ahead' and compare.get('base_commit',{}).get('sha')==old['public_commit'],'HOLD_COMPARE')
    relation=Relation(old['public_commit'],public_source_commit,compare['merge_base_commit']['sha'],compare['behind_by'],compare['ahead_by'],SOURCE_REPO)
    out=plan(raw,pins,frame,relation,OLD_REPO,NEW,True)
    prior_ref()
    return out
