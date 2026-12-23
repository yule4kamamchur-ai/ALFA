import unittest
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
import verify_public_receipt as v
import target10_signed_source as source
import target10_pair_dryrun as d
class Pair(unittest.TestCase):
    def setUp(self):
        self.pins=v.APPROVED_PINS
        self.reqs=tuple(source.SourceRequest(p.receipt()['runtime_sha'],p.source_build(),p.source_run(),p.receipt()['updated_ts']) for p in self.pins)
        self.begin=datetime(2026,12,23,11,40,tzinfo=timezone.utc);self.end=self.begin+timedelta(minutes=30)
    def result(self,p):
        cert={'issuer':'https://token.actions.githubusercontent.com','buildSignerURI':v.SIGNER_URI,'buildSignerDigest':p.signer_build,
              'runnerEnvironment':'github-hosted','sourceRepositoryURI':v.SOURCE_URI,'sourceRepositoryDigest':p.signer_build,
              'sourceRepositoryRef':'refs/heads/main','sourceRepositoryIdentifier':str(v.REPO_ID),
              'sourceRepositoryOwnerURI':'https://github.com/yule4kamamchur-ai','sourceRepositoryOwnerIdentifier':str(v.OWNER_ID),
              'buildConfigURI':v.SIGNER_URI,'buildConfigDigest':p.signer_build,'buildTrigger':'workflow_dispatch',
              'runInvocationURI':p.run_uri(),'subjectAlternativeName':v.SIGNER_URI}
        return [{'verificationResult':{'signature':{'certificate':cert},'statement':
                {'_type':'https://in-toto.io/Statement/v1','predicateType':'https://slsa.dev/provenance/v1',
                 'subject':[{'name':v.SUBJECT,'digest':{'sha256':p.receipt_digest}}]},
                 'verifiedTimestamps':[{'type':'Tlog','timestamp':self.begin.isoformat()}]}}]
    def test_exact_pair_and_no_forged_pin(self):
        v.require_pair(self.pins)
        self.assertEqual([(p.source_run(),p.signer_run) for p in self.pins],[(51323024469,51323820390),(51323395908,51326675219)])
        self.assertEqual([v.sha(p.raw_receipt) for p in self.pins],[p.receipt_digest for p in self.pins])
        for wrong in (self.pins[::-1],(self.pins[0],self.pins[0]),(self.pins[0],replace(self.pins[1],signer_run=51324335516))):
            with self.assertRaises(v.Hold):v.require_pair(wrong)
    def test_distinct_signer_subject_and_tlog(self):
        for p in self.pins:self.assertTrue(v.check_verified(self.result(p),self.begin,self.end,p))
        for i,p in enumerate(self.pins):
            r=self.result(p);r[0]['verificationResult']['signature']['certificate']['runInvocationURI']=self.pins[1-i].run_uri()
            with self.assertRaises(v.Hold):v.check_verified(r,self.begin,self.end,p)
            r=self.result(p);r[0]['verificationResult']['statement']['subject'][0]['digest']['sha256']='0'*64
            with self.assertRaises(v.Hold):v.check_verified(r,self.begin,self.end,p)
            r=self.result(p);r[0]['verificationResult']['verifiedTimestamps'][0]['timestamp']=(self.begin-timedelta(seconds=1)).isoformat()
            with self.assertRaises(v.Hold):v.check_verified(r,self.begin,self.end,p)
        with self.assertRaises(v.Hold):v.check_verified(self.result(self.pins[0]),self.begin,self.end,self.pins[1])
    def test_independent_pair_verification_then_native_read(self):
        runner=source.economic.runner
        def git(repo,args):
            if args[0]=='show' and '-s' in args:return self.reqs[0].source_sha
            return '{"last_run_ts":'+str(next(x.source_ts for x in self.reqs if args[1].startswith(x.source_sha)))+'}'
        with patch.object(v,'verify_receipt_bytes',side_effect=lambda p:p.raw_receipt) as prove,patch.object(runner,'_run_git',side_effect=git),patch.object(runner,'_verified_native_terminal',return_value=True) as native:
            lookup=source.preflight('source',d.ReadOnlySourcePin(d.SOURCE_BUILD),self.reqs)
            self.assertEqual([x.args[0] for x in prove.call_args_list],list(self.pins));self.assertEqual(native.call_count,2)
            self.assertEqual([lookup(*q.key()) for q in self.reqs],[p.receipt() for p in self.pins])
            source.require_verified_reader(lookup,d.SOURCE_BUILD);self.assertIsNone(lookup(51324335516,d.SOURCE_BUILD))
            with self.assertRaises(TypeError):lookup._rows[self.reqs[0].key()]=b'{}'
        with patch.object(v,'verify_receipt_bytes',side_effect=[self.pins[0].raw_receipt,v.Hold('second signature not verified')]),patch.object(runner,'_run_git',side_effect=git),patch.object(runner,'_verified_native_terminal') as native:
            with self.assertRaises(v.Hold):source.preflight('source',d.ReadOnlySourcePin(d.SOURCE_BUILD),self.reqs)
            native.assert_not_called()
    def test_dryrun_no_proposal_on_failure_and_workflow_scope(self):
        with patch.object(d,'preflight',side_effect=v.Hold('missing proof')),patch.object(d.economic,'propose') as propose:
            with self.assertRaises(v.Hold):d.dry_run('source','a'*40)
            propose.assert_not_called()
        job=(Path(__file__).parent/'.github/workflows/alfa-ci.yml').read_text().split('  signed_pair_dryrun:\n')[1].split('  public_signed_evidence_export:\n')[0]
        for forbidden in ('id-token: write','attestations: write','secrets.','environment:','actions/attest','alfa_runtime.py','upload-artifact','GITHUB_OUTPUT','contents: write'):
            self.assertNotIn(forbidden,job)
        self.assertIn(d.BRANCH,job);self.assertIn('persist-credentials: false',job)
    def test_in_memory_proposal_uses_exact_sentinel_and_real_model(self):
        e=d.economic;original=e.propose
        def model_propose(repo,ctx,prior,sha,**kw):
            self.assertEqual(ctx.genesis_digest,d.DRY_GENESIS);self.assertEqual(ctx.expected_head,'0'*40);self.assertEqual(ctx.seq,0)
            self.assertEqual(kw['receipt_lookup'],'verified-fixture');self.assertEqual(sha,self.reqs[1].source_sha)
            with patch.object(e.runner,'_source_build_pin',return_value=d.SOURCE_BUILD),patch.object(e.runner,'_verified_native_terminal',return_value=True),patch.object(e.runner,'_run_git',return_value='{"last_run_ts":'+str(self.reqs[0].source_ts)+'}'),patch.object(e,'source',return_value=(self.reqs[1].source_ts,self.pins[1].receipt_digest,{})):
                return original(repo,ctx,prior,sha,**kw)
        with patch.object(d,'preflight',return_value='verified-fixture'),patch.object(e,'propose',side_effect=model_propose):
            self.assertTrue(d.dry_run('source','a'*40))
if __name__=='__main__':unittest.main()
