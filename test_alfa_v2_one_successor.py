"""Generated provider/ledger fixtures only. No network, actual run or market."""
from copy import deepcopy
import base64,hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from ops import alfa_v2_one_successor as v
from ops import alfa_v2_ordinary_proof as op
from ops import alfa_persist_receipt as base
import alfa_native_dna_ab_v2_scope as old
import alfa_native_dna_ab_source as src

BUILD='a'*40
ANCHOR='1'*40
CHILD='2'*40
ANCHOR_NO=3776
OWNER_NO=3777
RUN_ID=990077
NOW=1800000000000
FINGERPRINT=dict(version=op.FINGERPRINT,sha256='a'*64,actual_flat=True,slots=7,open_count=0,closure_registry_sha256='b'*64)
HISTORY=dict(decision_count=12,head_sha256=old.OLD_HEAD,failure_head_sha256=old.FAILURE_HEAD,
    retained_v1_delta_sha256=old.V1_DELTA,historical_terminal_count=12,paired_complete=0,live_nonfatal_refusal_sha256=None)

def run(number,build=BUILD,rid=None,status='completed'):
    rid=number+900000 if rid is None else rid
    return dict(id=rid,run_number=number,name='ALFA PAPER market cycle',path=base.WORKFLOW,event='workflow_dispatch',
        head_sha=build,head_branch='main',status=status,conclusion='success' if status=='completed' else None,
        run_attempt=1,repository=dict(id=base.REPO_ID,full_name=base.REPO,private=False),head_repository=dict(id=base.REPO_ID),
        actor=dict(id=int(base.OWNER_ID)),triggering_actor=dict(id=int(base.OWNER_ID)))
def rproof(run):return v.run_proof(run)
def receipt(run,runtime,parent,blob='3'*40):
    return dict(version='ALFA_PERSIST_RECEIPT_V1',repository_id=base.REPO_ID,run_id=run['id'],
        run_attempt=1,workflow=base.WORKFLOW,build_sha=run['head_sha'],runtime_sha=runtime,
        runtime_parent=parent,runtime_tree='4'*40,state_blob=blob,memory_blob='5'*40,
        updated_ts=(1798199059099 if run['run_number']==3774 else (1798199059098 if run['run_number']==3775 else NOW+run['run_number'])))
def fixture_meta(r):
    return dict(status='SOURCE_STORED_EPHEMERAL',code_build_sha=r['build_sha'],prior_runtime_sha=r['runtime_parent'],
        asof_ts=r['updated_ts'],frame_sha256='d'*64,prior_book_sha256='c'*64,baseline_receipt_sha256='e'*64)
def typed(run,r,fp=FINGERPRINT,hist=HISTORY):
    ordinary=dict(event='workflow_dispatch',owner_actor_id=int(base.OWNER_ID),sender_id=int(base.OWNER_ID),
        run_number=run['run_number'],run_attempt=1,protected_main=True,persist=True,bootstrap=False,
        reset=False,candidate=False,v2_requested=False,private_capture=False)
    body=dict(version=op.VERSION,source_identity=dict(run_id=r['run_id'],build_sha=r['build_sha'],runtime_parent=r['runtime_parent'],
        updated_ts=r['updated_ts']),ordinary_scope=ordinary,native_source_sha256=src.digest(fixture_meta(r)),
        protected_primary=fp,old_history=hist,prior_denied_scope_proof=op.DENIED_PROOF)
    return {**body,'proof_sha256':op.digest(body)}
def art(data,i):
    return dict(artifact_id=i,artifact_sha256=op.digest(['archive',i]),content_sha256=op.digest(data))

class FakeProvider:
    def __init__(self):
        self.runs0=[
            run(3774,op.DENIED_PROOF['build_sha'],op.DENIED_PROOF['run_id']),
            run(3775,op.DENIED_PROOF['build_sha'],v.OLD_RACE_RUN),
            run(ANCHOR_NO),run(OWNER_NO,BUILD,RUN_ID,'in_progress'),run(OWNER_NO+1)]
        self.receipts={}
        self.typed={}
        for r in self.runs0:
            n=r['run_number']
            if n==3774:rr=receipt(r,op.DENIED_PROOF['runtime_sha'],op.DENIED_PROOF['actual_prior'],op.DENIED_PROOF['state_blob'])
            elif n==3775:rr=receipt(r,op.DENIED_PROOF['actual_prior'],op.DENIED_PROOF['authorized_prior'])
            elif n==ANCHOR_NO:rr=receipt(r,ANCHOR,op.DENIED_PROOF['runtime_sha'],'6'*40)
            elif n==OWNER_NO+1:rr=receipt(r,CHILD,ANCHOR,'7'*40)
            else:continue
            self.receipts[r['id']]=rr
            if n in (ANCHOR_NO,OWNER_NO+1):self.typed[r['id']]=typed(r,rr)
        self.bad_log=False;self.bad_legacy=False
    def runs(self):return deepcopy(self.runs0)
    def jobs(self,rid):
        jid=op.DENIED_PROOF['job_id'] if rid==op.DENIED_PROOF['run_id'] else (v.OLD_RACE_JOB if rid==v.OLD_RACE_RUN else rid+1)
        return [dict(name='paper',id=jid,status='completed',conclusion='success',steps=[
            dict(name='Run exactly one PAPER cycle using public GET data',conclusion='success'),
            dict(name='Persist only after a successful, explicitly requested cycle',conclusion='success')])]
    def artifact(self,rid,name,file,build):
        if name=='alfa-paper-persist-receipt-v1':return deepcopy(self.receipts[rid]),art(self.receipts[rid],rid+10)
        raise AssertionError('unexpected artifact')
    def state_blob(self,sha):
        selected=[r for r in self.receipts.values() if r['state_blob']==sha]
        if len(selected)!=1:raise ValueError('V2_PROVIDER_ARTIFACT')
        r=selected[0];proof=self.typed[r['run_id']]
        return dict(alfa_runtime=base.IDENT,updated_ts=r['updated_ts'],health=dict(source='GITHUB_ACTIONS',status='OK',run_id=r['run_id'],run_attempt=1),
            main_summary=dict(decision_audit=dict(native_dna_ab_source=fixture_meta(r))),**{op.STATE_KEY:deepcopy(proof)},_test_history=proof['old_history'])
    def legacy_build(self,b):
        if self.bad_legacy:raise ValueError('V2_PROVIDER_LEGACY_BUILD')
        if b!=op.DENIED_PROOF['build_sha']:raise AssertionError('unknown legacy')
    def log(self,jid):
        keys={'ALFA_NATIVE_DNA_V2_REQUESTED':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'true',
            'ALFA_OWNER_SESSION_RESET_V2_APPROVED':'false','ALFA_CANDIDATE_ONLY_REQUESTED':'false',
            'ALFA_CANDIDATE_ONLY_CAPTURE':'false','ALFA_CANDIDATE_AUTO_CAPTURE':'false','ALFA_STAGED_CAPTURE':'false',
            'ALFA_AUDITED_NEW_SEGMENT_CAPTURE':'false','ALFA_SHADOW_PREPARE':'failure',v.REQUEST_FLAG:'false'}
        if self.bad_log:keys['ALFA_NATIVE_DNA_V2_REQUESTED']='true'
        return ''.join('2026-12-25T11:00:00.0000000Z   '+k+': '+val+'\n' for k,val in keys.items())

class SuccessorTests(unittest.TestCase):
    def inputs(self,api,actual=CHILD):
        anchor=api.typed[ANCHOR_NO+900000]
        permit=dict(version=v.PERMIT_VERSION,purpose=v.PURPOSE,code_build_sha=BUILD,anchor_runtime_sha=ANCHOR,
            anchor_run_number=ANCHOR_NO,expected_run_number=OWNER_NO,anchor_ordinary_proof_sha256=anchor['proof_sha256'],
            anchor_primary_fingerprint_sha256=FINGERPRINT['sha256'],max_successors=1,issued_ms=NOW-1000,
            expires_ms=NOW+100000,nonce='f'*64,old_proof=old.OLD_PROOF,prior_denied_scope_proof=op.DENIED_PROOF)
        n=ANCHOR_NO if actual==ANCHOR else OWNER_NO+1
        rr=api.receipts[n+900000]
        current={k:rr[k] for k in ('runtime_sha','runtime_parent','runtime_tree','state_blob','memory_blob','updated_ts')}
        current.update(run_id=rr['run_id'],native_source_sha256=src.digest(fixture_meta(rr)),protected_primary=FINGERPRINT,old_history=HISTORY)
        env={'GITHUB_RUN_ID':str(RUN_ID)}
        # Exact anchor mode cannot also have a completed later ordinary.
        if actual==ANCHOR:api.runs0[-1]['status']='queued';api.runs0[-1]['conclusion']=None
        return env,permit,current

    def test_exact_anchor_and_one_direct_successor_native_permit(self):
        for actual,count in ((ANCHOR,0),(CHILD,1)):
            with self.subTest(actual=actual):
                api=FakeProvider();env,p,c=self.inputs(api,actual)
                with patch.object(op,'known_history',side_effect=lambda state:state['_test_history']):
                    rec=v.resolve(env,p,api,c,NOW)
                self.assertEqual(rec['successor_count'],count)
                self.assertEqual(rec['prior_runtime_sha'],actual)
                self.assertEqual(rec['anchor_runtime_sha'],ANCHOR)
                self.assertEqual(rec['prior_denied_scope_proof'],op.DENIED_PROOF)
                self.assertTrue(rec['lineage']['no_intervening_v2'])
                self.assertEqual(rec['lineage']['verified_count'],2)
                scope=old._signed({**rec,'history_sha256':src.digest({})},'scope_sha256')
                self.assertTrue(old._permit_receipt_valid(scope,{}))
                changed=deepcopy(scope);changed['actual_parent_sha']='7'*40
                changed=old._signed({k:x for k,x in changed.items() if k!='scope_sha256'},'scope_sha256')
                if count:self.assertFalse(old._permit_receipt_valid(changed,{}))

    def test_parent_fingerprint_artifact_and_run_reject(self):
        for kind in ('parent','fingerprint','artifact','extra','lineage','legacy','log','current','anchor','history'):
            with self.subTest(kind=kind):
                api=FakeProvider();env,p,c=self.inputs(api)
                if kind=='parent':c['runtime_parent']='7'*40
                elif kind=='fingerprint':
                    cp=api.typed[OWNER_NO+1+900000];fp={**FINGERPRINT,'sha256':'7'*64}
                    api.typed[OWNER_NO+1+900000]=typed(api.runs0[-1],api.receipts[OWNER_NO+1+900000],fp)
                elif kind=='artifact':api.typed[OWNER_NO+1+900000]['proof_sha256']='7'*64
                elif kind=='extra':api.runs0.append(run(OWNER_NO+2))
                elif kind=='lineage':api.receipts[ANCHOR_NO+900000]['runtime_parent']='7'*40
                elif kind=='legacy':api.bad_legacy=True
                elif kind=='log':api.bad_log=True
                elif kind=='current':api.runs0[-2]['id']=1
                elif kind=='anchor':p['anchor_runtime_sha']='7'*40
                elif kind=='history':c['old_history']={**HISTORY,'decision_count':13}
                with patch.object(op,'known_history',side_effect=lambda state:state['_test_history']),self.assertRaises((ValueError,AssertionError)):v.resolve(env,p,api,c,NOW)

    def test_bounded_lineage_gap_and_attempt_proof(self):
        for kind in ('gap','canceled','repeat','denied'):
            with self.subTest(kind=kind):
                api=FakeProvider();env,p,c=self.inputs(api)
                if kind=='gap':api.runs0.pop(1)
                elif kind=='canceled':api.runs0[1]['conclusion']='cancelled'
                elif kind=='repeat':api.runs0.append(deepcopy(api.runs0[1]))
                elif kind=='denied':api.receipts[op.DENIED_PROOF['run_id']]['state_blob']='7'*40
                with patch.object(op,'known_history',side_effect=lambda state:state['_test_history']),self.assertRaises(ValueError):v.resolve(env,p,api,c,NOW)

    def test_provider_owner_event_exact_input_and_no_unauthorized_fatal(self):
        api=FakeProvider();_,p,_=self.inputs(api)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);path=root/'event.json'
            data=dict(repository=dict(id=base.REPO_ID,full_name=base.REPO,private=False),
                sender=dict(id=int(base.OWNER_ID)),inputs={v.INPUT:json.dumps(p),old.INPUT:'',
                    'persist':'true','bootstrap':'false','reset_session_v2':'false','candidate_only_v2':'false'})
            path.write_text(json.dumps(data))
            env={'GITHUB_EVENT_PATH':str(path),'GITHUB_REPOSITORY':base.REPO,'GITHUB_REPOSITORY_ID':str(base.REPO_ID),
                'GITHUB_ACTOR_ID':base.OWNER_ID,'GITHUB_ACTOR':'owner','GITHUB_TRIGGERING_ACTOR':'owner',
                'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                'GITHUB_WORKFLOW_REF':old.WORKFLOW,'GITHUB_SHA':BUILD,'GITHUB_WORKFLOW_SHA':BUILD,
                'GITHUB_RUN_ATTEMPT':'1','GITHUB_RUN_ID':str(RUN_ID),'GITHUB_RUN_NUMBER':str(OWNER_NO),
                'RUNNER_TEMP':str(root),src.FLAG:'true',v.REQUEST_FLAG:'true','ALFA_RESET_PRIOR_RUNTIME_SHA':CHILD}
            self.assertEqual(v.provider_owner_input(env,NOW),p)
            for key,val in [('GITHUB_RUN_NUMBER','1'),('GITHUB_ACTOR_ID','1'),('GITHUB_RUN_ATTEMPT','2'),
                            ('GITHUB_REF_PROTECTED','false'),('GITHUB_WORKFLOW_SHA','b'*40)]:
                with self.subTest(key=key),self.assertRaises(ValueError):v.provider_owner_input({**env,key:val},NOW)
            unauthorized=v.owner_context({}, {**env,'GITHUB_ACTOR_ID':'1'}, NOW)
            self.assertFalse(unauthorized['fatal']);self.assertTrue(unauthorized['unauthorized'])
            with patch.object(old,'_historical',return_value=({},[],[])):
                refused=v.owner_context({},env,NOW)
            self.assertTrue(refused['fatal'])
            self.assertEqual(refused['reason'],'V2_CONTEXT_UNAVAILABLE')
            # Exact new provider preflight context is consumed locally once;
            # no API call inside ordinary stage. Generated provider only.
            _,_,actual=self.inputs(api)
            with patch.object(op,'known_history',side_effect=lambda state:state['_test_history']):
                rec=v.resolve({'GITHUB_RUN_ID':str(RUN_ID)},p,api,actual,NOW)
            v.write_context(env,dict(mode='GENESIS',permit=old._signed(rec,'preflight_sha256')))
            with patch.object(old,'_historical',return_value=({},[],[])):
                ctx=v.owner_context({},env,NOW)
                self.assertEqual(ctx['mode'],'GENESIS')
                self.assertTrue(old._permit_receipt_valid(ctx['permit'],{}))
                self.assertEqual(ctx['permit']['prior_runtime_sha'],CHILD)
                self.assertTrue(v.owner_context({},env,NOW)['fatal'])
            self.assertFalse((root/v.DIR/v.CONTEXT).exists())


    def test_exact_provider_state_blob_hash_and_size(self):
        raw=b'{"native_v2_ordinary_proof":{"version":"fixture"}}'
        sha1=base.git_blob(raw)
        reply=dict(sha=sha1,encoding='base64',size=len(raw),content=base64.b64encode(raw).decode('ascii'))
        api=v.Provider('fixture-token')
        with patch.object(api,'get',return_value=json.dumps(reply).encode()) as call:
            self.assertEqual(api.state_blob(sha1)['native_v2_ordinary_proof']['version'],'fixture')
            call.assert_called_once_with(v.API_ROOT+'/git/blobs/'+sha1,3*1024*1024)
        for bad in ({**reply,'size':len(raw)+1},{**reply,'content':base64.b64encode(b'other').decode()},
                    {**reply,'sha':'f'*40},{**reply,'encoding':'utf-8'}):
            with patch.object(api,'get',return_value=json.dumps(bad).encode()),self.assertRaises(ValueError):
                api.state_blob(sha1)

    def test_native_flat_fingerprint_actual_generated_state(self):
        import alfa_runtime as runtime
        import mexc_paper_session_reset as reset
        import test_alfa_runtime as stock
        from test_native_dna_ab_source_replay import SourceReplayTests
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ):
            top=Path(d);SourceReplayTests().cfg(top);root=top/'alfa-private'/'.alfa-state'
            helper=stock.LedgerRecoveryRegressionTests();helper.seed(root)
            identity=json.loads((root/'identity.json').read_text());owner=identity['instance']
            event_path=top/'ordinary-event.json'
            event_path.write_text(json.dumps(dict(repository=dict(id=base.REPO_ID,full_name=base.REPO,private=False),
                sender=dict(id=int(base.OWNER_ID)),inputs={'persist':'true','bootstrap':'false','reset_session_v2':'false',
                'candidate_only_v2':'false',old.INPUT:'',v.INPUT:''})))
            os.environ.update(GITHUB_EVENT_PATH=str(event_path),GITHUB_RUN_NUMBER='5000',GITHUB_RUN_ID='5000',
                GITHUB_RUN_ATTEMPT='1',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_ACTIONS='true',
                GITHUB_REPOSITORY=base.REPO,GITHUB_REPOSITORY_ID=str(base.REPO_ID),GITHUB_ACTOR_ID=base.OWNER_ID,
                GITHUB_ACTOR='owner',GITHUB_TRIGGERING_ACTOR='owner',GITHUB_REF='refs/heads/main',
                GITHUB_REF_PROTECTED='true',GITHUB_WORKFLOW_REF=old.WORKFLOW,
                GITHUB_WORKFLOW_SHA=os.environ['GITHUB_SHA'])
            os.environ[src.FLAG]='false'
            with patch.object(reset,'RESET_INSTANCE',owner),patch.object(base,'IDENT',identity):
                runtime.run_one(root,fetcher=stock.fixture)
                os.environ['ALFA_OWNER_SESSION_RESET_V2_APPROVED']='true'
                runtime.run_one(root,fetcher=stock.fixture)
                runtime.run_one(root,fetcher=stock.fixture)
                prior=(root/'current').resolve()
                prior_state=json.loads((prior/runtime.STATE).read_text());prior_mem=json.loads((prior/runtime.MEMORY).read_text())
                os.environ[src.FLAG]='true'
                with patch.object(op,'known_history',return_value=HISTORY):
                    state=runtime.run_one(root,fetcher=stock.fixture)
                current=(root/'current').resolve();mem=json.loads((current/runtime.MEMORY).read_text())
                closure=op.local_closure_tree(root)
                fp=op.protected_fingerprint(state,mem,closure)
                self.assertTrue(fp['actual_flat']);self.assertTrue(op.sha(fp['sha256']))
                with patch.object(op,'known_history',return_value=HISTORY):
                    expected=op.make_proof(os.environ,prior_state,prior_mem,state,mem,closure)
                proof=state[op.STATE_KEY]
                self.assertEqual(proof,expected)
                self.assertEqual(proof['version'],op.VERSION)
                self.assertEqual(proof['protected_primary'],fp);self.assertTrue(proof['ordinary_scope']['persist'])
                self.assertEqual(proof['prior_denied_scope_proof'],op.DENIED_PROOF)
                self.assertNotIn('runtime_sha',proof);self.assertNotIn('state_blob',proof)
                self.assertNotIn('closed_history',json.dumps(proof))
                self.assertEqual(json.loads((current/runtime.STATE).read_text())[op.STATE_KEY],proof)
                self.assertEqual(json.loads((prior/runtime.STATE).read_text()),prior_state)
                self.assertEqual(json.loads((prior/runtime.MEMORY).read_text()),prior_mem)
                self.assertEqual(op.protected_fingerprint(prior_state,prior_mem,closure),fp)
                changed_tree=closure+b'100644 blob '+b'1'*40+b'\tclosure_events/'+b'2'*64+b'.json\0'
                self.assertNotEqual(op.protected_fingerprint(state,mem,changed_tree)['sha256'],fp['sha256'])
                bad=deepcopy(state);bad['main_summary']['reserved_usdt']=1
                with self.assertRaises(ValueError):op.protected_fingerprint(bad,mem,closure)
                # Missing native admissions is the documented zero default
                # only when both public and immutable session baseline are 0.
                bad=deepcopy(state);bad['main_summary']['admissions']=7
                with self.assertRaisesRegex(ValueError,'V2_ADMISSION_UNKNOWN'):op.protected_fingerprint(bad,mem,closure)
                with patch.object(op,'known_history',return_value=HISTORY):
                    self.assertFalse(op.try_embed(root,prior_state,prior_mem,bad,mem))
                self.assertNotIn(op.STATE_KEY,bad)
if __name__=='__main__':unittest.main()
