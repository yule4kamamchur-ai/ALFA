"""One already verified candidate genesis: opaque public attestation only.
No scanner, private writer, economic advance, new receipt, or automatic retry.
"""
import os,sys,json,re,time,hashlib,subprocess,tempfile,tarfile,io
from pathlib import Path
from datetime import datetime,timezone
from urllib.request import Request,build_opener
from urllib.error import HTTPError
from urllib.parse import urlsplit
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import candidate_only_verify as cv,candidate_only_pilot as p,candidate_only_host as h
import economic_source as e,ordinary_source as src,entrypoint as ep

REPO=e.REPO;ROOT='https://api.github.com'+h.PUB
SOURCE_RUN=51516745716;SOURCE_NUMBER=2862
ORIGINAL_BUILD='02c9ac19daebe5feb32a5bdc11f9ed64b978d18e'
CONFIRM_RUN=51517249536;CONFIRM_WORKFLOW=463515578;CONFIRM_JOB=159212395967
CONFIRM_PATH='.github/workflows/alfa-private-economic.yml'
WORKFLOW='.github/workflows/alfa-candidate-genesis-attest.yml'
PREDICATE='https://github.com/yule4kamamchur-ai/ALFA/attestations/candidate-genesis/v1'
SUBJECT='alfa-candidate-genesis-slot-v1.json'
VERSION='ALFA_CANDIDATE_GENESIS_V1'
GH_VERSION='2.108.0'
GH_ARCHIVE='09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e'
GH_URL='https://github.com/cli/cli/releases/download/v2.108.0/gh_2.108.0_linux_amd64.tar.gz'
def req(v):e.ok(v,'HOLD_CANDIDATE_GENESIS')
def utc(t):return datetime.fromisoformat(t.replace('Z','+00:00')).astimezone(timezone.utc)
def slot():
    return e.encoded([VERSION,p.PUBLIC_REPO_ID,p.PUBLIC_WORKFLOW_ID,SOURCE_RUN,SOURCE_NUMBER])
def digest():return e.digest(slot())
def number(text):
    req(type(text) is str and re.fullmatch('[1-9][0-9]{0,15}',text) and e.exact_pos(int(text)))
    return int(text)
def permit(env):
    wf=number(env.get('GENESIS_EXPECTED_WORKFLOW_ID'));rn=number(env.get('GENESIS_EXPECTED_RUN_NUMBER'))
    run=number(env.get('GITHUB_RUN_ID'))
    req(env.get('GITHUB_RUN_NUMBER')==str(rn))
    return run,wf,rn
def lane(env,*,public=False):
    build=env.get('GENESIS_REVIEWED_BUILD')
    req(e.oid(build,40) and build==env.get('GENESIS_PROTECTED_BUILD')==env.get('GITHUB_SHA')==env.get('GITHUB_WORKFLOW_SHA') and
        env.get('GENESIS_APPROVED')=='true' and env.get('GITHUB_ACTIONS')=='true' and
        env.get('GITHUB_REPOSITORY')==REPO and env.get('GITHUB_REPOSITORY_ID')==str(p.PUBLIC_REPO_ID) and
        env.get('GITHUB_REF')==e.MAIN and env.get('GITHUB_REF_PROTECTED')=='true' and
        env.get('GITHUB_WORKFLOW_REF')==REPO+'/'+WORKFLOW+'@'+e.MAIN and
        env.get('GITHUB_EVENT_NAME')=='workflow_dispatch' and env.get('GITHUB_RUN_ATTEMPT')=='1' and
        env.get('GITHUB_ACTOR_ID')==str(h.OWNER) and bool(env.get('GITHUB_ACTOR')) and
        env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and
        not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID','ACTIONS_ID_TOKEN_REQUEST_TOKEN')))
    if public:req(not any(env.get(k) for k in ('PRIVATE_WITNESS_TOKEN','ALFA_CANDIDATE_ONLY_PINS','ALFA_CANDIDATE_ONLY_ACK','ALFA_SEGMENT_EPOCH_PINS','ALFA_ECONOMIC_CUTOVER','ALFA_ECONOMIC_GENESIS')))
    permit(env)
    return build
def exact_run(r,run,build,path,*,workflow_id=None,complete=True):
    req(type(r) is dict)
    for k,v in (('id',run),('run_attempt',1)):
        req(type(r.get(k)) is int and r[k]==v)
    if workflow_id is not None:req(type(r.get('workflow_id')) is int and r['workflow_id']==workflow_id)
    for k,v in (('repository',p.PUBLIC_REPO_ID),('head_repository',p.PUBLIC_REPO_ID),('actor',h.OWNER),('triggering_actor',h.OWNER)):
        x=r.get(k);req(type(x) is dict and type(x.get('id')) is int and x['id']==v)
    req(r.get('head_sha')==build and r.get('head_branch')=='main' and r.get('path')==path and r.get('event')=='workflow_dispatch')
    req((r.get('status')=='completed' and r.get('conclusion')=='success') if complete else (r.get('status')=='in_progress' and r.get('conclusion') is None))
    begin,end=utc(r['created_at']),utc(r['updated_at']);req(begin<=end)
    return begin,end
def own_run(env,build,fetch=src.once):
    run,wf,rn=permit(env)
    row=fetch(ROOT+'/actions/runs/'+str(run))
    begin,end=exact_run(row,run,build,WORKFLOW,workflow_id=wf,complete=False)
    req(type(row.get('run_number')) is int and row['run_number']==rn)
    return run,begin,end
def prior_confirmation(env,get=ep.public_get):
    rr=get(h.PUB+'/actions/runs/'+str(CONFIRM_RUN),env)
    exact_run(rr,CONFIRM_RUN,ORIGINAL_BUILD,CONFIRM_PATH,workflow_id=CONFIRM_WORKFLOW)
    j=get(h.PUB+'/actions/jobs/'+str(CONFIRM_JOB),env)
    req(type(j) is dict and type(j.get('id')) is int and j['id']==CONFIRM_JOB and type(j.get('run_id')) is int and j['run_id']==CONFIRM_RUN and
        type(j.get('run_attempt')) is int and j['run_attempt']==1 and j.get('head_sha')==ORIGINAL_BUILD and
        j.get('name')=='verify' and j.get('status')=='completed' and j.get('conclusion')=='success')
    steps=j.get('steps');req(type(steps) is list)
    rows=[x for x in steps if x.get('name')=='Confirm one private candidate receipt and original completed native run, no write']
    req(len(rows)==1 and rows[0].get('status')=='completed' and rows[0].get('conclusion')=='success')
def attestation_count(expected,fetch=src.once):
    data=fetch(ROOT+'/attestations/sha256:'+digest()+'?per_page=2')
    rows=data.get('attestations') if type(data) is dict else None
    req(type(rows) is list and len(rows)==expected and all(type(x) is dict and type(x.get('repository_id')) is int and x['repository_id']==p.PUBLIC_REPO_ID for x in rows))
def predicate(proof,pin,source,manifest):
    req(type(pin) is p.Pin and pin.run==SOURCE_RUN and pin.build==ORIGINAL_BUILD and pin.permit_run_number==SOURCE_NUMBER and e.oid(proof,64) and e.oid(manifest,64) and
        source.get('run')==SOURCE_RUN and source.get('build')==ORIGINAL_BUILD and e.oid(source.get('commit'),40))
    # Domain-separated commitments only. Private Git refs, paths, heads, ACK
    # values, raw stage and private manifest digests are NEVER output.
    return dict(v=VERSION,ordinal=1,repository_id=p.PUBLIC_REPO_ID,workflow_id=p.PUBLIC_WORKFLOW_ID,source_run=SOURCE_RUN,
        source_run_number=SOURCE_NUMBER,source_build=ORIGINAL_BUILD,source_commit=source['commit'],confirm_run=CONFIRM_RUN,
        epoch_commitment=e.h([VERSION,'epoch',pin.commitment()]),anchor_commitment=e.h([VERSION,'old_anchor',pin.old_head,pin.old_control,pin.old_seal]),
        ack_commitment=e.h([VERSION,'ack',proof]),receipt_commitment=e.h([VERSION,'receipt',manifest,proof]))
def validate_predicate(d):
    fixed=dict(v=VERSION,ordinal=1,repository_id=p.PUBLIC_REPO_ID,workflow_id=p.PUBLIC_WORKFLOW_ID,source_run=SOURCE_RUN,source_run_number=SOURCE_NUMBER,source_build=ORIGINAL_BUILD,confirm_run=CONFIRM_RUN)
    hs={'epoch_commitment','anchor_commitment','ack_commitment','receipt_commitment'}
    req(type(d) is dict and set(d)==set(fixed)|hs|{'source_commit'} and all(type(d[k]) is type(v) and d[k]==v for k,v in fixed.items()) and
        e.oid(d['source_commit'],40) and all(e.oid(d[k],64) for k in hs))
    return d
def prepare(env=os.environ):
    build=lane(env);req(env.get('ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID')==str(SOURCE_RUN))
    own_run(env,build) # Never reuse approval after a consumed exact manual number.
    prior_confirmation(env)
    # Same original candidate source, new independently approved read-only code.
    proof,pin,source,manifest=cv.verify_receipt(env,source_build=ORIGINAL_BUILD,reviewed_reader_build=build)
    out=validate_predicate(predicate(proof,pin,source,manifest))
    # Public deterministic slot: any earlier attestation (even unknown) HOLD.
    attestation_count(0)
    return out
def check_verified(data,want,build,run,begin,end):
    req(type(data) is list and len(data)==1)
    v=data[0]['verificationResult'];c=v['signature']['certificate'];st=v['statement']
    uri='https://github.com/'+REPO;signer=uri+'/'+WORKFLOW+'@refs/heads/main'
    fixed=dict(issuer='https://token.actions.githubusercontent.com',buildSignerURI=signer,buildSignerDigest=build,
        runnerEnvironment='github-hosted',sourceRepositoryURI=uri,sourceRepositoryDigest=build,sourceRepositoryRef='refs/heads/main',
        sourceRepositoryIdentifier=str(p.PUBLIC_REPO_ID),sourceRepositoryOwnerURI='https://github.com/yule4kamamchur-ai',
        sourceRepositoryOwnerIdentifier=str(h.OWNER),buildConfigURI=signer,buildConfigDigest=build,buildTrigger='workflow_dispatch',
        runInvocationURI=uri+'/actions/runs/'+str(run)+'/attempts/1',subjectAlternativeName=signer)
    req(type(c) is dict and all(type(c.get(k)) is str and c[k]==x for k,x in fixed.items()))
    req(st.get('_type')=='https://in-toto.io/Statement/v1' and st.get('predicateType')==PREDICATE and
        st.get('subject')==[{'name':SUBJECT,'digest':{'sha256':digest()}}] and validate_predicate(st.get('predicate'))==want)
    ts=v.get('verifiedTimestamps')
    req(type(ts) is list and any(type(x) is dict and x.get('type')=='Tlog' and begin<=utc(x['timestamp'])<=end for x in ts))
    return True
def pinned_cli(work):
    # Exact existing audited CLI release SHA; same anonymous bounded redirect
    # model as the previously verified detached receipt verifier.
    op=build_opener(src.NoRedirect())
    try:r=op.open(Request(GH_URL,headers={'User-Agent':'ALFA-candidate-genesis'}),timeout=18)
    except HTTPError as ex:
        req(ex.code in (301,302,307,308));u=urlsplit(ex.headers.get('Location',''));ex.close()
        req(u.scheme=='https' and u.hostname=='release-assets.githubusercontent.com' and u.netloc==u.hostname and not u.fragment)
        r=op.open(Request(u.geturl(),headers={'User-Agent':'ALFA-candidate-genesis'}),timeout=18)
    with r:
        raw=r.read(40*1024*1024+1);req(r.status==200 and 0<len(raw)<=40*1024*1024 and e.digest(raw)==GH_ARCHIVE)
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as f:
        rows=[x for x in f.getmembers() if x.name=='gh_'+GH_VERSION+'_linux_amd64/bin/gh']
        req(len(rows)==1 and rows[0].isfile() and 0<rows[0].size<=100*1024*1024)
        b=f.extractfile(rows[0]).read(rows[0].size+1);req(len(b)==rows[0].size)
    exe=work/'gh';exe.write_bytes(b);exe.chmod(0o700);return exe
def verify_public(env=os.environ):
    build=lane(env,public=True);raw=env['GENESIS_PREDICATE'];want=validate_predicate(json.loads(raw));req(raw==e.encoded(want).decode('ascii'))
    run,begin,_=own_run(env,build)
    attestation_count(1)
    with tempfile.TemporaryDirectory(prefix='alfa-genesis-attest-') as tmp:
        work=Path(tmp);exe=pinned_cli(work);subject=work/SUBJECT;subject.write_bytes(slot())
        cli_env={'HOME':tmp,'XDG_CACHE_HOME':tmp+'/cache','GH_CONFIG_DIR':tmp+'/config','PATH':'/usr/bin:/bin','NO_COLOR':'1',
                 'LANG':'C.UTF-8','GH_PROMPT_DISABLED':'1','GH_NO_UPDATE_NOTIFIER':'1','GH_TOKEN':env['PUBLIC_ATTESTATION_READ_TOKEN']}
        cmd=[str(exe),'attestation','verify',str(subject),'--repo',REPO,'--signer-workflow',REPO+'/'+WORKFLOW,'--signer-digest',build,
            '--source-digest',build,'--source-ref','refs/heads/main','--cert-oidc-issuer','https://token.actions.githubusercontent.com',
            '--deny-self-hosted-runners','--predicate-type',PREDICATE,'--format','json']
        x=subprocess.run(cmd,capture_output=True,timeout=60,env=cli_env,cwd=work)
        req(x.returncode==0 and 0<len(x.stdout)<=8*1024*1024)
        check_verified(json.loads(x.stdout),want,build,run,begin,datetime.now(timezone.utc))
    attestation_count(1)
    return True
def cli():
    try:
        if sys.argv[1:]==['prepare']:
            payload=prepare()
            with open(os.environ['GITHUB_OUTPUT'],'a',encoding='ascii') as f:
                f.write('subject_digest=sha256:'+digest()+'\npredicate='+e.encoded(payload).decode('ascii')+'\n'
                        'permit_build='+os.environ['GENESIS_PROTECTED_BUILD']+'\npermit_workflow_id='+os.environ['GENESIS_EXPECTED_WORKFLOW_ID']+'\npermit_run_number='+os.environ['GENESIS_EXPECTED_RUN_NUMBER']+'\n')
            print('CANDIDATE_GENESIS_READ_ONLY_READY')
        elif sys.argv[1:]==['verify']:
            verify_public();print('CANDIDATE_GENESIS_EXTERNAL_WITNESS_VERIFIED')
        else:raise ValueError('mode')
    except Exception:
        print('CANDIDATE_GENESIS_HOLD_NO_RETRY',file=sys.stderr);raise SystemExit(2)
if __name__=='__main__':cli()
