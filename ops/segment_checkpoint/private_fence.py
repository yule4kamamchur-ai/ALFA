"""Detached bounded recovery protocol, no network/disk, credentials or provider adapter.
A trusted adapter must supply immutable private Git reads and an independent correctly
ordered, gap-detecting latest owner-scoped comment witness; no cached head can assert this.
The three pilot records are never migrated or reset here. No exposure to the scanner.
"""
from dataclasses import dataclass
from hashlib import sha256
import json,re

class Hold(Exception): pass
def check(value,code):
    if not value:raise Hold(code)
def h(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def hx(value,n):
    return type(value) is str and len(value)==n and re.fullmatch('[0-9a-f]+',value) and value!='0'*n
def index(value):return type(value) is int and 0<=value<=2**53-1

@dataclass(frozen=True)
class Scope:
    repository_id:int
    installation_id:int
    actor_id:int
    epoch:str
    anchor:str
    baseline_head:str
    baseline_ordinal:int
    baseline_seal:str
    baseline_data_digest:str
    def validate(self):
        check(all(index(v) and v>0 for v in (self.repository_id,self.installation_id,self.actor_id)) and
          all(hx(v,40) for v in (self.anchor,self.baseline_head)) and hx(self.epoch,32) and
          index(self.baseline_ordinal) and hx(self.baseline_seal,64) and hx(self.baseline_data_digest,64),'HOLD_SCOPE')
    def fields(self):
        self.validate();return [self.repository_id,self.installation_id,self.actor_id,self.epoch,self.anchor,self.baseline_head,self.baseline_ordinal,self.baseline_seal,self.baseline_data_digest]

@dataclass(frozen=True)
class Step:
    n:int
    prev:str
    prev_seal:str
    source_cycle:str        # stable source identity not payload-derived
    source_commit:str       # authenticated public/private provenance by coordinator
    statement_digest:str    # verified signed stage, already checked by caller upstream
    old_data_digest:str
    new_data_digest:str
    def validate(self,scope):
        scope.validate()
        check(index(self.n) and self.n>scope.baseline_ordinal and hx(self.prev,40) and hx(self.source_commit,40) and
              all(hx(v,64) for v in (self.prev_seal,self.source_cycle,self.statement_digest,self.old_data_digest,self.new_data_digest)),
              'HOLD_BAD_STEP')
    def seal(self,scope):
        self.validate(scope);return h(['PR13_FENCE_V1',scope.fields(),self.n,self.prev,self.prev_seal,self.source_cycle,
                            self.source_commit,self.statement_digest,self.old_data_digest,self.new_data_digest])
    def tags(self,scope):
        self.validate(scope)
        return tuple('refs/tags/alfa-fence-'+h(['PR13_FENCE_V1',scope.fields(),kind,val])
                      for kind,val in [('ordinal',self.n),('cycle',self.source_cycle)])
    def marker(self,scope):return ('ALFA_PR13_PRE_V1',self.n,self.seal(scope))

@dataclass(frozen=True)
class Checkpoint:
    head:str
    git_parent:str|None
    data_digest:str
    record:Step|None    # parsed ONLY from same immutable Git commit; not from new candidate
@dataclass(frozen=True)
class Witness:
    id:int
    actor:int
    anchor:str
    marker:tuple
    unchanged:bool
@dataclass(frozen=True)
class Tail:
    latest:Witness|None
    complete:bool      # owned by locked-down host adapter, not supplied by dispatch inputs
    private_scope:tuple
@dataclass(frozen=True)
class ScopeRead:
    private:bool
    repository_id:int
    installation_id:int
    actor_id:int
    anchor:str
def scope_tuple(s):return (s.repository_id,s.installation_id,s.actor_id,s.anchor,s.epoch)
def typed(t):return type(t) is tuple and len(t)==3 and t[0]=='ALFA_PR13_PRE_V1' and index(t[1]) and hx(t[2],64)
def witness(w,s):
    check(type(w) is Witness and index(w.id) and w.id>0 and w.actor==s.actor_id and
        w.anchor==s.anchor and w.unchanged is True and typed(w.marker),'HOLD_WITNESS_PROVENANCE')
    return w

def consistent(io,s):
    s.validate()
    check(io.scope()==ScopeRead(True,s.repository_id,s.installation_id,s.actor_id,s.anchor),'HOLD_PRIVATE_AUTHORITY')
    t=io.tail()
    check(type(t) is Tail and t.private_scope==scope_tuple(s) and t.complete is True,'HOLD_INCOMPLETE_WITNESS_TAIL')
    cp=io.tip()
    check(type(cp) is Checkpoint and hx(cp.head,40) and hx(cp.data_digest,64),'HOLD_BAD_CHECKPOINT')
    if cp.record is None:
        check(cp.head==s.baseline_head and cp.data_digest==s.baseline_data_digest and t.latest is None,'HOLD_LEDGER_OR_WITNESS_REWOUND')
        n,seal=s.baseline_ordinal,s.baseline_seal
    else:
        v=cp.record
        check(type(v) is Step and cp.git_parent==v.prev and cp.data_digest==v.new_data_digest,'HOLD_IMMUTABLE_BINDING')
        v.validate(s);w=witness(t.latest,s)
        check(w.marker==v.marker(s),'HOLD_LEDGER_OR_WITNESS_REWOUND')
        check(all(io.target(k)==v.prev for k in v.tags(s)),'HOLD_TAG_RESERVATION_REWOUND')
        n,seal=v.n,v.seal(s)
    # Independent second observation around reads; successful mutation may only be attempted
    # with immutable expected parent and two exclusive create-if-absent keys below.
    check(t==io.tail() and cp==io.tip(),'HOLD_VIEW_CHANGED')
    return cp,n,seal

def dispatch(io,s,candidate,send_once):
    """No retries, no adoption, no release. Return only after immutable readback.
    Restore after lost sink ACK may call consistent(), never obtain a grant from an old claim.
    Caller's sender must perform atomic expectedHeadOid and private immutable readback.
    """
    cp,n,seal=consistent(io,s)
    check(type(candidate) is Step,'HOLD_INVALID_CANDIDATE')
    v=candidate;v.validate(s)
    check(v.n==n+1 and v.prev==cp.head and v.prev_seal==seal and
        v.old_data_digest==cp.data_digest,'HOLD_NOT_EXPECTED_NEXT')
    keys=v.tags(s)
    check(all(io.target(k) is None for k in keys),'HOLD_PRIOR_RESERVATION')
    for k in keys:
        status,obj=io.create(k,cp.head)
        check(status==201 and obj==(k,cp.head) and io.target(k)==cp.head,'HOLD_NO_FRESH_REF')
    check(io.tip()==cp and all(io.target(k)==cp.head for k in keys),'HOLD_PRECOMMENT_DRIFT')
    status,w=io.create_witness(v.marker(s))
    check(status==201,'HOLD_NO_FRESH_WITNESS');w=witness(w,s)
    check(w.marker==v.marker(s) and io.witness_id(w.id)==w,'HOLD_WITNESS_READBACK')
    t=io.tail()
    check(type(t) is Tail and t.complete is True and t.private_scope==scope_tuple(s) and t.latest==w and
        io.tip()==cp and all(io.target(k)==cp.head for k in keys),'HOLD_PRECOMMIT_DRIFT')
    result=send_once(cp.head,v)  # sole call. unknown -> caller MUST NOT retry/adopt
    check(hx(result,40) and result!=cp.head,'HOLD_AMBIGUOUS_SINK_RESULT')
    d=io.immutable(result)
    check(type(d) is Checkpoint and d.head==result and d.git_parent==v.prev and d.record==v and
        d.data_digest==v.new_data_digest,'HOLD_IMMUTABLE_READBACK')
    after,nn,ss=consistent(io,s)
    check(after==d and nn==v.n and ss==v.seal(s),'HOLD_VERIFY_ONLY')
    return result
