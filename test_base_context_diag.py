"""Passive native BASE diagnostic tests: strict provenance and no trading side effects."""
import unittest, os
from types import SimpleNamespace as NS
from unittest.mock import patch
from copy import deepcopy
import alfa_base_context_diag as diag
from mexc_direction import signal_event_key

NOW=1800000000000

def bars(step,n):
    return [NS(ts=NOW-(n-i)*step,open=100.,high=101.,low=99.,close=100.) for i in range(n)]

def candidate(**extra):
    known=NOW-1000
    c=dict(symbol='SOL_USDT',side=1,signal_event_key=signal_event_key('SOL_USDT',1,known),
           signal_id='test-native',signal_known_ts=known,entry=100.,stop=99.,tp=102.,
           order_type='MARKET',v167_route='ST_M15_CONTROL',v168_tp_band='BASE',
           primary_target_origin='NATIVE_DETECTOR',target_kind='DETECTOR',
           v178_context={'alt_trend_v1':{'status':'OWN_OBSERVED','asof':NOW,'h1_side':-1,'m15_side':0,'confirmation':'NONE'}},
           trigger_tf='M1',**extra)
    c['primary_target_frozen']=[c[k] for k in diag.ID_FIELDS]
    return c

class BaseContextDiagTests(unittest.TestCase):
    def test_genuine_native_fields_separate_from_derived_context(self):
        o=diag.BaseContextDiagObserver(NOW)
        series=[bars(60000,30),bars(300000,30),bars(900000,30),bars(3600000,15),[]]
        o.register('SOL_USDT',{'h1_side':1,'side':-1,'state':'TREND'},{'side':0,'atr':1.},series,
                   {'pressure':{'level':2,'pressure_side':1}})
        c=candidate();snapshot=deepcopy(c)
        o.record(c);o.outcome(c,'ALFA_PRIMARY_NET_TP_LT_10')
        r=o.report()['records'][0]
        self.assertEqual(c,snapshot)
        self.assertEqual((r['native_context']['H1']['side'],r['native_context']['M15']['side'],r['native_context']['M5']['side']),(1,-1,0))
        self.assertEqual(r['native_context']['M1']['status'],'UNKNOWN')
        self.assertEqual(r['trigger_tf'],'M1')
        self.assertEqual(r['derived_alt_context']['H1']['side'],-1)
        self.assertEqual(r['signal_event_key'],c['signal_event_key'])
        self.assertEqual(r['signal_known_ts'],c['signal_known_ts'])
        self.assertEqual(r['asof_ts'],NOW)
        self.assertEqual(r['identity_status'],'OBSERVED')
        self.assertEqual(r['target_origin'],'NATIVE_DETECTOR')
        self.assertEqual(r['outcome'],'ALFA_PRIMARY_NET_TP_LT_10')
        self.assertEqual(r['target_source_tf'],'UNKNOWN')
        r['native_context']['H1']['side']=99
        self.assertEqual(o.report()['records'][0]['native_context']['H1']['side'],1)

    def test_missing_context_not_neutral_and_identity_not_fabricated(self):
        o=diag.BaseContextDiagObserver(NOW)
        o.register('SOL_USDT',{'h1_side':0,'side':0,'state':'TRANSITION'},{'side':0,'atr':0.},
                   [[],[],[],[],[]],{})
        c=candidate();c['signal_event_key']=None;c['signal_known_ts']=NOW+1
        o.record(c)
        r=o.report()['records'][0]
        self.assertEqual(r['identity_status'],'UNKNOWN')
        self.assertIsNone(r['signal_event_key']);self.assertIsNone(r['signal_known_ts'])
        self.assertTrue(all(r['native_context'][tf]['status']=='UNKNOWN' and r['native_context'][tf]['side'] is None for tf in ('M1','M5','M15','H1')))
        self.assertEqual(o.report()['known_recorded_unique_events'],0)
        self.assertEqual(o.report()['missing_recorded_identity'],1)

    def test_bound_and_primary_only_rollback(self):
        import alfa_decision_audit as audit
        c=candidate()
        with patch.dict(os.environ,{'ALFA_BASE_CONTEXT_DIAG_ENABLED':'false'}):
            self.assertIsNone(audit.CycleAudit(NOW,base_context_diagnostics=True).base_context_cycle)
        with patch.dict(os.environ,{'ALFA_BASE_CONTEXT_DIAG_ENABLED':'true'}):
            self.assertIsNone(audit.CycleAudit(NOW,market_diagnostics=True).base_context_cycle)
            a=audit.CycleAudit(NOW,base_context_diagnostics=True)
            ext={**c,'v168_tp_band':'EXT_30','primary_target_origin':'ALTERNATIVE_EXT'}
            a.target(0,ext,{})
            a.target(0,c,{'research_only':True})
            for i in range(70):a.target(0,deepcopy(c),{'reason':'EXAMPLE'})
            out=a.finish({},[],[],[],[],[])['base_context_diag']
            self.assertEqual((out['eligible_base_observations'],out['recorded'],out['omitted']),(70,64,6))
            self.assertTrue(out['truncated']);self.assertEqual(out['known_recorded_unique_events'],1)
            self.assertEqual(out['records'][0]['outcome'],'EXAMPLE')

    def test_native_nonempty_cycle_off_on_parity(self):
        import test_alfa_runtime as fx
        import mexc_multi_scanner as sc
        import mexc_profit_v168 as p
        from test_market_diagnostics import _series
        now=fx.DepthLastScheduleTests.NOW
        calls=[]
        def fetch(url):calls.append(url);return fx.fixture(url)
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now-1)*1000000):
            fx.a._paper_environment()
            os.environ.pop('GITHUB_RUN_ID',None)
            os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            calls0=list(calls)
            row=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
            series=_series(now,100.)
            first=series[2][0].ts
            series[2][:0]=[NS(ts=first-(40-i)*900000,open=100.,high=100.5,low=99.5,close=100.) for i in range(40)]
            series[3][14].high=103.5  # closed H1 target, native BASE for a 1.4–1.9 risk
            series[2][54].high=102.4  # separately confirmed natural level
            for key,tf,bs in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),('Min1','Min5','Min15','Min60'),series):
                values=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bs]
                row[key]=values;row.setdefault('_potential_series',{})[tf]=values
            helper=fx.TwoRiskSlotsTests();helper.p=p;helper.NOW=now
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                       signal_id='FIXTURE_BASE',signal_event_key=signal_event_key('LINK_USDT',1,now-1000),
                       signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                       entry=100.,stop=99.,tp=102.4,risk=1.,tick=.01,net_rr=2.2,
                       target_kind='DETECTOR',spread_cost_rate=.0004,rank_score=90.,score=90.,bid=99.99,ask=100.,price=100.)
            data=state['_v164_inputs']['LINK_USDT'];data['_alpha_candidates']=list(data.get('_alpha_candidates',[]))+[raw]
            results=[]
            for flag in ('false','true'):
                x=deepcopy(state);book={}
                with patch.dict(os.environ,{'ALFA_BASE_CONTEXT_DIAG_ENABLED':flag}):
                    out=p.update(sc,book,x,x.pop('_v164_inputs'),allow_new=True,flow=x.pop('_v164_flow'))
                self.assertEqual(out['mode'],'PAPER_SEPARATE_ACCOUNT')
                if flag=='true':
                    report=out['decision_audit'].pop('base_context_diag')
                    self.assertEqual(report['status'],'OBSERVED')
                    self.assertGreater(report['recorded'],0,report)
                    matched=[r for r in report['records'] if r['signal_event_key']==raw['signal_event_key']]
                    self.assertTrue(matched,report)
                    self.assertTrue(any(all(r['native_context'][tf]['status']=='OBSERVED' and r['native_context'][tf]['asof_ms']<=now for tf in ('H1','M15','M5')) for r in matched),matched)
                    self.assertIn(raw['signal_event_key'].encode(),sc._json_bytes(report))
                    self.assertNotIn(b'FIXTURE_BASE',sc._json_bytes(report))
                self.assertNotIn('base_context_diag',out['decision_audit'])
                results.append((book,out,x))
            self.assertEqual(results[0],results[1])
            self.assertEqual(calls,calls0)

if __name__=='__main__':unittest.main()
