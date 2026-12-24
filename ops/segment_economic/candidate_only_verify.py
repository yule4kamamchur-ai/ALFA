"""Fresh read-only confirmation of one source-only candidate receipt.
No scanner, write capability, private data output or persisted OIDC bearer.
The independent protected opaque ACK pins the original reviewed writer's
verified OIDC stage. This rechecks immutable bytes/native completed source;
it does not claim to re-issue or re-verify an expired original OIDC token.
"""
import os,sys,json,re
from urllib.request import Request,build_opener
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import candidate_only_entrypoint as ce,candidate_only_host as h,candidate_only_pilot as p
import ordinary_source as src,entrypoint as ep,economic_source as e,economic_archive as a
from native_observer import validate_stage_v2

def req(x):e.ok(x,'HOLD_CANDIDATE_READONLY_CONFIRM')
def verify_lane(env):
    req(env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REF_PROTECTED')=='true' and
        env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and env.get('GITHUB_RUN_ATTEMPT')=='1' and
        env.get('GITHUB_ACTOR_ID')=='286479969' and bool(env.get('GITHUB_ACTOR')) and
        env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and
        env.get('GITHUB_REPOSITORY')==e.REPO and env.get('GITHUB_REPOSITORY_ID')=='1503999681' and
        env.get('GITHUB_REF')==e.MAIN and
        env.get('GITHUB_WORKFLOW_REF')==e.REPO+'/.github/workflows/alfa-private-economic.yml@'+e.MAIN and
        e.oid(env.get('CANDIDATE_VERIFY_REVIEWED_BUILD'),40) and env.get('CANDIDATE_VERIFY_REVIEWED_BUILD')==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA') and
        env.get('CANDIDATE_VERIFY_ONLY')=='true' and not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','ACTIONS_ID_TOKEN_REQUEST_TOKEN','GH_TOKEN')))
def ref(base,name,token,fetch=src.once):
    q=fetch('https://api.github.com'+h.ref_path(base,name),headers={'Authorization':'Bearer '+token})
    req(type(q) is list and len(q)==1 and q[0].get('ref')==name and q[0].get('object',{}).get('type')=='commit' and e.oid(q[0]['object'].get('sha'),40))
    return q[0]['object']['sha']
def optional_ref(base,name,token,fetch=src.once):
    """Authenticated exact matching-ref lookup for explicitly optional refs.

    An actual empty provider list alone means absence. Never reinterpret a
    failed request, 404, malformed/prefix-matching or duplicate ref as absent.
    Required-present ref() above remains unchanged.
    """
    q=fetch('https://api.github.com'+h.ref_path(base,name),headers={'Authorization':'Bearer '+token})
    req(type(q) is list and len(q)<=1)
    if not q:return None
    x=q[0]
    req(type(x) is dict and x.get('ref')==name and type(x.get('object')) is dict and
        x['object'].get('type')=='commit' and e.oid(x['object'].get('sha'),40))
    return x['object']['sha']


def raw_state(source,env,commit,fetch=src.once,*,raw_get=None):
    # Exact immutable public Git tree binds state AND memory blob; no second
    # download of large memory. Original signed writer already checked memory
    # bytes and native lifetime; protected ACK binds that source receipt.
    def tree(oid):
        req(e.oid(oid,40))
        x=fetch('https://api.github.com'+h.PUB+'/git/trees/'+oid,headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
        req(type(x) is dict and x.get('sha')==oid and x.get('truncated') is False and type(x.get('tree')) is list)
        return x['tree']
    dirs=[v for v in tree(commit['tree']['sha']) if v.get('path')=='state']
    req(len(dirs)==1 and dirs[0].get('type')=='tree' and dirs[0].get('mode')=='040000')
    rows=tree(dirs[0]['sha'])
    for name,key in ((src.STATE,'git_blob'),(src.MEMORY,'memory_blob')):
        found=[r for r in rows if r.get('path')==name]
        req(len(found)==1 and found[0].get('type')=='blob' and found[0].get('mode')=='100644' and found[0].get('sha')==source[key])
    url='https://raw.githubusercontent.com/'+e.REPO+'/'+source['commit']+'/state/'+src.STATE
    if raw_get is None:
        with build_opener(src.NoRedirect()).open(Request(url,headers={'User-Agent':'ALFA-source-verification'}),timeout=7) as r:
            req(r.status==200);raw=r.read(e.LIMIT+1)
    else:raw=raw_get(url)
    req(type(raw) is bytes and 0<len(raw)<=e.LIMIT and a.git_blob(raw)==source['git_blob'] and e.digest(raw)==source['bytes_sha256'])
    return raw
def completed_source(pin,rec,env,*,get=ep.public_get,read_state=raw_state):
    source=rec['source'];d=rec['ordinary_native_stage'];ident=d['ident'];dec=d['decisions'];ts=d['ts']
    stage=e.encoded(d)
    req(rec['stage_sha256']==e.digest(stage) and e.legal_identity(ident) and ident['run']==pin.run and ident['build']==pin.build and
        source['repo_id']==1503999681 and source['ref']==e.SOURCE and source['run']==pin.run and source['run_attempt']==1 and
        source['build']==pin.build and e.oid(source['commit'],40) and e.oid(source['parent'],40) and
        source['run_completed_success'] is False and source['persisted_exact_commit'] is True and e.exact_pos(source['job']) and
        d['kind']==e.KIND and d['profile_sha256']==e.runtime_profile())
    prefix='/repos/'+e.REPO
    run=get(prefix+'/actions/runs/'+str(pin.run),env)
    job=get(prefix+'/actions/jobs/'+str(source['job']),env)
    commit=get(prefix+'/git/commits/'+source['commit'],env)
    req(run.get('actor',{}).get('id')==h.OWNER and run.get('triggering_actor',{}).get('id')==h.OWNER and
        commit.get('sha')==source['commit'] and [z['sha'] for z in commit['parents']]==[source['parent']])
    # Reuse exact reviewed completed public run/job/persist step verifier.
    prior=dict(source_confirmation='PROVISIONAL_UNTIL_FRESH_RUNNER_CONFIRMS_PUBLIC_SUCCESS',run=pin.run,
        source_job=source['job'],source_build=pin.build,source=source['commit'])
    e.confirm_predecessor(prior,run,job,commit,expected_prior_sha256=e.digest(e.encoded(prior)))
    raw=read_state(source,env,commit);pub=json.loads(raw);frame=d['frame']
    req(pub.get('main_status')=='OK' and pub.get('alfa_runtime',{}).get('mode')=='PAPER' and
        pub.get('alfa_runtime',{}).get('instance')=='87ce9395a35a493788c238a09162ebd1' and
        pub['health']['run_id']==str(pin.run) and pub['health']['run_attempt']=='1' and
        pub['updated_ts']==ts==dec['asof_ts'] and dec['ordinary_run']==pin.run and
        dec['primary_state_semantic_sha256']==d['public_state_sha256']==e.digest(e.raw(pub)) and
        dec['main_observer_sha256']==e.digest(e.raw(pub['main_summary']['decision_audit'])) and
        type(frame) is list and len(frame)==3 and frame[0]['updated_ts']==ts and
        type(frame[1]) is dict and set(frame[1])=={v['symbol'] for v in pub['instruments']} and len(frame[1])==7)
    validate_stage_v2(dec)
    # This is immutable readback under external ACK, not a newly issued OIDC proof.
    return e.VerifiedFrame(stage,e.digest(e.encoded(source)),False),source
def verify_receipt(env,*,source_build,reviewed_reader_build=None,retain_reader=False):
    # Only verified callers may select an original build distinct from their read-only build.
    run_text=env.get('ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID','');ack=env.get('ALFA_CANDIDATE_ONLY_ACK','')
    req(type(run_text) is str and re.fullmatch('[1-9][0-9]{0,15}',run_text) and e.oid(ack,64))
    # Original writer build is still exact current reviewed main; fail closed
    # if code has changed before this independent confirmation.
    ident=dict(repo_id=1503999681,repo=e.REPO,ref=e.MAIN,workflow=e.REPO+'/.github/workflows/alfa-paper.yml@'+e.MAIN,
         build=source_build,run=int(run_text),attempt=1)
    pin,approved,rid=ce.exact_pin(env['ALFA_CANDIDATE_ONLY_PINS'],ident)
    ce.permit_policy(env,pin,rid,completed=True)
    cfg=ep.sink.f.exact_config(env['ALFA_SEGMENT_EPOCH_PINS'])
    req(cfg['installation_id']==pin.installation_id and cfg['bot_id']==pin.actor_id and env.get('WITNESS_INSTALLATION_ID')==str(pin.installation_id))
    if retain_reader:
        req(reviewed_reader_build is not None)
        g,old,reopen=ce.old_reader(env,pin,reviewed_reader_build=reviewed_reader_build,retain_reopen=True)
    else:
        g,old=(ce.old_reader(env,pin) if reviewed_reader_build is None else ce.old_reader(env,pin,reviewed_reader_build=reviewed_reader_build))
    h.check_old(pin,old())
    pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
    req(ref(h.PUB,h.public_tag(pin),pubtok)==pin.build and ref(h.PRIVATE,h.OLD_REF,rd)==pin.old_head)
    head=ref(h.PRIVATE,pin.ref(),rd);parent,diff=g.commit_info(head)
    prefix=p.PREFIX+pin.commitment()+'/';ctrlpath=prefix+'control.json'
    req(parent==pin.old_head and type(diff) is list and len(diff)==2 and all(x.get('status')=='added' for x in diff))
    co,cb=g._read_checked_leaf(head,ctrlpath,False);ctrl=e.only_safely(cb)
    rpath=ctrl['record'];req(type(rpath) is str and re.fullmatch(re.escape(prefix)+r'receipt-[a-f0-9]{64}\.json\.gz',rpath) and {v['filename'] for v in diff}=={ctrlpath,rpath})
    ro,rb=g._read_checked_leaf(head,rpath,False)
    req(co==a.git_blob(cb) and ro==a.git_blob(rb) and ctrl['record_git_blob']==ro and ctrl['record_sha256']==e.digest(rb) and
        {v['filename']:v['sha'] for v in diff}=={ctrlpath:co,rpath:ro})
    rec=a.unzip(rb,a.MAX_RECEIPT);frame,source=completed_source(pin,rec,env)
    compare=ep.firstgap({'source':pin.old_source,'ordinal':0},source,env);req(compare is not None)
    proposal=p.plan(pin,frame,source,compare,approved_commitment=approved,verified_owner_id=h.OWNER)
    status,proof=p.classify_readback(pin,proposal,frame=frame,source=source,ancestry=compare,protected_commitment=approved,verified_owner_id=h.OWNER,
        reservation_attempted=True,old_ref=ref(h.PRIVATE,h.OLD_REF,rd),branch_head=ref(h.PRIVATE,pin.ref(),rd),
        tags={k:ref(h.PRIVATE,k,rd) for k in proposal.tags},commit_parent=parent,actual_files={ctrlpath:cb,rpath:rb},old_tree_unchanged=True)
    req(status=='SOURCE_ONLY_PRIVATE_READBACK_PASS' and proof==ack and ref(h.PUB,h.public_tag(pin),pubtok)==pin.build)
    h.check_old(pin,old())
    req(ref(h.PRIVATE,pin.ref(),rd)==head)
    if retain_reader:return proof,pin,source,proposal.manifest_sha256,g,reopen
    return proof,pin,source,proposal.manifest_sha256
def verify(env=os.environ):
    verify_lane(env)
    verify_receipt(env,source_build=env['CANDIDATE_VERIFY_REVIEWED_BUILD'])
    return 'PRIVATE_CANDIDATE_SOURCE_ONLY_CONFIRMED_READ_ONLY'
if __name__=='__main__':
    try:print(verify())
    except Exception:print('PRIVATE_CANDIDATE_SOURCE_ONLY_CONFIRM_HOLD_NO_RETRY',file=sys.stderr);raise SystemExit(2)
