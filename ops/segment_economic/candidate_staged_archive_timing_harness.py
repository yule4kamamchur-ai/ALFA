"""OFF-only archived-stage read timing harness; never a delivery entrypoint.
No scanner, write token, reservation, nonce, append, CAS, ACK, rearm or old-scope
adoption. No CLI or workflow wiring. A secure existing reviewed read-only lane
must supply the already authenticated historical witness and original reader.
The result is *partial runner timing*, never a full 65s delivery proof.
"""
from __future__ import annotations
import time,os
from threading import Lock
from collections import defaultdict

# An eventual independently reviewed provider reader must bind exact current
# control-plane values to the authorized repository/build; caller/env absence
# is not evidence of OFF. An isolated adapter may prove a sampled protected job context only.
OFF_REPO_FLAGS=('ALFA_STAGED_PREFILTER','ALFA_CANDIDATE_AUTO_PREFILTER','ALFA_CANDIDATE_AUTO_ENABLED','ALFA_CANDIDATE_BOUNDED_MODE','ALFA_STAGED_MODE')
# CANDIDATE_ONLY_CAPTURE is a per-run derived env, NOT a settings variable.
# Require zero active source runs as well as explicit staging/economic OFF.
OFF_ENV_FLAGS=OFF_REPO_FLAGS
CONTROL_DISABLED=dict.fromkeys(OFF_REPO_FLAGS,'false')|{'ALFA_SHADOW_ECONOMIC_MODE':'OFF','ALFA_CANDIDATE_ONLY_APPROVED_BUILD':'OFF'}
ARCHIVE_SCOPE='0bd6598e8583c53f581c649b55dcb2809687ec823d1b077f78340ca5e0b88d7d'
ARCHIVE_BUILD='188c83b2f66755f272df22296170c0607937f6d7'
ARCHIVE_FIRST=3121
ARCHIVE_ISSUED=1798119650
ARCHIVE_EXPIRY=1798122950
ARCHIVE_WORKFLOWS=(461041859,466731598,466731597)
ARCHIVE_RUNS=((51599503082,51599726330),(51599811216,51600083523),(51600171203,51600397481))
FORBIDDEN_CREDS=('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN','GITHUB_TOKEN','GITHUB_PAT',
    'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY',
    'ALFA_SHADOW_SINK_TOKEN','ALFA_SHADOW_SINK_WRITE_TOKEN','ALFA_SHADOW_APP_TOKEN','ALFA_SHADOW_WRITER_TOKEN',
    'ALFA_SHADOW_WRITE_TOKEN','TARGET10_CUSTODY_APP_PRIVATE_KEY','ALFA_CUSTODY_APP_PRIVATE_KEY')

def require_authoritative_off(read_control_plane,environment,now):
    # The callback must be a separately audited official authenticated read-only
    # provider adapter, never local flags/caller JSON. Missing evidence intentionally HOLDs. This is a sampled read-only
    # context, never an atomic exclusion or live-scope authorization.
    if not callable(read_control_plane):raise RuntimeError('CONTROL_PLANE_AUTHORITY_UNAVAILABLE')
    snap=read_control_plane();received_ms=int(time.time()*1000)
    if (type(snap) is not dict or set(snap)!={'source','repository_id','protected_main_sha','observed_ms','repo_flags','protected_flags','active_other_workflow_runs','scope_authority'} or
        snap['source']!='OFFICIAL_AUTHENTICATED_CONTROL_PLANE' or snap['repository_id']!=1503999681 or
        snap['protected_main_sha']!=environment.get('GITHUB_SHA') or type(snap['observed_ms']) is not int or not now<=snap['observed_ms']<=received_ms or received_ms-snap['observed_ms']>10000 or received_ms-now>10000 or
        snap['repo_flags']!=CONTROL_DISABLED or snap['protected_flags']!=CONTROL_DISABLED or
        type(snap['active_other_workflow_runs']) is not int or snap['active_other_workflow_runs']!=0 or
        snap['scope_authority']!='SAMPLED_PROTECTED_JOB_CONTEXT'):
        raise RuntimeError('CONTROL_PLANE_OFF_UNPROVEN')
    return None

# The only timed concurrent block is the exact six GETs per existing stage_fresh,
# flattened to 18 with the already audited bound of four. No mutable history,
# delivery identity, reservation, writer or CAS is used in this archive harness.
def timed_stage_fresh_wave(*,checks,read_barrier,deadline_ok,clock=time.monotonic):
    if len(checks)!=18:raise ValueError('TIMING_ROSTER')
    lock=Lock();durations=[];active=peak=0
    def wrap(i,check):
        def call():
            nonlocal active,peak
            if not deadline_ok():raise RuntimeError('TIMING_DEADLINE')
            start=clock()
            with lock:
                active+=1;peak=max(peak,active)
            try:
                result=check()
                if not deadline_ok():raise RuntimeError('TIMING_DEADLINE')
                return result
            finally:
                duration=max(0,round((clock()-start)*1000,3))
                with lock:
                    durations.append((i,duration));active-=1
        return call
    start=clock()
    read_barrier(wrap(i,check) for i,check in enumerate(checks))
    elapsed=max(0,round((clock()-start)*1000,3))
    if not deadline_ok() or active or peak>4 or len(durations)!=18 or sorted(i for i,_ in durations)!=list(range(18)):
        raise RuntimeError('TIMING_COVERAGE')
    # Replay only the observed individual durations under the former grouping;
    # it is an approximation, *not* measured old wall time/guarantee.
    vals=dict(durations);modeled=0.
    for i in range(0,18,6):
        lanes=[0.]*4
        for j in range(i,i+6):
            k=min(range(4),key=lambda k:lanes[k]);lanes[k]+=vals[j]
        modeled+=max(lanes)
    return dict(requests=18,max_concurrency=peak,wall_ms=elapsed,
                service_ms=round(sum(vals.values()),3),
                modeled_former_grouping_same_durations_ms=round(modeled,3),
                model_is_not_measured_old_wall=True)

def measure_archived_stage_fresh_only(*,genesis,g,pin,verify_old,env,read_control_plane=None):
    """Archive selector is exact past independently audited run/scope hashes.
    Reconstruct old canonical permit identity from original verified genesis and
    protected ACK, requiring exact pinned hash; read authentic bytes and old seal
    logs exactly once. Never use expired identity as an authorization. No live
    permit_scope, stage capture, collect/delivery identity or mutation.
    """
    import candidate_only_verify as cv
    import candidate_only_host as h
    import candidate_bounded_reader as b
    import candidate_bounded_pilot as p
    import candidate_staged_pilot as s
    import candidate_staged_source as st
    import candidate_staged_delivery as delivery
    import candidate_staged_adapter as ad
    import ordinary_source as src

    started=time.monotonic();phase='LANE_GUARD'
    try:
        # Reuse the existing protected read-only guard exactly; no environment spoof.
        cv.verify_lane(env)
        p.need(not any(env.get(k) or os.environ.get(k) for k in FORBIDDEN_CREDS))
        p.need(type(env.get('PUBLIC_SOURCE_READ_TOKEN')) is str and type(env.get('PRIVATE_WITNESS_TOKEN')) is str and
               env['PUBLIC_SOURCE_READ_TOKEN']!=env['PRIVATE_WITNESS_TOKEN'])
        # Local absence is never sufficient. Require separately authenticated
        # official repo/protected controls explicitly OFF, no other observed nonterminal runs,
        # and version-bound protected expired permit snapshot.
        phase='CONTROL_SNAPSHOT'
        require_authoritative_off(read_control_plane,env,int(time.time()*1000))
        phase='ARCHIVE_READER'
        p.need(env.get(ad.MODE)!='true' and env.get('ALFA_CANDIDATE_ONLY_CAPTURE')!='true' and
            env.get('ALFA_SHADOW_ECONOMIC_MODE') not in ('PILOT_3','CONTINUOUS'))
        p.exact(g.s.repository_id,h.f.OLD_REPO);p.exact(g.s.repository_id,pin.repository_id)
        p.exact(g.s.installation_id,int(env['WITNESS_INSTALLATION_ID']));p.exact(g.s.installation_id,pin.installation_id)
        p.exact(g.s.actor_id,pin.actor_id)
        p.need(callable(verify_old) and g.clock()<g.deadline)
        h.check_old(pin,verify_old());p.need(g.clock()<g.deadline)
        public=b.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        scope=p.oid(ARCHIVE_SCOPE)
        p.tip(genesis['tip'])
        permit=dict(version=s.VERSION,repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,
                    build=ARCHIVE_BUILD,owner=p.OWNER,attempt=1,first_number=ARCHIVE_FIRST,
                    issued=ARCHIVE_ISSUED,expiry=ARCHIVE_EXPIRY,genesis_tip_commitment=p.tip_commitment(genesis['tip']),
                    genesis_ack=p.oid(env['ALFA_CANDIDATE_ONLY_ACK']),sealer_workflow=ARCHIVE_WORKFLOWS[1],
                    sealer_path=s.SEAL_PATH,delivery_workflow=ARCHIVE_WORKFLOWS[2],delivery_path=s.DELIVERY_PATH)
        p.obj(permit,'version repo workflow path build owner attempt first_number issued expiry genesis_tip_commitment genesis_ack sealer_workflow sealer_path delivery_workflow delivery_path')
        for k,v in dict(version=s.VERSION,repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,owner=p.OWNER,attempt=1,
                        sealer_path=s.SEAL_PATH,delivery_path=s.DELIVERY_PATH).items():p.exact(permit[k],v)
        # Bind only the archived permit's identity, explicitly require expired.
        # Never revive it or reset clocks; current readiness stays HOLD.
        now=int(time.time());p.need(p.num(permit['issued'])<p.num(permit['expiry'])<=now)
        p.exact(scope,p.h([s.VERSION,'permit',permit]))
        p.oid(permit['build'],40);origin=p.oid(genesis['tip']['head'],40)
        items=[];evidence=[];material_started=time.monotonic()
        for ordinal,(source_id,sealer_id) in enumerate(ARCHIVE_RUNS,2):
            p.need(g.clock()<g.deadline)
            source=public.run(source_id);sr=public.run(sealer_id)
            sealer=dict(run=sr,trigger_source_id=source_id,trigger_source_number=permit['first_number']+ordinal-2)
            n=permit['first_number']+ordinal-2
            p.run(source,run_id=p.num(source['id']),number=n,build=permit['build'],workflow=p.WORKFLOW,path=p.PATH,completed=True)
            p.run(sr,run_id=p.num(sr['id']),number=p.num(sr['number']),build=permit['build'],
                  workflow=permit['sealer_workflow'],path=s.SEAL_PATH,completed=True,event='workflow_run')
            p.exact(public.run(source['id']),source);p.exact(public.run(sr['id']),sr)
            p.exact(delivery.sealer_identity(public,permit,sr),(source['id'],n))
            p.exact(sealer['trigger_source_id'],source['id']);p.exact(sealer['trigger_source_number'],n)
            pub,priv,ref=st.stage_refs(scope,ordinal,n)
            pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
            p.exact(cv.ref(h.PUB,pub,pubtok),permit['build'])
            p.exact(cv.ref(h.PRIVATE,priv,rd),origin)
            head=p.oid(cv.ref(h.PRIVATE,ref,rd),40)
            m,rec,_=st.read_stage(g,head,origin,scope,ordinal)
            md=s.manifest_identity(m,scope,source,ordinal,now)
            seal=s.stage_seal(scope,ordinal,source,head,md)
            p.need(permit['issued']<=source['created']<=source['updated']<=sr['created']<=sr['updated']<permit['expiry'])
            # Live stage-age validity is deliberately NOT claimed for this old archive.
            item=(source,sealer,ordinal,pub,priv,ref,head,m,rec,md,seal)
            # Actual archived bytes + public source + prior independent writer/seal
            # commitments are re-authenticated by the existing read-only primitives.
            observed=delivery.stage_public(cv,{k:v for k,v in env.items() if k not in ('PRIVATE_WITNESS_TOKEN','ALFA_CONTROL_READ_TOKEN')},public,item,now,material=True)
            # stage_public checks exact independently matched writer and sealer logs
            # and full source bytes; no invented prior witness or duplicated material read.
            items.append(item);evidence.append(observed)
        p.need(g.clock()<g.deadline)
        material_ms=max(0,round((time.monotonic()-material_started)*1000,3))
        # Exact predicates and fresh expected values from stage_fresh; no read cache.
        checks=[]
        for item,row in zip(items,evidence):
            source,sealer,ordinal,pub,priv,ref,head,_,_,_,_=item
            job=row[3];sr=sealer['run'];pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
            checks.extend((
                lambda pub=pub:p.exact(cv.ref(h.PUB,pub,pubtok),permit['build']),
                lambda priv=priv:p.exact(cv.ref(h.PRIVATE,priv,rd),origin),
                lambda ref=ref,head=head:p.exact(cv.ref(h.PRIVATE,ref,rd),head),
                lambda source=source:p.exact(public.run(source['id']),source),
                lambda sr=sr:p.exact(public.run(sr['id']),sr),
                lambda job=job:p.exact(public.job(job['id']),job)))
        phase='ARCHIVE_WAVE_OR_DEADLINE'
        wave=timed_stage_fresh_wave(checks=checks,read_barrier=st.read_barrier,
                                    deadline_ok=lambda:g.clock()<g.deadline)
        phase='CONTROL_SNAPSHOT'
        require_authoritative_off(read_control_plane,env,int(time.time()*1000))
        phase='DEADLINE'
        p.need(g.clock()<g.deadline)
        # Counts/clock only: never return, log or persist private rows/refs/bytes.
        return dict(status='ARCHIVED_READ_ONLY_PARTIAL_TIMING',archived_material_checks=3,
                    archived_material_wall_ms=material_ms,stage_fresh_wave=wave,
                    total_wall_ms=max(0,round((time.monotonic()-started)*1000,3)),
                    delivery_not_measured=True,full_chain_65s_proven=False,
                    scope_authority='SAMPLED_PROTECTED_JOB_CONTEXT',scope_not_atomic=True,
                    nonce_or_journal_mutation=False)
    except Exception:
        return dict(status='HOLD_READ_ONLY_BENCHMARK',phase=phase,reason='AUTHORITY_OR_DEADLINE_OR_EXACT_READBACK_UNPROVEN',
                    delivery_not_measured=True,full_chain_65s_proven=False,nonce_or_journal_mutation=False)
