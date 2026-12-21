"""Offline native source tap tests; only generated MEXC data and PAPER fixtures."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from dataclasses import replace
import fcntl
from hashlib import sha1, sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import alfa_decision_audit as audit
import alfa_runtime as stock
import ops.alfa_shadow_pilot_source as tap
from test_alfa_runtime import fixture

RUN = 24031
HEAD = 'a'*40
PUBLIC_CONTEXT = {
    'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY_ID':'1503999681',
    'GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'workflow_dispatch',
    'GITHUB_WORKFLOW_REF':'yule4kamamchur-ai/ALFA/.github/workflows/alfa-paper.yml@refs/heads/main',
    'GITHUB_SHA':HEAD,'GITHUB_RUN_ID':str(RUN),'GITHUB_RUN_ATTEMPT':'1',
}
NAMES=(stock.STATE,stock.MEMORY,stock.EVENTS)


def current(root):
    return (root/'current').resolve(strict=True)


def canonical_stock(root):
    return {name:(current(root)/name).read_bytes() for name in NAMES}


class NativeSourcePilotTests(unittest.TestCase):
    def setUp(self):
        e=patch.dict(os.environ,PUBLIC_CONTEXT,clear=True)
        e.start()
        self.addCleanup(e.stop)
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.top=Path(self.temp.name)
        self.root=self.top/'actual'/'.alfa-state'
        self.root.parent.mkdir(mode=0o700)
        first=stock.run_one(self.root,bootstrap=True,fetcher=fixture)
        self.scope=tap.RunScope(HEAD,first['alfa_runtime']['instance'],RUN,1,tap._millis()+60_000)

    def test_exact_native_observation_only_after_same_stock_generation(self):
        cell=tap.PrivateSourceCell(self.scope)
        out=StringIO();err=StringIO()
        with patch.object(tap,'run_one',wraps=stock.run_one) as call, redirect_stdout(out), redirect_stderr(err):
            state=tap.observe_normal_once(self.root,source_cell=cell,fetcher=fixture)
        call.assert_called_once()
        packet=cell.take()
        self.assertIsInstance(packet,tap.PendingNativeCapture)
        self.assertIsNone(cell.take())
        self.assertEqual(packet.scope,self.scope)
        self.assertEqual(packet.generation_ms,state['updated_ts'])
        recorded=json.loads(packet.trace_bytes)
        self.assertEqual(len(recorded['market']),7)
        self.assertEqual(recorded['asof_ts'],packet.generation_ms)
        self.assertEqual(packet.trace_sha256,sha256(packet.trace_bytes).hexdigest())
        for name,dig in zip(NAMES,(packet.state_sha256,packet.memory_sha256,packet.events_sha256)):
            self.assertEqual(sha256(canonical_stock(self.root)[name]).hexdigest(),dig)
        self.assertEqual(state['main_summary']['decision_audit']['private_persistence'],'NOT_CONFIGURED')
        self.assertNotIn('market',state['main_summary']['decision_audit'])
        self.assertNotIn('raw_candidates',repr(packet))
        self.assertNotIn('raw_candidates',out.getvalue()+err.getvalue())
        self.assertEqual({n.name for n in current(self.root).glob('*.json')},set(NAMES))
        for name,sealed in zip(NAMES,packet.locked.blobs):
            b=canonical_stock(self.root)[name]
            self.assertEqual(sealed.git_oid,sha1(f'blob {len(b)}\0'.encode()+b,usedforsecurity=False).hexdigest())

    def test_same_recorded_native_cycle_is_byte_identical_without_and_with_tap(self):
        plain=self.top/'plain'/'.alfa-state'
        with_tap=self.top/'with-tap'/'.alfa-state'
        plain.parent.mkdir()
        with_tap.parent.mkdir()
        shutil.copytree(self.root,plain,symlinks=True)
        shutil.copytree(self.root,with_tap,symlinks=True)
        with audit.capture_private() as trace:
            original=stock.run_one(self.root,fetcher=fixture)
        self.assertEqual(len(trace),1)
        inputs=canonical_stock(self.root)

        def generated_native_replay(path_state,path_memory,**unused):
            path_state.write_bytes(inputs[stock.STATE])
            path_memory.write_bytes(inputs[stock.MEMORY])
            cell=audit._PRIVATE.get()
            if cell is not None:
                cell.append(deepcopy(trace[0]))

        observed=tap.PrivateSourceCell(self.scope)
        stdout=StringIO();stderr=StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            a=tap.observe_normal_once(plain,run=generated_native_replay,fetcher=fixture)
            b=tap.observe_normal_once(with_tap,source_cell=observed,run=generated_native_replay,fetcher=fixture)
        self.assertEqual(a,b)
        self.assertEqual(a,original)
        self.assertEqual(canonical_stock(plain),canonical_stock(with_tap))
        self.assertIsNotNone(observed.take())
        self.assertEqual(stdout.getvalue()+stderr.getvalue(),'')

    def test_default_no_environment_switch_and_wrong_scope_still_call_stock_once(self):
        sentinel={'paper':'ordinary result, not a capture'}
        for cell in (None,tap.PrivateSourceCell(replace(self.scope,head_sha='c'*40)),
                     tap.PrivateSourceCell(replace(self.scope,attempt=2)),
                     tap.PrivateSourceCell(replace(self.scope,expires_ms=tap._millis()-1))):
            with self.subTest(cell=cell):
                with patch.dict(os.environ,{'ALFA_PASSIVE_SHADOW_MODE':'ON'}), \
                     patch.object(tap,'capture_private',side_effect=AssertionError('must be OFF')), \
                     patch.object(tap,'run_one',return_value=sentinel) as ordinary:
                    self.assertIs(tap.observe_normal_once(self.root,source_cell=cell),sentinel)
                ordinary.assert_called_once()
                if cell is not None:
                    self.assertIsNone(cell.take())

    def test_stock_failure_and_repeated_capability_cannot_launch_twice(self):
        cell=tap.PrivateSourceCell(self.scope)
        failure=RuntimeError('synthetic stock error')
        with patch.object(tap,'run_one',side_effect=failure) as ordinary:
            with self.assertRaises(RuntimeError) as got:
                tap.observe_normal_once(self.root,source_cell=cell)
            self.assertIs(got.exception,failure)
            self.assertIsNone(cell.take())
            with self.assertRaisesRegex(RuntimeError,'single-use'):
                tap.observe_normal_once(self.root,source_cell=cell)
            ordinary.assert_called_once()

    def test_mismatched_generation_incomplete_projection_and_file_hygiene_denied(self):
        seal=tap._LockedSealCell()
        with audit.capture_private() as trace:
            state=stock.run_one(self.root,fetcher=fixture,private_generation_seal=seal)
        self.assertIsNotNone(tap._build(self.scope,state,trace,seal.value))
        variants=[
            (), (trace[0],trace[0]),
            ({**trace[0],'asof_ts':trace[0]['asof_ts']-1},),
            ({**trace[0],'market':{}},),
        ]
        for rows in variants:
            other=audit._PrivateTrace()
            other.extend(rows)
            with self.subTest(size=len(other)):
                with self.assertRaisesRegex(ValueError,'unbound'):
                    tap._build(self.scope,state,other,seal.value)
        dest=current(self.root)
        mem=json.loads((dest/stock.MEMORY).read_bytes())
        ev=dest/stock.EVENTS
        outside=self.top/'outside-synthetic-events.json'
        outside.write_bytes(ev.read_bytes())
        ev.unlink()
        ev.symlink_to(outside)
        with self.assertRaises(OSError):
            tap._seal(self.root,dest,state,mem)

    def test_exact_lock_and_after_unlock_same_timestamp_cannot_change_publication_binding(self):
        cell=tap.PrivateSourceCell(self.scope)
        original=tap._LockedSealCell.record
        witnessed=[]
        def while_stock_locked(the_cell, root, dest, state, mem):
            with (root/'.lock').open('a') as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
            original(the_cell,root,dest,state,mem)
            witnessed.append(the_cell.value)
        def after_original(*args,**kwargs):
            state=stock.run_one(*args,**kwargs)
            # Synthetic local byte difference after native stock released its lock.
            # Keep the exact same timestamp and actual financial contents.
            mem=current(self.root)/stock.MEMORY
            old=mem.read_bytes()
            mem.write_bytes(old+b' ')
            return state
        with patch.object(tap._LockedSealCell,'record',while_stock_locked),              patch.object(tap,'run_one',side_effect=after_original) as ordinary:
            state=tap.observe_normal_once(self.root,source_cell=cell,fetcher=fixture)
        ordinary.assert_called_once()
        self.assertEqual(len(witnessed),1)
        p=cell.take()
        self.assertEqual(p.locked,witnessed[0])
        altered=(current(self.root)/stock.MEMORY).read_bytes()
        self.assertEqual(state['updated_ts'],json.loads(altered)['last_run_ts'])
        self.assertNotEqual(p.memory_sha256,sha256(altered).hexdigest())
        good=tap.VerifiedPublicPersist(self.scope,p.generation_ms,'refs/heads/alfa-runtime',
                                         'b'*40,'c'*40,'d'*40,True,True,p.locked.blobs)
        self.assertEqual(tap.bind_verified_public_persist(p,good),'c'*40)
        altered_binding=replace(p.locked.blobs[1],size=len(altered),sha256=sha256(altered).hexdigest(),
                                git_oid=sha1(f'blob {len(altered)}\0'.encode()+altered,
                                             usedforsecurity=False).hexdigest())
        for observed in (
            replace(good,blobs=(p.locked.blobs[0],altered_binding,p.locked.blobs[2])),
            replace(good,ordinary_term_success=False),replace(good,exact_fast_forward=False),
            replace(good,scope=replace(self.scope,run_id=RUN+1)),
            replace(good,commit=good.parent), replace(good,ref='refs/heads/main'),
        ):
            self.assertIsNone(tap.bind_verified_public_persist(p,observed))

    def test_private_observer_error_does_not_change_public_summary(self):
        def one():
            obj=audit.CycleAudit(1000)
            obj.symbol('SYNTHETIC_USDT',{}, [[],[],[],[],[]], {})
            raw=obj.candidate('SYNTHETIC_USDT','fixture',{})
            obj.raw_result(raw,'UNKNOWN')
            return obj.finish({},[],[],[],[],[])
        baseline=one()
        with audit.capture_private() as trace, patch.object(audit,'_fields',side_effect=ValueError('fixture')):
            evaluated=one()
        self.assertGreater(trace.observer_failures,0)
        self.assertEqual(evaluated,baseline)
        self.assertEqual(evaluated['observer_errors'],0)
        self.assertEqual(evaluated['status'],'OBSERVED')

    def test_private_observer_and_local_seal_faults_leave_real_fixture_committed(self):
        cell=tap.PrivateSourceCell(self.scope)
        with patch.object(audit,'_fields',side_effect=ValueError('fixture')):
            state=tap.observe_normal_once(self.root,source_cell=cell,fetcher=fixture)
        self.assertIsNone(cell.take())
        status=state['main_summary']['decision_audit']
        self.assertEqual(status['status'],'OBSERVED')
        self.assertEqual(status['observer_errors'],0)
        self.assertEqual(state,json.loads((current(self.root)/stock.STATE).read_text()))
        other=tap.PrivateSourceCell(self.scope)
        with patch.object(tap._LockedSealCell,'record',side_effect=OSError('fixture')):
            state=tap.observe_normal_once(self.root,source_cell=other,fetcher=fixture)
        self.assertIsNone(other.take())
        self.assertEqual(state,json.loads((current(self.root)/stock.STATE).read_text()))

    def test_oversize_capture_holds_without_mutating_ordinary_result(self):
        cell=tap.PrivateSourceCell(self.scope)
        with patch.object(tap,'_MAX_PAYLOAD',64):
            state=tap.observe_normal_once(self.root,source_cell=cell,fetcher=fixture)
        self.assertIsNone(cell.take())
        self.assertEqual(state['main_summary']['decision_audit']['private_persistence'],'NOT_CONFIGURED')
        self.assertEqual(state,json.loads((current(self.root)/stock.STATE).read_text()))

    def test_provider_attachment_stays_unavailable_in_stock_public_job(self):
        from alfa_private_audit import run_private_cycle
        dst=self.top/'owner-private-fixture'
        dst.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError,'disabled in GitHub'):
            run_private_cycle(self.root,dst,fetcher=lambda *_: self.fail('must not scan'))
        self.assertEqual(list(dst.iterdir()),[])
