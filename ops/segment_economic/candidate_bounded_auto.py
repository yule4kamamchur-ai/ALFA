"""OFF AUTO candidate source-only overlay. No new scanner or scheduled dispatch.

Preflight is optional and may HOLD; a terminal private failure must not
abort the existing ordinary PAPER scan/persist. Private write only follows
that ordinary cycle's exact public persist and protected one-shot permit.
"""
import json,os,re,stat,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
# The scan CLI must not import private-only modules before its primary
# fallback is available. Non-scan operations load them explicitly.
p=r=None
AUTO_VERIFY_PATH='.github/workflows/alfa-candidate-bounded-auto-verify.yml'
VERIFY_STEP='Read private receipt'
def private_deps():
    global p,r
    import candidate_bounded_pilot as p
    import candidate_bounded_reader as r
if __name__!='__main__':private_deps()
MARKER='alfa-candidate-auto-preflight.json'
AUTO_MODE='ALFA_CANDIDATE_AUTO_MODE'
AUTO_CAPTURE='ALFA_CANDIDATE_AUTO_CAPTURE'

def permit_path(env):
    root=Path(env['RUNNER_TEMP']).resolve(strict=True)
    p.need(root.is_dir() and root.is_absolute())
    return root/MARKER

def marker_write(env,mark):
    raw=p.enc(mark).encode()
    fd=os.open(permit_path(env),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(raw);f.flush();os.fsync(f.fileno())

def marker_read(env):
    fd=os.open(permit_path(env),os.O_RDONLY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        p.need(stat.S_ISREG(info.st_mode) and info.st_uid==os.getuid() and
               stat.S_IMODE(info.st_mode)==0o600 and info.st_nlink==1 and 0<info.st_size<=4096)
        raw=os.read(fd,4097);p.exact(len(raw),info.st_size)
    finally:os.close(fd)
    mark=r.parse_json(raw)
    p.exact(raw,p.enc(mark).encode());p.obj(mark,'scope run number build')
    p.oid(mark['scope']);p.oid(mark['build'],40);p.num(mark['run']);p.num(mark['number'])
    return mark

def fixed_output(env,name):
    # Only non-sensitive boolean output, never the permit/ACK or raw stage.
    p.need(name in ('eligible','stage_ready'))
    path=Path(env['GITHUB_OUTPUT']);p.need(path.is_absolute())
    fd=os.open(path,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW)
    with os.fdopen(fd,'a') as f:
        p.need(stat.S_ISREG(os.fstat(f.fileno()).st_mode))
        f.write(name+'=true\n')

def preflight_evidence(env,public,now):
    permit,scope,rid,n=r.load_lane(env,now)
    p.need(p.is_auto(permit))
    p.obj(permit,'repo workflow path build owner attempt first_number expiry genesis_tip_commitment genesis_ack verifier_workflow verifier_path verifier_step mode')
    p.exact(permit['verifier_path'],AUTO_VERIFY_PATH);p.exact(permit['verifier_step'],VERIFY_STEP)
    first=p.num(permit['first_number']);p.need(first>p.GEN_NUMBER)
    genesis=public.run(p.GEN_READER)
    p.run(genesis,run_id=p.GEN_READER,number=genesis['number'],build=p.GEN_BUILD,
          workflow=p.GEN_READER_WF,path=p.GEN_READER_PATH,completed=True)
    ss,vv=r.scoped_listings(public,permit,genesis['updated'])
    current=public.checked_number(ss,n)[0]
    p.exact(current['id'],rid)
    p.run(current,run_id=rid,number=n,build=permit['build'],workflow=p.WORKFLOW,path=p.PATH,completed=False)
    p.need(current['created']<=current['updated']<=now and now-current['created']<=600)
    # If another eligible source was already created, don't admit private work.
    if not all(x['number']<=n for x in ss):raise p.AutoHold('AUTO_FUTURE_SOURCE_CREATED')
    past=[public.checked_number(ss,i)[0] for i in range(first,n)]
    for i,row in enumerate(past):
        p.run(row,run_id=row['id'],number=first+i,build=permit['build'],workflow=p.WORKFLOW,path=p.PATH,completed=True)
    try:prior=r.select_verifiers(public,permit,vv,past,current)
    except Exception as exc:p.stage_error(True,'AUTO_PRIOR_ACK_CHECK',exc)
    previous=permit['genesis_ack'];p.oid(previous)
    for i,row in enumerate(past):
        verifier,job,line=prior[row['id']]
        ack=r.parse_json(line[len(p.ACK_PREFIX):])
        for k,v in dict(scope=scope,previous=previous,ordinal=2+i,source_run=row['id'],
                        source_number=row['number'],source_build=permit['build']).items():p.exact(ack[k],v)
        previous=p.oid(ack['current'])
        # This is an external readiness gate only. Exact prior private tip,
        # ACK recomputation and source ancestry are checked after persist,
        # before any reservation/mutation by the existing authoritative reader.
    if past:p.need(now-prior[past[-1]['id']][0]['updated']<=600)
    r.compare_scoped(public,permit,genesis['updated'],ss,vv)
    return dict(scope=scope,run=rid,number=n,build=permit['build'])

def preflight(env=os.environ):
    try:
        import ordinary_source as src
        mark=preflight_evidence(env,r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once),int(time.time()))
        marker_write(env,mark);fixed_output(env,'eligible')
        return 'AUTO_PRIVATE_PREFLIGHT_ELIGIBLE'
    except Exception as exc:p.stage_error(True,'AUTO_PREFLIGHT_CHECK',exc)

def capture_once(state_root,runner,observer,identify,save,ready,env):
    """Exactly one primary invocation. Preparation failure falls back before
    invoking the runner; no retry after a primary invocation or exception."""
    ident=None
    if ready:
        try:
            mark=marker_read(env);ident=identify()
            p.exact(ident['run'],mark['run']);p.exact(ident['build'],mark['build'])
            p.exact(env.get('GITHUB_RUN_NUMBER'),str(mark['number']))
            p.exact(env.get('ALFA_CANDIDATE_AUTO_APPROVED_BUILD'),mark['build'])
            p.exact(env.get(AUTO_CAPTURE),'true')
        except Exception:ident=None
    if ident is None:
        runner(state_root)
        return 'PRIMARY_ONLY_AUTO_HOLD'
    # The existing capture_one/observe_one_v2 run primary exactly once and
    # suppress secondary observation failures. Primary errors propagate.
    cap=observer(runner,(state_root,),{},ident)
    if cap.stage is None:return 'PRIMARY_COMMITTED_AUTO_STAGE_UNAVAILABLE'
    try:
        save(cap.stage);fixed_output(env,'stage_ready')
    except Exception:
        return 'PRIMARY_COMMITTED_AUTO_STAGE_UNAVAILABLE'
    return 'PRIMARY_COMMITTED_AUTO_STAGE_READY'

def scan(env=os.environ):
    # Primary entry point first; its own failure is not a private failure.
    # Match the ordinary CLI's private-file permissions. Scrub credentials
    # before any scanner invocation, including the preparation fallback.
    os.umask(0o077)
    for key in ('PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','GH_TOKEN','GITHUB_TOKEN','ALFA_SHADOW_SINK_TOKEN',
                'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY'):
        os.environ.pop(key,None)
    from alfa_runtime import run_one
    state_root=Path(env['RUNNER_TEMP'])/'alfa-private'/'.alfa-state'
    try:
        private_deps()
        import ordinary_source as src,economic_source as e
        from native_observer import observe_one_v2
        root,found,_=src.scope();p.exact(found.resolve(),state_root.resolve())
        ready=(not (root/'prior').exists() and not (root/'sha').exists() and
               env.get(AUTO_CAPTURE)=='true' and env.get('ALFA_CANDIDATE_ONLY_CAPTURE')!='true' and
               env.get('ALFA_OWNER_SESSION_RESET_V2_APPROVED')!='true')
    except Exception:
        # No primary has been invoked: a missing optional dependency/setup
        # may safely fall back to exactly one ordinary call.
        run_one(state_root)
        return 'PRIMARY_ONLY_AUTO_HOLD'
    # Never catch/retry exceptions after this boundary: capture_once and
    # the existing observer preserve exactly one primary invocation.
    return capture_once(state_root,run_one,lambda runner,args,kw,ident:e.capture_one(runner,args,kw,ident,observer=observe_one_v2),
                        lambda:src.profile(),src.save_once,ready,env)

def publish(env=os.environ):
    try:
        import candidate_bounded_write as writer
        env={**env,'ALFA_CANDIDATE_ONLY_PINS':env['ALFA_CANDIDATE_AUTO_ORIGINAL_PINS']}
        permit,scope,rid,n=r.load_lane(writer.readonly_env(env),int(time.time()))
        p.need(p.is_auto(permit))
        p.exact(marker_read(env),dict(scope=scope,run=rid,number=n,build=permit['build']))
    except Exception as exc:p.stage_error(True,'AUTO_LOCAL_MARKER_CHECK',exc)
    return writer.publish(env)

def outcome(env=os.environ):
    # Actual Actions step outcome, not masked conclusion; a missing/skipped
    # writer never produces this marker. Verifier also checks CAS marker.
    return r.AUTO_OUTCOME_MARKER if env.get('AUTO_WRITER_OUTCOME')=='success' else 'PRIVATE_BOUNDED_AUTO_WRITER_OUTCOME_HOLD'

if __name__=='__main__':
    try:
        if len(sys.argv)!=2 or sys.argv[1] not in ('preflight','scan','publish','outcome'):
            raise ValueError('invalid operation')
        op=sys.argv[1]
        if op!='scan':private_deps()
        print({'preflight':preflight,'scan':scan,'publish':publish,'outcome':outcome}[op]())
    except Exception as exc:
        # Public fixed enum ONLY. Never print exception text/traceback,
        # provider response, protected permit, IDs, paths or private bytes.
        if p is not None and isinstance(exc,p.AutoHold):
            code=exc.code if type(exc.code) is str and exc.code in p.AUTO_DIAGNOSTICS else 'AUTO_UNKNOWN'
            print('AUTO_HOLD_REASON='+code,file=sys.stderr)
        print('HOLD_CANDIDATE_AUTO_NO_RETRY',file=sys.stderr);raise SystemExit(2)
