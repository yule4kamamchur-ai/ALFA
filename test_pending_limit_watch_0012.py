"""Draft 0012 contracts; no provider, market or live PAPER execution."""
import ast
import hashlib
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import patch

import alfa_active_lifecycle_watch as watch
import alfa_supervision_lease as m

PINNED_MAIN_UPDATE_AST_SHA256 = "ec33554f029dbcef39f31e7bc9e7a3a9659f3ae1fd148e9c9a5e390911f3ed55"

class NativeWatchContract(unittest.TestCase):
    def test_native_full_cycle_exact_inverse(self):
        source=ast.parse(Path(__file__).with_name('mexc_profit_v168.py').read_text(encoding='utf-8'))
        find=lambda name:next(x for x in source.body if isinstance(x,ast.FunctionDef) and x.name==name)
        edited=find('_update')
        out=[]
        for node in edited.body:
            if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id in ('cap_existing_primary_lifecycle','advance_existing_primary_lifecycle'):
                out.extend(find(node.value.func.id).body[1:])
            else:out.append(node)
        edited.body=out
        self.assertEqual(hashlib.sha256(ast.dump(edited).encode()).hexdigest(),PINNED_MAIN_UPDATE_AST_SHA256)

    def setUp(self):
        self.now=1798187290000
        self.a={'alpha_profile':'V168_PROFIT_5_7','phase':'PENDING_LIMIT','symbol':'LTC_USDT','side':1,'order_type':'LIMIT','alpha_limit_strict':True,'opened_ts':None,'trade_id':'T','signal_id':'S','signal_event_key':'E','placed_ts':self.now-9000,'processed_until_ts':self.now-9000,'expires_ts':self.now+90000,'tick':0.01}
        self.book={'_v167_slots':['v168_ltc_usdt'],'v168_ltc_usdt_active':self.a,'last_run_ts':self.now-10000}
        self.row={'symbol':'LTC_USDT','quote_ts':self.now-1000,'quote_valid':True,'trend_tick_valid':True,'bid':42.0,'ask':42.01,'price':42.0,'tick':.01,'cluster':'CRYPTO','candles_1m':[]}
        self.rec={'symbol':'LTC_USDT','bbo_event_clock_status':'OBSERVED','bbo_event_timestamp_ms':self.row['quote_ts'],'quote_sha256':watch._hash(['LTC_USDT',42.0,42.01,42.0]),'receive':[self.now-900,1],'parsed':[self.now-800,2],'applied':[self.now-700,3]}
        self.calls=[]
        self.native=types.ModuleType('mexc_profit_v168')
        self.native.cap_existing_primary_lifecycle=lambda *a:self.calls.append('cap')
        self.native.advance_existing_primary_lifecycle=lambda *a:self.calls.append('native')
        self.native._valid_primary_leverage_record=lambda *a:True
        p=patch.dict(sys.modules,{'mexc_profit_v168':self.native})
        p.start();self.addCleanup(p.stop)

    def run_batch(self,**kw):
        return watch.advance_detached_batch(None,self.book,expected_snapshot=kw.pop('snapshot',watch.active_snapshot(self.book)),rows={'LTC_USDT':self.row},receipts={'LTC_USDT':self.rec},now=self.now,verify_fenced_owner=kw.pop('auth',lambda *x:True),enabled_flag=kw.pop('enabled_flag',True),**kw)

    def test_disabled_no_native(self):
        self.assertEqual(self.run_batch(enabled_flag=False)['status'],'DISABLED');self.assertEqual(self.calls,[])
    def test_no_lease(self):
        self.assertEqual(self.run_batch(auth=lambda *x:False)['status'],'HOLD_AUTHORITY');self.assertEqual(self.calls,[])
    def test_unknown_bbo(self):
        self.rec['bbo_event_clock_status']='UNKNOWN';self.assertEqual(self.run_batch()['status'],'HOLD_SOURCE');self.assertEqual(self.calls,[])
    def test_no_quote_default_or_fallback(self):
        del self.row['quote_valid'];self.assertEqual(self.run_batch()['status'],'HOLD_SOURCE');self.assertEqual(self.calls,[])
    def test_malformed_actual_side(self):
        self.row['ask']=None;self.assertEqual(self.run_batch()['status'],'HOLD_SOURCE');self.assertEqual(self.calls,[])
    def test_missing_earlier_m1(self):
        self.a['placed_ts']-=120000;self.a['processed_until_ts']-=120000
        self.assertEqual(self.run_batch()['status'],'HOLD_SOURCE');self.assertEqual(self.calls,[])
    def test_stale_ownership(self):
        snap=watch.active_snapshot(self.book);self.a['processed_until_ts']+=1
        self.assertEqual(self.run_batch(snapshot=snap)['status'],'HOLD_AUTHORITY');self.assertEqual(self.calls,[])
    def test_delegates_native_without_independent_fill(self):
        self.assertEqual(self.run_batch()['status'],'PREPARED_NATIVE_TRANSITION')
        self.assertEqual(self.calls,['cap','native']);self.assertEqual(self.a['phase'],'PENDING_LIMIT')
    def test_empty(self):
        self.book['v168_ltc_usdt_active']=None
        self.assertEqual(self.run_batch()['status'],'NO_ACTIVE');self.assertEqual(self.calls,[])
    def test_missing_native_sizing_witness(self):
        self.native._valid_primary_leverage_record=lambda *a:False
        self.assertEqual(self.run_batch()['status'],'HOLD_NATIVE_WITNESS');self.assertEqual(self.calls,[])
    def test_duplicate_empty_slot_not_owned(self):
        self.book['v168_ltc_usdt_active']=None
        self.book['_v167_slots'].append('v168_ltc_usdt')
        with self.assertRaisesRegex(ValueError,'WATCH_INVALID_SLOT'):
            watch.active_snapshot(self.book)

R0='a'*40;R1='b'*40;R2='c'*40;ID='d'*64
class Backend:
 def __init__(self):
  self.h=m.Heads('e'*40,R0,m.Lease(0,R0));self.lock=threading.Lock();self.serial=0;self.fail_after=False;self.events=[]
 def read(self):
  with self.lock:return self.h
 def cas(self,expected,new,runtime):
  with self.lock:
   if self.h!=expected:return None
   assert new.generation==expected.lease.generation+1 and new.runtime_sha==runtime
   self.serial+=1
   self.h=m.Heads(hashlib.sha1(str(self.serial).encode()).hexdigest(),runtime,new)
   if runtime!=expected.runtime_sha:self.events.append(new.last_transition_id)
   if self.fail_after:raise OSError('ambiguous response')
   return self.h
class LeaseContract(unittest.TestCase):
 def setUp(self):
  self.b=Backend();self.ms=1000000;self.mono=5000;self.a=m.Owner(100,1,'1'*40);self.o=m.Owner(101,1,'2'*40)
 def clock(self):return self.ms
 def monotonic(self):return self.mono
 def acquire(self,owner=None,proof=None,*,ttl=10000,authority=lambda owner:True):
  return m.Fence.acquire(self.b,owner or self.a,clock_ms=self.clock,monotonic_ms=self.monotonic,ttl_ms=ttl,attempt_status=proof or (lambda owner:m.AttemptStatus(owner,'completed','success')),verify_dispatch_authority=authority,nonce_factory=lambda:'f'*32)
 def move(self,ms):self.ms+=ms;self.mono+=ms
 def commit(self,f,new=R1,previous=R0,tid=ID,proof=lambda *x:True):
  return f.commit_transition(expected_runtime_sha=previous,new_runtime_sha=new,transition_id=tid,validate_detached_transition=proof,reserve_ms=100)
 def test_parallel_acquisition_exactly_one_winner(self):
  wins=[];lost=[];barrier=threading.Barrier(2)
  def go(owner):
   barrier.wait()
   try:wins.append(self.acquire(owner))
   except m.Hold as e:lost.append(str(e))
  ts=[threading.Thread(target=go,args=(x,)) for x in [self.a,self.o]]
  for t in ts:t.start()
  for t in ts:t.join()
  self.assertEqual((len(wins),len(lost)),(1,1));self.assertEqual(self.b.h.lease.generation,1)
  self.assertIn(lost[0],('OWNER_ACTIVE_SKIP','ACQUIRE_CAS_LOST','OWNER_RUN_ALREADY_SEEN'))
 def test_active_skip_even_if_fake_terminal(self):
  f=self.acquire()
  with self.assertRaisesRegex(m.Hold,'OWNER_ACTIVE_SKIP'):self.acquire(self.o)
  f.before_fetch(reserve_ms=100)
 def test_expired_requires_exact_terminal_attempt(self):
  self.acquire();self.move(10001)
  for p in [lambda o:m.AttemptStatus(o,'in_progress',None),lambda o:m.AttemptStatus(m.Owner(o.run_id,o.attempt+1,o.build_sha),'completed','success')]:
   with self.assertRaisesRegex(m.Hold,'OWNER_NOT_CONFIRMED_TERMINAL'):self.acquire(self.o,p)
  h=self.acquire(self.o);self.assertEqual(h.heads.lease.owner,self.o)
 def test_stale_owner_fenced_both_fetch_and_persist(self):
  f=self.acquire();self.move(10001);g=self.acquire(self.o)
  with self.assertRaises(m.Hold):f.before_fetch(reserve_ms=100)
  with self.assertRaises(m.Hold):self.commit(f)
  self.commit(g);self.assertEqual(self.b.events,[ID])
 def test_crash_before_commit_does_not_record_event(self):
  f=self.acquire();self.move(10001)
  g=self.acquire(self.o);self.assertEqual(self.b.h.runtime_sha,R0)
  self.commit(g);self.assertEqual(self.b.events,[ID])
 def test_crash_after_atomic_commit_response_lost_no_duplicate(self):
  f=self.acquire();self.b.fail_after=True
  with self.assertRaises(OSError):self.commit(f)
  self.assertTrue(f.dead);self.assertEqual(self.b.h.runtime_sha,R1);self.assertEqual(self.b.events,[ID])
  with self.assertRaises(m.Hold):self.commit(f)
  self.b.fail_after=False;self.move(10001);g=self.acquire(self.o)
  with self.assertRaisesRegex(m.Hold,'DUPLICATE_TRANSITION'):self.commit(g,new=R2,previous=R1)
  self.assertEqual(self.b.events,[ID])
 def test_native_transition_proof_required(self):
  f=self.acquire()
  with self.assertRaisesRegex(m.Hold,'TRANSITION_PROOF_MISSING'):self.commit(f,proof=lambda *x:False)
  self.assertEqual(self.b.h.runtime_sha,R0);self.assertEqual(self.b.events,[])
 def test_clock_bounded_and_io_reserve(self):
  f=self.acquire();self.mono+=9901
  with self.assertRaisesRegex(m.Hold,'FENCE_EXPIRED'):f.before_fetch(reserve_ms=100)
 def test_released_owner_cannot_refetch(self):
  f=self.acquire();f.release(reserve_ms=100,cadence=m.ScanCadence(self.mono+120000))
  with self.assertRaises(m.Hold):f.before_fetch(reserve_ms=100)
  g=self.acquire(self.o);g.before_fetch(reserve_ms=100)
 def test_no_transition_for_stale_runtime(self):
  f=self.acquire()
  with self.assertRaisesRegex(m.Hold,'RUNTIME_GENERATION_CHANGED'):self.commit(f,previous=R2)
  self.assertEqual(self.b.events,[])
 def test_historical_rerun_or_unverified_old_queue_never_acquires(self):
  with self.assertRaisesRegex(m.Hold,'DISPATCH_AUTHORITY_UNVERIFIED'):self.acquire(m.Owner(100,2,'1'*40))
  with self.assertRaisesRegex(m.Hold,'DISPATCH_AUTHORITY_UNVERIFIED'):self.acquire(authority=lambda owner:False)
  self.assertEqual(self.b.h.lease.generation,0)
 def test_due_full_cycle_before_release_at_121s(self):
  f=self.acquire(ttl=200000);cadence=m.ScanCadence(self.mono+120000)
  self.move(121000)
  with self.assertRaisesRegex(m.Hold,'FULL_SCAN_DUE_CONTINUE'):f.release(reserve_ms=100,cadence=cadence)
  self.assertFalse(f.dead);self.assertEqual(self.b.h.lease.owner,self.a)
  with self.assertRaisesRegex(m.Hold,'FULL_SCAN_NOT_VERIFIED_DUE'):cadence.after_verified_full_commit(self.mono,verified=False)
  # Simulated validated full commit, not a fake PAPER scan.
  self.commit(f)
  cadence.after_verified_full_commit(self.mono,verified=True)
  self.assertEqual(cadence.next_due_ms,245000)
  f.release(reserve_ms=100,cadence=cadence)
  self.assertIsNone(self.b.h.lease.owner)

 def test_release_reserves_time_for_next_due_scan(self):
  f=self.acquire(ttl=200000);cadence=m.ScanCadence(self.mono+120000)
  self.move(119950)
  with self.assertRaisesRegex(m.Hold,'FULL_SCAN_DUE_CONTINUE'):f.release(reserve_ms=100,cadence=cadence)
  self.assertFalse(f.dead);self.assertEqual(self.b.h.lease.owner,self.a)

if __name__=='__main__':unittest.main(verbosity=2)
