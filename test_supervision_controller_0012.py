"""0012 native controller tests: no network or production refs."""
import unittest
import test_supervised_commit_0012 as fixture
from ops import alfa_supervision_controller as control
from ops import alfa_supervised_commit as commit,alfa_supervised_state as micro
from alfa_supervision_lease import ScanCadence,Hold


class WatchTimelineTests(unittest.TestCase):
    def test_two_observed_ttl_delay_targets_without_rewriting_time(self):
        # Existing recorded delays, used only as timing targets. Exact TTL is
        # unchanged. Synthetic scheduler wake is not a historical cancellation.
        for delay in (53364,51550):
            placed=1798190000000;expiry=placed+900000
            active={'slot':{'phase':'PENDING_LIMIT','placed_ts':placed,'expires_ts':expiry}}
            wall=expiry-1000;mono=100000
            x=control.WatchCadence(ScanCadence(mono+60000),wall,mono)
            self.assertEqual(x.plan(active,wall,mono).kind,'WATCH')
            x.watch_started(wall,mono)
            due=x.plan(active,wall,mono)
            self.assertEqual((due.kind,due.deadline_wall_ms),('WAIT_WATCH',expiry))
            # Inject 1s scheduler delay. Never set event time to requested wake.
            at=x.plan(active,expiry+1000,mono+2000)
            self.assertEqual((at.kind,at.lateness_ms),('WATCH',1000))
            self.assertLessEqual(at.lateness_ms,control.WATCH_TARGET_MAX_MS)
            self.assertGreater(delay,control.WATCH_TARGET_MAX_MS)
            self.assertEqual(active['slot']['expires_ts'],expiry)
            x.watch_started(expiry+1000,mono+2000)
            unknown=x.plan(active,expiry+1000,mono+2000)
            self.assertEqual(unknown.kind,'WAIT_WATCH')
            self.assertEqual(unknown.deadline_wall_ms,expiry+3000)

    def test_full_scan_due_priority_and_clock_drift(self):
        x=control.WatchCadence(ScanCadence(1000),10000,900)
        a={'slot':{'phase':'PENDING_LIMIT','placed_ts':1,'expires_ts':10100}}
        x.watch_started(10000,900)
        self.assertEqual(x.plan(a,10000,900).kind,'WAIT_FULL')
        self.assertEqual(x.plan(a,10100,1000).kind,'FULL')
        with self.assertRaises(Hold):x.plan(a,14000,1001)


class ActualControllerMicroTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.NativeFencedGitCommitTests(methodName='runTest')
        self.f.setUp();self.addCleanup(self.f.doCleanups)

    def test_native_expiry_actual_clock_then_flat_zero_fetch(self):
        f=self.f
        backend,_=commit.GitSupervisionBackend.cutover_fixture(f.git,f.control,f.archive)
        expiry=micro._book(f.fixture.memory)[f.fixture.slot+'_active']['expires_ts']
        f.clocks(expiry-1000)
        fence=f.acquire(backend,100,ttl=300000)
        cadence=control.WatchCadence(ScanCadence(f.mono+120000),f.wall,f.mono)
        ctl=control.Controller(backend,fence,f.archive,cadence)
        prior=backend.read()
        self.assertEqual(ctl.step()['status'],'HOLD_NATIVE_BBO_EVENT_CLOCK')
        self.assertEqual(backend.read(),prior)
        wake=ctl.step()['wake'];self.assertEqual(wake.deadline_wall_ms,expiry)
        f.clocks(expiry+1000)
        rows,receipts=f.source(f.wall,101.,101.01)
        rows['LINK_USDT']['candles_1m']=[{'t':t//1000,'o':101.,'h':101.1,'l':100.99,'c':101.}
                                        for t in range(f.now,expiry,60000)]
        source=control.FixtureEventSource({f.wall:(rows,receipts)})
        result=ctl.step(fixture_events=source)
        self.assertEqual(result['status'],'COMMITTED_NATIVE_MICROSTATE_FIXTURE',result)
        self.assertEqual(result['wake_lateness_ms'],1000)
        s,m,e,_,_=backend.restore_owned(fence,f.archive);b=micro._book(m)
        self.assertIsNone(b[f.fixture.slot+'_active'])
        self.assertEqual(b[f.fixture.slot+'_unfilled'][-1]['reason'],'LIMIT_EXPIRED')
        self.assertEqual(s[micro.KEY]['supervision_asof_ts'],expiry+1000)
        self.assertEqual(s['main_summary']['trades'],0)
        self.assertEqual(s['main_summary']['free_slots'],2)
        self.assertEqual(s['main_summary']['cycles'],2)
        self.assertEqual(source.calls,1)
        out=ctl.step(fixture_events=source)
        self.assertEqual(out,{'status':'FLAT_RELEASED','market_requests':0})
        self.assertEqual(source.calls,1)
        print('CONTROLLER_TTL_FIXTURE',{'target_wake_delay_ms':1000,'native_cancel':1,'retro_fill':0,
            'full_cycles_unchanged':2,'flat_extra_market_fetches':0,'provider_writes':0})


class ActualControllerFullTests(unittest.TestCase):
    def test_actual_native_full_scan_from_owned_raw_prior(self):
        """Native seven-asset fixture capture only; no generated market signal."""
        import os,time,subprocess
        from copy import deepcopy
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import test_alfa_runtime as rt
        import alfa_runtime as native
        import mexc_multi_scanner as sc
        from ops import alfa_state_branch as ordinary
        from alfa_supervision_lease import Fence,Owner,AttemptStatus
        fixed=1798190400000
        with TemporaryDirectory(prefix='alfa-disposable-git-') as td,patch.dict(os.environ,{}):
            base=Path(td);repo=base/'transport';remote=base/'remote.git'
            subprocess.run(['git','init','--bare','--quiet',str(remote)],check=True)
            subprocess.run(['git','init','--quiet',str(repo)],check=True)
            subprocess.run(['git','-C',str(repo),'remote','add','origin',str(remote)],check=True)
            git=commit.GitObjects.fixture_only(repo,remote,base)
            with patch('time.time',return_value=fixed/1000):
                first=native.run_one(base/'.alfa-state',bootstrap=True,fetcher=rt.fixture)
            prev=(base/'.alfa-state'/'current').resolve()
            (repo/'state').mkdir()
            (repo/'identity.json').write_bytes(commit._json_bytes(first['alfa_runtime']))
            for name in ordinary.NAMES:(repo/'state'/name).write_bytes((prev/name).read_bytes())
            archive=base/'owned-archive';archive.mkdir()
            import shutil
            for path in (prev/'research_archive').glob('*'):
                shutil.copyfile(path,archive/path.name)
                target=repo/'state'/'research_archive';target.mkdir(exist_ok=True)
                shutil.copyfile(path,target/path.name)
            git.git('add','--all');git.git('commit','--quiet','-m','native full fixture prior')
            parent=git.git('rev-parse','HEAD').decode().strip();git.git('push','origin',parent+':'+commit.RUNTIME_REF)
            backend,_=commit.GitSupervisionBackend.cutover_fixture(git,{'version':commit.VERSION,'scope':'DISPOSABLE_LOCAL_FIXTURE',
                'legacy_runtime_sha':parent,'epoch':'e'*64,'approved_build':'b'*40},archive)
            now=fixed+120000
            fence=Fence.acquire(backend,Owner(100,1,'b'*40),clock_ms=lambda:now,monotonic_ms=lambda:100000,
                ttl_ms=300000,attempt_status=lambda o:AttemptStatus(o,'completed','success'),
                verify_dispatch_authority=lambda o:True,nonce_factory=lambda:'f'*32)
            raw=native._json(prev/native.MEMORY);corpus={}
            def collect(url,timeout=7.):
                value=rt.fixture(url);corpus[url]=value;return value
            # One acquisition-only fixture capture from the exact frozen
            # native scanner inputs, not a second economic/admission replay.
            with patch('time.time',return_value=now/1000):
                sc.run_scan(fetcher=collect,deposit=100.,risk_pct=3.,max_leverage=5.,memory=deepcopy(raw),
                    apply_locks=False,primary_profit=True)
                cadence=control.WatchCadence(ScanCadence(100000),now,100000)
                ctl=control.Controller(backend,fence,archive,cadence)
                market=control.ReplayMarket(corpus)
                result=ctl.step(full_market=market)
            self.assertEqual(result['status'],'COMMITTED_NATIVE_FULL_SUCCESSOR_FIXTURE',result)
            s,m,e,_,_=backend.restore_owned(fence,archive)
            self.assertEqual(s['main_summary']['cycles'],first['main_summary']['cycles']+1)
            self.assertEqual(s['updated_ts'],now)
            self.assertEqual(s['alfa_runtime'],first['alfa_runtime'])
            self.assertGreater(len(market.calls),0)
            self.assertEqual(cadence.full.next_due_ms,220000)
            print('CONTROLLER_NATIVE_FULL_FIXTURE',{'native_full_successor':1,'replay_calls':len(market.calls),
                'external_market_requests':0,'provider_writes':0})


class ProviderReadinessTests(unittest.TestCase):
    def test_current_active_legacy_holds_before_rule_or_write(self):
        from ops import alfa_supervision_provider_guard as provider
        from unittest.mock import patch
        g=provider.ReadOnlyProvider('fixture-not-a-real-token')
        head='a'*40
        main={'ref':'refs/heads/main','object':{'type':'commit','sha':head}}
        legacy={'id':control.LEGACY_WORKFLOW_ID,'path':control.LEGACY_WORKFLOW_PATH,'state':'active'}
        with patch.object(g,'_get',side_effect=[main,legacy]) as reads:
            out=g.inspect(approved_main=head)
        self.assertEqual(out,{'status':'HOLD_LEGACY_WORKFLOW_NOT_DISABLED','provider_write_authority':False})
        self.assertEqual(reads.call_count,2)
        legacy['state']='disabled_manually'
        drained={'total_count':0,'workflow_runs':[]}
        protected=[{'type':'non_fast_forward'},{'type':'deletion'}]
        with patch.object(g,'_get',side_effect=[main,legacy,*[drained for _ in provider.NONTERMINAL],protected,protected]):
            out=g.inspect(approved_main=head)
        self.assertEqual(out['status'],'HOLD_PROVIDER_WRITE_AUTHORITY_NOT_RELEASED')
        self.assertFalse(out['provider_write_authority'])
        with self.assertRaises(Hold):g._get('/unknown')


class OwnerRenewalTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.NativeFencedGitCommitTests(methodName='runTest')
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.backend,_=commit.GitSupervisionBackend.cutover_fixture(self.f.git,self.f.control,self.f.archive)

    def test_same_owner_atomic_extension_covers_15m_pending_without_runtime_change(self):
        from alfa_supervision_lease import AttemptStatus
        f=self.f;backend=self.backend
        fence=f.acquire(backend,100,ttl=300000)
        old=fence.heads;runtime=old.runtime_sha
        expiry=micro._book(f.fixture.memory)[f.fixture.slot+'_active']['expires_ts']
        self.assertEqual(expiry-f.now,900000)
        # Renewal mechanics only, not a simulated 280s of actual market scan.
        f.clocks(f.now+280000)
        full=ScanCadence(f.mono+120000)
        ctl=control.Controller(backend,fence,f.archive,control.WatchCadence(full,f.wall,f.mono))
        loop=control.OwnerLoop(ctl,hard_stop_mono_ms=f.mono+1000000,lease_ttl_ms=900000,
            renew_margin_ms=30000,attempt_status=lambda owner:AttemptStatus(owner,'in_progress',None))
        out=loop.advance()
        self.assertEqual(out['status'],'HOLD_NATIVE_BBO_EVENT_CLOCK')
        self.assertTrue(out['renewed'])
        new=fence.heads
        self.assertEqual(new.runtime_sha,runtime)
        self.assertNotEqual(new.lease_sha,old.lease_sha)
        self.assertEqual(new.lease.generation,old.lease.generation+1)
        self.assertEqual(new.lease.owner,old.lease.owner)
        self.assertEqual(new.lease.owner_high_water,old.lease.owner_high_water)
        self.assertEqual(new.lease.nonce,old.lease.nonce)
        self.assertEqual(new.lease.last_transition_id,old.lease.last_transition_id)
        self.assertGreater(new.lease.expires_ms,expiry)
        self.assertEqual(backend.read(),new)
        self.assertEqual(ctl.step()['status'],'WAIT_WATCH')
        s,m,e,_,_=backend.restore_owned(fence,f.archive)
        self.assertEqual(s['updated_ts'],f.now);self.assertEqual(s['main_summary']['cycles'],2)
        self.assertEqual(micro._book(m)[f.fixture.slot+'_active']['expires_ts'],expiry)
        self.assertFalse(fence.dead)
        print('OWNER_RENEWAL_FIXTURE',{'old_lease_ms':300000,'renewed_lease_ms':900000,'ttl_ms':900000,
            'runtime_unchanged':True,'same_owner':True,'market_requests':0,'production_writes':0})

    def test_renew_wrong_attempt_or_expired_fails_closed(self):
        from alfa_supervision_lease import AttemptStatus,Owner
        f=self.f;backend=self.backend
        fence=f.acquire(backend,100,ttl=10000);old=backend.read();f.clocks(f.now+1000)
        with self.assertRaisesRegex(Hold,'RENEW_ATTEMPT_NOT_CURRENT'):
            fence.renew(ttl_ms=300000,reserve_ms=100,attempt_status=lambda o:
                AttemptStatus(Owner(o.run_id+1,o.attempt,o.build_sha),'in_progress',None))
        self.assertTrue(fence.dead);self.assertEqual(backend.read(),old)
        f.clocks(f.now+10001)
        nxt=f.acquire(backend,101,ttl=1000);before=backend.read()
        f.clocks(f.now+11002)
        with self.assertRaisesRegex(Hold,'FENCE_EXPIRED'):
            nxt.renew(ttl_ms=300000,reserve_ms=100,attempt_status=lambda o:AttemptStatus(o,'in_progress',None))
        self.assertTrue(nxt.dead);self.assertEqual(backend.read(),before)

    def test_atomic_renew_lost_ack_fences_old_process_and_recovers_exact_generation(self):
        from alfa_supervision_lease import AttemptStatus
        f=self.f;backend=self.backend
        fence=f.acquire(backend,100,ttl=10000);old=fence.heads
        f.clocks(f.now+1000)
        push=f.git.atomic_push
        def lost(runtime,lease):
            push(runtime,lease);raise Hold('SIMULATED_RENEW_ACK_LOST')
        f.git.atomic_push=lost
        try:
            with self.assertRaisesRegex(Hold,'SIMULATED_RENEW_ACK_LOST'):
                fence.renew(ttl_ms=300000,reserve_ms=100,attempt_status=lambda o:AttemptStatus(o,'in_progress',None))
        finally:f.git.atomic_push=push
        self.assertTrue(fence.dead)
        actual=backend.read()
        self.assertEqual(actual.runtime_sha,old.runtime_sha)
        self.assertEqual(actual.lease.generation,old.lease.generation+1)
        self.assertEqual(actual.lease.owner,old.lease.owner)
        self.assertEqual(actual.lease.expires_ms,f.wall+300000)
        with self.assertRaisesRegex(Hold,'OWNER_ACTIVE_SKIP'):f.acquire(backend,101)
        f.clocks(actual.lease.expires_ms+1)
        next_owner=f.acquire(backend,101)
        self.assertEqual(next_owner.heads.runtime_sha,old.runtime_sha)
        self.assertEqual(next_owner.heads.lease.owner_high_water,101)

    def test_bounded_loop_hold_active_at_job_deadline_no_fetch_or_early_release(self):
        from alfa_supervision_lease import AttemptStatus
        from unittest.mock import patch
        f=self.f;backend=self.backend
        fence=f.acquire(backend,100,ttl=300000);old=fence.heads
        cadence=control.WatchCadence(ScanCadence(f.mono+120000),f.wall,f.mono)
        ctl=control.Controller(backend,fence,f.archive,cadence)
        loop=control.OwnerLoop(ctl,hard_stop_mono_ms=f.mono+6500,lease_ttl_ms=300000,
            renew_margin_ms=1000,attempt_status=lambda owner:AttemptStatus(owner,'in_progress',None))
        sleeps=[]
        def sleep(seconds):
            sleeps.append(seconds);f.clocks(f.wall+round(seconds*1000))
        with patch('time.sleep',side_effect=sleep):
            result=loop.run(max_steps=12)
        self.assertIn(result['status'],('HOLD_JOB_DEADLINE_HANDOFF_REQUIRED','HOLD_ACTIVE_HANDOFF_REQUIRED'))
        self.assertEqual(result['market_requests'],0)
        self.assertTrue(sleeps)
        self.assertTrue(all(0<x<=2 for x in sleeps))
        self.assertEqual(backend.read(),old)
        self.assertFalse(fence.dead)

class ProviderRenewalIdentityTests(unittest.TestCase):
    def test_current_exact_run_attempt_required(self):
        import os
        from unittest.mock import patch
        from ops import alfa_supervision_provider_guard as provider
        from alfa_supervision_lease import Owner,AttemptStatus
        owner=Owner(100,1,'a'*40);g=provider.ReadOnlyProvider('fixture-not-a-real-token')
        env={'GITHUB_REPOSITORY':provider.REPO,'GITHUB_RUN_ID':'100','GITHUB_RUN_ATTEMPT':'1',
             'GITHUB_SHA':'a'*40,'GITHUB_EVENT_NAME':'workflow_dispatch',
             'GITHUB_WORKFLOW_REF':provider.REPO+'/'+control.LEGACY_WORKFLOW_PATH+'@refs/heads/main'}
        row={'id':100,'run_attempt':1,'head_sha':'a'*40,'workflow_id':control.LEGACY_WORKFLOW_ID,
             'event':'workflow_dispatch','head_branch':'main','repository':{'full_name':provider.REPO},
             'actor':{'login':'yule4kamamchur-ai'},'status':'in_progress','conclusion':None}
        with patch.dict(os.environ,env),patch.object(g,'_get',return_value=row) as reads:
            self.assertEqual(g.current_attempt(owner),AttemptStatus(owner,'in_progress',None))
            reads.assert_called_once_with('/actions/runs/100/attempts/1')
            row['head_sha']='b'*40
            with self.assertRaisesRegex(Hold,'PROVIDER_CURRENT_ATTEMPT_UNVERIFIED'):g.current_attempt(owner)
        with patch.dict(os.environ,{**env,'GITHUB_RUN_ATTEMPT':'2'}):
            with self.assertRaisesRegex(Hold,'PROVIDER_CURRENT_PROCESS_IDENTITY'):g.current_attempt(owner)


class ActualHardDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.NativeFencedGitCommitTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.backend,_=commit.GitSupervisionBackend.cutover_fixture(self.f.git,self.f.control,self.f.archive)

    def test_acquire_caps_durable_lease_and_prefetch_after_deadline_holds(self):
        from alfa_supervision_lease import Fence,Owner,AttemptStatus
        f=self.f;b=self.backend
        fence=Fence.acquire(b,Owner(100,1,'b'*40),clock_ms=lambda:f.wall,monotonic_ms=lambda:f.mono,
            ttl_ms=300000,hard_deadline_ms=f.mono+5000,attempt_status=lambda o:AttemptStatus(o,'completed','success'),
            verify_dispatch_authority=lambda o:True,nonce_factory=lambda:'f'*32)
        old=fence.heads
        self.assertEqual(old.lease.expires_ms,f.wall+5000)
        f.clocks(f.wall+5001)
        with self.assertRaisesRegex(Hold,'FENCE_EXPIRED'):
            fence.before_fetch(reserve_ms=100)
        self.assertTrue(fence.dead);self.assertEqual(b.read(),old)

    def test_hard_deadline_crossed_after_local_prepare_before_atomic_push(self):
        f=self.f;b=self.backend;fence=f.acquire(b,100,ttl=10000)
        old=fence.heads;f.clocks(f.now+1000);fence.bind_hard_deadline(f.mono+500)
        original=f.git.commit
        def late(parent,updates,message,*,lease=False):
            result=original(parent,updates,message,lease=lease)
            if lease:f.clocks(f.wall+501)
            return result
        f.git.commit=late
        try:
            rows,receipts=f.source(f.wall,99.98,99.99)
            import mexc_multi_scanner as sc
            with self.assertRaisesRegex(Hold,'FENCE_HARD_OR_LEASE_DEADLINE'):
                commit.commit_microstate(sc,b,fence,rows=rows,receipts=receipts,now=f.wall,
                    archive_dir=f.archive,reserve_ms=100)
        finally:f.git.commit=original
        self.assertTrue(fence.dead);self.assertEqual(b.read(),old)

    def test_release_hard_deadline_crossed_before_atomic_push(self):
        f=self.f;b=self.backend;fence=f.acquire(b,100,ttl=10000)
        old=fence.heads;fence.bind_hard_deadline(f.mono+500)
        cadence=ScanCadence(f.mono+120000)
        original=f.git.commit
        def late(parent,updates,message,*,lease=False):
            result=original(parent,updates,message,lease=lease)
            if lease:f.clocks(f.wall+501)
            return result
        f.git.commit=late
        try:
            with self.assertRaisesRegex(Hold,'FENCE_HARD_OR_LEASE_DEADLINE'):
                fence.release(reserve_ms=100,cadence=cadence)
        finally:f.git.commit=original
        self.assertTrue(fence.dead);self.assertEqual(b.read(),old)

    def test_release_full_due_crossed_during_local_prepare_keeps_owner(self):
        f=self.f;b=self.backend;fence=f.acquire(b,100,ttl=10000);old=fence.heads
        cadence=ScanCadence(f.mono+200)
        original=f.git.commit
        def late(parent,updates,message,*,lease=False):
            result=original(parent,updates,message,lease=lease)
            if lease:f.clocks(f.wall+101)
            return result
        f.git.commit=late
        try:
            with self.assertRaisesRegex(Hold,'FULL_SCAN_DUE_CONTINUE'):
                fence.release(reserve_ms=100,cadence=cadence)
        finally:f.git.commit=original
        self.assertFalse(fence.dead);self.assertEqual(b.read(),old)

    def test_hard_deadline_crossed_after_atomic_renew_ack_no_new_authority(self):
        from alfa_supervision_lease import AttemptStatus
        f=self.f;b=self.backend;fence=f.acquire(b,100,ttl=1000)
        old=fence.heads;fence.bind_hard_deadline(f.mono+5000);f.clocks(f.wall+200)
        original=f.git.atomic_push
        def late(runtime,lease):
            original(runtime,lease);f.clocks(f.wall+4801)
        f.git.atomic_push=late
        try:
            with self.assertRaisesRegex(Hold,'FENCE_HARD_OR_LEASE_DEADLINE'):
                fence.renew(ttl_ms=4800,reserve_ms=100,attempt_status=lambda o:AttemptStatus(o,'in_progress',None))
        finally:f.git.atomic_push=original
        self.assertTrue(fence.dead)
        actual=b.read()
        self.assertEqual(actual.runtime_sha,old.runtime_sha)
        self.assertEqual(actual.lease.owner,old.lease.owner)
        self.assertEqual(actual.lease.generation,old.lease.generation+1)
        self.assertLess(actual.lease.expires_ms,f.wall)
        print('OWNER_HARD_DEADLINE_FIXTURE',{'late_ack_fenced':True,'renewal_capped_by_hard_stop':True,
            'runtime_unchanged':True,'provider_writes':0})

if __name__=='__main__':unittest.main()




