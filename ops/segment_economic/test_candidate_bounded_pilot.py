import copy
import unittest
import candidate_bounded_pilot as p
NOW=100000
BUILD='e'*40
def tip(ord,run,no,build,source,marker):
    return dict(head=marker*40,control=marker*64,receipt=p.h(['receipt',marker]),source=source,
                ordinal=ord,source_run=run,source_number=no,build=build,anchor=p.BASELINE)
def run(id,no,build,wf,path,created,updated,complete=True):
    return dict(id=id,number=no,build=build,workflow=wf,path=path,repo=p.REPO,head_repo=p.REPO,
                actor=p.OWNER,trigger=p.OWNER,attempt=1,event='workflow_dispatch',branch='main',
                status='completed' if complete else 'in_progress',conclusion='success' if complete else None,
                created=created,updated=updated)
def job(r,id,step):
    return dict(id=id,run_id=r['id'],attempt=1,build=r['build'],name='verify',status='completed',
                conclusion='success',started=r['created'],completed=r['updated'],
                steps=[dict(name=step,status='completed',conclusion='success')])
def scenario(k=0):
    t=tip(1,p.GEN_RUN,p.GEN_NUMBER,p.GEN_BUILD,p.GEN_SOURCE,'a')
    gsource=run(p.GEN_RUN,p.GEN_NUMBER,p.GEN_BUILD,p.WORKFLOW,p.PATH,80000,80001)
    gr=run(p.GEN_READER,1,p.GEN_BUILD,p.GEN_READER_WF,p.GEN_READER_PATH,80002,80003)
    genesis=dict(source=gsource,reader=gr,job=job(gr,p.GEN_READER_JOB,p.GEN_STEP),tip=t,observed=NOW-1)
    permit=dict(repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,build=BUILD,owner=p.OWNER,attempt=1,
                first_number=2900,expiry=NOW+1000,genesis_tip_commitment=p.tip_commitment(t),
                genesis_ack='f'*64,verifier_workflow=12345,verifier_path='.github/workflows/readonly.yml',
                verifier_step='Read private receipt')
    scope=p.h([p.VERSION,'permit',permit]);prev=permit['genesis_ack'];history=[]
    for i in range(k):
        s=run(100+i,2900+i,BUILD,p.WORKFLOW,p.PATH,NOW-500+100*i,NOW-490+100*i)
        v=run(200+i,100+i,BUILD,12345,permit['verifier_path'],NOW-480+100*i,NOW-470+100*i)
        old=t
        t=tip(i+2,100+i,2900+i,BUILD,str(i+1)*40,'bcd'[i])
        history.append(dict(source_listing=[s],verifier=v,job=job(v,300+i,permit['verifier_step']),
                            log=p.ack_line(scope,prev,t),tip=t,private_parent=old['head'],
                            private_parent_control=old['control'],private_parent_receipt=old['receipt']))
        prev=p.ack_value(scope,prev,t)
    r=run(100+k,2900+k,BUILD,p.WORKFLOW,p.PATH,NOW-20,NOW-10,False)
    cmp=dict(base=t['source'],head='7'*40 if not k else t['source'],merge_base=t['source'],
             ahead=7 if not k else 0,behind=0,current_source='9'*40,run=r['id'],build=BUILD)
    return [permit,scope,[r],genesis,history,copy.deepcopy(t),cmp,NOW]
class Test(unittest.TestCase):
    def refuse(self,a):
        with self.assertRaises(p.Hold):p.plan(*a)
    def test_first(self):
        x=p.plan(*scenario());self.assertEqual(x['ordinal'],2);self.assertEqual(x['gap']['status'],'UNKNOWN_NOT_BACKFILLED')
        self.assertIsNone(x['gap']['intervening_pnl'])
    def test_second(self):
        self.assertEqual(p.plan(*scenario(1))['ordinal'],3)
    def test_third(self):
        self.assertEqual(p.plan(*scenario(2))['ordinal'],4)
    def test_cap(self):self.refuse(scenario(3))
    def test_scope(self):
        a=scenario();a[0]['owner']=1;self.refuse(a)
    def test_typed_bool(self):
        a=scenario();a[2][0]['attempt']=True;self.refuse(a)
    def test_expiry(self):
        a=scenario();a[7]=a[0]['expiry'];self.refuse(a)
    def test_ordinary_collision(self):
        a=scenario();a[2].append(copy.deepcopy(a[2][0]));self.refuse(a)
    def test_run_replay(self):
        a=scenario(1);a[2][0]['number']=2900;self.refuse(a)
    def test_wrong_build(self):
        a=scenario(1);a[4][0]['source_listing'][0]['build']='f'*40;self.refuse(a)
    def test_genesis_freshness(self):
        a=scenario();a[3]['observed']=NOW-601;self.refuse(a)
    def test_stale_verifier(self):
        a=scenario(1);a[7]+=200;self.refuse(a)
    def test_duplicate_ack(self):
        a=scenario(1);x=a[4][0];x['log']+='\n'+x['log'];self.refuse(a)
    def test_ack_mismatch(self):
        a=scenario(1);a[4][0]['log']=a[4][0]['log'].replace(a[0]['genesis_ack'],'0'*64);self.refuse(a)
    def test_missing_ack(self):
        a=scenario(1);a[4][0]['log']='';self.refuse(a)
    def test_private_rollback(self):
        a=scenario(1);a[5]=a[3]['tip'];self.refuse(a)
    def test_same_scope_different_receipt(self):
        a=scenario(1);a[5]['receipt']='0'*64;self.refuse(a)
    def test_wrong_compare(self):
        a=scenario();a[6]['behind']=1;self.refuse(a)
    def test_no_successor_reader(self):
        a=scenario(1);a[4][0]['verifier']['conclusion']='failure';self.refuse(a)
    def test_rerun_reader(self):
        a=scenario(1);a[4][0]['verifier']['attempt']=2;self.refuse(a)
    def test_wrong_source_run_binding(self):
        a=scenario();a[6]['run']=99;self.refuse(a)
    def test_original_reader_mismatch(self):
        a=scenario();a[3]['job']['id']=123;self.refuse(a)
    def test_genesis_rollback(self):
        a=scenario();a[3]['tip']['receipt']='0'*64;self.refuse(a)
    def test_parent_rollback(self):
        a=scenario(2);a[4][1]['private_parent']=a[3]['tip']['head'];self.refuse(a)
    def test_parent_receipt_mismatch(self):
        a=scenario(1);a[4][0]['private_parent_receipt']='0'*64;self.refuse(a)
    def test_malformed_evidence(self):
        a=scenario();a[2]=[{}];self.refuse(a)
    def test_source_before_genesis_reader(self):
        a=scenario();a[2][0]['created']=80000;self.refuse(a)
    def test_duplicate_verifier_identity(self):
        for key in ('number','job_id'):
            a=scenario(2)
            if key=='number':
                a[4][1]['verifier']['number']=a[4][0]['verifier']['number']
            else:
                a[4][1]['job']['id']=a[4][0]['job']['id']
            with self.subTest(key=key):self.refuse(a)

    def test_nonadjacent_private_reuse(self):
        for key in ('head','control','receipt','source'):
            a=scenario(2)
            tip=a[4][1]['tip']
            tip[key]=a[3]['tip'][key]
            previous=p.ack_value(a[1],a[0]['genesis_ack'],a[4][0]['tip'])
            a[4][1]['log']=p.ack_line(a[1],previous,tip)
            a[5]=copy.deepcopy(tip)
            a[6]['base']=a[6]['merge_base']=a[6]['head']=tip['source']
            with self.subTest(key=key):self.refuse(a)
if __name__=='__main__':unittest.main()
