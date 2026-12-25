"""0012 fenced lease contract, no production ref or scheduler callsite.

A Git backend must bind reads to the same two exact refs, verify both commit
parents and implement compare-and-swap of lease plus runtime in one atomic
forward-only push. The backend is deliberately not granted here. This contract
does not change the full-scan ledger guard, or authorize any PAPER fill.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import re
import secrets
import threading

MAX_LEASE_MS = 900_000
MAX_IO_RESERVE_MS = 60_000
FULL_SCAN_INTERVAL_MS = 120_000
TERMINAL = frozenset(("success","failure","cancelled","timed_out","action_required","neutral","skipped","stale","startup_failure"))
HEX40 = re.compile(r"[a-f0-9]{40}")
HEX64 = re.compile(r"[a-f0-9]{64}")
HEX32 = re.compile(r"[a-f0-9]{32}")


class Hold(RuntimeError):
    pass


class _FullScanDueBeforeAtomic(Hold):
    pass


def _need(condition, reason):
    if not condition:
        raise Hold(reason)


def _ts(value):
    return type(value) is int and 0 <= value < 10**13


@dataclass(frozen=True)
class Owner:
    run_id: int
    attempt: int
    build_sha: str

    def validate(self):
        _need(type(self.run_id) is int and self.run_id > 0 and
              type(self.attempt) is int and self.attempt > 0 and
              isinstance(self.build_sha,str) and HEX40.fullmatch(self.build_sha), "INVALID_OWNER")


@dataclass(frozen=True)
class Lease:
    generation: int
    runtime_sha: str
    owner: Owner | None = None
    nonce: str | None = None
    issued_ms: int = 0
    expires_ms: int = 0
    last_transition_id: str | None = None
    owner_high_water: int = 0  # durable run-ID fence even after release

    def validate(self):
        _need(type(self.generation) is int and self.generation >= 0 and
              isinstance(self.runtime_sha,str) and HEX40.fullmatch(self.runtime_sha), "INVALID_LEASE")
        _need(type(self.owner_high_water) is int and self.owner_high_water>=0,'INVALID_OWNER_HIGH_WATER')
        if self.owner is None:
            _need(self.nonce is None and self.issued_ms == self.expires_ms == 0, "INVALID_FREE_LEASE")
        else:
            self.owner.validate()
            _need(self.owner.run_id==self.owner_high_water,'INVALID_OWNER_HIGH_WATER')
            _need(isinstance(self.nonce,str) and HEX32.fullmatch(self.nonce) and
                  _ts(self.issued_ms) and _ts(self.expires_ms) and
                  0 < self.expires_ms-self.issued_ms <= MAX_LEASE_MS, "INVALID_OWNED_LEASE")
        _need(self.last_transition_id is None or
              isinstance(self.last_transition_id,str) and HEX64.fullmatch(self.last_transition_id), "INVALID_TRANSITION_ID")


@dataclass(frozen=True)
class Heads:
    lease_sha: str
    runtime_sha: str
    lease: Lease

    def validate(self):
        _need(isinstance(self.lease_sha,str) and HEX40.fullmatch(self.lease_sha), "INVALID_REF")
        self.lease.validate()
        _need(self.runtime_sha == self.lease.runtime_sha, "UNBOUND_RUNTIME")


@dataclass(frozen=True)
class AttemptStatus:
    owner: Owner
    status: str
    conclusion: str | None


@dataclass
class ScanCadence:
    """Monotonic 120s due-clock, advanced only after a verified full commit.

    The future production runner must prioritize a due full scan even if the
    last active order finishes after its boundary. Never synthesize backdated
    missed cycles; a delayed full scan is one actual scan.
    """
    next_due_ms: int

    def due(self, now_ms):
        _need(type(self.next_due_ms) is int and type(now_ms) is int and
              self.next_due_ms>=0 and now_ms>=0,"INVALID_CADENCE")
        return now_ms>=self.next_due_ms

    def after_verified_full_commit(self, now_ms, *, verified):
        _need(verified is True and self.due(now_ms),"FULL_SCAN_NOT_VERIFIED_DUE")
        self.next_due_ms+=((now_ms-self.next_due_ms)//FULL_SCAN_INTERVAL_MS+1)*FULL_SCAN_INTERVAL_MS


class Fence:
    """Only one process uses an acquired Fence; all operations serialize locally.

    backend.read() -> Heads, backend.cas(expected: Heads, next: Lease,
    new_runtime_sha: str) -> Heads | None. CAS None is definitive rejection;
    failure/timeout is ambiguous and fences this process permanently. No
    automatic retry, rebase, force push or unverified takeover.
    """
    def __init__(self, backend, heads, *, clock_ms, monotonic_ms, local_deadline_ms):
        self.backend=backend
        self.heads=heads
        self.clock=clock_ms
        self.monotonic=monotonic_ms
        self.local_deadline=local_deadline_ms
        self.hard_deadline=None
        self.dead=False
        self._lock=threading.Lock()

    @classmethod
    def acquire(cls, backend, owner, *, clock_ms, monotonic_ms, ttl_ms, attempt_status, verify_dispatch_authority, nonce_factory=lambda:secrets.token_hex(16), hard_deadline_ms=None):
        owner.validate()
        # A new workflow/guard cannot retroactively change older workflow runs.
        # Actual cutover authority (legacy workflow disabled and all old runs
        # drained, approved build/workflow exact) must be verified externally.
        _need(owner.attempt==1 and verify_dispatch_authority(owner) is True,"DISPATCH_AUTHORITY_UNVERIFIED")
        _need(type(ttl_ms) is int and 0 < ttl_ms <= MAX_LEASE_MS, "INVALID_TTL")
        begin_mono=monotonic_ms()
        now=clock_ms()
        _need(_ts(now) and type(begin_mono) is int and begin_mono>=0,"INVALID_CLOCK")
        if hard_deadline_ms is not None:
            _need(type(hard_deadline_ms) is int and hard_deadline_ms>begin_mono,'INVALID_JOB_DEADLINE')
            ttl_ms=min(ttl_ms,hard_deadline_ms-begin_mono)
        local_deadline=begin_mono+ttl_ms
        def acquire_budget():
            left=local_deadline-monotonic_ms()
            _need(left>0,'LEASE_ACQUIRE_TIMEOUT')
            return left
        reader=getattr(backend,'read_owned',None)
        def read_acquire():
            return reader(acquire_budget) if hard_deadline_ms is not None and callable(reader) else backend.read()
        heads=read_acquire();heads.validate()
        old=heads.lease
        _need(owner.run_id>old.owner_high_water,'OWNER_RUN_ALREADY_SEEN')
        if old.owner is not None:
            _need(now >= old.expires_ms, "OWNER_ACTIVE_SKIP")
            # Query exactly the previous run *attempt*, not a newer rerun or
            # a similarly named workflow. API errors/unknown statuses HOLD.
            proof=attempt_status(old.owner)
            _need(isinstance(proof,AttemptStatus) and proof.owner==old.owner and
                  proof.status=="completed" and proof.conclusion in TERMINAL,"OWNER_NOT_CONFIRMED_TERMINAL")
        now2=clock_ms()
        _need(_ts(now2) and now2>=now, "CLOCK_REVERSED")
        local_deadline=begin_mono+ttl_ms
        # Monotonic budget starts before authority reads, and is never lengthened.
        remaining=local_deadline-monotonic_ms()
        _need(0 < remaining <= ttl_ms,"LEASE_ACQUIRE_TIMEOUT")
        new=Lease(old.generation+1,heads.runtime_sha,owner,nonce_factory(),
                  now2,now2+remaining,old.last_transition_id,owner.run_id)
        new.validate()
        try:
            writer=getattr(backend,'cas_owned',None)
            acquired=writer(heads,new,heads.runtime_sha,acquire_budget,0) if hard_deadline_ms is not None and callable(writer) else backend.cas(heads,new,heads.runtime_sha)
        except Exception as exc:
            raise Hold("ACQUIRE_AMBIGUOUS_NO_RETRY") from exc
        _need(isinstance(acquired,Heads),"ACQUIRE_CAS_LOST")
        acquired.validate()
        _need(acquired.lease==new and acquired.lease_sha!=heads.lease_sha and read_acquire()==acquired,"ACQUIRE_UNEXPECTED_REF")
        fence=cls(backend,acquired,clock_ms=clock_ms,monotonic_ms=monotonic_ms,local_deadline_ms=local_deadline)
        if hard_deadline_ms is not None:fence.bind_hard_deadline(hard_deadline_ms)
        return fence

    def bind_hard_deadline(self,deadline):
        _need(not self.dead and type(deadline) is int and deadline>self.monotonic()
            and (self.hard_deadline is None or deadline<=self.hard_deadline),'INVALID_JOB_DEADLINE')
        self.hard_deadline=deadline

    def _effective_deadline(self):
        return min(self.local_deadline,self.hard_deadline) if self.hard_deadline is not None else self.local_deadline

    def remaining_io_ms(self):
        _need(not self.dead,'FENCE_DEAD')
        now=self.clock();mono=self.monotonic()
        if not (_ts(now) and type(mono) is int and now>=self.heads.lease.issued_ms):
            self.dead=True;raise Hold('FENCE_CLOCK_INVALID')
        remaining=min(self.heads.lease.expires_ms-now,self._effective_deadline()-mono)
        if remaining<=0:
            self.dead=True;raise Hold('FENCE_HARD_OR_LEASE_DEADLINE')
        return remaining

    def _read_owned(self):
        reader=getattr(self.backend,'read_owned',None)
        return reader(self.remaining_io_ms) if callable(reader) else self.backend.read()

    def _cas_owned(self,current,new,runtime_sha,reserve_ms,before_atomic=None):
        writer=getattr(self.backend,'cas_owned',None)
        if callable(writer):
            return writer(current,new,runtime_sha,self.remaining_io_ms,reserve_ms,before_atomic=before_atomic)
        if before_atomic is not None:before_atomic()
        return self.backend.cas(current,new,runtime_sha)

    def _current(self, reserve_ms):
        _need(type(reserve_ms) is int and 0 <= reserve_ms <= MAX_IO_RESERVE_MS,"INVALID_IO_RESERVE")
        _need(not self.dead,"FENCE_DEAD")
        now=self.clock();mono=self.monotonic()
        _need(_ts(now) and type(mono) is int and self.heads.lease.issued_ms<=now
              and now+reserve_ms<self.heads.lease.expires_ms and mono+reserve_ms<self._effective_deadline(),
              "FENCE_EXPIRED_OR_CLOCK_REVERSED")
        actual=self._read_owned();actual.validate()
        _need(actual==self.heads,"FENCE_REF_CHANGED")
        # Check again after the remote read: the budget did not stop during I/O.
        after=self.clock();later=self.monotonic()
        _need(_ts(after) and after>=now and type(later) is int and later>=mono and
              after+reserve_ms<self.heads.lease.expires_ms and later+reserve_ms<self._effective_deadline(),
              "FENCE_EXPIRED_AFTER_CHECK")
        return actual

    def before_fetch(self, *, reserve_ms):
        """Call immediately before each network request, with its maximum I/O budget.

        A real market result is not committed solely because this check passes:
        persist independently validates the current fence and exact prior state.
        """
        with self._lock:
            try:
                self._current(reserve_ms)
            except Exception:
                self.dead=True
                raise

    def commit_transition(self, *, expected_runtime_sha, new_runtime_sha, transition_id, validate_detached_transition, reserve_ms):
        with self._lock:
            try:
                current=self._current(reserve_ms)
                _need(current.runtime_sha==expected_runtime_sha and
                      isinstance(new_runtime_sha,str) and HEX40.fullmatch(new_runtime_sha) and
                      new_runtime_sha!=expected_runtime_sha,"RUNTIME_GENERATION_CHANGED")
                _need(isinstance(transition_id,str) and HEX64.fullmatch(transition_id) and
                      transition_id!=current.lease.last_transition_id,"DUPLICATE_TRANSITION")
                # The caller validates actual native lifecycle identity, total
                # accounting/history, no new admissions and immutable unrelated
                # books; missing proof is not a successful transition.
                _need(validate_detached_transition(expected_runtime_sha,new_runtime_sha,transition_id) is True,
                      "TRANSITION_PROOF_MISSING")
                self._current(reserve_ms)
                new=replace(current.lease,generation=current.lease.generation+1,
                            runtime_sha=new_runtime_sha,last_transition_id=transition_id)
                # Backend must atomically CAS BOTH refs, never commit the
                # runtime first and update the fence later.
                actual=self._cas_owned(current,new,new_runtime_sha,reserve_ms)
                _need(isinstance(actual,Heads),"ATOMIC_CAS_LOST")
                actual.validate()
                _need(actual.lease==new and actual.lease_sha!=current.lease_sha and self._read_owned()==actual,"ATOMIC_CAS_UNEXPECTED")
                _need(self.remaining_io_ms()>reserve_ms,'FENCE_ACK_AFTER_DEADLINE')
                self.heads=actual
                return actual
            except Exception:
                self.dead=True
                raise

    def renew(self, *, ttl_ms, reserve_ms, attempt_status):
        """Same live run and native runtime, forward atomic lease generation only.

        A provider must return the exact current run attempt as in_progress.
        The old lease must still be live after proof and sufficient I/O budget.
        New monotonic deadline starts before proof; never re-open an expired or
        ambiguous owner. No market source or runtime timestamp is modified.
        """
        with self._lock:
            try:
                _need(type(ttl_ms) is int and 0<ttl_ms<=MAX_LEASE_MS,'INVALID_TTL')
                current=self._current(reserve_ms)
                old=current.lease;owner=old.owner
                _need(owner is not None and owner.attempt==1,'RENEW_OWNER_UNKNOWN')
                begin=self.monotonic();issued=self.clock()
                proof=attempt_status(owner)
                _need(type(proof) is AttemptStatus and proof.owner==owner and proof.status=='in_progress'
                    and proof.conclusion is None,'RENEW_ATTEMPT_NOT_CURRENT')
                self._current(reserve_ms)
                now=self.clock();mono=self.monotonic()
                _need(_ts(issued) and issued>old.issued_ms and now>=issued and mono>=begin,'RENEW_CLOCK_UNVERIFIED')
                if self.hard_deadline is not None:
                    _need(begin+ttl_ms<=self.hard_deadline,'RENEW_EXTENDS_JOB_DEADLINE')
                deadline=begin+ttl_ms;expires=issued+ttl_ms
                _need(deadline>self.local_deadline and expires>old.expires_ms and
                    mono+reserve_ms<deadline and now+reserve_ms<expires,'RENEW_NO_EXTENSION')
                new=replace(old,generation=old.generation+1,issued_ms=issued,expires_ms=expires)
                actual=self._cas_owned(current,new,current.runtime_sha,reserve_ms)
                _need(isinstance(actual,Heads),'RENEW_ATOMIC_CAS_LOST')
                actual.validate()
                _need(actual.lease==new and actual.runtime_sha==current.runtime_sha and
                    actual.lease_sha!=current.lease_sha and self._read_owned()==actual,'RENEW_READBACK_MISMATCH')
                # A lost/delayed acknowledgement cannot revive the old local
                # owner. Future takeover still observes this durable extension.
                ack_mono=self.monotonic();ack_wall=self.clock()
                _need(ack_mono>=mono and ack_wall>=now and ack_mono+reserve_ms<min(deadline,self._effective_deadline())
                    and ack_wall+reserve_ms<min(expires,old.expires_ms),'RENEW_ACK_AFTER_OLD_DEADLINE')
                self.heads=actual;self.local_deadline=deadline
                return actual
            except Exception:
                self.dead=True
                raise

    def release(self, *, reserve_ms, cadence):
        with self._lock:
            _need(type(reserve_ms) is int and 0<=reserve_ms<=MAX_IO_RESERVE_MS,"INVALID_IO_RESERVE")
            _need(isinstance(cadence,ScanCadence) and not cadence.due(self.monotonic()+reserve_ms),"FULL_SCAN_DUE_CONTINUE")
            try:
                current=self._current(reserve_ms)
            except Exception:
                self.dead=True
                raise
            # A terminal active order can coincide with crossing the 120s due
            # clock during the remote fence read. Keep ownership for full scan;
            # this is not an ambiguous CAS and does not kill the local owner.
            _need(not cadence.due(self.monotonic()+reserve_ms),"FULL_SCAN_DUE_CONTINUE")
            def still_not_due():
                if cadence.due(self.monotonic()+reserve_ms):
                    raise _FullScanDueBeforeAtomic("FULL_SCAN_DUE_CONTINUE")
            try:
                new=Lease(current.lease.generation+1,current.runtime_sha,last_transition_id=current.lease.last_transition_id,
                          owner_high_water=current.lease.owner_high_water)
                actual=self._cas_owned(current,new,current.runtime_sha,reserve_ms,before_atomic=still_not_due)
                _need(isinstance(actual,Heads),"RELEASE_CAS_LOST")
                actual.validate()
                _need(actual.lease==new and actual.lease_sha!=current.lease_sha and self._read_owned()==actual,"RELEASE_CAS_UNEXPECTED")
                _need(self.remaining_io_ms()>reserve_ms,'FENCE_RELEASE_ACK_AFTER_DEADLINE')
            except _FullScanDueBeforeAtomic:
                # This private sentinel comes only from our exact pre-push
                # check. No durable release occurred; native full scan is due.
                raise
            except Exception:
                self.dead=True
                raise
            # A released/ambiguous process may never fetch or persist again.
            self.dead=True
            return actual
