"""OFF-only bounded STAGED_V1 journal delivery host. No CLI/workflow wiring.
Only sealed source pointers are appended, never economic model execution.
Provider data, private bytes and credentials remain in-process. No retries.
"""
import base64,re,stat,time
from pathlib import Path
from types import SimpleNamespace

import candidate_bounded_pilot as p
import candidate_bounded_reader as b
import candidate_staged_pilot as s
import candidate_staged_source as st
import candidate_staged_adapter as ad
import economic_source as e

PREFIX='staged-journal-v1/'


# Fixed diagnostics only: no source IDs, private paths, exception text or bytes.
PHASES=frozenset(('LANE','GENESIS','INITIAL_REOPEN','COLLECT_IDENTITY','STAGE_PRIVATE','STAGE_PUBLIC',
                  'STAGE_FRESH','COLLECT_ANCESTRY','COLLECT_HISTORY','COLLECT_JOB',
                  'PLAN','MUTATION_REOPEN','FRESH_PRE_DELIVERY','DELIVERY_RESERVE',
                  'FRESH_AFTER_DELIVERY','CHECK_ORDINAL_PATH','FRESH_PRE_ORDINAL','ORDINAL_RESERVE',
                  'FRESH_PRE_CAS','CAS','CAS_READBACK','FRESH_POST_CAS','VERIFY_PLAN','VERIFY_FRESH','WRITER_MARKER','ACK'))
class DeliveryPhase:
    def __init__(self):self.phase=None;self.started=None
    def finish(self,status):
        if self.phase is not None:
            p.need(self.phase in PHASES and status in ('DONE','HOLD'))
            elapsed=max(0,int((time.monotonic()-self.started)*1000))
            print('STAGED_DELIVERY_PHASE '+self.phase+' '+status+' elapsed_ms='+str(elapsed),flush=True)
            self.phase=None
    def begin(self,name):
        p.need(name in PHASES);self.finish('DONE')
        self.phase=name;self.started=time.monotonic()

def phase_begin(trace,name):
    if trace is not None:trace.begin(name)


def journal_ref(scope):return 'refs/heads/alfa-staged-journal-'+p.oid(scope)
def delivery_ref(scope):return 'refs/tags/alfa-staged-delivery-once-'+s.delivery_once(scope,1)
def append_refs(scope,ordinal,number):
    key=s.append_once(scope,ordinal,number)
    return ('refs/tags/alfa-staged-append-once-'+key,'refs/tags/alfa-staged-append-private-'+key)


def event_locator(env,public):
    path=Path(env['GITHUB_EVENT_PATH']);info=path.lstat()
    p.need(path.is_absolute() and stat.S_ISREG(info.st_mode) and 0<info.st_size<=512000)
    raw=path.read_bytes();p.exact(len(raw),info.st_size)
    event=b.parse_json(raw);p.exact(event['action'],'completed');p.exact(event['repository']['id'],p.REPO)
    reported=event['workflow_run'];rid=p.num(reported['id']);actual=public.run(rid)
    for k,field in dict(id='id',number='run_number',build='head_sha',workflow='workflow_id',path='path',
          attempt='run_attempt',event='event',branch='head_branch',status='status',conclusion='conclusion').items():
        p.exact(reported[field],actual[k])
    for k,field in (('repo','repository'),('head_repo','head_repository'),('actor','actor')):
        p.exact(reported[field]['id'],actual[k])
    if 'triggering_actor' in reported:p.exact(reported['triggering_actor']['id'],actual['trigger'])
    return actual


def lane(env,role,now):
    p.need(role in ('write','verify'))
    raw=env[ad.PERMIT];p.need(type(raw) is str and 0<len(raw)<=8192)
    permit=b.parse_json(raw);p.exact(raw,p.enc(permit));scope=s.permit_scope(permit,env[ad.DIGEST],now)
    want={'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_run',
          'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':str(p.OWNER),'GITHUB_REPOSITORY':b.REPO,
          'GITHUB_REPOSITORY_ID':str(p.REPO),'GITHUB_REF':'refs/heads/main',
          'GITHUB_WORKFLOW_REF':b.REPO+'/'+s.DELIVERY_PATH+'@refs/heads/main',
          'GITHUB_SHA':permit['build'],'GITHUB_WORKFLOW_SHA':permit['build'],ad.MODE:'true',ad.BUILD:permit['build'],
          'ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID':str(p.GEN_RUN)}
    p.need(all(env.get(k)==v for k,v in want.items()) and bool(env.get('GITHUB_ACTOR')) and
           env['GITHUB_ACTOR']==env.get('GITHUB_TRIGGERING_ACTOR'))
    p.exact(env['ALFA_CANDIDATE_ONLY_ACK'],permit['genesis_ack'])
    p.need(not any(env.get(k)=='true' for k in ('ALFA_CANDIDATE_BOUNDED_MODE','ALFA_CANDIDATE_AUTO_MODE',
                                                'ALFA_CANDIDATE_ONLY_CAPTURE')) and
           env.get('ALFA_SHADOW_ECONOMIC_MODE') not in ('PILOT_3','CONTINUOUS'))
    if role=='verify':p.need(not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID',
                    'GH_TOKEN','GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')))
    j=env['GITHUB_JOB'];p.need(type(j) is str and re.fullmatch(role+'[234]',j) is not None)
    return permit,scope,ad.env_number(env,'GITHUB_RUN_ID'),ad.env_number(env,'GITHUB_RUN_NUMBER'),int(j[-1])


def sealer_identity(public,permit,row):
    raw=public.get('/actions/runs/'+str(row['id']));p.exact(b.normalize_run(raw),row)
    title=raw['display_title'];p.need(type(title) is str)
    match=re.fullmatch(r'ALFA_STAGED_SOURCE_([1-9][0-9]{0,15})_([1-9][0-9]{0,15})',title)
    p.need(match is not None)
    sid=p.num(int(match.group(1)));number=p.num(int(match.group(2)))
    return sid,number


def delivery_identity(env,public,permit,rid,number):
    final=event_locator(env,public)
    p.run(final,run_id=final['id'],number=final['number'],build=permit['build'],
          workflow=permit['sealer_workflow'],path=s.SEAL_PATH,completed=True,event='workflow_run')
    sid,n=sealer_identity(public,permit,final);p.exact(n,permit['first_number']+2)
    own=public.run(rid);p.run(own,run_id=rid,number=number,build=permit['build'],
          workflow=permit['delivery_workflow'],path=s.DELIVERY_PATH,completed=False,event='workflow_run')
    raw=public.get('/actions/runs/'+str(rid));p.exact(b.normalize_run(raw),own)
    p.exact(raw['display_title'],'ALFA_STAGED_DELIVERY_'+str(final['id'])+'_ALFA_STAGED_SOURCE_'+str(sid)+'_'+str(n))
    p.need(final['updated']<=own['created']<=own['updated'])
    # A duplicate matching delivery trigger (queued/failed/completed alike) is
    # terminal, never select the preferred successful run.
    title='ALFA_STAGED_DELIVERY_'+str(final['id'])+'_ALFA_STAGED_SOURCE_'+str(sid)+'_'+str(n);matches=[]
    for row in public.listing(permit['delivery_workflow'],permit['issued']):
        details=public.get('/actions/runs/'+str(row['id']));p.exact(b.normalize_run(details),row)
        if details['display_title']==title:matches.append(row)
    p.exact(matches,[own])
    return dict(run=own,trigger_sealer_id=final['id'],trigger_source_id=sid,trigger_source_number=n)


def source_sealer_pairs(public,permit):
    listing=public.listing(p.WORKFLOW,permit['issued'])
    source=[];n=permit['first_number']
    for number in range(n,n+3):
        row=public.checked_number(listing,number)[0]
        p.run(row,run_id=row['id'],number=number,build=permit['build'],workflow=p.WORKFLOW,path=p.PATH,completed=True)
        source.append(row)
    known={x['id']:x for x in listing};selected={}
    for seal in public.listing(permit['sealer_workflow'],permit['issued']):
        p.exact(seal['event'],'workflow_run');sid,number=sealer_identity(public,permit,seal)
        actual=known.get(sid)
        if actual is None:actual=public.run(sid)
        for k,v in dict(id=sid,number=number,workflow=p.WORKFLOW,path=p.PATH,repo=p.REPO,head_repo=p.REPO).items():
            p.exact(actual[k],v)
        if n<=number<=n+2:
            p.need(number not in selected)
            p.exact(actual,source[number-n])
            p.run(seal,run_id=seal['id'],number=seal['number'],build=permit['build'],
                  workflow=permit['sealer_workflow'],path=s.SEAL_PATH,completed=True,event='workflow_run')
            selected[number]=dict(run=seal,trigger_source_id=sid,trigger_source_number=number)
    p.exact(set(selected),set(range(n,n+3)))
    return [(row,selected[row['number']]) for row in source]


def complete_job(public,run,name,step,now,*,only=False):
    data=public.get('/actions/runs/'+str(run['id'])+'/attempts/1/jobs?per_page=100')
    p.need(type(data['total_count']) is int and 0<data['total_count']==len(data['jobs'])<=100)
    if only:p.exact(data['total_count'],1)
    found=[b.normalize_job(j) for j in data['jobs'] if j.get('name')==name];p.need(len(found)==1)
    job=found[0];p.exact(public.job(job['id']),job);s.job_done(job,run,name,step,now)
    return job


# Immutable proof reuse only after a complete initial authenticated witness.
# No provider ref/run/job/log/ACK status is cached.
class StageProofStore:
    def __init__(self):self._rows={};self._sealed=False
    def put(self,scope,ordinal,head,origin,source,sealer,m,rec,files,md,seal):
        from copy import deepcopy
        p.need(not self._sealed and ordinal not in self._rows and 2<=ordinal<=4)
        mp,rp=st.paths(scope,ordinal,m['receipt_sha256'])
        p.exact(set(files),{mp,rp})
        mb,rb=files[mp],files[rp]
        p.need(type(mb) is bytes and type(rb) is bytes)
        p.exact(mb,p.enc(m).encode())
        p.exact(b.digest(rb),m['receipt_sha256'])
        self._rows[ordinal]=dict(scope=scope,head=head,origin=origin,source=p.enc(source),
            sealer=p.enc(sealer),manifest=deepcopy(m),receipt=deepcopy(rec),
            manifest_bytes=mb,manifest_hash=b.digest(mb),
            receipt_bytes=rb,receipt_hash=b.digest(rb),parsed_hash=e.digest(e.encoded(rec)),
            manifest_digest=md,seal=seal)
    def seal(self,witness):
        p.need(not self._sealed and set(self._rows)=={2,3,4})
        p.need(type(witness['stages']) is list and len(witness['stages'])==3)
        for ordinal,row in enumerate(witness['stages'],2):
            q=self._rows[ordinal]
            for k,v in dict(scope=witness['digest'],head=row['head'],origin=row['stage_parent'],
                          source=p.enc(row['source']),sealer=p.enc(row['sealer_run']),
                          manifest=row['manifest'],manifest_digest=row['manifest_digest'],
                          seal=row['seal_commitment']).items():p.exact(q[k],v)
        self._sealed=True
    def reuse(self,scope,ordinal,head,origin,source,sealer):
        from copy import deepcopy
        p.need(self._sealed and ordinal in self._rows)
        q=self._rows[ordinal]
        for k,v in dict(scope=scope,head=head,origin=origin,source=p.enc(source),sealer=p.enc(sealer)).items():p.exact(q[k],v)
        m,rec=deepcopy(q['manifest']),deepcopy(q['receipt'])
        p.exact(q['manifest_bytes'],p.enc(m).encode())
        p.exact(b.digest(q['manifest_bytes']),q['manifest_hash'])
        p.exact(b.digest(q['receipt_bytes']),q['receipt_hash'])
        p.exact(q['receipt_hash'],m['receipt_sha256'])
        p.exact(e.digest(e.encoded(rec)),q['parsed_hash'])
        return m,rec,q['manifest_digest'],q['seal']

def delivery_deadline(port,kind):
    # Exact failed predicate only; do not infer deadline from exceptions.
    p.need(kind in ('READER','HOST'))
    if not port.clock()<port.deadline:
        print('STAGED_DELIVERY_GUARD '+kind+'_DEADLINE_EXPIRED',flush=True)
        raise p.Hold('HOLD_STAGED_DELIVERY_DEADLINE')


def stage_private(cv,h,env,g,genesis,permit,scope,source,sealer,now,*,proofs=None):
    # Serial access to the private reader and its authenticated immutable memo.
    n=source['number'];ordinal=n-permit['first_number']+2
    pub,priv,ref=st.stage_refs(scope,ordinal,n);pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
    p.exact(cv.ref(h.PUB,pub,pubtok),permit['build'])
    p.exact(cv.ref(h.PRIVATE,priv,rd),genesis['head'])
    head=p.oid(cv.ref(h.PRIVATE,ref,rd),40)
    delivery_deadline(g,'READER')
    p.need(proofs is None or type(proofs) is StageProofStore)
    if proofs is not None and proofs._sealed:
        m,rec,old_md,old_seal=proofs.reuse(scope,ordinal,head,genesis['head'],source,sealer)
        md=s.manifest_identity(m,scope,source,ordinal,now);seal=s.stage_seal(scope,ordinal,source,head,md)
        p.exact(md,old_md);p.exact(seal,old_seal)
    else:
        m,rec,files=st.read_stage(g,head,genesis['head'],scope,ordinal)
        md=s.manifest_identity(m,scope,source,ordinal,now);seal=s.stage_seal(scope,ordinal,source,head,md)
        if proofs is not None:proofs.put(scope,ordinal,head,genesis['head'],source,sealer,m,rec,files,md,seal)
    delivery_deadline(g,'READER')
    return source,sealer,ordinal,pub,priv,ref,head,m,rec,md,seal

def stage_public(cv,env,public,item,now,*,material):
    # Independent public-only evidence. No private reader/token/memo or writes.
    source,sealer,ordinal,pub,priv,ref,head,m,rec,md,seal=item
    pubtok=env['PUBLIC_SOURCE_READ_TOKEN']
    writer,wl,wt=st.writer_evidence(public,pubtok,source,m,rec,seal,now)
    sr=sealer['run'];job=complete_job(public,sr,'stage_seal',s.SEAL_STEP,now,only=True)
    value,stamp=st.marker_from_log(b.download_log(pubtok,job['id']),s.SEAL_MARK,seal,job)
    if material:
        frame,src=cv.completed_source(SimpleNamespace(run=m['run'],build=m['build']),rec,env)
        p.exact(src,rec['source']);p.exact(frame.source_sha256,e.digest(e.encoded(src)))
        p.exact(e.digest(frame.sealed_bytes),m['stage_sha256']);p.exact(src['bytes_sha256'],m['state_sha256'])
    return writer,wl,wt,job,value,stamp

def stage_fresh(cv,h,env,genesis,public,permit,scope,item,evidence):
    source,sealer,ordinal,pub,priv,ref,head,m,rec,md,seal=item
    writer,wl,wt,job,value,stamp=evidence
    pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN'];sr=sealer['run']
    # Same six exact fresh GETs, all complete before returning a witness.
    st.read_barrier((
        lambda:p.exact(cv.ref(h.PUB,pub,pubtok),permit['build']),
        lambda:p.exact(cv.ref(h.PRIVATE,priv,rd),genesis['head']),
        lambda:p.exact(cv.ref(h.PRIVATE,ref,rd),head),
        lambda:p.exact(public.run(source['id']),source),
        lambda:p.exact(public.run(sr['id']),sr),
        lambda:p.exact(public.job(job['id']),job)))
    return dict(source=source,manifest=m,manifest_digest=md,head=head,stage_parent=genesis['head'],stage_ref_head=head,
        stage_reservation=dict(key=s.stage_once(scope,ordinal,source['number']),target=permit['build']),
        seal_commitment=seal,writer=writer,writer_log=wl,writer_marker_ts=wt,sealer_run=sealer,
        sealer=job,sealer_log=value,sealer_marker_ts=stamp)

def stage_row(cv,h,env,g,pin,genesis,public,permit,scope,source,sealer,now,*,material):
    item=stage_private(cv,h,env,g,genesis,permit,scope,source,sealer,now)
    pubenv={k:v for k,v in env.items() if k!='PRIVATE_WITNESS_TOKEN'}
    evidence=stage_public(cv,pubenv,public,item,now,material=material)
    return stage_fresh(cv,h,env,genesis,public,permit,scope,item,evidence)

def all_stages(cv,h,env,g,pin,genesis,public,permit,scope,now,*,material,trace=None,proofs=None):
    pairs=source_sealer_pairs(public,permit);p.need(len(pairs)==3)
    phase_begin(trace,'STAGE_PRIVATE')
    p.need(proofs is None or (type(proofs) is StageProofStore and proofs._sealed is (not material)))
    if proofs is None:
        items=[stage_private(cv,h,env,g,genesis,permit,scope,source,sealer,now) for source,sealer in pairs]
    else:
        items=[stage_private(cv,h,env,g,genesis,permit,scope,source,sealer,now,proofs=proofs) for source,sealer in pairs]
    phase_begin(trace,'STAGE_PUBLIC')
    pubenv={k:v for k,v in env.items() if k!='PRIVATE_WITNESS_TOKEN'}
    evidence=st.read_barrier(lambda item=item:stage_public(cv,pubenv,public,item,now,material=material)
                             for item in items)
    phase_begin(trace,'STAGE_FRESH')
    return [stage_fresh(cv,h,env,genesis,public,permit,scope,item,row) for item,row in zip(items,evidence)]

def paths(scope,ordinal,pointer_hash):
    p.oid(scope);p.oid(pointer_hash);p.need(type(ordinal) is int and 2<=ordinal<=4)
    base=PREFIX+scope+'/ordinal-'+str(ordinal)+'/'
    return base+'control.json',base+'pointer-'+pointer_hash+'.json'


def journal_files(plan,stage,delivery_id):
    pointer=p.enc(s.stage_pointer(stage)).encode();rh=b.digest(pointer);p.exact(rh,plan['receipt_sha256'])
    cp,rp=paths(plan['scope'],plan['ordinal'],rh)
    control=dict(version=s.VERSION,scope=plan['scope'],delivery=p.num(delivery_id),ordinal=plan['ordinal'],
         expected_parent=plan['expected_head'],parent_control_sha256=plan['expected_control'],
         parent_receipt_sha256=plan['expected_receipt'],previous_ack=plan['previous_ack'],
         source_run=plan['source_run'],source_number=plan['source_number'],source_build=stage['source']['build'],
         source_commit=plan['source'],stage_seal=plan['stage_seal'],receipt=rp,receipt_sha256=rh,receipt_git_blob=b.blob(pointer))
    return {cp:p.enc(control).encode(),rp:pointer}


def read_journal(g,head,scope,ordinal,stage,delivery_id):
    p.need(g.clock()<g.deadline);p.oid(head,40)
    parent,diff=g.commit_info(head);p.oid(parent,40);p.need(parent!=head)
    p.need(type(diff) is list and len(diff)==2 and all(d.get('status')=='added' for d in diff))
    cp,rp=paths(scope,ordinal,s.pointer_digest(stage))
    co,cb=g._read_checked_leaf(head,cp,False);p.exact(co,b.blob(cb))
    ctrl=b.parse_json(cb);p.exact(cb,p.enc(ctrl).encode())
    p.obj(ctrl,'version scope delivery ordinal expected_parent parent_control_sha256 parent_receipt_sha256 previous_ack source_run source_number source_build source_commit stage_seal receipt receipt_sha256 receipt_git_blob')
    for k,v in dict(version=s.VERSION,scope=scope,delivery=delivery_id,ordinal=ordinal,expected_parent=parent,
      source_run=stage['source']['id'],source_number=stage['source']['number'],source_build=stage['source']['build'],
      source_commit=stage['manifest']['source'],stage_seal=stage['seal_commitment'],receipt=rp,
      receipt_sha256=s.pointer_digest(stage)).items():p.exact(ctrl[k],v)
    for k in ('parent_control_sha256','parent_receipt_sha256','previous_ack'):p.oid(ctrl[k])
    ro,rb=g._read_checked_leaf(head,rp,False);p.exact(ro,b.blob(rb));p.exact(ro,ctrl['receipt_git_blob'])
    p.exact(rb,p.enc(s.stage_pointer(stage)).encode());p.exact(b.digest(rb),ctrl['receipt_sha256'])
    p.exact({d['filename']:d['sha'] for d in diff},{cp:co,rp:ro})
    tip=p.tip(dict(head=head,control=b.digest(cb),receipt=b.digest(rb),source=ctrl['source_commit'],ordinal=ordinal,
             source_run=ctrl['source_run'],source_number=ctrl['source_number'],build=ctrl['source_build'],anchor=p.BASELINE))
    p.need(g.clock()<g.deadline)
    return tip,parent,ctrl,{cp:cb,rp:rb}


def marker_line(log,prefix,expected,job):
    p.need(type(log) is str and len(log)<=b.MAX_LOG)
    lines=[x for x in log.splitlines() if prefix in x];p.need(len(lines)==1)
    match=re.fullmatch('('+b.STAMP+') '+re.escape(expected),lines[0]);p.need(match is not None)
    stamp=b.utc(match.group(1));p.need(job['started']<=stamp<=job['completed'])
    return expected,stamp


def current_job(public,run,ordinal,role):
    data=public.get('/actions/runs/'+str(run['id'])+'/attempts/1/jobs?per_page=100')
    p.need(type(data['total_count']) is int and 0<data['total_count']==len(data['jobs'])<=6)
    order=['write2','verify2','write3','verify3','write4','verify4'];name=role+str(ordinal)
    rows={j['name']:j for j in data['jobs']};p.need(len(rows)==len(data['jobs']) and set(rows)<=set(order))
    index=order.index(name)
    for i,key in enumerate(order):
        j=rows.get(key)
        if i<=index:p.need(j is not None)
        if j is None:continue
        p.exact(j['run_id'],run['id']);p.exact(j['run_attempt'],1);p.exact(j['head_sha'],run['build'])
        if i<index:p.exact(j['status'],'completed');p.exact(j['conclusion'],'success')
        if i>index:p.need(j['status'] in ('queued','waiting','pending','requested') and j['conclusion'] is None and j.get('started_at') is None)
    def normalize(j):
        p.exact(j['status'],'in_progress');p.exact(j['conclusion'],None)
        return dict(id=p.num(j['id']),run_id=p.num(j['run_id']),attempt=j['run_attempt'],build=j['head_sha'],
                    name=j['name'],status=j['status'],conclusion=j['conclusion'],started=b.utc(j['started_at']))
    j=normalize(rows[name]);p.exact(normalize(public.get('/actions/jobs/'+str(j['id']))),j)
    return j


def read_history(cv,h,env,g,public,permit,scope,genesis,stages,delivery,ordinal,role,now,*,initialized=False,post_head=None,current_reserved=False):
    pub=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN'];run=delivery['run']
    count=ordinal-2+(role=='verify')
    journal_absence_expected=count==0 and not initialized and post_head is None
    head=(cv.optional_ref(h.PRIVATE,journal_ref(scope),rd) if journal_absence_expected else
          cv.ref(h.PRIVATE,journal_ref(scope),rd))
    rev=[];tip=genesis['tip'];origin=tip['head'];actual_head=head
    # Only same one-shot writer after its own branch reserve/CAS may read the
    # prior prefix beneath its exact newly initialized/appended head.
    if post_head is not None:
        p.exact(role,'write');p.exact(head,p.oid(post_head,40))
        _,head,_,_=read_journal(g,post_head,scope,ordinal,stages[ordinal-2],run['id'])
    if count==0:p.exact(head,origin if initialized else None)
    else:
        prior=p.oid(head,40)
        for i in reversed(range(count)):
            row=read_journal(g,prior,scope,i+2,stages[i],run['id']);rev.append(row);prior=row[1]
        p.exact(prior,origin)
    history=[];pending=None;refs=[];ack=permit['genesis_ack']
    for i,(new,parent,ctrl,_) in enumerate(reversed(rev)):
        o=i+2;stage=stages[i];p.exact(parent,tip['head'])
        p.exact(ctrl['parent_control_sha256'],tip['control']);p.exact(ctrl['parent_receipt_sha256'],tip['receipt']);p.exact(ctrl['previous_ack'],ack)
        ptag,itag=append_refs(scope,o,new['source_number'])
        p.exact(cv.ref(h.PUB,ptag,pub),permit['build']);p.exact(cv.ref(h.PRIVATE,itag,rd),parent)
        refs.append(dict(key=s.append_once(scope,o,new['source_number']),parent=parent))
        w=complete_job(public,run,'write'+str(o),s.APPEND_STEP,now)
        wl,wt=st.marker_from_log(b.download_log(pub,w['id']),s.WRITER_MARK,s.writer_digest(scope,run['id'],ack,stage,new,w['id']),w)
        row=dict(tip=new,parent=parent,parent_control=tip['control'],parent_receipt=tip['receipt'],writer=w,writer_log=wl,writer_marker_ts=wt)
        if role=='verify' and o==ordinal:pending=row
        else:
            v=complete_job(public,run,'verify'+str(o),s.VERIFY_STEP,now)
            expected=s.ack_line(scope,run['id'],ack,stage,new,v['id'])
            vl,vt=marker_line(b.download_log(pub,v['id']),s.ACK,expected,v)
            row.update(verifier=v,verifier_log=vl,verifier_marker_ts=vt);history.append(row)
            ack=s.ack_value(scope,run['id'],ack,stage,new,v['id'])
        tip=new
    # No future or unacknowledged reservation may be silently adopted.
    for i in range(count,3):
        a0,a1=append_refs(scope,i+2,stages[i]['source']['number'])
        if role=='write' and i==ordinal-2 and current_reserved:
            p.exact(cv.ref(h.PUB,a0,pub),permit['build']);p.exact(cv.ref(h.PRIVATE,a1,rd),tip['head'])
        else:
            p.exact(cv.optional_ref(h.PUB,a0,pub),None);p.exact(cv.optional_ref(h.PRIVATE,a1,rd),None)
    p.exact(cv.optional_ref(h.PRIVATE,journal_ref(scope),rd) if journal_absence_expected else
            cv.ref(h.PRIVATE,journal_ref(scope),rd),actual_head)
    return history,pending,tip,refs


def collect(cv,h,env,g,pin,genesis,public,permit,scope,rid,number,ordinal,role,*,material,reserved,initialized=False,post_head=None,current_reserved=False,trace=None,proofs=None):
    phase_begin(trace,'COLLECT_IDENTITY')
    now=int(time.time());delivery=delivery_identity(env,public,permit,rid,number)
    stages=all_stages(cv,h,env,g,pin,genesis['tip'],public,permit,scope,now,material=material,trace=trace,proofs=proofs)
    phase_begin(trace,'COLLECT_ANCESTRY')
    # Explicit UNKNOWN prior-source gap; direct ancestry is checked by pure gate.
    first=stages[0]['manifest'];cmp=b.ancestry(genesis['tip']['source'],
          dict(parent=first['parent'],commit=first['source'],run=first['run'],build=first['build']),public)
    a=dict(base=cmp['base'],head=cmp['head'],merge_base=cmp['merge_base'],behind=cmp['behind'],ahead=cmp['ahead'],
           gap='UNKNOWN' if cmp['ahead'] else 'NONE')
    origin={**genesis,'ancestry':a}
    token=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
    p.exact(cv.ref(h.PUB,'refs/heads/main',token),permit['build'])
    p.exact(cv.ref(h.PRIVATE,h.OLD_REF,rd),p.BASELINE);p.exact(cv.ref(h.PRIVATE,pin.ref(),rd),genesis['tip']['head'])
    p.exact(cv.ref(h.PUB,h.public_tag(pin),token),p.GEN_BUILD)
    for tag in pin.tags(p.GEN_SOURCE):p.exact(cv.ref(h.PRIVATE,tag,rd),p.BASELINE)
    if reserved:
        p.exact(cv.ref(h.PUB,delivery_ref(scope),token),permit['build'])
        nonce=dict(key=s.delivery_once(scope,rid),run=rid,build=permit['build'])
    else:
        p.exact(cv.optional_ref(h.PUB,delivery_ref(scope),token),None);nonce=None
    phase_begin(trace,'COLLECT_HISTORY')
    history,pending,tip,refs=read_history(cv,h,env,g,public,permit,scope,origin,stages,delivery,ordinal,role,now,initialized=initialized,post_head=post_head,current_reserved=current_reserved)
    phase_begin(trace,'COLLECT_JOB')
    job=current_job(public,delivery['run'],ordinal,role)
    b.check_original_bytes(g,genesis['tip'],pin,__import__('candidate_only_pilot'))
    delivery_deadline(g,'READER')
    p.need(int(time.time())<permit['expiry'])
    return dict(permit=permit,digest=scope,genesis=origin,stages=stages,delivery=delivery,
                delivery_reservation=nonce,history=history,current_job=job,current_tip=tip,existing_append_refs=refs,
                observed=int(time.time()),now=int(time.time())),pending


def stable_witness(x,y):
    # Exact fresh refs/job/log/source/sealer/private bytes. Only wall observation
    # time and active delivery run updated timestamp can change while same
    # current job is in progress; all identity and status fields remain exact.
    from copy import deepcopy
    a=deepcopy(x);b0=deepcopy(y)
    for row in (a,b0):
        row.pop('observed');row.pop('now')
        row['delivery']['run'].pop('updated')
    p.exact(a,b0)


def append_once(host,h,cv,env,permit,scope,genesis,pin,public,rid,number,ordinal,first_witness,*,trace=None,proofs=None):
    """One protected source-only journal append. Full original proof supplied
    by independently authenticated caller; fresh stage/history/ACK checks before
    reservation and CAS. First writer consumes exclusive delivery ref itself.
    """
    try:
        p.need(not host.started);host.started=True;host.expires=permit['expiry']
        p.need(proofs is None or type(proofs) is StageProofStore and proofs._sealed)
        phase_begin(trace,'PLAN')
        initial=first_witness;first=ordinal==2
        initial_plan=s.prepare_plan(**initial) if first else s.plan(**initial)
        def fresh(reserved,*,initialized=False,post_head=None,current_reserved=False):
            delivery_deadline(host,'HOST')
            host._scope(SimpleNamespace(build=permit['build'],old_head=p.BASELINE))
            h.check_old(pin,host.verify_old())
            p.need(callable(getattr(host,'verify_original',None)));host.verify_original()
            x,pending=collect(cv,h,env,host.reader,pin,genesis,public,permit,scope,rid,number,ordinal,'write',
                              material=False,reserved=reserved,initialized=initialized,post_head=post_head,current_reserved=current_reserved,trace=trace,proofs=proofs)
            p.exact(pending,None)
            if first and reserved and initial['delivery_reservation'] is None:
                baseline={**initial,'delivery_reservation':x['delivery_reservation']}
            else:baseline=initial
            stable_witness(baseline,x)
            plan=s.plan(**x) if reserved else s.prepare_plan(**x)
            p.exact(plan,initial_plan)
            delivery_deadline(host,'HOST')
            return x,plan
        phase_begin(trace,'FRESH_PRE_DELIVERY')
        x,plan=fresh(not first)
        if first:
            # Public tag exclusive by scope, not run identity alone. Only this
            # invocation may adopt its successful create/readback; a new run or
            # retry cannot. Exact later writer/ACK logs bind delivery run ID.
            phase_begin(trace,'DELIVERY_RESERVE')
            delivery_deadline(host,'HOST')
            host._create(h.PUB,delivery_ref(scope),permit['build'],host.pub,host.pub)
            phase_begin(trace,'FRESH_AFTER_DELIVERY')
            x,plan=fresh(True)
        phase_begin(trace,'CHECK_ORDINAL_PATH')
        stage=x['stages'][ordinal-2];files=journal_files(plan,stage,rid)
        ptag,itag=append_refs(scope,ordinal,plan['source_number']);ref=journal_ref(scope);expected=plan['expected_head']
        p.need(host._ref(h.PUB,ptag,host.pub) is None and host._ref(h.PRIVATE,itag,host.r) is None)
        p.exact(host._ref(h.PRIVATE,ref,host.r),None if first else expected)
        for path in files:p.exact(host.reader._read_checked_leaf(expected,path,True),(None,None))
        # Refresh entire witness immediately before ordinal reservation.
        phase_begin(trace,'FRESH_PRE_ORDINAL')
        fresh(True)
        phase_begin(trace,'ORDINAL_RESERVE')
        delivery_deadline(host,'HOST')
        host._create(h.PUB,ptag,permit['build'],host.pub,host.pub)
        host._scope(SimpleNamespace(build=permit['build'],old_head=p.BASELINE));host.verify_original()
        p.exact(host._ref(h.PUB,ptag,host.pub),permit['build'])
        p.exact(host._ref(h.PRIVATE,ref,host.r),None if first else expected)
        p.exact(host._ref(h.PRIVATE,itag,host.r),None)
        delivery_deadline(host,'HOST')
        host._create(h.PRIVATE,itag,expected,host.w,host.r)
        if first:
            delivery_deadline(host,'HOST')
            host._create(h.PRIVATE,ref,expected,host.w,host.r)
        p.exact(host._ref(h.PUB,delivery_ref(scope),host.pub),permit['build'])
        p.exact(host._ref(h.PUB,ptag,host.pub),permit['build'])
        p.exact(host._ref(h.PRIVATE,itag,host.r),expected);p.exact(host._ref(h.PRIVATE,ref,host.r),expected)
        # Revalidate all prior ACK and stage proofs immediately before CAS;
        # only this same invocation can inspect its newly initialized branch.
        phase_begin(trace,'FRESH_PRE_CAS')
        fresh(True,initialized=first,current_reserved=True)
        p.exact(host._ref(h.PUB,delivery_ref(scope),host.pub),permit['build'])
        p.exact(host._ref(h.PUB,ptag,host.pub),permit['build'])
        p.exact(host._ref(h.PRIVATE,itag,host.r),expected);p.exact(host._ref(h.PRIVATE,ref,host.r),expected)
        mid=p.h([s.VERSION,'APPEND_CAS',scope,rid,ordinal,expected,plan['stage_seal'],
                 [b.digest(files[k]) for k in sorted(files)]])
        body={'query':h.Q,'variables':{'input':{'branch':{'repositoryNameWithOwner':h.f.FULL,
              'branchName':ref.removeprefix('refs/heads/')},'expectedHeadOid':expected,
              'message':{'headline':'Verified staged source pointer'},'clientMutationId':mid,
              'fileChanges':{'additions':[{'path':k,'contents':base64.b64encode(files[k]).decode('ascii')}
                                          for k in sorted(files)]}}}}
        phase_begin(trace,'CAS')
        delivery_deadline(host,'HOST')
        reply=host._call('POST','/graphql',host.w,body,200)
        p.need(not reply.get('errors'));v=reply['data']['createCommitOnBranch'];rf=v['ref'];head=p.oid(v['commit']['oid'],40)
        p.exact(v['clientMutationId'],mid);p.exact(rf['prefix']+rf['name'],ref);p.exact(rf['target']['oid'],head)
        repo=rf['repository'];p.exact(repo['databaseId'],h.f.OLD_REPO);p.exact(repo['nameWithOwner'],h.f.FULL);p.exact(repo['isPrivate'],True)
        phase_begin(trace,'CAS_READBACK')
        tip,parent,ctrl,actual=read_journal(host.reader,head,scope,ordinal,stage,rid)
        p.exact(parent,expected);p.exact(actual,files)
        # Same invocation only, prior prefix below our exact just-appended head.
        phase_begin(trace,'FRESH_POST_CAS')
        fresh(True,initialized=first,post_head=head,current_reserved=True)
        p.exact(host._ref(h.PUB,delivery_ref(scope),host.pub),permit['build'])
        p.exact(host._ref(h.PUB,ptag,host.pub),permit['build'])
        p.exact(host._ref(h.PRIVATE,itag,host.r),expected);p.exact(host._ref(h.PRIVATE,ref,host.r),head)
        phase_begin(trace,'WRITER_MARKER')
        return s.WRITER_MARK+s.writer_digest(scope,rid,plan['previous_ack'],stage,tip,x['current_job']['id'])
    except Exception:raise p.Hold('HOLD_STAGED_DELIVERY_NO_RETRY') from None


def run_delivery(role,env):
    """Future reviewed workflow entry only; full genesis on all six jobs."""
    import candidate_only_verify as cv,candidate_only_entrypoint as ce,candidate_only_host as h,candidate_only_pilot as old_p
    import ordinary_source as src
    trace=DeliveryPhase();proofs=StageProofStore()
    try:
        phase_begin(trace,'LANE')
        permit,scope,rid,number,ordinal=lane(env,role,int(time.time()))
        rd={k:v for k,v in env.items() if k not in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN','GITHUB_TOKEN',
                            'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')}
        rd[b.READ_ENV]='true'
        public=b.Public(rd['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        delivery_identity(rd,public,permit,rid,number)
        phase_begin(trace,'GENESIS')
        genesis,_,pin,reopen=b.read_genesis(rd,public,cv,ce,h,old_p,time.time,retain_reader=True)
        p.exact(p.tip_commitment(genesis['tip']),permit['genesis_tip_commitment'])
        phase_begin(trace,'INITIAL_REOPEN')
        g,verify_old=reopen()
        first=role=='write' and ordinal==2
        witness,pending=collect(cv,h,rd,g,pin,genesis,public,permit,scope,rid,number,ordinal,role,
                                 material=True,reserved=not first,trace=trace,proofs=proofs)
        proofs.seal(witness)
        # Only after COMPLETE initial witness, no mutation or retry. Same audited
        # immutable proof/reopen factory; existing exact fresh witness and all
        # reserve/CAS barriers remain mandatory in the new bounded transport.
        delivery_deadline(g,'READER')
        p.need(int(time.time())<permit['expiry'])
        phase_begin(trace,'MUTATION_REOPEN')
        g,verify_old=reopen()
        if role=='verify':
            phase_begin(trace,'VERIFY_PLAN')
            ack=s.verify_plan(**witness,pending=pending)
            phase_begin(trace,'VERIFY_FRESH')
            fresh,pending2=collect(cv,h,rd,g,pin,genesis,public,permit,scope,rid,number,ordinal,role,
                                   material=False,reserved=True,trace=trace,proofs=proofs)
            stable_witness(witness,fresh);p.exact(pending2,pending)
            p.exact(s.verify_plan(**fresh,pending=pending2),ack)
            delivery_deadline(g,'READER')
            p.need(int(time.time())<permit['expiry'])
            phase_begin(trace,'ACK');trace.finish('DONE')
            return ack
        p.exact(pending,None);p.exact(env['WRITER_INSTALLATION_ID'],rd['WITNESS_INSTALLATION_ID'])
        host=h.Host(public_token=rd['PUBLIC_SOURCE_READ_TOKEN'],writer_token=env['PRIVATE_REF_TOKEN'],
                    reader_token=rd['PRIVATE_WITNESS_TOKEN'],writer_installation_id=int(env['WRITER_INSTALLATION_ID']),
                    reader_installation_id=int(rd['WITNESS_INSTALLATION_ID']),old_reader=g,verify_old=verify_old)
        host.verify_original=lambda:b.check_original_bytes(g,genesis['tip'],pin,old_p)
        result=append_once(host,h,cv,rd,permit,scope,genesis,pin,public,rid,number,ordinal,witness,trace=trace,proofs=proofs)
        trace.finish('DONE');return result
    except Exception:
        trace.finish('HOLD');raise p.Hold('HOLD_STAGED_DELIVERY_NO_RETRY') from None


def delivery_preflight(role,env):
    """Public read-only pre-mint proof, no App credentials in this invocation."""
    import ordinary_source as src
    try:
        p.need(not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','WRITER_INSTALLATION_ID',
                    'GH_TOKEN','GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')))
        permit,scope,rid,n,ordinal=lane(env,role,int(time.time()))
        public=b.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once);run=delivery_identity(env,public,permit,rid,n)['run']
        now=int(time.time());pairs=source_sealer_pairs(public,permit)
        for source,sealer in pairs:
            job=complete_job(public,sealer['run'],'stage_seal',s.SEAL_STEP,now,only=True)
            st.marker_shape(b.download_log(env['PUBLIC_SOURCE_READ_TOKEN'],job['id']),s.SEAL_MARK,job)
        current_job(public,run,ordinal,role)
        if role=='verify':
            w=complete_job(public,run,'write'+str(ordinal),s.APPEND_STEP,now)
            st.marker_shape(b.download_log(env['PUBLIC_SOURCE_READ_TOKEN'],w['id']),s.WRITER_MARK,w)
        elif ordinal>2:
            v=complete_job(public,run,'verify'+str(ordinal-1),s.VERIFY_STEP,now)
            log=b.download_log(env['PUBLIC_SOURCE_READ_TOKEN'],v['id'])
            lines=[x for x in log.splitlines() if s.ACK in x];p.need(len(lines)==1)
            match=re.fullmatch('('+b.STAMP+') '+re.escape(s.ACK)+'(.+)',lines[0]);p.need(match is not None)
            stamp=b.utc(match.group(1));p.need(v['started']<=stamp<=v['completed'])
            ack=b.parse_json(match.group(2))
            p.obj(ack,'scope delivery previous current ordinal source_run source_number source_build stage_commitment head_commitment verifier_job')
            p.exact(match.group(2),p.enc(ack))
            source=pairs[ordinal-3][0]
            for k,value in dict(scope=scope,delivery=rid,ordinal=ordinal-1,source_run=source['id'],
                                source_number=source['number'],source_build=permit['build'],verifier_job=v['id']).items():p.exact(ack[k],value)
            for k in ('previous','current','stage_commitment','head_commitment'):p.oid(ack[k])
        return 'STAGED_DELIVERY_PREFLIGHT_ELIGIBLE'
    except Exception:raise p.Hold('HOLD_STAGED_DELIVERY_PREFLIGHT_NO_RETRY') from None
