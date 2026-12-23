import unittest
from copy import deepcopy
from datetime import datetime,timezone
from unittest.mock import patch
import verify_public_receipt as v

class Proof(unittest.TestCase):
    def setUp(self):
        self.begin=datetime(2026,12,23,9,0,tzinfo=timezone.utc);self.end=datetime(2026,12,23,10,0,tzinfo=timezone.utc)
        c={'issuer':'https://token.actions.githubusercontent.com','buildSignerURI':v.SIGNER_URI,'buildSignerDigest':v.SIGNER_BUILD,
           'runnerEnvironment':'github-hosted','sourceRepositoryURI':v.SOURCE_URI,'sourceRepositoryDigest':v.SIGNER_BUILD,
           'sourceRepositoryRef':'refs/heads/main','sourceRepositoryIdentifier':str(v.REPO_ID),
           'sourceRepositoryOwnerURI':'https://github.com/yule4kamamchur-ai','sourceRepositoryOwnerIdentifier':str(v.OWNER_ID),
           'buildConfigURI':v.SIGNER_URI,'buildConfigDigest':v.SIGNER_BUILD,'buildTrigger':'workflow_dispatch',
           'runInvocationURI':v.RUN_URI,'subjectAlternativeName':v.SIGNER_URI}
        self.result=[{'verificationResult':{'signature':{'certificate':c},'statement':
            {'_type':'https://in-toto.io/Statement/v1','predicateType':'https://slsa.dev/provenance/v1',
             'subject':[{'name':v.SUBJECT,'digest':{'sha256':v.RECEIPT_DIGEST}}]},
             'verifiedTimestamps':[{'type':'Tlog','timestamp':'2026-12-23T09:15:00Z'}]}}]
    def test_exact_public_digest_and_signed_identities(self):
        self.assertEqual(v.sha(v.canon(v.RECEIPT)),v.RECEIPT_DIGEST)
        self.assertTrue(v.check_verified(self.result,self.begin,self.end))
        for key,value in [('sourceRepositoryDigest',v.SOURCE_BUILD),('runInvocationURI',v.SOURCE_URI+f'/actions/runs/{v.SOURCE_RUN}/attempts/1'),('sourceRepositoryRef','refs/heads/Main'),('sourceRepositoryIdentifier','1'),('sourceRepositoryOwnerIdentifier','1'),('runnerEnvironment','self-hosted'),('buildTrigger','push')]:
            x=deepcopy(self.result);x[0]['verificationResult']['signature']['certificate'][key]=value
            with self.assertRaises(v.Hold):v.check_verified(x,self.begin,self.end)
    def test_pinned_sigstore_certificate_summary_schema_and_exact_fields(self):
        # sigstore-go v1.4.2 Summary.SubjectAlternativeName is a URI string.
        self.assertTrue(v.check_verified(self.result,self.begin,self.end))
        cert=self.result[0]['verificationResult']['signature']['certificate']
        for key in cert:
            with self.subTest(key=key):
                x=deepcopy(self.result);c=x[0]['verificationResult']['signature']['certificate']
                c.pop(key)
                with self.assertRaisesRegex(v.DiagnosticHold,'^HOLD_RESULT_VERIFIED_CERTIFICATE_'+key.upper()+'_MISSING$'):
                    v.stage('RESULT',v.check_verified,x,self.begin,self.end)
                c[key]={'untrusted-secret-value':'never emit'}
                with self.assertRaisesRegex(v.DiagnosticHold,'^HOLD_RESULT_VERIFIED_CERTIFICATE_'+key.upper()+'_MISMATCH$'):
                    v.stage('RESULT',v.check_verified,x,self.begin,self.end)
        for bad in ({'type':'URI','value':v.SIGNER_URI},v.SIGNER_URI+'/',v.SIGNER_URI.replace('main','Main'),None):
            x=deepcopy(self.result);x[0]['verificationResult']['signature']['certificate']['subjectAlternativeName']=bad
            with self.assertRaisesRegex(v.DiagnosticHold,'^HOLD_RESULT_VERIFIED_CERTIFICATE_SUBJECTALTERNATIVENAME_MISMATCH$'):
                v.stage('RESULT',v.check_verified,x,self.begin,self.end)
        x=deepcopy(self.result);x[0]['verificationResult']['signature']['certificate']=[]
        with self.assertRaisesRegex(v.DiagnosticHold,'^HOLD_RESULT_VERIFIED_CERTIFICATE_SCHEMA$'):
            v.stage('RESULT',v.check_verified,x,self.begin,self.end)
    def test_subject_and_tlog_mismatch(self):
        for change in ('digest','name','time','type','multiple'):
            x=deepcopy(self.result);w=x[0]['verificationResult']
            if change=='digest':w['statement']['subject'][0]['digest']['sha256']='0'*64
            elif change=='name':w['statement']['subject'][0]['name']='other'
            elif change=='time':w['verifiedTimestamps'][0]['timestamp']='2026-12-23T08:59:00Z'
            elif change=='type':w['verifiedTimestamps'][0]['type']='TimestampAuthority'
            else:x.append(deepcopy(x[0]))
            with self.assertRaises(v.Hold):v.check_verified(x,self.begin,self.end)
    def test_bundle_public_scope_and_credential_free(self):
        base={'repository_id':v.REPO_ID}
        self.assertEqual(v.bundle_from_list({'attestations':[{**base,'bundle':{'x':1}}]}),{'x':1})
        with patch.object(v,'read') as read:
            for url in ('https://evil.test/attestations/1503999681/x','https://repo.blob.core.windows.net/attestations/123/x','http://repo.blob.core.windows.net/attestations/1503999681/x'):
                with self.assertRaises(v.Hold):v.bundle_from_list({'attestations':[{**base,'bundle_url':url}]},read)
            read.assert_not_called()
        self.assertFalse(any(k in v.safe_env(v.Path('/tmp')) for k in ('GH_TOKEN','GITHUB_TOKEN','AWS_ACCESS_KEY_ID')))
    def test_exact_source_and_signer_run_policy(self):
        def row(run,build,workflow):
            return dict(id=run,run_attempt=1,head_sha=build,head_branch='main',event='workflow_dispatch',
                        path=workflow,status='completed',conclusion='success',repository={'id':v.REPO_ID},
                        head_repository={'id':v.REPO_ID},actor={'id':v.OWNER_ID},triggering_actor={'id':v.OWNER_ID},
                        created_at='2026-12-23T09:00:00Z',updated_at='2026-12-23T09:01:00Z')
        x=row(v.SIGNER_RUN,v.SIGNER_BUILD,v.SIGNER_WORKFLOW)
        v.verify_run(x,v.SIGNER_RUN,v.SIGNER_BUILD,v.SIGNER_WORKFLOW)
        for k,val in [('id',v.SOURCE_RUN),('head_sha',v.SOURCE_BUILD),('path',v.SOURCE_WORKFLOW),('run_attempt',2)]:
            a=deepcopy(x);a[k]=val
            with self.assertRaises(v.Hold):v.verify_run(a,v.SIGNER_RUN,v.SIGNER_BUILD,v.SIGNER_WORKFLOW)
    def test_bounded_failure_stage_exact_outputs_no_raw(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from urllib.error import URLError,HTTPError
        from subprocess import TimeoutExpired
        for stage,err,expected in (
            ('ORIGIN_REPO',URLError('https://secret.invalid/private?token=RAW_SECRET'),'HOLD_ORIGIN_REPO_TRANSPORT'),
            ('ORIGIN_SOURCE_RUN',HTTPError('https://secret.invalid',403,'RAW_SECRET',None,None),'HOLD_ORIGIN_SOURCE_RUN_HTTP_403'),
            ('ORIGIN_SIGNER_RUN',KeyError('RAW_SECRET'),'HOLD_ORIGIN_SIGNER_RUN_SCHEMA'),
            ('ORIGIN_COMMIT',v.Hold('HOLD_RUNTIME_COMMIT'),'HOLD_ORIGIN_COMMIT_RUNTIME_COMMIT'),
            ('ORIGIN_TREE',ValueError('RAW_SECRET'),'HOLD_ORIGIN_TREE_SCHEMA'),
            ('ATTESTATION_API',v.Hold('HOLD_HTTP_404'),'HOLD_ATTESTATION_API_HTTP_404'),
            ('BUNDLE',v.Hold('HOLD_BUNDLE_URL'),'HOLD_BUNDLE_BUNDLE_URL'),
            ('GH_ARCHIVE_FETCH',URLError('RAW_SECRET'),'HOLD_GH_ARCHIVE_FETCH_TRANSPORT'),
            ('GH_ARCHIVE_EXTRACT',v.Hold('HOLD_GH_ARCHIVE_HASH'),'HOLD_GH_ARCHIVE_EXTRACT_GH_ARCHIVE_HASH'),
            ('GH_VERIFY',TimeoutExpired(['RAW_SECRET'],1),'HOLD_GH_VERIFY_TIMEOUT'),
            ('GH_VERIFY',v.Hold('HOLD_GH_TRUST_ROOT'),'HOLD_GH_VERIFY_GH_TRUST_ROOT'),
            ('RESULT',KeyError('RAW_SECRET'),'HOLD_RESULT_SCHEMA'),
            ('RESULT',v.Hold('RAW_SECRET'),'HOLD_RESULT_CHECK_HOLD')):
            with self.subTest(stage=stage,expected=expected):
                with self.assertRaises(v.DiagnosticHold) as got:
                    v.stage(stage,lambda:(_ for _ in ()).throw(err))
                self.assertEqual(str(got.exception),expected)
                self.assertNotIn('RAW_SECRET',str(got.exception))
        # Entire entrypoint emits only one enum and returns failure.
        with patch.object(v,'verify_origin',side_effect=URLError('RAW_SECRET')),redirect_stdout(StringIO()) as out:
            self.assertEqual(v.main(),3)
        self.assertEqual(out.getvalue().strip(),'HOLD_ORIGIN_TRANSPORT')
    def test_cli_nonzero_classification_no_raw_and_no_auth(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        for raw,want in ((b'ERROR: unable to fetch TUF trusted root RAW_SECRET','HOLD_GH_TRUST_ROOT'),
                         (b'please run gh auth login RAW_SECRET','HOLD_GH_AUTH_REQUIRED'),
                         (b'unknown flag RAW_SECRET','HOLD_GH_CLI_ARGS'),
                         (b'invalid bundle RAW_SECRET','HOLD_GH_BUNDLE_INPUT'),
                         (b'failure RAW_SECRET','HOLD_SIGNATURE_CRYPTOGRAPHY')):
            with TemporaryDirectory() as tmp, patch.object(v.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout=b'',stderr=raw)) as mocked:
                w=v.Path(tmp)
                with self.assertRaises(v.Hold) as got:v.run_gh(w,w/'gh',v.canon(v.RECEIPT),{'x':1})
                self.assertEqual(str(got.exception),want)
                self.assertNotIn('GH_TOKEN',mocked.call_args.kwargs['env'])
                self.assertNotIn('GITHUB_TOKEN',mocked.call_args.kwargs['env'])
                self.assertNotIn('RAW_SECRET',str(got.exception))
    def test_nested_stage_not_overwritten(self):
        from urllib.error import URLError
        with self.assertRaises(v.DiagnosticHold) as got:
            v.stage('ORIGIN',v.verify_origin,lambda suffix:(_ for _ in ()).throw(URLError('RAW_SECRET')))
        self.assertEqual(str(got.exception),'HOLD_ORIGIN_REPO_TRANSPORT')

    def test_raw_snappy_reference_bundle_and_exact_url_scope(self):
        # Immutable synthetic fixture produced by libsnappy reference encoder.
        import json
        compressed=bytes.fromhex('9b01f05e7b226d6564696154797065223a226170706c69636174696f6e2f766e642e6465762e73696773746f72652e62756e646c652e76302e332b6a736f6e222c22766572696669636174696f6e4d6174657269616c223a7b2278223a226161616161e2030008227d7d')
        expected={'mediaType':'application/vnd.dev.sigstore.bundle.v0.3+json','verificationMaterial':{'x':'a'*62}}
        self.assertEqual(json.loads(v.decode_raw_snappy(compressed)),expected)
        url='https://test.blob.core.windows.net/attestations/1503999681/example.json.sn?sig=SYNTHETIC'
        with patch.object(v,'read',return_value=compressed) as loader:
            result=v.bundle_from_list({'attestations':[{'repository_id':v.REPO_ID,'bundle_url':url}]},loader)
            self.assertEqual(result,expected)
            loader.assert_called_once_with(url,v.MAX_BUNDLE_BYTES)

    def test_raw_snappy_all_tags_and_overlap(self):
        # Handwritten legal raw-block examples following official description.
        fixtures=[(b'\x07\x08xab\x01\x02',b'xababab'),
                  (b'\x07\x00x\x16\x01\x00',b'x'*7),
                  (b'\x07\x00x\x17\x01\x00\x00\x00',b'x'*7),
                  (bytes((61,240,60))+b'x'*61,b'x'*61)]
        for compressed,expected in fixtures:
            self.assertEqual(v.decode_raw_snappy(compressed),expected)

    def test_raw_snappy_rejects_length_offset_truncation_and_trailing(self):
        fixtures=[(b'\x80','HEADER'),(b'\x80'*5,'HEADER'),(b'\x81\x80\x80\x01','SIZE'),
                  (b'\x00','SIZE'),(b'\x03\x08ab','TRUNCATED'),
                  (b'\x01\x04xy','OVERRUN'),(b'\x05\x00x\x01\x00','OFFSET'),
                  (b'\x05\x00x\x01\x02','OFFSET'),(b'\x01\x00x\x00','TRAILING'),
                  (b'\x05\x00x\x05\x01','OVERRUN')]
        for data,reason in fixtures:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(v.Hold,'HOLD_BUNDLE_SNAPPY_'+reason):
                    v.decode_raw_snappy(data)
        with self.assertRaises(v.Hold):v.decode_raw_snappy(b'\x00'*(v.MAX_BUNDLE_BYTES+1))
        with self.assertRaisesRegex(v.DiagnosticHold,'HOLD_BUNDLE_BUNDLE_SNAPPY_TRUNCATED'):
            v.stage('BUNDLE',v.decode_raw_snappy,b'\x03\x08ab')

if __name__=='__main__':unittest.main()
