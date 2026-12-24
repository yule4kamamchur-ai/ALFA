"""Focused in-process immutable stage proof and exact deadline diagnostics.
No provider IO, no real credentials, no live mutation.
"""
import contextlib,io,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_staged_source as st
import candidate_staged_delivery as d
from test_candidate_staged_source import Git
from test_staged_current_job import stage_fixture
from test_candidate_bounded_integration import H

class Test(unittest.TestCase):
    def prepared(self):
        f=stage_fixture(0)[0];g=Git();origin=f['genesis']['tip'];scope=f['digest'];store=d.StageProofStore()
        refs={};items=[];rows=[];calls=[]
        env={'PUBLIC_SOURCE_READ_TOKEN':'fixture-pub','PRIVATE_WITNESS_TOKEN':'fixture-read'}
        def read_ref(base,ref,token):calls.append((base,ref));return refs[(base,ref)]
        cv=NS(ref=read_ref)
        with patch.object(st,'validate_stage_v2',return_value=None):
            for i in range(3):
                _,live,now,source,frame,state,memory,_=stage_fixture(i)
                m,files=st.build_stage(f['permit'],scope,live,frame,source,state,memory,now)
                head=('%x'%(i+5))*40;g.add(head,origin['head'],files)
                row=f['stages'][i];src=row['source'];sealer=row['sealer_run']
                pub,priv,ref=st.stage_refs(scope,i+2,src['number'])
                refs.update({(H.PUB,pub):f['permit']['build'],(H.PRIVATE,priv):origin['head'],(H.PRIVATE,ref):head})
                item=d.stage_private(cv,H,env,g,origin,f['permit'],scope,src,sealer,f['now'],proofs=store)
                items.append(item)
                rows.append(dict(head=head,stage_parent=origin['head'],source=src,sealer_run=sealer,
                                 manifest=item[7],manifest_digest=item[9],seal_commitment=item[10]))
        return f,g,origin,scope,store,refs,items,rows,calls,env,cv

    def test_only_complete_witness_enables_immutable_reuse_with_exact_fresh_refs(self):
        f,g,origin,scope,store,refs,items,rows,calls,env,cv=self.prepared()
        with self.assertRaises(p.Hold):store.reuse(scope,2,items[0][6],origin['head'],items[0][0],items[0][1])
        with self.assertRaises(p.Hold):store.seal(dict(digest=scope,stages=rows[:2]))
        store.seal(dict(digest=scope,stages=rows))
        before=len(calls);first=items[0]
        # Immutable proof was read fully once. No reread/decompress;
        # all three mutable refs are still fetched again on reuse.
        with patch.object(st,'read_stage',side_effect=AssertionError('must not fetch immutable bytes again')) as immutable:
            again=d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            self.assertEqual(again,first);self.assertFalse(immutable.called)
            self.assertEqual(len(calls)-before,3)
            pub,priv,ref=st.stage_refs(scope,2,first[0]['number'])
            refs[H.PRIVATE,ref]='f'*40
            with self.assertRaises(p.Hold):d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            refs[H.PRIVATE,ref]=first[6]
            changed=dict(first[0],updated=first[0]['updated']+1)
            with self.assertRaises(p.Hold):d.stage_private(cv,H,env,g,origin,f['permit'],scope,changed,first[1],f['now'],proofs=store)
            self.assertFalse(immutable.called)

    def test_immutable_tamper_and_explicit_deadline_guards_no_fallback(self):
        f,g,origin,scope,store,refs,items,rows,calls,env,cv=self.prepared()
        store.seal(dict(digest=scope,stages=rows));first=items[0]
        with patch.object(st,'read_stage',side_effect=AssertionError('no retry or fallback')) as immutable:
            got=d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            got[8]['model_executions']='caller-change' # not shared cached object
            self.assertEqual(d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store),first)
            prior=store._rows[2]['receipt_bytes'];store._rows[2]['receipt_bytes']=b'tamper'
            with self.assertRaises(p.Hold):d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            store._rows[2]['receipt_bytes']=prior
            store._rows[2]['receipt']['model_executions']='changed-cache'
            with self.assertRaises(p.Hold):d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            g.clock=lambda:g.deadline;out=io.StringIO()
            with contextlib.redirect_stdout(out),self.assertRaises(p.Hold):
                d.stage_private(cv,H,env,g,origin,f['permit'],scope,first[0],first[1],f['now'],proofs=store)
            self.assertEqual(out.getvalue().strip(),'STAGED_DELIVERY_GUARD READER_DEADLINE_EXPIRED')
            self.assertFalse(immutable.called)
        out=io.StringIO()
        with contextlib.redirect_stdout(out),self.assertRaises(p.Hold):d.delivery_deadline(NS(clock=lambda:65,deadline=65),'HOST')
        self.assertEqual(out.getvalue().strip(),'STAGED_DELIVERY_GUARD HOST_DEADLINE_EXPIRED')

if __name__=='__main__':unittest.main()
