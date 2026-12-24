"""Focused STAGED source parallel-read regressions; no provider or credentials."""
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_staged_source as stage
from test_candidate_staged_source import cas_fixture
from test_candidate_bounded_integration import H


class Test(unittest.TestCase):
    def test_barrier_parallel_bounded_all_joined_even_failure(self):
        # Four fake slow independent GETs MUST meet concurrently; sequential
        # execution cannot pass this rendezvous. No wall-time speed assertion.
        gate=threading.Barrier(4,timeout=2)
        lock=threading.Lock();active=0;peak=0;done=[]
        def read(i):
            nonlocal active,peak
            with lock:
                active+=1;peak=max(peak,active)
            try:
                if i<4:gate.wait()
                if i==1:raise TimeoutError('synthetic read timeout')
                return i
            finally:
                with lock:active-=1;done.append(i)
        with self.assertRaises(TimeoutError):
            stage.read_barrier(lambda i=i:read(i) for i in range(6))
        self.assertEqual(peak,4);self.assertEqual(active,0)
        self.assertEqual(sorted(done),list(range(6)))
        self.assertEqual(stage.read_barrier(lambda i=i:i for i in range(7)),tuple(range(7)))

    def test_actual_staged_scope_all_seven_gets_with_exact_identity(self):
        h=stage._stage_host_base
        host=object.__new__(stage.StageHost)
        host.pub='public';host.w='writer';host.r='reader';host.clock=lambda:0
        host.deadline=65;host.expires=500;host.wall=lambda:100
        pin=NS(build='1'*40,old_head='2'*40)
        lock=threading.Lock();calls=[];bad=[False]
        row=dict(id=h.f.OLD_REPO,full_name=h.f.FULL,private=True,archived=False)
        def get(path,token):
            with lock:calls.append((path,token))
            if path==h.PUB:return dict(id=1503999681,full_name='yule4kamamchur-ai/ALFA',private=False,archived=False)
            if path==h.PRIVATE:return dict(row)
            if path=='/installation/repositories?per_page=100':
                return dict(total_count=2 if bad[0] and token==host.r else 1,repositories=[dict(row)])
            raise AssertionError('unexpected path')
        def ref(base,name,token):
            with lock:calls.append((base+name,token))
            return pin.build if base==h.PUB else pin.old_head
        host._get=get;host._ref=ref
        host._scope(pin)
        expected=[(h.PUB,host.pub),(h.PUB+'refs/heads/main',host.pub),
                  (h.PRIVATE,host.w),('/installation/repositories?per_page=100',host.w),
                  (h.PRIVATE,host.r),('/installation/repositories?per_page=100',host.r),
                  (h.PRIVATE+h.OLD_REF,host.r)]
        self.assertCountEqual(calls,expected)
        calls.clear();bad[0]=True
        with self.assertRaises(Exception):host._scope(pin)
        self.assertCountEqual(calls,expected) # all checked; no memo/retry
        calls.clear();bad[0]=False;host.clock=lambda:65
        with self.assertRaises(Exception):host._scope(pin)

    def test_actual_stage_read_failure_before_reservation_or_before_cas(self):
        with patch.object(stage,'validate_stage_v2',return_value=None):
            for late in (False,True):
                x=cas_fixture();f,run,*_,host,public=x
                pub,priv,ref=stage.stage_refs(f['digest'],2,run['number'])
                original=host._ref;errors=[];lock=threading.Lock()
                def checked(repo,name,token):
                    # First current absence group, or exact pre-CAS group
                    # after all three create-only reservations are consumed.
                    if repo==H.PRIVATE and name==ref and len(host.calls)==(3 if late else 0):
                        with lock:errors.append((repo,name))
                        if late:raise TimeoutError('synthetic pre-CAS read failed')
                        return 'e'*40 # mismatch, virgin branch not absent
                    return original(repo,name,token)
                host._ref=checked
                def execute():
                    _,_,_,source,frame,st,mem,_,_=x
                    from test_candidate_bounded_integration import PIN
                    return stage.stage_commit_once(host,H,f['permit'],f['digest'],frame,source,st,mem,PIN,
                                                   f['genesis']['tip'],public,run['number'])
                with self.assertRaises(p.Hold):execute()
                self.assertEqual(len(errors),1)
                self.assertEqual([row[0] for row in host.calls],['create','create','create'] if late else [])
                with self.assertRaises(p.Hold):execute()
                self.assertEqual(len(errors),1)


if __name__=='__main__':unittest.main()
