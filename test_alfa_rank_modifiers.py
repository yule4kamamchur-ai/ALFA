"""Rank-only native scope, no new endpoints, immutable actual receipts."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
import alfa_rank_modifiers as mod
import alfa_clean_profile as clean
import atlas_intraday as pilot
import atlas_requote as requote
import alfa_jit_depth_refresh as jit
import alfa_primary_liquidation as liq
import alfa_alt_trend_pilot as trend
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import test_atlas_two_phase as phase2
from test_atlas_coexist_jit_deals import NOW
from test_alfa_alt_trend_pilot import candidate as trend_candidate,frame
from alfa_alt_trend_research import trend_verdict,STEP

class RankModifiers(unittest.TestCase):
    def test_competition_only_and_stable_missing(self):
        a,b,c=[{'symbol':s} for s in ('A','B','A')]
        obs={id(a):{'sweep_score':0.},id(b):{'sweep_score':1.},id(c):{'sweep_score':1.}}
        self.assertEqual(mod.order([a,b],[0,1],2,obs,[0,0]),[a,b])
        self.assertEqual(mod.order([a,b,c],[0,1,2],2,obs,[0,0,0]),[c,b,a])
        self.assertEqual(mod.order([a,b,c],[0,1,2],1,obs,[0,0,0]),[b,c,a])
        self.assertEqual(mod.order([a],[0],1,obs,[0]),[a])
        missing={id(a):{},id(b):{},id(c):{}}
        self.assertEqual(mod.order([a,b,c],[0,1,2],1,missing,[0,0,0]),[a,b,c])
        self.assertEqual(mod.bonus({}),0)
        self.assertAlmostEqual(mod.bonus({'sweep_score':.5,'delta_score':.5,'context_score':1.}),0.)
        self.assertLessEqual(abs(mod.bonus({'sweep_score':1.,'delta_score':1.,'context_score':1.05})),.75000001)
    def test_scope_default_off_invalid_mode_and_private(self):
        with patch.dict(os.environ,{k:'true' for k in mod.FLAGS},clear=True):
            self.assertEqual(mod.flags(),(False,False,False))
            with clean.cycle(True):
                self.assertEqual(mod.flags(),(True,True,True))
                with patch.dict(os.environ,{mod.MODES[0]:'FILTER'}):
                    self.assertEqual(mod.flags(),(False,True,True))
                with patch('alfa_target10_shadow.current_policy',return_value='C'):
                    self.assertEqual(mod.flags(),(False,False,False))
            with clean.cycle(True,drain=True):
                self.assertEqual(mod.flags(),(False,False,False))
    def run_native(self,*,enabled=True,count=2,independent=False,error=False,order='LIMIT',confirmed_count=None):
        fx=phase2.Phase2Finalists(methodName='runTest');fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.now=fx.fx.now=fx.fx.fx.NOW=NOW;fx.fx.fx.book['_v168_asof']=NOW
        book=deepcopy(fx.fx.fx.book);p.positions(book)
        candidates=[]
        for i in range(count):
            c=fx.fx.candidate(order,symbol=('SOL_USDT' if independent and i else 'LINK_USDT'))
            route='SMC_ORDER_BLOCK' if i==0 else 'SMC_FVG'
            c.update(setup=route,v167_route=route,family='BREAKOUT_RETEST',target_kind='V1684_CONFIRMED_ZONE',
                     v171_runner=True,alpha_exit_policy='V171_PROFIT_LOCK_RUNNER',
                     signal_id='rank-sig-'+str(i),signal_event_key='rank-event-'+str(i))
            c['contract_spec']['maxLeverage']=10
            original=(c['bid'],c['ask']);fx.fx.fx.liquidation_fixture(c)
            c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
            c.update(bid=original[0],ask=original[1],liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=NOW-100,bid1=original[0],ask1=original[1],fairPrice=sum(original)/2),NOW-100))
            c[p.PRIMARY_TARGET_FROZEN]=[c.get(k) for k in p.PRIMARY_TARGET_ID_FIELDS]
            f=frame(1,1);f['asof']=NOW//STEP*STEP
            ctx=trend_candidate(sym=c['symbol'],side=1,f=f,z60=1,z240=1)['v178_context']
            ctx['residual']['asof']=f['asof'];ctx['alt_trend_v1']=trend_verdict(f,1,ctx,NOW)
            c['v178_context']=ctx;candidates.append(c)
        calls=[];rows={c['symbol']:c for c in candidates}
        class Wire:
            def can_request(self):return True
            def fetch_jit_scoped(self,url,**kwargs):
                calls.append(url)
                if 'deals' in url:
                    return {'success':True,'data':[dict(t=NOW+50-i,T=t,M=2,p=100.+i,v=v) for i,(t,v) in enumerate(((1,4.),(1,2.),(2,1.)))]}
                c=next(c for sym,c in rows.items() if sym in url)
                return fx.fx.payload(c)
            fetch_jit=fetch_jit_scoped
        scope={'book':book,'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':NOW,'two_phase':True,'jit_deals_refresh':True}
        token=pilot._SCOPE.set(scope)
        env={k:'true' if enabled else 'false' for k in mod.FLAGS}
        env.update(ALFA_CLEAN_ECONOMICS_V2='true',ALFA_PAPER_CAT_A_GUARDS='true',ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false')
        def feature(c,*args):
            if error:raise ValueError('synthetic observer failure')
            return {'sweep_score':0. if c['signal_id']=='rank-sig-0' else 1.,'sweep_source':'SYNTHETIC_TEST_FEATURE'}
        try:
            with clean.cycle(True),patch.dict(os.environ,env),patch('alfa_sweep_reclaim_score.sweep_features',side_effect=feature):
                cycle=jit.Cycle(requote.Capture(Wire()),NOW,clock=lambda:NOW+300,two_phase=True,phase2_authority=pilot.phase_two_authorized)
                for i,c in enumerate(candidates):
                    trend.annotate_pass(c,NOW)
                    c['sizing']=p.size(c,book);self.assertTrue(p._primary_funded_preview_money_ok(c,c['sizing']),c.get('alpha_execution_reason'))
                    if confirmed_count is None or i<confirmed_count:cycle.preview_pass(c)
                baseline=p.ranked_candidates(candidates)
                report={}
                diag={c['symbol']:{'entry_routes':{}} for c in candidates}
                with patch.object(sc.time,'time_ns',return_value=(NOW+310)*1_000_000):
                    selected=p.admit_ranked(sc,book,candidates,NOW,diag,{},None,{},primary_depth_required=True,
                        primary_depth_snapshots={},primary_depth_refresh=cycle,alpha_context=([],report),rank_context=({c['symbol']:([],[],[],[],[]) for c in candidates},{}))
                self.assertEqual(len(selected),1,(diag,cycle.report()))
                a,=p.positions(book)
                self.assertEqual(len(calls),2,calls)
                self.assertIn('/deals/',calls[0]);self.assertIn('/depth/',calls[1])
                self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                self.last_book=book
                return a,report,baseline[0]['signal_id']
        finally:pilot._SCOPE.reset(token)
    def test_actual_competing_native_selection_and_final_tape(self):
        a,report,base=self.run_native(enabled=True)
        self.assertEqual(a['signal_id'],'rank-sig-1')
        self.assertTrue(report['clean_rank_only']['reordered'])
        receipt=a[mod.RECEIPT]
        self.assertEqual(receipt['rank_observation']['delta_source'],'UNKNOWN')
        self.assertEqual(receipt['admission_observation']['delta_source'],'DEALS_CONTRACT_VOLUME')
        self.assertEqual(receipt['admission_observation']['delta_ratio'],6.)
        self.assertEqual(receipt['admission_observation']['delta_unit'],'BUY_SELL_CONTRACT_RATIO')
        self.assertEqual(a['delta_ratio'],6.)
        self.assertIsNone(a['pd_pos']);self.assertIsNone(a['atr_pct'])
        # Cancel receipt retains exact admission observation after switches OFF.
        import mexc_pending_priority as pending
        record=pending.cancel_record(a,NOW+900000,'LIMIT_EXPIRED')
        self.assertEqual(record[mod.RECEIPT],receipt)
    def test_actual_market_close_preserves_frozen_receipt_off(self):
        a,_,_=self.run_native(enabled=True,count=1,order='MARKET')
        receipt=deepcopy(a[mod.RECEIPT]);book=deepcopy(self.last_book)
        book.setdefault('started_ts',NOW);book['last_run_ts']=NOW
        now=NOW+120000;px=a['stop']-.02
        candles=[dict(t=t//1000,o=px,h=px+.01,l=px-.01,c=px,v=100.)
                 for t in range((NOW//60000+1)*60000,now//60000*60000,60000)]
        import alfa_runtime as runtime
        import test_alfa_runtime as stock
        env={k:'false' for k in mod.FLAGS}
        env.update(ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                   GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1',
                   ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                   ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false')
        with patch.dict(os.environ,env),patch('time.time_ns',return_value=now*1000000),patch('time.time',return_value=now/1000):
            runtime._paper_environment();os.environ.update(env)
            state=sc.run_scan(fetcher=stock.fixture,now_ms=now,primary_profit=True,apply_locks=False)
            row=next(x for x in state['instruments'] if x['symbol']==a['symbol'])
            row.update(quote_valid=True,analysis_fresh=False,trend_tick_valid=True,quote_ts=now,
                       bid=px,ask=px+.01,price=px,candles_1m=candles)
            state['instruments']=[row];inputs=state.pop('_v164_inputs')
            with clean.cycle(True):
                p.update(sc,book,state,inputs,allow_new=False,flow={})
        self.assertFalse(p.positions(book))
        closed=book[p.slot(a['symbol'])+'_history'][-1]
        self.assertEqual(closed['reason'],'STOP')
        self.assertEqual(closed[mod.RECEIPT],receipt)
        self.assertEqual({k:closed[k] for k in mod.FIELDS},{k:a[k] for k in mod.FIELDS})
    def test_actual_off_single_independent_and_observer_error(self):
        a,r,b=self.run_native(enabled=False)
        self.assertNotIn(mod.RECEIPT,a);self.assertEqual(a['signal_id'],b)
        a,r,b=self.run_native(enabled=True,count=1)
        self.assertEqual(a['signal_id'],b);self.assertFalse(a[mod.RECEIPT]['rank_observation']['rank_competition_eligible'])
        a,r,b=self.run_native(enabled=True,independent=True)
        self.assertEqual(a['signal_id'],b);self.assertFalse(a[mod.RECEIPT]['rank_observation']['rank_competition_eligible'])
        a,r,b=self.run_native(enabled=True,confirmed_count=1)
        self.assertEqual(a['signal_id'],b);self.assertFalse(a[mod.RECEIPT]['rank_observation']['rank_competition_eligible'])
        a,r,b=self.run_native(enabled=True,error=True)
        self.assertEqual(a['signal_id'],b)
        self.assertIsNone(a['sweep_score'])
        with patch.object(mod,'observe',side_effect=ValueError('whole observer failed')):
            a,r,b=self.run_native(enabled=True,count=1)
        self.assertEqual(a['signal_id'],b)
        self.assertTrue(all(a[k] is None for k in mod.FIELDS))
        self.assertEqual(a[mod.RECEIPT]['admission_observation']['observation_status'],'OBSERVER_ERROR')
        self.assertEqual(a[mod.RECEIPT]['admission_observation']['delta_source'],'UNKNOWN')

if __name__=='__main__':unittest.main()
