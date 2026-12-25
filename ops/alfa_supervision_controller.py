"""Native 0012 controller on the verified disposable two-ref transaction writer.

This is an actual controller step, not a production entrypoint. The single
owner has exactly one native raw full scan or one native active-only mutation
per step. Missing exact source chronology is HOLD, never a fabricated tick.
The provider activation authority and live deadline measurements are separate.
"""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil

from alfa_supervision_lease import Fence,Hold,ScanCadence
from ops import alfa_supervised_commit as commit,alfa_supervised_state as micro
from ops import alfa_state_branch as ordinary
from mexc_dashboard_events_v1717 import event_index
from ops.alfa_mexc_pb_native_binding_off import bind_active
from ops.alfa_mexc_pb_source_off import Source

WATCH_INTERVAL_MS=2000
WATCH_TARGET_MAX_MS=3000
LEGACY_WORKFLOW_ID=461041859
LEGACY_WORKFLOW_PATH='.github/workflows/alfa-paper.yml'
LEGACY_WORKFLOW_BLOB='22048be7a97e0419cdf5eb18c9ef81a36129513f'


def _need(ok,reason):
    if not ok:raise Hold(reason)


@dataclass(frozen=True)
class Wake:
    kind:str
    deadline_mono_ms:int
    deadline_wall_ms:int
    lateness_ms:int


class WatchCadence:
    """One full scan has priority at its due time; no synthetic catch-up scans.

    Watch deadline is min(last actual start+2s, pending TTL, full due). The
    first watch is immediate. Unknown source does not busy-spin on past TTL;
    it retries on the next normal watch only. Wall-clock drift is fail closed.
    """
    def __init__(self,full,wall_ms,mono_ms):
        _need(type(full) is ScanCadence and type(wall_ms) is int and type(mono_ms) is int,'CONTROLLER_CLOCK')
        self.full=full;self.wall=wall_ms;self.mono=mono_ms
        self.next_watch=mono_ms;self.last_watch_wall=None

    def plan(self,active,wall_ms,mono_ms):
        _need(type(wall_ms) is int and type(mono_ms) is int and wall_ms>=self.wall and mono_ms>=self.mono
            and abs((wall_ms-self.wall)-(mono_ms-self.mono))<=1000,'CONTROLLER_CLOCK_REVERSED_OR_DRIFT')
        self.wall=wall_ms;self.mono=mono_ms
        def item(kind,deadline):
            return Wake(kind,deadline,wall_ms+(deadline-mono_ms),max(0,mono_ms-deadline))
        if self.full.due(mono_ms):return item('FULL',self.full.next_due_ms)
        if not active:return item('FLAT',self.full.next_due_ms)
        expires=[]
        for a in active.values():
            if a['phase']=='PENDING_LIMIT':
                expiry=a['expires_ts']
                _need(type(expiry) is int and expiry>a['placed_ts'],'CONTROLLER_EXPIRY_UNKNOWN')
                if self.last_watch_wall is None or expiry>self.last_watch_wall:
                    expires.append(mono_ms+expiry-wall_ms)
        deadline=min([self.next_watch,self.full.next_due_ms,*expires])
        if deadline==self.full.next_due_ms:return item('WAIT_FULL',deadline)
        return item('WATCH' if deadline<=mono_ms else 'WAIT_WATCH',deadline)

    def watch_started(self,wall_ms,mono_ms):
        _need(wall_ms>=self.wall and mono_ms>=self.mono,'CONTROLLER_CLOCK_REVERSED')
        self.last_watch_wall=wall_ms;self.next_watch=mono_ms+WATCH_INTERVAL_MS


class FixtureEventSource:
    """Exact synthetic native rows/receipts for disposable fixture only."""
    def __init__(self,observations):
        _need(type(observations) is dict,'FIXTURE_EVENT_CORPUS')
        self._observations=deepcopy(observations);self.calls=0
    def take(self,active,now):
        self.calls+=1
        _need(now in self._observations,'FIXTURE_EVENT_MISSING')
        rows,receipts=deepcopy(self._observations.pop(now))
        _need(set(rows)==set(receipts)=={a['symbol'] for a in active.values()},'FIXTURE_ACTIVE_SCOPE')
        return rows,receipts


class PBSourceCheck:
    """Bind actual synchronized book observation to exact owned active state.

    Current provider frame carries whole-book CTS, not native BBO event time.
    No quote row can be returned without independent exact event+M1 chronology.
    """
    def __init__(self,sources):
        _need(type(sources) is dict and all(type(x) is Source for x in sources.values()),'PB_SOURCE_SCOPE')
        self.sources=dict(sources)

    def inspect(self,controller,memory,active,receipts):
        import mexc_profit_v168 as p
        _need(set(receipts)==set(self.sources)=={a['symbol'] for a in active.values()},'PB_ACTIVE_SCOPE')
        bound=[]
        for slot,a in active.items():
            native=micro._book(memory)[slot+'_active']
            with bind_active(self.sources[a['symbol']],receipts[a['symbol']],active=native,
                runtime_sha=controller.fence.heads.runtime_sha,lease_generation=controller.fence.heads.lease.generation,
                clock_ms=controller.fence.clock,
                verify_fenced_owner=lambda runtime,generation,digest:controller.verify_owner(runtime,generation,slot,digest),
                verify_native_witness=p._valid_primary_leverage_record) as (binding,check):
                check()
                bound.append(binding)
        _need(all(x.watch_status=='HOLD_NATIVE_BBO_EVENT_CLOCK' for x in bound),'PB_UNEXPECTED_WATCH_RELEASE')
        return {'status':'HOLD_NATIVE_BBO_EVENT_CLOCK','observed_books':len(bound),'committed':False}


class ReplayMarket:
    """Immutable exact URL response corpus: no network in disposable controller.

    A native fully captured fixture can execute actual run_cycle without an
    arbitrary fetch callback escaping fixture scope; absent URL fails closed.
    """
    def __init__(self,responses):
        _need(type(responses) is dict and all(type(k) is str and type(v) is dict for k,v in responses.items()),'REPLAY_CORPUS')
        self._responses=deepcopy(responses);self.calls=[]
    def fetch(self,url,timeout=7.0):
        _need(url in self._responses,'REPLAY_MISSING_NATIVE_URL')
        self.calls.append(url)
        return deepcopy(self._responses[url])


class Controller:
    def __init__(self,backend,fence,archive_dir,cadence,*,reserve_ms=100):
        _need(type(backend) is commit.GitSupervisionBackend and type(fence) is Fence and fence.backend is backend
            and type(cadence) is WatchCadence,'CONTROLLER_OWNED_FIXTURE_REQUIRED')
        self.backend=backend;self.fence=fence;self.archive=Path(archive_dir);self.cadence=cadence;self.reserve=reserve_ms

    def verify_owner(self,runtime,generation,slot,digest):
        self.fence.before_fetch(reserve_ms=self.reserve)
        if (self.fence.heads.runtime_sha,self.fence.heads.lease.generation)!=(runtime,generation):return False
        _,memory,_,_,_=self.backend.restore_owned(self.fence,self.archive)
        return micro._digest(micro._book(memory).get(slot+'_active'))==digest

    def inspect(self):
        self.fence.before_fetch(reserve_ms=self.reserve)
        self.backend.recover_archive_owned(self.fence,self.archive)
        state,memory,events,mark,paths=self.backend.restore_owned(self.fence,self.archive)
        active=micro.watch.active_snapshot(micro._book(memory))
        plan=self.cadence.plan(active,self.fence.clock(),self.fence.monotonic())
        return plan,state,memory,active

    def step(self,*,fixture_events=None,pb_source=None,pb_receipts=None,full_market=None):
        plan,state,memory,active=self.inspect()
        if plan.kind.startswith('WAIT'):return {'status':plan.kind,'wake':plan,'market_requests':0}
        if plan.kind=='FLAT':
            # No REST, WSS, market fetch or active-only poll while flat.
            # Keep the owner if a full scan becomes due during release checks.
            if self.cadence.full.due(self.fence.monotonic()+self.reserve):
                return {'status':'WAIT_FULL','wake':plan,'market_requests':0}
            try:self.fence.release(reserve_ms=self.reserve,cadence=self.cadence.full)
            except Hold as e:
                if str(e)=='FULL_SCAN_DUE_CONTINUE':return {'status':'WAIT_FULL','wake':plan,'market_requests':0}
                raise
            return {'status':'FLAT_RELEASED','market_requests':0}
        if plan.kind=='FULL':
            _need(type(full_market) is ReplayMarket,'FULL_REPLAY_REQUIRED')
            return self._full_native(state,memory,full_market)
        actual=self.fence.clock();mono=self.fence.monotonic()
        self.cadence.watch_started(actual,mono)
        if pb_source is not None:
            _need(fixture_events is None and type(pb_source) is PBSourceCheck,'CONTROLLER_MIXED_SOURCE')
            return pb_source.inspect(self,memory,active,pb_receipts)
        if fixture_events is None:
            return {'status':'HOLD_NATIVE_BBO_EVENT_CLOCK','market_requests':0,'wake_lateness_ms':plan.lateness_ms}
        _need(type(fixture_events) is FixtureEventSource,'CONTROLLER_EXACT_FIXTURE_SOURCE')
        self.fence.before_fetch(reserve_ms=self.reserve)
        rows,receipts=fixture_events.take(active,actual)
        # Actual source time is supplied by the native receipt, never planned wake.
        import mexc_multi_scanner as sc
        result=commit.commit_microstate(sc,self.backend,self.fence,rows=rows,receipts=receipts,now=actual,
            archive_dir=self.archive,reserve_ms=self.reserve)
        return {**result,'wake_lateness_ms':plan.lateness_ms,'market_requests':0}

    def _full_native(self,state,memory,market):
        """Existing native scanner once, on raw owned cursors, not validation-view clocks."""
        import alfa_runtime as native
        import mexc_multi_scanner as scanner
        with TemporaryDirectory(prefix='alfa-supervised-full-') as tmp:
            base=Path(tmp);previous=base/'previous';stage=base/'stage'
            previous.mkdir();stage.mkdir()
            raw=deepcopy(memory)
            # Remove only authenticated generation metadata. Do not change
            # native lifecycle cursors, financial state or prior full clocks.
            raw.pop(micro.KEY,None);micro._book(raw).pop(micro.KEY,None)
            (previous/native.STATE).write_bytes(commit._json_bytes(state))
            (previous/native.MEMORY).write_bytes(commit._json_bytes(raw))
            (previous/native.EVENTS).write_bytes(commit._json_bytes(event_index(state)))
            shutil.copytree(self.archive,previous/'research_archive')
            native._copy_previous(previous,stage)
            env=dict(os.environ)
            def fenced_fetch(url,timeout=7.0):
                self.fence.before_fetch(reserve_ms=self.reserve)
                return market.fetch(url,timeout)
            try:
                native._paper_environment()
                # Supervision must never re-run an owner session reset.
                for key in tuple(os.environ):
                    if key.startswith('ALFA_OWNER_SESSION_RESET'):os.environ.pop(key,None)
                scanner.run_cycle(stage/native.STATE,stage/native.MEMORY,notify=False,fetcher=fenced_fetch,manual_requests=())
                ns=native._json(stage/native.STATE);nm=native._json(stage/native.MEMORY)
                _need(ns.get('health',{}).get('status') in {'OK','DEGRADED'}
                    and ns['health'].get('fresh_quotes',0)>0 and ns['health'].get('fresh_analysis_count',0)>0,
                    'FULL_NATIVE_HEALTH')
                _need(ns.get('main_status')=='OK' and ns.get('manual_control',{}).get('mode')=='DISABLED','FULL_NATIVE_STATUS')
                ns['alfa_runtime']=state['alfa_runtime']
                _need(ns.get(micro.KEY) is None and nm.get(micro.KEY) is None and micro._book(nm).get(micro.KEY) is None,
                    'FULL_NATIVE_SUPERVISION_MARKER_LEAK')
                # Preserve the exact ordinary post-stage diagnostic hook on this
                # disposable stage. It must not write to the public runtime ref.
                try:
                    from alfa_native_dna_ab_source import after_stage
                    after_stage(previous,stage,ns,state)
                except Exception:
                    if 'native_dna_ab_replay' in state:ns['native_dna_ab_replay']=state['native_dna_ab_replay']
                    elif os.getenv('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE')=='true':
                        ns['native_dna_ab_replay']={'version':'ALFA_NATIVE_DNA_AB_JOURNAL_V1','status':'HOLD_STAGE_ERROR','paired_complete':0,'pair_report_threshold':30}
                result=commit.commit_fullstate(self.backend,self.fence,state=ns,memory=nm,events=event_index(ns),
                    prior_archive_dir=self.archive,archive_dir=stage/'research_archive',reserve_ms=self.reserve)
                # Refresh archive only after exact CAS acknowledgement, retaining
                # immutable old entries; no provider/runtime directory is used.
                for path in (stage/'research_archive').iterdir():
                    target=self.archive/path.name
                    if target.exists():_need(target.read_bytes()==path.read_bytes(),'FULL_ARCHIVE_RESTORE_CHANGED')
                    else:shutil.copyfile(path,target)
                self.cadence.full.after_verified_full_commit(self.fence.monotonic(),verified=True)
                return {**result,'fixture_fetch_attempts':len(market.calls),'market_requests':0}
            finally:
                os.environ.clear();os.environ.update(env)


class OwnerLoop:
    """Bounded owner loop, with exact same-owner renewal and no new market calls.

    Disposable backend only. A future provider runner must supply real job
    deadline and exact current run-attempt proof. The old workflow cannot be
    disabled by this class. If active at hard stop, do not pretend seamless
    handoff or release the live position's owner early.
    """
    def __init__(self,controller,*,hard_stop_mono_ms,lease_ttl_ms,renew_margin_ms,attempt_status):
        from alfa_supervision_lease import MAX_LEASE_MS
        _need(type(controller) is Controller and type(hard_stop_mono_ms) is int
            and hard_stop_mono_ms>controller.fence.monotonic()
            and type(lease_ttl_ms) is int and 0<lease_ttl_ms<=MAX_LEASE_MS
            and type(renew_margin_ms) is int and controller.reserve<renew_margin_ms<lease_ttl_ms,
            'OWNER_LOOP_DEADLINE')
        controller.fence.bind_hard_deadline(hard_stop_mono_ms)
        self.controller=controller;self.hard_stop=hard_stop_mono_ms;self.lease_ttl=lease_ttl_ms
        self.renew_margin=renew_margin_ms;self.attempt_status=attempt_status

    def _remaining(self):
        f=self.controller.fence
        return f.remaining_io_ms()

    def advance(self,*,fixture_events=None,pb_source=None,pb_receipts=None,full_market=None):
        c=self.controller;f=c.fence
        if f.dead:return {'status':'HOLD_FENCE_DEAD','market_requests':0}
        if self.hard_stop-f.monotonic()<=c.reserve:
            # Exact native active state cannot be fetched beyond the job IO
            # deadline. Never release/extend at this point or fabricate flat.
            return {'status':'HOLD_JOB_DEADLINE_HANDOFF_REQUIRED','market_requests':0}
        plan,_,_,active=c.inspect()
        renewed=False
        if active or plan.kind=='FULL':
            remaining=self._remaining()
            if remaining<=self.renew_margin:
                ttl=min(self.lease_ttl,self.hard_stop-f.monotonic()-c.reserve)
                if ttl<=remaining+c.reserve:
                    return {'status':'HOLD_ACTIVE_HANDOFF_REQUIRED','market_requests':0}
                f.renew(ttl_ms=ttl,reserve_ms=c.reserve,attempt_status=self.attempt_status)
                renewed=True
        if self.hard_stop-f.monotonic()<=c.reserve:
            return {'status':'HOLD_JOB_DEADLINE_HANDOFF_REQUIRED','market_requests':0}
        if plan.kind=='FULL' and full_market is None:
            return {'status':'HOLD_NATIVE_FULL_SOURCE_UNAVAILABLE','market_requests':0,'renewed':renewed}
        result=c.step(fixture_events=fixture_events,pb_source=pb_source,pb_receipts=pb_receipts,full_market=full_market)
        return {**result,'renewed':renewed}

    def run(self,*,fixture_events=None,full_markets=None,max_steps=10000):
        """No hosted scheduling or network adapter here; exact bounded fixture loop."""
        import time
        _need(type(max_steps) is int and 0<max_steps<=10000,'OWNER_LOOP_STEP_LIMIT')
        _need(full_markets is None or type(full_markets) is dict,'OWNER_LOOP_FULL_CORPUS')
        markets=dict(full_markets or {});last=None
        for _ in range(max_steps):
            if self.controller.fence.dead:return last or {'status':'HOLD_FENCE_DEAD','market_requests':0}
            now=self.controller.fence.monotonic()
            if now>=self.hard_stop-self.controller.reserve:
                return {'status':'HOLD_JOB_DEADLINE_HANDOFF_REQUIRED','market_requests':0}
            # Exact full corpus is consumed at most once, by its actual due
            # cadence. No duplicate full scan and no fabricated catch-up.
            due=self.controller.cadence.full.next_due_ms
            market=markets.get(due) if now>=due else None
            last=self.advance(fixture_events=fixture_events,full_market=market)
            status=last['status']
            if status=='COMMITTED_NATIVE_FULL_SUCCESSOR_FIXTURE':markets.pop(due,None)
            if status in ('FLAT_RELEASED','HOLD_FENCE_DEAD','HOLD_JOB_DEADLINE_HANDOFF_REQUIRED',
                          'HOLD_ACTIVE_HANDOFF_REQUIRED','HOLD_NATIVE_FULL_SOURCE_UNAVAILABLE'):
                return last
            if status.startswith('WAIT'):
                now=self.controller.fence.monotonic()
                wake=last['wake'].deadline_mono_ms
                renewal=self.controller.fence.local_deadline-self.renew_margin
                # No busy-spin: wake at actual next action or renewal/stop.
                until=min(wake,self.hard_stop-self.controller.reserve,renewal if renewal>now else wake)
                if until>now:time.sleep((until-now)/1000)
                continue
            # A completed/held watch schedules next watch; another step reads
            # only immutable owned state and will return WAIT or FULL.
        return {'status':'HOLD_OWNER_LOOP_STEP_LIMIT','market_requests':0}
