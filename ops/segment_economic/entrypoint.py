"""Approved private normal sender entrypoint. No observer stage or secret data may enter public logs.
Usage: python3 -I -B ops/segment_economic/entrypoint.py scan|publish|verify
"""
import os,re,sys,time,hashlib,stat
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
for candidate in [HERE.parents[1]]:
    if (candidate/'alfa_runtime.py').is_file() and str(candidate) not in sys.path:sys.path.append(str(candidate))
import ordinary_source as src,economic_source as e,economic_archive as arc,github_economic_sink as sink,economic_d_bridge as db
def get_approved(env):
    b=env.get('ALFA_ECONOMIC_APPROVED_BUILD');seed=env.get('ALFA_ECONOMIC_GENESIS')
    e.ok(e.oid(b,40) and e.oid(seed,40) and b==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA') and
         env.get('ALFA_SHADOW_ECONOMIC_MODE') in ('PILOT_3','CONTINUOUS') and
         env.get('GITHUB_REF')==e.MAIN and env.get('GITHUB_REF_PROTECTED')=='true' and env.get('GITHUB_REPOSITORY')==e.REPO and
         env.get('GITHUB_REPOSITORY_ID')=='1503999681' and env.get('GITHUB_ACTOR_ID')=='286479969' and env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and env.get('GITHUB_RUN_ATTEMPT')=='1' and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch','HOLD_NO_APPROVED_DEPLOYMENT')
    return b,seed
def connect(env,mode):
    build,seed=get_approved(env)
    cfg=sink.f.exact_config(env['ALFA_SEGMENT_EPOCH_PINS']) # old first approval is read-only identity; its deadline never authorizes an economic launch
    inst=env['WITNESS_INSTALLATION_ID']
    e.ok(inst==str(cfg['installation_id']) and (mode=='readonly' or inst==env['WRITER_INSTALLATION_ID']),'HOLD_PRIVATE_SCOPE')
    rd=env['PRIVATE_WITNESS_TOKEN'];wr=rd if mode=='readonly' else env['PRIVATE_REF_TOKEN']
    return sink.Private(cfg,seed,wr,rd,int(inst),mode=mode).initialize()
def public_get(path,env):
    pre='/repos/'+e.REPO
    e.ok(bool(re.fullmatch(re.escape(pre)+r'/(?:actions/runs/[1-9][0-9]{0,17}|actions/jobs/[1-9][0-9]{0,17}|git/commits/[a-f0-9]{40}|compare/[a-f0-9]{40}\.\.\.[a-f0-9]{40}\?per_page=1&page=2)',path)),'HOLD_PUBLIC_PROVENANCE_ROUTE')
    return src.once('https://api.github.com'+path,headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
def confirm(prior,env):
    pre='/repos/'+e.REPO
    return e.confirm_predecessor(prior,public_get(pre+'/actions/runs/'+str(prior['run']),env),
           public_get(pre+'/actions/jobs/'+str(prior['source_job']),env),public_get(pre+'/git/commits/'+prior['source'],env),
           expected_prior_sha256=e.digest(e.encoded(prior)))
def firstgap(prior,source,env):
    if prior['source']==source['parent']:return None
    e.ok(prior['ordinal']==0 and e.oid(prior['source'],40) and e.oid(source['parent'],40),'HOLD_AFTER_MISSED_ECONOMIC_CYCLE')
    p=public_get('/repos/'+e.REPO+'/compare/'+prior['source']+'...'+source['parent']+'?per_page=1&page=2',env)
    e.ok(p.get('status')=='ahead' and p['base_commit']['sha']==p['merge_base_commit']['sha']==prior['source'] and
        p['behind_by']==0 and e.exact_pos(p['ahead_by']),'HOLD_FIRST_GAP_ANCESTRY')
    return dict(direct_compare_verified=True,base=prior['source'],merge_base=p['merge_base_commit']['sha'],head=source['parent'],behind=0,
                ahead=p['ahead_by'],receipt_sha256=e.h([prior['source'],source['parent'],p['merge_base_commit']['sha'],p['ahead_by'],p['behind_by']]))
def pin_oidc_wheel(env):
    # Approved pure-Python distribution, no dynamic install or external lookup with private credentials.
    import zipfile
    temp=Path(env['RUNNER_TEMP']).resolve(strict=True);wh=temp/'alfa-economic-pyjwt-2.15.0.whl'
    info=wh.lstat()
    e.ok(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and info.st_nlink==1 and info.st_size==33680 and
         hashlib.sha256(wh.read_bytes()).hexdigest()=='7a3742debf6b879e912dbb9819ceec1594be812452b78c5f2e2dfc56564954f8','HOLD_DEPENDENCY_PROVENANCE')
    sys.path.insert(0,str(wh))
    import jwt,cryptography
    e.ok(jwt.__version__=='2.15.0' and str(jwt.__file__).startswith(str(wh)+'/'),'HOLD_DEPENDENCY_PROVENANCE')
def publish(env=os.environ):
    if env.get("ALFA_SHADOW_ECONOMIC_MODE")=="CONTINUOUS":
        from epoch_entry import publish as successor
        return successor(env)
    get_approved(env);pin_oidc_wheel(env);v,source=src.read_verified_current() # issuer verified BEFORE minting any private tags or collating a receipt
    g=connect(env,'economic');cp,n,seal=sink.pf.consistent(g,g.s);ct=g.payloads[cp.head];prior=ct['prior']
    e.ok(prior['ordinal']+1==n,'HOLD_PRIVATE_ORDINAL')
    if env['ALFA_SHADOW_ECONOMIC_MODE']=='PILOT_3' and prior['ordinal']>=3:return 'PRIVATE_APPROVED_PILOT_CAP_NO_MUTATION'
    last=confirm(prior,env) if prior['ordinal'] else None;ancestry=firstgap(prior,source,env)
    full=e.advance_abc(prior,expected_prior_sha256=e.digest(e.encoded(prior)),verified_stage=v,source=source,initial_ancestry=ancestry,previous_confirmation=last)
    try:d_summary,d_checkpoint=db.adapt(g,ct,full,v,source,ancestry)
    except Exception:
        d_summary={'status':'D_HOLD_NOT_EVALUATED','ordinal':(ct.get('d_checkpoint') or {}).get('ordinal',0),'cash':None}
        d_checkpoint=ct.get('d_checkpoint') # never reset, abandon or invent D. Full native frame remains available for separately reviewed replay.
    rec=arc.make_receipt(prior,full,v,source,d_summary,e.only_safely(v.sealed_bytes).get('market_provenance'))
    additions,ct2=arc.append(ct['private_journal'],full,rec,d_checkpoint)
    oid=g.deliver(cp,additions,full,v)
    e.ok(g.payloads[oid]==ct2,'HOLD_EXACT_PRIVATE_READBACK')
    return 'PRIVATE_NORMAL_MODEL_SOURCE_PENDING_FRESH_PUBLIC_COMPLETION'
def verify(env=os.environ):
    if env.get("ALFA_SHADOW_ECONOMIC_MODE")=="CONTINUOUS":
        from epoch_entry import verify as successor
        return successor(env)
    g=connect(env,'readonly');cp,n,seal=sink.pf.consistent(g,g.s);ct=g.payloads[cp.head];p=ct['prior']
    e.ok(p['ordinal']>0 and p['ordinal']+1==n,'HOLD_NO_ECONOMIC_RECORD')
    # Independently reconfirm up to three immutable consecutive normal private commits. D coverage is private
    # and evaluated separately; a presence-only D/HOLD never counts as a financial Adaptive transition.
    curr=cp;child=None
    for _ in range(min(3,p['ordinal'])):
        k=g.payloads[curr.head]['prior'];confirm(k,env)
        if child is not None:
            e.ok(child['ordinal']==k['ordinal']+1 and child['run']!=k['run'] and child['asof_ts']>k['asof_ts'] and
                 child['lifetime']==[k['lifetime'][0],k['lifetime'][1]+1] and
                 public_get('/repos/'+e.REPO+'/git/commits/'+child['source'],env)['parents'][0]['sha']==k['source'],'HOLD_FRESH_CONFIRMATION_GAP')
        child=k
        if k['ordinal']>1:curr=g.immutable(curr.git_parent)
    # No fourth economic tick needed for verification of the third.
    e.ok(g.target(sink.NEW)==cp.head and g.tail().latest.marker==cp.record.marker(g.s),'HOLD_FRESH_READ_BACK_DRIFT')
    return 'PRIVATE_NORMAL_MODEL_SOURCE_CONFIRMED_READ_ONLY'
def cli():
    if len(sys.argv)!=2:raise SystemExit(2)
    if sys.argv[1]=='scan':return src.scan() # retain original primary exceptions; NEVER retry or swallow them.
    try:
        action={'publish':publish,'verify':verify}[sys.argv[1]];print(action())
    except Exception as err:
        # Only a locally raised, all-caps fixed reason. No remote bodies, IDs, URIs, repr or traceback.
        reason=str(err)
        if not isinstance(err,(e.Hold,sink.pf.Hold,src.trust.Invalid)) or not re.fullmatch(r'HOLD_[A-Z_]{1,64}',reason):reason='HOLD_UNCLASSIFIED'
        print('PRIVATE_ECONOMIC_HOLD_NO_AUTOMATIC_RETRY '+reason,file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':cli()

