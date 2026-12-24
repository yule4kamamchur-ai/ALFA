import copy,json,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/"ops"/"segment_economic"))
from unittest.mock import patch
from alfa_decision_audit import CycleAudit,capture_private
import alfa_candidate_receipts_v2 as v
import native_observer as observer
NOW=1798026104645
SYM='NEAR_USDT'
def candidate(tp=2.248):
    return dict(symbol=SYM,signal_event_key=SYM+':1:EVENT:123',signal_id='native',v167_route='SMC_ORDER_BLOCK',model_schema='MEXC_V171_SMC',side=1,order_type='LIMIT',entry=2.164,stop=2.124,tp=tp,risk=.04,rr=2.1,
                primary_target_origin='NATIVE_BASE',primary_target_frozen=[SYM,SYM+':1:EVENT:123','native',1,2.164,2.124,tp,'LIMIT'],
                signal_known_ts=NOW-1000,quote_ts=NOW-500,v178_context={'alt_trend_v1':{'h1_side':0,'m15_side':0,'relative_repair':True,'asof':NOW-1000,'status':'OBSERVED'},'local_move_atr':None,'residual':{'asof':NOW-1000,'z30':.2}})
def exercise(capture,*,duplicate=False,future=False,replacement=False):
    c=candidate();d=candidate(2.3)
    if future:c['signal_known_ts']=NOW+1
    a=CycleAudit(NOW)
    a.symbol(SYM,dict(quote_ts=NOW-500,quote_valid=True,bid=2.163,ask=2.164),[[]]*5,{})
    raw=a.candidate(SYM,c['v167_route'],c);a.raw_result(raw,'TARGET_VARIANTS')
    o=dict(eligible=True,money_ok=True,net_tp_usd=10.25)
    a.target(raw,c,o);a.target(raw,d,dict(eligible=True))
    if duplicate:a.target(raw,c,o)
    staged=copy.deepcopy(c)
    if replacement:v.replacement(c,staged)
    else:staged=c
    before=copy.deepcopy((c,d,staged))
    v.begin(staged,NOW)
    v.fields(staged,cash=91.67,funded_balance=91.67,funded_equity=91.67,portfolio_risk_cap=15,reserved_margin=0,reserved_risk=0,reserved_notional=0,used_slots=0,free_slots=2,contracts=68,step=1,contract_size=1,qty=68,net_tp=5.2142258,planned_loss=3.2076387,net_rr=1.6255,side_heat=.5,entry_fee=.0002,funding_rate=None)
    assert (c,d,staged)==before
    diag={SYM:{'entry_routes':{'SMC_ORDER_BLOCK':'ALFA_PRIMARY_NET_TP_LT_10'}}}
    summary=a.finish(diag,[c,d],[c,d],[c,d],[c,d],[],final_rejections={id(c):'ALFA_PRIMARY_NET_TP_LT_10'})
    state=dict(main_status='OK',updated_ts=NOW,alfa_runtime=dict(mode='PAPER',project='ALFA',instance='87ce9395a35a493788c238a09162ebd1'),health=dict(run_id='123',source='GITHUB_ACTIONS',run_attempt='1'),main_summary=dict(decision_audit=summary))
    return state
class Tests(unittest.TestCase):
    def test_v1_v2_public_unchanged_precise_reason(self):
        with capture_private() as old:state=exercise(old)
        with observer.capture_private_v2() as new:other=exercise(new)
        self.assertEqual(state,other);self.assertEqual(old,new[:1])
        stage=json.loads(observer.encode_stage_v2(new,other,'123'))
        rows=stage['candidate_receipts']['rows']
        self.assertEqual([x['outcome'] for x in rows],['ALFA_PRIMARY_NET_TP_LT_10','NOT_SELECTED'])
        self.assertEqual(rows[0]['funded']['net_tp'],5.2142258)
        self.assertEqual(rows[0]['preview']['net_tp_usd'],10.25)
        self.assertIsNone(rows[1]['funded']['net_tp'])
        self.assertIsNone(rows[0]['funded']['funding_rate'])
        self.assertEqual(rows[0]['context']['h1_side'],0)
        self.assertIsNone(rows[0]['context']['local_move_atr'])
        self.assertNotEqual(rows[0]['variant_id'],rows[1]['variant_id'])
        self.assertEqual(rows[0]['event_id'],rows[1]['event_id'])
        self.assertNotIn(v.VERSION,json.dumps(state))
        observer.validate_stage_v2(stage)
    def test_replacement_scope_no_mutation(self):
        with observer.capture_private_v2() as t:s=exercise(t,replacement=True)
        r=json.loads(observer.encode_stage_v2(t,s,'123'))['candidate_receipts']['rows'][0]
        self.assertEqual(r['funded']['scope'],'REPLACEMENT_TRIAL')
        self.assertTrue(all(x is None for x in r['placement'].values()))
    def test_unknown_future_and_bad_readback(self):
        with observer.capture_private_v2() as t:s=exercise(t,future=True)
        stage=json.loads(observer.encode_stage_v2(t,s,'123'));r=stage['candidate_receipts']['rows'][0]
        self.assertIsNone(r['source']['signal_known_ts'])
        for key,val in [('variant_id','0'*64),('target_id','wrong'),('extra_secret','bad')]:
            stage2=copy.deepcopy(stage);stage2['candidate_receipts']['rows'][0][key]=val
            with self.assertRaises(ValueError):observer.validate_stage_v2(stage2)
        bad=copy.deepcopy(stage);bad['candidate_receipts']['rows'][0]['funded']['cash']='91.67'
        with self.assertRaises(ValueError):observer.validate_stage_v2(bad)
        stage['candidate_receipts']['rows'][0]['source']['quote_ts']=NOW+1
        with self.assertRaises(ValueError):observer.validate_stage_v2(stage)
    def test_strict_reader_counterexamples(self):
        with observer.capture_private_v2() as t:s=exercise(t)
        stage=json.loads(observer.encode_stage_v2(t,s,'123'))
        def check(change):
            x=copy.deepcopy(stage);change(x['candidate_receipts']['rows'][0])
            with self.assertRaises(ValueError):observer.validate_stage_v2(x)
        check(lambda r:r.update(stages=[False,True,False,True,True,False]))
        check(lambda r:r['frozen'].__setitem__(6,999))
        check(lambda r:r['funded'].__setitem__('cash',-100))
        check(lambda r:r['liquidation'].update(status='PASS',reason='FALSE_PROOF'))
        check(lambda r:r.update(stages=[True,True,True,True,False,False]))
    def test_duplicate_poison_private_only(self):
        calls=[]
        def run():calls.append(1);return exercise(None,duplicate=True)
        result=observer.observe_one_v2(run,(),{},'123')
        self.assertEqual(calls,[1]);self.assertIsNone(result.stage);self.assertEqual(result.state['main_status'],'OK')
    def test_context_failure_no_retry(self):
        calls=[]
        def run():calls.append(1);return exercise(None)
        with patch.object(v,'validate',side_effect=ValueError):
            result=observer.observe_one_v2(run,(),{},'123')
        self.assertEqual(calls,[1]);self.assertIsNone(result.stage)
    def test_actual_native_final_and_scanner_recheck(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b,now=fixture.p,fixture.book,fixture.NOW
            c=fixture.floor_candidate('LINK_USDT',order='LIMIT')
            c['signal_event_key']='LINK_USDT:1:EVENT:123';c['model_schema']='MEXC_V171_TEST';fixture.native_target(c)
            c['quote_ts']=now;c['signal_known_ts']=now-1000
            off=copy.deepcopy(c);before=copy.deepcopy(b)
            old=p.size(off,b,primary_final=True)
            with observer.capture_private_v2() as trace:
                a=CycleAudit(now);a.target(0,c,{'eligible':True})
                new=p.size(c,b,primary_final=True)
                self.assertEqual(old,new);self.assertEqual(b,before);self.assertEqual(c,off)
                v.recheck(c)
                again=sc._cap_sizing(c,b,p.budget(b))
                self.assertEqual(again,new)
                pool=[c]
                a.finish({},pool,pool,pool,pool,[],final_rejections={id(c):'NATIVE_ADMISSION_NOT_OBSERVED'})
            r=trace[1]['rows'][0]
            self.assertEqual(trace[1]['status'],'OBSERVED')
            self.assertEqual(r['funded']['step_source'],'SCANNER_RECHECK')
            self.assertEqual(r['prior_funded']['step_source'],'RANK_PRECHECK')
            self.assertEqual(r['funded']['contracts'],new['contracts'])
            self.assertEqual(r['funded']['reserved_new_margin'],new['v168_reserved_margin_usd'])
            self.assertEqual(r['funded']['net_tp'],new['v168_net_tp_usd'])
            self.assertEqual(r['funded']['planned_loss'],new['portfolio_reserved_risk_usd'])
            self.assertEqual(r['liquidation']['status'],'PASS')
            self.assertEqual(b,before)
        finally:fixture.doCleanups()
    def test_actual_admitted_native_placement_readback(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b,now=fixture.p,fixture.book,fixture.NOW
            c=fixture.floor_candidate('LINK_USDT',order='LIMIT')
            c.update(signal_event_key='LINK_USDT:1:EVENT:123',model_schema='MEXC_V171_TEST')
            fixture.native_target(c);c.update(quote_ts=now,signal_known_ts=now-1000)
            diag={'LINK_USDT':{'entry_routes':{}}}
            with observer.capture_private_v2() as trace:
                a=CycleAudit(now)
                a.symbol('LINK_USDT',dict(quote_ts=now,quote_valid=True,bid=99.9,ask=100.),[[]]*5,{})
                a.target(0,c,{'eligible':True})
                with patch.object(p,'is_quiet_hours',return_value=False),patch.object(p.cat_a,'guards_enabled',return_value=False):
                    selected=p.admit_ranked(sc,b,[c],now,diag,{},None,{})
                self.assertEqual(selected,[c])
                pool=[c];summary=a.finish(diag,pool,pool,pool,pool,selected,final_rejections={})
            state=dict(main_status='OK',updated_ts=now,alfa_runtime=dict(mode='PAPER',project='ALFA',instance='87ce9395a35a493788c238a09162ebd1'),health=dict(run_id='123',source='GITHUB_ACTIONS',run_attempt='1'),main_summary=dict(decision_audit=summary))
            stage=json.loads(observer.encode_stage_v2(trace,state,'123'))
            r=stage['candidate_receipts']['rows'][0]
            self.assertEqual(r['placement']['trade_id'],c['signal_id'])
            self.assertEqual(r['placement']['placed_ts'],now)
            self.assertEqual(r['placement']['phase'],'PENDING_LIMIT')
            self.assertEqual(r['funded']['step_source'],'SCANNER_RECHECK')
            self.assertEqual(r['funded']['contracts'],b[p.slot('LINK_USDT')+'_active']['sizing']['contracts'])
            for key,val in [('trade_id','wrong'),('placed_ts',now-1),('entry',101.)]:
                x=copy.deepcopy(stage);x['candidate_receipts']['rows'][0]['placement'][key]=val
                with self.assertRaises(ValueError):observer.validate_stage_v2(x)
        finally:fixture.doCleanups()
    def test_actual_native_replacement_reject(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b,now=fixture.p,fixture.book,fixture.NOW
            pending=fixture.put(fixture.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
            c=fixture.candidate('SOL_USDT',-1,order='MARKET',score=99);c['spread_cost_rate']=0.
            c['contract_spec']['maxVol']=160;fixture.native_target(c)
            before=copy.deepcopy(b);decisions={}
            with observer.capture_private_v2() as trace:
                a=CycleAudit(now);a.target(0,c,{'eligible':True})
                with patch.object(p,'market_beats_pending',return_value=True),patch.object(p,'is_quiet_hours',return_value=False),patch.object(sc,'_advance_single_slot') as advance:
                    self.assertIsNone(p.admit_market_replacement(sc,b,pending,c,now,p.budget(b),final_rejections=decisions))
                    advance.assert_not_called()
                pool=[c];a.finish({},pool,pool,pool,pool,[],final_rejections=decisions)
            r=trace[1]['rows'][0]
            self.assertEqual(trace[1]['status'],'OBSERVED')
            self.assertEqual(r['funded']['scope'],'REPLACEMENT_TRIAL')
            self.assertEqual(r['outcome'],'ALFA_PRIMARY_NET_TP_LT_10')
            self.assertLess(r['funded']['net_tp'],10)
            self.assertEqual(b,before);self.assertIs(b[p.slot('LINK_USDT')+'_active'],pending)
        finally:fixture.doCleanups()
    def high_lev_candidate(self,fixture,symbol='LINK_USDT',side=1,order='LIMIT'):
        c=fixture.candidate(symbol,side,order=order)
        c.update(stop=100.-side*.7,risk=.7,tp=100.+side*2.35,rr=2.35/.7,
                 spread_cost_rate=0.,signal_event_key=symbol+':'+str(side)+':EVENT:9001',
                 model_schema='MEXC_V171_TEST',quote_ts=fixture.NOW,signal_known_ts=fixture.NOW-1000)
        c['contract_spec']['maxLeverage']=10
        fixture.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        return c
    def actual_receipt(self,fixture,c,*,cap=None,legacy=False):
        p,b,now=fixture.p,fixture.book,fixture.NOW
        kw={'primary_final':True}
        if legacy:kw['target10_override']=False
        with observer.capture_private_v2() as trace:
            a=CycleAudit(now);a.target(0,c,{'eligible':True});pool=[c]
            z=p.size(c,b,cap,**kw)
            reason=c.get('alpha_execution_reason') if z is None else 'NATIVE_ADMISSION_NOT_OBSERVED'
            a.finish({},pool,pool,pool,pool,[],final_rejections={id(c):reason})
        self.assertEqual(trace[1]['status'],'OBSERVED')
        self.assertEqual(len(trace[1]['rows']),1)
        v.validate(trace[1]['rows'],trace[0]['targets'],now)
        if trace[1]['rows'][0]['liquidation']['status']=='UNKNOWN':
            bad=copy.deepcopy(trace[1]['rows'])
            bad[0]['liquidation']['status']='FAIL'
            with self.assertRaises(ValueError):v.validate(bad,trace[0]['targets'],now)
        return z,trace[1]['rows'][0]
    def test_adaptive_multi_attempt_selected_exact_and_default_off(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b,now=fixture.p,fixture.book,fixture.NOW
            c=self.high_lev_candidate(fixture)
            before=copy.deepcopy((c,b))
            with patch.object(p,'_size_at_leverage',wraps=p._size_at_leverage) as sized,patch.object(v,'leverage_trial',wraps=v.leverage_trial) as hooks:
                off=p.size(c,b,primary_final=True)
                self.assertEqual(sized.call_count,10);self.assertEqual(hooks.call_count,0)
                self.assertEqual((c,b),before)
                self.assertGreater(off['v168_leverage'],5);self.assertLess(off['v168_leverage'],10)
                with observer.capture_private_v2() as trace:
                    a=CycleAudit(now);a.target(0,c,{'eligible':True})
                    new=p.size(c,b,primary_final=True)
                    self.assertEqual(new,off);self.assertEqual(sized.call_count,20)
                    v.recheck(c);again=sc._cap_sizing(c,b,p.budget(b))
                    self.assertEqual(again,new);self.assertEqual(sized.call_count,30)
                    pool=[c];a.finish({},pool,pool,pool,pool,[],final_rejections={id(c):'NATIVE_ADMISSION_NOT_OBSERVED'})
                self.assertEqual(hooks.call_count,20)
            r=trace[1]['rows'][0];self.assertEqual(trace[1]['status'],'OBSERVED')
            self.assertEqual(r['funded']['step_source'],'SCANNER_RECHECK')
            for f in (r['funded'],r['prior_funded']):
                self.assertEqual(f['leverage'],off['v168_leverage'])
                self.assertEqual(f['contracts'],off['contracts'])
                self.assertEqual(f['net_tp'],off['v168_net_tp_usd'])
                self.assertEqual(f['reserved_new_margin'],off['v168_reserved_margin_usd'])
            self.assertEqual(r['liquidation']['status'],'PASS')
            self.assertEqual(r['prior_liquidation']['status'],'PASS')
            self.assertEqual((c,b),before)
        finally:fixture.doCleanups()
    def test_all_adaptive_trials_rejected_receipt_matches_return_reason(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b=fixture.p,fixture.book
            c=self.high_lev_candidate(fixture)
            c.update(stop=98.,risk=2.,tp=116.,rr=8.,spread_cost_rate=.001,
                target_kind='V1684_CONFIRMED_ZONE',model_schema=p.potential_schema('SMC_ORDER_BLOCK','EXT_80'))
            fixture.native_target(c)
            c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
            off=copy.deepcopy(c);before=copy.deepcopy(b)
            self.assertIsNone(p.size(off,b,primary_final=True))
            self.assertEqual(off['alpha_execution_reason'],'ALFA_PRIMARY_NET_RR_GT_5_00')
            with patch.object(p,'_size_at_leverage',wraps=p._size_at_leverage) as sized:
                z,r=self.actual_receipt(fixture,c)
                self.assertEqual(sized.call_count,10)
            self.assertIsNone(z);self.assertEqual(c,off);self.assertEqual(b,before)
            self.assertEqual(r['outcome'],off['alpha_execution_reason'])
            self.assertGreaterEqual(r['funded']['net_tp'],10)
            self.assertGreater(r['funded']['net_rr'],5.00)
            self.assertIsNone(r['liquidation']['status'])
            self.assertTrue(all(x is None for x in r['placement'].values()))
        finally:fixture.doCleanups()
    def test_adaptive_replacement_recheck_selected_exact_no_duplicate(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b,now=fixture.p,fixture.book,fixture.NOW
            pending=fixture.put(fixture.candidate('LINK_USDT',order='LIMIT'),'PENDING_LIMIT')
            c=self.high_lev_candidate(fixture,'SOL_USDT',-1,'MARKET')
            decisions={}
            with observer.capture_private_v2() as trace:
                a=CycleAudit(now);a.target(0,c,{'eligible':True})
                with patch.object(p,'market_beats_pending',return_value=True),patch.object(p,'is_quiet_hours',return_value=False),patch.object(p.cat_a,'guards_enabled',return_value=False),patch.object(p,'_size_at_leverage',wraps=p._size_at_leverage) as sized:
                    record=p.admit_market_replacement(sc,b,pending,c,now,p.budget(b),final_rejections=decisions)
                    self.assertIsNotNone(record);self.assertEqual(sized.call_count,20)
                pool=[c];a.finish({},pool,pool,pool,pool,[c],final_rejections=decisions)
            self.assertEqual(trace[1]['status'],'OBSERVED')
            self.assertEqual(len(trace[1]['rows']),1)
            r=trace[1]['rows'][0];new=b[p.slot('SOL_USDT')+'_active']
            self.assertEqual(r['funded']['scope'],'REPLACEMENT_TRIAL')
            self.assertEqual(r['prior_funded']['step_source'],'RANK_PRECHECK')
            self.assertEqual(r['funded']['step_source'],'SCANNER_RECHECK')
            self.assertEqual(r['funded']['leverage'],new['sizing']['v168_leverage'])
            self.assertEqual(r['funded']['contracts'],new['sizing']['contracts'])
            self.assertEqual(r['placement']['phase'],'OPEN')
            self.assertEqual(r['placement']['trade_id'],c['signal_id'])
            self.assertIsNone(b[p.slot('LINK_USDT')+'_active'])
        finally:fixture.doCleanups()
    def test_missing_lower_step_quantity_is_unknown_not_prior_upper_failure(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b=fixture.p,fixture.book
            c=self.high_lev_candidate(fixture);off=copy.deepcopy(c);before=copy.deepcopy(b)
            native_size=p.contract_size
            def missing_lower(*args,**kw):
                spec=args[5]
                if float(spec.get('maxVol',10000))<500:return None,'INVALID_INPUT_OR_BUDGET'
                return native_size(*args,**kw)
            with patch.object(p,'contract_size',side_effect=missing_lower),patch.object(p.liquidation,'verify',return_value=(p.liquidation.RISK,None)):
                self.assertIsNone(p.size(off,b,primary_final=True))
                z,r=self.actual_receipt(fixture,c)
            self.assertIsNone(z);self.assertEqual(c,off);self.assertEqual(b,before)
            self.assertEqual(r['outcome'],'ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN')
            self.assertEqual(r['liquidation'],{'status':'UNKNOWN','reason':'ALFA_PRIMARY_LIQUIDATION_DATA_UNKNOWN'})
            self.assertTrue(all(r['funded'][k] is None for k in v.ROUND+v.MARGIN))
            self.assertIsNotNone(r['funded']['leverage'])
            self.assertTrue(all(x is None for x in r['placement'].values()))
        finally:fixture.doCleanups()
    def test_legacy_direct_and_venue_fallback_exact(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        fixture=TwoRiskSlotsTests();fixture.setUp()
        try:
            p,b=fixture.p,fixture.book
            c=fixture.floor_candidate('LINK_USDT',order='LIMIT')
            # Legacy direct sizing is explicitly outside the new primary cap.
            # Keep the original synthetic geometry so the 33.33 margin path
            # still has sufficient TP for its unchanged actual-floor test.
            c.update(tp=c['entry']+c['side']*c['risk']*3.99,rr=3.99,
                     signal_event_key='LINK_USDT:1:EVENT:9002',model_schema='MEXC_V171_TEST')
            fixture.native_target(c)
            z,r=self.actual_receipt(fixture,c,legacy=True)
            self.assertIsNotNone(z);self.assertEqual(r['funded']['leverage'],5)
            self.assertEqual(r['funded']['contracts'],z['contracts'])
            self.assertIsNone(r['liquidation']['status'])
            c=self.high_lev_candidate(fixture)
            c['liquidation_metadata']['fields']['limitMaxVol']=500
            z,r=self.actual_receipt(fixture,c)
            self.assertIsNotNone(z);self.assertEqual(z['contracts'],500)
            self.assertEqual(r['funded']['contracts'],500)
            self.assertEqual(r['funded']['leverage'],z['v168_leverage'])
            self.assertEqual(r['funded']['reserved_new_margin'],z['v168_reserved_margin_usd'])
            self.assertEqual(r['liquidation']['status'],'PASS')
            self.assertFalse(p.positions(b))
        finally:fixture.doCleanups()
if __name__=='__main__':unittest.main()
