"""Fail-closed operational entrypoint; all writes are synthetic temp fixtures."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from research import target10_v3_runner as runner
from research.target10_v3_shadow import ExternalCheckpoint, CheckpointError, initialize, load_model_config, write_state
from research.test_target10_v3 import _git, _commit_mem, write_fixture
from research import target10_v3_shadow as engine
import io


def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file()}


class ActivationGuardTests(unittest.TestCase):
    def setUp(self):
        self.pin=patch.dict(runner.os.environ,{'ALFA_APPROVED_SOURCE_BUILD':'a33504db94ee1ad6b76ec7415103f2f8698814d8'})
        self.pin.start();self.addCleanup(self.pin.stop)

    def assert_held_before_io(self, state, checkpoint, pattern, **kwargs):
        with patch.object(runner, '_run_git') as git, patch.object(runner, 'ledger_lock') as lock:
            with self.assertRaisesRegex(CheckpointError, pattern):
                runner.run_cycle('not-a-repo', state, checkpoint=checkpoint, **kwargs)
            git.assert_not_called(); lock.assert_not_called()
            self.assertFalse(state.exists())

    def test_default_and_explicit_false_no_writes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); state=root/'state'; cp=ExternalCheckpoint(root/'anchor.json')
            for kwargs in ({},{'approved_proxy':False},{'approved_proxy':1}):
                self.assert_held_before_io(state, cp, 'HOLD_UNAPPROVED_PROXY_MODE', **kwargs)
            self.assertFalse(cp.path.exists())

    def test_checkpoint_and_source_required(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); state=root/'state'; cp=ExternalCheckpoint(root/'anchor.json')
            self.assert_held_before_io(state, None, 'HOLD_EXTERNAL_CHECKPOINT_REQUIRED', approved_proxy=True)
            self.assert_held_before_io(state, ExternalCheckpoint(state/'anchor'), 'HOLD_EXTERNAL_CHECKPOINT_REQUIRED', approved_proxy=True)
            self.assert_held_before_io(state, cp, 'HOLD_UNAPPROVED_SOURCE', approved_proxy=True,target_ref='alfa-runtime')
            self.assert_held_before_io(state, cp, 'HOLD_UNAPPROVED_SOURCE', approved_proxy=True,memory_path='anything.json')

    def test_legacy_or_mutated_policy_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); state=root/'state'; cp=ExternalCheckpoint(root/'anchor.json')
            raw=load_model_config(); wrong=copy.deepcopy(raw);wrong['models']['E2_CONFIRMED_PULLBACK']['max_unprotected_slots']=3
            with patch.object(runner, 'load_model_config',return_value=wrong):
                self.assert_held_before_io(state, cp,'HOLD_UNAPPROVED_PROXY_CONFIGURATION',approved_proxy=True)
            with patch.object(runner, 'protected_config',return_value=raw):
                self.assert_held_before_io(state, cp,'HOLD_UNAPPROVED_PROXY_CONFIGURATION',approved_proxy=True)
            write_fixture(initialize('1'*40, 1000),state,checkpoint=cp)
            before=hashes(root)
            with patch.object(runner, '_run_git') as git, patch.object(runner, 'ledger_lock') as lock:
                with self.assertRaisesRegex(CheckpointError, 'HOLD_UNAPPROVED_PROXY_STATE'):
                    runner.run_cycle('not-a-repo',state,checkpoint=cp,approved_proxy=True)
                git.assert_not_called(); lock.assert_not_called()
            self.assertEqual(hashes(root),before)

    def test_no_native_proof_no_genesis(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); state=root/'state'; cp=ExternalCheckpoint(root/'anchor.json')
            with patch.object(runner, '_run_git',side_effect=['1'*40,json.dumps({'last_run_ts':1000})]), patch.object(runner,'_verified_native_terminal',return_value=False), patch.object(runner,'ledger_lock') as lock:
                with self.assertRaisesRegex(CheckpointError,'HOLD_HEAD_SOURCE_PROOF'):
                    runner.run_cycle('not-a-repo',state,checkpoint=cp,approved_proxy=True,fetch=False)
                lock.assert_not_called()
            self.assertFalse(state.exists());self.assertFalse(cp.path.exists())

    def test_pin_genesis_and_reject_wrong_receipt_without_advance(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);repo=root/'repo';repo.mkdir();state=root/'state';cp=ExternalCheckpoint(root/'anchor.json')
            _git(str(repo),'init','-b','alfa-runtime');_git(str(repo),'config','user.name','Test');_git(str(repo),'config','user.email','test@local')
            _commit_mem(str(repo),1000,{},[]);_git(str(repo),'update-ref','refs/remotes/origin/alfa-runtime','HEAD')
            with patch.object(runner,'_verified_native_terminal',return_value=True):
                runner.run_cycle(str(repo),state,checkpoint=cp,approved_proxy=True,fetch=False)
            stored=json.loads((state/'t10v3_state.json').read_text())
            self.assertEqual(stored['approved_config_sha256'],runner.APPROVED_CONFIG_SHA256)
            self.assertEqual(stored['approved_source_build_sha'],runner.os.environ['ALFA_APPROVED_SOURCE_BUILD'])
            _commit_mem(str(repo),2000,{},[]);_git(str(repo),'update-ref','refs/remotes/origin/alfa-runtime','HEAD')
            before=hashes(state);witness=cp.path.read_bytes()
            with patch.object(runner,'_verified_native_terminal',return_value=False):
                with self.assertRaisesRegex(CheckpointError,'HOLD_HEAD_SOURCE_PROOF'):
                    runner.run_cycle(str(repo),state,checkpoint=cp,approved_proxy=True,fetch=False)
            self.assertEqual(hashes(state),before);self.assertEqual(cp.path.read_bytes(),witness)

    def test_cli_requires_explicit_opt_in(self):
        with patch.object(runner, 'run_cycle') as run, patch.object(runner.sys,'stderr'):
            self.assertEqual(runner.main(['--repo','nominal','--state-dir','nominal','--checkpoint-file','nominal']),3)
            run.assert_not_called()

    def test_copied_metadata_cannot_attest_arbitrary_runtime_commit(self):
        sha='2'*40;parent='1'*40;tree='3'*40;ts=1000;run=42
        build='a33504db94ee1ad6b76ec7415103f2f8698814d8'
        snap={'alfa_runtime':{'project':'ALFA','mode':'PAPER','schema':1,'instance':'87ce9395a35a493788c238a09162ebd1'},'health':{'run_id':str(run),'source':'GITHUB_ACTIONS','run_attempt':1},'updated_ts':ts}
        raw_state=json.dumps(snap).encode();raw_mem=json.dumps({'last_run_ts':ts}).encode()
        sb=hashlib.sha1(b'blob '+str(len(raw_state)).encode()+b'\0'+raw_state).hexdigest();mb=hashlib.sha1(b'blob '+str(len(raw_mem)).encode()+b'\0'+raw_mem).hexdigest()
        metadata={'id':run,'repository':{'id':1503999681},'head_repository':{'id':1503999681},'head_branch':'main','event':'workflow_dispatch','path':'.github/workflows/alfa-paper.yml','run_attempt':1,'status':'completed','conclusion':'success','head_sha':build}
        receipt={'version':'ALFA_PERSIST_RECEIPT_V1','repository_id':1503999681,'run_id':run,'run_attempt':1,'workflow':'.github/workflows/alfa-paper.yml','build_sha':build,'runtime_sha':sha,'runtime_parent':parent,'runtime_tree':tree,'state_blob':sb,'memory_blob':mb,'updated_ts':ts}
        def git(repo,args):
            if args==['remote','get-url','origin']:return 'https://github.com/yule4kamamchur-ai/ALFA'
            if args[0]=='show' and args[1]=='-s':return parent
            if args[0]=='show':return json.dumps(snap)
            if args[-1].endswith('^{tree}'):return tree
            return sb if 'multi_scanner_state.json' in args[-1] else mb
        with patch.object(runner,'_run_git',side_effect=git),patch.object(runner,'_is_ancestor',return_value=True),patch.object(runner,'_git_raw',side_effect=lambda repo,a: raw_state if a[-1]==sb else raw_mem):
            def verify(r):return runner._verified_native_terminal('repo',runner.DEFAULT_REF,sha,{'last_run_ts':ts},lambda _:metadata,lambda *_:r)
            self.assertFalse(verify(None))
            for key,val in {'runtime_sha':'6'*40,'runtime_tree':'7'*40,'memory_blob':'8'*40,'run_id':43,'runtime_parent':'9'*40}.items():
                wrong={**receipt,key:val}
                self.assertFalse(verify(wrong),key)
            self.assertTrue(verify(receipt))  # synthetic artifact verifier only, not a live receipt
            self.assertFalse(runner._verified_native_terminal('repo',runner.DEFAULT_REF,sha,{'last_run_ts':ts,'TAMPERED':True},lambda _:metadata,lambda *_:receipt))
            with patch.object(runner,'_git_raw',side_effect=lambda repo,a: b'ALTERNATE' if a[-1]==mb else raw_state):
                self.assertFalse(verify(receipt))

    def test_no_source_read_credential_no_artifact_claim(self):
        from unittest.mock import patch
        with patch.dict(runner.os.environ,{},clear=True):
            self.assertIsNone(runner._artifact_receipt(42,'a'*40))

    def test_no_source_pin_rejected_before_io(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);cp=ExternalCheckpoint(root/'anchor.json')
            with patch.dict(runner.os.environ,{'ALFA_APPROVED_SOURCE_BUILD':''}):
                self.assert_held_before_io(root/'state',cp,'HOLD_APPROVED_SOURCE_BUILD_PIN_REQUIRED',approved_proxy=True)

    def test_git_replace_and_repo_env_disabled(self):
        with patch.dict(runner.os.environ,{'GIT_REPLACE_REF_BASE':'refs/replace-other','GIT_OBJECT_DIRECTORY':'elsewhere','GIT_DIR':'evil','GIT_CONFIG_COUNT':'2'}):
            e=runner._git_env();self.assertEqual(e['GIT_NO_REPLACE_OBJECTS'],'1')
            self.assertNotIn('GIT_REPLACE_REF_BASE',e);self.assertNotIn('GIT_OBJECT_DIRECTORY',e);self.assertNotIn('GIT_DIR',e);self.assertNotIn('GIT_CONFIG_COUNT',e)

    def test_legacy_public_writers_and_recovery_refuse_before_io(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'state';cp=ExternalCheckpoint(Path(d)/'anchor')
            with patch.object(engine,'_write_unlocked') as write,patch.object(engine,'ledger_lock') as lock,patch.object(engine,'_recover_if_interrupted') as recover:
                with self.assertRaisesRegex(CheckpointError,'HOLD_USE_GUARDED_TARGET10_RUNNER'):engine.write_state(initialize('1'*40,1000),target,checkpoint=cp)
                with self.assertRaisesRegex(CheckpointError,'HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED'):engine.reconcile_checkpoint(target,cp)
                with self.assertRaisesRegex(CheckpointError,'HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED'):engine.read_verified_state(target,auto_recover=True,checkpoint=cp)
                write.assert_not_called();lock.assert_not_called();recover.assert_not_called()
            self.assertFalse(target.exists());self.assertFalse(cp.path.exists())
    def test_default_read_only_no_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'state';cp=ExternalCheckpoint(Path(d)/'anchor')
            write_fixture(initialize('1'*40,1000),target,checkpoint=cp);before=hashes(Path(d))
            with patch.object(engine,'_recover_if_interrupted') as recover,patch.object(engine,'_write_unlocked') as write:
                engine.read_verified_state(target,checkpoint=cp)
                recover.assert_not_called();write.assert_not_called()
            self.assertEqual(hashes(Path(d)),before)
    def test_public_actions_summary_and_private_error_blocked(self):
        with patch.dict(runner.os.environ,{'GITHUB_ACTIONS':'true'}),patch.object(runner,'run_cycle') as cycle,patch.object(runner.sys,'stderr',new_callable=io.StringIO):
            self.assertEqual(runner.main(['--dry-run','--print-private-summary']),3)
            cycle.assert_not_called()
        with patch.object(runner,'run_cycle',side_effect=ValueError('PRIVATE_TEST_VALUE')),patch.object(runner.sys,'stderr',new_callable=io.StringIO) as err:
            self.assertEqual(runner.main(['--repo','test','--state-dir','test','--dry-run']),3)
            self.assertNotIn('PRIVATE_TEST_VALUE',err.getvalue())
    def test_dry_run_never_fetches(self):
        with tempfile.TemporaryDirectory() as d,patch.object(runner,'_run_git',return_value='a'*40) as git:
            out=runner.run_cycle('fake',Path(d)/'state',dry_run=True,fetch=True)
            self.assertEqual(out['status'],'DRY_RUN_WOULD_INIT')
            git.assert_called_once_with('fake',['rev-parse',runner.DEFAULT_REF])
