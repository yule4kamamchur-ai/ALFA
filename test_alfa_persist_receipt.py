import json,hashlib,os,subprocess,re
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

    def test_digest_output_off_or_exact_pin_and_safe_path(self):
        with tempfile.TemporaryDirectory() as d:
            temp=Path(d);env,_,git=self.fixture(temp);receipt=r.build_receipt(env,git)
            digest=r.write_receipt(temp,receipt);raw=(temp/r.OUTDIR/'receipt.json').read_bytes()
            self.assertEqual(digest,hashlib.sha256(raw).hexdigest())
            out=temp/'_runner_file_commands'/'set_output_123-abc';out.parent.mkdir();out.touch()
            env.update(GITHUB_OUTPUT=str(out),ALFA_APPROVED_ATTESTATION_BUILD='a'*40)
            env['ALFA_APPROVED_ATTESTATION_RUN_ID']='42'
            self.assertFalse(r.emit_attestation_output(env,digest));self.assertEqual(out.read_bytes(),b'')
            env['ALFA_ATTEST_RECEIPT_ENABLED']='true'
            for patch in ({'ALFA_APPROVED_ATTESTATION_BUILD':'b'*40},{'GITHUB_OUTPUT':str(temp/'wrong')},{'GITHUB_WORKFLOW_SHA':'b'*40}):
                with self.subTest(patch=patch),self.assertRaises(r.Hold):r.emit_attestation_output({**env,**patch},digest)
            with self.assertRaises(r.Hold):r.emit_attestation_output(env,'not-a-digest\nnew=value')
            self.assertEqual(out.read_bytes(),b'')
            self.assertTrue(r.emit_attestation_output(env,digest))
            self.assertEqual(out.read_text(),'receipt_digest=sha256:'+digest+'\n')
            self.assertEqual((temp/r.OUTDIR/'receipt.json').read_bytes(),raw)
    def test_attestation_job_scope_and_shell_guard(self):
        wf=(Path(__file__).parent/'.github/workflows/alfa-paper.yml').read_text()
        old,new=wf.split('  public_receipt_attestation:\n',1)
        self.assertIn('outputs:\n      receipt_digest: ${{ steps.target10_persist_receipt.outputs.receipt_digest }}',old)
        self.assertIn("needs.paper.outputs.receipt_digest != ''",new)
        self.assertIn('permissions:\n      id-token: write\n      attestations: write\n    steps:',new)
        for banned in ('secrets.','environment:','checkout','upload-artifact','cache:','contents: write','scanner','id-token: read'):
            self.assertNotIn(banned,new)
        self.assertEqual(new.count('uses:'),1);self.assertIn('actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6',new)
        script=re.search(r'        run: \|\n((?:          [^\n]+\n)+)',new).group(1)
        script='\n'.join(line[10:] for line in script.splitlines())
        for v,rc in [('sha256:'+'a'*64,0),('',3),('sha256:'+'a'*63,3),('sha256:'+'Z'*64,3),('sha256:'+'a'*64+'\nfoo',3)]:
            p=subprocess.run(['bash','-c',script],env={**os.environ,'RECEIPT_DIGEST':v},capture_output=True)
            self.assertEqual(p.returncode,rc)

    def test_attestation_exact_one_run_and_attempt_pin(self):
        with tempfile.TemporaryDirectory() as d:
            temp=Path(d);env,_,git=self.fixture(temp)
            digest=r.write_receipt(temp,r.build_receipt(env,git))
            out=temp/'_runner_file_commands'/'set_output_123-abc';out.parent.mkdir();out.touch()
            env.update(GITHUB_OUTPUT=str(out),ALFA_ATTEST_RECEIPT_ENABLED='true',ALFA_APPROVED_ATTESTATION_BUILD='a'*40)
            for patch in ({},{'ALFA_APPROVED_ATTESTATION_RUN_ID':'43'},
                          {'ALFA_APPROVED_ATTESTATION_RUN_ID':'042'},
                          {'ALFA_APPROVED_ATTESTATION_RUN_ID':'42','GITHUB_RUN_ID':'43'},
                          {'ALFA_APPROVED_ATTESTATION_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'2'},
                          {'ALFA_APPROVED_ATTESTATION_RUN_ID':'0','GITHUB_RUN_ID':'0'},
                          {'ALFA_APPROVED_ATTESTATION_RUN_ID':'x','GITHUB_RUN_ID':'x'}):
                with self.subTest(patch=patch),self.assertRaisesRegex(r.Hold,'HOLD_ATTESTATION_RUN_PIN'):
                    r.emit_attestation_output({**env,**patch},digest)
                self.assertEqual(out.read_bytes(),b'')
            good={**env,'ALFA_APPROVED_ATTESTATION_RUN_ID':'42'}
            self.assertTrue(r.emit_attestation_output(good,digest))
            self.assertEqual(out.read_text(),'receipt_digest=sha256:'+digest+'\n')
            with self.assertRaises(r.Hold):r.emit_attestation_output({**good,'GITHUB_RUN_ID':'43'},digest)
            self.assertEqual(out.read_text(),'receipt_digest=sha256:'+digest+'\n')
