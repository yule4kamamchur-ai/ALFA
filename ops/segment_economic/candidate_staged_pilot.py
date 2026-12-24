"""OFF-only STAGED_V1 pure gate. No IO, scanner, credentials, mutation or retry.

All evidence MUST come from a later independently audited authenticated host:
provider run/job/log/ref listings, immutable byte readbacks, independently
scoped public seals, protected configuration and trusted time. This module
checks their consistency, not provenance or existence. Its result is never
authorization; the host must revalidate before an exclusive reservation and
fresh CAS. Actual completed-job log availability is an external prerequisite.
"""
import candidate_bounded_pilot as p

VERSION = 'ALFA_STAGED_SOURCE_V1'
SEAL_PATH = '.github/workflows/alfa-candidate-staged-seal.yml'
DELIVERY_PATH = '.github/workflows/alfa-candidate-staged-delivery.yml'
STAGE_STEP = 'Seal immutable private native source stage'
SEAL_STEP = 'Independently read staged bytes and create opaque public seal'
APPEND_STEP = 'Append reserved source-only journal receipt'
VERIFY_STEP = 'Independently read appended receipt and confirm ACK'
ACK = VERSION + ' ACK '
MAX_STAGE_AGE = 1800
STAGE_MARK = VERSION + ' STAGED '
SEAL_MARK = VERSION + ' SEALED '
WRITER_MARK = VERSION + ' APPENDED '


def permit_scope(permit, digest, now):
    p.obj(permit, 'version repo workflow path build owner attempt first_number issued expiry genesis_tip_commitment genesis_ack sealer_workflow sealer_path delivery_workflow delivery_path')
    for k, v in dict(version=VERSION, repo=p.REPO, workflow=p.WORKFLOW,
                     path=p.PATH, owner=p.OWNER, attempt=1,
                     sealer_path=SEAL_PATH,delivery_path=DELIVERY_PATH).items():
        p.exact(permit[k], v)
    n=p.num(permit['first_number']); expiry=p.num(permit['expiry']);issued=p.num(permit['issued'])
    p.need(n>p.GEN_NUMBER and issued<=p.num(now)<expiry and 0<expiry-issued<=7200)
    p.oid(permit['build'],40); p.oid(permit['genesis_tip_commitment']); p.oid(permit['genesis_ack'])
    p.need(len({p.WORKFLOW,p.GEN_READER_WF,p.num(permit['sealer_workflow']),p.num(permit['delivery_workflow'])})==4)
    scope=p.h([VERSION,'permit',permit]);p.exact(scope,p.oid(digest))
    return scope


def job_done(job, run, name, step, now):
    p.obj(job,'id run_id attempt build name status conclusion started completed steps')
    p.num(job['id']);p.num(job['started']);p.num(job['completed'])
    for k,v in dict(run_id=run['id'],attempt=1,build=run['build'],name=name,
                    status='completed',conclusion='success').items():p.exact(job[k],v)
    p.need(run['created']<=job['started']<=job['completed']<=now)
    p.need(type(job['steps']) is list)
    names=[]
    for s in job['steps']:
        p.obj(s,'name status conclusion');p.need(type(s['name']) is str)
        names.append(s['name'])
    p.need(len(set(names))==len(names))
    p.exact([s for s in job['steps'] if s['name']==step],
            [dict(name=step,status='completed',conclusion='success')])


def one_marker(log, prefix, expected):
    p.need(type(log) is str and len(log)<=2_000_000)
    p.exact([line for line in log.splitlines() if prefix in line],[prefix+expected])


def manifest_identity(manifest, scope, source, ordinal, now):
    p.obj(manifest,'version scope ordinal run number build source parent state_sha256 memory_sha256 stage_sha256 receipt_sha256 known captured')
    for k,v in dict(version=VERSION,scope=scope,ordinal=ordinal,run=source['id'],
                    number=source['number'],build=source['build']).items():p.exact(manifest[k],v)
    for k in ('source','parent'):p.oid(manifest[k],40)
    p.need(manifest['source']!=manifest['parent'])
    for k in ('state_sha256','memory_sha256','stage_sha256','receipt_sha256'):p.oid(manifest[k])
    p.num(manifest['known']);p.num(manifest['captured'])
    p.need(source['created']<=manifest['known']<=manifest['captured']<=source['updated']<=now)
    return p.h([VERSION,'manifest',manifest])


def stage_once(scope, ordinal, number):
    p.need(type(ordinal) is int and 2<=ordinal<=4)
    p.num(number);p.oid(scope)
    return p.h([VERSION,'stage-once',scope,ordinal,number])


def delivery_once(scope, delivery_id):
    p.oid(scope);p.num(delivery_id)
    return p.h([VERSION,'delivery-once',scope])  # exclusive across delivery IDs


def append_once(scope, ordinal, number):
    p.need(type(ordinal) is int and 2<=ordinal<=4)
    p.num(number);p.oid(scope)
    return p.h([VERSION,'append-once',scope,ordinal,number])


def stage_seal(scope, ordinal, source, head, manifest_digest):
    return p.h([VERSION,'stage-seal',scope,ordinal,source['id'],source['number'],source['build'],
                p.oid(head,40),p.oid(manifest_digest)])


def validate_stage(row, permit, scope, number, ordinal, genesis_head, now):
    p.obj(row,'source manifest manifest_digest head stage_parent stage_ref_head stage_reservation seal_commitment writer writer_log writer_marker_ts sealer_run sealer sealer_log sealer_marker_ts')
    source=row['source']
    p.run(source,run_id=p.num(source['id']),number=number,build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=True)
    manifest=row['manifest']; md=manifest_identity(manifest,scope,source,ordinal,now)
    p.need(permit['issued']<=source['created']<=source['updated']<permit['expiry'] and
           0<=now-manifest['captured']<=MAX_STAGE_AGE)
    p.exact(row['manifest_digest'],md)
    p.oid(row['head'],40);p.exact(row['stage_ref_head'],row['head'])
    p.exact(row['stage_parent'],p.oid(genesis_head,40))
    p.need(row['stage_parent']!=row['head'])
    p.exact(row['stage_reservation'],dict(key=stage_once(scope,ordinal,number),target=permit['build']))
    seal=stage_seal(scope,ordinal,source,row['head'],md)
    # The completed separate read-only job's exact canonical log is the
    # external seal, never a mutable repository tag. The public reservation
    # remains a distinct exclusive ref, not a seal authority.
    p.exact(row['seal_commitment'],seal)
    writer=row['writer']; sealer=row['sealer']
    job_done(writer,source,'paper',STAGE_STEP,now)
    persist='Persist only after a successful, explicitly requested cycle'
    p.exact([s for s in writer['steps'] if s['name']==persist],
            [dict(name=persist,status='completed',conclusion='success')])
    names=[step['name'] for step in writer['steps']]
    p.need(names.index(persist)<names.index(STAGE_STEP))
    seal_run=row['sealer_run'];p.obj(seal_run,'run trigger_source_id trigger_source_number')
    sr=seal_run['run'];p.run(sr,run_id=p.num(sr['id']),number=p.num(sr['number']),build=permit['build'],
          workflow=permit['sealer_workflow'],path=SEAL_PATH,completed=True,event='workflow_run')
    p.exact(seal_run['trigger_source_id'],source['id']);p.exact(seal_run['trigger_source_number'],source['number'])
    job_done(sealer,sr,'stage_seal',SEAL_STEP,now)
    p.need(source['id']!=sr['id'] and writer['id']!=sealer['id'] and
           writer['started']<=manifest['captured']<=writer['completed']<=source['updated']
           <=sr['created']<=sealer['started']<=sealer['completed']<=sr['updated']<=now)
    p.need(writer['started']<=p.num(row['writer_marker_ts'])<=writer['completed'] and
           sealer['started']<=p.num(row['sealer_marker_ts'])<=sealer['completed'])
    one_marker(row['writer_log'],STAGE_MARK,seal)
    one_marker(row['sealer_log'],SEAL_MARK,seal)
    return seal


def stage_pointer(stage):
    # Canonical journal receipt bytes are a pointer, not a fabricated outcome or
    # a second copy of the native economic payload. The host must read these
    # exact bytes from the journal and independently resolve the sealed stage.
    m=stage['manifest']
    return dict(version=VERSION,scope=m['scope'],ordinal=m['ordinal'],source_run=m['run'],
                source_number=m['number'],source_build=m['build'],source_commit=m['source'],
                stage_head=stage['head'],stage_parent=stage['stage_parent'],
                stage_manifest_sha256=stage['manifest_digest'],stage_sha256=m['stage_sha256'],
                stage_receipt_sha256=m['receipt_sha256'],stage_seal=stage['seal_commitment'])


def pointer_digest(stage):
    # Exactly SHA-256(canonical UTF-8 JSON bytes), no compression or hidden salt.
    return p.h(stage_pointer(stage))


def ack_value(scope, delivery_id, previous_ack, stage, tip, verifier_job):
    return p.h([VERSION,'ack',scope,p.num(delivery_id),p.oid(previous_ack),
                stage['seal_commitment'],p.tip_commitment(tip),p.num(verifier_job)])


def ack_line(scope, delivery_id, previous_ack, stage, tip, verifier_job):
    return ACK+p.enc(dict(scope=scope,delivery=delivery_id,previous=previous_ack,
                    current=ack_value(scope,delivery_id,previous_ack,stage,tip,verifier_job),
                    ordinal=tip['ordinal'],source_run=tip['source_run'],source_number=tip['source_number'],
                    source_build=tip['build'],stage_commitment=stage['seal_commitment'],
                    head_commitment=p.tip_commitment(tip),verifier_job=verifier_job))


def writer_digest(scope, delivery_id, previous_ack, stage, tip, writer_job):
    return p.h([VERSION,'append',scope,p.num(delivery_id),p.oid(previous_ack),
                stage['seal_commitment'],p.tip_commitment(tip),p.num(writer_job)])


def _plan(permit, digest, genesis, stages, delivery, delivery_reservation, history, current_job,
         current_tip, existing_append_refs, observed, now, *, _prepare=False, _pending=None):
    """Check exact 3 immutable source stages and strict ACK-before-next-append.

    Source captures can predate prior journal ACK. All source jobs are already
    completed before this single delivery run. A previous verifier is a distinct
    completed read-only job whose actual log was independently retrieved; a
    workflow 'needs' or output alone is never acceptable. Source seals are completed separate
    workflow_run jobs outside the ordinary source concurrency group. A future host must
    additionally enforce complete provider listings and the fixed six-job DAG.
    """
    scope=permit_scope(permit,digest,now)
    p.need(0<=now-p.num(observed)<=60)
    p.obj(genesis,'source reader job tip observed ancestry')
    t=p.tip(genesis['tip'])
    p.exact(p.tip_commitment(t),permit['genesis_tip_commitment'])
    for k,v in dict(source=p.GEN_SOURCE,source_run=p.GEN_RUN,source_number=p.GEN_NUMBER,
                    build=p.GEN_BUILD,ordinal=1).items():p.exact(t[k],v)
    p.run(genesis['source'],run_id=p.GEN_RUN,number=p.GEN_NUMBER,build=p.GEN_BUILD,
          workflow=p.WORKFLOW,path=p.PATH,completed=True)
    rd=genesis['reader']
    p.run(rd,run_id=p.GEN_READER,number=p.num(rd['number']),build=p.GEN_BUILD,
          workflow=p.GEN_READER_WF,path=p.GEN_READER_PATH,completed=True)
    p.check_job(genesis['job'],rd,step=p.GEN_STEP,job_id=p.GEN_READER_JOB)
    p.need(genesis['source']['updated']<=rd['created']<=rd['updated']<=now)
    p.need(0<=now-p.num(genesis['observed'])<=600)
    prev_ack=p.oid(permit['genesis_ack'])
    p.need(type(stages) is list and len(stages)==3)
    seen_runs={p.GEN_RUN,p.GEN_READER}; seen_jobs={p.GEN_READER_JOB}
    seen_heads={t['head']};seen_sources={t['source']};seen_seals=set();seen_stage_digests=set();seen_receipt_digests={t['receipt']}
    last_source=t['source'];last_end=rd['updated'];seal_end=0;seen_sealer_numbers=set()
    for i,row in enumerate(stages):
        ordinal=i+2; number=permit['first_number']+i
        seal=validate_stage(row,permit,scope,number,ordinal,t['head'],now)
        s=row['source']; m=row['manifest']; sr=row['sealer_run']['run']
        p.need(sr['id'] not in seen_runs and sr['id']!=s['id'] and sr['number'] not in seen_sealer_numbers)
        seen_sealer_numbers.add(sr['number']);seen_runs.add(sr['id']);seal_end=max(seal_end,sr['updated'])
        p.need(s['id'] not in seen_runs and row['head'] not in seen_heads and
               m['source'] not in seen_sources and seal not in seen_seals and
               m['stage_sha256'] not in seen_stage_digests and m['receipt_sha256'] not in seen_receipt_digests)
        seen_stage_digests.add(m['stage_sha256']);seen_receipt_digests.add(m['receipt_sha256'])
        for job in (row['writer'],row['sealer']):
            p.need(job['id'] not in seen_jobs);seen_jobs.add(job['id'])
        seen_runs.add(s['id']); seen_heads.add(row['head']);seen_sources.add(m['source']);seen_seals.add(seal)
        if i:
            p.exact(m['parent'],last_source)
            previous_stage=stages[i-1];previous_manifest=previous_stage['manifest']
            p.need(s['created']>previous_stage['source']['created'] and s['updated']>=last_end and
                   previous_manifest['known']<m['known'] and previous_manifest['captured']<m['captured'] and
                   previous_stage['writer']['completed']<=row['writer']['started'])
        else:
            # First source may have an explicitly UNKNOWN historical gap.
            a=genesis['ancestry'];p.obj(a,'base head merge_base behind ahead gap')
            p.exact(a['base'],t['source']);p.exact(a['head'],m['parent'])
            p.exact(a['merge_base'],t['source']);p.exact(a['behind'],0)
            p.need(type(a['ahead']) is int and a['ahead']>=0)
            p.exact(a['gap'],'UNKNOWN' if a['ahead'] else 'NONE')
            p.need((a['head']!=a['base'])==(a['ahead']>0))
            p.need(rd['updated']<=s['created'])
        last_source=m['source'];last_end=s['updated']
    # Provider-authenticated workflow_run identity + exact terminal trigger source.
    p.obj(delivery,'run trigger_sealer_id trigger_source_id trigger_source_number')
    r=delivery['run']
    p.run(r,run_id=p.num(r['id']),number=p.num(r['number']),build=permit['build'],
          workflow=permit['delivery_workflow'],path=DELIVERY_PATH,completed=False,event='workflow_run')
    p.need(r['id'] not in seen_runs and max(last_end,seal_end)<=r['created']<=r['updated']<=now)
    p.exact(delivery['trigger_sealer_id'],stages[-1]['sealer_run']['run']['id'])
    p.exact(delivery['trigger_source_id'],stages[-1]['source']['id'])
    p.exact(delivery['trigger_source_number'],permit['first_number']+2)
    # Stage scope is separate. Delivery exclusive reservation must be independently
    # read back; a later host binds it to this exact delivery run in its ref/body.
    p.need(type(_prepare) is bool and type(history) is list and len(history)<3)
    if _prepare:
        # Read-only first proposal checks ALL evidence before create-only
        # delivery reservation. It can never authorize an append.
        p.need(not history and _pending is None and delivery_reservation is None)
    else:
        p.obj(delivery_reservation,'key run build')
        p.exact(delivery_reservation,dict(key=delivery_once(scope,r['id']),run=r['id'],build=r['build']))
    p.need(type(existing_append_refs) is list and len(existing_append_refs)==len(history)+(_pending is not None))
    seen_control={t['control']};seen_receipt={t['receipt']};last_end=r['created']
    for i,row in enumerate(history):
        ordinal=i+2; stage=stages[i]; m=stage['manifest']; src=stage['source']
        p.obj(row,'tip parent parent_control parent_receipt writer writer_log writer_marker_ts verifier verifier_log verifier_marker_ts')
        for k,v in dict(parent=t['head'],parent_control=t['control'],parent_receipt=t['receipt']).items():p.exact(row[k],v)
        new=p.tip(row['tip'])
        for k,v in dict(source=m['source'],source_run=src['id'],source_number=src['number'],
                        build=permit['build'],ordinal=ordinal).items():p.exact(new[k],v)
        p.exact(new['receipt'],pointer_digest(stage))
        p.need(new['head'] not in seen_heads and new['control'] not in seen_control and new['receipt'] not in seen_receipt)
        seen_heads.add(new['head']);seen_control.add(new['control']);seen_receipt.add(new['receipt'])
        w=row['writer'];v=row['verifier']
        job_done(w,r,'write'+str(ordinal),APPEND_STEP,now)
        job_done(v,r,'verify'+str(ordinal),VERIFY_STEP,now)
        p.need(last_end<=w['started']<=w['completed']<=v['started']<=v['completed']<=now)
        for j in (w,v):
            p.need(j['id'] not in seen_jobs);seen_jobs.add(j['id'])
        p.need(w['started']<=p.num(row['writer_marker_ts'])<=w['completed'] and
               v['started']<=p.num(row['verifier_marker_ts'])<=v['completed'])
        one_marker(row['writer_log'],WRITER_MARK,writer_digest(scope,r['id'],prev_ack,stage,new,w['id']))
        expected=ack_line(scope,r['id'],prev_ack,stage,new,v['id'])
        one_marker(row['verifier_log'],ACK,expected.removeprefix(ACK))
        p.exact(existing_append_refs[i],dict(key=append_once(scope,ordinal,src['number']),parent=t['head']))
        prev_ack=ack_value(scope,r['id'],prev_ack,stage,new,v['id']);t=new;last_end=v['completed']
    if _pending is not None:
        # Independent verifier checks the just-completed writer before it emits
        # ACK. No completed verifier history can be invented for the current
        # ordinal, especially the final ordinal 4.
        ordinal=len(history)+2;stage=stages[len(history)];m=stage['manifest'];src=stage['source']
        row=_pending;p.obj(row,'tip parent parent_control parent_receipt writer writer_log writer_marker_ts')
        for k,v in dict(parent=t['head'],parent_control=t['control'],parent_receipt=t['receipt']).items():p.exact(row[k],v)
        new=p.tip(row['tip'])
        for k,v in dict(source=m['source'],source_run=src['id'],source_number=src['number'],
                        build=permit['build'],ordinal=ordinal).items():p.exact(new[k],v)
        p.exact(new['receipt'],pointer_digest(stage))
        p.need(new['head'] not in seen_heads and new['control'] not in seen_control and new['receipt'] not in seen_receipt)
        w=row['writer'];job_done(w,r,'write'+str(ordinal),APPEND_STEP,now)
        p.need(w['id'] not in seen_jobs and last_end<=w['started']<=w['completed']<=now)
        p.need(w['started']<=p.num(row['writer_marker_ts'])<=w['completed'])
        one_marker(row['writer_log'],WRITER_MARK,writer_digest(scope,r['id'],prev_ack,stage,new,w['id']))
        p.exact(existing_append_refs[-1],dict(key=append_once(scope,ordinal,src['number']),parent=t['head']))
        p.exact(p.tip(current_tip),new)
        p.obj(current_job,'id run_id attempt build name status conclusion started')
        p.num(current_job['id']);p.num(current_job['started'])
        for k,v in dict(run_id=r['id'],attempt=1,build=r['build'],name='verify'+str(ordinal),
                        status='in_progress',conclusion=None).items():p.exact(current_job[k],v)
        p.need(current_job['id'] not in seen_jobs and current_job['id']!=w['id'] and
               w['completed']<=current_job['started']<=now)
        return ack_line(scope,r['id'],prev_ack,stage,new,current_job['id'])
    p.exact(p.tip(current_tip),t)
    # Current writer job metadata must be independently read, not self-asserted
    # workflow outputs. Any attempted reservation without completed ACK is HOLD.
    ordinal=len(history)+2;stage=stages[len(history)]
    p.obj(current_job,'id run_id attempt build name status conclusion started')
    p.num(current_job['id']);p.num(current_job['started'])
    for k,v in dict(run_id=r['id'],attempt=1,build=r['build'],name='write'+str(ordinal),
                    status='in_progress',conclusion=None).items():p.exact(current_job[k],v)
    p.need(current_job['id'] not in seen_jobs and last_end<=current_job['started']<=now)
    return dict(scope=scope,ordinal=ordinal,source_run=stage['source']['id'],
                source_number=stage['source']['number'],source=stage['manifest']['source'],
                stage_head=stage['head'],stage_seal=stage['seal_commitment'],receipt_sha256=pointer_digest(stage),
                expected_head=t['head'],expected_control=t['control'],expected_receipt=t['receipt'],
                previous_ack=prev_ack,reservation=append_once(scope,ordinal,stage['source']['number']),
                expiry=permit['expiry'])


def plan(*args, **kwargs):
    # No raw malformed data or exception text survives the pure gate boundary.
    try:
        p.need(not any(k.startswith('_') for k in kwargs))
        return _plan(*args, **kwargs)
    except Exception:raise p.Hold('HOLD_CANDIDATE_STAGED_V1_NO_RETRY') from None


def prepare_plan(*args, **kwargs):
    # This proposal is never a writer permit. Host must subsequently consume
    # a fresh exclusive delivery reservation and independently call plan().
    try:
        p.need(not any(k.startswith('_') for k in kwargs))
        return _plan(*args, **kwargs, _prepare=True)
    except Exception:raise p.Hold('HOLD_STAGED_DELIVERY_PREPARE_NO_RETRY') from None


def verify_plan(*args, pending, **kwargs):
    # Only independently acquired completed writer proof and current verifier
    # runtime identity may yield the canonical opaque ACK; no writes.
    try:
        p.need(not any(k.startswith('_') for k in kwargs) and type(pending) is dict)
        return _plan(*args, **kwargs, _pending=pending)
    except Exception:raise p.Hold('HOLD_STAGED_DELIVERY_VERIFY_NO_RETRY') from None
