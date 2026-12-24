"""OFF-only protected STAGED_V1 entrypoint scaffold.
No workflow invokes these functions yet. No CLI, dispatch, activation, model
execution, repeated scanner, journal append or token configuration.
"""
import os,re,stat,time
from pathlib import Path

import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_staged_pilot as s

PERMIT='ALFA_STAGED_PERMIT'
DIGEST='ALFA_STAGED_DIGEST'
MODE='ALFA_STAGED_MODE'
BUILD='ALFA_STAGED_APPROVED_BUILD'
CAPTURE='ALFA_STAGED_CAPTURE'
MARKET_CAPTURE='ALFA_STAGED_MARKET_RECEIPTS_CAPTURE'
MARKET_BUILD='ALFA_STAGED_MARKET_RECEIPTS_APPROVED_BUILD'
DNA_CAPTURE='ALFA_STAGED_DNA_PRE_CAP_CAPTURE'
DNA_BUILD='ALFA_STAGED_DNA_PRE_CAP_APPROVED_BUILD'
TARGET_CAPTURE='ALFA_STAGED_TARGET_SOURCE_CAPTURE'
TARGET_BUILD='ALFA_STAGED_TARGET_SOURCE_APPROVED_BUILD'
DEPTH_CAPTURE='ALFA_STAGED_DEPTH_RECEIPTS_CAPTURE'
DEPTH_BUILD='ALFA_STAGED_DEPTH_RECEIPTS_APPROVED_BUILD'
MARKER='alfa-staged-v1-private-permit.json'


def env_number(env,key):
    value=env[key];p.need(type(value) is str and re.fullmatch('[1-9][0-9]{0,15}',value) is not None)
    return p.num(int(value))


def lane(env,role,now):
    p.need(role in ('source','sealer'))
    raw=env[PERMIT];p.need(type(raw) is str and 0<len(raw)<=8192)
    permit=r.parse_json(raw);p.exact(raw,p.enc(permit))
    scope=s.permit_scope(permit,env[DIGEST],now)
    path=p.PATH if role=='source' else s.SEAL_PATH;event='workflow_dispatch' if role=='source' else 'workflow_run'
    wanted={'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':event,
            'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':str(p.OWNER),'GITHUB_REPOSITORY':r.REPO,
            'GITHUB_REPOSITORY_ID':str(p.REPO),'GITHUB_REF':'refs/heads/main',
            'GITHUB_WORKFLOW_REF':r.REPO+'/'+path+'@refs/heads/main','GITHUB_SHA':permit['build'],
            'GITHUB_WORKFLOW_SHA':permit['build'],MODE:'true',BUILD:permit['build'],
            'ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID':str(p.GEN_RUN)}
    p.need(all(env.get(k)==v for k,v in wanted.items()) and bool(env.get('GITHUB_ACTOR')) and
           env.get('GITHUB_TRIGGERING_ACTOR')==env['GITHUB_ACTOR'])
    p.exact(env['ALFA_CANDIDATE_ONLY_ACK'],permit['genesis_ack'])
    # The reviewed workflow must be mutually exclusive with legacy/economic/manual/AUTO.
    p.need(not any(env.get(k)=='true' for k in ('ALFA_CANDIDATE_BOUNDED_MODE','ALFA_CANDIDATE_AUTO_MODE',
                  'ALFA_CANDIDATE_ONLY_CAPTURE','ALFA_OWNER_SESSION_RESET_V2_APPROVED')) and
           env.get('ALFA_SHADOW_ECONOMIC_MODE') not in ('PILOT_3','CONTINUOUS'))
    rid=env_number(env,'GITHUB_RUN_ID');number=env_number(env,'GITHUB_RUN_NUMBER')
    if role=='source':p.need(0<=number-permit['first_number']<3)
    else:p.need(not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN',
                 'GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')))
    return permit,scope,rid,number


def marker_path(env):
    root=Path(env['RUNNER_TEMP'])
    p.need(root.is_absolute() and not root.is_symlink() and root.resolve(strict=True)==root and root.is_dir())
    return root/MARKER


def write_marker(env,obj):
    fd=os.open(marker_path(env),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(p.enc(obj).encode());f.flush();os.fsync(f.fileno())


def read_marker(env):
    fd=os.open(marker_path(env),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        p.need(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and
               stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1 and 0<info.st_size<=4096)
        raw=os.read(fd,4097);p.exact(len(raw),info.st_size)
    finally:os.close(fd)
    mark=r.parse_json(raw);p.exact(raw,p.enc(mark).encode())
    p.obj(mark,'scope run number build')
    p.oid(mark['scope']);p.num(mark['run']);p.num(mark['number']);p.oid(mark['build'],40)
    return mark


def preflight(env=os.environ):
    """Protected source range check, public GET only, no private App credentials."""
    try:
        import ordinary_source as src,candidate_staged_source as stage
        from candidate_bounded_auto import fixed_output
        p.need(not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','WRITER_INSTALLATION_ID',
                    'GH_TOKEN','GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')))
        permit,scope,rid,n=lane(env,'source',int(time.time()))
        public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        stage.eligible_source(public,permit,rid,n)
        write_marker(env,dict(scope=scope,run=rid,number=n,build=permit['build']))
        fixed_output(env,'eligible')
        return 'STAGED_PRIVATE_PREFLIGHT_ELIGIBLE'
    except Exception:raise p.Hold('HOLD_STAGED_PREFLIGHT_NO_RETRY') from None


def capture_once(state_root,runner,observer,identify,save,ready,env,*,output):
    # Guard every optional secondary operation *before* the single primary.
    ident=None
    if ready:
        try:
            mark=read_marker(env);ident=identify()
            p.exact(ident['run'],mark['run']);p.exact(ident['build'],mark['build'])
            p.exact(env.get('GITHUB_RUN_NUMBER'),str(mark['number']))
            p.exact(env.get(BUILD),mark['build']);p.exact(env.get(CAPTURE),'true')
        except Exception:ident=None
    if ident is None:
        runner(state_root)
        return 'PRIMARY_ONLY_STAGED_HOLD'
    # Observer executes primary exactly once. Never retry an exception here.
    cap=observer(runner,(state_root,),{},ident)
    if cap.stage is None:return 'PRIMARY_COMMITTED_STAGED_UNAVAILABLE'
    try:save(cap.stage);output(env,'stage_ready')
    except Exception:return 'PRIMARY_COMMITTED_STAGED_UNAVAILABLE'
    return 'PRIMARY_COMMITTED_STAGED_READY'


def capture_market_or_native(runner,args,kw,ident,env,*,native_capture,native_observer):
    """Called only after capture_once authenticated the source marker.
    Separate explicit future-build approval; no env change, access or retry.
    A missing optional module falls back before the single primary invocation.
    """
    build=ident.get('build')
    approved=(type(build) is str and re.fullmatch('[a-f0-9]{40}',build) is not None and
              env.get(MARKET_CAPTURE)=='true' and env.get(CAPTURE)=='true' and
              env.get(MARKET_BUILD)==build==env.get(BUILD)==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA') and
              env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REF_PROTECTED')=='true' and
              env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and env.get('GITHUB_RUN_ATTEMPT')=='1' and
              env.get('GITHUB_REF')=='refs/heads/main' and env.get('GITHUB_REPOSITORY_ID')==str(p.REPO) and
              env.get('GITHUB_ACTOR_ID')==str(p.OWNER) and bool(env.get('GITHUB_ACTOR')) and
              env.get('GITHUB_TRIGGERING_ACTOR')==env.get('GITHUB_ACTOR') and
              str(ident.get('run'))==env.get('GITHUB_RUN_ID'))
    if not approved:
        return native_capture(runner,args,kw,ident,observer=native_observer)
    try:
        from alfa_market_receipt_provenance import capture_native_v2
    except Exception:
        return native_capture(runner,args,kw,ident,observer=native_observer)
    # DNA source-only is a distinct explicit exact-build opt-in, inside the
    # already authenticated bounded market capture. Preserve the legacy OFF
    # call signature and never catch/retry the underlying single primary.
    flags={}
    if env.get(DNA_CAPTURE)=='true' and env.get(DNA_BUILD)==build:flags['dna_pre_cap_enabled']=True
    if env.get(TARGET_CAPTURE)=='true' and env.get(TARGET_BUILD)==build:flags['target_source_enabled']=True
    if env.get(DEPTH_CAPTURE)=='true' and env.get(DEPTH_BUILD)==build:flags['depth_receipts_enabled']=True
    return capture_native_v2(runner,args,kw,ident,enabled=True,**flags)


def scan(env=os.environ):
    os.umask(0o077)
    for key in ('PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','GH_TOKEN','GITHUB_TOKEN','ALFA_SHADOW_SINK_TOKEN',
                'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY'):
        os.environ.pop(key,None)
    from alfa_runtime import run_one
    state_root=Path(env['RUNNER_TEMP'])/'alfa-private'/'.alfa-state'
    try:
        from candidate_bounded_auto import private_deps,fixed_output
        private_deps()
        import ordinary_source as src,economic_source as e
        from native_observer import observe_one_v2
        root,found,_=src.scope();p.exact(found.resolve(),state_root.resolve())
        ready=(not (root/'prior').exists() and not (root/'sha').exists() and
               env.get(CAPTURE)=='true' and env.get('ALFA_CANDIDATE_ONLY_CAPTURE')!='true' and
               env.get('ALFA_CANDIDATE_AUTO_CAPTURE')!='true' and env.get('ALFA_OWNER_SESSION_RESET_V2_APPROVED')!='true')
    except Exception:
        run_one(state_root)
        return 'PRIMARY_ONLY_STAGED_HOLD'
    return capture_once(state_root,run_one,lambda runner,args,kw,ident:capture_market_or_native(
                        runner,args,kw,ident,env,native_capture=e.capture_one,native_observer=observe_one_v2),
                        src.profile,src.save_once,ready,env,output=fixed_output)


def publish_stage(env=os.environ):
    """Source post-persist only. Returns opaque marker (no journal ACK)."""
    try:
        import ordinary_source as src,candidate_staged_source as stage
        import candidate_only_verify as cv,candidate_only_entrypoint as ce,candidate_only_host as h,candidate_only_pilot as old_p
        import entrypoint as ep
        permit,scope,rid,n=lane(env,'source',int(time.time()))
        p.exact(env.get(CAPTURE),'true');p.exact(env['ACTUAL_PUBLIC_PERSIST_OUTCOME'],'success')
        p.exact(env['ALFA_ECONOMIC_APPROVED_BUILD'],permit['build'])
        p.exact(read_marker(env),dict(scope=scope,run=rid,number=n,build=permit['build']))
        p.exact(env['WRITER_INSTALLATION_ID'],env['WITNESS_INSTALLATION_ID'])
        # Existing reviewed OIDC source attestation uses the exact captured data.
        ep.pin_oidc_wheel(env);frame,source=src.read_verified_current()
        _,_,work=src.scope();p.oid(source['commit'],40)
        state_bytes=src.git_read(work,'show',source['commit']+':state/'+src.STATE)
        memory_bytes=src.git_read(work,'show',source['commit']+':state/'+src.MEMORY)
        rd={k:v for k,v in env.items() if k not in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID',
             'GH_TOKEN','GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')}
        rd[r.READ_ENV]='true'
        public=r.Public(rd['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        tip,g,pin,verify_old=stage.fast_stage_anchor(rd,public,cv,ce,h,old_p,permit,int(time.time()))
        host=stage.StageHost(public_token=env['PUBLIC_SOURCE_READ_TOKEN'],writer_token=env['PRIVATE_REF_TOKEN'],
              reader_token=rd['PRIVATE_WITNESS_TOKEN'],writer_installation_id=int(env['WRITER_INSTALLATION_ID']),
              reader_installation_id=int(rd['WITNESS_INSTALLATION_ID']),old_reader=g,verify_old=verify_old)
        host.verify_original=lambda:r.check_original_bytes(g,tip,pin,old_p)
        return stage.stage_commit_once(host,h,permit,scope,frame,source,state_bytes,memory_bytes,pin,tip,public,n)
    except Exception:raise p.Hold('HOLD_STAGED_SOURCE_NO_RETRY') from None


def sealer_source(env,permit,public,rid,number):
    """Actual platform event locator plus authoritative completed source REST data."""
    from candidate_bounded_verify import auto_event_source
    source=auto_event_source(env,permit,public)
    own=public.run(rid);p.run(own,run_id=rid,number=number,build=permit['build'],
             workflow=permit['sealer_workflow'],path=s.SEAL_PATH,completed=False,event='workflow_run')
    raw=public.get('/actions/runs/'+str(rid))
    p.exact(r.normalize_run(raw),own)
    p.exact(raw['display_title'],'ALFA_STAGED_SOURCE_'+str(source['id'])+'_'+str(source['number']))
    p.need(source['updated']<=own['created']<=own['updated'])
    return source


def sealer_preflight(env=os.environ):
    """Read-only public provenance before mint; no private App token here."""
    try:
        import ordinary_source as src,candidate_staged_source as stage
        p.need(not env.get('PRIVATE_WITNESS_TOKEN'))
        permit,scope,rid,n=lane(env,'sealer',int(time.time()))
        public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        source=sealer_source(env,permit,public,rid,n)
        rows=public.get('/actions/runs/'+str(source['id'])+'/attempts/1/jobs?per_page=100')
        p.need(type(rows['total_count']) is int and 0<rows['total_count']==len(rows['jobs'])<=100)
        jobs=[r.normalize_job(x) for x in rows['jobs'] if x.get('name')=='paper']
        p.need(len(jobs)==1);j=jobs[0];p.exact(public.job(j['id']),j)
        s.job_done(j,source,'paper',s.STAGE_STEP,int(time.time()))
        persist='Persist only after a successful, explicitly requested cycle'
        names=[step['name'] for step in j['steps']]
        p.exact([step for step in j['steps'] if step['name']==persist],
                [dict(name=persist,status='completed',conclusion='success')])
        p.need(names.index(persist)<names.index(s.STAGE_STEP))
        stage.marker_shape(r.download_log(env['PUBLIC_SOURCE_READ_TOKEN'],j['id']),s.STAGE_MARK,j)
        p.exact(public.job(j['id']),j)
        return 'STAGED_SEALER_PREFLIGHT_ELIGIBLE'
    except Exception:raise p.Hold('HOLD_STAGED_SEALER_PREFLIGHT_NO_RETRY') from None


def seal_stage(env=os.environ):
    """Separate workflow_run, scoped read-only App; exactly one opaque seal marker."""
    try:
        import ordinary_source as src,candidate_staged_source as stage
        import candidate_only_verify as cv,candidate_only_entrypoint as ce,candidate_only_host as h,candidate_only_pilot as old_p
        permit,scope,rid,n=lane(env,'sealer',int(time.time()))
        p.exact(env.get(r.READ_ENV),'true')
        public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        source=sealer_source(env,permit,public,rid,n)
        genesis,_,pin,reopen=r.read_genesis(env,public,cv,ce,h,old_p,time.time,retain_reader=True)
        p.exact(p.tip_commitment(genesis['tip']),permit['genesis_tip_commitment'])
        g,_=reopen()
        row=stage.independent_stage_readback(cv,h,env,g,pin,genesis['tip'],public,permit,scope,source,int(time.time()))
        p.exact(sealer_source(env,permit,public,rid,n),source)
        p.need(g.clock()<g.deadline and int(time.time())<permit['expiry'])
        return s.SEAL_MARK+row['seal_commitment']
    except Exception:raise p.Hold('HOLD_STAGED_SEALER_NO_RETRY') from None
