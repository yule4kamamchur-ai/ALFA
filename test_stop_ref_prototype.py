import unittest
from dataclasses import replace
from stop_ref_prototype import *

S=Scope(REPO,REPO_ID,'refs/heads/main','workflow_dispatch','1',1,True,True,True,True,'a'*40,'a'*40,'a'*40)
P=Policy(True)
E=Evidence('success','success','OK')

def counters(actual=0,blocked=0):
    t=dict(calls=actual+blocked,wire_attempted=actual,wire_sent=actual,reused=0,http_429=actual,api_429=0,cooldown_no_wire=blocked,timeout=0)
    return dict(version='ALFA_PUBLIC_MARKET_KEEPALIVE_V1',observed=actual+blocked,totals={'INITIAL':t,'JIT':dict.fromkeys(t,0)})

class Fake:
    def __init__(self,statuses):self.statuses=iter(statuses);self.calls=[]
    def __call__(self,*args):self.calls.append(args);r=next(self.statuses);return r

class Tests(unittest.TestCase):
    def test_default_off_no_branch(self):
        f=Fake([]);self.assertEqual(apply(S,Policy(),replace(E,scan_outcome='failure'),f)[0],'OFF');self.assertEqual(f.calls,[])
    def test_scope_negatives(self):
        for k,v in [('repo','other/repo'),('repo_id','0'),('ref','refs/heads/branch'),('event','pull_request'),('run_id',''),('attempt',2),('attempt',True),('protected',False),('persist',False),('ordinary',False),('native_started',False),('checkout_sha','bad')]:
            with self.subTest(k=k):
                f=Fake([]);self.assertEqual(apply(replace(S,**{k:v}),P,replace(E,scan_outcome='failure'),f)[0],'OUT_OF_SCOPE');self.assertEqual(f.calls,[])
    def test_confirmed_failures(self):
        for e,r in [(replace(E,scan_outcome='failure'),'ON_CYCLE_FAILED'),(replace(E,persist_outcome='failure'),'ON_CYCLE_FAILED'),(replace(E,protected_invariant='FAIL'),'PROTECTED_INVARIANT_FAILED'),(replace(E,leak='CONFIRMED'),'CONFIRMED_LEAK')]:
            self.assertEqual(decide(S,P,e),('STOP',r))
        self.assertEqual(decide(replace(S,checkout_sha='b'*40),P,E),('STOP','SOURCE_SHA_MISMATCH'))
    def test_cancel_skipped_unknown_no_claim(self):
        for e in [replace(E,scan_outcome='cancelled'),replace(E,scan_outcome='skipped'),replace(E,health_status='DEGRADED'),replace(E,leak='SUSPECTED')]:
            self.assertEqual(decide(S,P,e)[0],'OBSERVE')
    def test_429_no_guessing(self):
        for actual,blocked in [(0,500),(1,500),(2,0)]:
            self.assertEqual(decide(S,Policy(True,2),replace(E,health_status='DEGRADED',transport=counters(actual,blocked)))[0],'OBSERVE')
        e=replace(E,health_status='DEGRADED',transport=counters(2,100));self.assertEqual(decide(S,P,e),('OBSERVE','CONFIRMED_429_CLUSTER_POLICY_NOT_ENABLED'));self.assertEqual(decide(S,Policy(True,3),e)[0],'OBSERVE');self.assertEqual(decide(S,Policy(True,2),e),('STOP','REPEATED_ACTUAL_429'))
        self.assertEqual(decide(S,Policy(True,2),replace(e,health_status='OK'))[0],'OBSERVE')
    def test_invalid_metrics_unknown(self):
        for key,value in [('http_429',True),('http_429',1000),('wire_sent',-1),('cooldown_no_wire',1000)]:
            r=counters(2,3);r['totals']['INITIAL'][key]=value;self.assertIsNone(observed_429(r))
    def test_idempotent_and_verified(self):
        body={'ref':REF,'object':{'type':'commit','sha':S.reviewed_sha}}
        e=replace(E,scan_outcome='failure');f=Fake([(404,{}),(201,body),(200,body)]);self.assertEqual(apply(S,P,e,f)[0],'STOP_CONFIRMED');self.assertEqual(f.calls,[('GET',PATH,None),('POST',CREATE,{'ref':REF,'sha':S.reviewed_sha}),('GET',PATH,None)])
        f=Fake([(200,body)]);self.assertEqual(apply(S,P,e,f)[0],'STOP_ALREADY_SET');self.assertEqual(len(f.calls),1)
        f=Fake([(404,{}),(422,{}),(200,body)]);self.assertEqual(apply(S,P,e,f)[0],'STOP_CONFIRMED');self.assertEqual(len(f.calls),3)
    def test_fail_closed_no_false_claim(self):
        e=replace(E,scan_outcome='failure')
        for statuses in [[(403,{})],[(200,{'ref':'wrong'})],[(404,{}),(422,{}),(404,{})],[(404,{}),(201,{}),(403,{})]]:
            f=Fake(statuses);self.assertEqual(apply(S,P,e,f)[0],'STOP_UNCONFIRMED');self.assertLessEqual(sum(x[0]=='POST' for x in f.calls),1)

if __name__=='__main__':unittest.main()
