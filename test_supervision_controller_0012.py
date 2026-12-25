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

if __name__=='__main__':unittest.main()


