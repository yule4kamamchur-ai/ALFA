"""Regression on storage rotation, private scope and independent read-only after three; fixture operations only."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import hashlib,json,os
from pathlib import Path
import economic_archive as A,economic_source as E,entrypoint as ep,github_economic_sink as S
from test_receiver import Host,next_step,P,testsources
class Archive(TestCase):
 def test_rotation_twenty_forty_fortyone_recovery_and_old_corruption(self):
    from alfa_target10_shadow import new_ledger
    idx=A.zeros();store={};segment='e'*64
    for i in range(1,42):
        src=('%040x'%i);t=i*120000;full={'kind':E.RCPT,'ordinal':i,'source':src,'run':i,'asof_ts':t,'segment':segment}
        # Fake only the economic outcome, not the archive implementation. Actual market fills not tested here.
        full['abc']=new_ledger()
        full['abc'].update(last_ts=t,receipts=[dict(asof_ts=j*120000,previous_ts=(j-1)*120000 if j>1 else None) for j in range(1,i+1)])
        for b in full['abc']['books'].values():b.update(cycles=i,last_run_ts=t,started_ts=120000,_v168_asof=t,_v167_slots={'stub_for_archive_only':True})
        rows={'source':{'commit':src,'run':i},'clock':t,'ordinal':i,'segment':segment}
        updates,c=A.append(idx,full,rows);idx=c['private_journal']
        for k,b in updates.items():
            if k!=A.STATE:self.assertNotIn(k,store)
            store[k]=b
        self.assertEqual(len(idx['archives']),i//20);self.assertEqual(len(idx['hot']),i%20)
        self.assertEqual(A.restore(store[A.STATE],E.digest(store[A.STATE]))['private_journal'],idx)
    def rd(path,oid):
        b=store[path]
        if A.git_blob(b)!=oid:raise E.Hold('HOLD_HASH')
        return b
    self.assertEqual([[r['ordinal'] for r in A.reconstruct_archive(desc,segment,rd)] for desc in idx['archives']],[list(range(1,21)),list(range(21,41))])
    path=next(k for k in store if '/records/000000001-' in k);old=store[path];store[path]=old[:-1]+bytes([old[-1]^1])
    with self.assertRaises(E.Hold):A.reconstruct_archive(idx['archives'][0],segment,rd)
 def test_fixed_workflow_boundary(self):
    wf=(Path(__file__).resolve().parents[2]/'.github/workflows/alfa-paper.yml').read_text()
    self.assertEqual(wf.count('ops/segment_economic/scan_once.py'),1)
    self.assertNotIn('workflow_run:',wf);self.assertNotIn('schedule:',wf)
    self.assertGreater(wf.index('ops/segment_economic/entrypoint.py publish'),wf.index('id: paper_persist'))
    self.assertEqual(wf.count('ALFA_ECONOMIC_GENESIS:'),1)
    self.assertIn('env -u ACTIONS_ID_TOKEN_REQUEST_TOKEN -u ACTIONS_ID_TOKEN_REQUEST_URL python3 -I -B ops/segment_economic/scan_once.py',wf)
    self.assertNotIn('upload-artifact',wf)
    self.assertIn("inputs.persist && !(github.run_attempt == 1",wf.split('id: shadow_prepare')[1].split('continue-on-error')[0])
    self.assertIn("inputs.persist && !(github.run_attempt == 1",wf.split('name: Persist private A/B/C checkpoint after public persist')[1].split('continue-on-error')[0])
 def test_expired_first_authorization_never_dispatches_or_blocks_readonly_archive_identity(self):
    from test_alfa_private_segment_first import Wire
    import time
    x=Wire();cfg=S.f.exact_config(S.f.encode(x.cfg).decode())
    S.f.owner_gate(x.e,cfg,lambda:cfg['expires_unix']-1)
    with self.assertRaises(S.f.Hold):S.f.owner_gate(x.e,cfg,lambda:cfg['expires_unix']+1)
    x.execute();g=Host().provider('readonly');self.assertIsNotNone(g.initial)
    # The economic path has no FIRST owner_gate/send, and requires distinct current approved main/mode/genesis.
    env={'ALFA_ECONOMIC_APPROVED_BUILD':'1'*40,'GITHUB_SHA':'1'*40,'GITHUB_WORKFLOW_SHA':'1'*40,'ALFA_ECONOMIC_GENESIS':'2'*40,
         'GITHUB_ACTOR_ID':'286479969','GITHUB_ACTOR':'owner','GITHUB_TRIGGERING_ACTOR':'owner','GITHUB_REF':E.MAIN,'GITHUB_REF_PROTECTED':'true','GITHUB_REPOSITORY':E.REPO,
         'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_RUN_ATTEMPT':'1','GITHUB_EVENT_NAME':'workflow_dispatch','ALFA_SHADOW_ECONOMIC_MODE':'PILOT_3'}
    self.assertEqual(ep.get_approved(env),('1'*40,'2'*40))
    for k,v in [('ALFA_ECONOMIC_APPROVED_BUILD','3'*40),('ALFA_SHADOW_ECONOMIC_MODE','off'),('GITHUB_ACTOR_ID','other'),('ALFA_ECONOMIC_GENESIS','')]:
        with self.subTest(k=k),self.assertRaises(E.Hold):ep.get_approved({**env,k:v})

 def test_closed_mutation_lanes_and_fresh_last_three(self):
    w=Host();events=testsources()
    g=w.provider();cp,changes,full,v,_=next_step(g,events[0])
    fake=P.Step(cp.record.n+1,cp.head,cp.record.seal(g.s),full['source_identity'],full['source'],E.digest(v.sealed_bytes),cp.data_digest,'e'*64)
    g.fresh=fake
    with self.assertRaises(E.Hold):g.post('witness',S.BASE+'/issues',{'body':'other'},g.r,201)
    with self.assertRaises(E.Hold):g.post('tag-0',S.BASE+'/git/refs',{'ref':S.NEW,'sha':cp.head},g.w,201)
    self.assertEqual(w.posts,[])
    for t in events:
        g=w.provider();cp,changes,full,v,_=next_step(g,t);g.deliver(cp,changes,full,v)
    before=list(w.posts);seen=[]
    parents={events[i][2]['commit']:events[i-1][2]['commit'] for i in range(1,3)}
    with patch.object(ep,'connect',return_value=w.provider('readonly')),patch.object(ep,'confirm',side_effect=lambda pr,env:seen.append(pr['run'])),patch.object(ep,'public_get',side_effect=lambda path,env:{'parents':[{'sha':parents[path.rsplit('/',1)[1]]}]}):
        self.assertEqual(ep.verify({}),'PRIVATE_NORMAL_MODEL_SOURCE_CONFIRMED_READ_ONLY')
    self.assertEqual(seen,[713,712,711]);self.assertEqual(w.posts,before)
