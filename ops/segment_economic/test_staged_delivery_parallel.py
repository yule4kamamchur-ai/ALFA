"""Focused delivery parallel public-evidence and phase guard tests, no provider IO."""
import contextlib,io,threading,unittest
from unittest.mock import patch
import candidate_staged_delivery as d
import candidate_bounded_pilot as p
from test_candidate_staged_delivery import cas_fixture,fake_collect
from test_candidate_bounded_integration import H,PIN
from types import SimpleNamespace as NS

class Test(unittest.TestCase):
    def test_serial_private_parallel_public_then_serial_fresh(self):
        pairs=[(i,i+10) for i in range(3)];events=[];lock=threading.Lock();gate=threading.Barrier(3,timeout=2)
        main=threading.get_ident()
        def private(cv,h,env,g,genesis,permit,scope,source,sealer,now):
            self.assertEqual(threading.get_ident(),main);events.append(('private',source));return source
        def public(cv,env,port,item,now,*,material):
            self.assertNotIn('PRIVATE_WITNESS_TOKEN',env)
            self.assertNotEqual(threading.get_ident(),main)
            with lock:events.append(('public',item))
            gate.wait();return item+100
        def fresh(cv,h,env,genesis,port,permit,scope,item,row):
            self.assertEqual(threading.get_ident(),main);events.append(('fresh',item));return row
        env={'PRIVATE_WITNESS_TOKEN':'private-placeholder','PUBLIC_SOURCE_READ_TOKEN':'public-placeholder'}
        with patch.object(d,'source_sealer_pairs',return_value=pairs),patch.object(d,'stage_private',side_effect=private),patch.object(d,'stage_public',side_effect=public),patch.object(d,'stage_fresh',side_effect=fresh):
            self.assertEqual(d.all_stages(None,None,env,None,None,None,None,None,None,100,material=True),[100,101,102])
        self.assertEqual(events[:3],[('private',0),('private',1),('private',2)])
        self.assertCountEqual(events[3:6],[('public',0),('public',1),('public',2)])
        self.assertEqual(events[6:],[('fresh',0),('fresh',1),('fresh',2)])

    def test_failed_parallel_read_never_returns_witness(self):
        pairs=[(i,i+10) for i in range(3)];done=[];lock=threading.Lock()
        def public(cv,env,port,item,now,*,material):
            with lock:done.append(item)
            if item==1:raise TimeoutError('never print private-detail')
            return item
        with patch.object(d,'source_sealer_pairs',return_value=pairs),patch.object(d,'stage_private',side_effect=lambda cv,h,env,g,genesis,permit,scope,src,sealer,now:src),patch.object(d,'stage_public',side_effect=public),patch.object(d,'stage_fresh') as fresh:
            with self.assertRaises(TimeoutError):d.all_stages(None,None,{},None,None,None,None,None,None,100,material=True)
            self.assertFalse(fresh.called);self.assertCountEqual(done,[0,1,2])

    def test_phase_hold_no_raw_error_and_no_reserve(self):
        f,host=cas_fixture();trace=d.DeliveryPhase();out=io.StringIO()
        with contextlib.redirect_stdout(out),patch.object(d,'collect',side_effect=RuntimeError('private-detail-never-log')):
            with self.assertRaises(p.Hold):
                d.append_once(host,H,NS(),{},f['permit'],f['digest'],f['genesis'],PIN,None,f['delivery']['run']['id'],f['delivery']['run']['number'],2,f,trace=trace)
            trace.finish('HOLD')
        self.assertEqual(host.calls,[]);self.assertNotIn('private-detail',out.getvalue())
        self.assertRegex(out.getvalue(),r'STAGED_DELIVERY_PHASE FRESH_PRE_DELIVERY HOLD elapsed_ms=\d+')

    def test_fresh_transport_only_after_complete_witness_and_stable_verify(self):
        import candidate_bounded_reader as b
        from test_candidate_staged_delivery_gate import verifier_fixture
        from test_candidate_staged_source import Git
        f,pending,expected=verifier_fixture(4);g1,g2=Git(),Git()
        env={'PUBLIC_SOURCE_READ_TOKEN':'fixture-token','PRIVATE_WITNESS_TOKEN':'fixture-reader'}
        port=(f['permit'],f['digest'],f['delivery']['run']['id'],f['delivery']['run']['number'],4)
        for fail in (False,True):
            calls=[];opens=[]
            def reopen():
                r=(g1,g2)[len(opens)];opens.append(r);return r,lambda:None
            def collect(*args,**kw):
                calls.append((args[3],kw['material']))
                if fail:raise TimeoutError('initial witness failed')
                return f,pending
            with contextlib.redirect_stdout(io.StringIO()),patch.object(d,'lane',return_value=port),patch.object(d,'delivery_identity',return_value=f['delivery']),patch.object(b,'Public',return_value=NS()),patch.object(b,'read_genesis',return_value=(f['genesis'],g1,PIN,reopen)),patch.object(d,'collect',side_effect=collect),patch.object(d.StageProofStore,'seal',return_value=None),patch.object(d.time,'time',return_value=f['now']):
                if fail:
                    with self.assertRaises(p.Hold):d.run_delivery('verify',env)
                    self.assertEqual(opens,[g1]);self.assertEqual(calls,[(g1,True)])
                else:
                    self.assertEqual(d.run_delivery('verify',env),expected)
                    self.assertEqual(opens,[g1,g2]);self.assertEqual(calls,[(g1,True),(g2,False)])

if __name__=='__main__':unittest.main()
