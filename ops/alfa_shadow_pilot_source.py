"""Default-inert native PAPER source seam; no CLI, files written, or transport."""
from dataclasses import dataclass, field
from hashlib import sha1, sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from threading import Lock
import time

from alfa_decision_audit import VERSION, capture_private
from alfa_runtime import EVENTS, IDENTITY, MEMORY, STATE, run_one
from mexc_dashboard_events_v1717 import event_index

_SOURCE_ID = '1503999681'
_SOURCE_REF = 'refs/heads/main'
_WORKFLOW = 'yule4kamamchur-ai/ALFA/.github/workflows/alfa-paper.yml@refs/heads/main'
_MAX_PAYLOAD = 2 * 1024 * 1024
_MAX_STATE = 4 * 1024 * 1024
_MAX_MEMORY = 16 * 1024 * 1024
_MAX_EVENTS = 512 * 1024
_MAX_LEASE_MS = 900_000
_FINISH_BUDGET_NS = 250_000_000
_RAW_KEYS = {'version','asof_ts','market','raw_candidates','targets','route_results'}
_RUNTIME_REF = 'refs/heads/alfa-runtime'


def _millis():
    return time.time_ns() // 1_000_000


def _hex(value, count):
    return (type(value) is str and re.fullmatch(r'[0-9a-f]{%d}' % count, value)
            is not None and value != '0'*count)


@dataclass(frozen=True)
class RunScope:
    head_sha: str
    instance: str
    run_id: int
    attempt: int
    expires_ms: int

    def applies(self):
        if not (
            _hex(self.head_sha, 40) and _hex(self.instance, 32) and
            type(self.run_id) is int and 0 < self.run_id < (1<<53) and
            type(self.attempt) is int and self.attempt == 1 and
            type(self.expires_ms) is int and 0 < self.expires_ms-_millis() <= _MAX_LEASE_MS
        ):
            return False
        # Public process-context labels are not proof of GitHub authority.
        # The post-terminal supervisor must independently authenticate them.
        return all(os.environ.get(k)==v for k,v in (
            ('GITHUB_ACTIONS','true'), ('GITHUB_REPOSITORY_ID',_SOURCE_ID),
            ('GITHUB_REF',_SOURCE_REF), ('GITHUB_EVENT_NAME','workflow_dispatch'),
            ('GITHUB_WORKFLOW_REF',_WORKFLOW), ('GITHUB_SHA',self.head_sha),
            ('GITHUB_RUN_ID',str(self.run_id)), ('GITHUB_RUN_ATTEMPT','1'),
        ))


@dataclass(frozen=True)
class BlobBinding:
    name: str
    git_oid: str
    sha256: str
    size: int


@dataclass(frozen=True)
class LockedLocalSeal:
    generation_ms: int
    instance: str
    snapshot_name: str
    blobs: tuple[BlobBinding,...]


@dataclass(frozen=True)
class PendingNativeCapture:
    scope: RunScope
    generation_ms: int
    state_sha256: str
    memory_sha256: str
    events_sha256: str
    trace_sha256: str
    trace_bytes: bytes = field(repr=False)
    locked: LockedLocalSeal
    # Locally staged bytes, never a GitHub terminal or private-persistence receipt.


@dataclass(frozen=True)
class VerifiedPublicPersist:
    """Value supplied only after independently authenticating official source evidence.

    A caller must verify official exact job/check/suite and terminal success,
    nonforced unique same-job persist acknowledgment, plus exact commit/tree
    and type-100644 public object bytes via the trusted source reader.
    This value object does not perform that provider verification.
    """
    scope: RunScope
    generation_ms: int
    ref: str
    parent: str
    commit: str
    tree: str
    ordinary_term_success: bool
    exact_fast_forward: bool
    blobs: tuple[BlobBinding,...]


def bind_verified_public_persist(capture, published):
    """Return exact corroborated public SHA only; no release, delivery, or I/O."""
    if (
        type(capture) is PendingNativeCapture and
        type(published) is VerifiedPublicPersist and type(published.scope) is RunScope and
        published.scope == capture.scope and _millis()<capture.scope.expires_ms and
        type(published.generation_ms) is int and published.generation_ms==capture.generation_ms and
        type(published.ref) is str and published.ref==_RUNTIME_REF and
        all(_hex(x,40) for x in (published.parent,published.commit,published.tree)) and
        published.parent!=published.commit and published.ordinary_term_success is True and
        published.exact_fast_forward is True and type(published.blobs) is tuple and
        all(type(x) is BlobBinding and type(x.name) is str and _hex(x.git_oid,40)
            and _hex(x.sha256,64) and type(x.size) is int and x.size>0 for x in published.blobs) and
        published.blobs==capture.locked.blobs
    ):
        return published.commit
    return None


class PrivateSourceCell:
    """One explicit in-process private capability; stock never constructs it."""
    __slots__ = ('_scope','_started','_sealed','_item','_lock')

    def __init__(self, scope):
        if type(scope) is not RunScope:
            raise TypeError('explicit source scope required')
        self._scope = scope
        self._started = self._sealed = False
        self._item = None
        self._lock = Lock()

    def _start(self):
        with self._lock:
            if self._started:
                raise RuntimeError('source capability is single-use')
            self._started = True
            return self._scope

    def _finish(self, item=None):
        with self._lock:
            if not self._sealed:
                self._item = item
                self._sealed = True

    def take(self):
        with self._lock:
            item, self._item = self._item, None
            return item if item is not None and item.scope.applies() else None


class _LockedSealCell:
    """One optional local hook; only the stock tail calls record under its lock."""
    __slots__=('value',)

    def __init__(self):
        self.value=None

    def record(self, root, dest, state, staged_memory):
        if self.value is not None:
            raise ValueError('native seal duplicate')
        self.value=_seal(root,dest,state,staged_memory)


def _before(deadline):
    if time.monotonic_ns() >= deadline:
        raise ValueError('local capture deadline')


def _encode(x, deadline):
    result = BytesIO()
    encoder = json.JSONEncoder(ensure_ascii=True, separators=(',', ':'),
                               sort_keys=True, allow_nan=False)
    for index, part in enumerate(encoder.iterencode(x)):
        if index % 128 == 0:
            _before(deadline)
        b = part.encode('ascii')
        if result.tell() + len(b) > _MAX_PAYLOAD:
            raise ValueError('private capture size')
        result.write(b)
    _before(deadline)
    return result.getvalue()


def _leaf(directory, name, limit, deadline):
    fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
    try:
        start = os.fstat(fd)
        if (not stat.S_ISREG(start.st_mode) or start.st_uid != os.geteuid() or
                not 0<start.st_size<=limit):
            raise ValueError('noncanonical native snapshot file')
        digest = sha256()
        git = sha1(f'blob {start.st_size}\0'.encode('ascii'), usedforsecurity=False)
        body = BytesIO()
        while body.tell() < start.st_size:
            _before(deadline)
            block = os.read(fd,min(131072,start.st_size-body.tell()))
            if not block:
                raise ValueError('truncated snapshot')
            digest.update(block)
            git.update(block)
            body.write(block)
        end = os.fstat(fd)
        if (start.st_dev,start.st_ino,start.st_size,start.st_mtime_ns)!=(
                end.st_dev,end.st_ino,end.st_size,end.st_mtime_ns):
            raise ValueError('changed snapshot')
        _before(deadline)
        return body.getvalue(),BlobBinding(name,git.hexdigest(),digest.hexdigest(),start.st_size)
    finally:
        os.close(fd)


def _seal(root,dest,state,staged_memory):
    """Read only the exact committed native destination under the stock flock."""
    deadline=time.monotonic_ns()+_FINISH_BUDGET_NS
    when=state.get('updated_ts')
    root=Path(root).resolve(strict=True)
    dest=Path(dest)
    if (type(when) is not int or when<10**12 or dest.parent.resolve()!=root/'snapshots' or
        re.fullmatch(r'%d-[0-9a-f]{12}' % when,dest.name) is None):
        raise ValueError('native destination invalid')
    link=f'snapshots/{dest.name}'
    if os.readlink(root/'current')!=link:
        raise ValueError('native generation not the current committed destination')
    base=os.open(root/'snapshots', os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        current=os.open(dest.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=base)
        try:
            st=os.fstat(current)
            if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:
                raise ValueError('native snapshot not owned private scratch')
            state_b,state_h=_leaf(current,STATE,_MAX_STATE,deadline)
            mem_b,mem_h=_leaf(current,MEMORY,_MAX_MEMORY,deadline)
            event_b,event_h=_leaf(current,EVENTS,_MAX_EVENTS,deadline)
            if (json.loads(state_b)!=state or json.loads(event_b)!=event_index(state) or
                    staged_memory.get('last_run_ts')!=when or json.loads(mem_b)!=staged_memory or
                    os.readlink(root/'current')!=link):
                raise ValueError('native destination bytes not the validated stock generation')
            _before(deadline)
            return LockedLocalSeal(when,state['alfa_runtime']['instance'],dest.name,
                                   (state_h,mem_h,event_h))
        finally:
            os.close(current)
    finally:
        os.close(base)


def _build(scope,state,trace,sealed):
    deadline=time.monotonic_ns()+_FINISH_BUDGET_NS
    identity=state.get('alfa_runtime') or {}
    health=state.get('health') or {}
    summary=state.get('main_summary') or {}
    coverage=summary.get('decision_audit') or {}
    when=state.get('updated_ts')
    if (
        not scope.applies() or type(sealed) is not LockedLocalSeal or
        sealed.instance!=scope.instance or sealed.generation_ms!=when or
        any(identity.get(k)!=v for k,v in IDENTITY.items()) or
        identity.get('instance')!=scope.instance or health.get('source')!='GITHUB_ACTIONS' or
        health.get('run_id')!=str(scope.run_id) or health.get('run_attempt')!='1' or
        type(when) is not int or when<10**12 or type(summary.get('asof_ts')) is not int or
        summary['asof_ts']!=when or coverage.get('version')!=VERSION or
        coverage.get('status')!='OBSERVED' or coverage.get('asof_ts')!=when or
        getattr(trace,'observer_failures',None)!=0 or len(trace)!=1 or
        type(trace[0]) is not dict or set(trace[0])!=_RAW_KEYS or
        trace[0]['version']!=VERSION or type(trace[0]['asof_ts']) is not int or
        trace[0]['asof_ts']!=when or type(trace[0]['market']) is not dict or
        type(trace[0]['route_results']) is not dict or
        type(trace[0]['raw_candidates']) is not list or type(trace[0]['targets']) is not list or
        type(coverage.get('symbols')) is not int or coverage['symbols']!=len(trace[0]['market']) or
        type(coverage.get('raw_candidates')) is not int or
        coverage['raw_candidates']!=len(trace[0]['raw_candidates']) or
        type(coverage.get('target_count')) is not int or coverage['target_count']!=len(trace[0]['targets'])
    ):
        raise ValueError('unbound or incomplete private observation')
    content=_encode(trace[0],deadline)
    if not scope.applies():
        raise ValueError('scope expired')
    state_h, mem_h, event_h = (v.sha256 for v in sealed.blobs)
    return PendingNativeCapture(scope,when,state_h,mem_h,event_h,sha256(content).hexdigest(),
                                content,sealed)

def observe_normal_once(state_root, *, source_cell=None, fetcher=None, run=None):
    """Invoke original stock run once, with optional private staging in memory.

    This deliberate supervisor entry point is always non-bootstrap. The stock
    CLI and GitHub workflow remain identical and do not reach this function.
    """
    args = {}
    if fetcher is not None:
        args['fetcher'] = fetcher
    if run is not None:
        args['run'] = run
    if type(source_cell) is not PrivateSourceCell:
        return run_one(state_root,**args)
    scope=source_cell._start()
    item=None
    try:
        if not scope.applies():
            return run_one(state_root,**args)
        seal=_LockedSealCell()
        with capture_private() as trace:
            state=run_one(state_root,private_generation_seal=seal,**args)
        try:
            item=_build(scope,state,trace,seal.value)
        except Exception:
            # Return the original stock state even if the optional observer failed.
            item=None
        finally:
            trace.clear()
        return state
    finally:
        source_cell._finish(item)
