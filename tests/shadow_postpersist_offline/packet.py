"""Detached packet parity proof. This module opens no sockets/files and never sends.

The future verified adapter, not this type, must acquire native receipts.
This source only validates the relation between trusted fixture inputs.
"""
from dataclasses import dataclass
import hashlib, json, re

SOURCE_REPO_ID=1503999681
SINK_REPO_ID=9021001
SOURCE_REF="refs/heads/main"
SOURCE_RUNTIME="refs/heads/alfa-runtime"
SINK_REF="refs/heads/shadow-cycle-observations-v1"
FORMAT="ALFA_PRIVATE_SCOPED_CYCLE_1"
TRACE_FORMAT="ALFA_DECISION_COVERAGE_1"
MAX_TRACE=2*1024*1024
DIGEST40=re.compile(r"[0-9a-f]{40}\Z")
DIGEST64=re.compile(r"[0-9a-f]{64}\Z")
ID32=re.compile(r"[0-9a-f]{32}\Z")
NUM=re.compile(r"[1-9][0-9]{0,17}\Z")

class Hold(Exception):
    pass
def must(ok, tag):
    if not ok: raise Hold(tag)
def canonical(value):
    try:
        return (json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=True)+"\n").encode("ascii")
    except (ValueError,TypeError,RecursionError):
        raise Hold("UNSUPPORTED_TRACE_SHAPE") from None
def digest(raw):
    return hashlib.sha256(raw).hexdigest()
def typed(x, rx):
    return type(x) is str and rx.fullmatch(x) is not None
def count(x,n=100000):
    return type(x) is int and 0<=x<=n

@dataclass(frozen=True)
class FixtureContext:
    source_repo_id:int
    source_ref:str
    workflow_path:str
    source_code_commit:str
    run_id:str
    run_attempt:int
    instance:str
    persist_requested:bool
    bootstrap:bool
    process_mode:str="DETACHED_SYNTHETIC"

@dataclass(frozen=True)
class FixtureReadback:
    # All three hashes MUST be of read-back bytes on the same immutable tree.
    # Only a future allowlisted platform adapter may attest production results.
    repo_id:int
    ref:str
    git_commit:str
    run_id:str
    run_attempt:int
    conclusion:str
    generation_ms:int
    public_state_sha256:str
    memory_sha256:str
    events_sha256:str
    proof_mode:str="DETACHED_SYNTHETIC"

@dataclass(frozen=True)
class PrivatePacket:
    destination_ref:str
    destination_path:str
    body:bytes
    sha256:str

def prepare(ctx,witness,state_bytes,memory_bytes,events_bytes,capture):
    """Provide a serialized dry-run private packet only on exact scoped parity."""
    must(type(ctx) is FixtureContext and type(witness) is FixtureReadback and
         ctx.process_mode==witness.proof_mode=="DETACHED_SYNTHETIC","NO_NATIVE_ADAPTER")
    must(type(ctx.source_repo_id) is int and ctx.source_repo_id==SOURCE_REPO_ID and
         ctx.source_ref==SOURCE_REF and ctx.workflow_path==".github/workflows/alfa-paper.yml" and
         ctx.persist_requested is True and ctx.bootstrap is False and
         typed(ctx.run_id,NUM) and type(ctx.run_attempt) is int and ctx.run_attempt==1 and
         typed(ctx.instance,ID32) and typed(ctx.source_code_commit,DIGEST40),"SOURCE_SCOPE")
    must(type(witness.repo_id) is int and witness.repo_id==SOURCE_REPO_ID and witness.ref==SOURCE_RUNTIME and
         witness.run_id==ctx.run_id and type(witness.run_attempt) is int and witness.run_attempt==ctx.run_attempt and
         witness.conclusion=="VERIFIED_POST_PUSH_READBACK" and typed(witness.git_commit,DIGEST40) and
         type(witness.generation_ms) is int and 10**12<=witness.generation_ms<10**13,"NO_POSTCOMMIT")
    for raw,label,hi in ((state_bytes,witness.public_state_sha256,4*1024*1024),
                         (memory_bytes,witness.memory_sha256,24*1024*1024),
                         (events_bytes,witness.events_sha256,4*1024*1024)):
        must(type(raw) is bytes and 0<len(raw)<=hi and typed(label,DIGEST64) and digest(raw)==label,
             "INEXACT_GENERATION_BYTES")
    try:
        state=json.loads(state_bytes)
    except (ValueError,RecursionError):
        raise Hold("BAD_STATE") from None
    must(type(state) is dict,"BAD_STATE")
    owner=state.get("alfa_runtime") or {}
    h=state.get("health") or {}
    s=state.get("main_summary") or {}
    must(all(type(x) is dict for x in (owner,h,s)),"STATE_SCOPE")
    obs=s.get("decision_audit") or {}
    must(type(obs) is dict,"STATE_SCOPE")
    ts=witness.generation_ms
    must(owner=={"schema":1,"project":"ALFA","mode":"PAPER","instance":ctx.instance} and
         type(owner.get("schema")) is int and
         state.get("updated_ts")==s.get("asof_ts")==obs.get("asof_ts")==ts and
         all(type(q) is int for q in (state.get("updated_ts"),s.get("asof_ts"),obs.get("asof_ts"))) and
         (state.get("main_status"),state.get("main_profile"),state.get("exchange"),s.get("mode"),
          h.get("source"),h.get("run_id"),h.get("run_attempt"))==
         ("OK","V168_PROFIT_5_7","MEXC","PAPER_SEPARATE_ACCOUNT","GITHUB_ACTIONS",ctx.run_id,"1") and
         h.get("status") in ("OK","DEGRADED") and state.get("manual_control",{}).get("mode")=="DISABLED",
         "STATE_SCOPE")
    must(obs.get("status")=="OBSERVED" and obs.get("version")==TRACE_FORMAT and
         type(obs.get("observer_errors")) is int and obs.get("observer_errors")==0,"TRACE_INCOMPLETE")
    must(type(capture) is list and len(capture)==1 and type(capture[0]) is dict,"TRACE_SCOPE")
    trace=capture[0]
    must(set(trace)=={"version","asof_ts","market","raw_candidates","targets","route_results"} and
         trace["version"]==TRACE_FORMAT and type(trace["asof_ts"]) is int and trace["asof_ts"]==ts and
         type(trace["market"]) is dict and type(trace["raw_candidates"]) is list and
         type(trace["targets"]) is list and type(trace["route_results"]) is dict,"TRACE_SCOPE")
    must(all(count(obs.get(k)) and obs[k]==n for k,n in
             (("symbols",len(trace["market"])),("raw_candidates",len(trace["raw_candidates"])),
              ("target_count",len(trace["targets"])))),"COUNTS_MISMATCH")
    # Do not reconstruct market/private fields from the public file. These keys
    # are the native, in-process capture; coverage is explicitly partial.
    rawtrace=canonical(trace)
    must(len(rawtrace)<=MAX_TRACE,"TRACE_TOO_LARGE")
    bound={"schema":1,"scope":FORMAT,"connection":"DETACHED_SYNTHETIC_ONLY",
           "coverage":"OBSERVED_NATIVE_MUX_AND_TARGETS_NOT_FULL_REJECT_DENOMINATOR",
           "source":{"repo_id":SOURCE_REPO_ID,"run_id":ctx.run_id,"run_attempt":ctx.run_attempt,
                     "code_commit":ctx.source_code_commit,"runtime_commit":witness.git_commit,
                     "instance":ctx.instance,"generation_ms":ts,"state_sha256":witness.public_state_sha256,
                     "memory_sha256":witness.memory_sha256,"events_sha256":witness.events_sha256},
           "trace_sha256":digest(rawtrace),"trace":trace}
    body=canonical(bound)
    must(len(body)<=MAX_TRACE,"TRACE_TOO_LARGE")
    return PrivatePacket(SINK_REF,f"shadow/v1/{ctx.instance}/{ctx.run_id}-1-{ts}.json",body,digest(body))
