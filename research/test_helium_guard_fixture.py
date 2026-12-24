"""Synthetic-only test helpers. No production source proof is implied."""
from pathlib import Path
import os,subprocess
from unittest.mock import patch
from research import helium_runner as runner
from research.helium_checkpoint import FileCheckpointStore
from research.helium_prospective import ledger_lock,_write_unlocked,_recover_if_interrupted,read_verified_state

def run_cycle(repo,state_dir,**kw):
    subprocess.run(['git','-C',str(repo),'remote','get-url','origin'],capture_output=True)
    # Local fixture uses pinned remote metadata only for verification of guards;
    # never fetches network. The explicit source-proof stub is test-only.
    subprocess.run(['git','-C',str(repo),'remote','add','origin','https://github.com/yule4kamamchur-ai/ALFA.git'],capture_output=True)
    subprocess.run(['git','-C',str(repo),'update-ref','refs/remotes/origin/alfa-runtime','HEAD'],check=True,capture_output=True)
    kw.update(target_ref=runner.DEFAULT_REMOTE_REF,approved_proxy=True,fetch=False)
    if kw.get('checkpoint') is None:kw['checkpoint']=FileCheckpointStore(Path(repo)/'synthetic-checkpoint.json',forbid_inside=state_dir)
    with patch.dict(os.environ,{'ALFA_APPROVED_SOURCE_BUILD':'a'*40}),patch.object(runner,'_source_proof',return_value=True):
        return runner.run_cycle(repo,state_dir,**kw)

def write_fixture(state,target,*,simulate_crash_after=None,checkpoint=None):
    with ledger_lock(target):return _write_unlocked(state,Path(target),simulate_crash_after=simulate_crash_after,checkpoint=checkpoint)

def recover_fixture(target,*,checkpoint=None):
    with ledger_lock(target):_recover_if_interrupted(Path(target),checkpoint=checkpoint)
    return read_verified_state(target,checkpoint=checkpoint)
