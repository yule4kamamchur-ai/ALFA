"""Detached PB exact count/freshness/native decision fixtures; no network."""
import unittest
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch
import os

from ops.alfa_mexc_pb_source_off import Source
from alfa_jit_pb_bridge import native_spec_digest
import alfa_jit_pb_bridge as bridge
import alfa_jit_depth_native as native
import mexc_microstructure_v164 as micro
import mexc_signal_gate_v176 as gate
import alfa_primary_depth_gate as final
from test_mexc_pb_source_off import field


def levels(bid,ask,tick,n=10):
    t=Decimal(str(tick));b=Decimal(str(bid));a=Decimal(str(ask))
    return [[str(b-i*t),10000,80+i] for i in range(n)],[[str(a+i*t),10000,80+i] for i in range(n)]


def seed_payload(sym,bid,ask,tick,stamp,n=10):
    b,a=levels(bid,ask,tick,n)
    return {'success':True,'code':0,'data':{'symbol':sym,'timestamp':stamp,'version':1,'bids':b,'asks':a}}


def _item(p,q,n):return field(1,str(p))+field(2,str(q))+field(3,n)


def pb_frame(sym,version,cts,bids=(),asks=()):
    payload=b''.join(field(1,_item(*x)) for x in asks)+b''.join(field(2,_item(*x)) for x in bids)
    payload+=field(3,version)+field(4,version)+field(6,cts)
    return field(1,sym)+field(2,'push.depth')+field(3,cts+1)+field(2016,payload)


def source_pair(c,seed,actual,*,change_count=81,cts=None):
    sym=c['symbol'];p=seed['payload'];spec=c['contract_spec'];recv=seed['receive_ms']
    s=Source(symbol=sym,generation='fixture-'+sym,tick=str(c['tick']),
        contract_size=str(spec['contractSize']),volume_step=str(spec['volUnit']),
        spec_source=native_spec_digest(c),seed_payload=p,seed_receive_ms=recv)
    stamp=actual-30 if cts is None else cts
    bid=p['data']['bids'][0]
    s.apply_frame(pb_frame(sym,2,stamp,bids=((bid[0],bid[1],change_count),)),
        receive_ms=stamp+10,apply_ms=stamp+11)
    return s,s.observe(decision_ms=actual)


class NativePBBridgeTests(unittest.TestCase):
    def fixture(self,n=10):
        import test_alfa_runtime as fx
        import mexc_profit_v168 as p
        import alfa_primary_liquidation as liq
        import alfa_primary_alt_horizon as h
        from test_native_jit_depth import NOW
        nominal=NOW;actual=NOW+500
        helper=fx.TwoRiskSlotsTests();helper.NOW=nominal;helper.p=p
        book={'_v168_asof':nominal,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS]}
        helper.book=book
        candidates=[helper.floor_candidate('LINK_USDT',score=10),helper.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8)]
        second=candidates[1];second['contract_spec']['maxLeverage']=10
        fields=second['liquidation_metadata']['fields'];fields['maxLeverage']=10;fields['riskLimitCustom'][0]['maxLeverage']=10
        seeds={};funds={}
        for c in candidates:
            sym=c['symbol']
            c.update(bid=99.99,ask=100.,quote_ts=nominal,signal_known_ts=nominal-1000,
                signal_event_key=sym+':'+str(c['side'])+':PB_MECHANICS:1',funding_rate=0.,
                model_schema=p.schema_for(c['v167_route'],'BASE'),
                liquidation_mark=liq.capture_mark({'symbol':sym,'timestamp':nominal,'bid1':99.99,
                    'ask1':100.,'fairPrice':100.},nominal))
            c['primary_target_frozen']=[c.get(k) for k in h.FIELDS]
            durl=native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'
            furl=native.ORIGIN+'/api/v1/contract/funding_rate/'+sym
            seeds[sym]={'url':durl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+110,'wire_ms':nominal+120,'receive_ms':nominal+200,'decision_ms':actual,
                'payload':seed_payload(sym,c['bid'],c['ask'],c['tick'],nominal+150,n)}
            funds[sym]={'url':furl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+10,'wire_ms':nominal+20,'receive_ms':nominal+100,
                'payload':{'success':True,'code':0,'data':{'symbol':sym,'fundingRate':0.,
                    'fairPrice':100.,'collectCycle':8,'nextSettleTime':nominal+4*3600000,'timestamp':nominal+50}}}
        transport=native.FrozenFixtureTransport({r['url']:r['payload'] for r in [*seeds.values(),*funds.values()]})
        flow={sym:micro.parse_depth(x['payload'],x['receive_ms']) for sym,x in seeds.items()}
        with patch('time.time_ns',return_value=actual*1000000):
            pairs={c['symbol']:source_pair(c,seeds[c['symbol']],actual) for c in candidates}
        return nominal,actual,book,candidates,seeds,funds,transport,flow,pairs

    def test_exact_counts_and_native_v176_same_formula_distinct_proof(self):
        nominal,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        sym=c[0]['symbol'];source,r=pairs[sym]
        self.assertEqual(r.bid_counts[0],(Decimal(str(c[0]['bid'])),81))
        self.assertEqual(r.bids[0][1],Decimal(10000))
        with patch('time.time_ns',return_value=actual*1000000):
            with bridge.fixture_scope(pairs,seeds,c,tuple(pairs),actual,transport) as scope:
                mixed,raw=scope.project(flow,seeds)
                equivalent=deepcopy(seeds[sym]['payload']);equivalent['data']['timestamp']=r.cts_ms
                equivalent['data']['bids'][0][2]=81
                rest=micro.parse_depth(equivalent,r.receive_ms)
                self.assertEqual({k:v for k,v in mixed[sym].items() if k!='depth_layout'},
                                 {k:v for k,v in rest.items() if k!='depth_layout'})
                self.assertEqual(mixed[sym]['depth_layout'],micro.PB_DEPTH_LAYOUT)
                rb=gate.flow_check(c[0],rest,book);pb=gate.flow_check(c[0],mixed[sym],book)
                self.assertEqual({k:v for k,v in rb.items() if k!='depth_layout'},
                                 {k:v for k,v in pb.items() if k!='depth_layout'})
                self.assertTrue(native._native_depth_flow_receipt_matches(raw[sym],mixed[sym],sym,actual))
                bad=deepcopy(mixed[sym]);bad['depth_qty_imbalance']=.99
                self.assertFalse(native._native_depth_flow_receipt_matches(raw[sym],bad,sym,actual))
                self.assertFalse(gate.flow_check(c[0],bad,book)['ok'])
                self.assertEqual(final.check(c[0],mixed[sym],actual,actual)['status'],'UNKNOWN')
                with bridge.final_source_lock(sym,raw[sym]):
                    witness=final.check(c[0],mixed[sym],actual,actual)
                    self.assertEqual((witness['status'],witness['source_kind'],witness['age_ms']),('PASS','PB_ENGINE_BOOK',30))
                    changed=deepcopy(c[0]);changed['bid']-=changed['tick']
                    self.assertEqual(final.check(changed,mixed[sym],actual,actual)['status'],'UNKNOWN')
                source.apply_frame(pb_frame(sym,3,actual+1),receive_ms=actual+2,apply_ms=actual+3)
                self.assertFalse(native._native_depth_flow_receipt_matches(raw[sym],mixed[sym],sym,actual))
            self.assertFalse(gate.flow_check(c[0],mixed[sym],book)['ok'])
        self.assertEqual(transport.calls,[])

    def test_unknown_full_top10_and_seed_tamper_fail_closed(self):
        _,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture(n=9)
        with patch('time.time_ns',return_value=actual*1000000):
            with self.assertRaisesRegex(ValueError,'PB_FULL_TOP10_UNKNOWN'):
                with bridge.fixture_scope(pairs,seeds,c,tuple(pairs),actual,transport):pass
        _,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        bad=deepcopy(seeds);sym=c[0]['symbol'];bad[sym]['payload']['data']['bids'][0][2]+=1
        with patch('time.time_ns',return_value=actual*1000000):
            with self.assertRaisesRegex(ValueError,'PB_FROZEN_SEED_CUSTODY'):
                with bridge.fixture_scope(pairs,bad,c,tuple(pairs),actual,transport):pass
            cc=deepcopy(c);cc[0]['contract_spec']['volUnit']*=2
            with self.assertRaisesRegex(ValueError,'PB_NATIVE_CONTRACT_CHANGED'):
                with bridge.fixture_scope(pairs,seeds,cc,tuple(pairs),actual,transport):pass

    def test_native_sequential_funded_creation_uses_pb_actual_guard_no_real_admission(self):
        import mexc_profit_v168 as p
        nominal,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        with patch.dict(os.environ,{'BZU_SIDE_HEAT':'true','BZU_SIDE_HEAT_STEPS':'1,0.5'}), \
             patch('time.time_ns',return_value=actual*1000000),patch('time.time',return_value=actual/1000):
            for x in c:x['sizing']=p.size(x,book)
            before=deepcopy((book,c,seeds,funds,flow))
            out=native.run_t1_native_financial_mechanics_fixture(book,c,flow,seeds,funds,actual,
                fixture_transport=transport,pb_sources=pairs)
            self.assertEqual((book,c,seeds,funds,flow),before)
            self.assertEqual(out['status'],'SYNTHETIC_FINANCIAL_MECHANICS_ONLY')
            self.assertIsNone(out['native_admission'])
            self.assertEqual([x['symbol'] for x in out['selected']],['LINK_USDT','SOL_USDT'])
            self.assertEqual(out['receipts'][1]['reservations_before'],out['receipts'][0]['reservations_after'])
            for r in out['receipts']:
                self.assertTrue(r['would_reserve'])
                self.assertEqual(r['native_final_depth_receipt']['source_kind'],'PB_ENGINE_BOOK')
                self.assertEqual(r['native_final_depth_receipt']['checked_ms'],actual)
                self.assertEqual(r['native_final_depth_receipt']['age_ms'],30)
                self.assertEqual(r['boundary']['status'],'DETACHED_NATIVE_WOULD_CREATE')
            self.assertLessEqual(p.reservations(out['book'],actual)[0],15.)
            self.assertLessEqual(p.reservations(out['book'],actual)[2],100.)
            self.assertEqual(transport.calls,[])
            print('NATIVE_PB_T1_SEQUENTIAL_FIXTURE',{'native_clone_would_reserve':len(out['selected']),
                'actual_book_age_ms':30,'source_kind':'PB_ENGINE_BOOK','native_admission':None,
                'actual_market_eligibility':'NOT_EVALUATED','network_requests':0})

if __name__=='__main__':unittest.main()
