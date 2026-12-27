"""Native Phase2 exact sparse qualifying tape tests (no exchange I/O)."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest import TestCase
from unittest.mock import patch
import os
import atlas_intraday as pilot
import atlas_requote as rq
import alfa_jit_depth_refresh as jit
import alfa_alt_trend_pilot as trend
import mexc_profit_v168 as p
from test_alfa_alt_trend_pilot import frame,candidate as trend_candidate
import test_atlas_two_phase as phase_fixtures
NOW=int(datetime(2026,12,27,12,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)

def raw_tape():
    rows=[dict(t=NOW+50,T=1,M=1,p=100.,v=1.),dict(t=NOW+40,T=2,M=1,p='100',v='1')]
    rows.extend(dict(t=NOW-31000-i,T=1+i%2,M=2,p=100.,v=1.) for i in range(98))
    return {'success':True,'code':0,'data':rows}

class SparseLimitTests(TestCase):
    def setUp(self):
        self.fx=phase_fixtures.Phase2Finalists(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.fx.now=self.fx.fx.now=self.fx.fx.fx.NOW=NOW
        self.flags=patch.dict(os.environ,{'BZU_V176_FLOW_REQUIRED':'true'})
        self.flags.start();self.addCleanup(self.flags.stop)
    def run_case(self,order='LIMIT',side=1,enabled=True,tape=None,mutate=None,depth_age=210,
                 delta=0.,fallback=True,clock=NOW+310,confirmed=True,ticker_mutate=None):
        from alfa_alt_trend_research import trend_verdict,STEP
        c=self.fx.fx.candidate(order,side=side)
        f=frame(side,side);f['asof']=NOW//STEP*STEP
        ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context']
        ctx['residual']['asof']=f['asof']
        ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
        c['v178_context']=ctx
        book=deepcopy(self.fx.fx.fx.book);book['_v168_asof']=NOW
        original=deepcopy(c)
        if tape is None:tape=raw_tape()
        bid,ask=round(c['bid']+side*delta,2),round(c['ask']+side*delta,2)
        depth=self.fx.fx.payload(c,ts=NOW+310-depth_age,bid=bid,ask=ask)
        if mutate:mutate(depth)
        ticker=dict(timestamp=NOW+250,symbol=c['symbol'],bid1=bid,ask1=ask,lastPrice=bid,fairPrice=(bid+ask)/2)
        if ticker_mutate:ticker_mutate(ticker)
        calls=[]
        class Session:
            def can_request(self):return True
            def fetch_jit(self,url,**kw):
                if 'authorize' in kw and not kw['authorize']():raise PermissionError()
                calls.append(url)
                if 'ticker' in url:return {'success':True,'data':[ticker]}
                ans=tape if 'deals' in url else depth
                if isinstance(ans,Exception):raise ans
                return ans
            fetch_jit_scoped=fetch_jit
        s=dict(book=book,nominal_ms=NOW,coexistence=True,exclusive=False,issued={},
               radar=(),two_phase=True,sparse_limit_tape=enabled)
        token=pilot._SCOPE.set(s)
        try:
            kept,_,_=trend.filter_pool([c],{c['symbol']:f},NOW,active=True)
            self.assertEqual(kept,[c]);trend.annotate_pass(c,NOW)
            cyc=jit.Cycle(rq.Capture(Session()),NOW,clock=lambda:NOW+300,
                two_phase=True,phase2_authority=pilot.phase_two_authorized,depth_fallback=fallback)
            sel,book,rejected=self.fx.fx.invoke(c,cyc,old={},clock=clock,book=book,confirmed=confirmed)
            return sel,book,cyc,calls,original,c
        finally:pilot._SCOPE.reset(token)
    def test_native_limit_only_zero_qualifying_standard_and_off(self):
        for side in (1,-1):
            with self.subTest(side=side):
                sel,book,cyc,calls,_,_=self.run_case(side=side)
                self.assertTrue(sel,cyc.report())
                import alfa_limit_tape_absence as absence
                a,=p.positions(book)
                tag=a[absence.KEY];w=a['primary_depth_admission'];tape=w['trade_refresh']
                self.assertEqual(tag['reason'],absence.REASON)
                self.assertEqual(tape['trade_count'],0);self.assertIsNone(tape['qualifying_trade_ts'])
                self.assertIsNone(tape['trade_imbalance'])
                self.assertEqual(tape['raw_recent_excluded_source_ts'],NOW+50)
                self.assertEqual(tag['placed_ts'],a['placed_ts'])
                self.assertEqual(tag['creation_depth_age_ms'],tag['creation_checked_ms']-tag['depth_source_ts'])
                self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
                self.assertEqual([x.rsplit('/',2)[-2] for x in calls],['deals','depth'])
                self.assertEqual(cyc.report()['jit_deals_final_pass'],0)
                self.assertEqual(cyc.report()['jit_no_qualifying_limit_final_pass'],1)
                self.assertEqual(w['depth_policy_tag'],'DEPTH_STANDARD_2000')
                self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
        for kw in (dict(order='MARKET'),dict(enabled=False)):
            sel,book,cyc,calls,_,_=self.run_case(**kw)
            self.assertFalse(sel);self.assertEqual(len(calls),1)
            self.assertFalse(p.positions(book))
    def test_malformed_empty_all_old_future_wrong_side_and_not_ordered_fail_closed(self):
        for case in ('empty','allold','future','wrongside','unknownM','missingM','badp','badv','boolt','unordered','wrong_response_symbol','wrong_row_symbol','429','failed','timeout'):
            tape=raw_tape()
            if case=='empty':tape['data']=[]
            elif case=='allold':tape['data']=tape['data'][2:]
            elif case=='future':tape['data'][0]['t']=NOW+301
            elif case=='wrongside':tape['data'][-1]['T']=3
            elif case=='unknownM':tape['data'][-1]['M']=9
            elif case=='missingM':tape['data'][-1].pop('M')
            elif case=='badp':tape['data'][-1]['p']='nan'
            elif case=='badv':tape['data'][0]['v']=False
            elif case=='boolt':tape['data'][-1]['t']=True
            elif case=='unordered':tape['data'][3],tape['data'][8]=tape['data'][8],tape['data'][3]
            elif case=='wrong_response_symbol':tape['symbol']='ETH_USDT'
            elif case=='wrong_row_symbol':tape['data'][-1]['symbol']='ETH_USDT'
            elif case=='429':tape['code']=429
            elif case=='failed':tape['success']=False
            elif case=='timeout':tape=TimeoutError()
            with self.subTest(case=case):
                sel,book,cyc,calls,_,_=self.run_case(tape=tape)
                self.assertFalse(sel,cyc.report());self.assertLessEqual(len(calls),1)
                self.assertFalse(book.get('consumed_signals'))
    def test_real_adverse_tape_and_book_still_veto_and_no_filtered_calls(self):
        tape={'success':True,'code':0,'data':[dict(t=NOW+50-i,T=2,M=2,p=100.,v=1.) for i in range(10)]}
        sel,book,cyc,calls,_,_=self.run_case(tape=tape)
        self.assertFalse(sel);self.assertEqual(len(calls),1)
        def adverse(depth):
            for r in depth['data']['asks']:r[1]=r[2]=1000
        sel,book,cyc,calls,_,_=self.run_case(mutate=adverse)
        self.assertFalse(sel);self.assertEqual(len(calls),2)
        self.assertFalse(p.positions(book))
        sel,book,cyc,calls,_,_=self.run_case(confirmed=False)
        self.assertFalse(sel);self.assertEqual(calls,[])
    def test_requote_exact_fallback_and_cross_or_expired_raw_fail(self):
        for side in (1,-1):
            for delta in (0.,.01):
                with self.subTest(side=side,delta=delta):
                    sel,book,cyc,calls,old,_=self.run_case(side=side,depth_age=3500,delta=delta)
                    self.assertTrue(sel,cyc.report())
                    a,=p.positions(book)
                    self.assertEqual(a['primary_depth_admission']['depth_policy_tag'],'DEPTH_FALLBACK_LIMIT_3500')
                    self.assertEqual(a['primary_depth_admission']['age_ms'],3500)
                    self.assertEqual(len(calls),3)
                    self.assertEqual((a['entry'],a['stop'],a['tp']),(old['entry'],old['stop'],old['tp']))
            for kw in (dict(depth_age=3501),dict(depth_age=3500,fallback=False),dict(delta=-.02)):
                sel,book,cyc,calls,_,_=self.run_case(side=side,**kw)
                self.assertFalse(sel,cyc.report());self.assertFalse(book.get('consumed_signals'))
        tape=raw_tape();tape['data'][0]['t']=NOW-29650;tape['data'][1]['t']=NOW-29660
        sel,book,cyc,calls,_,_=self.run_case(tape=tape,clock=NOW+500)
        self.assertFalse(sel,cyc.report());self.assertEqual(len(calls),2)
        self.assertFalse(book.get('consumed_signals'))
    def test_real_limit_expiry_tag_survives_and_explicit_cancel(self):
        import alfa_limit_tape_absence as absence
        import mexc_multi_scanner as sc
        import mexc_pending_priority as pending
        sel,book,cyc,calls,_,c=self.run_case()
        self.assertTrue(sel,cyc.report())
        active,=p.positions(book);tag=deepcopy(active[absence.KEY])
        self.assertEqual(pending.cancel_record(active,NOW+900000,'LIMIT_TEST')[absence.KEY],tag)
        when=NOW+960000;px=active['entry']+.05
        candles=[dict(t=t//1000,o=px,h=px+.01,l=px-.01,c=px,v=100.)
           for t in range((NOW//60000+1)*60000,when//60000*60000,60000)]
        row=dict(symbol=c['symbol'],quote_valid=True,analysis_fresh=False,trend_tick_valid=True,
            quote_ts=when,bid=px,ask=px+.01,price=px,candles_1m=candles)
        book['last_run_ts']=NOW;k=p.slot(c['symbol'])
        sc._advance_single_slot(k,sc._slot_group(c['cluster']),{'instruments':[row]},book,now_ms=when,advance_only=True)
        self.assertFalse(p.positions(book))
        record=book[k+'_unfilled'][-1]
        self.assertEqual(record['reason'],'LIMIT_EXPIRED')
        self.assertEqual(record[absence.KEY],tag)


    def test_protected_native_scope_only(self):
        import alfa_runtime as runtime
        import mexc_multi_scanner as sc
        env=dict(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                GITHUB_REPOSITORY_ID='1503999681',GITHUB_ACTIONS='true',
                GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REF='refs/heads/main',
                GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')
        with patch.dict(os.environ):
            runtime._paper_environment();os.environ.update(env)
            for ordinary,phase,flag,attempt in ((True,True,True,'1'),(True,True,False,'1'),
                (True,False,True,'1'),(False,True,True,'1'),(True,True,True,'2')):
                os.environ.update(ALFA_ATLAS_LIMIT_SPARSE_TAPE_ENABLED=str(flag).lower(),GITHUB_RUN_ATTEMPT=attempt)
                def probe(*args,**kwargs):
                    scope=pilot._SCOPE.get() or {}
                    self.assertEqual(scope.get('sparse_limit_tape',False),ordinary and phase and flag and attempt=='1')
                    return {}
                with patch('time.time_ns',return_value=NOW*1000000):
                    pilot.run(probe,ordinary,sc,{},dict(updated_ts=NOW,health={'source':'GITHUB_ACTIONS'}),allow_new=True,two_phase=phase)
                self.assertIsNone(pilot._SCOPE.get())

    def test_native_fill_then_real_stop_and_durable_outbox(self):
        import alfa_limit_tape_absence as absence
        import mexc_multi_scanner as sc
        import alfa_runtime as runtime
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        sel,book,cyc,calls,_,c=self.run_case()
        self.assertTrue(sel,cyc.report())
        active,=p.positions(book);tag=deepcopy(active[absence.KEY]);k=p.slot(c['symbol'])
        # Causal quote penetration by more than the exact one tick.
        first=NOW+10000;px=active['entry']-.03
        quote=dict(symbol=c['symbol'],quote_valid=True,analysis_fresh=False,trend_tick_valid=True,
                   quote_ts=first,bid=px-.01,ask=px,price=px,candles_1m=[])
        book['last_run_ts']=NOW
        sc._advance_single_slot(k,sc._slot_group(c['cluster']),{'instruments':[quote]},book,now_ms=first,advance_only=True)
        opened,=p.positions(book)
        self.assertEqual(opened['phase'],'OPEN');self.assertEqual(opened[absence.KEY],tag)
        stop=opened['stop']-.03;when=first+10000
        quote.update(quote_ts=when,bid=stop-.01,ask=stop,price=stop)
        sc._advance_single_slot(k,sc._slot_group(c['cluster']),{'instruments':[quote]},book,now_ms=when,advance_only=True)
        self.assertFalse(p.positions(book))
        final=book[k+'_history'][-1]
        self.assertEqual(final['reason'],'STOP');self.assertEqual(final[absence.KEY],tag)
        with TemporaryDirectory() as d:
            root=Path(d);runtime._reconcile_closures(root,{'closed_history':[final]})
            receipt=json.loads(next((root/'closure_events').glob('*.json')).read_text())
            self.assertEqual(receipt[absence.KEY],tag)

    def test_regular_market_and_existing_position_unchanged_with_switch_on(self):
        import alfa_limit_tape_absence as absence
        import mexc_multi_scanner as sc
        positive={'success':True,'code':0,'data':[dict(t=NOW+50,T=1,M=2,p=100.,v=1.)]}
        a,book_on,jit_on,calls_on,_,c=self.run_case(order='MARKET',tape=positive,enabled=True)
        b,book_off,jit_off,calls_off,_,_=self.run_case(order='MARKET',tape=positive,enabled=False)
        self.assertTrue(a,jit_on.report());self.assertTrue(b,jit_off.report())
        self.assertEqual(calls_on,calls_off);self.assertEqual(len(calls_on),2)
        self.assertEqual(book_on,book_off)
        active,=p.positions(book_on)
        self.assertNotIn(absence.KEY,active)
        self.assertEqual(jit_on.report()['jit_deals_final_pass'],1)
        self.assertEqual(jit_on.report()['jit_no_qualifying_limit_final_pass'],0)
        # Existing OPEN position sees identical lifecycle processing with or
        # without a later sparse pilot scope (never retroactively stamped).
        when=NOW+10000;px=active['entry'];k=p.slot(c['symbol'])
        item=dict(symbol=c['symbol'],quote_valid=True,analysis_fresh=False,trend_tick_valid=True,
                 quote_ts=when,bid=px,ask=px+.01,price=px,candles_1m=[])
        for book,flag in ((book_on,True),(book_off,False)):
            token=pilot._SCOPE.set(dict(book=book,nominal_ms=when,two_phase=True,sparse_limit_tape=flag))
            try:sc._advance_single_slot(k,sc._slot_group(c['cluster']),{'instruments':[deepcopy(item)]},book,now_ms=when,advance_only=True)
            finally:pilot._SCOPE.reset(token)
        self.assertEqual(book_on,book_off)
        self.assertFalse(any(absence.KEY in row for row in p.positions(book_on)))

    def test_optimizer_native_sparse_roundtrip(self):
        import atlas_limit_optimizer as opt
        import alfa_limit_tape_absence as absence
        self.assertFalse(opt.LIMIT_ENTRY_OPTIMIZER)
        for side in (1, -1):
            baseline = self.run_case(side=side)
            with patch.object(opt, 'LIMIT_ENTRY_OPTIMIZER', True):
                selected, book, cycle, calls, old, pick = self.run_case(side=side)
            self.assertTrue(selected, cycle.report())
            active, = p.positions(book)
            self.assertEqual(calls, baseline[3])
            self.assertEqual(active['entry'], 100 + side * .01, cycle.report())
            self.assertEqual(active['stop'], old['stop'])
            self.assertEqual(active['tp'], old['tp'])
            self.assertEqual(active['phase'], 'PENDING_LIMIT')
            self.assertEqual(active['expires_ts'] - active['placed_ts'], 900000)
            self.assertEqual(active[absence.KEY]['variant_sha256'], jit.ordinary.variant_id(pick))
            log = cycle.report()['jit_records'][0]['limit_optimizer']
            self.assertEqual(log['shift_ticks'], 1)
            self.assertGreaterEqual(log['gross_rr'], 2)
            self.assertGreaterEqual(log['net_tp'], 10)
            self.assertLessEqual(log['net_rr'], 5)
            self.assertLessEqual(log['risk_usd'], 7.5)

    def test_optimizer_preserves_original_on_missing_proof(self):
        import atlas_limit_optimizer as opt
        with patch.object(opt, 'LIMIT_ENTRY_OPTIMIZER', True), patch.object(
                opt, '_stage', side_effect=ValueError('unavailable')):
            selected, book, cycle, calls, old, pick = self.run_case()
            self.assertTrue(selected, cycle.report())
            self.assertEqual(pick['entry'], old['entry'])
            self.assertEqual(len(calls), 2)

    def test_optimizer_grid(self):
        from atlas_limit_optimizer import grid
        from decimal import Decimal as D
        for side in (1, -1):
            for distance in range(1, 101):
                c = dict(entry=100., side=side, stop=100-side, tp=100+side*2.15, tick=.01)
                mid = D('100') + side * D('.01') * distance
                levels = {name: [[mid + sign * i * D('.01'), 10, 1] for i in range(1, 11)]
                          for name, sign in [('bids', -1), ('asks', 1)]}
                prices, _, _ = grid(c, levels)
                prices = list(prices)
                self.assertEqual(prices, sorted(set(prices), reverse=side == 1))
                for price in prices:
                    self.assertEqual(price % D('.01'), 0)
                    self.assertGreaterEqual(side*(D(str(c['tp']))-price),
                                            2*side*(price-D(str(c['stop']))))
                    self.assertGreaterEqual(side*(mid+side*D('.01')-price), D('.01'))

    def test_optimizer_regular_and_passive_trend(self):
        import atlas_limit_optimizer as opt
        scope = pilot._SCOPE

        class PassiveScope:
            def set(self, value):
                return scope.set(dict(value, passive_legacy_trend=True))

            get = scope.get
            reset = scope.reset

        tape = {'success': True, 'code': 0, 'data': [
            dict(t=NOW+50-i, T=1+i%2, M=2, p=100., v=1.) for i in range(10)]}
        with patch.object(opt, 'LIMIT_ENTRY_OPTIMIZER', True), patch.object(pilot, '_SCOPE', PassiveScope()):
            for deals in (tape, raw_tape()):
                selected, book, cycle, calls, old, pick = self.run_case(tape=deals)
                self.assertTrue(selected, cycle.report())
                self.assertEqual(pick['entry'], 100.01, cycle.report())
                self.assertEqual(len(calls), 2)
            for kw in (dict(depth_age=3500), dict(depth_age=3500, delta=.01)):
                selected, book, cycle, calls, old, pick = self.run_case(**kw)
                self.assertTrue(selected, cycle.report())
                self.assertEqual(pick['entry'], old['entry'])
                self.assertEqual(len(calls), 3)

    def test_optimizer_respects_cluster_and_contract_column(self):
        from atlas_limit_optimizer import grid
        levels = {'bids': [[101-i, 50 if i>=6 else 1, 1000 if i==0 else 1] for i in range(10)],
                  'asks': [[102+i, 4, 1] for i in range(10)]}
        c = dict(entry=92, stop=91, tp=125, tick=1, side=1)
        prices, micro, support = grid(c, levels)
        self.assertEqual(support, 95)
        self.assertEqual(float(micro), 101.2)
        self.assertEqual(next(prices), 96)
