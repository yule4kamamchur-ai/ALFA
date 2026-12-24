"""Explicit single owner-dispatched ordinary source-only candidate receipt.
No automatic schedule, no legacy/economic publisher, no credentials in scanner.
Requires independently protected one-shot pin and exact immutable old successor.
"""
import os,sys,json,re,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import ordinary_source as src,economic_source as e,economic_archive as a,epoch_entry as epoch
import entrypoint as ep,candidate_only_pilot as p,candidate_only_host as h
from native_observer import observe_one_v2

def lane(env,ident):
    return (e.legal_identity(ident) and env.get('ALFA_CANDIDATE_ONLY_CAPTURE')=='true' and
         env.get('ALFA_CANDIDATE_ONLY_APPROVED_BUILD')==ident['build']==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA') and
         env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REF_PROTECTED')=='true' and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and
         env.get('GITHUB_RUN_ATTEMPT')=='1' and env.get('GITHUB_ACTOR_ID')=='286479969' and bool(env.get('GITHUB_ACTOR')) and
         env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and env.get('ALFA_OWNER_SESSION_RESET_V2_APPROVED')!='true')
def scan():
    # Exactly the existing ordinary scanner invocation; no private token here.
    root,state_root,_=src.scope()
    try:ident=src.profile()
    except Exception:ident=None
    e.ok(ident is not None and lane(os.environ,ident) and not (root/'prior').exists() and not (root/'sha').exists(),
         'HOLD_CANDIDATE_SCAN_LANE')
    cap=e.capture_one(src.run_one,(state_root,),{},ident,observer=observe_one_v2)
    if cap.stage is None:print('PRIMARY_COMMITTED_PRIVATE_CANDIDATE_STAGE_UNAVAILABLE');return
    try:src.save_once(cap.stage)
    except Exception:print('PRIMARY_COMMITTED_PRIVATE_CANDIDATE_STAGE_UNAVAILABLE');return
    print('PRIMARY_COMMITTED_PRIVATE_CANDIDATE_STAGE_READY')
def exact_pin(raw,ident):
    e.ok(type(raw) is str and 0<len(raw)<=3000,'HOLD_CANDIDATE_AUTH')
    d=json.loads(raw)
    keys={'v','old_head','old_control','old_source','old_clock','old_lifetime','old_seal','build','nonce','expires_unix','repository_id','installation_id','actor_id','authorization_sha256','public_ruleset_id'}
    number_keys=keys-{'public_ruleset_id'}|{'permit_mode','permit_run_number','permit_workflow_id','permit_workflow_path'}
    e.ok(type(d) is dict and set(d) in (keys,number_keys) and raw==e.encoded(d).decode('ascii') and d['v']==p.VERSION and
         type(d['old_lifetime']) is list and d['build']==ident['build'],'HOLD_CANDIDATE_AUTH')
    if set(d)==keys:
        e.ok(e.exact_pos(d['public_ruleset_id']),'HOLD_CANDIDATE_AUTH');num=0;rid=d['public_ruleset_id']
    else:
        e.ok(d['permit_mode']=='RUN_NUMBER_ONCE_V1' and e.exact_pos(d['permit_run_number']) and
             type(d['permit_workflow_id']) is int and d['permit_workflow_id']==p.PUBLIC_WORKFLOW_ID and
             d['permit_workflow_path']==p.PUBLIC_WORKFLOW_PATH,'HOLD_CANDIDATE_AUTH')
        num=d['permit_run_number'];rid=None
    pin=p.Pin(d['old_head'],d['old_control'],d['old_source'],d['old_clock'],tuple(d['old_lifetime']),d['old_seal'],d['build'],ident['run'],d['nonce'],d['expires_unix'],
              d['repository_id'],d['installation_id'],d['actor_id'],num)
    e.ok(pin.commitment()==d['authorization_sha256'],'HOLD_CANDIDATE_AUTH')
    return pin,d['authorization_sha256'],rid
def tag_policy(env,rid,fetch=src.once):
    # Independent public immutable reservation must not be removable/rewritable.
    # Missing API fields/permissions/ruleset is HOLD, never infer safety.
    e.ok(e.exact_pos(rid),'HOLD_CANDIDATE_PUBLIC_RULESET')
    x=fetch('https://api.github.com'+h.PUB+'/rulesets/'+str(rid),headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
    e.ok(type(x) is dict and x.get('id')==rid and x.get('target')=='tag' and x.get('enforcement')=='active' and
        x.get('bypass_actors')==[] and x.get('conditions')=={'ref_name':{'include':['refs/tags/alfa-v2-once-*'],'exclude':[]}} and
        type(x.get('rules')) is list and len(x['rules'])==2 and all(type(r) is dict and r.get('parameters') in (None,{}) and set(r)<= {'type','parameters'} for r in x['rules']) and
        {r.get('type') for r in x['rules']}=={'update','deletion'},'HOLD_CANDIDATE_PUBLIC_RULESET')
def permit_policy(env,pin,rid,*,completed=False,fetch=src.once):
    if not pin.permit_run_number:
        e.ok(e.exact_pos(rid),'HOLD_CANDIDATE_AUTH')
        return tag_policy(env,rid)
    e.ok(rid is None,'HOLD_CANDIDATE_AUTH')
    if not completed:
        e.ok(env.get('GITHUB_RUN_NUMBER')==str(pin.permit_run_number) and
             env.get('GITHUB_RUN_ID')==str(pin.run) and 0<pin.expires_unix-time.time()<=7200,
             'HOLD_CANDIDATE_NUMBER')
    r=fetch('https://api.github.com'+h.PUB+'/actions/runs/'+str(pin.run),
            headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
    return h.verify_number_run(pin,r,completed=completed)
def preflight(env=os.environ):
    ident=src.profile(env)
    e.ok(lane(env,ident),'HOLD_CANDIDATE_LANE')
    pin,approved,rid=exact_pin(env['ALFA_CANDIDATE_ONLY_PINS'],ident)
    e.ok(0<pin.expires_unix-time.time()<=7200,'HOLD_CANDIDATE_AUTH')
    permit_policy(env,pin,rid)
    return True
def old_reader(env,pin,*,reviewed_reader_build=None,retain_reopen=False):
    # Never use/change old writer approval. This is only a local read-only pin
    # to the current reviewed code exactly as the independent verify-only lane.
    build=pin.build if reviewed_reader_build is None else reviewed_reader_build
    e.ok(e.oid(build,40) and build==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA'),'HOLD_CANDIDATE_READ_BUILD')
    rd={**env,'ALFA_ECONOMIC_APPROVED_BUILD':build,'ALFA_SHADOW_ECONOMIC_MODE':'CONTINUOUS'}
    # In-process closure only. Never accept caller proof/cached bytes or persist
    # this key. Exact old pinned immutable content must be verified first.
    archive_proof=None
    def connect():
        if env.get('GITHUB_EVENT_NAME')=='workflow_run' and env.get('ALFA_STAGED_MODE')=='true':
            g=epoch.connect_staged_reader(env,build)
        else:g=epoch.connect(rd,'readonly')
        e.ok(g.s.repository_id==pin.repository_id and g.s.installation_id==pin.installation_id and g.s.actor_id==pin.actor_id,'HOLD_CANDIDATE_APP_PIN')
        checked_source=False
        def verify():
            nonlocal checked_source,archive_proof
            if retain_reopen:e.ok(g.clock()<g.deadline,'HOLD_CANDIDATE_READER_EXPIRED')
            cp,n,_=epoch.P.consistent(g,g.s);ct=g.payloads[cp.head];pr=ct['prior'];idx=ct['private_journal']
            control,control_bytes=g.leaf(cp.head,g.path(a.CTRL))
            e.ok(cp.head==pin.old_head and control==pin.old_control and n==71 and pr['ordinal']==67 and
                 pr['segment']==g.sid and cp.record.seal(g.s)==pin.old_seal and pr['source']==pin.old_source and
                 pr['asof_ts']==pin.old_clock and tuple(pr['lifetime'])==pin.old_lifetime and
                 tuple(d['to'] for d in idx['archives'])==(20,40,60),'HOLD_CANDIDATE_OLD_TIP')
            # Control/state bind the exact archive descriptors and immutable
            # head. Retain verified data only under the same protected pin,
            # reviewed build, authenticated scope and exact checkpoint.
            binding=e.h([pin.commitment(),build,g.s.repository_id,g.s.installation_id,g.s.actor_id,
                cp.head,control,e.digest(control_bytes),cp.data_digest,cp.record.seal(g.s),
                pr['source'],pr['asof_ts'],list(pr['lifetime']),idx['archives']])
            if archive_proof is not None:e.ok(binding==archive_proof,'HOLD_CANDIDATE_IMMUTABLE_ARCHIVE_DRIFT')
            # Reopening creates a fresh read-only transport and always checks
            # old source completion again. Only immutable archive payloads
            # may be reused; no old completion or mutable ref/tail is cached.
            if not checked_source:ep.confirm(pr,rd)
            if archive_proof is None:
                for descriptor in idx['archives']:
                    oid,b=g.leaf(cp.head,g.path(descriptor['path']))
                    e.ok(oid==descriptor['git_blob'] and e.digest(b)==descriptor['sha256'],'HOLD_CANDIDATE_OLD_ARCHIVE')
                    m=a.unzip(b,a.MAX_RECEIPT);rows=m['receipts']
                    e.ok(m['v']=='ALFA_ECONOMIC_BATCH_INDEX_V1' and m['segment']==pr['segment'] and m['batch']==descriptor['batch'] and len(rows)==20,'HOLD_CANDIDATE_OLD_ARCHIVE')
                    last=descriptor['previous_record']
                    for i,row in enumerate(rows,descriptor['from']):last=a.check_row(row,i,last)
                    e.ok(last==descriptor['last_record'],'HOLD_CANDIDATE_OLD_ARCHIVE')
                # Set only after full verified immutable bytes AND chain.
                archive_proof=binding
            if retain_reopen:e.ok(g.clock()<g.deadline,'HOLD_CANDIDATE_READER_EXPIRED')
            checked_source=True
            return h.OldReadback(cp.head,control,pr['source'],pr['asof_ts'],tuple(pr['lifetime']),cp.record.seal(g.s),pr['ordinal'],tuple(d['to'] for d in idx['archives']))
        return g,verify
    g,verify=connect()
    if retain_reopen:
        def reopen():
            e.ok(archive_proof is not None,'HOLD_CANDIDATE_UNVERIFIED_ARCHIVE_REOPEN')
            # New transport with original default TTL, never extend old reader
            # lifetime or share mutable memo/checkpoints between transports.
            return connect()
        return g,verify,reopen
    return g,verify

def publish(env=os.environ):
    ident=src.profile(env)
    e.ok(lane(env,ident) and env.get('ACTUAL_PUBLIC_PERSIST_OUTCOME')=='success','HOLD_CANDIDATE_LANE')
    pin,approved,rid=exact_pin(env['ALFA_CANDIDATE_ONLY_PINS'],ident)
    # Source-only caller never promotes the old writer build or passes new credentials.
    e.ok(env.get('ALFA_ECONOMIC_APPROVED_BUILD')==pin.build,'HOLD_CANDIDATE_SOURCE_PIN')
    cfg=ep.sink.f.exact_config(env['ALFA_SEGMENT_EPOCH_PINS'])
    e.ok(cfg['installation_id']==pin.installation_id and cfg['bot_id']==pin.actor_id and
         env.get('WRITER_INSTALLATION_ID')==env.get('WITNESS_INSTALLATION_ID')==str(pin.installation_id),'HOLD_CANDIDATE_APP_PIN')
    ep.pin_oidc_wheel(env)
    frame,source=src.read_verified_current()
    # Verify existing independent public tag policy before any private mutation.
    permit_policy(env,pin,rid)
    g,verify=old_reader(env,pin)
    compare=ep.firstgap({'source':pin.old_source,'ordinal':0},source,env)
    e.ok(compare is not None,'HOLD_CANDIDATE_OLD_GAP')
    host=h.Host(public_token=env['PUBLIC_SOURCE_READ_TOKEN'],writer_token=env['PRIVATE_REF_TOKEN'],reader_token=env['PRIVATE_WITNESS_TOKEN'],
         writer_installation_id=int(env['WRITER_INSTALLATION_ID']),reader_installation_id=int(env['WITNESS_INSTALLATION_ID']),
         old_reader=g,verify_old=verify)
    return host.execute(pin,frame,source,compare,approved_commitment=approved,explicit_owner_lane=True)
def cli():
    if sys.argv[1:]==['scan']:return scan()
    if sys.argv[1:]==['preflight']:
        try:preflight();print('PRIVATE_CANDIDATE_PREFLIGHT_PASS')
        except Exception:print('PRIVATE_CANDIDATE_PREFLIGHT_HOLD',file=sys.stderr);raise SystemExit(2)
        return
    if sys.argv[1:]!=['publish']:raise SystemExit(2)
    try:
        status,ack=publish()
        e.ok(status=='SOURCE_ONLY_PRIVATE_READBACK_PASS' and e.oid(ack,64),'HOLD_CANDIDATE_ACK')
        print(status+' '+ack) # opaque SHA only; no private ref/source/payload
    except Exception:
        print('PRIVATE_CANDIDATE_ONLY_HOLD_NO_RETRY',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':cli()
