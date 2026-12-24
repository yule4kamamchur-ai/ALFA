"""Static OFF-only workflow boundaries for staged source/seal/delivery.
No provider, scanner, credentials or network calls.
"""
from pathlib import Path
import re,unittest

BASE=Path(__file__).resolve().parents[2]/'.github/workflows'


class Test(unittest.TestCase):
    def test_source_private_lane_optional_single_primary_and_postpersist_secrets(self):
        w=(BASE/'alfa-paper.yml').read_text()
        pre=w.split('id: staged_permit',1)[1].split('      - name: Run exactly one PAPER cycle',1)[0]
        scan=w.split('id: paper_scan',1)[1].split('      - name: Persist only after',1)[0]
        writer=w.split('id: staged_writer',1)[1].split('      - name: Prepare hash-only',1)[0]
        self.assertIn('continue-on-error: true',pre)
        for bad in ('ALFA_ECONOMIC_GENESIS','ALFA_CANDIDATE_ONLY_PINS','PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','ALFA_SHADOW_APP_PRIVATE_KEY'):self.assertNotIn(bad,pre+scan)
        self.assertIn("vars.ALFA_CANDIDATE_AUTO_ENABLED != 'true'",pre)
        self.assertIn("vars.ALFA_CANDIDATE_BOUNDED_MODE != 'true'",pre)
        self.assertIn("steps.shadow_prepare.outcome != 'success'",pre)
        self.assertEqual(w.count('candidate_staged_cli.py scan'),1)
        self.assertEqual(w.count('candidate_staged_cli.py stage'),1)
        self.assertIn("steps.paper_persist.outcome == 'success'",writer)
        self.assertIn("steps.paper_scan.outputs.stage_ready == 'true'",writer)
        self.assertIn("steps.staged_permit.outputs.eligible == 'true'",writer)
        self.assertIn('continue-on-error: true',writer)
        self.assertIn('timeout 55s',writer)

    def test_independent_sealer_no_scanner_or_write_or_artifact(self):
        w=(BASE/'alfa-candidate-staged-seal.yml').read_text()
        self.assertIn('workflow_run:',w);self.assertIn('types: [completed]',w)
        self.assertIn('github.event.workflow_run.workflow_id == 461041859',w)
        self.assertIn('vars.ALFA_STAGED_PREFILTER',w)
        self.assertIn('actions: read',w);self.assertIn('contents: read',w)
        self.assertLess(w.index('candidate_staged_cli.py seal-preflight'),w.index('actions/create-github-app-token'))
        self.assertIn('permission-contents: read',w)
        for bad in ('schedule:','workflow_dispatch:','concurrency:','permission-contents: write','contents: write',
                    'PRIVATE_REF_TOKEN:', 'id-token:', 'upload-artifact','download-artifact','candidate_staged_cli.py scan'):
            self.assertNotIn(bad,w)

    def test_static_serial_six_jobs_and_least_privilege(self):
        w=(BASE/'alfa-candidate-staged-delivery.yml').read_text()
        names=re.findall(r'^  ((?:write|verify)[234]):$',w,re.M)
        self.assertEqual(names,['write2','verify2','write3','verify3','write4','verify4'])
        self.assertIn('github.event.workflow_run.display_title',w)
        self.assertIn('ALFA_STAGED_SEAL_WORKFLOW_ID',w)
        self.assertIn('ALFA_STAGED_FINAL_NUMBER',w)
        for bad in ('schedule:','workflow_dispatch:','concurrency:','id-token:', 'upload-artifact','download-artifact',
                    'continue-on-error:', 'candidate_staged_cli.py scan'):
            self.assertNotIn(bad,w)
        for i,name in enumerate(names):
            x=w.split('  '+name+':',1)[1]
            if i+1<len(names):x=x.split('  '+names[i+1]+':',1)[0]
            if i:self.assertIn('needs: '+names[i-1],x)
            self.assertIn('environment: shadow-log-solo-delivery',x)
            role='write' if name.startswith('write') else 'verify'
            self.assertLess(x.index('candidate_staged_cli.py '+role+'-preflight'),x.index('actions/create-github-app-token'))
            self.assertIn('actions: read',x);self.assertIn('contents: '+('write' if role=='write' else 'read'),x)
            if role=='verify':
                self.assertNotIn('PRIVATE_REF_TOKEN:',x);self.assertNotIn('permission-contents: write',x)
            else:self.assertIn('permission-contents: write',x)

if __name__=='__main__':unittest.main()
