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
           'runInvocationURI':v.RUN_URI,'subjectAlternativeName':{'type':'URI','value':v.SIGNER_URI}}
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
if __name__=='__main__':unittest.main()
