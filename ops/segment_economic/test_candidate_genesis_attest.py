"""Genesis-specific regressions; the existing generic Sigstore parser suite is unchanged."""
import unittest,json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
import candidate_genesis_attest as g,candidate_only_pilot as p,economic_source as e
from test_candidate_only_pilot import fixture

class Genesis(unittest.TestCase):
    def setUp(self):
        pin,*_=fixture()
        self.pin=replace(pin,run=g.SOURCE_RUN,build=g.ORIGINAL_BUILD,permit_run_number=g.SOURCE_NUMBER)
        self.proof='1'*64;self.manifest='2'*64
        self.source=dict(run=g.SOURCE_RUN,build=g.ORIGINAL_BUILD,commit='3'*40)
        self.pred=g.predicate(self.proof,self.pin,self.source,self.manifest)
    def test_opaque_only_exact_predicate(self):
        self.assertEqual(g.validate_predicate(self.pred),self.pred)
        text=e.encoded(self.pred).decode()
        for secret in (self.proof,self.manifest,self.pin.old_head,self.pin.old_control,self.pin.old_source,self.pin.old_seal,self.pin.nonce):
            self.assertNotIn(secret,text)
        for change in ({'ordinal':True},{'source_run_number':str(g.SOURCE_NUMBER)},{'raw':{}},{'private_head':'a'*40},{'ack_commitment':None}):
            with self.subTest(change=change),self.assertRaises(e.Hold):g.validate_predicate(dict(self.pred,**change))
        self.assertEqual(g.digest(),e.digest(g.slot()))
    def test_absent_duplicate_and_deleted_attestations_hold(self):
        row={'repository_id':p.PUBLIC_REPO_ID}
        self.assertIsNone(g.attestation_count(0,lambda *a,**k:{'attestations':[]}))
        self.assertIsNone(g.attestation_count(1,lambda *a,**k:{'attestations':[row]}))
        for n,rows in ((1,[]),(1,[row,row]),(0,[row]),(1,[{'repository_id':1}])):
            with self.subTest(n=n,rows=rows),self.assertRaises(e.Hold):g.attestation_count(n,lambda *a,**k:{'attestations':rows})
    def test_exact_prior_confirmation_job(self):
        r=dict(id=g.CONFIRM_RUN,workflow_id=g.CONFIRM_WORKFLOW,run_attempt=1,head_sha=g.ORIGINAL_BUILD,
            head_branch='main',path=g.CONFIRM_PATH,event='workflow_dispatch',status='completed',conclusion='success',
            repository={'id':p.PUBLIC_REPO_ID},head_repository={'id':p.PUBLIC_REPO_ID},
            actor={'id':g.h.OWNER},triggering_actor={'id':g.h.OWNER},created_at='2026-12-24T05:23:30Z',updated_at='2026-12-24T05:24:30Z')
        j=dict(id=g.CONFIRM_JOB,run_id=g.CONFIRM_RUN,run_attempt=1,head_sha=g.ORIGINAL_BUILD,name='verify',status='completed',conclusion='success',
        steps=[{'name':'Confirm one private candidate receipt and original completed native run, no write','status':'completed','conclusion':'success'}])
        def get(path,env):return r if '/runs/' in path else j
        g.prior_confirmation({},get)
        for k,v in [('run_attempt',2),('head_sha','a'*40),('workflow_id',None),('conclusion','failure')]:
            with self.subTest(k=k),self.assertRaises(e.Hold):g.prior_confirmation({},lambda path,env:dict(r,**{k:v}) if '/runs/' in path else j)
        with self.assertRaises(e.Hold):g.prior_confirmation({},lambda path,env:r if '/runs/' in path else dict(j,steps=j['steps']*2))
    def test_reader_lane_and_no_existing_attestation(self):
        b='a'*40
        env=dict(GENESIS_REVIEWED_BUILD=b,GENESIS_PROTECTED_BUILD=b,GENESIS_EXPECTED_WORKFLOW_ID='456',GENESIS_EXPECTED_RUN_NUMBER='1',GITHUB_RUN_NUMBER='1',GITHUB_RUN_ID='123',GENESIS_APPROVED='true',GITHUB_SHA=b,GITHUB_WORKFLOW_SHA=b,GITHUB_ACTIONS='true',
            GITHUB_REPOSITORY=g.REPO,GITHUB_REPOSITORY_ID=str(p.PUBLIC_REPO_ID),GITHUB_REF=e.MAIN,GITHUB_REF_PROTECTED='true',
            GITHUB_WORKFLOW_REF=g.REPO+'/'+g.WORKFLOW+'@'+e.MAIN,GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_RUN_ATTEMPT='1',
            GITHUB_ACTOR_ID=str(g.h.OWNER),GITHUB_ACTOR='owner',GITHUB_TRIGGERING_ACTOR='owner',ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID=str(g.SOURCE_RUN))
        with patch.object(g,'own_run'),patch.object(g,'prior_confirmation'),patch.object(g.cv,'verify_receipt',return_value=(self.proof,self.pin,self.source,self.manifest)) as v,patch.object(g,'attestation_count') as a:
            self.assertEqual(g.prepare(env),self.pred)
            v.assert_called_once_with(env,source_build=g.ORIGINAL_BUILD,reviewed_reader_build=b);a.assert_called_once_with(0)
            for k,val in [('GENESIS_APPROVED','false'),('GENESIS_PROTECTED_BUILD','b'*40),('GITHUB_RUN_NUMBER','2'),('GENESIS_EXPECTED_RUN_NUMBER','01'),('GENESIS_EXPECTED_WORKFLOW_ID',''),('GITHUB_RUN_ATTEMPT','2'),('GITHUB_WORKFLOW_REF','other'),('PRIVATE_REF_TOKEN','x')]:
                with self.subTest(k=k),self.assertRaises(e.Hold):g.prepare(dict(env,**{k:val}))
    def test_pin_consumed_after_hidden_or_deleted_attestation(self):
        b='a'*40;env=dict(GENESIS_EXPECTED_WORKFLOW_ID='456',GENESIS_EXPECTED_RUN_NUMBER='1',GITHUB_RUN_NUMBER='1',GITHUB_RUN_ID='123')
        row=dict(id=123,workflow_id=456,run_number=1,run_attempt=1,head_sha=b,
            head_branch='main',path=g.WORKFLOW,event='workflow_dispatch',status='in_progress',conclusion=None,
            repository={'id':p.PUBLIC_REPO_ID},head_repository={'id':p.PUBLIC_REPO_ID},
            actor={'id':g.h.OWNER},triggering_actor={'id':g.h.OWNER},created_at='2026-12-24T05:23:30Z',updated_at='2026-12-24T05:24:30Z')
        self.assertEqual(g.own_run(env,b,fetch=lambda *a:row)[0],123)
        # Even if API returns count0 after deletion, a new or rerun source
        # cannot obtain the original exact numbered permit.
        with self.assertRaises(e.Hold):g.own_run(dict(env,GITHUB_RUN_ID='124',GITHUB_RUN_NUMBER='2'),b,fetch=lambda *a:dict(row,id=124,run_number=2))
        for x in ({'run_number':2},{'run_number':True},{'workflow_id':457},{'run_attempt':2},{'id':124},
                  {'head_sha':'b'*40},{'actor':{'id':1}},{'path':'other'}):
            with self.subTest(x=x),self.assertRaises(e.Hold):g.own_run(env,b,fetch=lambda *a:dict(row,**x))
    def test_genesis_specific_signed_subject_and_predicate(self):
        b='a'*40;run=123
        uri='https://github.com/'+g.REPO;signer=uri+'/'+g.WORKFLOW+'@refs/heads/main'
        cert=dict(issuer='https://token.actions.githubusercontent.com',buildSignerURI=signer,buildSignerDigest=b,runnerEnvironment='github-hosted',
            sourceRepositoryURI=uri,sourceRepositoryDigest=b,sourceRepositoryRef='refs/heads/main',sourceRepositoryIdentifier=str(p.PUBLIC_REPO_ID),
            sourceRepositoryOwnerURI='https://github.com/yule4kamamchur-ai',sourceRepositoryOwnerIdentifier=str(g.h.OWNER),
            buildConfigURI=signer,buildConfigDigest=b,buildTrigger='workflow_dispatch',runInvocationURI=uri+'/actions/runs/123/attempts/1',subjectAlternativeName=signer)
        data=[{'verificationResult':{'signature':{'certificate':cert},'statement':{'_type':'https://in-toto.io/Statement/v1','predicateType':g.PREDICATE,'subject':[{'name':g.SUBJECT,'digest':{'sha256':g.digest()}}],'predicate':self.pred},'verifiedTimestamps':[{'type':'Tlog','timestamp':'2026-12-24T05:30:00Z'}]}}]
        start,end=g.utc('2026-12-24T05:29:00Z'),g.utc('2026-12-24T05:31:00Z')
        self.assertTrue(g.check_verified(data,self.pred,b,run,start,end))
        for field in ('predicate','subject'):
            x=deepcopy(data);x[0]['verificationResult']['statement'][field]={}
            with self.assertRaises(e.Hold):g.check_verified(x,self.pred,b,run,start,end)
        x=deepcopy(data);x[0]['verificationResult']['verifiedTimestamps']=[]
        with self.assertRaises(e.Hold):g.check_verified(x,self.pred,b,run,start,end)
    def test_default_off_no_writer_no_scanner(self):
        w=(Path(__file__).resolve().parents[2]/'.github/workflows/alfa-candidate-genesis-attest.yml').read_text()
        self.assertIn('default: false',w);self.assertNotIn('schedule:',w);self.assertNotIn('workflow_run:',w)
        self.assertNotIn('permission-contents: write',w);self.assertNotIn('contents: write',w)
        self.assertNotIn('scan_once',w);self.assertNotIn('PRIVATE_REF_TOKEN',w)
        self.assertEqual(w.count('attestations: write'),1)
        self.assertIn('vars.ALFA_CANDIDATE_GENESIS_RUN_NUMBER',w)
        self.assertIn('vars.ALFA_CANDIDATE_GENESIS_WORKFLOW_ID',w)
        self.assertIn('vars.ALFA_CANDIDATE_GENESIS_APPROVED_BUILD',w)
        self.assertIn('needs.reader.outputs.permit_build == github.sha',w)
        self.assertIn('predicate: ${{ needs.reader.outputs.predicate }}',w)
if __name__=='__main__':unittest.main()
