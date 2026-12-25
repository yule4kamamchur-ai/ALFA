"""Actual disposable Git microstate/lease/outbox tests; no network or PAPER."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from copy import deepcopy
import unittest

import test_supervised_state_0012 as native_fixture
from ops import alfa_supervised_state as micro, alfa_supervised_commit as commit, alfa_state_branch as old
from alfa_supervision_lease import Fence,Owner,AttemptStatus,ScanCadence,Hold
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import alfa_active_lifecycle_watch as watch
from mexc_dashboard_events_v1717 import event_index


class NativeFencedGitCommitTests(unittest.TestCase):
    def setUp(self):
        self.fixture=native_fixture.SupervisedNativeFixture(methodName='runTest')
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.now=self.fixture.now;self.wall=self.now;self.mono=100000
        tmp=TemporaryDirectory(prefix='alfa-disposable-git-');self.addCleanup(tmp.cleanup)
        base=Path(tmp.name);self.remote=base/'remote.git';self.repo=base/'transport'
        subprocess.run(['git','init','--bare','--quiet',str(self.remote)],check=True)
        subprocess.run(['git','init','--quiet',str(self.repo)],check=True)
        subprocess.run(['git','-C',str(self.repo),'remote','add','origin',str(self.remote)],check=True)
        self.git=commit.GitObjects.fixture_only(self.repo,self.remote,base)
        from mexc_paper_session_reset import RESET_INSTANCE
        identity={'project':'ALFA','mode':'PAPER','schema':1,'instance':RESET_INSTANCE}
        state=deepcopy(self.fixture.state);state['alfa_runtime']=identity
        memory=deepcopy(self.fixture.memory);events=event_index(state)
        (self.repo/'state').mkdir()
        for relative,value in [('identity.json',identity),*(('state/'+k,v) for k,v in zip(old.NAMES,(state,memory,events)))]:
            (self.repo/relative).write_bytes(commit._json_bytes(value))
        self.git.git('add','--all');self.git.git('commit','--quiet','-m','old ordinary fixture')
        self.prior=self.git.git('rev-parse','HEAD').decode().strip()
        self.git.git('push','origin',self.prior+':'+commit.RUNTIME_REF)
        self.control={'version':commit.VERSION,'scope':'DISPOSABLE_LOCAL_FIXTURE','legacy_runtime_sha':self.prior,
                      'epoch':'e'*64,'approved_build':'b'*40}
        self.archive=self.fixture.archive

    def clocks(self,now):
        self.mono+=now-self.wall;self.wall=now

    def acquire(self,backend,run,ttl=10000,attempt=1):
        return Fence.acquire(backend,Owner(run,attempt,'b'*40),clock_ms=lambda:self.wall,
            monotonic_ms=lambda:self.mono,ttl_ms=ttl,
            attempt_status=lambda owner:AttemptStatus(owner,'completed','success'),
            verify_dispatch_authority=lambda owner:True,nonce_factory=lambda:'f'*32)

    def source(self,now,bid,ask,quote_ts=None):
        row={"symbol":"LINK_USDT","cluster":"CRYPTO","bid":bid,"ask":ask,"price":bid,"tick":.01,
             "quote_ts":now-1 if quote_ts is None else quote_ts,"quote_valid":True,"trend_tick_valid":True,"analysis_fresh":True,
             "candles_1m":[],"funding_events":[],"funding_history_incomplete":False}
        receipt={"symbol":"LINK_USDT","bbo_event_clock_status":"OBSERVED","bbo_event_timestamp_ms":row["quote_ts"],
                 "quote_sha256":watch._hash(["LINK_USDT",float(bid),float(ask),float(bid)]),
                 "receive":[now,1],"parsed":[now,2],"applied":[now,3]}
        return {"LINK_USDT":row},{"LINK_USDT":receipt}

    def micro(self,backend,fence,now,bid,ask,quote_ts=None):
        self.clocks(now);rows,receipts=self.source(now,bid,ask,quote_ts)
        return commit.commit_microstate(sc,backend,fence,rows=rows,receipts=receipts,now=now,
            archive_dir=self.archive,reserve_ms=100)

    def test_atomic_barrier_native_fill_closure_crash_restore_and_full_successor(self):
        old.verify_tree(self.repo,self.prior)
        with self.assertRaisesRegex(Hold,'DISPOSABLE_FACTORY_REQUIRED'):commit.GitObjects(self.repo,self.remote)
        backend,initial=commit.GitSupervisionBackend.cutover_fixture(self.git,self.control,self.archive)
        # Old restored child can no longer fast-forward; old restore rejects
        # the new marker before native scanner. Both protections are native Git.
        with self.assertRaises(ValueError):old.verify_tree(self.repo,initial.runtime_sha)
        stale=self.git.commit(self.prior,{'state/'+old.NAMES[0]:self.git.read(self.prior,'state/'+old.NAMES[0])},'old stale runner')
        self.assertNotEqual(self.git.git('push','origin',stale+':'+commit.RUNTIME_REF,ok=False).returncode,0)
        self.assertEqual(backend.read(),initial)
        self.assertEqual(self.git.paths(initial.runtime_sha).keys(),self.git.paths(self.prior).keys()|{commit.CONTROL})
        self.assertTrue(all(self.git.paths(initial.runtime_sha)[k]==v for k,v in self.git.paths(self.prior).items()))
        with self.assertRaisesRegex(Hold,'DISPATCH_AUTHORITY_UNVERIFIED'):self.acquire(backend,100,attempt=2)
        f=self.acquire(backend,100)
        with self.assertRaisesRegex(Hold,'OWNER_ACTIVE_SKIP'):self.acquire(backend,101)
        fill=self.micro(backend,f,self.now+1000,99.98,99.99)
        self.assertEqual(fill['status'],'COMMITTED_NATIVE_MICROSTATE_FIXTURE')
        self.assertEqual(fill['closure_events_added'],0)
        s,m,e,mark,paths=backend.restore_owned(f,self.archive)
        self.assertEqual(micro._book(m)[self.fixture.slot+'_active']['phase'],'OPEN')
        self.assertEqual(s['updated_ts'],self.now)
        self.assertEqual(s['main_summary']['cycles'],2)
        self.assertEqual(s['main_summary']['admissions'],1)
        self.assertEqual(e['active'][0]['opened_ts'],self.now+999)
        fill_heads=backend.read()
        self.assertEqual(self.micro(backend,f,self.now+2000,99.98,99.99,quote_ts=self.now+999)['status'],'HOLD_DUPLICATE_SOURCE')
        self.assertEqual(backend.read(),fill_heads)
        # Actual atomic push succeeds but caller loses acknowledgement.
        # Fence becomes permanently dead; next verified owner reads the exact
        # committed native close and its complete immutable outbox once.
        push=self.git.atomic_push
        def lost(runtime,lease):
            push(runtime,lease)
            raise Hold('SIMULATED_ACK_LOST')
        self.git.atomic_push=lost
        try:
            with self.assertRaisesRegex(Hold,'SIMULATED_ACK_LOST'):
                self.micro(backend,f,self.now+3000,97.98,97.99)
        finally:self.git.atomic_push=push
        self.assertTrue(f.dead)
        self.assertNotEqual(backend.read(),fill_heads)
        with self.assertRaisesRegex(Hold,'FENCE_DEAD'):f.before_fetch(reserve_ms=100)
        committed=backend.read()
        self.clocks(self.now+10001)
        with self.assertRaisesRegex(Hold,'OWNER_RUN_ALREADY_SEEN'):self.acquire(backend,100)
        g=self.acquire(backend,101,ttl=300000)
        self.assertEqual(g.heads.runtime_sha,committed.runtime_sha)
        s,m,e,mark,paths=backend.restore_owned(g,self.archive)
        b=micro._book(m);self.assertIsNone(b[self.fixture.slot+'_active'])
        self.assertEqual(len(b[self.fixture.slot+'_history']),1)
        close=b[self.fixture.slot+'_history'][0]
        self.assertEqual(close['reason'],'STOP')
        outbox=[name for name in paths if name.startswith('closure_events/')]
        self.assertEqual(len(outbox),1)
        event=json.loads(self.git.read(g.heads.runtime_sha,outbox[0]))
        self.assertEqual(event['event_id'],outbox[0].removeprefix('closure_events/').removesuffix('.json'))
        self.assertEqual(event['trade_id'],close['trade_id'])
        self.assertEqual(event['net_usd'],close['net_usd'])
        self.assertEqual(s['main_summary']['cycles'],2)
        self.assertEqual(s['main_summary']['admissions'],1)
        self.assertEqual(s['main_summary']['trades'],1)
        self.assertEqual(len(e['closed']),1)
        before=backend.read()
        self.assertEqual(self.micro(backend,g,self.now+11000,97.98,97.99)['status'],'NO_ACTIVE')
        self.assertEqual(backend.read(),before)
        # Distinct native full successor raw clock, exactly +1 scan. The
        # original full validator consumes the actual prior supervision view.
        nxt=self.now+120000;self.clocks(nxt)
        vs,vm=commit.prior_for_full_scan(backend,g,self.archive,nxt)
        self.assertEqual(vs['updated_ts'],self.now+3000)
        self.assertEqual(vm['last_run_ts'],self.now+3000)
        ns,nm=deepcopy((s,m));ns.pop(micro.KEY);nm.pop(micro.KEY)
        nb=micro._book(nm);nb.pop(micro.KEY);nb.update(last_run_ts=nxt,cycles=3)
        ns.update(updated_ts=nxt,last_attempt_ts=nxt);nm['last_run_ts']=nxt
        for summary in (nb['last_summary'],ns['main_summary']):
            summary.pop('supervision_asof_ts');summary.update(asof_ts=nxt,cycles=3)
        ns['parallel_v164']['accounts'][p.PROFILE]=deepcopy(ns['main_summary'])
        ne=event_index(ns)
        full=commit.commit_fullstate(backend,g,state=ns,memory=nm,events=ne,
            prior_archive_dir=self.archive,archive_dir=self.archive,reserve_ms=100)
        self.assertEqual(full['status'],'COMMITTED_NATIVE_FULL_SUCCESSOR_FIXTURE')
        rs,rm,re,new_marker,new_paths=backend.restore_owned(g,self.archive)
        self.assertEqual((rs,rm,re),(ns,nm,ne))
        self.assertEqual(new_marker['control'],mark['control'])
        self.assertEqual(new_paths[outbox[0]],paths[outbox[0]])
        self.assertEqual(len([k for k in new_paths if k.startswith('closure_events/')]),1)
        # Rollback cannot delete the barrier or restore old runner compatibility.
        with self.assertRaises(ValueError):old.verify_tree(self.repo,g.heads.runtime_sha)
        g.release(reserve_ms=100,cadence=ScanCadence(self.mono+120000))
        self.assertIsNone(backend.read().lease.owner)
        self.assertEqual(backend.read().lease.owner_high_water,101)
        for stale_owner in (100,101):
            with self.assertRaisesRegex(Hold,'OWNER_RUN_ALREADY_SEEN'):self.acquire(backend,stale_owner)
        self.assertEqual(self.acquire(backend,102).heads.lease.owner_high_water,102)
        print('NATIVE_DISPOSABLE_ATOMIC_SUPERVISION',{'old_restore_barrier_reject':True,'old_child_nonforce_reject':True,
            'native_fill_and_stop':1,'closure_outbox_exact_once':1,'ambiguous_ack_recovered':True,
            'native_full_successor_cycles':3,'marker_preserved':True,'stale_owner_high_water':102,'market_requests':0,'production_writes':0})


if __name__=='__main__':unittest.main()
