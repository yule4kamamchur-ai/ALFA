"""Detached receiver contract for a same-run, already persisted ALFA observation.

No GitHub client, filesystem, credential reader or workflow entry point.
Fixture ports only. The normal PAPER outcome is never inferred from delivery.
"""
from __future__ import annotations
from dataclasses import dataclass,field
import json,math,re,time
from packet import PrivatePacket, canonical, digest
from record_view import project

SRC_REPO_ID=1503999681
SRC_WORKFLOW=".github/workflows/alfa-paper.yml"
SRC_RELEASE="902e8e6be642bd193143c4e0e91c757bb71154da"
SRC_RUNTIME="refs/heads/alfa-runtime"
FIXTURE_REPO="isolated/NO_REAL_REPOSITORY"
FIXTURE_REPO_ID=-9
FIXTURE_REF="refs/heads/shadow-cycle-observations-v1"
PRIVATE_SCOPE="ALFA_PRIVATE_SCOPED_CYCLE_1"
RECORD_MAX=2*1024*1024
CLOCK_BUDGET_S=6.
MAX_LAG_MS=120_000
OID=re.compile(r"[0-9a-f]{40}\Z")
HASH=re.compile(r"[0-9a-f]{64}\Z")
RUN=re.compile(r"[1-9][0-9]{0,17}\Z")
INSTANCE=re.compile(r"[0-9a-f]{32}\Z")
PATH_PREFIX="journal/v1/ALFA-PAPER"

class Hold(Exception):pass
def need(ok,code):
    if not ok:raise Hold(code)
def typed(x,p):
    return type(x) is str and p.fullmatch(x) is not None
def epoch(x):
    return type(x) is int and 10**12<=x<10**13

@dataclass(frozen=True)
class VerifiedSource:
    # The offline constructor is a witness shape, not real provider authority.
    # Runner nonce and packet digest come from a separate owned local capture
    # seal; never recover them from untrusted input, public state, or the sink.
    producer_mode:str
    repo_id:int
    workflow:str
    release:str
    branch:str
    run_id:str
    run_attempt:int
    generation_ms:int
    instance:str
    runtime_commit:str
    parent:str
    tree:str
    state_sha256:str
    memory_sha256:str
    events_sha256:str
    runner_nonce:str
    sealed_packet_sha256:str
    commit_status:str

@dataclass(frozen=True)
class Receiver:
    repo:str=FIXTURE_REPO
    rid:int=FIXTURE_REPO_ID
    ref:str=FIXTURE_REF
    mode:str="DETACHED_FIXTURE_ONLY"

@dataclass(frozen=True)
class Prepared:
    path:str
    sha256:str
    body:bytes=field(repr=False)
    coverage:str="MODEL_CAPTURE_ONLY_EVENTS_MISSING"

@dataclass(frozen=True)
class ObservedLeaf:
    mode:str
    sha256:str
    created_commit:str

@dataclass(frozen=True)
class Snapshot:
    receiver:Receiver
    private:bool
    head:str
    leaf:ObservedLeaf|None
    exact_leaf_absent:bool

@dataclass(frozen=True)
class AppendAck:
    receiver:Receiver
    status:str
    commit:str

@dataclass(frozen=True)
class IndependentReadback:
    receiver:Receiver
    private:bool
    source_mode:str
    commit:str
    parents:tuple[str,...]
    changed_paths:tuple[str,...]
    parent_leaf_absent:bool
    head_contains_commit:bool
    leaf_mode:str
    leaf_sha256:str

@dataclass(frozen=True)
class PrivateReceipt:
    # All fields below stay in owner-only records, not the public status.
    source_run_id:str
    source_generation_ms:int
    source_runtime_commit:str
    receiver_commit:str
    receiver_path:str
    payload_sha256:str
    delivery:str
    coverage:str

@dataclass(frozen=True)
class Outcome:
    paper_exit:int
    public_status:str
    private_receipt:PrivateReceipt|None=field(default=None,repr=False)

def verified_source(s,now_ms):
    need(type(s) is VerifiedSource and s.producer_mode=="DETACHED_VERIFIED_PERSIST_FIXTURE" and
         type(s.repo_id) is int and s.repo_id==SRC_REPO_ID and
         (s.workflow,s.release,s.branch,s.commit_status)==(SRC_WORKFLOW,SRC_RELEASE,SRC_RUNTIME,"VERIFIED_POST_PUSH_READBACK") and
         typed(s.run_id,RUN) and type(s.run_attempt) is int and s.run_attempt==1 and
         epoch(s.generation_ms) and epoch(now_ms) and 0<=now_ms-s.generation_ms<=MAX_LAG_MS and
         typed(s.instance,INSTANCE) and all(typed(x,OID) for x in (s.runtime_commit,s.parent,s.tree)) and
         s.runtime_commit!=s.parent and typed(s.runner_nonce,INSTANCE) and
         all(typed(x,HASH) for x in (s.state_sha256,s.memory_sha256,s.events_sha256,s.sealed_packet_sha256)),
         "NO_VERIFIED_SOURCE")

def scoped_receiver(r):
    need(type(r) is Receiver and r==Receiver() and type(r.rid) is int,"NO_RECEIVER_SCOPE")

def prepared(s,p,now_ms,event_evidence=None):
    verified_source(s,now_ms)
    need(type(p) is PrivatePacket and p.destination_ref==FIXTURE_REF and
         type(p.body) is bytes and 0<len(p.body)<=RECORD_MAX and
         p.sha256==s.sealed_packet_sha256==digest(p.body),"UNVERIFIED_PACKET")
    want_path=f"shadow/v1/{s.instance}/{s.run_id}-1-{s.generation_ms}.json"
    need(p.destination_path==want_path,"UNVERIFIED_PACKET_PATH")
    d=json.loads(p.body)
    need(type(d) is dict and canonical(d)==p.body and set(d)=={"schema","scope","connection","coverage","source","trace_sha256","trace"} and
         type(d.get("schema")) is int and d["schema"]==1 and d["scope"]==PRIVATE_SCOPE and
         d["connection"]=="DETACHED_SYNTHETIC_ONLY" and
         d["coverage"]=="OBSERVED_NATIVE_MUX_AND_TARGETS_NOT_FULL_REJECT_DENOMINATOR","UNVERIFIED_PACKET")
    origin={"repo_id":s.repo_id,"run_id":s.run_id,"run_attempt":s.run_attempt,
            "code_commit":s.release,"runtime_commit":s.runtime_commit,"instance":s.instance,"generation_ms":s.generation_ms,
            "state_sha256":s.state_sha256,"memory_sha256":s.memory_sha256,"events_sha256":s.events_sha256}
    need(d["source"]==origin and canonical(d["source"])==canonical(origin) and
         type(d["trace"]) is dict and type(d["trace"].get("asof_ts")) is int and
         d["trace"]["asof_ts"]==s.generation_ms and d["trace_sha256"]==digest(canonical(d["trace"])),"NO_BINDING")
    # Event key excludes run/attempt and the raw payload: a rescan or retry of
    # one exported generation cannot append a different record under a new key.
    raw=project(s,d,event_evidence)
    need(0<len(raw)<=RECORD_MAX,"PROJECTION_SIZE")
    return Prepared(f"{PATH_PREFIX}/{s.instance}/{s.generation_ms}.json",digest(raw),raw,
                    "SCOPED_EVENT_WINDOW_FIXTURE" if event_evidence is not None else "MODEL_CAPTURE_ONLY_EVENTS_MISSING")

def check_snapshot(f,r):
    need(type(f) is Snapshot and f.receiver==r and f.private is True and typed(f.head,OID),"RECEIVER_UNVERIFIED")
    if f.leaf is None:
        need(f.exact_leaf_absent is True,"ABSENCE_UNVERIFIED")
    else:
        need(f.exact_leaf_absent is False,"CONFLICTING_RECEIVER_VIEW")
        have=f.leaf
        need(type(have) is ObservedLeaf and have.mode=="100644" and typed(have.sha256,HASH) and
             typed(have.created_commit,OID),"RECEIVER_UNVERIFIED")

def check_readback(w,r,expected,head,p,new):
    need(type(w) is IndependentReadback and w.source_mode=="DETACHED_INDEPENDENT_FIXTURE" and
         w.receiver==r and w.private is True and
         typed(w.commit,OID) and w.commit==expected and
         type(w.parents) is tuple and len(w.parents)==1 and typed(w.parents[0],OID) and
         (not new or w.parents==(head,)) and w.parents[0]!=w.commit and
         w.changed_paths==(p.path,) and w.parent_leaf_absent is True and w.head_contains_commit is True and
         w.leaf_mode=="100644" and w.leaf_sha256==p.sha256,"RECEIVER_READBACK_UNVERIFIED")

def deliver(*,paper_exit,source,packet,receiver,writer,reader,now_ms,deadline,event_evidence=None,clock=time.monotonic):
    """At most one CAS append; no retries, no source callback/file mutation."""
    def outcome(status,r=None): return Outcome(paper_exit,status,r)
    if type(paper_exit) is not int or paper_exit!=0:
        return outcome("PAPER_ONLY_SOURCE_UNVERIFIED")
    try:
        scoped_receiver(receiver)
        p=prepared(source,packet,now_ms,event_evidence)
    except Exception:
        # No projection/parse fault may escape to the ordinary PAPER result,
        # disclose raw content or even begin private transport.
        return outcome("PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
    try:
        first=clock()
        need(type(deadline) in (int,float) and math.isfinite(deadline) and
             type(first) in (int,float) and math.isfinite(first),"BUDGET")
        stop=min(deadline,first+CLOCK_BUDGET_S)
        last=first
        def remaining():
            nonlocal last
            now=clock()
            need(type(now) in (int,float) and math.isfinite(now) and last<=now<stop,"BUDGET")
            last=now
            return stop-now
        # Labels describe necessary roles in an offline test. They do not
        # authenticate a live port; no production mode or receiver is accepted.
        if (writer is reader or getattr(writer,"role",None)!="DETACHED_APPEND_FIXTURE" or
            getattr(reader,"role",None)!="DETACHED_READONLY_FIXTURE"):
            return outcome("PAPER_ONLY_NO_PRIVATE_AUTHORITY")
        f=reader.preflight(receiver,p.path,remaining())
        remaining();check_snapshot(f,receiver)
        if f.leaf is not None:
            if f.leaf.sha256!=p.sha256:
                return outcome("PAPER_ONLY_GENERATION_CONFLICT")
            version=f.leaf.created_commit
            w=reader.readback(receiver,version,p.path,remaining())
            remaining();check_readback(w,receiver,version,f.head,p,False)
            status="DEDUP_PRIOR_FIXTURE_ONLY"
        else:
            # Empty path proved at exact base; the transport must enforce CAS
            # on this expected head; never retry on false, 405 or ambiguity.
            a=writer.append(receiver,f.head,p,remaining())
            remaining()
            need(type(a) is AppendAck and a.receiver==receiver and a.status=="CREATED" and
                 typed(a.commit,OID) and a.commit!=f.head,"POST_UNCONFIRMED")
            version=a.commit
            w=reader.readback(receiver,version,p.path,remaining())
            remaining();check_readback(w,receiver,version,f.head,p,True)
            status="CREATED_FIXTURE_ONLY"
        private=PrivateReceipt(source.run_id,source.generation_ms,source.runtime_commit,version,p.path,p.sha256,status,p.coverage)
        return outcome(status,private)
    except Exception:
        # Deliberately no raw payloads, file paths, provider errors, or
        # unauthenticated positive statuses in the normal/public result.
        return outcome("PAPER_ONLY_PRIVATE_COVERAGE_GAP")
