"""Targeted regressions for late authority races and terminal writer HOLD."""
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_bounded_write as w
from test_candidate_bounded_pilot import scenario,NOW
from test_candidate_bounded_reader import log,rawjob,TOKEN

def witness_fixture():
    a=scenario(1);x=a[4][0];source=x['source_listing'][0];v=x['verifier'];current=a[2][0];plan=p.plan(*a)
    proof={source['id']:(v,x['job'],x['log'])}
    witness=dict(start=a[3]['reader']['updated'],source_listing=[source,current],verifier_listing=[v],
                 sources=[source],current=current,verified=proof)
    class Public:
        def listing(self,wf,start):return witness['source_listing'] if wf==p.WORKFLOW else witness['verifier_listing']
        def checked_number(self,rows,number):return [row for row in rows if row['number']==number]
        def verifier(self,row,step):return x['job'],x['log'],r.ack_from_log(log(x['log']))[1]
    return a[0],plan,witness,Public()

class Test(unittest.TestCase):
    def test_pre_reservation_exact_ack_reread(self):
        permit,plan,witness,public=witness_fixture()
        r.revalidate_witness(public,permit,plan,witness)
        x=witness['verified'][100]
        original=public.verifier
        public.verifier=lambda row,step:(x[1],x[2]+' ',original(row,step)[2])
        with self.assertRaises(p.Hold):r.revalidate_witness(public,permit,plan,witness)
    def test_post_plan_list_drift(self):
        permit,plan,witness,public=witness_fixture()
        original=public.listing
        public.listing=lambda wf,start:original(wf,start)+([{**witness['verifier_listing'][0],'id':999}] if wf!=p.WORKFLOW else [])
        with self.assertRaises(p.Hold):r.revalidate_witness(public,permit,plan,witness)
    def test_writer_success_and_exact_marker(self):
        source=dict(job=555,run=100,build='e'*40)
        job=dict(id=555,run_id=100,attempt=1,build=source['build'],name='paper',status='completed',
                 conclusion='success',started=NOW-20,completed=NOW-5,
                 steps=[dict(name=r.WRITER_STEP,status='completed',conclusion='success')])
        result=log(r.WRITER_MARKER,NOW-10)
        def http(url,headers,limit):
            if url.startswith(r.API):return 302,{'Location':'https://fixture.actions.githubusercontent.com/log'},b''
            return 200,{},result.encode()
        public=r.Public(TOKEN,lambda *args,**kw:rawjob(job),http=http)
        public.writer_completed(source)
        result=log(r.WRITER_MARKER,NOW-10)*2
        with self.assertRaises(p.Hold):public.writer_completed(source)
        result=log(r.WRITER_MARKER,NOW-10);job['steps'][0]['conclusion']='failure'
        with self.assertRaises(p.Hold):public.writer_completed(source)
    def test_workflow_terminal_and_pre_mint_gate(self):
        base=Path(__file__).resolve().parents[2]/'.github/workflows'
        source=(base/'alfa-paper.yml').read_text()
        bounded=source.split('Attach one private candidate-only receipt',1)[1].split('Prepare hash-only receipt',1)[0]
        self.assertIn("continue-on-error: ${{ vars.ALFA_CANDIDATE_BOUNDED_MODE != 'true' }}",bounded)
        verifier=(base/'alfa-candidate-bounded-verify.yml').read_text()
        job_guard=verifier.split('runs-on:',1)[0]
        self.assertNotIn('vars.ALFA_CANDIDATE_BOUNDED_MODE',job_guard)
        self.assertLess(verifier.index('candidate_bounded_verify.py preflight'),verifier.index('actions/create-github-app-token'))
if __name__=='__main__':unittest.main()
