"""Generated offline Flag fixtures. No historical P&L or exchange requests."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import os
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
import atlas_flag_relvol as flag
import atlas_intraday as pilot
import atlas_roster
import mexc_multi_scanner as sc
import mexc_profit_v168 as profit
from test_alfa_runtime import fixture, INTERVAL
from test_atlas_persistent_coexistence import ENV

NOW=1798459200000  # exact H1 close, 28 Dec 2026
H=flag.HOUR


def pair(side=1,now=NOW):
    # Pole i-12=100 to i-5=108, then compact five-bar flag.
    # i=29, pole indices 17 and 24; enforce explicit values.
    prices=[100.]*30
    for i,x in enumerate((100,101,102,103,104,106,107,108),17):
        prices[i]=x
    prices[24:29]=[108.]*5;prices[29]=110.
    out=[]
    for i,c in enumerate(prices):
        o=(108.5 if i==29 else c)
        o,c=(o,c) if side==1 else (200-o,200-c)
        out.append(sc.Bar((i-len(prices))*H+now,o,max(o,c)+.25,min(o,c)-.25,c,300. if i==29 else 100.))
    return out


def btc(side=1,now=NOW,n=60):
    return [sc.Bar((i-n)*H+now,1000+side*i,1001+side*i,999+side*i,1000+side*i,1.)
            for i in range(n)]


class FlagTests(TestCase):
    def setUp(self):
        self.book={}
        self.env=patch.dict(os.environ,{flag.SWITCH:'true'})
        self.env.start();self.addCleanup(self.env.stop)
        self.scope={'nominal_ms':NOW,'book':self.book,'coexistence':True,
                    'persistent_coexistence':True,'coexistence_admission':True,
                    'two_phase':True,'issued':{},'counts':{},'radar':('LINK_USDT',)}
        token=pilot._SCOPE.set(self.scope)
        self.addCleanup(pilot._SCOPE.reset,token)

    def candidate(self,side=1):
        p=110. if side==1 else 90.
        base={'symbol':'LINK_USDT','bid':p-.01,'ask':p+.01,'tick':.01,
              'quote_ts':NOW,'quote_valid':True,'analysis_fresh':True,'trend_tick_valid':True,
              'contract_spec':{'contractSize':1},'price':p}
        a,why=flag.nominate(base,pair(side),flag.btc_feature(btc(side),NOW),NOW,{},
                            {'min_stop_pct':.005,'max_stop_pct':.05},self.book)
        self.assertEqual(why,'NOMINATED');return a[0]

    def test_frozen_both_directions_and_no_lookahead(self):
        for side in (1,-1):
            rows=pair(side);feature=flag.btc_feature(btc(side),NOW)
            a,why=flag.detect(rows,feature,NOW)
            self.assertEqual(why,'SIGNAL');self.assertEqual(a['side'],side)
            future=replace(rows[-1],ts=NOW,open=1e12,high=1e12,low=1e-8,close=1e-8)
            self.assertEqual(flag.detect(rows+[future],feature,NOW),(a,why))
            self.assertEqual(flag.btc_feature(btc(side)+[replace(btc(side)[-1],ts=NOW,close=1e12)],NOW),feature)
            self.assertIsNone(flag.detect(rows[:15]+rows[16:],feature,NOW)[0])
            self.assertIsNone(flag.detect(rows,flag.btc_feature(btc(side,n=49),NOW),NOW)[0])
            self.assertIsNone(flag.detect(rows,flag.btc_feature(btc(-side),NOW),NOW)[0])
            self.assertIsNone(flag.detect(rows,dict(feature,known=NOW-H),NOW)[0])
            self.assertIsNone(flag.detect(rows[:-1]+[replace(rows[-1],volume=100.)],feature,NOW)[0])
            self.assertIsNone(flag.detect(rows[:-1]+[replace(rows[-1],volume=float('nan'))],feature,NOW)[0])
            packed=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in rows]
            self.assertEqual(flag.detect(flag.packed_bars(packed,sc.Bar),feature,NOW),(a,why))
            packed[0].pop('v');self.assertFalse(flag.packed_bars(packed,sc.Bar))

    def test_geometry_identity_native_target_priority_and_ext_block(self):
        one=self.candidate(1);two=self.candidate(-1)
        legacy={'setup':'SMC_ORDER_BLOCK'}
        for c in (one,two):
            self.assertTrue(flag.verified(c,NOW))
            self.assertEqual(profit.route(c),flag.MODEL)
            e,stop,tp=map(lambda x:Decimal(str(x)),(c['entry'],c['stop'],c['tp']))
            self.assertEqual(abs(tp-e),2*abs(e-stop))
            target,=profit.potential_targets(c,(),NOW)
            self.assertTrue(pilot.legacy_allowed(target))
            self.assertEqual(target['primary_target_origin'],'NATIVE_DETECTOR')
            self.assertEqual(target['target_kind'],flag.TARGET)
            self.assertEqual(profit._primary_target_origin_reason(target,required=True),None)
            self.assertEqual(profit._primary_final_floor_reason(target,9.999),'ALFA_PRIMARY_NET_TP_LT_10')
            self.assertEqual(profit._primary_target_origin_reason(dict(target,primary_target_origin='ALTERNATIVE_EXT'),required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
            self.assertFalse(pilot.legacy_allowed(dict(target,primary_target_origin='ALTERNATIVE_EXT')))
            for key,val in (('entry',100.),('tp',100.),('order_type','LIMIT'),('signal_known_ts',NOW-1),('signal_id','forged'),('side',0),('side',True)):
                forged={**c,key:val}
                self.assertFalse(flag.verified(forged,NOW))
                self.assertEqual(profit.potential_targets(forged,(),NOW),[])
            self.assertFalse(flag.verified(dict(c,v171_entry={**c['v171_entry'],'flag_side':'forged'}),NOW))
        self.assertEqual(flag.prioritize([legacy,two,one],NOW),[two,one,legacy])
        with patch.dict(os.environ,{flag.SWITCH:'false'}):
            self.assertFalse(flag.verified(one,NOW));self.assertEqual(flag.prioritize([legacy,one],NOW),[legacy,one])
            self.assertIsNone(profit.route(one))
            self.assertEqual(profit._primary_target_origin_reason(one,required=True),'FLAG_SOURCE_UNVERIFIED')

    def test_real_prepare_and_dna_preserve_exact_flag_without_bypassing_nonpref(self):
        import mexc_asset_dna_v171 as dna
        for side in (1,-1):
            c=self.candidate(side)
            q=profit.prepare(sc,c,c,[],[],{},NOW,[],[],[],pair(side),
                             {'min_stop_pct':.005,'max_stop_pct':.05})
            self.assertIsNotNone(q)
            self.assertTrue(flag.verified(q,NOW))
            t,=profit.potential_targets(q,(),NOW)
            self.assertEqual(flag.identity(c),flag.identity(t))
            t=dna.tag(t)
            self.assertEqual(t['model_schema'],flag.PERSISTED_SCHEMA)
            self.assertIn(flag.PERSISTED_SCHEMA,profit.SCHEMAS)
            self.assertTrue(flag.verified(t,NOW))
            verdict=dna.admission(t,{'v168_net_tp_usd':12.,'portfolio_reserved_risk_usd':7.5},
                                  [],NOW,{'state':'TREND','side':side},
                                  {'side':side,'er':.7,'move_atr':1.4})
            self.assertFalse(verdict['eligible'])
            self.assertEqual(verdict['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')
            with patch.dict(os.environ,{flag.SWITCH:'false'}):
                self.assertIn(flag.PERSISTED_SCHEMA,profit.SCHEMAS)
                self.assertFalse(flag.verified(t,NOW))

    def test_fail_closed_no_native_scope_and_expired(self):
        c=self.candidate()
        with patch.dict(os.environ,{flag.SWITCH:'TRUE'}):
            self.assertFalse(flag.enabled());self.assertFalse(flag.verified(c,NOW))
        self.assertFalse(flag.verified(c,NOW+1))
        self.scope['coexistence_admission']=False
        self.assertFalse(flag.verified(c,NOW))
        self.scope['coexistence_admission']=True
        self.scope['two_phase']=False
        self.assertFalse(flag.verified(c,NOW))

    def test_retained_side_telemetry_separate_after_off(self):
        one=self.candidate();two=self.candidate(-1)
        with patch.dict(os.environ,{flag.SWITCH:'false'}):
            r=flag.report([],[],[one],[dict(two,net_usd=-7.)])
        self.assertFalse(r['enabled'])
        self.assertEqual(r['by_side']['LONG']['active'],1)
        self.assertEqual(r['by_side']['SHORT']['retained_net_usd'],-7.)


class FlagCollectorTests(TestCase):
    def test_real_run_scan_off_parity_and_same_get_roster(self):
        # Honor URL start/end; overlapping samples must be exactly identical.
        def fetch(url):
            calls.append(url)
            u=urlsplit(url);q=parse_qs(u.query)
            if '/kline/' not in u.path:
                return fixture(url)
            step=INTERVAL[q['interval'][0]]
            start=int(q['start'][0]);end=int(q['end'][0])
            times=list(range((start+step-1)//step*step,end//step*step,step))
            close=[100.+(t%20000000)/10000000 for t in times]
            return {'success':True,'data':dict(time=times,open=close,close=close,high=[x+.02 for x in close],
                                              low=[x-.02 for x in close],vol=[1000.]*len(times))}
        outs=[];rosters=[];btc_starts=[]
        for value in ('false','invalid','true'):
            calls=[]
            env={**ENV,'BZU_V164_PAPER':'true','ALFA_PRIMARY_DEPTH_LAST':'true',flag.SWITCH:value}
            with patch.dict(os.environ,env,clear=True),atlas_roster.cycle({'universe':{'active_symbols':list(atlas_roster.NAMES)}},False),patch('time.time',return_value=NOW/1000):
                state=sc.run_scan(fetcher=fetch,now_ms=NOW,primary_profit=True,two_phase=True)
            roster=[]
            for url in calls:
                u=urlsplit(url);q=parse_qs(u.query)
                if u.path.endswith('/BTC_USDT') and q.get('interval')==['Min60']:
                    btc_starts.append(int(q.pop('start')[0]))
                roster.append((u.path,tuple(sorted((k,tuple(v)) for k,v in q.items()))))
            rosters.append(Counter(roster));outs.append(state)
        self.assertEqual(rosters[0],rosters[1]);self.assertEqual(rosters[0],rosters[2])
        self.assertEqual(btc_starts,[NOW//1000-50*3600,NOW//1000-50*3600,NOW//1000-510*3600])
        self.assertEqual(outs[0]['btc_macro'],outs[1]['btc_macro'])
        self.assertEqual(outs[0]['btc_macro'],outs[2]['btc_macro'])
        self.assertNotIn('_flag_btc_feature',outs[0]);self.assertNotIn('_flag_btc_feature',outs[1])
        self.assertEqual(outs[2]['_flag_btc_feature']['status'],'OBSERVED')
        self.assertEqual(outs[2]['_flag_btc_feature']['hours'],510)
        self.assertFalse(any('/depth/' in path or '/deals/' in path for path,_ in rosters[2]))

    def test_boundary_refresh_preserves_old_macro_tail_success_no_advance_failure(self):
        cut=NOW+H-1000;sync=NOW+H+1000;key=flag.BTC_KEY
        full=btc(1,NOW,n=510);legacy=flag.legacy_btc_prefix(full,cut)
        for mode in ('ADVANCE','NO_ADVANCE','FAILED'):
            a={key:list(legacy)};b={key:list(full)};legacy_copy=list(legacy)
            ts=NOW if mode=='ADVANCE' else NOW-H
            x=sc.Bar(ts,100.,101.,99.,100.,100.)
            def fetch(*args,**kwargs):
                if mode=='FAILED':raise ValueError('unavailable')
                return [x]
            with patch.object(sc,'fetch_klines',side_effect=fetch):
                ra=sc.refresh_boundary_rows(a,{key:40},cut,sync,None,set(),lambda *a,**k:None)
                rb=sc.refresh_boundary_rows(b,{key:500},cut,sync,None,set(),lambda *a,**k:None,flag_legacy_btc=legacy_copy)
            self.assertEqual(ra,rb);self.assertEqual(a[key],legacy_copy)
            if mode!='FAILED':self.assertEqual(len(legacy_copy),40)


class NativeFlagCycle(TestCase):
    def run_native(self,side,moderate):
        # Use exact native collector + nomination + sizing + DNA + all final gates,
        # and an explicit fixture-only fresh quote/tape/depth. No wire requests.
        import alfa_runtime as runtime
        import alfa_primary_liquidation as liq
        now=NOW+1000
        env=dict(ENV,ALFA_ATLAS_PERSISTENT_COEXISTENCE_ENABLED='true',
                 ALFA_ATLAS_24H_ENTRY_ENABLED='true',ALFA_FLAG_RELVOL_ENABLED='true',
                 ALFA_ATLAS_PASSIVE_LEGACY_TREND_ENABLED='true',
                 ALFA_ATLAS_PASSIVE_PROBATION_ENABLED='true')
        calls=[];mark=110. if side==1 else 90.;bid,ask=mark-.01,mark+.01
        def wire(url,timeout=2.,**kwargs):
            calls.append(url)
            if 'authorize' in kwargs:self.assertTrue(kwargs['authorize']())
            if '/deals/' in url:
                return {'success':True,'data':[dict(t=now+50,T=1 if side==1 else 2,M=2,p=mark,v=1.)]}
            return {'success':True,'data':dict(timestamp=now+50,
                asks=[[round(ask+i*.01,2),10,5] for i in range(10)],
                bids=[[round(bid-i*.01,2),10,5] for i in range(10)])}
        class Wire:
            def can_request(self):return True
            fetch_jit_scoped=staticmethod(wire)
            fetch_jit=staticmethod(wire)
        with patch.dict(os.environ),patch('time.time_ns',return_value=(now+300)*1000000),patch('time.time',return_value=(now+300)/1000):
            runtime._paper_environment();os.environ.update(env)
            state=sc.run_scan(fetcher=fixture,now_ms=now,primary_profit=True,apply_locks=False,two_phase=True)
            inputs=state.pop('_v164_inputs');state.pop('_v164_flow',None)
            row=next(x for x in state['instruments'] if x['symbol']=='LINK_USDT')
            spec=dict(contractSize=.01,volUnit=1,minVol=1,maxVol=10000,maxLeverage=10)
            detail={**spec,'symbol':'LINK_USDT','minLeverage':1,'countryConfigContractMaxLeverage':0,
                    'limitMaxVol':spec['maxVol'],'riskLimitType':'BY_VOLUME','riskLimitMode':'CUSTOM',
                    'riskLongShortSwitch':0,'liquidationFeeRate':.0004,
                    'riskLimitCustom':[dict(level=1,maxVol=spec['maxVol'],mmr=.01,imr=.10,maxLeverage=10)]}
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=bid,ask=ask,price=mark,
                       contract_spec=spec,liquidation_metadata=liq.capture_detail(detail,now,liq.DETAIL_SOURCE),
                       liquidation_mark=liq.capture_mark(dict(symbol='LINK_USDT',timestamp=now,bid1=bid,ask1=ask,fairPrice=mark),now))
            if moderate:
                row.update(relative_alpha={'available':True,'label':'LEADER' if side==1 else 'LAGGARD'},
                           v178_relative=dict(asof=now//900000*900000,z30=side*.2,z60=side*.3,z240=side*.4,turn=side*.1))
                state['btc_macro'].update(state='BULLISH' if side==1 else 'BEARISH',
                    pressure=dict(level=1,pressure_side=side,z_15m=side*.4))
            else:
                state['btc_macro']['pressure']={'level':0}
            row['_potential_series']['Min60']=[dict(t=x.ts//1000,o=x.open,h=x.high,l=x.low,c=x.close,v=x.volume) for x in pair(side)]
            state['instruments']=[row];state['health']['source']='GITHUB_ACTIONS'
            state['_flag_btc_feature']=flag.btc_feature(btc(side),now)
            book={profit.CAPITAL_KEY:{'starting_balance_usdt':500.,'pre_upgrade_realised_usdt':0.}}
            out=pilot.run(profit.update,True,sc,book,state,inputs,flow={},allow_new=True,
                          jit_depth_fetcher=Wire(),two_phase=True,depth_fallback=True)
        return book,out,calls

    def test_full_native_funded_flag_still_rejects_missing_market_proof(self):
        book,out,calls=self.run_native(1,False)
        self.assertEqual(out['h1_flag_relvol']['by_side']['LONG']['nominated'],1)
        options=[x for x in out['v168']['LINK_USDT']['target_options'] if x['route']==flag.MODEL]
        self.assertEqual(len(options),1);self.assertTrue(options[0]['money_ok'])
        self.assertEqual(options[0]['reason'],'V171_NONPREF_MARKET_NEEDS_PROOF')
        self.assertEqual(calls,[]);self.assertFalse(profit.positions(book))

    def test_full_native_positive_control_real_final_gates_for_both_sides(self):
        for side in (1,-1):
            with self.subTest(side=side):
                book,out,calls=self.run_native(side,True)
                tag='LONG' if side==1 else 'SHORT'
                self.assertEqual(out['h1_flag_relvol']['by_side'][tag]['selected'],1,
                                 out['v168']['LINK_USDT']['entry_routes'])
                a,=profit.positions(book)
                self.assertEqual(a['v167_route'],flag.MODEL)
                self.assertEqual(a['v171_entry']['flag_side'],tag)
                self.assertEqual(a['atlas_admission_model'],'LEGACY_PAPER')
                self.assertTrue(pilot.entry24_record(a))
                self.assertTrue(profit._valid_primary_leverage_record(a,a['sizing']))
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
                self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10.)
                self.assertEqual(a['primary_depth_admission']['depth_policy_tag'],'DEPTH_STANDARD_2000')
                self.assertLessEqual(a['primary_depth_admission']['age_ms'],2000)
                self.assertEqual(len(calls),2);self.assertIn('/deals/',calls[0]);self.assertIn('/depth/',calls[1])
                self.assertFalse(a['time_stop_enabled']);self.assertFalse(a['tp1_enabled'])
                with patch.dict(os.environ,{flag.SWITCH:'false'}):
                    self.assertTrue(pilot.entry24_record(a))
                    self.assertTrue(profit._valid_primary_leverage_record(a,a['sizing']))

    def test_existing_flag_position_closes_through_native_lifecycle_after_off(self):
        import alfa_runtime as runtime
        book,out,calls=self.run_native(1,True)
        a,=profit.positions(book)
        placed=a['placed_ts'];entry=a['entry'];stop=a['initial_stop']
        partial=placed//60000*60000;t0=partial+60000;now=t0+60000
        bars=[dict(t=partial//1000,o=entry,h=entry+.001,l=entry-.001,c=entry,v=100.),
              dict(t=t0//1000,o=entry,h=entry,l=stop-.01,c=stop-.01,v=100.)]
        item=dict(symbol=a['symbol'],cluster='CRYPTO',analysis_fresh=False,quote_valid=True,quote_ts=now,
                  bid=stop-.02,ask=stop-.01,price=stop-.01,candles_1m=bars,funding_events=[],
                  funding_data_status='FUNDING_SETTLED_RATE_MARK_PROXY',funding_history_incomplete=False)
        with patch.dict(os.environ):
            runtime._paper_environment();os.environ[flag.SWITCH]='false'
            sc._advance_single_slot(profit.slot(a['symbol']),sc._slot_group('CRYPTO'),{'instruments':[item]},
                                    book,now_ms=now,advance_only=True)
        self.assertFalse(profit.positions(book))
        h,=book[profit.slot(a['symbol'])+'_history']
        self.assertEqual(h['reason'],'STOP')
        self.assertEqual(h['initial_stop'],stop)
        self.assertEqual(h['placed_ts'],placed)
        self.assertEqual(h['v171_entry']['flag_side'],'LONG')
        self.assertEqual(h['model_schema'],flag.PERSISTED_SCHEMA)
        self.assertEqual(h['cost_status'],'FUNDING_SETTLED_RATE_MARK_PROXY')
        self.assertLess(h['net_usd'],0.)
        self.assertTrue(pilot.entry24_record(h))
