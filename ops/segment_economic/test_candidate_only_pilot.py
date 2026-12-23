import unittest,copy
from types import MappingProxyType
from dataclasses import replace
from unittest.mock import patch
import candidate_only_pilot as c
import economic_source as e
B='b'*40;HEAD='c'*40;PARENT='d'*40
def pin():return c.Pin(c.BASELINE,'a'*40,c.OLD_SOURCE,100,(10,70),'1'*64,B,42,'2'*64,1000,c.PRIVATE_REPO_ID,43,42)
def fixture():
    p=pin();ident=dict(repo_id=1503999681,repo=e.REPO,ref=e.MAIN,workflow=e.REPO+'/.github/workflows/alfa-paper.yml@'+e.MAIN,build=B,run=42,attempt=1)
    src=dict(repo_id=1503999681,build=B,run=42,commit=HEAD,parent=PARENT,lifetime=[10,73])
    stage=e.encoded(dict(ident=ident,ts=200,decisions={'version':'ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2','candidate_receipts':{'version':'ALFA_PRIVATE_CANDIDATE_RECEIPTS_V2','status':'OBSERVED','rows':[]},'targets':[],'asof_ts':200}))
    frame=e.VerifiedFrame(stage,e.digest(e.encoded(src)),False)
    gap=dict(direct_compare_verified=True,base=p.old_source,merge_base=p.old_source,head=PARENT,ahead=2,behind=0,receipt_sha256=e.h([p.old_source,PARENT,p.old_source,2,0]))
    return p,frame,src,gap
class Tests(unittest.TestCase):
    def proposal(self):
        p,f,s,g=fixture()
        with patch.object(c,'validate_stage_v2') as verify:
            q=c.plan(p,f,s,g,approved_commitment=p.commitment(),verified_owner_id=286479969);verify.assert_called_once()
        return p,q
    def test_only_source_files_no_financial_advance(self):
        p,q=self.proposal();self.assertEqual(len(q.files),2);self.assertTrue(all(k.startswith(c.PREFIX) for k in q.files))
        rec=c.a.unzip(next(b for k,b in q.files.items() if k.endswith('.gz')),c.a.MAX_RECEIPT)
        self.assertEqual(rec['gap']['status'],'UNKNOWN_NOT_BACKFILLED');self.assertEqual(rec['gap']['sources_between'],2)
        self.assertIsNone(rec['financial_results']);self.assertIsNone(rec['model_executions'])
        self.assertNotIn('target10/',str(list(q.files)))
    def test_exact_single_branch_preconditions(self):
        p,q=self.proposal();_,f,s,g=fixture();kw=dict(frame=f,source=s,ancestry=g,protected_commitment=p.commitment(),verified_owner_id=286479969,now_unix=500,reservation_attempted=False,old_ref=p.old_head,branch_head=p.old_head,tags=dict.fromkeys(q.tags),namespace_absent=True)
        self.assertTrue(c.before(p,q,**kw))
        for change in ({'branch_head':HEAD},{'old_ref':HEAD},{'tags':dict.fromkeys(q.tags,p.old_head)},{'namespace_absent':False},{'protected_commitment':'4'*64},{'verified_owner_id':1},{'now_unix':1000},{'reservation_attempted':True}):
            with self.assertRaises(e.Hold):c.before(p,q,**{**kw,**change})
    def test_exact_readback_and_no_reappend(self):
        p,q=self.proposal();_,f,s,g=fixture();kw=dict(frame=f,source=s,ancestry=g,protected_commitment=p.commitment(),verified_owner_id=286479969,reservation_attempted=True,old_ref=p.old_head,branch_head=HEAD,tags=dict.fromkeys(q.tags,p.old_head),commit_parent=p.old_head,actual_files=dict(q.files),old_tree_unchanged=True)
        self.assertEqual(c.classify_readback(p,q,**kw)[0],'SOURCE_ONLY_PRIVATE_READBACK_PASS')
        for change in ({'branch_head':p.old_head},{'tags':dict.fromkeys(q.tags)},{'commit_parent':PARENT},{'actual_files':{}},{'old_tree_unchanged':False}):
            with self.assertRaises(e.Hold):c.classify_readback(p,q,**{**kw,**change})
    def test_forged_proposal_payload_or_control_is_not_authority(self):
        p,q=self.proposal();_,f,s,g=fixture()
        before=dict(frame=f,source=s,ancestry=g,protected_commitment=p.commitment(),verified_owner_id=286479969,now_unix=500,reservation_attempted=False,old_ref=p.old_head,branch_head=p.old_head,tags=dict.fromkeys(q.tags),namespace_absent=True)
        read=dict(frame=f,source=s,ancestry=g,protected_commitment=p.commitment(),verified_owner_id=286479969,reservation_attempted=True,old_ref=p.old_head,branch_head=HEAD,tags=dict.fromkeys(q.tags,p.old_head),commit_parent=p.old_head,old_tree_unchanged=True)
        altered=dict(q.files);ctrl=next(k for k in altered if k.endswith('control.json'));altered[ctrl]=b'{}'
        for forged in (replace(q,files=MappingProxyType({'unrelated/path':b'x'}),manifest_sha256='0'*64),replace(q,files=MappingProxyType(altered)),replace(q,manifest_sha256='0'*64)):
            with self.assertRaises(e.Hold):c.before(p,forged,**before)
            with self.assertRaises(e.Hold):c.classify_readback(p,forged,actual_files=dict(forged.files),**read)
    def test_nonce_reservation_shared_across_owner_runs(self):
        p,q=self.proposal();_,f,s,g=fixture()
        p2=replace(p,run=43);self.assertEqual(p.commitment(),p2.commitment());self.assertEqual(p.ref(),p2.ref())
        d=e.only_safely(f.sealed_bytes);d['ident']['run']=43
        s2={**s,'run':43};f2=e.VerifiedFrame(e.encoded(d),e.digest(e.encoded(s2)),False)
        q2=c.plan(p2,f2,s2,g,approved_commitment=p.commitment(),verified_owner_id=286479969)
        self.assertEqual(q.tags[0],q2.tags[0]);self.assertNotEqual(q.tags[1],q2.tags[1])
        self.assertNotEqual(q.manifest_sha256,q2.manifest_sha256)
        for attempted,tags in ((False,{q2.tags[0]:p.old_head,q2.tags[1]:None}),(True,dict.fromkeys(q2.tags))):
            with self.assertRaises(e.Hold):c.before(p2,q2,frame=f2,source=s2,ancestry=g,protected_commitment=p.commitment(),verified_owner_id=286479969,now_unix=500,reservation_attempted=attempted,old_ref=p.old_head,branch_head=p.old_head,tags=tags,namespace_absent=True)
        self.assertNotEqual(p.commitment(),replace(p,build='a'*40).commitment())
        self.assertNotEqual(p.commitment(),replace(p,expires_unix=1001).commitment())
        self.assertNotEqual(p.commitment(),replace(p,installation_id=44).commitment())
        self.assertNotEqual(p.commitment(),replace(p,actor_id=44).commitment())
    def test_gap_run_and_signed_stage_binding(self):
        p,f,s,g=fixture()
        with patch.object(c,'validate_stage_v2'):
            for x in ({'ahead':1},{'behind':1},{'merge_base':HEAD},{'receipt_sha256':'wrong'},{'receipt_sha256':'3'*64}):
                with self.assertRaises(e.Hold):c.plan(p,f,s,{**g,**x},approved_commitment=p.commitment(),verified_owner_id=286479969)
            with self.assertRaises(e.Hold):c.plan(p,f,{**s,'run':43},g,approved_commitment=p.commitment(),verified_owner_id=286479969)
if __name__=='__main__':unittest.main()
