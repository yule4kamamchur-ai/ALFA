"""Actual native breakout/retest nomination to ATR variant: offline fixture.

No patched strategy decisions. Synthetic closed OHLC, existing native scanner
transport fixture and liquidation capture only. No exchange request.
"""
from copy import deepcopy
from contextlib import nullcontext
import os
from unittest import TestCase
from unittest.mock import patch

import alfa_clean_profile as clean
import alfa_rank_modifiers as rank
from alfa_context_adaptive import context_features
import alfa_runtime as rt
import alfa_alt_trend_research as trend
import mexc_early_v1687 as early
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import mexc_signal_gate_v176 as gate
from alfa_h1_atr_variant import build_alternate
import test_market_break_retest as br
import test_alfa_runtime as stock
import atlas_intraday as pilot
from atlas_requote import Capture
from test_atlas_persistent_coexistence import ENV as NATIVE_ENV, SWITCH as COEXIST_SWITCH

def source_bars():
    base,m,f,m15,h,now=br.fixture()
    # Existing native PR123 profitable geometry fixture, plus 40 earlier
    # continuous H1 bars to make the 111-bar ATR reference available.
    f[-1]=br.b(br.T-300000,99.85,100.55,99.8,100.39,200.)
    m[-3]=br.b(br.T-60000,100.1,100.55,99.9,100.39,200.)
    m[-2]=br.b(br.T,100.39,100.4,99.99,100.02)
    m[-1]=br.b(br.T+60000,100.02,100.16,100.,100.12)
    for i in range(65,80):
        x=h[i];level=97.5+(i-65)*.13
        h[i]=br.b(x.ts,level,level+.20,level-.1,level+.1)
    h[-7]=br.b(h[-7].ts,98.5,98.8,97.9,98.55)
    m15[45]=br.b(m15[45].ts,m15[45].open,105.1,m15[45].low,m15[45].close,100)
    older=[br.b(h[0].ts-(40-i)*3600000,89+i*.025,89+i*.025+.4,89+i*.025-.4,89+i*.025) for i in range(40)]
    h=older+h
    base.update(bid=100.09,ask=100.1,price=100.1)
    return base,(m,f,m15,h,[]),now

def bars(rows):
    return [dict(t=x.ts//1000,o=x.open,h=x.high,l=x.low,c=x.close,v=x.volume) for x in rows]

def state_fixture():
    """Use with patched time and native _paper_environment/clean scope."""
    base,series,now=source_bars()
    state=sc.run_scan(fetcher=stock.fixture,now_ms=now,memory={},apply_locks=False,primary_profit=True)
    row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
    inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
    row.update(base)
    for k,rs in zip(('Min1','Min5','Min15','Min60','Hour4'),series):
        row.setdefault('_potential_series',{})[k]=bars(rs)
    src=inputs['SUI_USDT'];src.update(tick=.01,price=100.1,_alpha_candidates=[])
    fx=stock.TwoRiskSlotsTests(methodName='runTest');fx.NOW=now;fx.setUp()
    try:
        liq=fx.candidate('SUI_USDT');liq.update(entry=100.1);fx.liquidation_fixture(liq)
        book=deepcopy(fx.book)
    finally:
        fx.doCleanups()
    liq['liquidation_mark'].update(bid=100.09,ask=100.1)
    row.update({k:liq[k] for k in ('contract_spec','liquidation_metadata','liquidation_mark')})
    state['instruments']=[row]
    state['health']['source']='GITHUB_ACTIONS';state['health']['microstructure_schedule']='DEPTH_LAST'
    state['btc_macro']={'state':'BULLISH','pressure':{'level':1,'pressure_side':1,'z_15m':1.2,'asof_ts':now}}
    row['relative_alpha']={'available':True,'label':'LEADER'}
    row['v178_relative']={'asof':now//900000*900000,'z30':.2,'z60':.3,'z240':.4,'turn':.1}
    return state,inputs,flow,book,series,now


def phase2_fixture(*,enabled,fail=False,passive=False,fail_record=False):
    _,_,now=source_bars()
    calls=[]
    with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now+300)*1000000),patch('time.monotonic',return_value=10.),clean.cycle(True):
        rt._paper_environment()
        os.environ.update(NATIVE_ENV)
        os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true',
            ALFA_CLEAN_ECONOMICS_V2='true',ALFA_CONTEXT_ADAPTIVE_ENABLED='true',ALFA_CONTEXT_ADAPTIVE_MODE='RANK_ONLY',
            ALFA_CONTEXT_ATR_BUFFER_ENABLED='true' if enabled else 'false',ALFA_ATLAS_24H_ENTRY_ENABLED='true',
            ALFA_ALT_TREND_PAPER_PILOT='true',**{COEXIST_SWITCH:'true'})
        if passive:
            os.environ.update(ALFA_ATLAS_PASSIVE_PROBATION_ENABLED='true',ALFA_ATLAS_PASSIVE_LEGACY_TREND_ENABLED='true')
        state,inputs,_,book,series,now=state_fixture()
        state['health']['microstructure_schedule']='TWO_PHASE'
        row=state['instruments'][0];bid,ask=row['bid'],row['ask']
        class Session:
            def can_request(self):return True
            def fetch_jit(self,url,**options):
                if 'authorize' in options and not options['authorize']():raise PermissionError('fixture authority did not pass')
                calls.append(url)
                if '/deals/' in url:
                    return {'success':True,'data':[dict(t=now+50,T=1,M=2,p=ask,v=1.)]}
                if '/depth/' in url:
                    return {'success':True,'data':{'timestamp':now+50,
                            'asks':[[round(ask+i*.01,2),10,5] for i in range(10)],
                            'bids':[[round(bid-i*.01,2),10,5] for i in range(10)]}}
                raise AssertionError('Unexpected fixture network call '+url)
            fetch_jit_scoped=fetch_jit
        capture=Capture(Session())
        failure=patch('alfa_h1_atr_variant.build_alternate',return_value=(None,'TEST_ATR_SOURCE_HOLD')) if fail else nullcontext()
        from alfa_jit_depth_refresh import Cycle
        original_record=Cycle.phase2_record
        def record_then_fail(self,c,*args):
            result=original_record(self,c,*args)
            if c.get('stop')==97.87:
                raise RuntimeError('test partial phase2 record')
            return result
        record_failure=patch.object(Cycle,'phase2_record',record_then_fail) if fail_record else nullcontext()
        with failure,record_failure:
            out=pilot.run(p.update,True,sc,book,state,inputs,allow_new=True,flow={},
                          jit_depth_fetcher=capture,jit_deals_refresh=True,two_phase=True,depth_fallback=True)
        return out,book,calls

class RawDetectorToATR(TestCase):
    def test_actual_phase2_pair_commit_and_exact_fallback(self):
        off,old,old_gets=phase2_fixture(enabled=False)
        on,new,new_gets=phase2_fixture(enabled=True)
        fallback,unchanged,fb_gets=phase2_fixture(enabled=True,fail=True)
        want=['https://api.mexc.com/api/v1/contract/deals/SUI_USDT?limit=100',
              'https://api.mexc.com/api/v1/contract/depth/SUI_USDT?limit=10']
        self.assertEqual(old_gets,want);self.assertEqual(new_gets,want);self.assertEqual(fb_gets,want)
        def funnel(summary):return summary['decision_audit']['market_limit_funnel']['native_market_break_retest']
        self.assertEqual(funnel(off),funnel(on));self.assertEqual(funnel(off),funnel(fallback))
        self.assertEqual(funnel(on)['raw'],1);self.assertEqual(funnel(on)['targets'],2)
        self.assertEqual(funnel(on)['funded_preview']['FUNDED_PREVIEW_PASS'],1)
        self.assertEqual(funnel(on)['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        for result,book in ((off,old),(on,new),(fallback,unchanged)):
            phase2=result['two_phase_scan']['stage2']
            self.assertEqual([phase2[k] for k in ('attempts','selected','standard_pass','deals_fetch_attempts','depth_fetch_attempts','ticker_recheck_attempts')],[1,1,1,1,1,0])
            self.assertEqual(result['decision_audit']['admitted_count'],1)
            self.assertEqual(book['admissions'],1)
            self.assertEqual(len(p.positions(book)),1)
        self.assertEqual(on['atr_buffer']['outcomes'],{'ATR_APPLIED_NATIVE':1})
        self.assertEqual(fallback['atr_buffer']['outcomes'],{'TEST_ATR_SOURCE_HOLD':1})
        self.assertEqual(on['atr_buffer']['evaluated'],1);self.assertEqual(on['atr_buffer']['applied'],1)
        self.assertEqual(fallback['atr_buffer']['applied'],0)
        a,b=p.positions(old)[0],p.positions(new)[0]
        self.assertEqual((a['initial_stop'],b['initial_stop']),(97.86,97.87))
        self.assertEqual((a['entry'],a['tp']),(b['entry'],b['tp']))
        self.assertEqual(a['signal_event_key'],b['signal_event_key'])
        self.assertEqual(old['consumed_signals'],new['consumed_signals'])
        self.assertEqual(a[rank.RECEIPT]['rank_observation'],b[rank.RECEIPT]['rank_observation'])
        r=b[rank.RECEIPT]['atr_buffer'];self.assertEqual(r['factor'],.8)
        self.assertEqual(r['baseline_stop'],a['initial_stop']);self.assertEqual(r['selected_stop'],b['initial_stop'])
        self.assertNotEqual(r['baseline_variant_sha256'],r['selected_variant_sha256'])
        self.assertEqual(r['baseline_variant_sha256'],a['primary_depth_admission']['variant_sha256'])
        self.assertEqual(r['selected_variant_sha256'],b['primary_depth_admission']['variant_sha256'])
        self.assertEqual(on['primary_depth_final_gate']['jit_records'][0]['variant_sha256'],r['selected_variant_sha256'])
        self.assertGreaterEqual(b['sizing']['v168_net_tp_usd'],10.)
        self.assertTrue(p._valid_primary_leverage_record(b,b['sizing']))
        # Same fake monotonic/wall clocks: only the explicit ATR observer
        # status may differ from the OFF baseline on failed preparation.
        fallback_book=deepcopy(unchanged)
        fallback_book['last_summary'].pop('atr_buffer')
        self.assertEqual(fallback_book,old)

    def test_passive_alias_and_atomic_record_failure(self):
        import atlas_passive_gates as passive
        off,old,off_gets=phase2_fixture(enabled=False,passive=True)
        on,new,on_gets=phase2_fixture(enabled=True,passive=True)
        fallback,unchanged,fail_gets=phase2_fixture(enabled=True,passive=True,fail_record=True)
        self.assertEqual(off_gets,on_gets);self.assertEqual(off_gets,fail_gets)
        self.assertEqual(len(off_gets),2)
        for result in (on,fallback):
            self.assertEqual(result[passive.KEY]['evaluated_variants'],off[passive.KEY]['evaluated_variants'])
            self.assertEqual(result[passive.KEY]['new_admissions']['count'],1)
        self.assertEqual(on['atr_buffer']['outcomes'],{'ATR_APPLIED_NATIVE':1})
        self.assertEqual(fallback['atr_buffer']['outcomes'],{'ATR_FALLBACK_BASELINE':1})
        a,b=p.positions(old)[0],p.positions(new)[0]
        self.assertEqual(b[passive.KEY],a[passive.KEY])
        self.assertEqual(b['initial_stop'],97.87)
        fallback_book=deepcopy(unchanged)
        fallback_book['last_summary'].pop('atr_buffer')
        self.assertEqual(fallback_book,old)

    def test_full_native_baseline_update_default_off(self):
        _,_,now=source_bars()
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),clean.cycle(True):
            rt._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true',ALFA_CLEAN_ECONOMICS_V2='true')
            state,inputs,flow,book,_,now=state_fixture()
            out=p.update(sc,book,state,inputs,allow_new=True,flow=flow)
            audit=out['decision_audit']['market_limit_funnel']['native_market_break_retest']
            self.assertEqual(audit['raw'],1)
            self.assertEqual(audit['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
            positions=p.positions(book)
            self.assertEqual(len(positions),1)
            a=positions[0]
            self.assertEqual((a['symbol'],a['entry'],a['initial_stop'],a['tp']),('SUI_USDT',100.1,97.86,105.1))
            self.assertEqual(a['v178_context']['entry_model'],early.BREAK_RETEST)
            self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10.)
            self.assertEqual(a['primary_depth_admission']['status'],'PASS')

    def test_actual_native_source_full_funded_geometry_and_closed_prefix(self):
        _,_,now=source_bars()
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),clean.cycle(True):
            rt._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true',ALFA_CLEAN_ECONOMICS_V2='true')
            state,inputs,flow,book,series,now=state_fixture()
            base=deepcopy(state['instruments'][0])
            m,f,m15,h,_=series
            spec=sc.instrument_spec('SUI_USDT')
            raw,why=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,spec=spec,existing=[])
            self.assertEqual(why,'READY')
            self.assertEqual(len(raw),1)
            r=raw[0];self.assertTrue(early.is_break_retest_candidate(r))
            prepared=p.prepare(sc,base,r,[],[],{},now,m,f,m15,h,spec,clean_primary=True)
            self.assertIsNotNone(prepared)
            ctx=p.paired.context(p.st.context(m15,h,now),early.local_context(f,m15,h,now),
                                 base['relative_alpha'],base['v178_relative'],1,state['btc_macro'])
            ctx['entry_model']=early.BREAK_RETEST
            frame=trend.market_frame(m15,now)
            ctx['alt_trend_v1']=trend.trend_verdict(frame,1,ctx,now)
            prepared['v178_context']=ctx
            prepared['v178_origin']=p.paired.origin(prepared)
            self.assertEqual(ctx['alt_trend_v1']['joint_retest'],'PASS')
            entry,why=p.dna.market_variant_reason(prepared,series,now,clean_primary=True)
            self.assertIsNotNone(entry,why)
            targets=p.potential_targets(entry,series,now,[],clean_primary=True)
            self.assertEqual(len(targets),1)
            baseline=gate.apply_ttl(p.dna.tag(targets[0]))
            observed=context_features(baseline,series,now)
            self.assertEqual(observed['atr_status'],'OBSERVED')
            self.assertEqual(observed['atr_pct'],0.)
            factor=observed['atr_buffer_multiplier']
            self.assertEqual(factor,.8)
            alternate,why=build_alternate(baseline,series,[],now,factor,original_entry_variant=entry,
                                         original_detector_candidate=prepared)
            self.assertIsNotNone(alternate,why)
            self.assertEqual(baseline['tp'],alternate['tp'])
            self.assertNotEqual(baseline['stop'],alternate['stop'])
            self.assertEqual(baseline['signal_event_key'],alternate['signal_event_key'])
            for candidate in (baseline,alternate):
                trial=deepcopy(candidate)
                z=p.size(trial,book,primary_final=True)
                self.assertIsNotNone(z,trial.get('alpha_execution_reason'))
                self.assertTrue(p._primary_funded_preview_money_ok(trial,z))
                self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
            future=(m+[br.b(now//60000*60000,100.,200.,20.,100.)],f,m15,
                    h+[br.b(now//3600000*3600000,100.,200.,20.,100.)],[])
            raw2,_=early.break_retest_market(sc,base,{},now,m=future[0],f=f,fifteen=m15,hour=future[3],spec=spec,existing=[])
            self.assertEqual(raw2,raw)
            self.assertEqual(context_features(baseline,future,now),observed)
            same,why=build_alternate(baseline,future,[],now,factor,original_entry_variant=entry,
                                     original_detector_candidate=prepared)
            self.assertEqual(alternate,same,why)
            self.assertEqual(p.positions(book),[])

if __name__=='__main__':
    import unittest
    unittest.main()
