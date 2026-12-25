"""Final primary Depth-age gate, native PAPER fixture only; no network."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
import alfa_primary_depth_gate as dg
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import test_alfa_runtime as stock


class PrimaryFinalDepthTests(unittest.TestCase):
    def setUp(self):
        self.fx=stock.TwoRiskSlotsTests(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups);self.book=self.fx.book;self.now=self.fx.NOW
        flags=patch.dict(os.environ,{'ALFA_PAPER_CAT_A_GUARDS':'false'})
        flags.start();self.addCleanup(flags.stop)

    def candidate(self,order='MARKET',symbol='LINK_USDT'):
        c=self.fx.floor_candidate(symbol,order=order)
        c.update(signal_event_key=f'{symbol}:1:EVENT:12345',v167_route='SMC_ORDER_BLOCK',
                 model_schema=p.potential_schema('SMC_ORDER_BLOCK','BASE'),
                 alpha_limit_strict=True,limit_ttl_min=15)
        return self.fx.native_target(c)

    def snapshot(self,age=2000,symbol='LINK_USDT'):
        return dict(symbol=symbol,depth_ts=self.now-age,depth_received_ts=self.now-100,
                    best_bid=99.99,best_ask=100.,depth_layout=dg.REST_DEPTH_LAYOUT)

    def attempt(self,c,snapshot,actual,book=None):
        book=self.book if book is None else book
        diag={c['symbol']:{'entry_routes':{}}};reject={}
        with patch.object(sc.time,'time_ns',return_value=actual*1000000):
            selected=p.admit_ranked(sc,book,[c],self.now,diag,{},None,reject,
                  primary_depth_required=True,primary_depth_snapshots={c['symbol']:snapshot} if snapshot is not None else {})
        return selected,reject,diag

    def test_strict_source_clock_wall_boundary_and_unknown(self):
        c=self.candidate();s=self.snapshot()
        self.assertEqual(dg.check(c,s,self.now,self.now)['status'],'PASS')
        self.assertEqual(dg.check(c,s,self.now,self.now+1)['reason'],dg.STALE)
        for bad in (None,{}, {**s,'depth_ts':self.now+1}, {**s,'depth_received_ts':self.now+1},
                    {**s,'depth_received_ts':s['depth_ts']-1},{**s,'depth_ts':True},
                    {**s,'best_bid':100.}, {**s,'best_ask':float('nan')},
                    {**s,'depth_layout':'UNKNOWN'}, {**s,'symbol':'SOL_USDT'}):
            self.assertEqual(dg.check(c,bad,self.now,self.now)['reason'],dg.UNKNOWN)
        self.assertEqual(dg.check(c,s,self.now,self.now-1)['reason'],dg.UNKNOWN)

    def test_native_market_and_limit_actual_creation_gate_2000_2001(self):
        for order in ('MARKET','LIMIT'):
            with self.subTest(order=order):
                c=self.candidate(order);fresh=deepcopy(self.book)
                picked,reject,_=self.attempt(c,self.snapshot(),self.now,fresh)
                self.assertEqual(len(picked),1);self.assertFalse(reject)
                a=fresh[p.slot(c['symbol'])+'_active']
                self.assertEqual(a['phase'],'OPEN' if order=='MARKET' else 'PENDING_LIMIT')
                proof=a['primary_depth_admission']
                self.assertEqual((proof['source_kind'],proof['age_ms'],proof['status']),('REST_SYSTEM',2000,'PASS'))
                self.assertEqual(proof['checked_ms'],self.now)
                self.assertEqual(proof['attempt_ordinal'],1)
                self.assertEqual(dg.report([c],picked)['records'][0]['selected'],True)
                # Even though the same snapshot is exactly 2s at nominal
                # scan time, the second native size and actual creation time
                # can make it stale. No order/consumed signal is written.
                for snap,clock,reason in ((self.snapshot(),self.now+1,dg.STALE),(None,self.now,dg.UNKNOWN)):
                    b=deepcopy(self.book);x=self.candidate(order)
                    before=deepcopy(b.get('consumed_signals',{}))
                    picked,reject,diag=self.attempt(x,snap,clock,b)
                    self.assertFalse(picked);self.assertFalse(p.positions(b))
                    self.assertEqual(reject[id(x)],reason)
                    self.assertEqual(diag[x['symbol']]['entry_routes'][x['v167_route']],reason)
                    self.assertEqual(b.get('consumed_signals',{}),before)
                    self.assertEqual(b.get('admissions',0),0)
                    self.assertEqual(dg.report([x],[])['records'][0]['reason'],reason)

    def test_stale_replacement_keeps_original_pending_reservation(self):
        old=self.fx.put(self.fx.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
        before=deepcopy(self.book);pick=self.candidate('MARKET','SOL_USDT')
        final={}
        with patch.object(p,'market_beats_pending',return_value=True),patch.object(sc.time,'time_ns',return_value=(self.now+1)*1000000):
            rec=p.admit_market_replacement(sc,self.book,old,pick,self.now,p.budget(self.book),
                    final_rejections=final,primary_depth_required=True,
                    primary_depth_snapshot=self.snapshot(symbol='SOL_USDT'))
        self.assertIsNone(rec)
        self.assertEqual(final[id(pick)],dg.STALE)
        self.assertEqual(self.book,before)
        self.assertIs(self.book[p.slot('LINK_USDT')+'_active'],old)
        self.assertNotIn(p.slot('SOL_USDT')+'_active',self.book)
        self.assertEqual(pick['primary_depth_admission']['reason'],dg.STALE)

    def test_existing_limit_native_fill_ignores_new_admission_gate(self):
        c=self.candidate('LIMIT')
        picked,_,_=self.attempt(c,self.snapshot(),self.now)
        self.assertEqual(len(picked),1)
        key=p.slot(c['symbol']);a=self.book[key+'_active']
        sizing=deepcopy(a['sizing']);consumed=deepcopy(self.book['consumed_signals'])
        end=self.now+60000
        item={'symbol':c['symbol'],'cluster':'CRYPTO','tick':.01,'price':100.,
              'bid':99.99,'ask':100.,'quote_valid':False,'quote_ts':end,'trend_tick_valid':True,
              'candles_1m':[{'t':self.now//1000,'o':100.1,'h':100.2,'l':99.9,'c':100.}],
              'funding_events':[],'funding_history_incomplete':False}
        sc._advance_single_slot(key,sc._slot_group('CRYPTO'),{'instruments':[item]},self.book,
                                now_ms=end,advance_only=True,primary_depth_required=True,primary_depth_snapshot=None)
        self.assertEqual(self.book[key+'_active']['phase'],'OPEN')
        self.assertEqual(self.book[key+'_active']['sizing'],sizing)
        self.assertEqual(self.book['consumed_signals'],consumed)
        self.assertEqual(self.book['admissions'],1)

    def test_native_update_default_routes_final_pool_to_actual_wall_gate(self):
        # Seed one structurally approved synthetic contender at the genuine
        # final eligible pool boundary. Keep actual p.update wiring, native
        # ranking, size/CatA/floor and scanner creation guard unmocked.
        import alfa_runtime as runtime
        with patch.dict(os.environ),patch('time.time',return_value=self.now/1000),patch('time.time_ns',return_value=(self.now+1)*1000000):
            runtime._paper_environment()
            os.environ['ALFA_PAPER_CAT_A_GUARDS']='false'
            os.environ.pop('GITHUB_RUN_ID',None)
            state=sc.run_scan(fetcher=stock.fixture,now_ms=self.now,memory={},apply_locks=False,primary_profit=True)
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            candidate=self.candidate('LIMIT')
            flow[candidate['symbol']]=self.snapshot()
            original=p.admit_ranked
            calls=[]
            def seed(sc_,book,eligible,now,diag,cancels,replaceable=None,final_rejections=None,**kw):
                self.assertIs(kw.get('primary_depth_required'),True)
                self.assertEqual(kw['primary_depth_snapshots'][candidate['symbol']],self.snapshot())
                calls.append(now)
                # Exactly one fixture nomination is used; this does not
                # assert profitability or the natural detector's eligibility.
                eligible.clear();eligible.append(candidate)
                return original(sc_,book,eligible,now,diag,cancels,replaceable,final_rejections,**kw)
            with patch.object(p,'admit_ranked',side_effect=seed):
                result=p.update(sc,self.book,state,inputs,allow_new=True,flow=flow)
            self.assertEqual(calls,[self.now])
            self.assertFalse(p.positions(self.book))
            report=result['primary_depth_final_gate']
            self.assertEqual(report['attempts'],1)
            self.assertEqual(report['counts'],{'PASS':0,'STALE':1,'UNKNOWN':0})
            self.assertEqual(report['records'][0]['reason'],dg.STALE)
            self.assertEqual(report['records'][0]['age_ms'],2001)
            self.assertEqual(report['records'][0]['checked_ms'],self.now+1)
            self.assertEqual(report['records'][0]['variant_sha256'],dg.variant_id(candidate))
            self.assertEqual(result['admissions'],0)


if __name__=='__main__':
    unittest.main()
