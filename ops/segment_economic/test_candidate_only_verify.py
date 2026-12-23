import copy,json,unittest
from pathlib import Path
from unittest.mock import patch
import candidate_only_verify as v,candidate_only_entrypoint as ce,candidate_only_pilot as p,candidate_only_host as h,economic_source as e
from test_candidate_only_pilot import fixture
from test_candidate_only_entrypoint import raw_pin
ROOT='1'*40;TREE='2'*40;MEM='3'*40;HEAD='9'*40
def source_fixture():
    pin,f,s,g=fixture();now=200
    symbols=[f'S{i}_USDT' for i in range(7)]
    public=dict(main_status='OK',alfa_runtime={'mode':'PAPER','instance':'87ce9395a35a493788c238a09162ebd1'},health={'run_id':'42','run_attempt':'1'},updated_ts=now,main_summary={'decision_audit':{}},instruments=[{'symbol':x} for x in symbols])
    raw=e.raw(public);d=e.only_safely(f.sealed_bytes)
    d.update(kind=e.KIND,profile_sha256=e.runtime_profile(),public_state_sha256=e.digest(raw),frame=[{'updated_ts':now},{x:{} for x in symbols},{}])
    d['decisions'].update(ordinary_run=42,primary_state_semantic_sha256=e.digest(raw),main_observer_sha256=e.digest(e.raw({})))
    s.update(ref=e.SOURCE,run_attempt=1,run_completed_success=False,persisted_exact_commit=True,job=123,git_blob=v.a.git_blob(raw),memory_blob=MEM,bytes_sha256=e.digest(raw))
    f=e.VerifiedFrame(e.encoded(d),e.digest(e.encoded(s)),False)
    run=dict(id=42,event='workflow_dispatch',run_attempt=1,head_sha=pin.build,head_branch='main',path='.github/workflows/alfa-paper.yml',repository={'id':1503999681},head_repository={'id':1503999681},status='completed',conclusion='success',actor={'id':286479969},triggering_actor={'id':286479969})
    job=dict(id=123,name='paper',run_id=42,run_attempt=1,head_sha=pin.build,status='completed',conclusion='success',steps=[{'name':'Persist only after a successful, explicitly requested cycle','status':'completed','conclusion':'success'}])
    commit=dict(sha=s['commit'],parents=[{'sha':s['parent']}],tree={'sha':ROOT})
    rec=dict(source=s,ordinary_native_stage=d,stage_sha256=e.digest(f.sealed_bytes))
    return pin,f,s,g,raw,run,job,commit,rec
def env(pin):
    return dict(GITHUB_ACTIONS='true',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_RUN_ATTEMPT='1',GITHUB_ACTOR_ID='286479969',GITHUB_ACTOR='owner',GITHUB_TRIGGERING_ACTOR='owner',
        GITHUB_REPOSITORY=e.REPO,GITHUB_REPOSITORY_ID='1503999681',GITHUB_REF=e.MAIN,GITHUB_WORKFLOW_REF=e.REPO+'/.github/workflows/alfa-private-economic.yml@'+e.MAIN,
        CANDIDATE_VERIFY_REVIEWED_BUILD=pin.build,GITHUB_SHA=pin.build,GITHUB_WORKFLOW_SHA=pin.build,CANDIDATE_VERIFY_ONLY='true',
        ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID='42',ALFA_CANDIDATE_ONLY_PINS=raw_pin(pin),ALFA_SEGMENT_EPOCH_PINS='fixture',WITNESS_INSTALLATION_ID=str(pin.installation_id),PUBLIC_SOURCE_READ_TOKEN='public',PRIVATE_WITNESS_TOKEN='private')
class Tests(unittest.TestCase):
    def test_completed_original_source_and_owner_no_resign(self):
        pin,f,s,g,raw,run,job,commit,rec=source_fixture()
        def get(path,_):return run if '/runs/' in path else job if '/jobs/' in path else commit
        got,source=v.completed_source(pin,rec,{},get=get,read_state=lambda *args:raw)
        self.assertEqual(got.sealed_bytes,f.sealed_bytes);self.assertEqual(source,s)
        for bad in ({'actor':{'id':1}},{'status':'in_progress'},{'head_sha':'a'*40}):
            other={**run,**bad}
            with self.assertRaises(e.Hold):v.completed_source(pin,rec,{},get=lambda path,_:other if '/runs/' in path else job if '/jobs/' in path else commit,read_state=lambda *args:raw)
        other=copy.deepcopy(rec);other['stage_sha256']='4'*64
        with self.assertRaises(e.Hold):v.completed_source(pin,other,{},get=get,read_state=lambda *args:raw)
    def test_public_tree_state_and_memory_oid_match(self):
        pin,f,s,g,raw,run,job,commit,rec=source_fixture()
        def tree(url,headers):
            return {'sha':ROOT,'truncated':False,'tree':[{'path':'state','type':'tree','mode':'040000','sha':TREE}]} if url.endswith(ROOT) else {'sha':TREE,'truncated':False,'tree':[{'path':v.src.STATE,'type':'blob','mode':'100644','sha':s['git_blob']},{'path':v.src.MEMORY,'type':'blob','mode':'100644','sha':MEM}]}
        self.assertEqual(v.raw_state(s,{'PUBLIC_SOURCE_READ_TOKEN':'read'},commit,fetch=tree,raw_get=lambda url:raw),raw)
        with self.assertRaises(e.Hold):v.raw_state({**s,'memory_blob':'4'*40},{'PUBLIC_SOURCE_READ_TOKEN':'read'},commit,fetch=tree,raw_get=lambda url:raw)
    def test_exact_candidate_private_readback_ack_and_wrong_ack(self):
        pin,f,s,g,raw,run,job,commit,rec=source_fixture();q=p.plan(pin,f,s,g,approved_commitment=pin.commitment(),verified_owner_id=h.OWNER)
        digest=e.h([p.VERSION,q.pin_commitment,HEAD,q.manifest_sha256]);en={**env(pin),'ALFA_CANDIDATE_ONLY_ACK':digest}
        class Reader:
            def commit_info(self,head):return pin.old_head,[dict(filename=k,sha=v.a.git_blob(b),status='added') for k,b in q.files.items()]
            def _read_checked_leaf(self,head,k,allow):return v.a.git_blob(q.files[k]),q.files[k]
        def ref(base,name,token):
            if base==h.PUB:return pin.build
            return HEAD if name==pin.ref() else pin.old_head
        old=lambda:h.OldReadback(pin.old_head,pin.old_control,pin.old_source,pin.old_clock,pin.old_lifetime,pin.old_seal,67,(20,40,60))
        with patch.object(ce,'tag_policy'),patch.object(v.ep.sink.f,'exact_config',return_value={'installation_id':pin.installation_id,'bot_id':pin.actor_id}),patch.object(ce,'old_reader',return_value=(Reader(),old)),patch.object(v,'ref',side_effect=ref),patch.object(v,'completed_source',return_value=(f,s)),patch.object(v.ep,'firstgap',return_value=g):
            self.assertEqual(v.verify(en),'PRIVATE_CANDIDATE_SOURCE_ONLY_CONFIRMED_READ_ONLY')
            with self.assertRaises(e.Hold):v.verify({**en,'ALFA_CANDIDATE_ONLY_ACK':'4'*64})
    def test_readonly_lane_and_workflow_exclusion(self):
        pin,*_=fixture();en=env(pin);v.verify_lane(en)
        for x in ({'PRIVATE_REF_TOKEN':'writer'},{'GITHUB_ACTOR_ID':'1'},{'GITHUB_RUN_ATTEMPT':'2'},{'GITHUB_SHA':'a'*40}):
            with self.assertRaises(e.Hold):v.verify_lane({**en,**x})
        w=(Path(__file__).resolve().parents[2]/'.github/workflows/alfa-private-economic.yml').read_text()
        self.assertIn('candidate_only_verify:\n        type: boolean\n        default: false',w)
        self.assertIn('if: ${{ !inputs.candidate_only_verify }}',w)
        self.assertIn('if: ${{ inputs.candidate_only_verify }}',w)
        self.assertNotIn('contents: write',w);self.assertNotIn('permission-contents: write',w);self.assertNotIn('PRIVATE_REF_TOKEN:',w)
        self.assertNotIn('scan_once',w)
if __name__=='__main__':unittest.main()
