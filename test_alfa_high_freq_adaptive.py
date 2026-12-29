"""Real Adaptive detector-to-native-admission parity under HF coexistence."""
import unittest
from copy import deepcopy
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean
from test_atlas_persistent_coexistence import ts,native
from atlas_cooldown import cooling
from unittest.mock import patch
import atlas_intraday as pilot
import mexc_multi_scanner as sc
import mexc_lifecycle as life
import mexc_asset_dna_v171 as dna
import mexc_smc_v1686 as smc

NOW=ts(28,12)

def fixture(side=1, distance=.1):
    def bar(ts, o,h,l,c):
        return sc.Bar(ts, o,h,l,c,100) if side==1 else sc.Bar(ts,200-o,200-l,200-h,200-c,100)
    f=[bar(NOW-(72-i)*300000,100.3,100.4,100,100.1) for i in range(72)]
    f[-20]=bar(f[-20].ts,100.2,102.6,100,100.1)
    m=[bar(NOW-(30-i)*60000,100.1,100.15,100.02,100.05) for i in range(30)]
    m[-3]=bar(m[-3].ts,100.05,100.08,98.88,99.95)
    m[-2]=bar(m[-2].ts,99.95,100.04,99.89,100.01)
    m[-1]=bar(m[-1].ts,100.01,100.26,100,100.20)
    f[-1]=bar(f[-1].ts,100.1,100.26,98.88,100.2)
    quote=100+side*distance
    b=dict(symbol='SUI_USDT',tick=.01,bid=round(quote-(.01 if side==1 else 0),2),
           ask=round(quote+(.01 if side==-1 else 0),2),quote_ts=NOW,contract_spec={'maxLeverage':10},
           quote_valid=True,analysis_fresh=True,trend_tick_valid=True)
    return b,(m,f,[],[],[])

class HighFreqAdaptive(unittest.TestCase):
    def snapshot(self,mode,moved=False,ict_tagged=False):
        targeted=False;phase2=True;fallback=moved;rows=[]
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
                    ALFA_ATLAS_NATIVE_ALLOWED='true',ALFA_ATLAS_PERSISTENT_COEXISTENCE_ENABLED='true',ALFA_ATLAS_24H_ENTRY_ENABLED='true',GITHUB_REPOSITORY_ID='1503999681',GITHUB_ACTIONS='true',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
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
                    m15[i]=sc.Bar(m15[i].ts,103.,103.3,102.9,103.1,100.)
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
                self.assertFalse(out['intraday_pilot']['exclusive'])
                self.assertEqual(out['intraday_pilot']['entry_policy'],'24H')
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
                self.assertTrue(pilot.entry24_record(a))
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
                self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                self.assertLessEqual(a['sizing']['v168_leverage'],10)
                self.assertNotIn(hf.KEY,a)
                self.assertEqual(a.get('entry_profile'),'ADAPTIVE_BASELINE' if mode else None)
                if ict_tagged:
                    self.assertEqual(a.get('route_name'),'SMC_SWEEP_MSS')
                    self.assertIn('traps',a['ict_tags'])
                    self.assertNotIn(hf.KEY,a)
                if order=='LIMIT':self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
                keys=('symbol','side','order_type','entry','initial_stop','stop','tp','risk','sizing','signal_id','signal_event_key','v171_entry','placed_ts','expires_ts','phase','atlas_admission_model','alpha_exit_policy','primary_target_origin','primary_target_frozen')
                rows.append((deepcopy({k:a.get(k) for k in keys}),list(calls),deepcopy(book.get('consumed_signals'))))
                self.assertIsNone(pilot._SCOPE.get())
        return rows

    def test_actual_clean_adaptive_standard_and_planb_equal_on_off(self):
        import os
        for moved in (False,True):
            arms=[]
            for mode in (False,True):
                with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true' if mode else 'false','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(True),hf.cycle(True):
                    arms.append(self.snapshot(mode,moved))
            self.assertEqual(arms[0],arms[1])

    def test_ict_advisory_adaptive_route_attribution(self):
        import os
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_ICT_TRAPS_ENABLED':'true'}),clean.cycle(True),hf.cycle(True):
            self.assertEqual(len(self.snapshot(True,ict_tagged=True)),2)

    def test_raw_adaptive_marker_cannot_bypass_registered_clean_lane(self):
        import os
        base,series=fixture()
        spec=sc.instrument_spec(base['symbol'])
        def check(*args,**kwargs):
            rows=pilot.nominate(base,series,NOW,{},spec)
            c=next(r for r in rows if r.get('_clean_v2_adaptive_primary') is True)
            c=dict(c,v167_route='SMC_SWEEP_MSS')
            self.assertTrue(hf.adaptive_allowed(c))
            self.assertTrue(pilot.verified(c,NOW))
            for bad in (dict(c,signal_id='fake'),dict(c,tp=c['tp']+.01),dict(c,_clean_v2_adaptive_primary=False),dict(c,_clean_v2_adaptive_baseline=True)):
                self.assertFalse(hf.adaptive_allowed(bad))
                self.assertIsNotNone(clean.reason(bad))
            old={'_v167_slots':['slot'],'slot_history':[dict(symbol=c['symbol'],side=c['side'],placed_ts=NOW-7200000)]}
            self.assertTrue(cooling(old,c,NOW))
            return {}
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(True),hf.cycle(True):
            native(NOW,{},check,extra={'ALFA_ATLAS_24H_ENTRY_ENABLED':'true',clean.ECONOMICS_V2:'true'})

if __name__=='__main__':unittest.main()
