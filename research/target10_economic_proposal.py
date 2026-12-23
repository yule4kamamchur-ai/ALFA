"""OFF-only deterministic TARGET10 economic proposal; no network writer or activation.

The custody orchestrator must authenticate the private witness and exact immutable
Git readback independently. This module prepares a single-cycle CAS payload; it
never advances a private head, issues an ACK, or claims independent executions.
"""
from __future__ import annotations

import hashlib,json,re
from dataclasses import dataclass,field
from types import MappingProxyType
from typing import Mapping

from . import target10_v3_runner as runner
from . import target10_v3_shadow as model

NS="target10-economic-v1"
BRANCH="refs/heads/t10-ledger-v1"
REPO_ID=1508176140
MANIFEST=f"{NS}/manifest.json"
STATE=f"{NS}/state.json"
BOOKS={m:f"{NS}/{m.lower()}.ledger.json" for m in model.MODELS}
PATHS=frozenset({MANIFEST,STATE,*BOOKS.values()})
MAX_FILE=512*1024
MAX_TOTAL=2*1024*1024

class Hold(RuntimeError): pass

def require(ok,why):
    if not ok:raise Hold(why)

def oid(x):return type(x) is str and bool(re.fullmatch(r"[a-f0-9]{40}",x))
def hash256(x):return type(x) is str and bool(re.fullmatch(r"[a-f0-9]{64}",x))
def pos(x):return type(x) is int and x>0
def canon(obj):return (json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("ascii")
def sha(raw):return hashlib.sha256(raw).hexdigest()
def decode(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_FILE,"HOLD_FILE_CAP")
    try:
        obj=json.loads(raw);require(type(obj) is dict and canon(obj)==raw,"HOLD_NONCANONICAL")
        return obj
    except (TypeError,ValueError,UnicodeError) as exc:raise Hold("HOLD_FILE_SCHEMA") from exc

@dataclass(frozen=True)
class Context:
    """Values supplied from independently authenticated custody witness, never secrets."""
    repo_id:int; branch:str; witness_id:int; genesis_digest:str
    model_build:str; source_build:str; config_hash:str
    expected_head:str; prev_ack:str; seq:int; source_sha:str; source_ts:int
    prior_manifest_hash:str|None
    def validate(self):
        require(self.repo_id==REPO_ID and self.branch==BRANCH and pos(self.witness_id)
                and hash256(self.genesis_digest) and oid(self.model_build) and oid(self.source_build)
                and self.config_hash==runner.APPROVED_CONFIG_SHA256 and oid(self.expected_head) and hash256(self.prev_ack)
                and type(self.seq) is int and self.seq>=0 and oid(self.source_sha) and pos(self.source_ts)
                and ((self.seq==0 and self.prior_manifest_hash is None and self.prev_ack==self.genesis_digest)
                     or (self.seq>0 and hash256(self.prior_manifest_hash))),"HOLD_PRODUCTION_SCOPE")
    def authority(self):
        return dict(repo_id=self.repo_id,branch=self.branch,witness_id=self.witness_id,genesis_digest=self.genesis_digest,
                    model_build=self.model_build,source_build=self.source_build,config_hash=self.config_hash)

@dataclass(frozen=True)
class Proposal:
    source_sha:str; source_ts:int; source_receipt_sha256:str; manifest_sha256:str
    files:Mapping[str,bytes]=field(repr=False)

def scope_state(state,ctx):
    require(state.get("version")==model.VERSION and state.get("mode")==model.MODE_LABEL
            and state.get("integration_policy")==runner.POLICY
            and state.get("approved_config_sha256")==ctx.config_hash
            and state.get("approved_source_build_sha")==ctx.source_build
            and state.get("cursor")=={"source":ctx.source_sha,"ts":ctx.source_ts}
            and state.get("cycles")==ctx.seq
            and set(state.get("accounts",{}))==set(model.MODELS),"HOLD_STATE_SCOPE")

def book_bytes(state,m):
    return canon(dict(version=model.VERSION,mode=model.MODE_LABEL,model=m,cycles=state["cycles"],account=state["accounts"][m]))

def check_files(files):
    require(set(files)==PATHS and all(type(b) is bytes and 0<len(b)<=MAX_FILE for b in files.values())
            and sum(map(len,files.values()))<=MAX_TOTAL,"HOLD_PRODUCTION_FILE_SCOPE")

def restore(ctx,files,cfg):
    if ctx.seq==0:
        require(not files,"HOLD_NONVIRGIN_GENESIS")
        state=model.initialize(ctx.source_sha,ctx.source_ts,model_config=cfg)
        state.update(approved_config_sha256=ctx.config_hash,approved_source_build_sha=ctx.source_build)
    else:
        check_files(files)
        raw=files[MANIFEST];require(sha(raw)==ctx.prior_manifest_hash,"HOLD_PRIOR_MANIFEST_HASH")
        m=decode(raw);state=decode(files[STATE])
        require(m.get("version")=="TARGET10_ECONOMIC_PROPOSAL_R1" and m.get("mode")==model.MODE_LABEL
                and m.get("authority")==ctx.authority() and m.get("seq")==ctx.seq
                and m.get("source")=={"sha":ctx.source_sha,"ts":ctx.source_ts}
                and m.get("checksums")=={p:sha(b) for p,b in files.items() if p!=MANIFEST}
                and all(files[BOOKS[k]]==book_bytes(state,k) for k in model.MODELS),"HOLD_PRIOR_BOOKS")
    scope_state(state,ctx);return state

def source(repo,ctx,source_sha,*,receipt_lookup=None,run_lookup=None):
    # Exact underlying source guard authenticates successful provider run and artifact
    # against raw commit/tree/blobs, not caller-supplied booleans or receipt metadata.
    require(oid(source_sha) and runner._source_build_pin()==ctx.source_build,"HOLD_SOURCE_BUILD_PIN")
    try:
        parents=runner._run_git(repo,["show","-s","--format=%P",source_sha]).split()
        require(parents==[ctx.source_sha],"HOLD_SOURCE_GAP_OR_REPLAY")
        mem=json.loads(runner._run_git(repo,["show",f"{source_sha}:{runner.DEFAULT_MEMORY_PATH}"]))
        require(runner._verified_native_terminal(repo,runner.DEFAULT_REF,source_sha,mem,receipt_lookup=receipt_lookup,run_lookup=run_lookup),"HOLD_NATIVE_RECEIPT")
        ts=mem["last_run_ts"]
        require(pos(ts) and ts>ctx.source_ts,"HOLD_SOURCE_CLOCK")
        tree=runner._run_git(repo,["rev-parse",f"{source_sha}^{{tree}}"])
        sb=runner._run_git(repo,["rev-parse",f"{source_sha}:state/multi_scanner_state.json"])
        mb=runner._run_git(repo,["rev-parse",f"{source_sha}:{runner.DEFAULT_MEMORY_PATH}"])
        raw=runner._git_raw(repo,["cat-file","blob",sb]); snap=json.loads(raw)
        require(all(oid(x) for x in (tree,sb,mb)) and runner._blob_matches(raw,sb),"HOLD_NATIVE_BLOB")
        run=snap["health"]["run_id"]
        require(str(run).isascii() and str(run).isdecimal() and 0<int(run)<10**16,"HOLD_NATIVE_RUN")
        receipt=dict(version="ALFA_PERSIST_RECEIPT_V1",repository_id=1503999681,run_id=int(run),run_attempt=1,
                     workflow=".github/workflows/alfa-paper.yml",build_sha=ctx.source_build,runtime_sha=source_sha,
                     runtime_parent=ctx.source_sha,runtime_tree=tree,state_blob=sb,memory_blob=mb,updated_ts=ts)
        return ts,sha(canon(receipt)),runner._extract_pairs(mem)
    except Hold:raise
    except Exception as exc:raise Hold("HOLD_SOURCE_READ") from exc

def propose(repo,ctx:Context,prior_files:Mapping[str,bytes],source_sha:str,*,approved=False,receipt_lookup=None,run_lookup=None)->Proposal:
    """Pure proposal/read-only source verification. No writes or implicit activation."""
    require(approved is True,"HOLD_PROPOSAL_OFF")
    ctx.validate()
    cfg=runner._approved_config()
    prev=restore(ctx,prior_files,cfg)
    # Genesis source cursor also requires exact receipt verification (no fabricated starting clock).
    if ctx.seq==0:
        try:
            base=json.loads(runner._run_git(repo,["show",f"{ctx.source_sha}:{runner.DEFAULT_MEMORY_PATH}"]))
            require(base["last_run_ts"]==ctx.source_ts and runner._source_build_pin()==ctx.source_build
                    and runner._verified_native_terminal(repo,runner.DEFAULT_REF,ctx.source_sha,base,receipt_lookup=receipt_lookup,run_lookup=run_lookup),"HOLD_GENESIS_SOURCE")
        except Hold:raise
        except Exception as exc:raise Hold("HOLD_GENESIS_SOURCE") from exc
    ts,receipt_hash,pairs=source(repo,ctx,source_sha,receipt_lookup=receipt_lookup,run_lookup=run_lookup)
    state=model.advance(prev,source_sha,ts,pairs,model_config=cfg,native_terminal_provenance=True,
                        ancestry_checker=lambda old,new:old==ctx.source_sha and new==source_sha)
    nxt=Context(**{**ctx.__dict__,"seq":ctx.seq+1,"source_sha":source_sha,"source_ts":ts})
    scope_state(state,nxt)
    files={STATE:canon(state),**{BOOKS[k]:book_bytes(state,k) for k in model.MODELS}}
    manifest=dict(version="TARGET10_ECONOMIC_PROPOSAL_R1",mode=model.MODE_LABEL,authority=ctx.authority(),
                  seq=ctx.seq+1,expected_parent=ctx.expected_head,previous_ack=ctx.prev_ack,
                  previous_manifest_sha256=ctx.prior_manifest_hash,source={"sha":source_sha,"ts":ts},
                  source_receipt_sha256=receipt_hash,checksums={p:sha(b) for p,b in files.items()})
    files[MANIFEST]=canon(manifest);check_files(files)
    return Proposal(source_sha,ts,receipt_hash,sha(files[MANIFEST]),MappingProxyType(files))
