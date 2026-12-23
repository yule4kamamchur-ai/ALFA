import json,unittest
from unittest.mock import patch
from dataclasses import replace
from research import target10_economic_proposal as e
from research import target10_v3_shadow as m

class Economic(unittest.TestCase):
    def setUp(self):
        self.ctx=e.Context(e.REPO_ID,e.BRANCH,123,'c'*64,'a'*40,'b'*40,e.runner.APPROVED_CONFIG_SHA256,'e'*40,'c'*64,0,'1'*40,1000,None)
        self.mem0={'last_run_ts':1000}
        self.mem={'last_run_ts':2000,'parallel_v164':{'books':{'V168_PROFIT_5_7':{'v178_pairs':{'active':{},'results':[]}}}}}
        self.pin=patch.object(e.runner,'_source_build_pin',return_value=self.ctx.source_build);self.pin.start();self.addCleanup(self.pin.stop)
        self.check=patch.object(e.runner,'_verified_native_terminal',return_value=True);self.proof=self.check.start();self.addCleanup(self.check.stop)
        self.git=patch.object(e.runner,'_run_git',side_effect=self.git_read);self.git.start();self.addCleanup(self.git.stop)
        self.blob=patch.object(e.runner,'_git_raw',return_value=b'{"health":{"run_id":"42"}}');self.blob.start();self.addCleanup(self.blob.stop)
        self.match=patch.object(e.runner,'_blob_matches',return_value=True);self.match.start();self.addCleanup(self.match.stop)
    def git_read(self,repo,args):
        if args[:3]==['show','-s','--format=%P']:return self.ctx.source_sha
        if args[0]=='show':return json.dumps(self.mem0 if args[1].startswith('1'*40) else self.mem)
        if args[0]=='rev-parse':return 'd'*40
        raise AssertionError(args)
    def proposal(self,prior=None,ctx=None,source=None):return e.propose('mock',ctx or self.ctx,prior or {},source or '2'*40,approved=True)
    def test_deterministic_separate_five_books(self):
        a=self.proposal();b=self.proposal()
        self.assertEqual(a.manifest_sha256,b.manifest_sha256);self.assertEqual(dict(a.files),dict(b.files))
        self.assertEqual(set(a.files),e.PATHS)
        for name,path in e.BOOKS.items():
            obj=json.loads(a.files[path]);self.assertEqual(obj['model'],name);self.assertEqual(obj['account']['balance_usdt'],100)
        self.assertNotIn('100.0',repr(a));self.assertEqual(self.proof.call_count,4)
    def test_off_or_wrong_scope_no_source_reads(self):
        for ctx,approved in [(self.ctx,False),(replace(self.ctx,branch='refs/heads/t10-pilot-v1'),True),(replace(self.ctx,repo_id=1),True),(replace(self.ctx,config_hash='e'*64),True)]:
            with self.assertRaises(e.Hold):e.propose('mock',ctx,{},'2'*40,approved=approved)
        self.proof.assert_not_called()
    def test_source_gap_and_missing_receipt(self):
        with self.assertRaisesRegex(e.Hold,'HOLD_SOURCE_GAP_OR_REPLAY'):
            with patch.object(e.runner,'_run_git',side_effect=lambda repo,args:'0'*40 if args[:3]==['show','-s','--format=%P'] else self.git_read(repo,args)):self.proposal()
        self.proof.return_value=False
        with self.assertRaisesRegex(e.Hold,'HOLD_GENESIS_SOURCE'):self.proposal()
    def test_nonvirgin_genesis_and_tamper_hold(self):
        a=self.proposal()
        with self.assertRaisesRegex(e.Hold,'HOLD_NONVIRGIN_GENESIS'):self.proposal(a.files)
        next_ctx=replace(self.ctx,seq=1,source_sha='2'*40,source_ts=2000,prior_manifest_hash=a.manifest_sha256,expected_head='f'*40,prev_ack='a'*64)
        self.ctx=next_ctx;self.mem['last_run_ts']=3000
        b=self.proposal(a.files,next_ctx,'3'*40)
        self.assertEqual(json.loads(b.files[e.STATE])['cycles'],2)
        corrupt=dict(a.files);corrupt[e.BOOKS[m.MODELS[0]]]=b'{}\n'
        with self.assertRaisesRegex(e.Hold,'HOLD_PRIOR_BOOKS'):self.proposal(corrupt,next_ctx,'3'*40)
        stale=replace(next_ctx,prior_manifest_hash='0'*64)
        with self.assertRaisesRegex(e.Hold,'HOLD_PRIOR_MANIFEST_HASH'):self.proposal(a.files,stale,'3'*40)
    def test_duplicate_same_source_rejected(self):
        a=self.proposal();next_ctx=replace(self.ctx,seq=1,source_sha='2'*40,source_ts=2000,prior_manifest_hash=a.manifest_sha256,expected_head='f'*40,prev_ack='a'*64)
        with self.assertRaises(e.Hold):self.proposal(a.files,next_ctx,'2'*40)

    def test_pinned_provider_callbacks_forwarded_without_bypassing_native_checks(self):
        receipt_lookup=lambda run,build:None
        run_lookup=lambda run:None
        original=self.proposal()
        self.proof.reset_mock()
        same=e.propose('mock',self.ctx,{},'2'*40,approved=True,receipt_lookup=receipt_lookup,run_lookup=run_lookup)
        self.assertEqual(dict(original.files),dict(same.files))
        self.assertEqual(self.proof.call_count,2)
        for call in self.proof.call_args_list:
            self.assertIs(call.kwargs['receipt_lookup'],receipt_lookup)
            self.assertIs(call.kwargs['run_lookup'],run_lookup)
        self.proof.side_effect=[True,False]
        with self.assertRaisesRegex(e.Hold,'HOLD_NATIVE_RECEIPT'):
            e.propose('mock',self.ctx,{},'2'*40,approved=True,receipt_lookup=receipt_lookup,run_lookup=run_lookup)
