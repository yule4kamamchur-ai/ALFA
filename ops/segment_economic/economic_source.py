"""Private economic source/ABC adapter. Never dispatches or changes the ALFA PAPER algorithm.
Source execution receives no credential; an independent allowlisted issuer/receiver must bind stage bytes.
No event is a private delivery until its native source and private commit have both had immutable readback.
"""
import base64,contextlib,copy,gzip,hashlib,io,json,os,re
from dataclasses import dataclass
from pathlib import Path
import alfa_target10_shadow as native
from native_observer import observe_one,raw,digest,validate_stage_v2
from ops.segment_checkpoint.private_fence import h

KIND='ALFA_SEGMENT_ECONOMIC_CAPTURE_V1'
RCPT='ALFA_SEGMENT_ECONOMIC_RECEIPT_V1'
SOURCE='refs/heads/alfa-runtime'
MAIN='refs/heads/main'
REPO='yule4kamamchur-ai/ALFA'
LIMIT=24*1024*1024
class Hold(ValueError):pass
def ok(v,s):
    if not v:raise Hold(s)
def oid(x,n):return type(x) is str and re.fullmatch('[0-9a-f]{%d}'%n,x) is not None and int(x,16)>0
def exact_pos(x):return type(x) is int and 0<x<2**53
def encoded(x):
    b=raw(x);ok(len(b)<=LIMIT,'PRIVATE_SOURCE_TOO_LARGE');return b
def only_safely(x):
    ok(type(x) is bytes and 0<len(x)<=LIMIT,'HOLD_BOUNDED_BYTES')
    def pairs(p):
        o={}
        for k,v in p:
            ok(k not in o,'HOLD_DUPLICATE_KEY');o[k]=v
        return o
    obj=json.loads(x,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(Hold('NON_FINITE')))
    ok(encoded(obj)==x,'HOLD_NONCANONICAL_BYTES');return obj
@contextlib.contextmanager
def use_reviewed_profile():
    # In the dedicated private evaluator only. Never invoked on the original PAPER run.
    from alfa_runtime import PROFILE
    keys={k for k in os.environ if k.startswith(('BZU_','MEXC_','ALFA_PAPER_'))}|set(PROFILE)
    old={k:os.environ[k] for k in keys if k in os.environ}
    try:
        for k in keys:os.environ.pop(k,None)
        os.environ.update(PROFILE);yield
    finally:
        for k in keys:os.environ.pop(k,None)
        os.environ.update(old)
def runtime_profile():
    from alfa_runtime import PROFILE
    return h(dict(PROFILE))
def legal_identity(ident):
    return (type(ident) is dict and set(ident)=={'repo_id','repo','ref','workflow','build','run','attempt'} and
        ident['repo_id']==1503999681 and ident['repo']==REPO and ident['ref']==MAIN and
        ident['workflow']==REPO+'/.github/workflows/alfa-paper.yml@'+MAIN and oid(ident['build'],40) and
        exact_pos(ident['run']) and type(ident['attempt']) is int and ident['attempt']==1)
@dataclass(frozen=True)
class Capture:
    primary: object
    stage: bytes|None
    status: str
def capture_one(runner,args,kw,ident,*,observer=observe_one,feed_context=native.capture_feed,typed_fetch=None,market_witness=None):
    # Private errors must never cause another market scan or override original primary exceptions.
    # No GitHub/App/OIDC credentials are injected into this invocation by its enclosing workflow step.
    if any(os.environ.get(x) for x in ('GH_TOKEN','GITHUB_TOKEN','ALFA_SHADOW_SINK_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY')):
        # Workflow must scrub these env variables *before* the primary scanner; never pass them through.
        for name in ('GH_TOKEN','GITHUB_TOKEN','ALFA_SHADOW_SINK_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY'):os.environ.pop(name,None)
    if not legal_identity(ident):return Capture(runner(*args,**kw),None,'PRIMARY_ONLY')
    try:ctx=feed_context();feed=ctx.__enter__()
    except Exception:return Capture(runner(*args,**kw),None,'PRIMARY_ONLY')
    try:result=observer(runner,args,kw,str(ident['run']))
    except BaseException as exc:
        try:ctx.__exit__(type(exc),exc,exc.__traceback__)
        except BaseException:pass
        raise
    try:
        ctx.__exit__(None,None,None)
        ok(result.status=='NATIVE_OBSERVATION_STAGED' and type(result.stage) is bytes,'RAW_DECISIONS_UNAVAILABLE')
        import mexc_multi_scanner as sc
        ok(len(feed)==1 and type(feed[0]) in (tuple,list) and len(feed[0])==4 and feed[0][0] is sc,'NATIVE_FEED_UNAVAILABLE')
        # If used, the D-only funding witness wrapped the SAME original fetch. Never changes A/B/C inputs.
        dfeed=None
        if typed_fetch:
            try:
                sealed=typed_fetch.seal(feed)
                ok(len(sealed)==1 and sealed[0][0] is sc,'D_WITNESS')
                dfeed=sealed[0][2]
            except Exception:dfeed=None
        provenance=None
        if market_witness:
            try:provenance=market_witness.annotate(feed,result.state)
            except Exception:pass
        _,state,inputs,flow=feed[0];pd=only_safely(result.stage);ts=result.state['updated_ts']
        from alfa_runtime import PROFILE
        ok(all(os.environ.get(k)==v for k,v in PROFILE.items()),'HOLD_UNPINNED_EFFECTIVE_PROFILE')
        ok(state['updated_ts']==ts==pd['asof_ts'] and pd['ordinary_run']==ident['run'],'MIXED_NATIVE_SOURCE')
        obj={'kind':KIND,'ident':ident,'ts':ts,'profile_sha256':runtime_profile(),'public_state_sha256':digest(raw(result.state)),
            'frame':[state,inputs,flow],'market_provenance':provenance,'d_typed_inputs':dfeed,'decisions':pd}
        return Capture(result.state,encoded(obj),'PRIVATE_NATIVE_STAGE_ONLY')
    except Exception:return Capture(result.state,None,'PRIMARY_COMMITTED_PRIVATE_UNKNOWN')

@dataclass(frozen=True)
class VerifiedFrame:
    sealed_bytes:bytes
    source_sha256:str
    complete:bool

def source_record(stage,public_bytes,source,claims,*,audited_build,attest,phase='completed'):
    ok(phase in ('completed','postpersist-provisional'),'HOLD_SOURCE_PHASE')
    # attest validates this exact stage's independently issued signature, not a caller boolean/sha;
    # source comes from audited GitHub GET against source commit/job, NEVER from stage or a push input.
    row=only_safely(stage);ident=row['ident'];sid=digest(stage)
    ok(set(row)=={'kind','ident','ts','profile_sha256','public_state_sha256','frame','decisions','d_typed_inputs','market_provenance'} and
       row['kind']==KIND and legal_identity(ident) and row['profile_sha256']==runtime_profile() and ident['build']==audited_build,'HOLD_STAGE_IDENTITY')
    attest(claims,stage_sha256=sid,run=ident['run'],reviewed_build=audited_build)
    ok(type(public_bytes) is bytes and len(public_bytes)<=LIMIT and type(source) is dict and
       source['repo_id']==1503999681 and source['ref']==SOURCE and source['run']==ident['run'] and
       source['run_attempt']==1 and type(source['run_attempt']) is int and source['build']==audited_build and
       oid(source['commit'],40) and oid(source['parent'],40) and source['commit']!=source['parent'] and
       source['git_blob']==hashlib.sha1(b'blob '+str(len(public_bytes)).encode()+b'\0'+public_bytes).hexdigest() and
       source['bytes_sha256']==digest(public_bytes) and type(source['lifetime']) is list and len(source['lifetime'])==2 and all(exact_pos(v) for v in source['lifetime']) and
       oid(source.get('memory_blob'),40) and source['run_completed_success'] is (phase=='completed') and (phase=='completed' or exact_pos(source.get('job'))) and
       source['persisted_exact_commit'] is True,'HOLD_SOURCE_ATTRIBUTION')
    pub=json.loads(public_bytes);dec=row['decisions'];frame=row['frame']
    ok(pub.get('main_status')=='OK' and pub.get('alfa_runtime',{}).get('mode')=='PAPER' and
       pub['health']['run_id']==str(ident['run']) and pub['health']['run_attempt']=='1' and
       pub['updated_ts']==row['ts']==dec['asof_ts'] and dec['ordinary_run']==ident['run'] and
       dec['primary_state_semantic_sha256']==row['public_state_sha256']==digest(raw(pub)) and
       dec['main_observer_sha256']==digest(raw(pub['main_summary']['decision_audit'])) and
       type(frame) is list and len(frame)==3 and frame[0]['updated_ts']==row['ts'] and
       type(frame[1]) is dict and set(frame[1])=={r['symbol'] for r in pub['instruments']} and len(frame[1])==7,
       'HOLD_SOURCE_MISMATCH')
    if dec.get('version')=='ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2':
        validate_stage_v2(dec)
    else:ok(dec.get('version')=='ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V1','HOLD_PRIVATE_OBSERVER_VERSION')
    return VerifiedFrame(stage,digest(encoded(source)),phase=='completed')
def seed(segment,gen,anchor,genesis_ts):
    ok(oid(segment,64) and oid(anchor,40) and exact_pos(genesis_ts) and gen['segment_id']==segment and
       set(gen)=={'version','segment_id','legacy_archive_digest','separate_from_prior_realized','native_abc_genesis','native_cycles','settled_funding','funding_provenance','d_activation','models'} and
       gen['version']=='ALFA_NEW_INDEPENDENT_SEGMENT_GENESIS_V1' and oid(gen['legacy_archive_digest'],64) and
       gen['settled_funding'] is None and gen['funding_provenance']=='UNKNOWN_UNTIL_NATIVE_SETTLEMENT' and
       gen['d_activation']=='HOLD_PENDING_INDEPENDENT_NATIVE_FEED_AND_APPROVED_D_MODULE' and
       gen['native_abc_genesis']==native.new_ledger() and type(gen['native_cycles']) is int and gen['native_cycles']==0 and
       gen.get('separate_from_prior_realized') is True and set(gen['models'])==set('ABCD') and
       all(gen['models'][x]=={'segment_book_id':h([segment,x]),'opening_usdt':100,'stage':'NOT_ADVANCED','economic_results':None} for x in 'ABCD'),
       'HOLD_FOREIGN_OR_NONEMPTY_GENESIS')
    return {'kind':RCPT,'segment':segment,'ordinal':0,'source':anchor,'run':None,'asof_ts':genesis_ts,'previous_sha256':None,'abc':native.new_ledger(),'last_observation_digest':None,'first_gap':None}
def advance_abc(prior,*,expected_prior_sha256,verified_stage,source,initial_ancestry=None,previous_confirmation=None):
    # Both inputs have separate required upstream authorities: previous immutable private head and issuer-authenticated frame.
    ok(type(verified_stage) is VerifiedFrame and verified_stage.source_sha256==digest(encoded(source)),'HOLD_CHANGED_SOURCE')
    row=only_safely(verified_stage.sealed_bytes)
    ok(type(prior) is dict and prior.get('kind')==RCPT and digest(encoded(prior))==expected_prior_sha256 and oid(prior['segment'],64),'HOLD_PRIOR_OR_SEGMENT')
    n=prior['ordinal'];run=row['ident']['run'];ts=row['ts'];abc=copy.deepcopy(prior['abc'])
    native._validate(abc)
    ok(type(n) is int and n>=0 and n==len(abc['receipts']) and (n==0 and abc==native.new_ledger() or n>0 and abc['last_ts']==prior['asof_ts'])
       and oid(prior['source'],40) and source['commit']!=prior['source'] and run!=prior['run'] and ts>prior['asof_ts'],'HOLD_REPLAY_OR_CHRONOLOGY')
    if n>0:
        ok(type(prior.get('lifetime')) is list and prior['lifetime'][0]==source['lifetime'][0] and prior['lifetime'][1]+1==source['lifetime'][1],'HOLD_LIFETIME_CURSOR')
        if prior.get('source_confirmation')!='RUN_COMPLETED':
            ok(type(previous_confirmation) is PublicCompletion and previous_confirmation.prior_sha256==expected_prior_sha256 and previous_confirmation.source_commit==prior['source'] and previous_confirmation.run==prior['run'],'HOLD_PREVIOUS_RUN_UNCONFIRMED')
    gap=prior['first_gap']
    if source['parent']!=prior['source']:
        g=initial_ancestry
        ok(n==0 and type(g) is dict and g.get('direct_compare_verified') is True and g['base']==g['merge_base']==prior['source']
           and g['head']==source['parent'] and g['behind']==0 and exact_pos(g['ahead']) and oid(g.get('receipt_sha256'),64),'HOLD_SOURCE_GAP')
        gap={'status':'UNKNOWN_NOT_BACKFILLED','from_source_only':prior['source'],'to_parent':source['parent'],'intervening_commits':g['ahead'],
            'intervening_trades':None,'intervening_net_usdt':None,'prior_financial_ticks':0,'ancestry_receipt_sha256':g['receipt_sha256']}
    else:ok(initial_ancestry is None,'HOLD_UNEXPECTED_GAP')
    import mexc_multi_scanner as sc
    st,inputs,flow=row['frame'];feed=[(sc,st,inputs,flow)]
    if row.get('d_typed_inputs') is not None:
        from economic_d_bridge import feed as checked_feed
        try:feed,_=checked_feed(row)
        except Hold:pass # never replace the original ABC frame with a mutated D input
    with use_reviewed_profile(),open(os.devnull,'w') as mute,contextlib.redirect_stdout(mute),contextlib.redirect_stderr(mute):
        native.advance_ledger(abc,feed,ts)
    native._validate(abc)
    ok(len(abc['receipts'])==n+1 and abc['last_ts']==ts,'HOLD_NO_ECONOMIC_ADVANCE')
    return {'kind':RCPT,'segment':prior['segment'],'ordinal':n+1,'source':source['commit'],'run':run,'asof_ts':ts,
        'previous_sha256':expected_prior_sha256,'abc':abc,'last_observation_digest':digest(encoded(row)),
        'first_gap':gap,'lifetime':source['lifetime'],'source_identity':h([1503999681,'87ce9395a35a493788c238a09162ebd1','V168_PROFIT_5_7',*source['lifetime']]),'source_job':source.get('job'),'source_build':source['build'],'source_blob':source['git_blob'],'source_memory_blob':source['memory_blob'],'source_confirmation':('RUN_COMPLETED' if verified_stage.complete else 'PROVISIONAL_UNTIL_FRESH_RUNNER_CONFIRMS_PUBLIC_SUCCESS')}


@dataclass(frozen=True)
class PublicCompletion:
    prior_sha256:str
    source_commit:str
    run:int

def confirm_predecessor(prior,source_run,source_job,public_commit,*,expected_prior_sha256):
    # Source objects must be fetched through narrowly pinned GitHub GETs by an independent fresh runner.
    ok(digest(encoded(prior))==expected_prior_sha256 and prior.get('source_confirmation')=='PROVISIONAL_UNTIL_FRESH_RUNNER_CONFIRMS_PUBLIC_SUCCESS','HOLD_CONFIRM_SCOPE')
    r=source_run;j=source_job;c=public_commit
    ok(r.get('id')==prior['run'] and r.get('event')=='workflow_dispatch' and r.get('run_attempt')==1 and
       r.get('head_sha')==prior['source_build'] and r.get('head_branch')=='main' and r.get('path')=='.github/workflows/alfa-paper.yml' and
       r['repository']['id']==1503999681 and r['head_repository']['id']==1503999681 and r.get('status')=='completed' and r.get('conclusion')=='success' and
       j.get('id')==prior['source_job'] and j.get('name')=='paper' and j.get('run_id')==prior['run'] and j.get('run_attempt')==1 and
       j.get('head_sha')==prior['source_build'] and j.get('status')=='completed' and j.get('conclusion')=='success' and
       c.get('sha')==prior['source'] and len(c['parents'])==1,'HOLD_PREDECESSOR_NATIVE_RESULT')
    steps=[x for x in j.get('steps',[]) if x.get('name')=='Persist only after a successful, explicitly requested cycle']
    ok(len(steps)==1 and steps[0].get('status')=='completed' and steps[0].get('conclusion')=='success','HOLD_PREDECESSOR_PERSIST')
    return PublicCompletion(expected_prior_sha256,prior['source'],prior['run'])
