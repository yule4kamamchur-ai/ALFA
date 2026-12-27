import unittest
from unittest.mock import patch
import atlas_intraday as pilot
import mexc_multi_scanner as sc
import mexc_lifecycle as life
import mexc_asset_dna_v171 as dna
import mexc_smc_v1686 as smc

NOW=1798106400000//900000*900000

def fixture(side=1, distance=.1):
    def bar(ts, o,h,l,c):
        return sc.Bar(ts, o,h,l,c,100) if side==1 else sc.Bar(ts,200-o,200-l,200-h,200-c,100)
    f=[bar(NOW-(72-i)*300000,100.3,100.4,100,100.1) for i in range(72)]
    f[-20]=bar(f[-20].ts,100.2,102.6,100,100.1)
    m=[bar(NOW-(30-i)*60000,100.1,100.15,100.02,100.05) for i in range(30)]
    m[-3]=bar(m[-3].ts,100.05,100.08,99.8,99.95)
    m[-2]=bar(m[-2].ts,99.95,100.04,99.89,100.01)
    m[-1]=bar(m[-1].ts,100.01,100.26,100,100.20)
    f[-1]=bar(f[-1].ts,100.1,100.26,99.8,100.2)
    quote=100+side*distance
    b=dict(symbol='SUI_USDT',tick=.01,bid=round(quote-(.01 if side==1 else 0),2),
           ask=round(quote+(.01 if side==-1 else 0),2),quote_ts=NOW,contract_spec={'maxLeverage':10},
           quote_valid=True,analysis_fresh=True,trend_tick_valid=True)
    return b,(m,f,[],[],[])

class Pilot(unittest.TestCase):
    def test_both_directions_and_routes(self):
        for side in (1,-1):
            for distance,order in ((.10,'MARKET'),(.25,'LIMIT')):
                base,series=fixture(side,distance)
                rows=pilot.detect(base,series,NOW,{},sc.instrument_spec('SUI_USDT'))
                self.assertEqual(len(rows),1)
                x=rows[0]
                self.assertEqual((x['order_type'],x['side']),(order,side))
                self.assertGreaterEqual(x['rr'],2)
                self.assertFalse(x['tp1_enabled'])
                self.assertEqual(x['tp'],102.6 if side==1 else 97.4)
                self.assertEqual(x['entry'],100 if order=='LIMIT' else base['ask' if side==1 else 'bid'])

    def test_full_exit(self):
        a=dict(entry=100.,stop=99.,tp=102.,risk=1.,side=1,phase='OPEN',opened_ts=NOW,
               v171_runner=True,v171_entry={'kind':pilot.MODEL},processed_until_ts=NOW)
        data=dict(bid=102.,ask=102.01,quote_valid=True,quote_ts=NOW+1000,candles_1m=[])
        res=life.advance(a,data,NOW+1000,round_price=sc.round_price)
        self.assertEqual(res['reason'],'TAKE_PROFIT')
        self.assertFalse(a.get('tp1_hit'))

    def test_native_paper(self,*,targeted=False,moved=False,phase2=False,fallback=False):
        import os
        import alfa_runtime as runtime
        import test_alfa_runtime as stock
        import test_atlas_jit_depth_off as helpers
        import mexc_profit_v168 as engine
        for distance,order in ((.10,'MARKET'),(.25,'LIMIT')):
            refresh=targeted
            with self.subTest(order=order,refresh=refresh),patch.dict(os.environ),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW+100)*1000000):
                runtime._paper_environment()
                os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                    ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                    ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                    GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')
                state=sc.run_scan(fetcher=stock.fixture,now_ms=NOW,memory={},apply_locks=False,primary_profit=True)
                sym='SUI_USDT'
                row=next(r for r in state['instruments'] if r['symbol']==sym)
                inputs=state.pop('_v164_inputs')
                base,series=fixture(1,distance)
                row.update(base,price=base['ask'],_primary_alt_inputs_ready_ms=NOW-30)
                fx=stock.TwoRiskSlotsTests(methodName='runTest')
                fx.NOW=NOW
                fx.setUp()
                try:
                    witness=fx.candidate(sym)
                    witness.update(entry=base['ask'])
                    fx.liquidation_fixture(witness)
                finally:
                    fx.doCleanups()
                row.update({k:witness[k] for k in ('contract_spec','liquidation_metadata','liquidation_mark')})
                row['liquidation_mark'].update(bid=base['bid'],ask=base['ask'])
                def bars(step):
                    return [sc.Bar(NOW//step*step-(80-i)*step,95+i*.06,95.3+i*.06,94.9+i*.06,95.2+i*.06,100.) for i in range(80)]
                m15=bars(900000)
                # Anchor synthetic H1 structure to the last complete UTC hour.
                offset = (NOW - 3*900000) % 3600000 // 900000 - 1
                for i in range(60-offset,68-offset):
                    m15[i]=sc.Bar(m15[i].ts,102.,102.3,101.9,102.1,100.)
                series=(*series[:2],m15,bars(3600000),bars(14400000))
                for k,tf,data in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),series):
                    row[k]=helpers.NativeUpdateTests.bars(data)
                    row.setdefault('_potential_series',{})[tf]=row[k]
                state['instruments']=[row]
                row['v178_relative']={'asof':NOW//900000*900000,'z30':.3,'z60':.4,'z240':.6,'turn':.1}
                row['relative_alpha']={'available':True,'label':'LEADER'}
                state['health'].update(source='GITHUB_ACTIONS',microstructure_schedule='TWO_PHASE' if phase2 else 'DEPTH_LAST')
                state['btc_macro']={'state':'BULLISH','pressure':{'level':1,'pressure_side':1,'z_15m':1.2,'asof_ts':NOW}}
                inputs[sym].update(tick=.01,price=base['ask'],_alpha_candidates=[])
                flow={} if phase2 else {sym:helpers.NativeUpdateTests.old(NOW,base['bid'],base['ask'])}
                calls=[]
                if refresh:
                    for key in tuple(flow[sym]):
                        if key.startswith('trade_'):flow[sym].pop(key)
                def fetch(url,*,timeout):
                    calls.append(url)
                    if '/deals/' in url:
                        return {'data':[dict(t=NOW+50,T=1,M=2,p=base['ask'],v=1.)]}
                    return {'data':{'timestamp':NOW+50,'asks':[[round(base['ask']+i*.01,2),10,5] for i in range(10)],
                        'bids':[[round(base['bid']-i*.01,2),10,5] for i in range(10)]}}
                if moved:
                    import atlas_requote as rq
                    class Session:
                        def can_request(self):return True
                        def fetch_jit(self,url,**options):
                            calls.append(url)
                            b=round(base['bid']+.01,2)
                            a=round(base['ask']+.01,2)
                            if '/deals/' in url:
                                return {'success':True,'data':[dict(t=NOW+50,T=1,M=2,p=a,v=1.)]}
                            if 'ticker' in url:
                                return {'success':True,'data':[dict(symbol=sym,timestamp=NOW+60,
                                    bid1=b,ask1=a,fairPrice=a,lastPrice=b,fundingRate=0.)]}
                            return {'data':{'timestamp':NOW-2400 if fallback else NOW+50,'asks':[[round(a+i*.01,2),10,5] for i in range(10)],
                                'bids':[[round(b-i*.01,2),10,5] for i in range(10)]}}
                        fetch_jit_scoped=fetch_jit
                    fetch=rq.Capture(Session())
                if refresh or phase2:
                    import mexc_parallel_v164 as parallel
                    root={}
                    result=parallel.update(sc,root,state,inputs,flow,primary_profit=True,jit_depth_fetcher=fetch,
                                           opposing_zone=True,jit_deals_refresh=refresh,two_phase=phase2,depth_fallback=fallback)
                    out=result['accounts'][engine.PROFILE]
                    book=root['books'][engine.PROFILE]
                    self.assertEqual(out['strategy_comparison']['status'],'UNPAIRED_PHASE2_FLOW_UNAVAILABLE' if phase2 else 'PAIRED')
                else:
                    book={}
                    out=pilot.run(engine.update,True,sc,book,state,inputs,allow_new=True,flow=flow,jit_depth_fetcher=fetch,opposing_zone=True)
                self.assertEqual(out['intraday_pilot'][order],1)
                if refresh:
                    self.assertFalse(engine.positions(book),out['decision_audit'])
                    self.assertEqual(calls,[])
                    self.assertEqual(out['primary_depth_final_gate']['jit_skip_counts'].get('TRADE_FLOW_INVALID'),1)
                    self.assertIsNone(pilot._SCOPE.get())
                    continue
                if moved:
                    self.assertTrue(engine.positions(book),out['primary_depth_final_gate'].get('jit_records'))
                    self.assertEqual(len(calls),3 if phase2 else 2)
                if phase2:
                    self.assertIn('/deals/',calls[0]);self.assertIn('/depth/',calls[1])
                    self.assertEqual(len(calls),3 if moved else 2)
                    self.assertTrue(out['two_phase_scan']['stage2_enabled'])
                    self.assertEqual(out['two_phase_scan']['stage2']['attempts'],1)
                self.assertTrue(engine.positions(book),out['decision_audit'])
                a=engine.positions(book)[0]
                self.assertTrue(pilot.marked(a))
                self.assertEqual(a['order_type'],order)
                if fallback:
                    from alfa_depth_fallback import MARKET,LIMIT
                    self.assertEqual(a['primary_depth_admission']['depth_policy_tag'],MARKET if order=='MARKET' else LIMIT)
                    self.assertIsNotNone(a['primary_depth_admission']['fresh_bbo_recheck'])
                if pilot.night_window(NOW):
                    self.assertTrue(out['intraday_pilot']['exclusive'])
                    self.assertEqual(out['intraday_pilot']['overnight_until_ms'],pilot.NIGHT_END)
                    self.assertFalse(out['quiet_hours_active'])
                    self.assertEqual(os.getenv('BZU_QUIET_HOURS_ENABLED'),'true')
                    if order == 'LIMIT':
                        self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
                self.assertFalse(a['tp1_enabled'])
                self.assertEqual(a['atlas_session_end_ms'],pilot.session_end(NOW))
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
                self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                self.assertLessEqual(a['sizing']['v168_leverage'],10)
                self.assertIsNone(pilot._SCOPE.get())

    def test_adaptive_two_phase_native_finalist(self):
        self.test_native_paper(phase2=True)

    def test_adaptive_two_phase_plan_b_native_requote(self):
        self.test_native_paper(phase2=True,moved=True,fallback=True)

    def test_adaptive_requote(self):
        self.test_native_paper(moved=True)

    def test_adaptive_missing_tape_does_not_inherit_legacy_refresh(self):
        self.test_native_paper(targeted=True)

    def test_deadline_fresh_only_and_legacy_preserved(self):
        a=dict(entry=100.,stop=99.,tp=102.,risk=1.,side=1,phase='OPEN',opened_ts=NOW,
               v171_runner=True,processed_until_ts=NOW)
        end=pilot.deadline(NOW)
        self.assertEqual(end-NOW,240*60000)
        quote=dict(bid=100.1,ask=100.2,quote_valid=True,quote_ts=end,candles_1m=[])
        self.assertIsNone(life.advance(dict(a),quote,end,round_price=sc.round_price))
        for mode in (dict(v171_entry={'kind':pilot.MODEL}),dict(atlas_session_end_ms=end)):
            self.assertIsNone(life.advance(dict(a,**mode),quote,end+60001,round_price=sc.round_price))
            out=life.advance(dict(a,**mode),quote,end,round_price=sc.round_price)
            self.assertEqual((out['reason'],out['exit']),('INTRADAY_EXIT',100.1))
            self.assertEqual(life.advance(dict(a,**mode),dict(quote,bid=98.),end,round_price=sc.round_price)['reason'],'STOP')

    def test_no_lookahead_or_foreign_context(self):
        b,s=fixture()
        spec=sc.instrument_spec('SUI_USDT')
        x=pilot.detect(b,s,NOW,{},spec)[0]
        self.assertFalse(pilot.verified(x,NOW))
        self.assertEqual(pilot.nominate(b,s,NOW,{},spec),[])
        self.assertIsNone(dna.market_variant_reason(x,s,NOW)[0])
        s[0].append(sc.Bar(NOW,100.,1000.,10.,20.,10.))
        self.assertEqual([x],pilot.detect(b,s,NOW,{},spec))
        self.assertEqual([],pilot.detect(b,s,NOW,{x['signal_id']:NOW},spec))
        self.assertEqual([],pilot.detect(dict(b,quote_ts=NOW-1),s,NOW,{},spec))
        del s[0][-4]
        self.assertEqual([],pilot.detect(b,s,NOW,{},spec))

    def test_cooldown_and_direction(self):
        c=dict(symbol='SUI_USDT',side=1)
        row=dict(c,placed_ts=NOW)
        for stream in ('_history','_unfilled'):
            book={'_v167_slots':['x'],'x'+stream:[row]}
            self.assertTrue(pilot.cooling(book,c,NOW+21599999))
            self.assertFalse(pilot.cooling(book,c,NOW+21600000))
            self.assertFalse(pilot.cooling(book,dict(c,side=-1),NOW+1))

    def test_one_tick_and_stop_first(self):
        a=dict(entry=100.,stop=99.,tp=102.,risk=1.,side=1,phase='PENDING_LIMIT',placed_ts=NOW,
               expires_ts=NOW+900000,alpha_limit_strict=True,tick=.01,v171_runner=True,
               v171_entry={'kind':pilot.MODEL},processed_until_ts=NOW)
        def step(i,lo,hi):
            return life.advance(a,dict(quote_valid=False,candles_1m=[
                dict(t=NOW//1000+60*i,o=100.1,h=hi,l=lo,c=100.1)]),
                NOW+60000*(i+1),round_price=sc.round_price)
        self.assertIsNone(step(0,100,100.2))
        self.assertEqual(a['phase'],'PENDING_LIMIT')
        self.assertIsNone(step(1,99.99,100.2))
        self.assertEqual(a['phase'],'OPEN')
        self.assertEqual(step(2,98.,103.)['reason'],'STOP')

    def test_disabled_scope_cannot_request_deals_refresh(self):
        def observe(*args,**kwargs):
            self.assertNotIn('jit_deals_refresh',kwargs)
            return {}
        pilot.run(observe,False,sc,{},dict(updated_ts=NOW),jit_deals_refresh=True)
        self.assertIsNone(pilot._SCOPE.get())

    def test_scope_resets_after_exception(self):
        def broken(*args,**kwargs):
            raise ValueError('fixture')
        with self.assertRaises(ValueError):
            pilot.run(broken,False,sc,{},dict(updated_ts=NOW))
        self.assertIsNone(pilot._SCOPE.get())

    def test_specific_manual_close(self):
        from mexc_manual_v17165 import manual_result
        a=dict(symbol='SUI_USDT',side=-1,phase='OPEN',opened_ts=1798290180000,
               trade_id='SUI_USDT:-1:R24_FRESH_BASE_CONTINUATION:H1:1798290000000:DNA:0.5701')
        b={'v168_sui_usdt_active':a}
        now=1798293681000
        r=pilot.close_135(b,now)
        q=dict(quote_valid=True,quote_ts=now,bid=.56,ask=.5601)
        self.assertEqual(manual_result(a,q,now,r)['exit'],.5601)
        self.assertIsNone(pilot.close_135(b,now+900000))
        a['opened_ts']+=1
        self.assertIsNone(pilot.close_135(b,now))

class Comparison(unittest.TestCase):
    def test_same_feed(self):
        import atlas_comparison as compare
        def row(i,kind,net,closed,**kw):
            return dict(symbol='SUI_USDT',side=1,trade_id=f't{i}',route=kind,
                        placed_ts=10,opened_ts=11,closed_ts=closed,net_usd=net,net_r=net/4,**kw)
        win=row(1,'MARKET',2.,12)
        book={'_v167_slots':['x','y'],'x_history':[win,row(2,'LIMIT',-1.,13)],
              'y_history':[dict(win)],'x_unfilled':[dict(symbol='SUI_USDT',side=1,
                    signal_id='miss',order_type='LIMIT',placed_ts=11,ts=14)]}
        stats=compare.report(book,10,15,adaptive=False)
        self.assertEqual(stats['MARKET']['orders'],1)
        self.assertEqual(stats['MARKET']['win_pct'],100.)
        self.assertEqual(stats['MARKET']['avg_win_usdt'],2.)
        self.assertIsNone(stats['MARKET']['avg_loss_usdt'])
        self.assertEqual(stats['LIMIT']['fill_pct'],50.)
        self.assertEqual(stats['LIMIT']['net_usdt'],-1.)
        self.assertEqual(stats['LIMIT']['avg_loss_usdt'],-1.)
        self.assertEqual(stats['LIMIT']['realized_mdd_usdt'],1.)
        self.assertIsNone(compare.report(book,20,30,adaptive=False)['LIMIT']['win_pct'])
        book['y_history'][0]['net_usd']=3.
        self.assertEqual(compare.report(book,10,15,adaptive=False)['MARKET']['status'],'UNKNOWN')

    def test_cohort_provenance_and_nulls(self):
        import atlas_comparison as compare
        base=dict(symbol='SUI_USDT',side=-1,placed_ts=10,opened_ts=11,
                  closed_ts=12,net_usd=-1.75,net_r=-.3,route='LIMIT')
        old=dict(base,trade_id='old',placed_ts=5,opened_ts=6)
        new_id=f'SUI_USDT:-1:{pilot.MODEL}:7'
        adaptive=dict(base,trade_id=new_id)
        book={'_v167_slots':['x'],'x_history':[old,adaptive]}
        s=compare.report(book,10,16,adaptive=True)
        self.assertEqual(s['LIMIT']['closed'],1)
        self.assertEqual(s['LIMIT']['net_usdt'],-1.75)
        self.assertEqual(s['MARKET']['orders'],0)
        self.assertIsNone(s['MARKET']['realized_mdd_usdt'])
        self.assertEqual(compare.report(book,10,16,adaptive=False)['LIMIT']['status'],'UNKNOWN')
        del adaptive['trade_id']
        self.assertIsNone(compare.report(book,10,16,adaptive=True)['LIMIT']['orders'])

    def test_realized_timestamp_batches_and_lifecycle(self):
        import atlas_comparison as compare
        def closed(i, net, t):
            return dict(symbol='SUI_USDT',side=1,trade_id=f't{i}',route='LIMIT',
                        placed_ts=10,opened_ts=11,closed_ts=t,net_usd=net,net_r=net)
        rows=[closed(3,-4,14),closed(1,5,12),closed(2,-3,13),closed(4,2,14)]
        pending=dict(symbol='NEAR_USDT',side=-1,signal_id='p',phase='PENDING_LIMIT',
                     order_type='LIMIT',placed_ts=15,opened_ts=None)
        active=dict(symbol='LTC_USDT',side=1,signal_id='a',phase='OPEN',
                    order_type='MARKET',placed_ts=15,opened_ts=15)
        book={'_v167_slots':['x','y'],'x_history':rows,'x_active':pending,'y_active':active}
        s=compare.report(book,10,16,adaptive=False)
        self.assertEqual(s['LIMIT']['orders'],5)
        self.assertEqual(s['LIMIT']['filled'],4)
        self.assertEqual(s['LIMIT']['realized_mdd_usdt'],5.)
        self.assertEqual(s['LIMIT']['profit_factor'],1.)
        self.assertEqual(s['MARKET']['filled'],1)
        self.assertEqual(s['MARKET']['closed'],0)
        book['y_unfilled']=[dict(pending,ts=16)]
        self.assertEqual(compare.report(book,10,16,adaptive=False)['LIMIT']['status'],'UNKNOWN')

    def test_exact_active_jit_clock(self):
        import atlas_comparison as compare
        asof=60000
        row=dict(symbol='SUI_USDT',side=1,signal_id=f'SUI_USDT:1:{pilot.MODEL}:8',
                 phase='PENDING_LIMIT',order_type='LIMIT',placed_ts=asof+500,
                 opened_ts=None,primary_depth_admission=dict(status='PASS',
                    source_kind='REST_SYSTEM_JIT',nominal_ms=asof,jit_decision_ms=asof+500,
                    source_ts=asof+250,receive_ts=asof+400,checked_ms=asof+600,age_ms=350))
        book={'_v167_slots':['x'],'x_active':row}
        self.assertEqual(compare.report(book,asof,asof,adaptive=True)['LIMIT']['orders'],1)
        row['primary_depth_admission']['age_ms']+=1
        self.assertEqual(compare.report(book,asof,asof,adaptive=True)['LIMIT']['status'],'UNKNOWN')

    def test_legacy_excluded_even_if_trend_disabled(self):
        import alfa_alt_trend_pilot as rule
        c=dict(symbol='SUI_USDT',side=1,signal_id='other',v167_route='SMC_SWEEP_MSS')
        token=pilot._SCOPE.set({'issued':{}})
        try:
            for enabled in (True,False):
                kept,reasons,_=rule.filter_pool([c],{},NOW,active=enabled)
                self.assertFalse(kept)
                self.assertEqual(reasons[id(c)],'LEGACY_SHADOW_ONLY')
        finally:
            pilot._SCOPE.reset(token)
        self.assertEqual(rule.filter_pool([c],{},NOW,active=False)[0],[c])

    def test_comparison_isolated(self):
        import atlas_comparison as compare
        from copy import deepcopy
        import test_alfa_runtime as stock
        import alfa_runtime as runtime
        import os
        root={}
        with patch.dict(os.environ):
            runtime._paper_environment()
            for i in range(2):
                now=NOW+i*120000
                state=sc.run_scan(fetcher=stock.fixture,now_ms=now,memory={},apply_locks=False,primary_profit=True)
                inputs=state.pop('_v164_inputs')
                flow=state.pop('_v164_flow')
                old=deepcopy((state,inputs,flow))
                book={'balance':93}
                summary={'asof_ts':now}
                compare.compare(root,sc,state,inputs,flow,book,summary)
                self.assertEqual(summary['strategy_comparison']['status'],'PAIRED')
                self.assertEqual(summary['strategy_comparison']['paired_cycles'],i+1)
                self.assertEqual((state,inputs,flow),old)
                self.assertEqual(book,{'balance':93})

# Exercise the moved BBO path in the existing protected offline suite.
from test_atlas_requote import Requote


class OvernightPaper(unittest.TestCase):
    def test_one_night_only(self):
        start,end = pilot.NIGHT_START,pilot.NIGHT_END
        self.assertEqual(start,pilot.COEXIST_END_MS)
        self.assertFalse(pilot.coexistence_window(start))
        self.assertEqual(end-start,435*60000)
        self.assertEqual([pilot.night_window(t) for t in
                          (start-1,start,end-1,end,start+86400000)],
                         [False,True,True,False,False])
        self.assertEqual(pilot.deadline(start-1),start)
        self.assertEqual(pilot.deadline(start),start+240*60000)
        self.assertEqual(pilot.deadline(start+86400000),start+86400000)

    def test_market_and_limit_across_midnight(self):
        import os
        import sys
        for minute in (0,10,15,195,430):
            ts = pilot.NIGHT_START + minute*60000
            with self.subTest(minute=minute), patch.object(sys.modules[__name__],'NOW',ts), \
                    patch.dict(os.environ,GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_ACTIONS='true',GITHUB_REPOSITORY_ID='1503999681'):
                Pilot().test_native_paper()

    def test_stale_clock_and_exception_cleanup(self):
        import os
        import alfa_runtime as runtime
        import mexc_profit_v168 as engine
        now = pilot.NIGHT_START + 3600000
        state = dict(updated_ts=now,health={'source':'GITHUB_ACTIONS'})
        with patch.dict(os.environ):
            runtime._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1',
                GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_ACTIONS='true',GITHUB_REPOSITORY_ID='1503999681')
            for delay,expected in ((60000,False),(-1,False),(100,True)):
                def probe(*args,**kw):
                    self.assertIs(kw['allow_new'],expected)
                    self.assertIs(engine.is_quiet_hours(now),not expected)
                    raise RuntimeError('probe')
                with patch('time.time_ns',return_value=(now+delay)*1000000), self.assertRaisesRegex(RuntimeError,'probe'):
                    pilot.run(probe,True,sc,{},state,allow_new=True)
                self.assertTrue(engine.is_quiet_hours(now))
                self.assertIsNone(pilot._SCOPE.get())


class SweepWindowResearch(unittest.TestCase):
    @staticmethod
    def delayed(side, lag, distance=.1):
        base, series = fixture(side, distance)
        m = series[0]
        original = m[-3:]
        for i,b in enumerate(original):
            at = -3-lag+i
            m[at] = sc.Bar(m[at].ts,b.open,b.high,b.low,b.close,b.volume)
        for at in range(-lag,0):
            t = m[at].ts
            vals = (100.19,100.24,100.17,100.20)
            if side == -1:
                o,h,l,c = vals
                vals = (200-o,200-l,200-h,200-c)
            m[at] = sc.Bar(t,*vals,100.)
        return base,series

    def test_off_parity_and_research_closed_lags_both_sides(self):
        spec = sc.instrument_spec('SUI_USDT')
        for side in (1,-1):
            for distance,order in ((.1,'MARKET'),(.25,'LIMIT')):
                b,s = fixture(side,distance)
                a = pilot.detect(b,s,NOW,{},spec)
                self.assertEqual(a,pilot.detect(b,s,NOW,{},spec,sweep_window_research=True))
                self.assertEqual(a,pilot.detect(b,s,NOW,{},spec,sweep_window_research=False))
                for lag in (1,2):
                    with self.subTest(side=side,order=order,lag=lag):
                        b,s = self.delayed(side,lag,distance)
                        self.assertEqual(pilot.detect(b,s,NOW,{},spec),[])
                        for bad in (1,'true',None):
                            self.assertEqual(pilot.detect(b,s,NOW,{},spec,sweep_window_research=bad),[])
                        x, = pilot.detect(b,s,NOW,{},spec,sweep_window_research=True)
                        self.assertEqual(x['research_sweep_confirmation_lag'],lag)
                        self.assertEqual(x['research_sweep_confirmed_ts'],NOW-lag*60000)
                        self.assertEqual(x['signal_known_ts'],NOW)
                        self.assertEqual((x['side'],x['order_type']),(side,order))
                        self.assertEqual(x['limit_ttl_min'],15)
                        self.assertTrue(x['alpha_limit_strict'])
                        self.assertFalse(x['tp1_enabled'])
                        self.assertGreaterEqual(x['rr'],2.)
                        self.assertEqual(x['partial_pct'],0.)
                        self.assertFalse(pilot.verified(x,NOW))
                        self.assertEqual(pilot.detect(b,s,NOW,{x['signal_event_key']:NOW},spec,sweep_window_research=True),[])

    def test_research_prefix_clock_scope_and_post_break_invalidation(self):
        spec=sc.instrument_spec('SUI_USDT')
        for side in (1,-1):
            b,s=self.delayed(side,2)
            x=pilot.detect(b,s,NOW,{},spec,sweep_window_research=True)
            self.assertTrue(x)
            # Incomplete future bar is deliberately adversarial.
            s[0].append(sc.Bar(NOW,100.,150.,20.,120.,100.))
            self.assertEqual(x,pilot.detect(b,s,NOW,{},spec,sweep_window_research=True))
            s[0].pop()
            self.assertEqual([],pilot.detect(dict(b,quote_ts=NOW-1),s,NOW,{},spec,sweep_window_research=True))
            token=pilot._SCOPE.set({'book':{},'issued':{}})
            try:
                self.assertEqual([],pilot.detect(b,s,NOW,{},spec,sweep_window_research=True))
            finally:
                pilot._SCOPE.reset(token)
            last=s[0][-1]
            if side==1:
                s[0][-1]=sc.Bar(last.ts,100.2,100.24,99.79,100.2,100.)
            else:
                s[0][-1]=sc.Bar(last.ts,99.8,100.21,99.76,99.8,100.)
            self.assertEqual([],pilot.detect(b,s,NOW,{},spec,sweep_window_research=True))
            b,s=self.delayed(side,2)
            del s[0][-2]
            self.assertEqual([],pilot.detect(b,s,NOW,{},spec,sweep_window_research=True))
