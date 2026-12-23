import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).parent/'ops'))
import detached_reader_probe as p
sys.path.pop(0)
class Probe(unittest.TestCase):
    def setUp(self):
        self.env={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':p.d.REPO,'GITHUB_REPOSITORY_ID':str(p.d.REPO_ID),
                  'GITHUB_REF':p.BRANCH,'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
                  'GITHUB_ACTOR_ID':p.d.OWNER_ID,'APPROVE_READER_DIAGNOSTIC':'true','GITHUB_ACTOR':'owner',
                  'GITHUB_TRIGGERING_ACTOR':'owner','GITHUB_WORKFLOW_REF':p.d.REPO+'/.github/workflows/alfa-ci.yml@'+p.BRANCH,
                  'GITHUB_SHA':'a'*40,'REVIEWED_DIAGNOSTIC_BUILD':'a'*40,'GITHUB_WORKFLOW_SHA':'a'*40,
                  'ALFA_SOURCE_READ_TOKEN':'mock-only-not-a-secret'}
    def test_only_exact_diagnostic_lane(self):
        p.lane(self.env)
        with patch.object(p.d,'get_json') as api:
            for k,v in [('APPROVE_READER_DIAGNOSTIC','false'),('GITHUB_REF','refs/heads/main'),
                        ('GITHUB_EVENT_NAME','push'),('GITHUB_ACTOR_ID','1'),('GITHUB_RUN_ATTEMPT','2'),
                        ('GITHUB_WORKFLOW_SHA','b'*40),('REVIEWED_DIAGNOSTIC_BUILD','c'*40)]:
                with self.assertRaisesRegex(p.d.DiagnosticHold,'HOLD_DIAGNOSTIC_LANE'):
                    p.probe({**self.env,k:v},object())
            api.assert_not_called()
    def test_exact_read_only_stages_and_no_signer_output(self):
        with patch.object(p.d,'get_json',return_value={}) as api, patch.object(p.d,'source_run') as run, \
             patch.object(p.d,'artifact_meta',return_value=(p.ARTIFACT,'sha256:'+'0'*64,10)) as meta, \
             patch.object(p.d,'download',return_value=b'zip') as download, \
             patch.object(p.d,'decode_receipt',return_value={'runtime_sha':'a'*40}) as decode, \
             patch.object(p.d,'verify_native') as native,patch.object(p.d,'emit') as emit:
            p.probe(self.env,object());emit.assert_not_called()
            self.assertEqual(run.call_args.args[1:],(p.RUN,p.BUILD))
            self.assertEqual(decode.call_args.args[-3:],(p.RUN,p.BUILD,p.DIGEST));native.assert_called_once()
            self.assertEqual(api.call_count,2);download.assert_called_once()
            meta.return_value=(p.ARTIFACT+1,'sha256:'+'0'*64,10)
            with self.assertRaisesRegex(p.d.DiagnosticHold,'HOLD_DIAGNOSTIC_ARTIFACT_PIN'):p.probe(self.env,object())
            self.assertEqual(download.call_count,1);self.assertEqual(native.call_count,1);emit.assert_not_called()
    def test_workflow_actions_read_no_signer(self):
        wf=(Path(__file__).parent/'.github/workflows/alfa-ci.yml').read_text()
        job=wf.split('  exact_reader_diagnostic:\n')[1]
        for forbidden in ('id-token: write','attestations: write','secrets.','environment:','actions/attest','alfa_runtime.py','alfa-receipt-attest.yml','GITHUB_OUTPUT'):
            self.assertNotIn(forbidden,job)
        self.assertIn('actions: read',job);self.assertIn('persist-credentials: false',job)
        self.assertIn(p.BRANCH,job);self.assertIn('github.sha == inputs.reviewed_diagnostic_build',job)
if __name__=='__main__':unittest.main()
