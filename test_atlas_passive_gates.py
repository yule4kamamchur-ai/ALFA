"""Offline protected native admission pilot regressions."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
import atlas_intraday as pilot
import mexc_asset_dna_v171 as dna
import alfa_alt_trend_pilot as trend
from test_alfa_alt_trend_pilot import frame,candidate as trend_candidate
from test_v171_source_gate_off_ab import candidate as dna_candidate

NOW=int(datetime(2026,12,27,12,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)
EV=dict(exact_effective_n=0,exact_mean_r=0,route_exact_effective_n=0,
        route_exact_mean_r=0,route_exact_wins=0,route_exact_sum_r=0,
        prior_r=0,exact_r=0,n=0,observed_mean_r=0,prior_wr=0,
        exact_n=0)
Z=dict(v168_net_tp_usd=12.,portfolio_reserved_risk_usd=7.5)

class PassiveGateTests(unittest.TestCase):
    def scope(self,p=True,t=True):
        return dict(book={},nominal_ms=NOW,coexistence=True,exclusive=False,issued={},
                    radar=(),passive_probation=p,passive_legacy_trend=t)
    def admission(self,c=None,*,regime='TREND',btc=False,override=False):
        class Cache:
            def get(self,c):return dict(EV)
            def route_health(self,r):return (False,True,False,{},(),None)
        c=c or dna_candidate(order='LIMIT')
        if btc:c={**c,'side':-1}
        return dna.admission(c,Z,[],NOW,{'state':regime,'side':c['side']},
            {'side':0,'er':0,'move_atr':0},evidence_cache=Cache(),
            btc_macro={'state':'BULLISH'} if btc else {},
            rel_alpha={'available':True,'label':'LEADER'} if btc else {},
            **({'passive_probation':True} if override else {}))
    def test_probation_passive_continues_later_flat_btc_gates_and_scope(self):
        self.assertEqual(self.admission()['status'],'V171_PROBATION_NEEDS_EXPANSION')
        self.assertEqual(self.admission(override=True)['status'],'V171_PROBATION_NEEDS_EXPANSION')
        for flag in (False,True):
            token=pilot._SCOPE.set(self.scope(p=flag,t=False))
            try:
                r=self.admission(override=True)
                self.assertEqual(r['eligible'],flag)
                self.assertEqual(r['v171_rank'],self.admission()['v171_rank'])
                self.assertEqual(self.admission(regime='FLAT',override=True)['status'],
                    'V1711_FLAT_WITHOUT_BREAK' if flag else 'V171_PROBATION_NEEDS_EXPANSION')
                self.assertEqual(self.admission(btc=True,override=True)['status'],
                    'V176_BTC_BULLISH_SHORT_LEADER' if flag else 'V171_PROBATION_NEEDS_EXPANSION')
            finally:pilot._SCOPE.reset(token)
    def legacy(self):
        from alfa_alt_trend_research import trend_verdict,STEP
        c=trend_candidate(side=-1);f=frame();f['asof']=NOW//STEP*STEP
        c['v178_context']['residual']['asof']=f['asof']
        c['v178_context']['alt_trend_v1']=trend_verdict(f,-1,c['v178_context'],NOW)
        c['signal_id']='fixture';c['signal_event_key']='fixture:event';c['primary_target_origin']='NATIVE_BASE'
        return c,f
    def test_authentic_legacy_passive_only_and_forged_marker_rejected(self):
        import atlas_passive_gates as passive
        for flag in (False,True):
            token=pilot._SCOPE.set(self.scope(p=False,t=flag))
            try:
                c,f=self.legacy();frozen=deepcopy(c)
                kept,blocked,report=trend.filter_pool([c],{c['symbol']:f},NOW,active=True)
                self.assertEqual(bool(kept),flag)
                self.assertEqual(c,frozen)
                if flag:
                    self.assertEqual(report['passive_would_block'],1)
                    tr=passive.observation(c,NOW,passive.TREND)
                    self.assertEqual(tr['classification'],passive.BLOCK)
                    trend.annotate_pass(c,NOW)
                    self.assertEqual(pilot.final_coexistence_model(c,NOW,NOW,NOW),pilot.LEGACY_PAPER)
                    self.assertIsNone(pilot.final_coexistence_model(deepcopy(c),NOW,NOW,NOW))
                    broken=deepcopy(c);broken['v178_context']['alt_trend_v1']['confirmation']='tampered'
                    self.assertFalse(trend.filter_pool([broken],{broken['symbol']:f},NOW,active=True)[0])
                    c['v178_context']['alt_trend_v1']['joint_retest']='PASS'
                    self.assertIsNone(pilot.final_coexistence_model(c,NOW,NOW,NOW))
                    c['v178_context']['alt_trend_v1']['asof']-=900000
                    self.assertIsNone(pilot.final_coexistence_model(c,NOW,NOW,NOW))
                c,f=self.legacy()
                self.assertFalse(trend.filter_pool([c],{},NOW,active=True)[0])
                if flag:
                    limit,f=self.legacy();limit['order_type']='LIMIT'
                    kept,_,_=trend.filter_pool([limit],{limit['symbol']:f},NOW,active=True)
                    self.assertEqual(kept,[limit]);trend.annotate_pass(limit,NOW)
                    self.assertEqual(pilot.final_coexistence_model(limit,NOW,NOW,NOW),pilot.LEGACY_PAPER)
                    limit['entry']-=.01
                    self.assertIsNone(pilot.final_coexistence_model(limit,NOW,NOW,NOW))
                for p in ({'v167_route':'MEMORY_RETEST'},{'primary_target_origin':'ALTERNATIVE_EXT'}):
                    row={**c,**p};self.assertFalse(trend.filter_pool([row],{row['symbol']:f},NOW,active=True)[0])
            finally:pilot._SCOPE.reset(token)
    def test_actual_tag_and_explicit_cancellation(self):
        import atlas_passive_gates as passive
        import mexc_pending_priority as pending
        s=self.scope();token=pilot._SCOPE.set(s)
        try:
            c,f=self.legacy();trend.filter_pool([c],{c['symbol']:f},NOW,active=True)
            passive.observe(c,NOW,passive.PROBATION,passive.BLOCK,passive.PROBATION_REASON,bypassed=True)
            watch=[c];original=deepcopy(c);passive.isolate_watch(c,watch)
            self.assertIsNot(watch[0],c);self.assertEqual(watch[0],original)
            active={**c,'placed_ts':NOW+100,'phase':'PENDING_LIMIT'}
            passive.stamp(c,active,NOW,s['book'])
            tag=deepcopy(active[passive.KEY])
            self.assertEqual(tag['placed_ts'],NOW+100)
            self.assertEqual(tag['probation']['classification'],passive.BLOCK)
            self.assertEqual(tag['legacy_trend']['classification'],passive.BLOCK)
            self.assertNotIn(passive.KEY,c);self.assertNotIn(passive.KEY,watch[0])
            self.assertEqual(pending.cancel_record(active,NOW+900000,'LIMIT_EXPIRED')[passive.KEY],tag)
            self.assertNotIn(passive.KEY,pending.cancel_record(c,NOW+900000,'LIMIT_EXPIRED'))
            report=passive.report(s['book'],[],[],[active],NOW)
            self.assertEqual(report['cancelled']['count'],1)
            self.assertEqual(report['closed']['count'],0)
        finally:pilot._SCOPE.reset(token)
    def test_actual_protected_run_and_independent_switches(self):
        import atlas_passive_gates as passive
        import alfa_runtime
        import mexc_multi_scanner as sc
        with patch.dict(os.environ):
            alfa_runtime._paper_environment()
            env=dict(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                GITHUB_REPOSITORY_ID='1503999681',GITHUB_ACTIONS='true',
                GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REF='refs/heads/main',
                GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')
            os.environ.update(env)
            for p,t,ordinary in ((True,False,True),(False,True,True),(False,False,True),(True,True,False)):
                os.environ.update(ALFA_ATLAS_PASSIVE_PROBATION_ENABLED=str(p).lower(),ALFA_ATLAS_PASSIVE_LEGACY_TREND_ENABLED=str(t).lower())
                def callback(*args,**kw):
                    self.assertEqual(passive.enabled(passive.PROBATION,NOW),p and ordinary)
                    self.assertEqual(passive.enabled(passive.TREND,NOW),t and ordinary)
                    return {}
                with patch('time.time_ns',return_value=NOW*1000000):
                    pilot.run(callback,ordinary,sc,{},dict(updated_ts=NOW,health={'source':'GITHUB_ACTIONS'}),allow_new=True)
                self.assertIsNone(pilot._SCOPE.get())


    def test_actual_phase2_market_and_limit_lifecycle_tags(self):
        import atlas_passive_gates as passive
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import alfa_runtime as runtime
        from alfa_alt_trend_research import trend_verdict,STEP
        from test_atlas_two_phase import Phase2Finalists
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        fx=Phase2Finalists(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        fx.now=fx.fx.now=fx.fx.fx.NOW=NOW
        for order in ('MARKET','LIMIT'):
            with self.subTest(order=order):
                c=fx.fx.candidate(order,side=-1);f=frame();f['asof']=NOW//STEP*STEP
                ctx=trend_candidate(sym=c['symbol'],side=-1,f=f)['v178_context']
                ctx['residual']['asof']=f['asof']
                ctx['alt_trend_v1']=trend_verdict(f,-1,ctx,NOW)
                c['v178_context']=ctx
                book=deepcopy(fx.fx.fx.book);book['_v168_asof']=NOW
                s=self.scope();s.update(book=book,two_phase=True)
                token=pilot._SCOPE.set(s)
                try:
                    self.assertEqual(trend.filter_pool([c],{c['symbol']:f},NOW,active=True)[0],[c])
                    trend.annotate_pass(c,NOW)
                    passive.observe(c,NOW,passive.PROBATION,passive.BLOCK,passive.PROBATION_REASON,bypassed=True)
                    cyc,calls=fx.cycle(c,authority=pilot.phase_two_authorized)
                    sel,book,_=fx.fx.invoke(c,cyc,old={},clock=NOW+310,book=book)
                    self.assertTrue(sel,cyc.report())
                    self.assertEqual(len(calls),2)
                    active,=p.positions(book);tag=deepcopy(active[passive.KEY])
                    self.assertEqual(tag['decision_ts'],NOW)
                    self.assertEqual(tag['placed_ts'],active['placed_ts'])
                    self.assertEqual(tag[passive.TREND]['classification'],passive.BLOCK)
                    self.assertEqual(tag[passive.PROBATION]['classification'],passive.BLOCK)
                    self.assertFalse(active['tp1_enabled'])
                    self.assertLessEqual(active['sizing']['portfolio_reserved_risk_usd'],7.5)
                    self.assertGreaterEqual(active['sizing']['v168_net_tp_usd'],10)
                finally:pilot._SCOPE.reset(token)
                # Real scanner expiry/stop, not a fabricated closure; old orders
                # without a placement tag are never labelled retroactively.
                when=NOW+(120000 if order=='MARKET' else 960000)
                px=active['stop']+.02 if order=='MARKET' else active['entry']-.05
                candles=[dict(t=t//1000,o=px,h=px+.01,l=px-.01,c=px,v=100.)
                    for t in range((NOW//60000+1)*60000,when//60000*60000,60000)]
                row=dict(symbol=c['symbol'],quote_valid=True,analysis_fresh=False,trend_tick_valid=True,
                    quote_ts=when,bid=px-.01,ask=px,price=px,candles_1m=candles)
                book['last_run_ts']=NOW
                k=p.slot(c['symbol'])
                sc._advance_single_slot(k,sc._slot_group(c['cluster']),{'instruments':[row]},book,now_ms=when,advance_only=True)
                self.assertFalse(p.positions(book))
                final=book[k+('_history' if order=='MARKET' else '_unfilled')][-1]
                self.assertEqual(final['reason'],'STOP' if order=='MARKET' else 'LIMIT_EXPIRED')
                self.assertEqual(final[passive.KEY],tag)
                if order=='MARKET':
                    with TemporaryDirectory() as d:
                        root=Path(d);runtime._reconcile_closures(root,{'closed_history':[final]})
                        receipt=json.loads(next((root/'closure_events').glob('*.json')).read_text())
                        self.assertEqual(receipt[passive.KEY],tag)

