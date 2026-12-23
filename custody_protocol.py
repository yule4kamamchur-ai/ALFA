"""Pure fail-closed contract for isolated private TARGET10 custody, no network or writes.

Real transport must separately verify exact private repository/issue identity, role-scoped
GitHub token, canonical comment IDs/actor and actual immutable commit/blob readback.
This module does not authorize any ledger or witness side effect.
"""
from __future__ import annotations
import hashlib,json,re
from dataclasses import dataclass

BRANCH='refs/heads/t10-ledger-v1';PILOT_BRANCH='refs/heads/t10-pilot-v1';VERSION='T10_CUSTODY_R1';REPO_ID=1508176140;BOT_ACTOR_ID=41898282
class Hold(RuntimeError):pass

def require(ok,why):
    if not ok:raise Hold(why)
def valid_hex(n,v):return type(v) is str and bool(re.fullmatch('[a-f0-9]{'+str(n)+'}',v))
def oid(v):return valid_hex(40,v)
def hash256(v):return valid_hex(64,v)
def positive(v):return type(v) is int and v>0
def canonical(d):return json.dumps(d,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')
def digest(d):return hashlib.sha256(canonical(d)).hexdigest()
def seal(body):return {**body,'digest':digest(body)}
def unseal(r):
    require(type(r) is dict and hash256(r.get('digest')),'HOLD_WITNESS_SCHEMA')
    body={k:v for k,v in r.items() if k!='digest'}
    require(digest(body)==r['digest'],'HOLD_WITNESS_HASH');return body
@dataclass(frozen=True)
class Scope:
    repository_id:int;issue_id:int;genesis_digest:str;config_hash:str;branch:str=BRANCH;actor_id:int=BOT_ACTOR_ID
    def valid(self):
        require(self.repository_id==REPO_ID and positive(self.issue_id) and hash256(self.genesis_digest) and hash256(self.config_hash) and self.branch in (BRANCH,PILOT_BRANCH) and positive(self.actor_id),'HOLD_SCOPE_PIN')
    def body(self):return {'version':VERSION,'repository_id':self.repository_id,'issue_id':self.issue_id,'branch':self.branch,'config_hash':self.config_hash,'actor_id':self.actor_id}

def genesis(repo_id,issue_id,config_hash,head,source_sha,source_ts,branch=BRANCH,actor_id=BOT_ACTOR_ID):
    require(repo_id==REPO_ID and positive(issue_id) and hash256(config_hash) and oid(head) and oid(source_sha) and positive(source_ts) and branch in (BRANCH,PILOT_BRANCH) and positive(actor_id),'HOLD_GENESIS_SCHEMA')
    return seal({'version':VERSION,'repository_id':repo_id,'issue_id':issue_id,'branch':branch,'config_hash':config_hash,'actor_id':actor_id,
                 'kind':'GENESIS','seq':0,'head':head,'source_sha':source_sha,'source_ts':source_ts})

def extract_verified_comments(scope,comments,*,complete):
    """Read adapter must verify API route, private repo and issue id independently.

    Require full ordered pagination; body mutation after creation is never accepted.
    An absent or edited/reordered chain must HOLD, not bootstrap.
    """
    scope.valid();require(complete is True and type(comments) is list and comments,'HOLD_COMMENT_PAGINATION')
    records=[];last_id=0
    for c in comments:
        require(type(c) is dict and positive(c.get('id')) and c['id']>last_id and c.get('user',{}).get('id')==scope.actor_id
                and type(c.get('created_at')) is str and c['created_at']==c.get('updated_at')
                and type(c.get('body')) is str and len(c['body'])<=4096,'HOLD_COMMENT_IDENTITY')
        try: body=json.loads(c['body'])
        except ValueError as exc:raise Hold('HOLD_COMMENT_SCHEMA') from exc
        require(type(body) is dict,'HOLD_COMMENT_SCHEMA');records.append(body);last_id=c['id']
    replay(scope,records);return records

def replay(scope,records):
    """Given all comment bodies after actor/ID/pagination verification, reconstruct witness tip."""
    scope.valid();require(type(records) is list and len(records)>0,'HOLD_WITNESS_MISSING')
    g=unseal(records[0]);common=scope.body()
    require(records[0]['digest']==scope.genesis_digest and set(g)==set(common)|{'kind','seq','head','source_sha','source_ts'}
            and all(g[k]==v for k,v in common.items()) and g['kind']=='GENESIS' and g['seq']==0 and oid(g['head']) and oid(g['source_sha']) and positive(g['source_ts']),'HOLD_GENESIS_PIN')
    tip=records[0];pending=None;seen_runs=set()
    for record in records[1:]:
        b=unseal(record);require(all(b.get(k)==v for k,v in common.items()),'HOLD_WITNESS_SCOPE')
        if pending is None:
            required=set(common)|{'kind','seq','prev_ack','expected_head','source_start','source_end','source_end_ts','source_receipts_sha256','manifest_sha256','run_id'}
            require(set(b)==required and b['kind']=='RESERVE' and b['seq']==tip['seq']+1 and b['prev_ack']==tip['digest'] and
                    b['expected_head']==tip['head'] and b['source_start']==tip['source_sha'] and oid(b['source_end']) and b['source_end']!=tip['source_sha'] and
                    positive(b['source_end_ts']) and b['source_end_ts']>tip['source_ts'] and hash256(b['source_receipts_sha256']) and hash256(b['manifest_sha256']) and positive(b['run_id']) and b['run_id'] not in seen_runs,'HOLD_RESERVATION_CHAIN')
            seen_runs.add(b['run_id']);pending=record
        else:
            required=set(common)|{'kind','seq','prev_ack','reservation','head','parent','source_sha','source_ts','manifest_sha256','run_id'}
            require(set(b)==required and b['kind']=='ACK' and b['seq']==pending['seq'] and b['prev_ack']==tip['digest'] and
                    b['reservation']==pending['digest'] and oid(b['head']) and b['head']!=pending['expected_head'] and b['parent']==pending['expected_head'] and
                    b['source_sha']==pending['source_end'] and b['source_ts']==pending['source_end_ts'] and b['manifest_sha256']==pending['manifest_sha256'] and b['run_id']==pending['run_id'],'HOLD_ACK_CHAIN')
            tip=record;pending=None
    return tip,pending

def plan_reserve(scope,records,current_head,source_end,source_ts,receipt_hash,manifest_hash,run_id):
    tip,pending=replay(scope,records)
    require(pending is None,'HOLD_PENDING_RESERVATION')
    require(current_head==tip['head'],'HOLD_LEDGER_WITNESS_DIVERGENCE')
    body={**scope.body(),'kind':'RESERVE','seq':tip['seq']+1,'prev_ack':tip['digest'],'expected_head':current_head,
          'source_start':tip['source_sha'],'source_end':source_end,'source_end_ts':source_ts,'source_receipts_sha256':receipt_hash,
          'manifest_sha256':manifest_hash,'run_id':run_id}
    candidate=seal(body);replay(scope,records+[candidate]);return candidate

def permit_append(scope,records,current_head,expected_reservation,manifest_hash,run_id):
    _,pending=replay(scope,records)
    require(pending is not None and pending['digest']==expected_reservation and pending['run_id']==run_id,'HOLD_NO_EXACT_RESERVATION')
    require(current_head==pending['expected_head'] and manifest_hash==pending['manifest_sha256'],'HOLD_CAS_OR_PROPOSAL_MISMATCH')
    return pending['expected_head'] # transport must use atomic expectedHeadOid, not force update

def plan_ack(scope,records,*,reservation,actual_head,actual_parent,actual_manifest,run_id,source_sha,source_ts):
    tip,pending=replay(scope,records)
    require(pending is not None and pending['digest']==reservation,'HOLD_NO_ACK_RESERVATION')
    # actual_* MUST originate from immutable GitHub commit/tree/blob readback, never writer assertion.
    candidate=seal({**scope.body(),'kind':'ACK','seq':pending['seq'],'prev_ack':tip['digest'],'reservation':reservation,
                    'head':actual_head,'parent':actual_parent,'manifest_sha256':actual_manifest,'run_id':run_id,
                    'source_sha':source_sha,'source_ts':source_ts})
    replay(scope,records+[candidate]);return candidate
