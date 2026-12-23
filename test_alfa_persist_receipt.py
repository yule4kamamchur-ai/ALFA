import json
from pathlib import Path
import tempfile
import unittest
from ops import alfa_persist_receipt as r

class ReceiptTests(unittest.TestCase):
    def fixture(self,temp):
        (temp/'alfa-transport').mkdir()
        env={'GITHUB_REPOSITORY':r.REPO,'GITHUB_REPOSITORY_ID':str(r.REPO_ID),'GITHUB_ACTOR_ID':r.OWNER_ID,
             'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
             'GITHUB_ACTIONS':'true','GITHUB_WORKFLOW_REF':r.REPO+'/'+r.WORKFLOW+'@refs/heads/main','ACTUAL_PUBLIC_PERSIST_OUTCOME':'success',
             'GITHUB_ACTOR':'owner','GITHUB_TRIGGERING_ACTOR':'owner','GITHUB_SHA':'a'*40,'GITHUB_WORKFLOW_SHA':'a'*40,
             'GITHUB_RUN_ID':'42','RUNNER_TEMP':str(temp)}
        state=json.dumps({'alfa_runtime':r.IDENT,'health':{'source':'GITHUB_ACTIONS','run_id':'42','run_attempt':'1','status':'OK'},'updated_ts':1234,'private':'not-exported'}).encode()
        mem=json.dumps({'last_run_ts':1234,'trade':'not-exported'}).encode();sb=r.git_blob(state);mb=r.git_blob(mem)
        head='b'*40;parent='c'*40;tree='d'*40
        replies={('remote','get-url','origin'):('https://github.com/'+r.REPO+'.git').encode(),('rev-parse','--verify','HEAD'):head.encode(),
                 ('ls-remote','--refs','origin',r.REF):(head+'\t'+r.REF+'\n').encode(),('show','-s','--format=%P',head):parent.encode(),
                 ('rev-parse',head+'^{tree}'):tree.encode(),('rev-parse',head+':'+r.STATE):sb.encode(),('rev-parse',head+':'+r.MEMORY):mb.encode(),
                 ('cat-file','blob',sb):state,('cat-file','blob',mb):mem}
        def git(repo,*args): self.assertEqual(repo,temp/'alfa-transport');return replies[args]
        return env,replies,git
    def test_correct_exact_schema_and_hash_only_output(self):
        with tempfile.TemporaryDirectory() as d:
            temp=Path(d);env,replies,git=self.fixture(temp);receipt=r.build_receipt(env,git)
            self.assertEqual(set(receipt),{'version','repository_id','run_id','run_attempt','workflow','build_sha','runtime_sha','runtime_parent','runtime_tree','state_blob','memory_blob','updated_ts'})
            self.assertEqual(receipt['runtime_sha'],'b'*40);self.assertEqual(receipt['runtime_parent'],'c'*40)
            self.assertEqual(receipt['runtime_tree'],'d'*40);self.assertEqual(receipt['run_id'],42)
            self.assertNotIn('not-exported',json.dumps(receipt));r.write_receipt(temp,receipt)
            self.assertEqual(json.loads((temp/r.OUTDIR/'receipt.json').read_text()),receipt)
            with self.assertRaises(FileExistsError):r.write_receipt(temp,receipt)
    def test_wrong_lane_build_run_actor_rejected_before_git(self):
        with tempfile.TemporaryDirectory() as d:
            env,_,git=self.fixture(Path(d))
            for key,val in {'GITHUB_REF':'refs/heads/other','ACTUAL_PUBLIC_PERSIST_OUTCOME':'failure','GITHUB_RUN_ATTEMPT':'2','GITHUB_REPOSITORY_ID':'1','GITHUB_WORKFLOW_SHA':'b'*40,'GITHUB_ACTOR_ID':'1','GITHUB_TRIGGERING_ACTOR':'other','GITHUB_REF_PROTECTED':'false'}.items():
                with self.assertRaises(r.Hold):r.build_receipt({**env,key:val},lambda *a: self.fail('unexpected git call'))
    def test_remote_movement_wrong_tree_tampered_blob_and_clock_holds(self):
        with tempfile.TemporaryDirectory() as d:
            env,replies,git=self.fixture(Path(d));head='b'*40;sb=replies[('rev-parse',head+':'+r.STATE)].decode();mb=replies[('rev-parse',head+':'+r.MEMORY)].decode()
            for key,val in [(('ls-remote','--refs','origin',r.REF),b'wrong'),(('show','-s','--format=%P',head),b'c'*40+b' '+b'd'*40),
                            (('rev-parse',head+'^{tree}'),b'bad'),(('cat-file','blob',sb),b'other'),(('cat-file','blob',mb),b'other')]:
                old=replies[key];replies[key]=val
                with self.assertRaises(r.Hold):r.build_receipt(env,git)
                replies[key]=old
            m=json.dumps({'last_run_ts':999}).encode();key=('rev-parse',head+':'+r.MEMORY);replies[key]=r.git_blob(m).encode();replies[('cat-file','blob',r.git_blob(m))]=m
            with self.assertRaisesRegex(r.Hold,'HOLD_NATIVE_TWIN'):r.build_receipt(env,git)
