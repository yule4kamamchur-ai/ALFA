"""Offline, deterministic synthetic boundary. Never contacts or writes to any account."""
import unittest,inspect
from copy import deepcopy
import alfa_target10_d_segment as previous,epoch_d_control as U
import alfa_target10_shadow as AB
import alfa_target10_d_offline as D
import mexc_multi_scanner as sc
TS=1797927000000
h=U.h
ISSUER='e'*64

def packet():
    b=dict(v=U.BORDER,authority_sha256=ISSUER,old_private_head='a'*40,old_global_ordinal=4,old_seal='f'*64,
      old_source='1'*40,old_asof_ms=TS-360000,old_book_sha256={k:h(['previous',k]) for k in 'ABCD'},
      old_status='FROZEN_NO_DISPOSITION',previous_period_outcomes=None,
      first_cap=dict(source='2'*40,run=19,job=2,marker_binding_sha256='b'*64),
      first_economic=dict(source='3'*40,parent='2'*40,run=20,asof_ms=TS),
      gap=dict(status='UNKNOWN_NOT_BACKFILLED',sources_between=1,unobserved_outcomes=None),trade_capability='SIMULATED_ONLY')
    sid=h(['ALFA_PILOT_TO_CONTINUOUS_DISTINCT_V1',ISSUER,b['old_private_head'],4,b['old_seal'],b['old_source']])
    b.update(new_segment_id=sid,model_ids=U.namespace(sid),initial_models={a:dict(book_id=U.namespace(sid)[a],opening_usdt=100,ordinal=0,economic_results=None) for a in 'ABCD'})
    return b

def control(b=None):
    b=packet() if b is None else b
    return U.from_epoch_boundary(b,expected_boundary_sha256=h(b),expected_issuer_sha256=ISSUER)
def boot(c):return U.genesis(c,expected_control_sha256=h(c),offline=True)
def native_advance(abc,ts):
    out=deepcopy(abc);feed=[(sc,{'updated_ts':ts,'instruments':[]},{},{})];AB.advance_ledger(out,feed,ts);return out,feed

def mf(prior,abc,c,feed,after,src,parent,run,ts,g):
    trans=dict(kind='VERIFIED_NEW_ABC_TRANSITION',segment_id=c['new_segment_id'],model_ids={a:c['model_ids'][a] for a in 'ABC'},
          source_sha=src,asof_ms=ts,native_feed_sha256=D.feed_digest(feed),before_sha256=D.digest(abc),after_sha256=D.digest(after))
    t=dict(kind=U.SOURCE,scope='NEW_SEGMENT_ECONOMIC_CYCLE',trade_capability='SIMULATED_ONLY',legacy_gap='UNKNOWN_UNOBSERVED',
       source_repo_id=1503999681,source_ref='refs/heads/alfa-runtime',segment_id=c['new_segment_id'],model_ids=c['model_ids'],
       control_sha256=h(c),prior_d_wrapper_sha256=h(prior),reviewed_runtime_profile_sha256='f'*64,source_sha=src,source_parent_sha=parent,
       previous_manifest_sha256=prior['previous_anchor'],ordinal=prior['ordinal']+1,cycle_id='ordinary-'+str(run),asof_ms=ts,
       native_feed_sha256=D.feed_digest(feed),prior_abc_sha256=D.digest(abc),abc_segment_id=c['new_segment_id'],
       baseline_a_model_id=c['model_ids']['A'],abc_transition=trans)
    if g:
        t['initial_source_gap']=dict(schema='AUDITED_INITIAL_SOURCE_ONLY_TO_ECONOMIC_BOUNDARY_V1',status='UNKNOWN_NOT_BACKFILLED',
             intervening_trades=None,intervening_net_usdt=None,missing_economic_ticks=None,segment_id=c['new_segment_id'],
             writer_control_sha256=h(c),source_repo_id=1503999681,source_ref='refs/heads/alfa-runtime',
             from_source_only_sha=c['source_sha'],from_asof_ms=c['source_asof_ms'],to_parent_sha=parent,to_first_economic_sha=src,
             to_asof_ms=ts,verified_merge_base=c['source_sha'],ahead_by=1,behind_by=0,immutable_ancestry_receipt_sha256='4'*64)
    return t
def step(o,abc,c,f,r):
    return U.step(o,f,abc,c,r,expected_control_sha256=h(c),expected_manifest_sha256=h(r),expected_runtime_profile_sha256='f'*64,
                 expected_abc_transition_sha256=h(r['abc_transition']),expected_initial_gap_sha256=h(r['initial_source_gap']) if 'initial_source_gap' in r else None,offline=True)
class Epoch(unittest.TestCase):
 def test_native_logic_not_rewritten(self):
    self.assertEqual(inspect.getsource(U.check_prior),inspect.getsource(previous.check_prior))
    self.assertEqual(inspect.getsource(U._unchanged_step).replace('def _unchanged_step(', 'def step(',1),inspect.getsource(previous.step))
    self.assertIs(U.check_baseline,previous.check_baseline)
 def test_genesis_is_new_no_cash(self):
    b=packet();c=control(b);s=boot(c);self.assertEqual(s['ordinal'],0);self.assertEqual(s['ledger'],D.new());self.assertEqual(s['d_opening_usdt'],100)
    self.assertEqual(s['models'],b['model_ids']);self.assertIsNone(s['verified_closed_all_costs_usdt']);self.assertEqual(s,boot(c))
    old=deepcopy(b);b['first_cap']['run']=99;self.assertNotEqual(c['boundary'],b);self.assertEqual(c['boundary'],old)
    with self.assertRaises(ValueError):U.genesis(c,expected_control_sha256=h(c))
    with self.assertRaises((KeyError,ValueError)):previous.genesis(c,expected_control_sha256=h(c),offline=True)
 def test_pin_unknown_and_old_books_not_accepted(self):
    for path,bad in [(('old_global_ordinal',),3),(('old_global_ordinal',),4.),(('old_status',),'FLAT'),(('previous_period_outcomes',),0),
       (('authority_sha256',),'b'*64),(('old_book_sha256','C'),None),(('first_cap','run'),True),(('first_cap','marker_binding_sha256'),None),
       (('first_economic','source'),'2'*40),(('first_economic','parent'),'1'*40),(('first_economic','run'),19),
       (('first_economic','asof_ms'),TS-360001),(('gap','sources_between'),True),(('gap','sources_between'),2),
       (('gap','unobserved_outcomes'),0),(('trade_capability',),'PAPER'),(('model_ids','D'),'0'*64),
       (('initial_models','B','ordinal'),False),(('initial_models','D','opening_usdt'),99),(('initial_models','A','economic_results'),0)]:
        b=packet();q=b
        for k in path[:-1]:q=q[k]
        q[path[-1]]=bad
        with self.subTest(path=path,bad=bad),self.assertRaises(ValueError):control(b)
    b=packet(); prior=h(b);b['old_book_sha256']['C']='a'*64
    with self.assertRaises(ValueError):U.from_epoch_boundary(b,expected_boundary_sha256=prior,expected_issuer_sha256=ISSUER)
 def test_first_economic_source_cannot_slide_or_use_old_anchors(self):
    c=control();g=boot(c);a=AB.new_ledger();aft,f=native_advance(a,TS)
    r=mf(g,a,c,f,aft,'3'*40,'2'*40,20,TS,True)
    for k,v in [('source_sha','7'*40),('cycle_id','ordinary-19'),('asof_ms',TS+1),('source_parent_sha','4'*40),('initial_source_gap',None)]:
        with self.subTest(k=k),self.assertRaises((ValueError,TypeError)):step(g,a,c,f,{**r,k:v})
    for k,v in [('ahead_by',2),('from_source_only_sha','9'*40),('intervening_trades',0),('behind_by',1)]:
        rr=deepcopy(r);rr['initial_source_gap'][k]=v
        with self.subTest(k=k),self.assertRaises(ValueError):step(g,a,c,f,rr)
    old=deepcopy(a);old['books']['A']['_history']=[{'opaque':'FORBIDDEN_OLD'}]
    with self.assertRaises(ValueError):step(g,old,c,f,r)
 def test_contiguous_two_new_ticks_no_old_read_no_reset(self):
    c=control();g=boot(c);a=AB.new_ledger();aft,f=native_advance(a,TS);r=mf(g,a,c,f,aft,'3'*40,'2'*40,20,TS,True);x=step(g,a,c,f,r)
    self.assertEqual(x['ordinal'],1);self.assertIsNone(x['initial_gap_receipt']['intervening_net_usdt']);self.assertEqual(g['ledger']['receipts'],[])
    aft2,f2=native_advance(aft,TS+120000);r2=mf(x,aft,c,f2,aft2,'4'*40,'3'*40,21,TS+120000,False);y=step(x,aft,c,f2,r2)
    self.assertEqual(y['ordinal'],2);self.assertEqual(y['ledger']['opening_balance_usdt'],100);self.assertEqual(y['next_abc_sha256'],D.digest(aft2))
    self.assertEqual(y['ledger']['cursor']['cycle_id'],c['model_ids']['D']+'/ordinary-21');self.assertIsNone(y['verified_closed_all_costs_usdt'])
    with self.assertRaises(ValueError):step(x,aft,c,f2,{**r2,'source_parent_sha':'2'*40})
    with self.assertRaises(ValueError):step(y,aft,c,f2,r2)
if __name__=='__main__':unittest.main()
