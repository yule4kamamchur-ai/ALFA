import hashlib,io,json,sys,unittest,zipfile,subprocess
from urllib.error import HTTPError,URLError
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/"ops"))
import alfa_detached_receipt as d
sys.path.pop(0)
class TestDetachedReceipt(unittest.TestCase):
    def setUp(self):
        self.build="a"*40;self.run=42
        self.sraw=json.dumps({"alfa_runtime":d.IDENT,"updated_ts":1000,"health":{"source":"GITHUB_ACTIONS","run_id":"42","run_attempt":"1","status":"OK"}}).encode()
        self.mraw=json.dumps({"last_run_ts":1000}).encode()
        self.rawcommit=b"tree "+b"b"*40+b"\nparent "+b"c"*40+b"\n\nfixture\n"
        self.head=hashlib.sha1(b"commit "+str(len(self.rawcommit)).encode()+b"\0"+self.rawcommit).hexdigest()
        self.receipt=dict(version="ALFA_PERSIST_RECEIPT_V1",repository_id=d.REPO_ID,run_id=self.run,run_attempt=1,workflow=d.WORKFLOW,build_sha=self.build,
                          runtime_sha=self.head,runtime_parent="c"*40,runtime_tree="b"*40,state_blob=d.git_blob(self.sraw),memory_blob=d.git_blob(self.mraw),updated_ts=1000)
        self.raw=(json.dumps(self.receipt,sort_keys=True,separators=(",",":"))+"\n").encode()
        self.digest=hashlib.sha256(self.raw).hexdigest()
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z:z.writestr("receipt.json",self.raw)
        self.zip=out.getvalue();self.meta=(123,"sha256:"+hashlib.sha256(self.zip).hexdigest(),len(self.zip))
        self.env=dict(GITHUB_ACTIONS="true",GITHUB_REPOSITORY=d.REPO,GITHUB_REPOSITORY_ID=str(d.REPO_ID),GITHUB_REF="refs/heads/main",
            GITHUB_REF_PROTECTED="true",GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID=d.OWNER_ID,
            GITHUB_WORKFLOW_REF=d.REPO+"/"+d.DETACHED+"@refs/heads/main",APPROVE_DETACHED="true",
            GITHUB_ACTOR="owner",GITHUB_TRIGGERING_ACTOR="owner",GITHUB_SHA="f"*40,GITHUB_WORKFLOW_SHA="f"*40,REVIEWED_SIGNER="f"*40,
            GITHUB_RUN_ID="43",SOURCE_RUN="42",SOURCE_BUILD=self.build,RECEIPT_DIGEST=self.digest)
    def test_owner_protected_explicit_detached_inputs(self):
        self.assertEqual(d.inputs(self.env),(42,self.build,self.digest))
        for k,v in (("APPROVE_DETACHED","false"),("GITHUB_RUN_ATTEMPT","2"),("GITHUB_RUN_ID","42"),("SOURCE_RUN","042"),
            ("GITHUB_REF_PROTECTED","false"),("REVIEWED_SIGNER","b"*40),("RECEIPT_DIGEST","a"*63),("GITHUB_ACTOR_ID","1")):
            with self.subTest(k=k),self.assertRaises(d.Hold):d.inputs({**self.env,k:v})
    def test_exact_zip_digest_pin_and_schema(self):
        self.assertEqual(d.decode_receipt(self.zip,self.meta,self.run,self.build,self.digest),self.receipt)
        for raw,meta,digest in [(self.zip,self.meta,"a"*64),(self.zip+b"x",self.meta,self.digest),(self.zip,(123,"sha256:"+"0"*64,len(self.zip)),self.digest)]:
            with self.assertRaises(d.Hold):d.decode_receipt(raw,meta,self.run,self.build,digest)
    def test_original_native_run_and_artifact_scope(self):
        run=dict(id=42,repository={"id":d.REPO_ID},head_repository={"id":d.REPO_ID},head_branch="main",event="workflow_dispatch",path=d.WORKFLOW,
                 run_attempt=1,status="completed",conclusion="success",head_sha=self.build,actor={"id":int(d.OWNER_ID)},triggering_actor={"id":int(d.OWNER_ID)})
        d.source_run(run,42,self.build)
        for k,v in (("conclusion","failure"),("head_sha","a"*39+"b"),("run_attempt",2),("path",d.DETACHED),("actor",{"id":1})):
            with self.assertRaises(d.Hold):d.source_run({**run,k:v},42,self.build)
        a=dict(id=123,digest=self.meta[1],size_in_bytes=self.meta[2],name=d.NAME,expired=False,workflow_run={"id":42,"repository_id":d.REPO_ID,"head_repository_id":d.REPO_ID,"head_branch":"main","head_sha":self.build})
        self.assertEqual(d.artifact_meta({"total_count":1,"artifacts":[a]},42,self.build),self.meta)
        for bad in ({**a,"expired":True},{**a,"name":"private"},{**a,"workflow_run":{**a["workflow_run"],"id":43}}):
            with self.assertRaises(d.Hold):d.artifact_meta({"total_count":1,"artifacts":[bad]},42,self.build)
    def test_native_commit_and_twin_hash(self):
        r=self.receipt
        data={("rev-parse","--verify","HEAD"):self.head.encode(),("cat-file","commit",self.head):self.rawcommit,
              ("rev-parse",self.head+":"+d.STATE):r["state_blob"].encode(),("rev-parse",self.head+":"+d.MEMORY):r["memory_blob"].encode(),
              ("cat-file","blob",r["state_blob"]):self.sraw,("cat-file","blob",r["memory_blob"]):self.mraw}
        def git(_, *args):return data[args]
        d.native_bytes(r,git,"mock")
        for k in (("cat-file","commit",self.head),("cat-file","blob",r["state_blob"]),("cat-file","blob",r["memory_blob"])):
            old=data[k];data[k]=old+b" "
            with self.assertRaises(d.Hold):d.native_bytes(r,git,"mock")
            data[k]=old
    def test_bounded_reader_stage_diagnostics(self):
        def fail(exc):
            def call(*a,**kw):raise exc
            return call
        for stage,exc,expected in (
            ('INPUT',d.Hold('HOLD_DETACHED_INPUTS'),'DETACHED_INPUT_DETACHED_INPUTS'),
            ('ARTIFACT_DOWNLOAD',HTTPError('https://example.test/secret',403,'secret',None,None),'DETACHED_ARTIFACT_DOWNLOAD_HTTP_403'),
            ('ARTIFACT_DOWNLOAD',URLError('secret'),'DETACHED_ARTIFACT_DOWNLOAD_TRANSPORT'),
            ('GIT_FETCH',subprocess.CalledProcessError(128,['git','secret']),'DETACHED_GIT_FETCH_GIT_EXIT'),
            ('GIT_FETCH',subprocess.TimeoutExpired(['git','secret'],45),'DETACHED_GIT_FETCH_TIMEOUT'),
            ('NATIVE_BYTES',d.Hold('HOLD_NATIVE_TWIN'),'DETACHED_NATIVE_BYTES_NATIVE_TWIN'),
            ('RECEIPT_DECODE',zipfile.BadZipFile('secret'),'DETACHED_RECEIPT_DECODE_ZIP_SCHEMA'),
            ('RECEIPT_DECODE',ValueError('secret'),'DETACHED_RECEIPT_DECODE_SCHEMA'),
            ('OUTPUT',OSError('secret'),'DETACHED_OUTPUT_IO'),
            ('TOKEN',d.Hold('secret'),'DETACHED_TOKEN_CHECK_HOLD')):
            with self.subTest(stage=stage,expected=expected):
                with self.assertRaisesRegex(d.DiagnosticHold,'^HOLD_'+expected+'$'):
                    d.stage(stage,fail(exc))
        # Nested stages retain exact earliest error, and main prints no raw exception.
        with patch.object(d,'verify',side_effect=d.DiagnosticHold('HOLD_DETACHED_GIT_FETCH_TIMEOUT')),patch.object(d,'emit') as emit:
            out=io.StringIO()
            with redirect_stdout(out):self.assertEqual(d.main(),3)
            self.assertEqual(out.getvalue(),'HOLD_DETACHED_GIT_FETCH_TIMEOUT\n');emit.assert_not_called()
    def test_early_block_and_no_later_read(self):
        env={**self.env,'ALFA_SOURCE_READ_TOKEN':'mock-only-not-a-secret'}
        with patch.object(d,'get_json',side_effect=URLError('secret')),patch.object(d,'download') as download,patch.object(d,'verify_native') as native:
            with self.assertRaisesRegex(d.DiagnosticHold,'^HOLD_DETACHED_SOURCE_RUN_TRANSPORT$'):d.verify(env,object())
            download.assert_not_called();native.assert_not_called()
    def test_workflow_no_trading_or_secrets_and_least_privilege(self):
        wf=(Path(__file__).parent/".github/workflows/alfa-receipt-attest.yml").read_text()
        self.assertNotIn("schedule:",wf);self.assertNotIn("secrets.",wf);self.assertNotIn("environment:",wf)
        self.assertNotIn("alfa_runtime.py",wf);self.assertNotIn("persist:",wf);self.assertNotIn("upload-artifact",wf)
        read,sign=wf.split("  signer:\n")
        self.assertIn("default: false",read);self.assertIn("permissions:\n      actions: read",read)
        self.assertIn("permissions:\n      id-token: write\n      attestations: write",sign)
        self.assertNotIn("actions: read",sign);self.assertIn("actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6",sign)
