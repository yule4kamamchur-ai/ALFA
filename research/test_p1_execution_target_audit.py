import unittest
from copy import deepcopy
from research import hf_execution_target_audit as a

class ExecutionTargetAuditTests(unittest.TestCase):
    def test_realized_metrics_and_pf_undefined(self):
        self.assertIsNone(a.metric([{'x':1}],'x')['pf'])
        m=a.metric([{'x':2},{'x':-3},{'x':1}],'x')
        self.assertEqual((m['n'],m['net'],m['realized_mdd'],m['pf']),(3,0,3,1))
    def test_exact_raw_matching_and_duplicate(self):
        b=dict(symbol='X_USDT',signal_event_key='E',signal_id_sha256=a.h('S'),route='SMC_FVG',side=1,entry=100,stop=99,tp=102,order_type='LIMIT',outcome='COST')
        r=dict(symbol='X_USDT',event_sha256=a.h('E'),signal_sha256=a.h('S'),canonical_route='SMC_FVG',side=1,target_outcomes={'clean':{'COST':1}},nearest_targets=[dict(order_type='LIMIT',gross_rr=2.)])
        self.assertIs(a.clean_match([r],b),r)
        self.assertIsNone(a.clean_match([r,r],b))
        self.assertIsNone(a.clean_match([r],dict(b,signal_id_sha256='wrong')))
        self.assertIsNone(a.clean_match([r],dict(b,tp=102.1)))
        self.assertIsNone(a.clean_match([dict(r,target_outcomes={'baseline':{'COST':1}})],b))
    def test_ladder_order_and_timestamp(self):
        b=dict(symbol='X_USDT',side=1,entry=100,initial_stop=99,tp=102,order_type='LIMIT')
        q=lambda t,rr:dict(tp=t,gross_rr=str(rr),target_kind='V1684_CONFIRMED_ZONE',source=dict(type='SWING',known=100,step=300000))
        r=dict(identity=['X_USDT','event','signal',1,100,99,102,'LIMIT'],decision_ms=200,skipped=[q(100.5,.5),q(101,1),q(101.5,1.5)],chosen=q(102,2))
        b['tp_next_structural_receipt']=r
        self.assertEqual(len(a.ladder(b)),4)
        for change in ['future','dup','identity']:
            c=deepcopy(b)
            z=c['tp_next_structural_receipt']
            if change=='future':z['chosen']['source']['known']=201
            if change=='dup':z['skipped'][1]=z['skipped'][0]
            if change=='identity':z['identity'][4]=99.5
            self.assertIsNone(a.ladder(c))
    def test_strict_tick_near_touch_no_fill(self):
        g=dict(symbol='X',side=1,entry=100,stop=99,tp=102,order_type='LIMIT',decision=60000,tick=.1)
        bars={('X',t//1000):(100.4,101,100,100.5,1) for t in range(60000,3660000,60000)}
        self.assertEqual(a.proxy(g,bars,3660000,.0012),('NO_CHART_FILL',None))
    def test_sl_first_and_adverse_gap(self):
        g=dict(symbol='X',side=1,entry=100,stop=99,tp=102,order_type='MARKET',decision=60000,tick=.1)
        self.assertEqual(a.proxy(g,{('X',60):(98,103,97,101,1)},120000,.0012),('SL',-2.12))
        g['order_type']='LIMIT'
        self.assertEqual(a.proxy(g,{('X',60):(100.5,103,98,101,1)},120000,.0012),('SL',-1.12))
        self.assertEqual(a.proxy(g,{('X',60):(100.5,103,99.5,101,1)},120000,.0012),('UNKNOWN_FILL_TARGET',None))
    def test_partial_minute_and_missing_future_fail_closed(self):
        g=dict(symbol='X',side=1,entry=100,stop=99,tp=102,order_type='LIMIT',decision=61000,tick=.1)
        self.assertEqual(a.proxy(g,{('X',60):(100.5,101,99.8,100,1)},120000,.0012),('UNKNOWN_PARTIAL',None))
        self.assertEqual(a.proxy(g,{},120000,.0012),('CENSORED_START',None))
    def test_mfe_mae_strict_interior(self):
        g=dict(symbol='X',side=1,entry=100,initial_stop=99,opened_ts=60000,closed_ts=240000,exit=100.1)
        bars={('X',60):(100,120,80,100,1),('X',120):(100,101,99.5,100.5,1),('X',180):None,('X',240):(100,120,80,100,1)}
        p=a.path_excursions(g,bars,240000)
        self.assertEqual((p['closed_m1_expected'],p['closed_m1_used'],p['missing'],p['mfe_lb_r'],p['mae_lb_r']),(1,1,0,1,.5))
        # Full candle ending at native M1 terminal time is not pre-exit price proof.
        bars[('X',180)]=(100,130,70,100,1)
        self.assertEqual(a.path_excursions(g,bars,240000)['mae_lb_r'],.5)
        g['closed_ts']=239500
        self.assertEqual(a.path_excursions(g,bars,240000)['mae_lb_r'],.5)
    def test_trade_identity_requires_native_id(self):
        v=dict(symbol='X',placed_ts=1,entry=1.,side=1)
        self.assertFalse(a.exact_trade(v,v))
        self.assertTrue(a.exact_trade(dict(v,signal_id='s'),dict(v,trade_id='s')))
    def test_sha_validation_disallows_mutable_refs(self):
        with self.assertRaises(ValueError):a.fetch({'sha':'main'},None)

    def test_same_geometry_market_quote_and_identity(self):
        for side in (1,-1):
            row=dict(symbol='X',side=side,entry=100.,initial_stop=100-side*1.,
                   stop=100-side*1.,tp=100+side*2.,order_type='LIMIT',placed_ts=100)
            c={k:row[k] for k in ('symbol','side','entry','stop','tp','order_type')}
            c.update(ask=100.2,bid=99.8)
            row['sizing']={'primary_leverage_witness':{'verified_ts':100,'candidate':c}}
            result=a.market_same_structure_rr(row)
            self.assertEqual(result['result'],'GROSS_RR_BELOW_1_70')
            row['sizing']['primary_leverage_witness']['verified_ts']=99
            self.assertIsNone(a.market_same_structure_rr(row))
    def test_phase_window(self):
        self.assertEqual(a.phase(1798541159999),'HF_BEFORE_PR206')
        self.assertEqual(a.phase(1798541160000),'HF_PR206_BEFORE_PR207')
        self.assertEqual(a.phase(1798544460000),'HF_PR207')

if __name__=='__main__':unittest.main()
