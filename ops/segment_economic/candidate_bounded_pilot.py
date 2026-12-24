"""OFF-only, bounded source receipt successor planner. No IO, credentials, or writes.

Inputs MUST be obtained by a separately authenticated, independently audited host
from protected authorization, provider API listings/jobs/logs and private byte
readbacks (not dispatch parameters or self-asserted booleans). This pure module
validates consistency, not provenance; it is not a writer capability. No host
or scanner integration is provided. A HOLD is terminal for this permit.
"""
from hashlib import sha256
import json
import re

REPO = 1503999681
WORKFLOW = 461041859
PATH = '.github/workflows/alfa-paper.yml'
OWNER = 286479969
GEN_RUN = 51516745716
GEN_NUMBER = 2862
GEN_BUILD = '02c9ac19daebe5feb32a5bdc11f9ed64b978d18e'
GEN_SOURCE = '5f87fbf26b1b139d166826942112272cb7cbe97d'
GEN_READER = 51517249536
GEN_READER_WF = 463515578
GEN_READER_PATH = '.github/workflows/alfa-private-economic.yml'
GEN_READER_JOB = 159212395967
GEN_STEP = 'Confirm one private candidate receipt and original completed native run, no write'
BASELINE = 'fa9a9df98a8b6b3a64f424c8581529c1d92ba6a9'
VERSION = 'ALFA_CANDIDATE_BOUNDED_SUCCESSOR_V1'
AUTO = 'ALFA_CANDIDATE_AUTO_WORKFLOW_RUN_V1'
ACK_PREFIX = VERSION + ' ACK '
class Hold(ValueError):
    pass

# Fixed public labels only. Never include exception text, payload, IDs, paths,
# tokens or private hashes. A label describes the last guard/stage, not a
# reconstructed explanation when a provider result is ambiguous.
AUTO_DIAGNOSTICS=frozenset({
    'AUTO_PREFLIGHT_CHECK','AUTO_PRIOR_ACK_CHECK','AUTO_FUTURE_SOURCE_CREATED',
    'AUTO_LOCAL_MARKER_CHECK','AUTO_WRITER_LANE_CHECK','AUTO_SOURCE_ATTESTATION_CHECK',
    'AUTO_READER_LANE_CHECK','AUTO_READER_GENESIS_CHECK','AUTO_READER_SOURCE_LIST_CHECK',
    'AUTO_READER_PRIOR_ACK_CHECK','AUTO_READER_PRIVATE_CHAIN_CHECK','AUTO_READER_PRIOR_RECEIPT_CHECK',
    'AUTO_READER_CURRENT_SOURCE_CHECK','AUTO_READER_ANCESTRY_CHECK','AUTO_READER_FINAL_REFS_CHECK',
    'AUTO_READER_FINAL_LISTING_CHECK','AUTO_READER_PLAN_CHECK','AUTO_STAGE_BUILD_CHECK',
    'AUTO_ORIGINAL_SCOPE_CHECK','AUTO_PRE_RESERVATION_CHECK','AUTO_PUBLIC_RESERVATION_ATTEMPT_UNKNOWN',
    'AUTO_AFTER_PUBLIC_RESERVATION_CHECK','AUTO_PRIVATE_RESERVATION_ATTEMPT_UNKNOWN',
    'AUTO_BEFORE_CAS_CHECK','AUTO_CAS_ATTEMPT_UNKNOWN','AUTO_POST_CAS_READBACK_CHECK',
    'AUTO_BEFORE_RESERVE_WITNESS_CHECK','AUTO_BEFORE_RESERVE_SOURCE_LIST_DRIFT',
    'AUTO_BEFORE_RESERVE_VERIFIER_LIST_DRIFT','AUTO_BEFORE_RESERVE_ACK_DRIFT',
    'AUTO_BEFORE_CAS_WITNESS_CHECK','AUTO_BEFORE_CAS_SOURCE_LIST_DRIFT',
    'AUTO_BEFORE_CAS_VERIFIER_LIST_DRIFT','AUTO_BEFORE_CAS_ACK_DRIFT',
    'AUTO_SOURCE_LIST_DRIFT','AUTO_VERIFIER_LIST_DRIFT','AUTO_UNKNOWN'
})
class AutoHold(Hold):
    def __init__(self,code):
        self.code=code if type(code) is str and code in AUTO_DIAGNOSTICS else 'AUTO_UNKNOWN'
        super().__init__('HOLD_CANDIDATE_AUTO_NO_RETRY')

def stage_error(enabled,code,exc):
    # Preserve an already validated specific enum, never the raw exception.
    # Manual behavior stays exactly the same.
    if enabled:
        if isinstance(exc,AutoHold):raise exc from None
        raise AutoHold(code) from None
    raise exc

def need(condition):
    if not condition:
        raise Hold('HOLD_CANDIDATE_BOUNDED_SUCCESSOR')

def obj(x, keys):
    need(type(x) is dict and set(x) == set(keys.split()))

def num(x):
    need(type(x) is int and 0 < x < 2**53)
    return x

def oid(x, n=64):
    need(type(x) is str and re.fullmatch('[0-9a-f]{%d}' % n, x) is not None)
    return x

def enc(x):
    return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False)

def h(x):
    return sha256(enc(x).encode()).hexdigest()

def same(x, y):
    return type(x) is type(y) and x == y

def exact(x, y):
    need(same(x, y))

def tip(t):
    # Exact Git objects/hash recomputed from independent ref/byte readbacks.
    obj(t,'head control receipt source ordinal source_run source_number build anchor')
    oid(t['head'],40); oid(t['source'],40); oid(t['build'],40)
    oid(t['control']); oid(t['receipt']); num(t['ordinal'])
    num(t['source_run']); num(t['source_number'])
    exact(t['anchor'],BASELINE)
    return t

def tip_commitment(t):
    return h([VERSION,'tip',tip(t)])

def is_auto(permit):
    return type(permit) is dict and permit.get('mode')==AUTO

def run(r, *, run_id, number, build, workflow, path, completed, event='workflow_dispatch'):
    # Normalized actual GitHub REST metadata; timestamps are UTC epoch seconds.
    obj(r,'id number build workflow path repo head_repo actor trigger attempt event branch status conclusion created updated')
    for k in ('id','number','workflow','repo','head_repo','actor','trigger','attempt','created','updated'):
        num(r[k])
    for k,v in dict(id=run_id,number=number,build=build,workflow=workflow,path=path,
                    repo=REPO,head_repo=REPO,actor=OWNER,trigger=OWNER,attempt=1,
                    event=event,branch='main').items():
        exact(r[k],v)
    exact(r['status'],'completed' if completed else 'in_progress')
    exact(r['conclusion'],'success' if completed else None)
    need(r['created'] <= r['updated'])

def verifier_run(row,permit,*,completed,source_run=None,source_number=None):
    # AUTO workflow_run actor must be independently REST-confirmed owner, not
    # an assumed service actor. A different provider actor is fail-closed.
    if is_auto(permit):
        exact(permit['verifier_path'],'.github/workflows/alfa-candidate-bounded-auto-verify.yml')
        exact(permit['verifier_step'],'Read private receipt')
        d=dict(row)
        source_id=num(d.pop('auto_source_run'));number=num(d.pop('auto_source_number'))
        if source_run is not None:exact(source_id,source_run)
        if source_number is not None:exact(number,source_number)
        event='workflow_run'
    else:
        d=row;event='workflow_dispatch'
    run(d,run_id=num(d['id']),number=num(d['number']),build=permit['build'],
        workflow=permit['verifier_workflow'],path=permit['verifier_path'],completed=completed,event=event)

def check_job(j,r,*,step,job_id=None):
    obj(j,'id run_id attempt build name status conclusion started completed steps')
    num(j['id']); num(j['started']); num(j['completed'])
    if job_id is not None: exact(j['id'],job_id)
    for k,v in dict(run_id=r['id'],attempt=1,build=r['build'],name='verify',
                    status='completed',conclusion='success').items():
        exact(j[k],v)
    need(r['created']<=j['started']<=j['completed']<=r['updated'])
    need(type(j['steps']) is list)
    found=[]
    for s in j['steps']:
        obj(s,'name status conclusion')
        need(type(s['name']) is str)
        if s['name']==step:found.append(s)
    exact(found,[dict(name=step,status='completed',conclusion='success')])

def ack_value(scope, old_ack, new_tip):
    return h([VERSION,'ack',scope,old_ack,tip_commitment(new_tip)])

def ack_line(scope, old_ack, new_tip):
    new_tip=tip(new_tip)
    data=dict(scope=scope,previous=old_ack,current=ack_value(scope,old_ack,new_tip),
              ordinal=new_tip['ordinal'],source_run=new_tip['source_run'],
              source_number=new_tip['source_number'],source_build=new_tip['build'],
              head_commitment=tip_commitment(new_tip))
    return ACK_PREFIX+enc(data)

def check_log(log, expected):
    need(type(log) is str and len(log)<=2_000_000)
    lines=[x for x in log.splitlines() if ACK_PREFIX in x]
    exact(lines,[expected])

def _plan(permit, protected_digest, current_listing, genesis, history, private_current, compare, now):
    """Return a read-only proposed next binding, or fail closed. Strict cap 3.

    genesis is a freshly independently read original 1/1 receipt.
    history is an ordered list of each successor's source-number API listing,
    independent verifier run/job/log and immutable private tip. private_current
    is latest actual private ref/receipt readback; no caller acceptance flags.
    compare is independently read Git compare on prior verified source and
    current source parent, not a substitute for continuity of economic data.
    """
    obj(permit,'repo workflow path build owner attempt first_number expiry genesis_tip_commitment genesis_ack verifier_workflow verifier_path verifier_step'+(' mode' if is_auto(permit) else ''))
    for k,v in dict(repo=REPO,workflow=WORKFLOW,path=PATH,owner=OWNER,attempt=1).items():
        exact(permit[k],v)
    n=num(permit['first_number']); expiry=num(permit['expiry']); num(now)
    need(n>GEN_NUMBER and 0<expiry-now<=7200)
    build=oid(permit['build'],40); oid(permit['genesis_tip_commitment'])
    previous=oid(permit['genesis_ack'])
    num(permit['verifier_workflow'])
    need(permit['verifier_workflow']!=WORKFLOW and type(permit['verifier_path']) is str
         and permit['verifier_path'].startswith('.github/workflows/') and permit['verifier_path']!=PATH
         and type(permit['verifier_step']) is str and bool(permit['verifier_step']))
    scope=h([VERSION,'permit',permit]); exact(scope,protected_digest)
    obj(genesis,'source reader job tip observed')
    t=tip(genesis['tip'])
    exact(tip_commitment(t),permit['genesis_tip_commitment'])
    for k,v in dict(source=GEN_SOURCE,source_run=GEN_RUN,source_number=GEN_NUMBER,
                    build=GEN_BUILD,ordinal=1).items():exact(t[k],v)
    run(genesis['source'],run_id=GEN_RUN,number=GEN_NUMBER,build=GEN_BUILD,
        workflow=WORKFLOW,path=PATH,completed=True)
    rd=genesis['reader']
    run(rd,run_id=GEN_READER,number=num(rd['number']),build=GEN_BUILD,
        workflow=GEN_READER_WF,path=GEN_READER_PATH,completed=True)
    check_job(genesis['job'],rd,step=GEN_STEP,job_id=GEN_READER_JOB)
    need(genesis['source']['updated']<=rd['created']<=rd['updated']<=now)
    need(0<=now-num(genesis['observed'])<=600)
    need(type(history) is list and len(history)<3)
    seen={GEN_RUN,GEN_READER}
    seen_verifier_numbers={(GEN_READER_WF,rd['number'])}
    seen_jobs={GEN_READER_JOB}
    seen_objects={key:{t[key]} for key in ('head','control','receipt','source')}
    last_end=rd['updated']
    for i,x in enumerate(history):
        obj(x,'source_listing verifier job log tip private_parent private_parent_control private_parent_receipt')
        exact(x['private_parent'],t['head']); exact(x['private_parent_control'],t['control']); exact(x['private_parent_receipt'],t['receipt'])
        t=tip(x['tip'])
        listing=x['source_listing']
        need(type(listing) is list and len(listing)==1)
        source=listing[0]
        run(source,run_id=t['source_run'],number=n+i,build=build,
            workflow=WORKFLOW,path=PATH,completed=True)
        exact(t['source_number'],n+i); exact(t['ordinal'],2+i); exact(t['build'],build)
        for key,objects in seen_objects.items():
            need(t[key] not in objects)
            objects.add(t[key])
        v=x['verifier']
        verifier_run(v,permit,completed=True,source_run=source['id'],source_number=source['number'])
        need(source['id'] not in seen and v['id'] not in seen and source['id']!=v['id'])
        seen.update((source['id'],v['id']))
        check_job(x['job'],v,step=permit['verifier_step'])
        verifier_number=(v['workflow'],v['number'])
        need(verifier_number not in seen_verifier_numbers and x['job']['id'] not in seen_jobs)
        seen_verifier_numbers.add(verifier_number); seen_jobs.add(x['job']['id'])
        need(last_end<=source['created']<=source['updated']<=v['created']<=v['updated']<=now
             and v['updated']-source['updated']<=600)
        check_log(x['log'],ack_line(scope,previous,t))
        previous=ack_value(scope,previous,t); last_end=v['updated']
    if history:need(now-last_end<=600)
    exact(tip(private_current),t)
    need(type(current_listing) is list and len(current_listing)==1)
    r=current_listing[0]; rid=num(r['id'])
    run(r,run_id=rid,number=n+len(history),build=build,workflow=WORKFLOW,path=PATH,completed=False)
    need(rid not in seen and last_end<=r['created']<=r['updated']<=now and now-r['created']<=600)
    obj(compare,'base head merge_base ahead behind current_source run build')
    exact(compare['run'],rid); exact(compare['build'],build)
    exact(compare['base'],t['source']); exact(compare['merge_base'],t['source'])
    oid(compare['head'],40); oid(compare['current_source'],40)
    need(compare['current_source'] not in seen_objects['source'] and compare['current_source']!=compare['head'])
    exact(compare['behind'],0)
    ahead=compare['ahead']; need(type(ahead) is int and 0<=ahead<2**53)
    need((ahead==0)==(compare['head']==t['source']))
    return dict(version=VERSION,scope=scope,ordinal=2+len(history),run=rid,run_number=r['number'],
                build=build,expected_head=t['head'],expected_control=t['control'],
                expected_receipt=t['receipt'],previous_ack=previous,
                source=compare['current_source'],parent=compare['head'],
                gap=dict(status='UNKNOWN_NOT_BACKFILLED' if not history or ahead else 'NO_INTERVENING_SOURCE',
                         sources_between=ahead,intervening_pnl=None,intervening_trade_results=None))

def plan(*args, **kwargs):
    """Single fail-closed public entry point; no write/reservation capability."""
    try:
        return _plan(*args, **kwargs)
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        raise Hold('HOLD_CANDIDATE_BOUNDED_SUCCESSOR') from None
