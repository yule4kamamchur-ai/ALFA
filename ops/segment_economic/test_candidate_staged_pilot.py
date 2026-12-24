"""Generated fixtures only; no credentials, network, workflows or private data."""
import unittest
from copy import deepcopy
import candidate_bounded_pilot as p
import candidate_staged_pilot as s


def oid(n, size=64):return f'{n:0{size}x}'


def run(rid,num,build,wf,path,created,updated,complete=True,event='workflow_dispatch'):
    return dict(id=rid,number=num,build=build,workflow=wf,path=path,repo=p.REPO,head_repo=p.REPO,
                actor=p.OWNER,trigger=p.OWNER,attempt=1,event=event,branch='main',
                status='completed' if complete else 'in_progress',conclusion='success' if complete else None,
                created=created,updated=updated)


def step(name):return dict(name=name,status='completed',conclusion='success')


def job(jid,r,name,stage,start,end,other=()):
    return dict(id=jid,run_id=r['id'],attempt=1,build=r['build'],name=name,status='completed',
                conclusion='success',started=start,completed=end,steps=[step(x) for x in (*other,stage)])


def fixture(done=0, issued=None):
    base=10000;now=11000;build=oid(500,40)
    source0=run(p.GEN_RUN,p.GEN_NUMBER,p.GEN_BUILD,p.WORKFLOW,p.PATH,base,base+10)
    rd=run(p.GEN_READER,9,p.GEN_BUILD,p.GEN_READER_WF,p.GEN_READER_PATH,base+11,base+30)
    t=dict(head=oid(20,40),control=oid(21),receipt=oid(22),source=p.GEN_SOURCE,ordinal=1,
           source_run=p.GEN_RUN,source_number=p.GEN_NUMBER,build=p.GEN_BUILD,anchor=p.BASELINE)
    g=dict(source=source0,reader=rd,job=job(p.GEN_READER_JOB,rd,'verify',p.GEN_STEP,base+12,base+20),
           tip=t,observed=now-10,ancestry=dict(base=p.GEN_SOURCE,head=oid(30,40),merge_base=p.GEN_SOURCE,
                                               behind=0,ahead=5,gap='UNKNOWN'))
    permit=dict(version=s.VERSION,repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,build=build,owner=p.OWNER,
                attempt=1,first_number=4000,issued=base+50 if issued is None else issued,expiry=now+1000,genesis_tip_commitment=p.tip_commitment(t),
                genesis_ack=oid(23),sealer_workflow=9998,sealer_path=s.SEAL_PATH,delivery_workflow=9999,delivery_path=s.DELIVERY_PATH)
    scope=p.h([s.VERSION,'permit',permit])
    stages=[]
    for i in range(3):
        o=i+2; n=4000+i; c=base+100+120*i; r=run(100+i,n,build,p.WORKFLOW,p.PATH,c,c+80)
        m=dict(version=s.VERSION,scope=scope,ordinal=o,run=r['id'],number=n,build=build,
               source=oid(31+i,40),parent=oid(30+i,40),state_sha256=oid(40+i),memory_sha256=oid(50+i),
               stage_sha256=oid(60+i),receipt_sha256=oid(70+i),known=c+10,captured=c+30)
        sr=run(110+i,20+i,build,permit['sealer_workflow'],s.SEAL_PATH,c+81,c+100,True,'workflow_run')
        head=oid(90+i,40); md=s.manifest_identity(m,scope,r,o,now); seal=s.stage_seal(scope,o,r,head,md)
        stages.append(dict(source=r,manifest=m,manifest_digest=md,head=head,stage_parent=t['head'],stage_ref_head=head,
                           stage_reservation=dict(key=s.stage_once(scope,o,n),target=build),seal_commitment=seal,
                           writer=job(200+2*i,r,'paper',s.STAGE_STEP,c+1,c+40,
                                      ('Persist only after a successful, explicitly requested cycle',)),
                           writer_log=s.STAGE_MARK+seal,writer_marker_ts=c+39,sealer_run=dict(run=sr,trigger_source_id=r['id'],trigger_source_number=n),
                           sealer=job(201+2*i,sr,'stage_seal',s.SEAL_STEP,c+82,c+95),
                           sealer_log=s.SEAL_MARK+seal,sealer_marker_ts=c+94))
    dr=run(999,15,build,permit['delivery_workflow'],s.DELIVERY_PATH,base+500,now-1,False,'workflow_run')
    d=dict(run=dr,trigger_sealer_id=112,trigger_source_id=102,trigger_source_number=4002)
    reserve=dict(key=s.delivery_once(scope,999),run=999,build=build)
    history=[]; a=permit['genesis_ack']; refs=[]; t=deepcopy(t)
    for i in range(done):
        o=i+2;row=stages[i];start=base+510+60*i
        nxt=dict(head=oid(120+i,40),control=oid(130+i),receipt=s.pointer_digest(row),source=row['manifest']['source'],
                 ordinal=o,source_run=row['source']['id'],source_number=row['source']['number'],build=build,anchor=p.BASELINE)
        w=job(300+2*i,dr,'write'+str(o),s.APPEND_STEP,start,start+15)
        v=job(301+2*i,dr,'verify'+str(o),s.VERIFY_STEP,start+20,start+40)
        history.append(dict(tip=nxt,parent=t['head'],parent_control=t['control'],parent_receipt=t['receipt'],
                            writer=w,writer_log=s.WRITER_MARK+s.writer_digest(scope,999,a,row,nxt,w['id']),writer_marker_ts=start+14,
                            verifier=v,verifier_log=s.ack_line(scope,999,a,row,nxt,v['id']),verifier_marker_ts=start+39))
        refs.append(dict(key=s.append_once(scope,o,row['source']['number']),parent=t['head']))
        a=s.ack_value(scope,999,a,row,nxt,v['id']);t=nxt
    cur=dict(id=300+2*done,run_id=999,attempt=1,build=build,name='write'+str(done+2),status='in_progress',
             conclusion=None,started=base+510+60*done)
    return dict(permit=permit,digest=scope,genesis=g,stages=stages,delivery=d,delivery_reservation=reserve,
                history=history,current_job=cur,current_tip=t,existing_append_refs=refs,observed=now-1,now=now)


class Test(unittest.TestCase):
    def reject(self, f):
        with self.assertRaises((p.Hold,KeyError,TypeError,ValueError)):s.plan(**f)

    def test_three_serial_plans_and_disjoint_cap(self):
        for i in range(3):
            f=fixture(i);out=s.plan(**f)
            self.assertEqual(out['ordinal'],i+2)
            self.assertEqual(out['source_number'],4000+i)
            self.assertNotEqual(out['reservation'],f['stages'][i]['stage_reservation'])
        self.reject(fixture(3))

    def test_all_sources_terminal_exact_stage_seals(self):
        for mutation in ('pending','wrong_seal','wrong_head','writer_not_persisted','wrong_step_order','duplicate_stage','seal_not_independent','wrong_marker'):
            with self.subTest(mutation=mutation):
                f=fixture();r=f['stages'][1]
                if mutation=='pending':r['source']['status']='in_progress'
                elif mutation=='wrong_seal':r['seal_commitment']=oid(9)
                elif mutation=='wrong_head':r['stage_ref_head']=oid(9,40)
                elif mutation=='writer_not_persisted':r['writer']['steps']=r['writer']['steps'][1:]
                elif mutation=='wrong_step_order':r['writer']['steps'].reverse()
                elif mutation=='duplicate_stage':f['stages'][2]=deepcopy(r)
                elif mutation=='seal_not_independent':r['sealer']['id']=r['writer']['id']
                else:r['sealer_log']+= '\n'+r['sealer_log']
                self.reject(f)

    def test_ack_required_separate_completed_job_strict_chronology(self):
        for mutation in ('missing','pending','duplicate','wrong_job','wrong_actor','wrong_source','before_ack','writer_failed'):
            with self.subTest(mutation=mutation):
                f=fixture(1);r=f['history'][0]
                if mutation=='missing':r['verifier_log']=''
                elif mutation=='pending':r['verifier']['status']='in_progress'
                elif mutation=='duplicate':r['verifier_log']+='\n'+r['verifier_log']
                elif mutation=='wrong_job':r['verifier']['id']=r['writer']['id']
                elif mutation=='wrong_actor':f['delivery']['run']['actor']=1
                elif mutation=='wrong_source':r['tip']['source']=oid(333,40)
                elif mutation=='before_ack':f['current_job']['started']=r['verifier']['completed']-1
                else:r['writer']['conclusion']='failure'
                self.reject(f)

    def test_reservation_replay_rollback_or_expired_rejected(self):
        for mutation in ('consumed','rollback','wrong_delivery','wrong_trigger','stale','expired','bool'):
            with self.subTest(mutation=mutation):
                f=fixture(1)
                if mutation=='consumed':f['existing_append_refs'].append(dict(key=oid(1),parent=oid(2,40)))
                elif mutation=='rollback':f['current_tip']=deepcopy(f['genesis']['tip'])
                elif mutation=='wrong_delivery':f['delivery_reservation']['run']=888
                elif mutation=='wrong_trigger':f['delivery']['trigger_source_id']=101
                elif mutation=='stale':f['observed']=f['now']-61
                elif mutation=='expired':f['permit']['expiry']=f['now'];f['digest']=p.h([s.VERSION,'permit',f['permit']])
                else:f['current_job']['attempt']=True
                self.reject(f)

    def test_gap_explicit_and_direct_source_ancestry(self):
        f=fixture();f['genesis']['ancestry']['gap']='NONE';self.reject(f)
        f=fixture();r=f['stages'][2];r['manifest']['parent']=oid(999,40)
        # Even consistently recomputed hashes must not hide a source parent gap.
        r['manifest_digest']=s.manifest_identity(r['manifest'],f['digest'],r['source'],4,f['now'])
        r['seal_commitment']=s.stage_seal(f['digest'],4,r['source'],r['head'],r['manifest_digest'])
        r['writer_log']=s.STAGE_MARK+r['seal_commitment'];r['sealer_log']=s.SEAL_MARK+r['seal_commitment']
        self.reject(f)

    def test_stage_receipt_link_parent_reserve_age_and_genesis_reuse(self):
        # Preserve positive proof as a check that the narrowed schema remains usable.
        f=fixture(1); self.assertEqual(s.plan(**f)['receipt_sha256'],s.pointer_digest(f['stages'][1]))
        row=f['history'][0]; stage=f['stages'][0];row['tip']['receipt']=oid(7777);f['current_tip']=row['tip']
        row['writer_log']=s.WRITER_MARK+s.writer_digest(f['digest'],999,f['permit']['genesis_ack'],stage,row['tip'],row['writer']['id'])
        row['verifier_log']=s.ack_line(f['digest'],999,f['permit']['genesis_ack'],stage,row['tip'],row['verifier']['id'])
        self.reject(f)
        for mutation in ('stage_parent','wrong_reservation_target','stale_stage','genesis_receipt_reuse','before_permit'):
            with self.subTest(mutation=mutation):
                f=fixture();r=f['stages'][0]
                if mutation=='stage_parent':r['stage_parent']=oid(777,40)
                elif mutation=='wrong_reservation_target':r['stage_reservation']['target']=oid(888,40)
                elif mutation=='stale_stage':
                    f['now']=r['manifest']['captured']+s.MAX_STAGE_AGE+1;f['observed']=f['now']-1
                    f['genesis']['observed']=f['now']-1
                elif mutation=='before_permit':
                    # Source created before approved scope even if permit
                    # digest recomputed (otherwise valid stage chronology).
                    f=fixture(issued=r['source']['created']+1)
                else:
                    r['manifest']['receipt_sha256']=f['genesis']['tip']['receipt']
                    r['manifest_digest']=s.manifest_identity(r['manifest'],f['digest'],r['source'],2,f['now'])
                    r['seal_commitment']=s.stage_seal(f['digest'],2,r['source'],r['head'],r['manifest_digest'])
                    r['writer_log']=s.STAGE_MARK+r['seal_commitment'];r['sealer_log']=s.SEAL_MARK+r['seal_commitment']
                self.reject(f)

    def test_job_only_seal_timestamps_and_no_mutable_tag_authority(self):
        f=fixture(1);self.assertEqual(s.plan(**f)['ordinal'],3)
        f['stages'][0]['seal_ref_target']=f['permit']['build'];self.reject(f)
        f=fixture();f['stages'][0]['sealer_marker_ts']=f['stages'][0]['sealer']['completed']+1;self.reject(f)
        f=fixture(1);f['history'][0]['verifier_marker_ts']=f['history'][0]['verifier']['started']-1;self.reject(f)
        f=fixture();f['stages'][0]['sealer_run']['run']['status']='in_progress';self.reject(f)
        f=fixture();f['delivery']['trigger_sealer_id']=111;self.reject(f)
        f=fixture();f['stages'][0]['sealer_run']['trigger_source_id']=101;self.reject(f)

    def test_ordinary_source_clock_and_job_overlap_are_fail_closed(self):
        f=fixture();previous=f['stages'][0];current=f['stages'][1]
        # Both jobs are individually valid, but contradiction to source lock.
        previous['writer']['completed']=current['writer']['started']+1
        previous['source']['updated']=previous['writer']['completed']+2
        previous['sealer_run']['run']['created']=previous['source']['updated']
        previous['sealer_run']['run']['updated']=previous['source']['updated']+10
        previous['sealer']['started']=previous['source']['updated']
        previous['sealer']['completed']=previous['source']['updated']+5
        previous['sealer_marker_ts']=previous['sealer']['completed']
        self.reject(f)
        # Equal source known/capture times must not be counted as separate native cycles,
        # even when each receipt commitment and opaque log is recomputed consistently.
        f=fixture();prev=f['stages'][0];row=f['stages'][1]
        prev['manifest']['known']=row['manifest']['known'];prev['manifest']['captured']=row['manifest']['captured']
        prev['writer']['completed']=prev['manifest']['captured']
        prev['source']['updated']=prev['writer']['completed']+1
        prev['sealer_run']['run']['created']=prev['source']['updated'];prev['sealer_run']['run']['updated']=prev['source']['updated']+10
        prev['sealer']['started']=prev['source']['updated'];prev['sealer']['completed']=prev['source']['updated']+5
        prev['sealer_marker_ts']=prev['sealer']['completed']
        prev['manifest_digest']=s.manifest_identity(prev['manifest'],f['digest'],prev['source'],2,f['now'])
        prev['seal_commitment']=s.stage_seal(f['digest'],2,prev['source'],prev['head'],prev['manifest_digest'])
        prev['writer_log']=s.STAGE_MARK+prev['seal_commitment'];prev['sealer_log']=s.SEAL_MARK+prev['seal_commitment']
        self.reject(f)

    def test_source_stage_capture_precedes_delivery_ack_valid(self):
        f=fixture(2)
        self.assertLess(f['stages'][2]['manifest']['captured'],f['history'][0]['verifier']['completed'])
        self.assertEqual(s.plan(**f)['ordinal'],4)

if __name__=='__main__':unittest.main()
