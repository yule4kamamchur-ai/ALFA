"""OFF-only independent completed-source reader. No writer, scanner or OIDC.
Only a separately completed successful GitHub run's one opaque ACK is trusted.
"""
import os,sys,time,re
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
from candidate_bounded_write import reservation

VERIFY_PATH='.github/workflows/alfa-candidate-bounded-verify.yml'
AUTO_VERIFY_PATH='.github/workflows/alfa-candidate-bounded-auto-verify.yml'
VERIFY_STEP='Read private receipt'

def verifier_lane(env,now):
    raw=env[r.PERMIT_ENV];p.need(type(raw) is str and 0<len(raw)<=8192)
    permit=r.parse_json(raw);p.exact(raw,p.enc(permit))
    scope=p.h([p.VERSION,'permit',permit]);p.exact(scope,env[r.DIGEST_ENV])
    auto=p.is_auto(permit);verify_path=AUTO_VERIFY_PATH if auto else VERIFY_PATH
    for k,v in dict(repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,owner=p.OWNER,attempt=1,
                    verifier_path=verify_path,verifier_step=VERIFY_STEP).items():p.exact(permit[k],v)
    p.need(0<p.num(permit['expiry'])-now<=7200)
    build=p.oid(permit['build'],40)
    want={'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_run' if auto else 'workflow_dispatch',
          'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':str(p.OWNER),'GITHUB_REPOSITORY':r.REPO,
          'GITHUB_REPOSITORY_ID':str(p.REPO),'GITHUB_REF':'refs/heads/main','GITHUB_WORKFLOW_REF':r.REPO+'/'+verify_path+'@refs/heads/main',
          'GITHUB_SHA':build,'GITHUB_WORKFLOW_SHA':build,r.READ_ENV:'true','ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID':str(p.GEN_RUN)}
    p.need(all(env.get(k)==v for k,v in want.items()) and bool(env.get('GITHUB_ACTOR')) and
           env['GITHUB_ACTOR']==env.get('GITHUB_TRIGGERING_ACTOR') and
           not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN')))
    p.exact(env['ALFA_CANDIDATE_ONLY_ACK'],permit['genesis_ack'])
    if auto:
        p.exact(env['ALFA_CANDIDATE_AUTO_MODE'],'true')
        p.exact(env['ALFA_CANDIDATE_AUTO_APPROVED_BUILD'],build)
    else:
        p.exact(env['ALFA_CANDIDATE_BOUNDED_MODE'],'true')
        p.exact(env['ALFA_CANDIDATE_BOUNDED_APPROVED_BUILD'],build)
    def num(k):
        s=env[k];p.need(type(s) is str and re.fullmatch('[1-9][0-9]{0,15}',s) is not None);return p.num(int(s))
    return permit,scope,num('GITHUB_RUN_ID'),num('GITHUB_RUN_NUMBER')

def pending_sources(public,listing,permit):
    """Only exact consecutive reserved run numbers; no source ID dispatch input.
    All observed permitted source runs must have completed. A premature ordinary
    next-number collision or a failed/pending attempt refuses rather than repin.
    """
    first=p.num(permit['first_number']);p.need(first>p.GEN_NUMBER)
    numbers=sorted(x['number'] for x in listing if first<=x['number']<=first+2)
    p.need(1<=len(numbers)<=3 and numbers==list(range(first,first+len(numbers))))
    out=[]
    for number in numbers:
        row=public.checked_number(listing,number)[0]
        p.run(row,run_id=row['id'],number=number,build=permit['build'],
              workflow=p.WORKFLOW,path=p.PATH,completed=True)
        out.append(row)
    return out

def auto_event_source(env,permit,public):
    """Platform workflow_run payload is only a locator; fetch actual source
    run REST independently and require source owner and all exact identities."""
    import stat
    path=Path(env['GITHUB_EVENT_PATH'])
    info=path.lstat()
    p.need(path.is_absolute() and stat.S_ISREG(info.st_mode) and 0<info.st_size<=512_000)
    raw=path.read_bytes();p.need(len(raw)==info.st_size)
    event=r.parse_json(raw)
    p.exact(event['action'],'completed');p.exact(event['repository']['id'],p.REPO)
    reported=event['workflow_run'];sid=p.num(reported['id']);number=p.num(reported['run_number'])
    actual=public.run(sid)
    # Webhook identity is a locator, never a source of authority. Some payload
    # versions omit triggering_actor; the independent REST row must have it.
    fields=dict(id='id',number='run_number',build='head_sha',workflow='workflow_id',path='path',
                attempt='run_attempt',event='event',branch='head_branch',status='status',conclusion='conclusion')
    for k,field in fields.items():p.exact(reported[field],actual[k])
    for k,field in (('repo','repository'),('head_repo','head_repository'),('actor','actor')):
        p.exact(reported[field]['id'],actual[k])
    if 'triggering_actor' in reported:p.exact(reported['triggering_actor']['id'],actual['trigger'])
    p.run(actual,run_id=sid,number=number,build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=True)
    p.need(permit['first_number']<=actual['number']<=permit['first_number']+2)
    return actual

def auto_confirm_writer(public,source):
    data=public.get('/actions/runs/'+str(source['id'])+'/attempts/1/jobs?per_page=100')
    p.need(type(data) is dict and type(data['total_count']) is int and
           1<=data['total_count']<=100 and type(data['jobs']) is list and len(data['jobs'])==data['total_count'])
    jobs=[j for j in data['jobs'] if j.get('name')=='paper']
    p.need(len(jobs)==1)
    job=r.normalize_job(jobs[0]);p.exact(public.job(job['id']),job)
    public.writer_completed(dict(job=job['id'],run=source['id'],build=source['build']),auto=True)

def preflight(env=os.environ):
    import ordinary_source as src
    permit,scope,run_id,number=verifier_lane(env,int(time.time()))
    public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
    if p.is_auto(permit):
        source=auto_event_source(env,permit,public)
        row=public.run(run_id,auto=True)
        p.exact(row['number'],number)
        p.verifier_run(row,permit,completed=False,source_run=source['id'],source_number=source['number'])
        auto_confirm_writer(public,source)
    else:
        row=public.run(run_id)
        p.run(row,run_id=run_id,number=number,build=permit['build'],workflow=permit['verifier_workflow'],
              path=VERIFY_PATH,completed=False)
    return 'BOUNDED_VERIFY_PREFLIGHT_OK'

def verify(env=os.environ):
    import ordinary_source as src,candidate_only_verify as cv,candidate_only_entrypoint as ce
    import candidate_only_host as h,candidate_only_pilot as old_p,economic_archive as a
    permit,scope,run_id,number=verifier_lane(env,int(time.time()))
    public=r.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
    if p.is_auto(permit):genesis,g,pin,_=r.read_genesis(env,public,cv,ce,h,old_p,time.time,retain_reader=True)
    else:genesis,g,pin=r.read_genesis(env,public,cv,ce,h,old_p,time.time)
    p.exact(p.tip_commitment(genesis['tip']),permit['genesis_tip_commitment'])
    begin=genesis['reader']['updated']
    listing,vlist=r.scoped_listings(public,permit,begin)
    sources=pending_sources(public,listing,permit);latest=sources[-1]
    current=public.checked_number(vlist,number)[0];p.exact(current['id'],run_id)
    if p.is_auto(permit):
        actual=auto_event_source(env,permit,public)
        p.exact(actual,latest)
        p.verifier_run(current,permit,completed=False,source_run=actual['id'],source_number=actual['number'])
        auto_confirm_writer(public,actual)
    else:p.verifier_run(current,permit,completed=False)
    now=int(time.time())
    p.need(latest['updated']<=current['created']<=current['updated']<=now and now-latest['updated']<=600 and
           0<permit['expiry']-now<=7200)
    # No duplicate/pending/unknown verifier after current source creation;
    # only this exact in-progress verifier may follow the latest source.
    prior_verifiers=[v for v in vlist if v['id']!=run_id]
    verified=r.select_verifiers(public,permit,prior_verifiers,sources[:-1],latest)
    head=r.branch_head(env,h,src.once,r.scope_ref(scope));p.oid(head,40)
    # Existing walk cap permits predecessor histories only (0..2); reader
    # here may inspect the final third (ordinal4) exactly once, no writes.
    latest_row=r.read_successor(g,head,scope,len(sources)+1)
    parent=latest_row[0]
    rows=r.walk(g,parent if len(sources)>1 else None,scope,len(sources)-1,genesis['tip'])
    if len(sources)==1:p.exact(parent,genesis['tip']['head'])
    rows.append((head,parent,*latest_row[1:]))
    previous=genesis['tip'];old_ack=permit['genesis_ack'];seen={k:{previous[k]} for k in ('head','control','receipt','source')}
    for i,(row,s) in enumerate(zip(rows,sources)):
        t=r.verify_receipt(row,previous,scope,old_ack,env,cv,a,public,writer_witness=True,auto_writer=p.is_auto(permit))
        p.exact(t['source_run'],s['id']);p.exact(t['source_number'],s['number']);p.exact(t['build'],permit['build'])
        for k,objects in seen.items():p.need(t[k] not in objects);objects.add(t[k])
        pubtag,privtag=reservation(scope,t['ordinal'],s['number'])
        p.exact(cv.ref(h.PUB,pubtag,env['PUBLIC_SOURCE_READ_TOKEN']),permit['build'])
        p.exact(cv.ref(h.PRIVATE,privtag,env['PRIVATE_WITNESS_TOKEN']),previous['head'])
        line=p.ack_line(scope,old_ack,t)
        if i<len(sources)-1:
            v,j,seen_line=verified[s['id']];p.exact(seen_line,line)
            p.need(s['updated']<=v['created']<=v['updated']<=sources[i+1]['created'] and v['updated']-s['updated']<=600)
        old_ack=p.ack_value(scope,old_ack,t);previous=t
    p.exact(previous['head'],head)
    p.exact(r.branch_head(env,h,src.once,r.scope_ref(scope)),head)
    p.exact(cv.ref(h.PRIVATE,pin.ref(),env['PRIVATE_WITNESS_TOKEN']),genesis['tip']['head'])
    p.exact(cv.ref(h.PRIVATE,h.OLD_REF,env['PRIVATE_WITNESS_TOKEN']),p.BASELINE)
    p.exact(cv.ref(h.PUB,h.public_tag(pin),env['PUBLIC_SOURCE_READ_TOKEN']),p.GEN_BUILD)
    for tag in pin.tags(genesis['tip']['source']):
        p.exact(cv.ref(h.PRIVATE,tag,env['PRIVATE_WITNESS_TOKEN']),p.BASELINE)
    r.compare_scoped(public,permit,begin,listing,vlist)
    p.need(int(time.time())-latest['updated']<=600 and int(time.time())<permit['expiry'])
    if p.is_auto(permit):p.need(g.clock()<g.deadline)
    # Exactly one canonical PUBLIC line. No private head/control/receipt paths
    # or raw economic data; completion is checked by separate source reader.
    return line

if __name__=='__main__':
    try:
        p.need(len(sys.argv)==2 and sys.argv[1] in ('preflight','verify'))
        print(preflight() if sys.argv[1]=='preflight' else verify())
    except Exception:
        print('HOLD_CANDIDATE_BOUNDED_VERIFY_NO_RETRY',file=sys.stderr);raise SystemExit(2)
