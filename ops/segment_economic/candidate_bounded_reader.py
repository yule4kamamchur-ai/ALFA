"""OFF-only acquisition for candidate_bounded_pilot. No writer or scanner calls.

Only read methods of the existing reviewed source-only reader are used. A real
host still needs protected permit installation, independent verifier workflow,
read-only App credentials and separate audit. No credentials, private bytes,
or plans may be printed or passed to a public job. No CLI.
"""
from datetime import datetime, timezone
from urllib.parse import urlencode,urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from hashlib import sha1
import json
import re
import time
import os
import candidate_bounded_pilot as p

REPO='yule4kamamchur-ai/ALFA'
BASE='/repos/'+REPO
API='https://api.github.com'
MAX_LOG=2_000_000
MAX_PAGES=9 # strict below GitHub filtered-list 1000 result ceiling
STAMP=r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z'
PREFIX='decision-observation/v2/candidate-bounded/'
READ_ENV='ALFA_CANDIDATE_BOUNDED_READ_ONLY'
PERMIT_ENV='ALFA_CANDIDATE_BOUNDED_PERMIT'
DIGEST_ENV='ALFA_CANDIDATE_BOUNDED_DIGEST'
WRITER_STEP='Attach one private candidate-only receipt after exact successful ordinary persist'
WRITER_MARKER='PRIVATE_BOUNDED_SOURCE_RECEIPT_WRITTEN_AWAIT_INDEPENDENT_VERIFY'
AUTO_WRITER_STEP='Attach AUTO bounded private source-only receipt after ordinary persist'
AUTO_OUTCOME_STEP='Confirm AUTO private writer outcome'
AUTO_OUTCOME_MARKER='PRIVATE_BOUNDED_AUTO_WRITER_OUTCOME_SUCCESS'

def need(v):p.need(v)
def utc(s):
    need(type(s) is str and re.fullmatch(STAMP,s) is not None)
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    n=int(d.timestamp());p.num(n)
    return n
def iso(n):
    return datetime.fromtimestamp(p.num(n),timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
def digest(b):
    from hashlib import sha256
    need(type(b) is bytes and len(b)>0)
    return sha256(b).hexdigest()
def blob(b):
    return sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def pairs(items):
    d={}
    for k,v in items:
        need(k not in d);d[k]=v
    return d
def parse_json(raw):
    need(type(raw) in (str,bytes))
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:p.need(False))

def normalize_run(x,*,auto=False):
    need(type(x) is dict)
    d={k:x[field] for k,field in (
        ('id','id'),('number','run_number'),('build','head_sha'),('workflow','workflow_id'),
        ('path','path'),('attempt','run_attempt'),('event','event'),('branch','head_branch'),
        ('status','status'),('conclusion','conclusion'))}
    for k,field in (('repo','repository'),('head_repo','head_repository'),('actor','actor'),('trigger','triggering_actor')):
        d[k]=x[field]['id']
    for k in ('id','number','workflow','attempt','repo','head_repo','actor','trigger'):
        p.num(d[k])
    p.oid(d['build'],40)
    d['created']=utc(x['created_at']);d['updated']=utc(x['updated_at'])
    if auto:
        title=x['display_title']
        need(type(title) is str)
        m=re.fullmatch(r'ALFA_AUTO_SOURCE_([1-9][0-9]{0,15})_([1-9][0-9]{0,15})',title)
        need(m is not None)
        d['auto_source_run']=p.num(int(m[1]));d['auto_source_number']=p.num(int(m[2]))
    return d
def normalize_job(x):
    need(type(x) is dict and type(x['steps']) is list)
    d={k:x[field] for k,field in (('id','id'),('run_id','run_id'),('attempt','run_attempt'),
        ('build','head_sha'),('name','name'),('status','status'),('conclusion','conclusion'))}
    for k in ('id','run_id','attempt'):p.num(d[k])
    p.oid(d['build'],40)
    d.update(started=utc(x['started_at']),completed=utc(x['completed_at']),
        steps=[dict(name=s['name'],status=s['status'],conclusion=s['conclusion']) for s in x['steps']])
    return d

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def _http(url,headers,limit):
    # Strict one-shot HTTPS, no cookies or auto redirects.
    need(type(url) is str and len(url)<=8192 and url.startswith('https://'))
    req=Request(url,headers=headers,method='GET')
    try:
        with build_opener(NoRedirect()).open(req,timeout=7) as r:
            need(len(r.headers.get_all('Location') or [])<=1)
            return r.status,dict(r.headers),r.read(limit+1)
    except HTTPError as e:
        try:
            need(len(e.headers.get_all('Location') or [])<=1)
            return e.code,dict(e.headers),b''
        finally:e.close()

def _location(headers):
    need(type(headers) is dict)
    locations=[v for k,v in headers.items() if k.lower()=='location']
    need(len(locations)==1 and type(locations[0]) is str)
    url=locations[0];u=urlsplit(url)
    # GitHub's documented log GET returns a short-lived redirect. Restrict to
    # known Actions delivery domains; other provider changes refuse safely.
    need(u.scheme=='https' and type(u.hostname) is str and u.netloc==u.hostname and
        not u.fragment and not u.username and u.path.startswith('/') and
        not any(c.isspace() for c in url) and
        (u.hostname.endswith('.actions.githubusercontent.com') or
         u.hostname.endswith('.blob.core.windows.net')))
    return url

def download_log(pub_token,job_id,*,http=_http):
    p.num(job_id)
    headers={'Authorization':'Bearer '+pub_token,'Accept':'application/vnd.github+json',
             'User-Agent':'ALFA-bounded-readonly'}
    status,location,_=http(API+BASE+'/actions/jobs/'+str(job_id)+'/logs',headers,0)
    p.exact(status,302)
    # No Authorization, cookies, referrer, or other authenticated headers on redirect.
    status,_,raw=http(_location(location),{'User-Agent':'ALFA-bounded-readonly'},MAX_LOG)
    p.exact(status,200);need(type(raw) is bytes and 0<len(raw)<=MAX_LOG)
    return raw.decode('utf-8','strict')

def ack_from_log(log,job=None):
    need(type(log) is str and 0<len(log)<=MAX_LOG)
    matches=[s for s in log.splitlines() if p.ACK_PREFIX in s]
    need(len(matches)==1)
    # GitHub logs contain a UTC timestamp prefix. Never accept embedded/echoed
    # command output or strip arbitrary bytes before the prefix.
    m=re.fullmatch('('+STAMP+r') ('+re.escape(p.ACK_PREFIX)+r'.+)',matches[0])
    need(m is not None)
    if job is not None:need(job['started']<=utc(m.group(1))<=job['completed'])
    line=m.group(2)
    d=parse_json(line[len(p.ACK_PREFIX):])
    p.obj(d,'scope previous current ordinal source_run source_number source_build head_commitment')
    for k in ('scope','previous','current','head_commitment'):p.oid(d[k])
    p.oid(d['source_build'],40)
    for k in ('ordinal','source_run','source_number'):p.num(d[k])
    p.exact(line,p.ACK_PREFIX+p.enc(d))
    return line,d

class Public:
    """The injected JSON/HTTP functions are test seams, not deployment inputs."""
    def __init__(self,token,fetch,http=_http):
        need(type(token) is str and 12<=len(token)<=4096)
        self._token=token;self._fetch=fetch;self._http=http
    def get(self,suffix):
        need(type(suffix) is str and re.fullmatch(r'/(?:actions/(?:runs/[1-9][0-9]*(?:/attempts/1/jobs\?per_page=100)?|jobs/[1-9][0-9]*|workflows/[1-9][0-9]*/runs\?created=%3E%3D[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}%3A[0-9]{2}%3A[0-9]{2}Z&per_page=100&page=[1-9])|compare/[a-f0-9]{40}\.\.\.[a-f0-9]{40}\?per_page=1&page=2)',suffix) is not None)
        return self._fetch(API+BASE+suffix,headers={'Authorization':'Bearer '+self._token})
    def run(self,id,*,auto=False):
        row=normalize_run(self.get('/actions/runs/'+str(p.num(id))),auto=auto)
        p.exact(row['id'],id);return row
    def job(self,id):
        row=normalize_job(self.get('/actions/jobs/'+str(p.num(id))))
        p.exact(row['id'],id);return row
    def listing(self,workflow,start,*,auto=False):
        n=p.num(workflow);since=iso(start)
        total=None;rows=[]
        for page in range(1,MAX_PAGES+1):
            query=urlencode(dict(created='>='+since,per_page=100,page=page))
            data=self.get('/actions/workflows/'+str(n)+'/runs?'+query)
            need(type(data) is dict and type(data.get('total_count')) is int and
                0<=data['total_count']<=MAX_PAGES*100 and type(data.get('workflow_runs')) is list)
            if total is None:total=data['total_count']
            p.exact(total,data['total_count'])
            chunk=data['workflow_runs'];need(len(chunk)==min(100,total-len(rows)))
            for x in chunk:
                row=normalize_run(x,auto=auto)
                p.exact(row['workflow'],n);need(row['created']>=start)
                rows.append(row)
            if len(rows)==total:break
        need(total is not None and len(rows)==total and len({x['id'] for x in rows})==total)
        return rows
    def checked_number(self,rows,number):
        found=[r for r in rows if r['number']==number]
        need(len(found)==1)
        # Check detail API independently; if listing drifted abort rather than
        # selecting a revised run/attempt by convenience.
        p.exact(self.run(found[0]['id'],auto=True) if 'auto_source_run' in found[0] else self.run(found[0]['id']),found[0])
        return found
    def writer_completed(self,source,*,auto=False):
        # The source run may be successful while a legacy continue-on-error
        # masks a write failure. Require exact completed writer step AND the
        # one status marker emitted only after verified private CAS readback.
        job=self.job(p.num(source['job']))
        for k,v in dict(run_id=source['run'],attempt=1,build=source['build'],name='paper',
                        status='completed',conclusion='success').items():p.exact(job[k],v)
        step=AUTO_WRITER_STEP if auto else WRITER_STEP
        steps=[x for x in job['steps'] if x['name']==step]
        p.exact(steps,[dict(name=step,status='completed',conclusion='success')])
        if auto:
            steps=[x for x in job['steps'] if x['name']==AUTO_OUTCOME_STEP]
            p.exact(steps,[dict(name=AUTO_OUTCOME_STEP,status='completed',conclusion='success')])
        raw=download_log(self._token,job['id'],http=self._http)
        stamps=[]
        for marker in (WRITER_MARKER,AUTO_OUTCOME_MARKER) if auto else (WRITER_MARKER,):
            lines=[line for line in raw.splitlines() if marker in line]
            need(len(lines)==1)
            match=re.fullmatch('('+STAMP+r') '+re.escape(marker),lines[0])
            need(match is not None and job['started']<=utc(match.group(1))<=job['completed'])
            stamps.append(utc(match.group(1)))
        need(stamps==sorted(stamps))
        return job

    def verifier(self,row,step):
        p.exact(self.run(row['id'],auto=True) if 'auto_source_run' in row else self.run(row['id']),row)
        data=self.get('/actions/runs/'+str(row['id'])+'/attempts/1/jobs?per_page=100')
        need(type(data) is dict and type(data.get('total_count')) is int and
             data['total_count']==1 and type(data.get('jobs')) is list and len(data['jobs'])==1)
        job=normalize_job(data['jobs'][0]);p.exact(self.job(job['id']),job)
        p.check_job(job,row,step=step)
        line,ack=ack_from_log(download_log(self._token,job['id'],http=self._http),job)
        return job,line,ack

def scope_ref(scope):
    return 'refs/heads/candidate-bounded-v1-'+p.oid(scope)[:32]
def path_prefix(scope,ordinal):
    need(type(ordinal) is int and 2<=ordinal<=4)
    return PREFIX+p.oid(scope)+'/ordinal-'+str(ordinal)+'/'

def read_successor(g,head,scope,ordinal):
    """Read immutable commit plus its two added files by exact SHA.
    This defines a staged source-only receipt schema, not an existing record or
    deployment. A later writer must implement it exactly after audit.
    """
    p.oid(head,40);prefix=path_prefix(scope,ordinal);ctrlpath=prefix+'control.json'
    parent,diff=g.commit_info(head);p.oid(parent,40)
    need(type(diff) is list and len(diff)==2 and all(type(d) is dict and d.get('status')=='added' for d in diff))
    co,cb=g._read_checked_leaf(head,ctrlpath,False);need(co==blob(cb))
    ctrl=parse_json(cb)
    p.exact(cb,p.enc(ctrl).encode())
    p.obj(ctrl,'version scope ordinal expected_parent parent_control_sha256 parent_receipt_sha256 previous_ack source_commit source_build source_run source_number record record_sha256 record_git_blob stage_sha256')
    for k,v in dict(version=p.VERSION,scope=scope,ordinal=ordinal,expected_parent=parent).items():p.exact(ctrl[k],v)
    for k in ('parent_control_sha256','parent_receipt_sha256','previous_ack','record_sha256','stage_sha256'):p.oid(ctrl[k])
    for k in ('source_commit','source_build','record_git_blob'):p.oid(ctrl[k],40)
    for k in ('source_run','source_number'):p.num(ctrl[k])
    recordpath=prefix+'receipt-'+ctrl['record_sha256']+'.json.gz'
    p.exact(ctrl['record'],recordpath)
    ro,rb=g._read_checked_leaf(head,recordpath,False)
    need(ro==blob(rb)==ctrl['record_git_blob'] and digest(rb)==ctrl['record_sha256'] and
        {d['filename']:d['sha'] for d in diff}=={ctrlpath:co,recordpath:ro})
    return parent,ctrl,cb,rb

def ancestry(prior_source,source,public):
    p.oid(prior_source,40);p.oid(source['parent'],40);p.oid(source['commit'],40)
    base=prior_source;head=source['parent']
    if head==base:ahead=0
    else:
        v=public.get('/compare/'+base+'...'+head+'?per_page=1&page=2')
        need(v['status']=='ahead' and v['base_commit']['sha']==v['merge_base_commit']['sha']==base)
        p.exact(v['behind_by'],0);ahead=p.num(v['ahead_by'])
    return dict(base=base,head=head,merge_base=base,ahead=ahead,behind=0,
                current_source=source['commit'],run=p.num(source['run']),build=p.oid(source['build'],40))

def load_lane(env,now):
    """Protected configuration, never dispatch inputs or caller acceptance flags."""
    raw=env[PERMIT_ENV]
    need(type(raw) is str and 0<len(raw)<=8192)
    permit=parse_json(raw);need(type(permit) is dict and raw==p.enc(permit))
    scope=p.h([p.VERSION,'permit',permit]);p.exact(scope,p.oid(env[DIGEST_ENV]))
    # Check immutable scope before acquiring any credentials/private data.
    for k,v in dict(repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,owner=p.OWNER,attempt=1).items():
        p.exact(permit[k],v)
    need(0<p.num(permit['expiry'])-now<=7200)
    build=p.oid(permit['build'],40)
    expected={'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
              'GITHUB_RUN_ATTEMPT':'1','GITHUB_ACTOR_ID':str(p.OWNER),'GITHUB_REPOSITORY':REPO,
              'GITHUB_REPOSITORY_ID':str(p.REPO),'GITHUB_REF':'refs/heads/main',
              'GITHUB_WORKFLOW_REF':REPO+'/'+p.PATH+'@refs/heads/main',
              'GITHUB_SHA':build,'GITHUB_WORKFLOW_SHA':build,READ_ENV:'true',
              'ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID':str(p.GEN_RUN)}
    need(all(env.get(k)==v for k,v in expected.items()) and bool(env.get('GITHUB_ACTOR')) and
         env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and not any(env.get(k) for k in
          ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','GH_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN')))
    p.exact(env['ALFA_CANDIDATE_ONLY_ACK'],permit['genesis_ack'])
    if p.is_auto(permit):
        p.exact(env.get('ALFA_CANDIDATE_AUTO_MODE'),'true')
        p.exact(env.get('ALFA_CANDIDATE_AUTO_APPROVED_BUILD'),build)
    def integer(k):
        text=env[k];need(type(text) is str and re.fullmatch('[1-9][0-9]{0,15}',text) is not None)
        return p.num(int(text))
    n=integer('GITHUB_RUN_NUMBER');rid=integer('GITHUB_RUN_ID')
    first=p.num(permit['first_number'])
    need(0<=n-first<3)
    return permit,scope,rid,n

def read_genesis(env,public,cv,ce,h,old_p,clock,*,retain_reader=False):
    # Reuse actual PR43/44 independent verifier. It verifies old archive,
    # source commit/state, original tags and protected opaque ACK.
    if retain_reader:
        proof,pin,source,manifest,g,reopen=cv.verify_receipt(env,source_build=p.GEN_BUILD,
                        reviewed_reader_build=env['GITHUB_SHA'],retain_reader=True)
    else:
        proof,pin,source,manifest=cv.verify_receipt(env,source_build=p.GEN_BUILD,
                                              reviewed_reader_build=env['GITHUB_SHA'])
        g,_=ce.old_reader(env,pin,reviewed_reader_build=env['GITHUB_SHA'])
    p.exact(proof,env['ALFA_CANDIDATE_ONLY_ACK'])
    if retain_reader:need(g.clock()<g.deadline)
    rd=env['PRIVATE_WITNESS_TOKEN']
    head=cv.ref(h.PRIVATE,pin.ref(),rd)
    path=old_p.PREFIX+pin.commitment()+'/control.json'
    co,cb=g._read_checked_leaf(head,path,False);need(co==blob(cb) and digest(cb)==manifest)
    ctrl=parse_json(cb)
    ro,rb=g._read_checked_leaf(head,ctrl['record'],False)
    need(ro==blob(rb)==ctrl['record_git_blob'] and digest(rb)==ctrl['record_sha256'])
    # Reconcile the original proof with the exact immutable ref just re-read;
    # never derive trusted approval from a mutable private tip.
    p.exact(proof,p.h([old_p.VERSION,pin.commitment(),head,manifest]))
    p.exact(cv.ref(h.PRIVATE,h.OLD_REF,rd),p.BASELINE)
    p.exact(cv.ref(h.PRIVATE,pin.ref(),rd),head)
    t=dict(head=head,control=manifest,receipt=digest(rb),source=source['commit'],ordinal=1,
           source_run=source['run'],source_number=p.GEN_NUMBER,build=source['build'],anchor=p.BASELINE)
    p.tip(t)
    genesis=dict(source=public.run(p.GEN_RUN),reader=public.run(p.GEN_READER),
                 job=public.job(p.GEN_READER_JOB),tip=t,observed=int(clock()))
    if retain_reader:
        need(g.clock()<g.deadline)
        return genesis,g,pin,reopen
    return genesis,g,pin

def check_original_bytes(g,tip,pin,old_p):
    # Hash exact original immutable two-file receipt again. The caller must
    # also independently read and compare the private branch ref immediately
    # around this check; no mutable ref is accepted from memo.
    need(g.clock()<g.deadline)
    p.tip(tip);head=tip['head']
    prefix=old_p.PREFIX+pin.commitment()+'/'
    co,cb=g._read_checked_leaf(head,prefix+'control.json',False)
    p.exact(co,blob(cb));p.exact(digest(cb),tip['control'])
    ctrl=parse_json(cb);path=ctrl['record']
    need(type(path) is str and re.fullmatch(re.escape(prefix)+r'receipt-[a-f0-9]{64}\.json\.gz',path) is not None)
    p.exact(path,prefix+'receipt-'+tip['receipt']+'.json.gz')
    p.exact(ctrl['record_sha256'],tip['receipt'])
    ro,rb=g._read_checked_leaf(head,path,False)
    p.exact(ro,blob(rb));p.exact(ro,ctrl['record_git_blob']);p.exact(digest(rb),tip['receipt'])
    need(g.clock()<g.deadline)
    return tip['control']

def branch_head(env,h,fetch,ref):
    rows=fetch(API+h.ref_path(h.PRIVATE,ref),headers={'Authorization':'Bearer '+env['PRIVATE_WITNESS_TOKEN']})
    need(type(rows) is list and len(rows)<=1)
    if not rows:return None
    x=rows[0];p.exact(x['ref'],ref);p.exact(x['object']['type'],'commit')
    return p.oid(x['object']['sha'],40)

def walk(g,head,scope,count,genesis):
    """Strict prior chain; missing/rolled back or extra commits fail closed."""
    need(type(count) is int and 0<=count<=2)
    if not count:
        # Even a pre-created empty branch could be a consumed reservation;
        # first attempt accepts only absence. The original branch is unchanged.
        need(head is None);return []
    p.oid(head,40);rows=[]
    for ordinal in reversed(range(2,count+2)):
        parent,ctrl,cb,rb=read_successor(g,head,scope,ordinal)
        rows.append((head,parent,ctrl,cb,rb))
        head=parent
    p.exact(head,genesis['head'])
    rows.reverse()
    return rows

def verify_receipt(row,previous,scope,previous_ack,env,cv,archive,public,*,writer_witness=False,auto_writer=False):
    """Recompute private tip from byte readback, verify native completed source."""
    from types import SimpleNamespace
    head,parent,ctrl,cb,rb=row
    p.exact(parent,previous['head'])
    p.exact(ctrl['parent_control_sha256'],previous['control'])
    p.exact(ctrl['parent_receipt_sha256'],previous['receipt'])
    p.exact(ctrl['previous_ack'],previous_ack)
    rec=archive.unzip(rb,archive.MAX_RECEIPT)
    p.obj(rec,'version scope ordinal source stage_sha256 ordinary_native_stage model_executions financial_results')
    for k,v in dict(version=p.VERSION,scope=scope,ordinal=ctrl['ordinal'],
                    stage_sha256=ctrl['stage_sha256'],model_executions=None,financial_results=None).items():
        p.exact(rec[k],v)
    # Existing strict verifier checks source job completion, state/memory blob,
    # native stage, decision observation, source hash and actual Git parent.
    _,source=cv.completed_source(SimpleNamespace(run=ctrl['source_run'],build=ctrl['source_build']),rec,env)
    for k,v in dict(commit=ctrl['source_commit'],run=ctrl['source_run'],build=ctrl['source_build']).items():
        p.exact(source[k],v)
    for k,v in dict(repo_id=p.REPO,run_attempt=1,ref='refs/heads/alfa-runtime',
                    run_completed_success=False,persisted_exact_commit=True).items():p.exact(source[k],v)
    if writer_witness:
        if auto_writer:public.writer_completed(source,auto=True)
        else:public.writer_completed(source)
    cross=ancestry(previous['source'],source,public)
    if previous['ordinal']>1: p.exact(cross['ahead'],0)
    t=dict(head=head,control=digest(cb),receipt=digest(rb),source=source['commit'],ordinal=ctrl['ordinal'],
           source_run=source['run'],source_number=ctrl['source_number'],build=source['build'],anchor=p.BASELINE)
    return p.tip(t)

def select_verifiers(public,permit,rows,sources,current):
    """Dedicated verifier workflow; any missing/conflicting/rerun row HOLD.
    Pair by actual source ID in the canonical log, not by timestamp alone.
    """
    last=current['created']
    if not sources:
        need(not rows)
        return {}
    first=sources[0]['updated']
    need(first<=last)
    ids={r['id'] for r in sources};need(len(ids)==len(sources))
    out={}
    for r in rows:
        need(first<=r['created']<=last)
        p.verifier_run(r,permit,completed=True)
        job,line,ack=public.verifier(r,permit['verifier_step'])
        k=ack['source_run'];need(k in ids and k not in out)
        if p.is_auto(permit):
            p.exact(r['auto_source_run'],k)
            p.exact(r['auto_source_number'],ack['source_number'])
        out[k]=(r,job,line)
    need(set(out)==ids)
    return out

def scoped_listings(public,permit,start):
    """AUTO event creates verifier run rows even when static job skips. Ignore
    only rows whose title source identity is matched to authoritative source
    run metadata and whose source number is outside the protected range."""
    sources=public.listing(p.WORKFLOW,start)
    if not p.is_auto(permit):
        return sources,public.listing(permit['verifier_workflow'],start)
    first=p.num(permit['first_number']);last=first+2
    known={x['id']:x for x in sources}
    rows=public.listing(permit['verifier_workflow'],start,auto=True)
    selected=[]
    for row in rows:
        p.exact(row['event'],'workflow_run')
        sid=row['auto_source_run'];number=row['auto_source_number']
        src=known.get(sid)
        if src is None:src=public.run(sid)
        for k,v in dict(id=sid,number=number,workflow=p.WORKFLOW,path=p.PATH,repo=p.REPO,head_repo=p.REPO).items():
            p.exact(src[k],v)
        if first<=number<=last:selected.append(row)
    # Duplicate eligible source-triggered verifier rows are terminal before
    # reading any log; never pick a preferred successful attempt.
    need(len({x['auto_source_run'] for x in selected})==len(selected))
    return [x for x in sources if first<=x['number']<=last],selected

def compare_scoped(public,permit,start,sources,verifiers):
    ss,vv=scoped_listings(public,permit,start)
    expected_s=sorted(sources,key=lambda x:x['id']);actual_s=sorted(ss,key=lambda x:x['id'])
    expected_v=sorted(verifiers,key=lambda x:x['id']);actual_v=sorted(vv,key=lambda x:x['id'])
    if p.is_auto(permit):
        if not p.same(actual_s,expected_s):raise p.AutoHold('AUTO_SOURCE_LIST_DRIFT')
        if not p.same(actual_v,expected_v):raise p.AutoHold('AUTO_VERIFIER_LIST_DRIFT')
    p.exact(actual_s,expected_s);p.exact(actual_v,expected_v)

def compare_listing(public,expected,workflow,start):
    fresh=public.listing(workflow,start)
    p.exact(sorted(fresh,key=lambda x:x['id']),sorted(expected,key=lambda x:x['id']))

def revalidate_witness(public,permit,plan,witness,*,phase='BEFORE_RESERVE'):
    """Same authoritative checks, with fixed AUTO diagnostics before each
    reservation/CAS boundary. No authorization or retry changes."""
    auto=p.is_auto(permit);stage='AUTO_BEFORE_RESERVE_WITNESS_CHECK'
    try:
        if auto:
            p.need(phase in ('BEFORE_RESERVE','BEFORE_CAS'))
            stage='AUTO_'+phase+'_WITNESS_CHECK'
        p.obj(witness,'start source_listing verifier_listing sources current verified')
        start=p.num(witness['start'])
        current=witness['current']
        p.exact(current['id'],plan['run']);p.exact(current['number'],plan['run_number'])
        p.exact(plan['run_number'],permit['first_number']+plan['ordinal']-2)
        source_listing,verifier_listing=scoped_listings(public,permit,start)
        actual_s=sorted(source_listing,key=lambda x:x['id']);expected_s=sorted(witness['source_listing'],key=lambda x:x['id'])
        actual_v=sorted(verifier_listing,key=lambda x:x['id']);expected_v=sorted(witness['verifier_listing'],key=lambda x:x['id'])
        if auto:
            if not p.same(actual_s,expected_s):raise p.AutoHold('AUTO_'+phase+'_SOURCE_LIST_DRIFT')
            if not p.same(actual_v,expected_v):raise p.AutoHold('AUTO_'+phase+'_VERIFIER_LIST_DRIFT')
        p.exact(actual_s,expected_s);p.exact(actual_v,expected_v)
        fresh_current=public.checked_number(source_listing,plan['run_number'])
        p.exact(fresh_current,[current])
        sources=[public.checked_number(source_listing,n)[0] for n in range(permit['first_number'],plan['run_number'])]
        p.exact(sources,witness['sources'])
        fresh=select_verifiers(public,permit,verifier_listing,sources,current)
        # Exact normalized job metadata and canonical timestamp-stripped ACK.
        if auto and not p.same(fresh,witness['verified']):raise p.AutoHold('AUTO_'+phase+'_ACK_DRIFT')
        p.exact(fresh,witness['verified'])
    except Exception as exc:p.stage_error(auto,stage,exc)

def read(env=os.environ,*,include_evidence=False,retain_reader=False):
    """Only staged read adapter; no workflow/CLI wiring and no private output.
    Actual protected environment prerequisites are still unverified. The writer
    must independently revalidate and reserve; result is not a write permit.
    """
    stage='AUTO_READER_LANE_CHECK'
    try:
        # Imports are existing audited code; no standalone execution.
        import ordinary_source as src
        import candidate_only_verify as cv
        import candidate_only_entrypoint as ce
        import candidate_only_host as h
        import candidate_only_pilot as old_p
        import economic_archive as archive
        permit,scope,rid,n=load_lane(env,int(time.time()))
        public=Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        stage='AUTO_READER_GENESIS_CHECK'
        if p.is_auto(permit):
            genesis,g,pin,reopen=read_genesis(env,public,cv,ce,h,old_p,time.time,retain_reader=True)
        else:
            genesis,g,pin=read_genesis(env,public,cv,ce,h,old_p,time.time)
        need(not retain_reader or (p.is_auto(permit) and include_evidence))
        p.exact(p.tip_commitment(genesis['tip']),permit['genesis_tip_commitment'])
        stage='AUTO_READER_SOURCE_LIST_CHECK'
        listing,vlist=scoped_listings(public,permit,genesis['reader']['updated'])
        current=public.checked_number(listing,n)
        p.exact(current[0]['id'],rid)
        if p.is_auto(permit) and not all(x['number']<=n for x in listing):raise p.AutoHold('AUTO_FUTURE_SOURCE_CREATED')
        stage='AUTO_READER_PRIOR_ACK_CHECK'
        nprev=n-permit['first_number']
        past=[public.checked_number(listing,i)[0] for i in range(permit['first_number'],n)]
        verified=select_verifiers(public,permit,vlist,past,current[0])
        stage='AUTO_READER_PRIVATE_CHAIN_CHECK'
        ref=scope_ref(scope);head=branch_head(env,h,src.once,ref)
        records=walk(g,head,scope,nprev,genesis['tip'])
        previous=genesis['tip'];previous_ack=permit['genesis_ack'];history=[]
        stage='AUTO_READER_PRIOR_RECEIPT_CHECK'
        for row,source_run in zip(records,past):
            t=verify_receipt(row,previous,scope,previous_ack,env,cv,archive,public)
            p.exact(t['source_run'],source_run['id'])
            verifier,job,line=verified[t['source_run']]
            p.check_log(line,p.ack_line(scope,previous_ack,t))
            history.append(dict(source_listing=[source_run],verifier=verifier,job=job,log=line,
                                tip=t,private_parent=previous['head'],private_parent_control=previous['control'],
                                private_parent_receipt=previous['receipt']))
            previous_ack=p.ack_value(scope,previous_ack,t);previous=t
        # Existing source reader only: local/public persisted pair and actual
        # post-persist ordinary job. It does NOT invoke ordinary_source.scan.
        stage='AUTO_READER_CURRENT_SOURCE_CHECK'
        _,source=src.current_source(env,get=lambda path:src.get_public(path,env))
        p.exact(source['run'],rid);p.exact(source['build'],permit['build'])
        stage='AUTO_READER_ANCESTRY_CHECK'
        compared=ancestry(previous['source'],source,public)
        if nprev:p.exact(compared['ahead'],0)
        # Snapshot re-read refs before returning; no claim of atomic reservation.
        stage='AUTO_READER_FINAL_REFS_CHECK'
        p.exact(branch_head(env,h,src.once,ref),head)
        p.exact(cv.ref(h.PRIVATE,pin.ref(),env['PRIVATE_WITNESS_TOKEN']),genesis['tip']['head'])
        p.exact(cv.ref(h.PRIVATE,h.OLD_REF,env['PRIVATE_WITNESS_TOKEN']),p.BASELINE)
        p.exact(cv.ref(h.PUB,h.public_tag(pin),env['PUBLIC_SOURCE_READ_TOKEN']),p.GEN_BUILD)
        for tag in pin.tags(genesis['tip']['source']):
            p.exact(cv.ref(h.PRIVATE,tag,env['PRIVATE_WITNESS_TOKEN']),p.BASELINE)
        p.exact(public.run(rid),current[0])
        # Recheck complete run lists just before returning. Any new/changed
        # verifier or source metadata invalidates this pre-reservation snapshot.
        stage='AUTO_READER_FINAL_LISTING_CHECK'
        compare_scoped(public,permit,genesis['reader']['updated'],listing,vlist)
        stage='AUTO_READER_PLAN_CHECK'
        plan=p.plan(permit,scope,current,genesis,history,previous,compared,int(time.time()))
        if p.is_auto(permit):need(g.clock()<g.deadline)
        if include_evidence:
            witness=dict(start=genesis['reader']['updated'],source_listing=listing,
                         verifier_listing=vlist,sources=past,current=current[0],verified=verified)
            if retain_reader:return plan,witness,(pin,genesis['tip'],reopen)
            return plan,witness
        return plan
    except Exception as exc:
        if env.get('ALFA_CANDIDATE_AUTO_MODE')=='true':p.stage_error(True,stage,exc)
        raise p.Hold('HOLD_CANDIDATE_BOUNDED_READ_ONLY_NO_RETRY') from None
