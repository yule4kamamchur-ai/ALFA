import json,unittest
from unittest.mock import patch,MagicMock
from urllib.error import HTTPError
from pathlib import Path
import export_public_pair_evidence as e
import verify_next_public_receipts as v
class Evidence(unittest.TestCase):
    def test_fixed_get_paths_read_token_no_redirect(self):
        opener=MagicMock();resp=opener.open.return_value.__enter__.return_value
        resp.status=200;resp.headers={};resp.read.return_value=b'{"a":1}'
        self.assertEqual(e.api_read('', 'fixture-native-read-token',opener),{'a':1})
        req=opener.open.call_args.args[0]
        self.assertEqual(req.full_url,v.ROOT)
        self.assertEqual(req.get_header('Authorization'),'Bearer fixture-native-read-token')
        for path in ('https://evil.test','/actions/runs/1','/git/trees/'+'a'*40,'/attestations/sha256:'+'0'*64+'?per_page=2'):
            with self.assertRaises(e.EvidenceHold):e.api_read(path,'fixture-native-read-token',opener)
        self.assertEqual(opener.open.call_count,1)
        self.assertIsNone(v.NoRedirect().redirect_request(None,None,302,None,None,'https://evil.test'))
        for status,headers,code in [(302,{'Location':'https://evil.test/secret'},'HOLD_EVIDENCE_API_REDIRECT'),
                                    (403,{'X-RateLimit-Remaining':'0'},'HOLD_EVIDENCE_PRIMARY_RATE_LIMIT'),
                                    (403,{'Retry-After':'60'},'HOLD_EVIDENCE_RETRY_LATER'),(403,{},'HOLD_EVIDENCE_HTTP_403')]:
            opener.open.side_effect=HTTPError(v.ROOT,status,'raw secret',headers,None)
            with self.assertRaisesRegex(e.EvidenceHold,'^'+code+'$'):e.api_read('','fixture-native-read-token',opener)
        self.assertEqual(opener.open.call_count,5)
    def test_metadata_minimization_no_unapproved_values(self):
        p=v.APPROVED_PINS[0];r=p.receipt()
        repo=e.minimal('',{'id':v.REPO_ID,'private':False,'full_name':v.REPO,'owner':{'id':v.OWNER_ID,'email':'omit'},'private_value':'omit'})
        self.assertEqual(set(repo),{'id','private','full_name','owner'});self.assertEqual(repo['owner'],{'id':v.OWNER_ID})
        tree=e.minimal('/git/trees/'+r['runtime_tree']+'?recursive=1',{'sha':r['runtime_tree'],'truncated':False,'tree':[
            {'path':'state/multi_scanner_state.json','type':'blob','sha':r['state_blob'],'url':'omit'},
            {'path':'state/multi_scanner_memory.json','type':'blob','sha':r['memory_blob'],'content':'omit'},
            {'path':'unwanted','type':'blob','sha':'0'*40,'content':'omit'}]})
        self.assertEqual(len(tree['tree']),2);self.assertNotIn('omit',json.dumps(tree))
        run={k:k for k in e.RUN_FIELDS};run.update({k:{'id':1,'login':'omit'} for k in e.ID_FIELDS})
        run['payload']='omit';self.assertNotIn('omit',json.dumps(e.minimal('/actions/runs/'+str(p.source_run()),run)))
    def test_bundle_loader_anonymous_and_export_only_after_crypto(self):
        p=v.APPROVED_PINS[0]
        with patch.object(v,'verify_origin',return_value=('a','b')),patch.object(e,'api_read',return_value={'attestations':[]}),\
             patch.object(v,'bundle_from_list',return_value={'public_bundle':1}) as bundle,patch.object(v,'install_gh'),\
             patch.object(v,'run_gh',return_value={}),patch.object(v,'check_verified',side_effect=v.Hold('bad crypto')):
            with self.assertRaises(v.Hold):e.collect(p,'fixture-read-token',object())
            self.assertEqual(len(bundle.call_args.args),1);self.assertEqual(bundle.call_args.kwargs,{})
    def test_export_workflow_read_only_no_signer_or_model(self):
        job=(Path(__file__).parent/'.github/workflows/alfa-ci.yml').read_text().split('  public_signed_evidence_export:\n')[1]
        for prohibited in ('id-token: write','attestations: write','contents: write','secrets.','environment:','actions/attest@','alfa_runtime.py','target10_pair_dryrun.py','alfa-runtime'):
            self.assertNotIn(prohibited,job)
        self.assertIn('actions: read',job);self.assertIn('attestations: read',job);self.assertIn('persist-credentials: false',job)
        self.assertIn('alfa-signed-public-evidence/signed-pair.json',job)
if __name__=='__main__':unittest.main()
