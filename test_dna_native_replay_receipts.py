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
                 v167_route='SMC_ORDER_BLOCK',limit_ttl_min=15,
                 alpha_limit_strict=True) # exact native prev.prepare contract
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
        a={'v168_probe_history':[{'x':1},{'x':2},{'x':3}],'consumed_signals':{'x':1},'mdd':1}
        b={'v168_probe_history':[{'x':1},{'x':4},{'x':5},{'x':3}],'consumed_signals':{'y':2},'mdd':1.0}
        d=r.make_model_book_delta(a,b,'1'*40,'2'*40,**opts)
        self.assertEqual(d['status'],'READY_EXACT_MODEL_DELTA')
        self.assertTrue(any(o['op']=='splice' for o in d['ops']))
        self.assertEqual(r.restore_model_book_delta(a,d,'1'*40,'2'*40,**opts),b)
        order_a={'consumed_signals':{'a':1,'b':2},'cycles':3};order_b={'cycles':3,'consumed_signals':{'b':2,'a':1}}
        q=r.make_model_book_delta(order_a,order_b,'1'*40,'2'*40,**opts)
        self.assertEqual(q['status'],'READY_EXACT_MODEL_DELTA')
        self.assertTrue(any(op['op']=='dict_order' and op['path']==[] for op in q['ops']))
        replay=r.restore_model_book_delta(order_a,q,'1'*40,'2'*40,**opts)
        self.assertEqual(r._json_bytes(replay),r._json_bytes(order_b))
        self.assertIsNone(r.restore_model_book_delta(order_b,q,'1'*40,'2'*40,**opts))
        for bad,reason in (
            ({'candles_1m':[1]},'DELTA_FORBIDDEN_PATH'),
            ({'consumed_signals':{'apiKey':'not-a-real-key'}},'DELTA_FORBIDDEN_PATH'),
            ({'consumed_signals':'x'*20000},'DELTA_VALUE_CAP'),
            ({'consumed_signals':{str(i):i for i in range(r.DELTA_MAX_OPS+1)}},'DELTA_SOURCE_OR_CAP_UNKNOWN'),
            ({'unreviewed_native_key':1},'DELTA_SCOPE_UNKNOWN')):
            result=r.make_model_book_delta({},bad,'1'*40,'2'*40,**opts)
            # A new mapping may be one set operation; exercise op cap via
            # an existing mapping instead.
            if reason=='DELTA_SOURCE_OR_CAP_UNKNOWN':
                result=r.make_model_book_delta({'consumed_signals':{}},bad,'1'*40,'2'*40,**opts)
                reason='DELTA_OP_CAP'
            self.assertEqual(result['status'],'UNKNOWN')
            self.assertEqual(result['reason'],reason)
            self.assertNotIn('ops',result)

    def test_value_cap_exact_sanitized_opt_in_preserves_original_delta(self):
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        a={'consumed_signals':{'x':1}}
        b={'consumed_signals':'private-fixture-'*1500}
        slow={'v168_probe_history':[]}
        large={'v168_probe_history':['fixture'*3000]}
        keys={('exact_fixture_'+str(i).zfill(4)+'x'*75):i for i in range(240)}
        order_a={'consumed_signals':keys};order_b={'consumed_signals':dict(reversed(list(keys.items())))}
        for before,after,op,field,cls,encoded in (
            (a,b,'set','value','NATIVE_OTHER',len(r._json_bytes(b['consumed_signals']))),
            (slow,large,'splice','values','NATIVE_PROBES',len(r._json_bytes(large['v168_probe_history']))),
            (order_a,order_b,'dict_order','keys','NATIVE_OTHER',len(r._json_bytes(list(order_b['consumed_signals']))))):
            measurement={}
            frozen=copy.deepcopy((before,after))
            plain=r.make_model_book_delta(before,after,'1'*40,'2'*40,**opts)
            diagnosed=r.make_model_book_delta(before,after,'1'*40,'2'*40,value_measure=measurement,**opts)
            self.assertEqual(plain,diagnosed)
            self.assertEqual(plain['reason'],'DELTA_VALUE_CAP')
            self.assertEqual((before,after),frozen)
            self.assertEqual(measurement,dict(status='OBSERVED_SANITIZED_VALUE_CAP',operation=op,field=field,
                path_class=cls,value_type='STRING' if op=='set' else 'LIST',encoded_bytes=encoded,limit_bytes=r.DELTA_MAX_VALUE_BYTES))
            self.assertNotIn('fixture',str(measurement))
            self.assertNotIn('ops',diagnosed)
        m={}
        d=r.make_model_book_delta({'cycles':1},{'cycles':2},'1'*40,'2'*40,value_measure=m,**opts)
        self.assertEqual(d['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(m,{'status':'NOT_EVALUATED'})
        with self.assertRaisesRegex(ValueError,'DELTA_VALUE_MEASUREMENT_SCOPE'):
            r.make_model_book_delta({},b,'1'*40,'2'*40,value_measure=m,**opts)

    def test_exact_market_funnel_aggregate_only_privacy_exception(self):
        from alfa_market_diagnostics import MarketCycle
        group=MarketCycle(self.now).report()['by_raw_and_target_order']['MARKET']
        base={'last_summary':{'decision_audit':{'market_limit_funnel':{'by_raw_and_target_order':{'MARKET':group}}}}}
        model=copy.deepcopy(base)
        dst=model['last_summary']['decision_audit']['market_limit_funnel']['by_raw_and_target_order']['MARKET']
        dst['raw_observations']=1;dst['raw_outcomes']['NATIVE_TEST']=1
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        delta=r.make_model_book_delta(base,model,'1'*40,'2'*40,**opts)
        self.assertEqual(delta['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(r.restore_model_book_delta(base,delta,'1'*40,'2'*40,**opts),model)
        # Whole ancestor addition validates the same exact nested schema.
        delta=r.make_model_book_delta({},model,'1'*40,'2'*40,**opts)
        self.assertEqual(delta['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(r.restore_model_book_delta({},delta,'1'*40,'2'*40,**opts),model)
        for bad in ({'last_summary':{'MARKET':{'raw_observations':1}}},
                    {'last_summary':{'market':{'raw_observations':1}}}):
            result=r.make_model_book_delta({},bad,'1'*40,'2'*40,**opts)
            self.assertEqual(result['reason'],'DELTA_RAW_SOURCE_SHAPE')
            self.assertEqual(result['privacy_diagnostic']['kind'],'RAW_CONTAINER_VALUE')
            self.assertEqual(set(result['privacy_diagnostic']),{'kind','path_class','structure_sha256'})
            self.assertNotIn('MARKET',str(result['privacy_diagnostic']))
        for bad_value in ({'raw':1},[1],-1,True,'secret'):
            malformed=copy.deepcopy(model)
            malformed['last_summary']['decision_audit']['market_limit_funnel']['by_raw_and_target_order']['MARKET']['raw_outcomes']['INVALID']=bad_value
            result=r.make_model_book_delta(base,malformed,'1'*40,'2'*40,**opts)
            self.assertEqual(result['privacy_diagnostic']['kind'],'DISPLAY_MARKET_COUNTER_SCHEMA')
        malformed=copy.deepcopy(model)
        malformed['last_summary']['decision_audit']['market_limit_funnel']['by_raw_and_target_order']['MARKET']['raw_outcomes']['arbitrary human text']=1
        result=r.make_model_book_delta(base,malformed,'1'*40,'2'*40,**opts)
        self.assertEqual(result['privacy_diagnostic']['kind'],'DISPLAY_MARKET_COUNTER_SCHEMA')

    def test_funded_preview_joint_legacy_and_strict_public_delta(self):
        from alfa_market_diagnostics import MarketCycle,PREVIEW_JOINT_VERSION
        cycle=MarketCycle(self.now)
        candidate={'symbol':'SOL_USDT','side':1,'signal_event_key':'SOL_USDT:1:EVENT:9',
            'order_type':'MARKET','entry':100.,'stop':98.,'tp':104.,
            'signal_id':'fixture','v167_route':'SMC_ORDER_BLOCK','model_schema':'fixture'}
        cycle.target(0,candidate,{'reference_money_ok':True,'money_ok':True},
            'ALFA_WEAK_ROUTE_PAPER_V1',[set()]*6,{},[])
        groups=cycle.report()['by_raw_and_target_order']
        def root(g):return {'last_summary':{'decision_audit':{'market_limit_funnel':{'by_raw_and_target_order':g}}}}
        model=root(groups)
        legacy=copy.deepcopy(groups)
        for g in legacy.values():g.pop('funded_preview_pass_joint')
        base=root(legacy);opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        delta=r.make_model_book_delta(base,model,'1'*40,'2'*40,**opts)
        self.assertEqual(delta['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(r.restore_model_book_delta(base,delta,'1'*40,'2'*40,**opts),model)
        self.assertTrue(all(r._market_count_bucket(g) for g in legacy.values()))
        for order in ('MARKET','LIMIT','UNKNOWN'):
            for bad in (
                {'version':'OTHER'},
                {'observations':True},
                {'expected_funded_preview_pass':99},
                {'unknown_reason_observations':1},
                {'status':'UNKNOWN_REASON_PRESENT'},
                {'status':'UNSUPPORTED'},
                {'status':'OBSERVED','by_stage_and_reason':{'PRE_FINAL_NOT_ELIGIBLE':{'PRIVATE_SIGNAL_123':1}}},
                {'by_stage_and_reason':{'UNKNOWN_STAGE':{'ALFA_WEAK_ROUTE_PAPER_V1':1}}},
                {'by_stage_and_reason':{'PRE_FINAL_NOT_ELIGIBLE':{'UNKNOWN_REASON':{'raw':1}}}},
                {'by_stage_and_reason':{'PRE_FINAL_NOT_ELIGIBLE':{'ALFA_WEAK_ROUTE_PAPER_V1':0}}},
                {'by_stage_and_reason':{'PRE_FINAL_NOT_ELIGIBLE':{'ALFA_PRIMARY_GROSS_RR_LT_2_00':1}}},
                {'extra':1},
            ):
                malformed=copy.deepcopy(model)
                joint=malformed['last_summary']['decision_audit']['market_limit_funnel']['by_raw_and_target_order'][order]['funded_preview_pass_joint']
                joint.update(bad)
                fail=r.make_model_book_delta(base,malformed,'1'*40,'2'*40,**opts)
                self.assertEqual(fail['reason'],'DELTA_RAW_SOURCE_SHAPE')
                self.assertEqual(fail['privacy_diagnostic']['kind'],'DISPLAY_MARKET_COUNTER_SCHEMA')
                self.assertNotIn('PRIVATE_SIGNAL',str(fail['privacy_diagnostic']))
        for alias in ('funded_preview_pass_joint','fundedPreviewPassJoint'):
            forged=copy.deepcopy(model)
            forged['last_summary']['unrelated']={alias:copy.deepcopy(groups['MARKET']['funded_preview_pass_joint'])}
            fail=r.make_model_book_delta(base,forged,'1'*40,'2'*40,**opts)
            self.assertEqual(fail['reason'],'DELTA_RAW_SOURCE_SHAPE')
            self.assertEqual(fail['privacy_diagnostic']['kind'],'DISPLAY_MARKET_COUNTER_SCHEMA')
            with self.assertRaises(r._PrivacyShape):
                r._check_path(['last_summary','unrelated',alias,'status'])
        self.assertEqual(groups['MARKET']['funded_preview_pass_joint']['version'],PREVIEW_JOINT_VERSION)

    def test_compact_verified_native_receipt_rows_and_operation_overflow(self):
        from alfa_native_dna_ab_receipts import NativeABReceipts
        import test_native_dna_ab_receipts as rf
        def rows(offset):
            report=NativeABReceipts(rf.NOW,rf.SESSION,'a'*40)
            for i in range(24):
                n=i+offset;c=rf.candidate(event=6000000+n,entry=.3531+n*.000001)
                c.update(v167_route=f'ROUTE_{n}',model_schema=f'SCHEMA_{n}',
                    stop=.3459+n*.000001,tp=.3678+n*.000001,tick=.0001+n*.000001,
                    entry_fee_rate=.0002+n*.000001,exit_fee_rate=.0003+n*.000001,
                    entry_slip_rate=.0004+n*.000001,exit_slip_rate=.0005+n*.000001,
                    funding_rate=.0001+n*.000001,spread_cost_rate=.0002+n*.000001)
                c['sizing'].update(contracts=10+n,v168_net_tp_usd=13+n,v168_net_rr_usd=1.76+n*.001,
                    portfolio_reserved_risk_usd=7.49-n*.001,v168_reserved_margin_usd=84+n)
                c['primary_target_frozen']=[c[k] for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')]
                selected=i>=22
                report.record(c,{},f'REASON_{n}',rf.pools(c,selected),{},[rf.active(c)] if selected else [])
            return report.report()['records']
        arows,brows=rows(0),rows(30)
        self.assertEqual(len(arows),24);self.assertEqual(len(brows),24)
        self.assertTrue(all(r._native_receipt_row(row) for row in arows+brows))
        def book(rows):return {'last_summary':{'decision_audit':{'native_dna_ab_receipts':{'records':rows}}}}
        a,b=book(arows),book(brows);opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        with patch.object(r,'_compact_proven_row',return_value=False):
            failure=r.make_model_book_delta(a,b,'1'*40,'2'*40,**opts)
        self.assertEqual(failure['reason'],'DELTA_OP_CAP')
        d=failure['operation_diagnostic']
        self.assertGreaterEqual(d['observed_operations'],257)
        self.assertEqual(d['histogram'],{'DISPLAY_NATIVE_RECEIPTS':d['observed_operations']})
        self.assertEqual(d['cap_class'],'DISPLAY_NATIVE_RECEIPTS')
        self.assertNotIn('6000000',str(d))
        measure={}
        compact=r.make_model_book_delta(a,b,'1'*40,'2'*40,operation_measure=measure,**opts)
        self.assertEqual(compact['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(compact['op_count'],24)
        self.assertEqual(measure['compacted_display_rows'],24)
        self.assertFalse(measure['prefix_only'])
        self.assertEqual(r.restore_model_book_delta(a,compact,'1'*40,'2'*40,**opts),b)
        # Compact row cannot be forged by tampering either producer digest or
        # exact positive shape; even recomputed outer model/delta hashes fail.
        corrupt=copy.deepcopy(compact);corrupt['ops'][0]['value']['baseline']['extra_source']={'o':1,'h':2,'l':1,'c':2}
        raw=copy.deepcopy(b);raw['last_summary']['decision_audit']['native_dna_ab_receipts']['records'][0]=corrupt['ops'][0]['value']
        corrupt['model_book_sha256']=r._ordered_hash(raw)
        corrupt['delta_sha256']=r._ordered_hash({k:v for k,v in corrupt.items() if k!='delta_sha256'})
        self.assertIsNone(r.restore_model_book_delta(a,corrupt,'1'*40,'2'*40,**opts))
        stale=copy.deepcopy(brows[0]);stale['entry']+=.0001
        self.assertFalse(r._native_receipt_row(stale))
        from alfa_native_dna_ab_receipts import _hash as observation_hash
        for field,bad in (('entry','NUMERIC_SECRET'),('symbol','arbitrary symbol'),('side',True),('tick',0),('signal_known_ts',rf.NOW+1)):
            invalid=copy.deepcopy(brows[0]);invalid[field]=bad
            invalid['observation_sha256']=observation_hash({k:v for k,v in invalid.items() if k!='observation_sha256'})
            self.assertFalse(r._native_receipt_row(invalid))
        invalid=copy.deepcopy(brows[0]);invalid['baseline']['sizing']['contracts']='NOT_NUMERIC'
        invalid['observation_sha256']=observation_hash({k:v for k,v in invalid.items() if k!='observation_sha256'})
        self.assertFalse(r._native_receipt_row(invalid))

    def test_exact_market_counter_compaction_only(self):
        from alfa_market_diagnostics import MarketCycle
        groups=MarketCycle(self.now).report()['by_raw_and_target_order']
        a={'last_summary':{'decision_audit':{'market_limit_funnel':{'by_raw_and_target_order':groups}}}}
        b=copy.deepcopy(a)
        for group in b['last_summary']['decision_audit']['market_limit_funnel']['by_raw_and_target_order'].values():
            for i in range(64):group['raw_outcomes'][f'REASON_{i}']=i
            for i in range(64):group['outcomes'][f'REASON_{i}']=i
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now);measure={}
        delta=r.make_model_book_delta(a,b,'1'*40,'2'*40,operation_measure=measure,**opts)
        self.assertEqual(delta['status'],'READY_EXACT_MODEL_DELTA')
        self.assertEqual(delta['op_count'],3);self.assertEqual(measure['compacted_display_rows'],3)
        self.assertEqual(r.restore_model_book_delta(a,delta,'1'*40,'2'*40,**opts),b)

    def test_explicit_v2_cache_placeholder_projection_caps_and_privacy(self):
        # Controlled generated display-only overflow, not the lost live third
        # source. Every native noncache key remains exact and order-sensitive.
        def summary(n):return dict(mode='PAPER_SEPARATE_ACCOUNT',strategy_version='V1712_TWO_RISK_SLOTS',
            asof_ts=self.now,counter_fixture={f'COUNT_{i}':i+n for i in range(320)})
        a={'cycles':1,'last_summary':summary(0),'consumed_signals':{}}
        b={'cycles':2,'last_summary':summary(1),'consumed_signals':{}}
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        old=r.make_model_book_delta(a,b,'1'*40,'2'*40,**opts)
        self.assertEqual(old['reason'],'DELTA_OP_CAP')
        self.assertEqual(old['operation_diagnostic']['histogram'],{'DISPLAY_OTHER':320,'NATIVE_OTHER':1})
        self.assertFalse(old['operation_diagnostic']['prefix_only'])
        measure={}
        v2=r.make_model_book_delta(a,b,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,operation_measure=measure,**opts)
        self.assertEqual(v2['status'],r.PROJECTED_READY)
        self.assertEqual(v2['op_count'],1);self.assertEqual(measure['histogram'],{'NATIVE_OTHER':1})
        self.assertEqual(v2['baseline_cache']['position'],1);self.assertEqual(v2['model_cache']['position'],1)
        self.assertEqual(v2['baseline_cache']['summary_sha256'],r._ordered_hash(a['last_summary']))
        self.assertEqual(v2['model_cache']['summary_sha256'],r._ordered_hash(b['last_summary']))
        self.assertNotIn('COUNT_319',str(v2));self.assertIsNone(r.restore_model_book_delta(a,v2,'1'*40,'2'*40,**opts))
        want,proof=r._project_regenerated_display(b,self.now)
        got=r.restore_model_book_delta(a,v2,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts)
        self.assertEqual(r._json_bytes(got),r._json_bytes(want))
        self.assertIsNone(got['last_summary']);self.assertEqual(list(got).index('last_summary'),1)
        # Baseline actual full summary proof must independently match.
        wrong=copy.deepcopy(a);wrong['last_summary']['counter_fixture']['COUNT_0']=-1
        self.assertIsNone(r.restore_model_book_delta(wrong,v2,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts))
        wrong_order={'last_summary':a['last_summary'],'cycles':1,'consumed_signals':{}}
        self.assertIsNone(r.restore_model_book_delta(wrong_order,v2,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts))
        forged=copy.deepcopy(v2);forged['model_cache']['position']=0
        forged['delta_sha256']=r._ordered_hash({k:v for k,v in forged.items() if k!='delta_sha256'})
        self.assertIsNone(r.restore_model_book_delta(a,forged,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts))
        forbidden=copy.deepcopy(b);forbidden['v168_probes']={'x':{'closed_m15':[[1,2,3,4,5]]}}
        self.assertEqual(r.make_model_book_delta(a,forbidden,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts)['reason'],'DELTA_FORBIDDEN_PATH')
        overflow=copy.deepcopy(b);overflow['consumed_signals']={str(i):i for i in range(300)}
        o=r.make_model_book_delta(a,overflow,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts)
        self.assertEqual(o['reason'],'DELTA_OP_CAP');self.assertGreaterEqual(o['operation_diagnostic']['observed_operations'],257)
        self.assertEqual(r.DELTA_MAX_OPS,256);self.assertEqual(r.DELTA_MAX_BYTES,65536)
        invalid=copy.deepcopy(b);invalid['last_summary']['mode']='ERROR'
        self.assertEqual(r.make_model_book_delta(a,invalid,'1'*40,'2'*40,cache_contract=r.PROJECTED_CACHE_CONTRACT,**opts)['reason'],'DELTA_CACHE_PROOF_UNKNOWN')
        print("CACHE_V2_CONTROLLED_GENERATED exact_v1_ops=321 v2_ops=1 full_other_state_order=true unchanged_caps=true; not live failed source")

    def test_nested_native_alt_proof_raw_source_privacy(self):
        opts=dict(source_frame_sha256='a'*64,nominal_asof=self.now)
        slot=p.slot('LINK_USDT')+'_active'
        for alias in ('closed_m15','Closed-H1','closed.h4','closed_bars','_v164_inputs','order_book','trade-tape','raw-depth'):
            raw={slot:{'sizing':{'primary_leverage_witness':{'candidate':{'primary_alt_horizon_proof':{
                alias:[{'t':1798182972,'o':1.,'h':2.,'l':.5,'c':1.5}]
            }}}}}}
            result=r.make_model_book_delta({},raw,'1'*40,'2'*40,**opts)
            self.assertEqual(result['status'],'UNKNOWN')
            self.assertEqual(result['reason'],'DELTA_FORBIDDEN_PATH')
            self.assertNotIn('ops',result)
            self.assertNotIn(alias,str(result))
        disguised={slot:{'unexpected':[[1798182972000,1.,2.,.5,1.5]]}}
        result=r.make_model_book_delta({},disguised,'1'*40,'2'*40,**opts)
        self.assertEqual(result['reason'],'DELTA_RAW_SOURCE_SHAPE')
        safe={'archived':{'trades':1,'closed_ts':self.now,'net':0.}}
        self.assertEqual(r.make_model_book_delta({},safe,'1'*40,'2'*40,**opts)['status'],'READY_EXACT_MODEL_DELTA')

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

    def test_two_native_ledger_terminal_outcomes_and_cost_complete_pair_fixture(self):
        # Synthetic native admitted MARKET only; no mocked lifecycle result,
        # no exchange requests, no claim of a real A/B market observation.
        import alfa_native_dna_ab_post_persist as replay
        import alfa_native_dna_ab_source as source
        _,a=self.native_admission('MARKET')
        prior_a=copy.deepcopy(self.book);prior_b=copy.deepcopy(self.book)
        end=self.now+60000
        item={'symbol':'LINK_USDT','cluster':'CRYPTO','tick':.01,'price':98.,
              'bid':98.,'ask':98.01,'quote_valid':True,'quote_ts':end,'trend_tick_valid':True,
              'candles_1m':[{'t':self.now//1000,'o':100.,'h':100.4,'l':97.8,'c':98.}],
              'funding_events':[{'settleTime':end,'fundingRate':.0001}],
              'funding_history_incomplete':False}
        key=p.slot('LINK_USDT')
        after_a=copy.deepcopy(prior_a);after_b=copy.deepcopy(prior_b)
        for bk in (after_a,after_b):
            sc._advance_single_slot(key,sc._slot_group('CRYPTO'),{'instruments':[copy.deepcopy(item)]},
                                    bk,now_ms=end,advance_only=True)
            self.assertIsNone(bk.get(key+'_active'))
            self.assertEqual(len(bk[key+'_history']),1)
            h=bk[key+'_history'][0]
            self.assertEqual(h['reason'],'STOP')
            self.assertEqual(h['cost_status'],p.GOOD_FUND)
            self.assertEqual(h['quality'],'OBSERVED_M1')
            self.assertGreater(h['cost_r_estimate'],0.)
            self.assertGreater(h['funding_r'],0.)
        place={k:a[k] for k in ('identity_sha256','witness_sha256','economics','phase','expires_ts')}
        ev='a'*64
        d={'event_sha256':ev,'actual_paper_placement':{**place,'status':'EXACT_ACTUAL_PAPER_PLACEMENT'},
            'hypothetical_b_placement':{**place,'status':'DETACHED_MODEL_PLACEMENT'},
            'paired_complete':False,'terminal_status':'NOT_EVALUATED'}
        meta=dict(asof_ts=end-1,frame_sha256='a'*64,prior_book_sha256='b'*64,baseline_receipt_sha256='c'*64,
            code_build_sha='d'*40,prior_runtime_sha='e'*40)
        previous=source.append_decisions(None,dict(status='OBSERVED_NATIVE_PAIRED_DECISIONS',asof_ts=end-1,records=[d]),meta)
        updates,unknown=replay._terminal_updates(previous,[],prior_a,after_a,prior_b,after_b,end)
        self.assertEqual(unknown,0)
        self.assertEqual([u['outcome']['status'] for u in updates],
                         ['ACTUAL_PAPER_LEDGER_CLOSED','HYPOTHETICAL_NATIVE_MODEL_CLOSED'])
        self.assertTrue(all(u['outcome']['cost_complete'] for u in updates))
        self.assertEqual(updates[0]['outcome']['net_usdt'],after_a[key+'_history'][0]['net_usd'])
        self.assertEqual(updates[1]['outcome']['net_usdt'],after_b[key+'_history'][0]['net_usd'])
        pair=source._paired_summary({ev:d},updates)
        self.assertEqual(pair['paired_complete'],1)
        self.assertEqual(pair['actual_paper_A']['closed'],1)
        self.assertEqual(pair['hypothetical_native_B']['closed'],1)
        self.assertEqual(pair['actual_paper_A']['net_usdt'],pair['hypothetical_native_B']['net_usdt'])

    def test_native_limit_expiry_no_fill_cost_complete_fixture(self):
        _,a=self.native_admission('LIMIT')
        prior=copy.deepcopy(self.book)
        end=a['expires_ts'];key=p.slot('LINK_USDT')
        bars=[{'t':ts//1000,'o':100.5,'h':100.6,'l':100.4,'c':100.5}
              for ts in range(self.now,end,60000)]
        item={'symbol':'LINK_USDT','cluster':'CRYPTO','tick':.01,'price':100.5,
              'bid':100.5,'ask':100.51,'quote_valid':False,'quote_ts':end,'trend_tick_valid':True,
              'candles_1m':bars,'funding_events':[],'funding_history_incomplete':False}
        after=copy.deepcopy(prior)
        sc._advance_single_slot(key,sc._slot_group('CRYPTO'),{'instruments':[item]},after,now_ms=end,advance_only=True)
        self.assertIsNone(after.get(key+'_active'))
        self.assertEqual(after[key+'_unfilled'][-1]['reason'],'LIMIT_EXPIRED')
        self.assertFalse(after.get(key+'_history'))
        out=r.terminal_receipt(a,after,end)
        self.assertEqual(out['status'],'NATIVE_LIMIT_UNFILLED')
        self.assertTrue(out['terminal'] and out['cost_complete'])
        self.assertIsNone(out['net_usdt'])
        self.assertEqual(out['opportunity_net_usdt'],0.)


if __name__=='__main__':
    unittest.main()
