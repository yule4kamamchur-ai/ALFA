import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from research import shadow72 as m

START=1798405000000
BASE_REF='a'*40
REF1='b'*40
REF2='c'*40
REF3='d'*40

def config():
    return dict(schema=m.SCHEMA,base_sha=m.BASE,enabled=True,flags={p:True for p in m.PRS},
                start_ms=START,deadline_ms=START+m.DURATION,epoch_id='test',anchor_ref=BASE_REF)

def fixture(ref,parent,ts,run,row=None):
    s=dict(updated_ts=ts,instruments=[] if row is None else [row],health=dict(
        source='GITHUB_ACTIONS',run_attempt='1',run_id=str(run),status='OK',errors=0,
        market_transport={'totals':{p:{'http_429':0,'api_429':0} for p in ('INITIAL','JIT')}}),main_summary=dict(decision_audit=dict(
        native_dna_ab_receipts=dict(source_build_sha=m.BASE,mode='PASSIVE_NATIVE_BASELINE_RECEIPTS_ONLY',
        session_id='ALFA_PAPER_CLEAN_START_20261223_V2',asof_ts=ts),base_context_diag=dict(status='OBSERVED',records=[],omitted=0),
        target_outcomes={'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE':2})))
    data=json.dumps(s,separators=(',',':')).encode()
    e=dict(ref=ref,parent_ref=parent,blob=m.git_blob(data),run=dict(query_build=m.BASE,query_event='workflow_dispatch',
        workflow_id=m.WORKFLOW_ID,name=m.WORKFLOW_NAME,status='completed',conclusion='success',id=run))
    return e,s,data

def position(peak=0.2):
    return dict(symbol='SYNTHETIC',signal_id='test',side=1,phase='OPEN',opened_ts=START+1,
        v167_route='SMC_FVG',entry=10.,initial_stop=9.,stop=9.,tp=12.,order_type='MARKET',tick=.01,
        v171_runner=True,tp1_enabled=False,be_armed=False,price=10.2,peak_r=peak,chart_candles_1m=[],
        candles_5m=[],candles_15m=[])

class Shadow72Tests(unittest.TestCase):
    def test_off_and_expiry_do_not_read(self):
        c=config()
        with patch.object(m,'capture_positions',side_effect=AssertionError):
            c['enabled']=False
            cp,r,changed=m.run(c,{'records':[None]},now=START+1,loader=lambda e: self.fail('read'))
            self.assertEqual(r['status'],'OFF');self.assertFalse(changed)
            c['enabled']=True
            cp,r,changed=m.run(c,{'records':[None]},now=c['deadline_ms'],loader=lambda e:self.fail('read'))
            self.assertEqual(r['status'],'EXPIRED');self.assertFalse(changed)
            cp,r,changed=m.run(c,{'records':[None]},now=START-1,loader=lambda e:self.fail('read'))
            self.assertEqual(r['status'],'NOT_STARTED');self.assertFalse(changed)

    def test_native_source_and_chain(self):
        a,s,_=fixture(REF1,BASE_REF,START+100,1)
        original=deepcopy(s)
        cp,r,c=m.run(config(),{'records':[a]},now=START+200,loader=lambda _:s)
        self.assertEqual(r['status'],'ON');self.assertEqual(r['scans'],1)
        self.assertEqual(r['pr167']['funded_unavailable_variants'],2)
        self.assertEqual(r['errors'],{p:0 for p in m.PRS})
        self.assertEqual(s,original)
        for field,value in (('source','LOCAL'),('run_attempt','2'),('run_id','9')):
            b=deepcopy(s);b['health'][field]=value
            with self.assertRaises(ValueError):
                m.run(config(),{'records':[a]},now=START+200,loader=lambda _:b)
        broken=deepcopy(a);broken['parent_ref']=REF3
        with self.assertRaisesRegex(ValueError,'NONCONTIGUOUS'):
            m.run(config(),{'records':[broken]},now=START+200,loader=lambda _:s)
        broken=deepcopy(a);broken['run']['conclusion']='failure'
        with self.assertRaisesRegex(ValueError,'WORKFLOW'):
            m.run(config(),{'records':[broken]},now=START+200,loader=lambda _:s)

    def test_context_no_score_dedup_and_independent_flags(self):
        a,s,_=fixture(REF1,BASE_REF,START-1,1)
        b,t,_=fixture(REF2,REF1,START+100,2,position())
        c=config();c['flags']['pr168']=False;c['flags']['pr163']=False
        states={a['ref']:s,b['ref']:t}
        cp,r,changed=m.run(c,{'records':[a,b]},now=START+200,loader=lambda e:states[e['ref']])
        self.assertEqual(r['scans'],1);self.assertEqual(r['context_scans'],1)
        self.assertEqual(r['pr167']['funded_unavailable_variants'],2)
        self.assertEqual(r['pr168']['observation_n'],0)
        cp2,r2,changed=m.run(c,{'records':[a,b]},cp,now=START+300,loader=lambda e:self.fail('repeat'))
        self.assertEqual(cp,cp2);self.assertFalse(changed)
        self.assertEqual(r2['scans'],1)

    def test_error_containment_and_no_shared_mutation(self):
        a,s,_=fixture(REF1,BASE_REF,START+500,1,position(1.1)); original=deepcopy(s)
        def broken(cp,state,active,c):
            cp['pr167']['funded_unavailable_variants']=999
            raise RuntimeError('failure')
        with patch.object(m,'observe167',side_effect=broken):
            cp,r,changed=m.run(config(),{'records':[a]},now=START+1000,loader=lambda _:s)
        self.assertEqual(s,original)
        self.assertEqual(r['errors'],dict(pr167=1,pr168=0,pr163=0))
        self.assertEqual(r['pr167']['funded_unavailable_variants'],0)
        self.assertEqual(r['pr168']['observation_n'],1)
        self.assertEqual(r['pr163']['threshold_observations'],{'1.0':1})
        self.assertEqual(r['pr163']['probe_status'],{'BE_NOT_ARMED':1})
        self.assertEqual(r['pr163']['paired_n'],0)
        for name in m.METRICS:self.assertIsNone(r['pr163'][name])

    def test_threshold_not_retroactive_or_duplicate(self):
        q=position(1.1);q['opened_ts']=START-60000
        a,s,_=fixture(REF1,BASE_REF,START-100,1,q)
        b,t,_=fixture(REF2,REF1,START+100,2,q)
        c,u,_=fixture(REF3,REF2,START+200,3,{**q,'peak_r':1.6})
        states={e['ref']:x for e,x in [(a,s),(b,t),(c,u)]}
        cp,r,_=m.run(config(),{'records':[a,b,c]},now=START+500,loader=lambda e:states[e['ref']])
        self.assertEqual(r['pr163']['threshold_observations'],{'1.5':1})
        self.assertEqual(r['pr163']['preexisting_unattributed'],0)
        self.assertEqual(r['pr163']['paired_n'],0)

    def test_hash_and_private_checkpoint(self):
        e,s,data=fixture(REF1,BASE_REF,START+100,1)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);src=d/(REF1+'.json');src.write_bytes(data)
            self.assertEqual(m.read_source(e,d),s)
            src.write_bytes(data+b' ')
            with self.assertRaisesRegex(ValueError,'SOURCE_BLOB'):m.read_source(e,d)
            p=d/'checkpoint.json';m.write_private(p,{'sample':True})
            self.assertEqual(json.loads(p.read_bytes()),{'sample':True})
            self.assertEqual(p.stat().st_mode&0o777,0o600)

    def test_invalid_time_and_config_no_backdate(self):
        a,s,_=fixture(REF1,BASE_REF,START+500,1)
        with self.assertRaisesRegex(ValueError,'CLOCK'):
            m.run(config(),{'records':[a]},now=START+100,loader=lambda _:s)
        c=config();c['deadline_ms']+=1
        with self.assertRaisesRegex(ValueError,'WINDOW'):
            m.run(c,{},now=START+500)
        cp,r,_=m.run(config(),{'records':[a]},now=START+1000,loader=lambda _:s)
        c=config();c['start_ms']+=1;c['deadline_ms']+=1
        with self.assertRaisesRegex(ValueError,'CHECKPOINT'):
            m.run(c,{},cp,now=START+1000)

    def test_initial_unclean_not_counted_and_context_old_build(self):
        a,s,_=fixture(REF1,BASE_REF,START+100,1)
        s['health']['errors']=1
        b,t,_=fixture(REF2,REF1,START+200,2)
        states={REF1:s,REF2:t}
        cp,r,_=m.run(config(),{'records':[a,b]},now=START+500,loader=lambda e:states[e['ref']])
        self.assertEqual(r['scans'],1);self.assertEqual(r['initial_unclean'],1)
        c,u,_=fixture(REF3,REF2,START-100,3)
        old='431bceadc03caf784e22024e60cfff6dbb441737'
        c['run']['query_build']=old;u['main_summary']['decision_audit']['native_dna_ab_receipts']['source_build_sha']=old
        self.assertEqual(m.verified(c,u,context=True),'3')
        with self.assertRaises(ValueError):m.verified(c,u)

    def test_rollback_is_latched_with_no_reads(self):
        a,s,_=fixture(REF1,BASE_REF,START+100,1,position(.2))
        c=config();cp,r,_=m.run(c,{'records':[a]},now=START+200,loader=lambda _:s)
        c['flags']['pr163']=False
        cp,r,changed=m.run(c,{},cp,now=START+300,loader=lambda _:self.fail('read'))
        self.assertTrue(changed);self.assertFalse(r['latched_flags']['pr163'])
        c['flags']['pr163']=True
        with self.assertRaisesRegex(ValueError,'FLAG_REACTIVATION'):
            m.run(c,{},cp,now=START+400)
        c['flags']['pr163']=False;c['enabled']=False
        cp,r,changed=m.run(c,{},cp,now=START+500,loader=lambda _:self.fail('read'))
        self.assertTrue(changed);self.assertEqual(r['status'],'OFF')
        c['enabled']=True
        with self.assertRaisesRegex(ValueError,'FLAG_REACTIVATION'):
            m.run(c,{},cp,now=START+600)

    def test_context_is_ancestor_and_once_only(self):
        a,s,_=fixture(REF1,BASE_REF,START-10,1)
        a['verified_ancestor_of']=BASE_REF
        cp,r,_=m.run(config(),{'context':[a]},now=START+10,loader=lambda _:s)
        self.assertEqual(r['context_scans'],1);self.assertEqual(r['scans'],0)
        with self.assertRaisesRegex(ValueError,'CONTEXT_AFTER_START'):
            m.run(config(),{'context':[a]},cp,now=START+20,loader=lambda _:s)
        a['verified_ancestor_of']=REF2
        with self.assertRaisesRegex(ValueError,'CONTEXT_ANCESTRY'):
            m.run(config(),{'context':[a]},now=START+10,loader=lambda _:s)

    def test_structural_formula_pure(self):
        step=300000; end=15*step
        rows=[]
        for i in range(15):
            low=10 if i!=6 else 9
            rows.append(dict(t=i*step//1000,o=11,h=12,l=low,c=11))
        before=deepcopy(rows)
        levels=list(m._levels(rows,5,end,1,1,.01))
        self.assertEqual(rows,before)
        self.assertEqual(len(levels),1)
        self.assertEqual(levels[0]['pivot_ts'],6*step)
        self.assertEqual(levels[0]['confirmed_ts'],9*step)
        self.assertLess(levels[0]['stop'],9)
        self.assertEqual(list(m._levels(rows[:-1],5,end,1,1,.01)),[])

if __name__=='__main__':unittest.main()
