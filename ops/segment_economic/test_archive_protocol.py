"""Regression on storage rotation, private scope and independent read-only after three; fixture operations only."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
import hashlib,json,os
from pathlib import Path
import economic_archive as A,economic_source as E,entrypoint as ep,github_economic_sink as S
from test_receiver import Host,next_step,P,testsources
PUBLIC_HASH_RECEIPT_STEPS = '      - name: Prepare hash-only receipt for exact successful public persist\n        id: target10_persist_receipt\n        if: ${{ success() && !inputs.candidate_only_v2 && inputs.persist && inputs.bootstrap == false && github.run_attempt == 1 && github.actor_id == \'286479969\' && github.triggering_actor == github.actor && github.ref_protected && vars.ALFA_PUBLISH_PERSIST_RECEIPT == \'true\' && steps.paper_persist.outcome == \'success\' }}\n        continue-on-error: true\n        env:\n          ACTUAL_PUBLIC_PERSIST_OUTCOME: ${{ steps.paper_persist.outcome }}\n          ALFA_ATTEST_RECEIPT_ENABLED: ${{ vars.ALFA_ATTEST_RECEIPT_ENABLED }}\n          ALFA_APPROVED_ATTESTATION_BUILD: ${{ vars.ALFA_APPROVED_ATTESTATION_BUILD }}\n          ALFA_APPROVED_ATTESTATION_RUN_ID: ${{ vars.ALFA_APPROVED_ATTESTATION_RUN_ID }}\n        run: env -u ACTIONS_ID_TOKEN_REQUEST_TOKEN -u ACTIONS_ID_TOKEN_REQUEST_URL python3 -I -B ops/alfa_persist_receipt.py\n      - name: Upload public provenance hashes only (not market or ledger data)\n        if: ${{ success() && steps.target10_persist_receipt.outcome == \'success\' }}\n        continue-on-error: true\n        uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2\n        with:\n          name: alfa-paper-persist-receipt-v1\n          path: \'${{ runner.temp }}/alfa-persist-receipt-v1/receipt.json\'\n          if-no-files-found: error\n          retention-days: 3\n          overwrite: false\n          include-hidden-files: false\n\n  public_receipt_attestation:\n    needs: paper\n    if: >-\n      needs.paper.result == \'success\' && github.repository == \'yule4kamamchur-ai/ALFA\' &&\n      github.repository_id == \'1503999681\' && github.ref == \'refs/heads/main\' &&\n      github.event.repository.private == false && github.event_name == \'workflow_dispatch\' &&\n      !inputs.candidate_only_v2 && inputs.persist && inputs.bootstrap == false && github.run_attempt == 1 &&\n      github.actor_id == \'286479969\' && github.triggering_actor == github.actor &&\n      github.ref_protected && needs.paper.outputs.receipt_digest != \'\'\n    runs-on: ubuntu-24.04\n    timeout-minutes: 2\n    continue-on-error: true\n    permissions:\n      id-token: write\n      attestations: write\n    steps:\n      - name: Validate exact public SHA-only subject before signing\n        env:\n          RECEIPT_DIGEST: ${{ needs.paper.outputs.receipt_digest }}\n        shell: bash\n        run: |\n          if [[ ! "${RECEIPT_DIGEST:-}" =~ ^sha256:[a-f0-9]{64}$ ]]; then\n            echo HOLD_PUBLIC_ATTESTATION_DIGEST\n            exit 3\n          fi\n      - name: Attest the public receipt digest only\n        uses: actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6 # v4.2.2\n        with:\n          subject-name: alfa-paper-persist-receipt-v1/receipt.json\n          subject-digest: ${{ needs.paper.outputs.receipt_digest }}\n          push-to-registry: false\n          create-storage-record: false\n          show-summary: false\n'

def assert_hash_only_receipt_boundary(test,wf):
    test.assertTrue(wf.endswith(PUBLIC_HASH_RECEIPT_STEPS), "missing or altered sole public receipt lane")
    prefix=wf[:-len(PUBLIC_HASH_RECEIPT_STEPS)]
    test.assertNotIn('artifact',prefix.lower())
    test.assertNotIn('actions/cache',wf.lower())
    test.assertNotIn('cache:',wf.lower())
    test.assertNotIn('gh run upload',wf.lower())
    test.assertNotIn('gh run download',wf.lower())
    test.assertEqual(wf.count('upload-artifact@'),1)
    test.assertEqual(wf.count('id: target10_persist_receipt'),1)
    test.assertEqual(wf.count('uses: actions/attest@'),1)
    test.assertEqual(wf.count('receipt_digest: ${{ steps.target10_persist_receipt.outputs.receipt_digest }}'),1)
    test.assertNotIn('attestations:',prefix)
    test.assertNotIn('actions/attest@',prefix)

def assert_genesis_writer_boundary(test,wf):
    # Three existing guarded writers plus the distinct STAGED source-only writer;
    # no genesis secret ever enters primary scanner or public preflight.
    test.assertEqual(wf.count('ALFA_ECONOMIC_GENESIS:'),4)
    before=wf.split('Attach private modeled receipt',1)[0]
    test.assertNotIn('ALFA_ECONOMIC_GENESIS:',before)
    for name in ('Attach private modeled receipt','Attach one private candidate-only receipt',
                 'Attach AUTO bounded private source-only receipt after ordinary persist',
                 'Seal immutable private native source stage'):
        step=wf.split(name,1)[1].split('        run:',1)[0]
        test.assertEqual(step.count('ALFA_ECONOMIC_GENESIS: ${{ secrets.ALFA_ECONOMIC_GENESIS }}'),1)
        test.assertIn("steps.paper_persist.outcome == 'success'",step)
    auto=wf.split('Attach AUTO bounded private source-only receipt after ordinary persist',1)[1].split('        run:',1)[0]
    test.assertIn('id: auto_writer',auto)
    test.assertIn("steps.auto_permit.outcome == 'success'",auto)
    test.assertIn("steps.auto_permit.outputs.eligible == 'true'",auto)
    test.assertIn("steps.paper_scan.outputs.stage_ready == 'true'",auto)
    test.assertIn("steps.shadow_writer.outcome == 'success'",auto)
    test.assertIn("steps.shadow_witness.outcome == 'success'",auto)
    staged=wf.split('Seal immutable private native source stage',1)[1].split('        run:',1)[0]
    test.assertIn('id: staged_writer',staged)
    test.assertIn("steps.staged_permit.outcome == 'success'",staged)
    test.assertIn("steps.staged_permit.outputs.eligible == 'true'",staged)
    test.assertIn("steps.paper_scan.outputs.stage_ready == 'true'",staged)
    test.assertIn("steps.shadow_writer.outcome == 'success'",staged)
    test.assertIn("steps.shadow_witness.outcome == 'success'",staged)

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
    assert_genesis_writer_boundary(self,wf)
    # Adversarial changes preserve the total count while violating scope or
    # primary-persist proof. They must still be rejected by the boundary.
    begin=wf.index('      - name: Attach AUTO bounded private source-only receipt after ordinary persist')
    end=wf.index('      - name: Confirm AUTO private writer outcome',begin)
    prefix,auto,suffix=wf[:begin],wf[begin:end],wf[end:]
    secret='          ALFA_ECONOMIC_GENESIS: ${{ secrets.ALFA_ECONOMIC_GENESIS }}\n'
    leak=prefix.replace("          ALFA_CANDIDATE_AUTO_MODE: 'true'\n",secret+"          ALFA_CANDIDATE_AUTO_MODE: 'true'\n",1)+auto.replace(secret,'',1)+suffix
    for bad in (leak,prefix+auto.replace("steps.paper_persist.outcome == 'success'","steps.paper_persist.outcome == 'failure'",1)+suffix,
                prefix+auto.replace("steps.shadow_witness.outcome == 'success'","steps.shadow_witness.outcome == 'failure'",1)+suffix):
        with self.assertRaises(AssertionError):assert_genesis_writer_boundary(self,bad)
    self.assertIn('env -u ACTIONS_ID_TOKEN_REQUEST_TOKEN -u ACTIONS_ID_TOKEN_REQUEST_URL python3 -I -B ops/segment_economic/scan_once.py',wf)
    assert_hash_only_receipt_boundary(self,wf)
    self.assertIn("inputs.persist && !(github.run_attempt == 1",wf.split('id: shadow_prepare')[1].split('continue-on-error')[0])
    self.assertIn("inputs.persist && !(github.run_attempt == 1",wf.split('name: Persist private A/B/C checkpoint after public persist')[1].split('continue-on-error')[0])
 def test_public_hash_receipt_allowlist_rejects_alternatives(self):
    wf=(Path(__file__).resolve().parents[2]/'.github/workflows/alfa-paper.yml').read_text()
    assert_hash_only_receipt_boundary(self,wf)
    for old,new in [('actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9','actions/upload-artifact@main'),
                    ('name: alfa-paper-persist-receipt-v1','name: other'),('alfa-persist-receipt-v1/receipt.json','alfa-private/.alfa-state'),
                    ("steps.target10_persist_receipt.outcome == 'success'","always()"),('retention-days: 3','retention-days: 90'),
                    ('overwrite: false','overwrite: true'),('include-hidden-files: false','include-hidden-files: true'),
                    ('actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6','actions/attest@main'),
                    ('attestations: write','contents: write'),('subject-name: alfa-paper-persist-receipt-v1/receipt.json','subject-name: private-ledger'),
                    ('push-to-registry: false','push-to-registry: true'),('show-summary: false','show-summary: true'),
                    ('ALFA_APPROVED_ATTESTATION_RUN_ID: ${{ vars.ALFA_APPROVED_ATTESTATION_RUN_ID }}','ALFA_APPROVED_ATTESTATION_RUN_ID: ${{ github.run_id }}'),
                    ("needs.paper.outputs.receipt_digest != ''",'always()')]:
        self.assertIn(old,wf)
        with self.subTest(old=old),self.assertRaises(AssertionError):assert_hash_only_receipt_boundary(self,wf.replace(old,new,1))
    prefix=wf[:-len(PUBLIC_HASH_RECEIPT_STEPS)]
    for old in ('if: ${{ success() && !inputs.candidate_only_v2 && inputs.persist', '      !inputs.candidate_only_v2 && inputs.persist'):
        self.assertIn(old,PUBLIC_HASH_RECEIPT_STEPS)
        with self.subTest(old=old),self.assertRaises(AssertionError):
            assert_hash_only_receipt_boundary(self,prefix+PUBLIC_HASH_RECEIPT_STEPS.replace(old,old.replace('!inputs.candidate_only_v2 && ',''),1))
    for extra in ['      - uses: actions/upload-artifact@main\n','      - uses: actions/cache@main\n','      - run: gh run download 1\n',PUBLIC_HASH_RECEIPT_STEPS]:
        with self.subTest(extra=extra),self.assertRaises(AssertionError):assert_hash_only_receipt_boundary(self,prefix+extra+PUBLIC_HASH_RECEIPT_STEPS)
        with self.subTest(extra=extra),self.assertRaises(AssertionError):assert_hash_only_receipt_boundary(self,wf+extra)
    with self.assertRaises(AssertionError):assert_hash_only_receipt_boundary(self,prefix)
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
