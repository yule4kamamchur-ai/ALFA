"""Pure planner for a private decision-observation segment; no writer, network or account mutations.
Old private ledger bytes remain untouched. Cannot advance or close an unresolved A/B/C book.
Never equate this journal to execution-capable private A/B/C trading. No additional scanner.
"""
import base64,gzip,io,hashlib
from dataclasses import dataclass
from private_fence import check,hx,index,Hold
import json
OLD_REPO=1505167913
SOURCE_REPO=1503999681
PILOT='refs/heads/target10-abc-v1'
NEW='refs/heads/decision-observation-v1'
SOURCE_REF='refs/heads/alfa-runtime'
OLD_VERSION='ALFA_TARGET10_PRIVATE_TRANSPORT_V1'
def sha(b):return hashlib.sha256(b).hexdigest()
def encode(d):return json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def git_oid(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\x00'+b).hexdigest()
def must_hex(v,n):check(hx(v,n),'HOLD_DIGEST')
def obj(v,kind):check(type(v) is kind,'HOLD_SCHEMA');return v
def ipos(v):return index(v) and v>0

@dataclass(frozen=True)
class Pins:
    repo:int
    ref:str
    commit:str
    git_blob:str
    envelope_sha256:str          # pinned independently from immutable incumbent proof
    ledger_sha256:str            # hash INSIDE same prior envelope, independently compared
    def validate(self):
        check(self.repo==OLD_REPO and self.ref==PILOT and hx(self.commit,40) and hx(self.git_blob,40) and
              hx(self.envelope_sha256,64) and hx(self.ledger_sha256,64),'HOLD_PRIOR_PIN')
@dataclass(frozen=True)
class PublicFrame:
    commit:str
    parent:str
    tree_blob:str
    state_bytes:bytes
    run_id:int
    # Verified by the network adapter from exact protected workflow/run immutable repo id (not caller labels).
    run_source_repo:int
    run_event:str
    run_attempt:int
    run_workflow:str
    running_commit_build:str
    run_status:str
    run_conclusion:str
    run_branch:str
@dataclass(frozen=True)
class Relation:
    base:str
    head:str
    merge_base:str
    behind:int
    ahead:int
    verified_repo:int
@dataclass(frozen=True)
class Prepared:
    catalog:bytes
    observations:bytes
    private_branch:str
    file_paths:tuple

def proof_pilot(raw,pin):
    pin.validate()
    check(type(raw) is bytes and 0<len(raw)<=750000 and git_oid(raw)==pin.git_blob and sha(raw)==pin.envelope_sha256,'HOLD_PILOT_BYTES')
    env=obj(json.loads(raw),dict)
    check(raw==encode(env) and set(env)=={'version','source','sha256','ledger_gzip_b64'} and env['version']==OLD_VERSION
          and env['sha256']==pin.ledger_sha256,'HOLD_PILOT_ENVELOPE')
    try:
        packed=base64.b64decode(env['ledger_gzip_b64'],validate=True)
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as f:pre=f.read(32*1024*1024+1)
    except (OSError,ValueError,EOFError) as e:raise Hold('HOLD_PILOT_GZIP') from None
    check(len(pre)<=32*1024*1024 and sha(pre)==pin.ledger_sha256,'HOLD_PILOT_LEDGER_DIGEST')
    ledger=obj(json.loads(pre),dict)
    check(encode(ledger)==pre and set(ledger.get('books',{}))=={'A','B','C'} and type(ledger.get('receipts')) is list
          and len(ledger['receipts'])==3 and not ledger.get('archives'),'HOLD_EXPECT_EXACT_PILOT')
    previous=None
    for r in ledger['receipts']:
        check(type(r) is dict and r.get('previous_ts')==previous and ipos(r.get('asof_ts')) and
              (previous is None or r['asof_ts']>previous),'HOLD_PILOT_CHRONOLOGY');previous=r['asof_ts']
    src=obj(env['source'],dict)
    check(ledger['last_ts']==previous==src.get('asof_ts') and ipos(src.get('run_id')) and hx(src.get('public_commit'),40)
          and hx(src.get('public_parent'),40) and src['public_commit']!=src['public_parent'],'HOLD_PILOT_SOURCE')
    books={}
    for name in ('A','B','C'):
        book=obj(ledger['books'][name],dict)
        check(book.get('cycles')==3 and book.get('started_ts')==ledger['receipts'][0]['asof_ts'] and book.get('last_run_ts')==previous
            and book.get('_v168_asof')==previous and bool(book.get('_v167_slots')),'HOLD_PILOT_BOOK_CURSOR')
        active=[v for k,v in book.items() if k.endswith('_active') and v]
        check(all(type(v) is dict and v.get('phase') in ('OPEN','PENDING_LIMIT') for v in active),'HOLD_UNKNOWN_ACTIVE_PHASE')
        books[name]={'book_bytes_sha256':sha(encode(book)),'open_at_cutoff':sum(v['phase']=='OPEN' for v in active),
          'pending_at_cutoff':sum(v['phase']=='PENDING_LIMIT' for v in active),
          'status':'FROZEN_NO_NATIVE_OUTCOMES','result_through_gap':None}
    return src,books

def source_proof(new):
    check(type(new) is PublicFrame and new.run_source_repo==SOURCE_REPO and new.run_event=='workflow_dispatch' and new.run_attempt==1
          and new.run_status=='completed' and new.run_conclusion=='success' and new.run_branch=='main' and new.run_workflow=='.github/workflows/alfa-paper.yml' and ipos(new.run_id) and hx(new.commit,40) and
          hx(new.parent,40) and new.commit!=new.parent and hx(new.running_commit_build,40)
          and type(new.state_bytes) is bytes and 0<len(new.state_bytes)<=32*1024*1024 and git_oid(new.state_bytes)==new.tree_blob,
          'HOLD_SOURCE_TREE_OR_RUN')
    state=obj(json.loads(new.state_bytes),dict);health=state.get('health');meta=state.get('alfa_runtime')
    check(type(health) is dict and health.get('run_id')==str(new.run_id) and health.get('run_attempt')=='1' and health.get('source')=='GITHUB_ACTIONS'
       and state.get('main_status')=='OK' and type(meta) is dict and meta.get('mode')=='PAPER' and
       meta.get('instance')=='87ce9395a35a493788c238a09162ebd1' and ipos(state.get('updated_ts')),'HOLD_SOURCE_HEALTH')
    return state['updated_ts']

def plan(raw,old,new,revision,destination_repo,destination_ref,destination_private):
    check(destination_repo==OLD_REPO and destination_private is True and destination_ref==NEW and destination_ref!=PILOT,'HOLD_NO_PRIVATE_SEPARATION')
    src,books=proof_pilot(raw,old);now=source_proof(new)
    check(type(revision) is Relation and revision.verified_repo==SOURCE_REPO and revision.base==src['public_commit'] and
          revision.head==new.commit and revision.merge_base==revision.base and revision.behind==0 and
          ipos(revision.ahead) and revision.ahead>1 and now>src['asof_ts'] and new.run_id!=src['run_id'] and new.parent!=revision.base,'HOLD_GAP_PROOF')
    catalog=encode({'version':'ALFA_DECISION_CUTOVER_V1','private_archive':{'ref':PILOT,'commit':old.commit,'blob':old.git_blob,
        'envelope_sha256':old.envelope_sha256,'inner_sha256':old.ledger_sha256,'unchanged_observed_records':3},'books_at_cutoff':books,
        'gap':{'known_through':src['asof_ts'],'first_new_observation':now,'intervening_Git_commits':revision.ahead-1,
               'missing_scanner_cycles':None,'executions':None,'net_pnl':None,'status':'UNKNOWN_NOT_BACKFILLED'},
        'can_manage_existing_positions':False,'can_create_or_count_trade':False})
    key=sha(encode([SOURCE_REPO,SOURCE_REF,new.commit,new.run_id,new.tree_blob]))
    observed=encode({'version':'ALFA_DECISION_SOURCE_OBS_V1','record_id':key,'source_commit':new.commit,'public_parent':new.parent,
        'public_build':new.running_commit_build,'public_state_blob':new.tree_blob,'source_sha256':sha(new.state_bytes),'ordinary_run':new.run_id,
        'asof_ts':now,'catalog_sha256':sha(catalog),'candidate_coverage':'UNKNOWN_NOT_CAPTURED','candidates':None,
        'fill_count':None,'net_pnl':None,'management':'NOT_RUN','kind':'PUBLIC_SOURCE_RECEIPT_ONLY'})
    return Prepared(catalog,observed,NEW,('decision-observation/v1/baseline.json','decision-observation/v1/records/'+key+'.json'))
