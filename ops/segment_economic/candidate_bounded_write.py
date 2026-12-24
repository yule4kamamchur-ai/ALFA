"""OFF-only bounded source receipt writer candidate. Not installed by itself.
Uses the existing scoped App and create-only refs/atomic expectedHeadOid host.
No retry, delete, ref update, reset, economic advancement, or scanner call.
Only publish() may join protected in-process source and reader evidence.
"""
import base64,json,os,sys,time
from pathlib import Path
from types import SimpleNamespace
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import candidate_bounded_pilot as p
import candidate_bounded_reader as r

def readonly_env(env):
    return {k:v for k,v in env.items() if k not in
            ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')}

def reservation(scope,ordinal,number):
    p.oid(scope);p.num(ordinal);p.num(number)
    p.need(2<=ordinal<=4)
    return ('refs/tags/alfa-bounded-source-once-'+p.h([p.VERSION,'PUBLIC_ONCE',scope,ordinal,number]),
            'refs/tags/alfa-bounded-source-private-'+p.h([p.VERSION,'PRIVATE_ONCE',scope,ordinal,number]))

def make_files(plan,frame,source,e,a,validate):
    """Build exact two-file source-only receipt from verified native stage.
    The source frame type is not itself an authorization; publish() obtains it
    from original reviewed read_verified_current, not serialized user input.
    """
    p.need(type(frame) is e.VerifiedFrame and type(source) is dict and
           frame.source_sha256==e.digest(e.encoded(source)))
    stage=e.only_safely(frame.sealed_bytes)
    ident=stage['ident'];p.need(e.legal_identity(ident));validate(stage['decisions'])
    for k,v in dict(run=plan['run'],build=plan['build']).items():p.exact(ident[k],v);p.exact(source[k],v)
    for k,v in dict(commit=plan['source'],parent=plan['parent'],repo_id=p.REPO,
                    ref='refs/heads/alfa-runtime',run_attempt=1,
                    run_completed_success=False,persisted_exact_commit=True).items():p.exact(source[k],v)
    sh=e.digest(frame.sealed_bytes)
    rec=dict(version=p.VERSION,scope=plan['scope'],ordinal=plan['ordinal'],source=source,
             stage_sha256=sh,ordinary_native_stage=stage,model_executions=None,financial_results=None)
    rb=a.z(rec,a.MAX_RECEIPT);rh=r.digest(rb)
    prefix=r.path_prefix(plan['scope'],plan['ordinal']);rp=prefix+'receipt-'+rh+'.json.gz'
    ctrl=dict(version=p.VERSION,scope=plan['scope'],ordinal=plan['ordinal'],expected_parent=plan['expected_head'],
        parent_control_sha256=plan['expected_control'],parent_receipt_sha256=plan['expected_receipt'],
        previous_ack=plan['previous_ack'],source_commit=source['commit'],source_build=source['build'],
        source_run=source['run'],source_number=plan['run_number'],record=rp,record_sha256=rh,
        record_git_blob=r.blob(rb),stage_sha256=sh)
    return {prefix+'control.json':p.enc(ctrl).encode(),rp:rb}

def verify_source_refs(host,h,plan,permit,source,old_pin,original_tip,now):
    """Fresh authority/refs from the existing narrow transport.
    Called before and after reservation, never relies on a previous boolean.
    """
    p.need(0<permit['expiry']-now<=7200)
    host._scope(SimpleNamespace(build=plan['build'],old_head=p.BASELINE))
    h.check_old(old_pin,host.verify_old())
    run=r.normalize_run(host._get(h.PUB+'/actions/runs/'+str(plan['run']),host.pub))
    p.run(run,run_id=plan['run'],number=plan['run_number'],build=plan['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=False)
    p.need(run['created']<=run['updated']<=now and now-run['created']<=600)
    p.exact(host._ref(h.PUB,'refs/heads/alfa-runtime',host.pub),source['commit'])
    p.exact(host._ref(h.PRIVATE,old_pin.ref(),host.r),original_tip)
    if p.is_auto(permit):
        p.need(callable(getattr(host,'verify_original',None)));host.verify_original()
    p.exact(host._ref(h.PUB,h.public_tag(old_pin),host.pub),p.GEN_BUILD)
    for t in old_pin.tags(p.GEN_SOURCE):
        p.exact(host._ref(h.PRIVATE,t,host.r),p.BASELINE)

def commit_once(host,h,permit,plan,source,files,old_pin,original_tip,observed,public,witness):
    """One-shot primitive; caller is publish(), after independently read plan.
    Existing Host._create uses create-only POST refs plus readback, and _call
    does not retry. Mutation failure leaves consumed reservation, never repair.
    """
    auto=p.is_auto(permit);stage='AUTO_PRE_RESERVATION_CHECK'
    try:
        p.need(not host.started)
        host.started=True;host.expires=permit['expiry']
        now=int(host.wall())
        p.need(0<=now-observed<=60)
        p.exact(plan['scope'],p.h([p.VERSION,'permit',permit]))
        p.exact(plan['run_number'],permit['first_number']+plan['ordinal']-2)
        p.need(type(plan['ordinal']) is int and 2<=plan['ordinal']<=4)
        ref=r.scope_ref(plan['scope']);pubtag,privtag=reservation(plan['scope'],plan['ordinal'],plan['run_number'])
        expected=plan['expected_head'];first=plan['ordinal']==2
        verify_source_refs(host,h,plan,permit,source,old_pin,original_tip,now)
        p.exact(host._ref(h.PRIVATE,ref,host.r),None if first else expected)
        # Prior reservation refs stay bound to immutable predecessor heads.
        prior=expected
        for ordinal in reversed(range(2,plan['ordinal'])):
            parent,_=host.reader.commit_info(prior)
            pub0,priv0=reservation(plan['scope'],ordinal,permit['first_number']+ordinal-2)
            p.exact(host._ref(h.PUB,pub0,host.pub),plan['build'])
            p.exact(host._ref(h.PRIVATE,priv0,host.r),parent)
            prior=parent
        p.exact(prior,original_tip)
        p.need(host._ref(h.PUB,pubtag,host.pub) is None and host._ref(h.PRIVATE,privtag,host.r) is None)
        for path in files:p.exact(host.reader._read_checked_leaf(expected,path,True),(None,None))
        # First external reservation is an atomic exclusive public ref. Any HTTP
        # ambiguity stops; no retry even when the response was lost.
        if auto:r.revalidate_witness(public,permit,plan,witness,phase='BEFORE_RESERVE')
        else:r.revalidate_witness(public,permit,plan,witness)
        stage='AUTO_PUBLIC_RESERVATION_ATTEMPT_UNKNOWN'
        host._create(h.PUB,pubtag,plan['build'],host.pub,host.pub)
        stage='AUTO_AFTER_PUBLIC_RESERVATION_CHECK'
        verify_source_refs(host,h,plan,permit,source,old_pin,original_tip,int(host.wall()))
        p.exact(host._ref(h.PUB,pubtag,host.pub),plan['build'])
        p.exact(host._ref(h.PRIVATE,ref,host.r),None if first else expected)
        p.exact(host._ref(h.PRIVATE,privtag,host.r),None)
        stage='AUTO_PRIVATE_RESERVATION_ATTEMPT_UNKNOWN'
        host._create(h.PRIVATE,privtag,expected,host.w,host.r)
        if first:host._create(h.PRIVATE,ref,expected,host.w,host.r)
        stage='AUTO_BEFORE_CAS_CHECK'
        p.exact(host._ref(h.PRIVATE,ref,host.r),expected)
        p.exact(host._ref(h.PRIVATE,privtag,host.r),expected)
        # Existing protected GitHub GraphQL CAS mutation; exactly 2 additions, no
        # deletion or mutable file replacement. Provider expectedHeadOid is binding.
        client=p.h([p.VERSION,'CAS',plan['scope'],plan['ordinal'],plan['run'],plan['source'],
                    expected,[r.digest(files[k]) for k in sorted(files)]])
        body={'query':h.Q,'variables':{'input':{
            'branch':{'repositoryNameWithOwner':h.f.FULL,'branchName':ref.removeprefix('refs/heads/')},
            'expectedHeadOid':expected,'message':{'headline':'Bounded private source-only receipt'},
            'clientMutationId':client,'fileChanges':{'additions':[
              {'path':k,'contents':base64.b64encode(files[k]).decode('ascii')} for k in sorted(files)]}}}}
        if auto:
            # Fresh original ref and immutable control/receipt proof at CAS.
            p.exact(host._ref(h.PRIVATE,old_pin.ref(),host.r),original_tip)
            p.exact(host._ref(h.PRIVATE,h.OLD_REF,host.r),p.BASELINE)
            p.need(callable(getattr(host,'verify_original',None)));host.verify_original()
            r.revalidate_witness(public,permit,plan,witness,phase='BEFORE_CAS')
        else:r.revalidate_witness(public,permit,plan,witness)
        stage='AUTO_CAS_ATTEMPT_UNKNOWN'
        x=host._call('POST','/graphql',host.w,body,200)
        stage='AUTO_POST_CAS_READBACK_CHECK'
        p.need(not x.get('errors'));v=x['data']['createCommitOnBranch'];rf=v['ref'];head=p.oid(v['commit']['oid'],40)
        p.exact(v['clientMutationId'],client);p.need(head!=expected)
        p.exact(rf['prefix']+rf['name'],ref);p.exact(rf['target']['oid'],head)
        repo=rf['repository'];p.exact(repo['databaseId'],h.f.OLD_REPO);p.exact(repo['nameWithOwner'],h.f.FULL);p.exact(repo['isPrivate'],True)
        parent,ctrl,cb,rb=r.read_successor(host.reader,head,plan['scope'],plan['ordinal'])
        p.exact(parent,expected);p.exact(cb,files[r.path_prefix(plan['scope'],plan['ordinal'])+'control.json'])
        p.exact(rb,files[ctrl['record']])
        verify_source_refs(host,h,plan,permit,source,old_pin,original_tip,int(host.wall()))
        p.exact(host._ref(h.PUB,pubtag,host.pub),plan['build'])
        p.exact(host._ref(h.PRIVATE,privtag,host.r),expected);p.exact(host._ref(h.PRIVATE,ref,host.r),head)
        # Never a public ACK. Only a separate completed verifier may emit ACK.
        return r.WRITER_MARKER
    except Exception as exc:p.stage_error(auto,stage,exc)

def preflight(env=os.environ):
    import ordinary_source as src
    permit,scope,rid,n=r.load_lane(env,int(time.time()))
    public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
    row=public.run(rid)
    p.run(row,run_id=rid,number=n,build=permit['build'],workflow=p.WORKFLOW,path=p.PATH,completed=False)
    return 'BOUNDED_SOURCE_PERMIT_PREFLIGHT_OK'

def publish(env=os.environ):
    auto=env.get('ALFA_CANDIDATE_AUTO_MODE')=='true';stage='AUTO_WRITER_LANE_CHECK'
    try:
        import ordinary_source as src,economic_source as e,economic_archive as a
        import candidate_only_entrypoint as ce,candidate_only_host as h,candidate_only_verify as cv
        import entrypoint as ep
        from native_observer import validate_stage_v2
        rd=readonly_env(env);permit,scope,rid,n=r.load_lane(rd,int(time.time()))
        p.exact(env['ALFA_ECONOMIC_APPROVED_BUILD'],permit['build'])
        p.exact(env['ACTUAL_PUBLIC_PERSIST_OUTCOME'],'success')
        if p.is_auto(permit):
            p.exact(env.get('ALFA_CANDIDATE_AUTO_MODE'),'true')
            p.exact(env.get('ALFA_CANDIDATE_AUTO_CAPTURE'),'true')
        else:
            p.need(env.get('ALFA_CANDIDATE_BOUNDED_MODE')=='true' and env.get('ALFA_CANDIDATE_ONLY_CAPTURE')=='true')
        p.need(env.get('WRITER_INSTALLATION_ID')==env.get('WITNESS_INSTALLATION_ID'))
        stage='AUTO_SOURCE_ATTESTATION_CHECK'
        ep.pin_oidc_wheel(env)
        frame,source=src.read_verified_current()
        # Old protected pin is not repinned. The reader validates existing genesis
        # and external ACKs fresh; its result is kept in-process only.
        stage='AUTO_READER_LANE_CHECK'
        if auto:plan,witness,retained=r.read(rd,include_evidence=True,retain_reader=True)
        else:plan,witness=r.read(rd,include_evidence=True)
        observed=int(time.time())
        p.exact(plan['scope'],scope);p.exact(plan['run'],rid);p.exact(plan['run_number'],n)
        stage='AUTO_STAGE_BUILD_CHECK'
        files=make_files(plan,frame,source,e,a,validate_stage_v2)
        stage='AUTO_ORIGINAL_SCOPE_CHECK'
        ident=dict(repo_id=p.REPO,repo=r.REPO,ref='refs/heads/main',workflow=r.REPO+'/'+p.PATH+'@refs/heads/main',
                   build=p.GEN_BUILD,run=p.GEN_RUN,attempt=1)
        pin,_,_=ce.exact_pin(rd['ALFA_CANDIDATE_ONLY_PINS'],ident)
        import candidate_only_pilot as old_p
        if auto:
            retained_pin,tip,reopen=retained
            p.exact(pin.commitment(),retained_pin.commitment())
            p.exact(p.tip_commitment(tip),permit['genesis_tip_commitment'])
            p.need(callable(reopen))
            # Fresh read-only transport, same normal TTL, same closure-bound
            # immutable archive verification; not a caller-supplied cache.
            g,verify_old=reopen()
            original=cv.ref(h.PRIVATE,pin.ref(),rd['PRIVATE_WITNESS_TOKEN'])
            p.exact(original,tip['head'])
            def verify_original():
                return r.check_original_bytes(g,tip,pin,old_p)
            manifest=verify_original()
        else:
            g,verify_old=ce.old_reader(rd,pin,reviewed_reader_build=permit['build'])
            original=cv.ref(h.PRIVATE,pin.ref(),rd['PRIVATE_WITNESS_TOKEN'])
            cb=g._read_checked_leaf(original,old_p.PREFIX+pin.commitment()+'/control.json',False)[1]
            manifest=r.digest(cb)
        # The genesis branch proof still binds actual original head and old control.
        p.exact(p.h([old_p.VERSION,pin.commitment(),original,manifest]),permit['genesis_ack'])
        host=h.Host(public_token=env['PUBLIC_SOURCE_READ_TOKEN'],writer_token=env['PRIVATE_REF_TOKEN'],
            reader_token=env['PRIVATE_WITNESS_TOKEN'],writer_installation_id=int(env['WRITER_INSTALLATION_ID']),
            reader_installation_id=int(env['WITNESS_INSTALLATION_ID']),old_reader=g,verify_old=verify_old)
        if auto:host.verify_original=verify_original
        public=r.Public(rd['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        return commit_once(host,h,permit,plan,source,files,pin,original,observed,public,witness)
    except Exception as exc:p.stage_error(auto,stage,exc)

if __name__=='__main__':
    try:
        p.need(len(sys.argv)==2 and sys.argv[1] in ('preflight','publish'))
        print(preflight() if sys.argv[1]=='preflight' else publish())
    except Exception:
        print('HOLD_CANDIDATE_BOUNDED_NO_RETRY',file=sys.stderr);raise SystemExit(2)
