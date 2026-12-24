"""Operational entrypoint fail-closed; tests never access a remote ledger."""
import hashlib,os,stat,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from research import helium_runner as run,helium_prospective as engine
from research.helium_checkpoint import FileCheckpointStore,CheckpointError
from research.test_helium_guard_fixture import write_fixture
class Guard(unittest.TestCase):
    def setUp(self):
        self.pin=patch.dict(os.environ,{'ALFA_APPROVED_SOURCE_BUILD':'a'*40});self.pin.start();self.addCleanup(self.pin.stop)
    def test_default_no_checkpoint_or_unapproved_source_before_io(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';cp=FileCheckpointStore(root/'cp.json')
            for kwargs,why in [({},'HOLD_UNAPPROVED_HELIUM_MODE'),({'approved_proxy':True,'checkpoint':None},'HOLD_EXTERNAL_CHECKPOINT_REQUIRED'),({'approved_proxy':True,'checkpoint':cp,'target_ref':'other'},'HOLD_UNAPPROVED_SOURCE')]:
                with patch.object(run,'_run_git') as git,patch.object(run,'ledger_lock') as lock,self.assertRaisesRegex(CheckpointError,why):
                    run.run_cycle('repo',state,**kwargs)
                git.assert_not_called();lock.assert_not_called();self.assertFalse(state.exists())
    def test_bad_source_head_before_lock(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';cp=FileCheckpointStore(root/'cp.json')
            with patch.object(run,'_run_git',side_effect=['https://github.com/yule4kamamchur-ai/ALFA.git','a'*40]),patch.object(run,'read_memory_at_commit',return_value={'last_run_ts':1000}),patch.object(run,'_source_proof',return_value=False),patch.object(run,'ledger_lock') as lock:
                with self.assertRaisesRegex(CheckpointError,'HOLD_HEAD_SOURCE_PROOF'):run.run_cycle('repo',state,fetch=False,approved_proxy=True,checkpoint=cp)
                lock.assert_not_called();self.assertFalse(state.exists());self.assertFalse(cp.path.exists())
    def test_existing_dry_run_never_locks_chmods_fetches(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';cp=FileCheckpointStore(root/'cp.json');write_fixture(engine.initialize('a'*40,1000),state,checkpoint=cp)
            lock_path=state/engine.LOCK_FILE
            if lock_path.exists():lock_path.unlink()
            os.chmod(state,0o755);old=cp.path.read_bytes();before={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in state.iterdir() if f.is_file()}
            with patch.object(run,'_run_git',return_value='a'*40) as git,patch.object(run,'list_new_commits',return_value=[]),patch.object(run,'ledger_lock') as lock:
                out=run.run_cycle('repo',state,checkpoint=cp,dry_run=True,fetch=True)
                self.assertEqual(out['status'],'DRY_RUN_UP_TO_DATE');lock.assert_not_called();git.assert_called_once_with('repo',['rev-parse',run.DEFAULT_REMOTE_REF])
            self.assertEqual(stat.S_IMODE(state.stat().st_mode),0o755);self.assertFalse(lock_path.exists());self.assertEqual(old,cp.path.read_bytes())
            self.assertEqual(before,{f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in state.iterdir() if f.is_file()})
    def test_legacy_and_pin_hold_without_writes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';cp=FileCheckpointStore(root/'cp.json');write_fixture(engine.initialize('a'*40,1000),state,checkpoint=cp);old=cp.path.read_bytes()
            with patch.object(run,'_run_git') as git,patch.object(run,'ledger_lock') as lock,self.assertRaisesRegex(CheckpointError,'HOLD_UNAPPROVED_HELIUM_STATE'):
                run.run_cycle('repo',state,checkpoint=cp,approved_proxy=True)
            git.assert_not_called();lock.assert_not_called();self.assertEqual(cp.path.read_bytes(),old)
    def test_legacy_cli_and_api_cannot_write(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'state';cp=FileCheckpointStore(Path(d)/'cp.json')
            for cmd in ('init','advance'):self.assertEqual(engine.main([cmd,'--state-dir',str(target)]),3)
            with self.assertRaisesRegex(CheckpointError,'HOLD_USE_GUARDED_HELIUM_RUNNER'):engine.transactional_init(target,'a'*40,1000,checkpoint=cp)
            with self.assertRaisesRegex(CheckpointError,'HOLD_USE_GUARDED_HELIUM_RUNNER'):engine.write_private_ledgers(engine.initialize('a'*40,1000),target,checkpoint=cp)
            self.assertFalse(target.exists());self.assertFalse(cp.path.exists())

    def test_public_reads_never_recover(self):
        with tempfile.TemporaryDirectory() as d:
            target=Path(d)/'state';cp=FileCheckpointStore(Path(d)/'cp.json')
            write_fixture(engine.initialize('a'*40,1000),target,checkpoint=cp)
            with patch.object(engine,'_recover_if_interrupted') as recover:
                engine.read_verified_state(target)
                with self.assertRaisesRegex(CheckpointError,'HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED'):
                    engine.read_verified_state(target,auto_recover=True)
                with self.assertRaisesRegex(CheckpointError,'HOLD_SEPARATE_VERIFIED_RECOVERY_REQUIRED'):
                    engine.verify_ledger_integrity(target,auto_recover=True)
                recover.assert_not_called()
    def test_ci_private_summary_never_reads(self):
        with patch.dict(os.environ,{'GITHUB_ACTIONS':'true'}),patch.object(run,'run_cycle') as cycle,patch.object(engine,'read_verified_state') as read:
            self.assertEqual(run.main(['--print-private-summary','--dry-run']),3)
            self.assertEqual(engine.main(['status','--state-dir','private','--print-private-summary']),3)
            cycle.assert_not_called();read.assert_not_called()
