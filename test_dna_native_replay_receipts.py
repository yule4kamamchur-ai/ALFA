"""Offline fixture coverage for native replay receipts; no market requests."""
import copy
import os
import unittest
from unittest.mock import patch
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_asset_dna_v171 as dna
import test_alfa_runtime as fxmod
import test_dna_limit_reachability as dnafx
import alfa_dna_native_replay_receipts as r


class NativeReplayReceiptTests(unittest.TestCase):
    def setUp(self):
        self.fx=fxmod.TwoRiskSlotsTests(methodName='runTest')
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.book=self.fx.book
        self.now=self.fx.NOW
        self.flags=patch.dict(os.environ,{'ALFA_PAPER_CAT_A_GUARDS':'false','BZU_V176_GATE':'true',
             'BZU_V176_TTL':'true','BZU_V176_LIMIT_TTL_MIN':'10','BZU_V176_LIMIT_TTL_MAX':'15'})
        self.flags.start()
        self.addCleanup(self.flags.stop)

    def native_admission(self,order='LIMIT'):
        c=self.fx.floor_candidate('LINK_USDT',order=order)
        c.update(signal_event_key='LINK_USDT:1:EVENT:12345',model_schema=p.potential_schema('SMC_ORDER_BLOCK','BASE'),
                 v167_route='SMC_ORDER_BLOCK',limit_ttl_min=15)
        self.fx.native_target(c)
        prior=copy.deepcopy(self.book)
        selected=p.admit_ranked(sc,self.book,[c],self.now,{c['symbol']:{'entry_routes':{}}},{})
        self.assertEqual(len(selected),1)
        before=copy.deepcopy(self.book)
        out=r.capture_native_placements(prior,self.book,self.now)
        self.assertEqual(self.book,before)
        self.assertEqual(out['status'],'OBSERVED_NATIVE_PLACEMENTS')
        self.assertEqual(len(out['placements']),1)
        return prior,out['placements'][0]

    def test_actual_native_ranked_placement_and_corrupt_receipt(self):
        prior,a=self.native_admission()
        self.assertEqual(a['status'],'NATIVE_PLACEMENT_OBSERVED')
        self.assertFalse(a['execution_confirmed'])
        self.assertFalse(a['individually_observed_gates'])
        self.assertLessEqual(a['economics']['portfolio_reserved_risk_usd'],7.5)
        self.assertGreaterEqual(a['economics']['v168_net_tp_usd'],10)
        self.assertEqual(r.terminal_receipt(a,self.book,self.now)['status'],'PENDING_NATIVE_LIFECYCLE')
        bad=copy.deepcopy(self.book)
        bad[p.slot('LINK_USDT')+'_active']['sizing']['primary_leverage_witness_sha256']='0'*64
        self.assertEqual(r.capture_native_placements(prior,bad,self.now)['status'],'UNKNOWN')

    def test_native_market_selection_is_not_exchange_fill(self):
        prior,a=self.native_admission('MARKET')
        self.assertEqual(a['phase'],'OPEN')
        self.assertEqual(a['opened_ts'],self.now)
        self.assertFalse(a['execution_confirmed'])
        self.assertEqual(r.capture_native_placements(self.book,self.book,self.now)['status'],'UNKNOWN')

    def test_exact_native_cost_receipt_missing_funding_and_geometry(self):
        prior,a=self.native_admission()
        ident=a['identity'];eco=a['economics'];slot=p.slot(ident['symbol'])
        after=copy.deepcopy(self.book)
        after.pop(slot+'_active')
        row={**ident,**{k:eco[k] for k in ('contracts','contract_size','contract_step','risk_usd')},
             'route':ident['order_type'],'opened_ts':self.now+60000,'closed_ts':self.now+120000,
             'gross_r':1.0,'cost_r_estimate':0.1,'funding_r':0.02,'net_r':0.88,
             'net_usd':round(0.88*eco['risk_usd'],2),'cost_status':p.GOOD_FUND,
             'close_origin':'BOT','tp1_hit':False,'quality':'AMBIGUOUS_LIMIT_FILL','reason':'TAKE_PROFIT'}
        after[slot+'_history']=[row]
        known=r.terminal_receipt(a,after,self.now+120000)
        self.assertEqual(known['status'],'NATIVE_MODEL_CLOSED')
        self.assertEqual(known['net_usdt'],row['net_usd'])
        self.assertTrue(known['cost_complete'])
        self.assertFalse(known['strict_observed_m1'])
        self.assertFalse(known['exchange_execution_confirmed'])
        for key,value in (('cost_status','ESTIMATED_EX_FUNDING'),('initial_stop',0.01),('net_usd',999),('contracts',99),('close_origin','MANUAL')):
            bad=copy.deepcopy(after);bad[slot+'_history'][0][key]=value
            self.assertEqual(r.terminal_receipt(a,bad,self.now+120000)['status'],'UNKNOWN')

    def test_unfilled_is_distinct_from_realised_trade_and_gaps_unknown(self):
        _,a=self.native_admission();ident=a['identity'];slot=p.slot(ident['symbol'])
        after=copy.deepcopy(self.book);after.pop(slot+'_active')
        self.assertEqual(r.terminal_receipt(a,after,self.now+900000)['status'],'UNKNOWN')
        row={**ident,'stop':ident['initial_stop'],'ts':self.now+900000,
             'reason':'LIMIT_EXPIRED','quality':'OBSERVED_M1'}
        after[slot+'_unfilled']=[row]
        term=r.terminal_receipt(a,after,self.now+900000)
        self.assertEqual(term['status'],'NATIVE_LIMIT_UNFILLED')
        self.assertIsNone(term['net_usdt'])
        self.assertEqual(term['opportunity_net_usdt'],0.)
        row['quality']='DATA_GAP'
        self.assertEqual(r.terminal_receipt(a,after,self.now+900000)['status'],'UNKNOWN')

    def test_actual_native_ttl_and_alternate_identity(self):
        c,series,z,now=dnafx.fixture()
        c['signal_event_key']='APT_USDT:1:EVENT:123'
        with patch.dict(os.environ,{'ALFA_PAPER_QUIET_HOURS':'false'}):
            baseline,_=dna.displaced(c,series,z,now)
            self.assertTrue(baseline)
            self.assertEqual(r.native_limit_expiry(baseline[0],now),now+900000)
            receipt={}
            variants,why=r.native_reachability_displaced(dna.displaced,c,series,z,now,receipt)
        self.assertEqual(why,'V171_DISPLACED_LIMIT')
        self.assertEqual(receipt['expected_expiry_ms'],now+900000)
        self.assertEqual(receipt['status'],'CONDITIONAL_HISTORICAL_SCREEN')
        self.assertEqual(len(variants),1)
        v=variants[0]
        identity={**{k:v[k] for k in ('symbol','side','signal_event_key','signal_id','v167_route','order_type','entry')},'initial_stop':v['stop']}
        witness={'status':'NATIVE_PLACEMENT_OBSERVED','identity':identity,'expires_ts':now+900000}
        self.assertEqual(r.placement_ttl_status(receipt,witness),'MATCH')
        witness['expires_ts']-=1
        self.assertEqual(r.placement_ttl_status(receipt,witness),'MISMATCH')
        witness['identity']['signal_event_key']='OTHER'
        self.assertEqual(r.placement_ttl_status(receipt,witness),'UNKNOWN')

    def test_bounded_delta_exact_native_book_and_no_baseline_mutation(self):
        prior,a=self.native_admission()
        model=copy.deepcopy(self.book)
        saved=copy.deepcopy(prior)
        kwargs=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        delta=r.make_model_book_delta(prior,model,'1'*40,'2'*40,**kwargs)
        self.assertEqual(delta['status'],'READY_EXACT_MODEL_DELTA')
        rebuilt=r.restore_model_book_delta(prior,delta,'1'*40,'2'*40,**kwargs)
        self.assertEqual(rebuilt,model)
        self.assertEqual(prior,saved)
        self.assertEqual(r.capture_native_placements(prior,rebuilt,self.now)['placements'][0],a)
        wrong=copy.deepcopy(prior);wrong['extra']='changed'
        self.assertIsNone(r.restore_model_book_delta(wrong,delta,'1'*40,'2'*40,**kwargs))
        self.assertIsNone(r.restore_model_book_delta(prior,delta,'1'*40,'3'*40,**kwargs))
        self.assertIsNone(r.restore_model_book_delta(prior,delta,'1'*40,'2'*40,source_frame_sha256='b'*64,nominal_asof=self.now))
        tampered=copy.deepcopy(delta);tampered['model_book_sha256']='0'*64
        self.assertIsNone(r.restore_model_book_delta(prior,tampered,'1'*40,'2'*40,**kwargs))

    def test_delta_splice_exact_and_no_large_raw_or_secret_state(self):
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        a={'history':[{'x':1},{'x':2},{'x':3}],'slots':{'x':1},'type':1}
        b={'history':[{'x':1},{'x':4},{'x':5},{'x':3}],'slots':{'y':2},'type':1.0}
        d=r.make_model_book_delta(a,b,'1'*40,'2'*40,**opts)
        self.assertEqual(d['status'],'READY_EXACT_MODEL_DELTA')
        self.assertTrue(any(o['op']=='splice' for o in d['ops']))
        self.assertEqual(r.restore_model_book_delta(a,d,'1'*40,'2'*40,**opts),b)
        order_a={'zed':{'a':1,'b':2},'first':3};order_b={'first':3,'zed':{'b':2,'a':1}}
        q=r.make_model_book_delta(order_a,order_b,'1'*40,'2'*40,**opts)
        self.assertEqual(q['status'],'READY_EXACT_MODEL_DELTA')
        self.assertTrue(any(op['op']=='dict_order' and op['path']==[] for op in q['ops']))
        replay=r.restore_model_book_delta(order_a,q,'1'*40,'2'*40,**opts)
        self.assertEqual(r._json_bytes(replay),r._json_bytes(order_b))
        self.assertIsNone(r.restore_model_book_delta(order_b,q,'1'*40,'2'*40,**opts))
        for bad in ({'candles_1m':[1]}, {'x':{'apiKey':'not-a-real-key'}}, {'x':'x'*20000},
                    {str(i):i for i in range(r.DELTA_MAX_OPS+1)}):
            self.assertEqual(r.make_model_book_delta({},bad,'1'*40,'2'*40,**opts)['status'],'UNKNOWN')

    def test_recover_original_witness_after_native_runner_move(self):
        _,a=self.native_admission('MARKET')
        meta={k:a[k] for k in ('identity_sha256','witness_sha256','economics','phase','expires_ts')}
        meta['status']='DETACHED_MODEL_PLACEMENT'
        active=self.book[p.slot('LINK_USDT')+'_active']
        active['stop']=active['entry']+.1
        active['tp']+=.5
        saved=copy.deepcopy(self.book)
        recovered=r.recover_admission(meta,self.book)
        self.assertIsNotNone(recovered)
        self.assertEqual(recovered['identity'],a['identity'])
        self.assertEqual(recovered['current_model_tp'],active['tp'])
        self.assertEqual(self.book,saved)
        bad=copy.deepcopy(meta);bad['identity_sha256']='0'*64
        self.assertIsNone(r.recover_admission(bad,self.book))
        bad=copy.deepcopy(meta);bad['economics']['v168_net_tp_usd']+=1
        self.assertIsNone(r.recover_admission(bad,self.book))


if __name__=='__main__':
    unittest.main()
