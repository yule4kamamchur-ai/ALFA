"""Synthetic unit fixtures: no claim of profitability or real market execution."""
from copy import deepcopy
from types import SimpleNamespace
import math
import os
import unittest
from unittest.mock import patch

import mexc_profit_v168 as p

NOW=1800000000000
DAY=86400000
STEP=900000

def candidate(symbol='LINK_USDT',side=1,order='MARKET'):
    return dict(symbol=symbol,side=side,entry=100.,stop=100.-side*2.,tp=100.+side*8.,
        risk=2.,rr=4.,tick=.01,order_type=order,contract_spec=dict(contractSize=.01,volUnit=1,minVol=1,maxVol=10000,maxLeverage=5),
        fee_rate=.0005,slippage_rate=.0002,v168=True,status='READY',alpha_profile=p.PROFILE,
        signal_id='test:'+symbol,v167_route='TEST',model_schema='TEST_SCHEMA',alpha_exit_policy='V168_STRUCTURAL',
        regime='TREND',v167_expected={'expected_usd':1.})

def book():
    return {'_v168_asof':NOW,'_v167_slots':[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS]}

def closed(c,i,net_r=.8,hit=True):
    import alfa_target10_adaptive as a
    t=NOW-(1+i//4)*DAY+i%4*3600000
    return {**{k:c[k] for k in ('symbol','side','entry','tp','risk','v167_route','model_schema','alpha_exit_policy','alpha_profile','regime')},
        'initial_stop':c['stop'],'route':c['order_type'],'trade_id':str(i),'placed_ts':t-7200000,'opened_ts':t-3600000,
        'closed_ts':t,'net_r':net_r,'exit':c['tp'] if hit else c['stop'],'reason':'TAKE_PROFIT' if hit else 'STOP',
        'quality':'OBSERVED_M1','cost_status':p.GOOD_FUND,'close_origin':'BOT','contracts':100,
        a.COHORT:dict(source='ACTUAL_BASELINE_PAPER_ADMISSION',policy=a.fingerprint(),entry=c['entry'],initial_stop=c['stop'],tp=c['tp'],contracts=100,decision_ts=t-7200000,order_type=c['order_type']),
        a.TERMINAL:dict(policy=a.fingerprint(),label_known_ts=t+1000)}

def bars(sign=1):
    out=[];price=100.
    for i in range(33):
        price*=math.exp(sign*(.001 if i%3 else -.002))
        out.append(SimpleNamespace(ts=NOW-(33-i)*STEP,close=price))
    return out

class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'BZU_SIDE_HEAT':'true','BZU_SIDE_HEAT_STEPS':'1,0.5','ALFA_PAPER_TARGET10':'false','ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE':'true'})
        self.env.start();self.addCleanup(self.env.stop)

    def test_causal_label_and_cost_separation(self):
        import alfa_target10_adaptive as a
        c=candidate()
        past=[closed(c,i) for i in range(32)]
        res=a.evidence(c,past,NOW)
        self.assertEqual(res['n'],32)
        self.assertEqual(res['tp_confirmed'],32)
        self.assertLess(res['stress_mean_r'],res['mean_net_r'])
        future={**closed(c,99,net_r=-100),'placed_ts':NOW-1,'opened_ts':NOW,'closed_ts':NOW+1}
        self.assertEqual(res,a.evidence(c,past+[future,past[0]],NOW))
        self.assertIsNone(a.evidence(candidate(order='LIMIT'),past,NOW)['stress_mean_r'])
        self.assertEqual(a.evidence(c,past[:5],NOW)['status'],'INSUFFICIENT_LABELS')

    def test_unpublished_unfrozen_foreign_incompatible_labels_excluded(self):
        import alfa_target10_adaptive as a
        c=candidate();past=[closed(c,i) for i in range(32)]
        changed=deepcopy(past)
        changed[0][a.TERMINAL]['label_known_ts']=NOW
        changed[1].pop(a.COHORT)
        changed[2]['source']='SHADOW'
        changed[3][a.TERMINAL]['policy']='OTHER_POLICY'
        changed[4]['contracts']=101
        self.assertEqual(a.evidence(c,changed,NOW)['n'],27)
        self.assertIsNone(a.evidence(c,changed,NOW)['stress_mean_r'])
        with patch.dict(os.environ,{'BZU_V172_LOCAL_EXIT_MODE':'OTHER'}):
            self.assertEqual(a.evidence(c,past,NOW)['n'],0)

    def test_cap_is_after_heat_and_cannot_lower_baseline(self):
        import alfa_target10_adaptive as a
        c=candidate()
        b=book();base=p.size(deepcopy(c),b,target10_override=False)
        alt=p.size(deepcopy(c),b,target10_override=True)
        self.assertIsNone(p.size(deepcopy(c),b,target10_override=False,target10_contract_cap=base['contracts']))
        choices,status=a._choices(c,b,p);self.assertEqual(status,'SIZED')
        self.assertEqual(len(choices),2)
        self.assertEqual(choices[0][0]['contracts'],alt['contracts'])
        self.assertLess(choices[1][0]['contracts'],alt['contracts'])
        self.assertGreaterEqual(choices[1][0]['contracts'],base['contracts'])
        # Same-side heat remains binding. A cap cannot evade it.
        b=a._reserve(b,c,base,p,NOW);other=candidate('SOL_USDT')
        normal=p.size(deepcopy(other),b,target10_override=True)
        capped=p.size(deepcopy(other),b,target10_override=True,target10_contract_cap=10000)
        self.assertEqual(capped,normal)
        self.assertEqual(capped['side_heat_mult'],.5)
        for z,lo,hi in a._choices(other,b,p)[0]:
            self.assertLessEqual(z['contracts'],normal['contracts'])
            self.assertEqual(z['side_heat_mult'],.5)

    def test_matched_receipt_stops_when_prior_quantity_differs(self):
        import alfa_target10_adaptive as a
        x,y=candidate(),candidate('SOL_USDT',-1)
        b=book();h=[closed(c,i) for c in (x,y) for i in range(32)]
        result=a.plan([x,y],b,h,{x['symbol']:bars(),y['symbol']:bars()},NOW)
        picks=[q['candidate'] for q in result['picks']]
        self.assertEqual(len(picks),2)
        for c in picks:
            z=p.size(deepcopy(c),b,target10_override=False)
            b=a._reserve(b,c,z,p,NOW)
        report=a.attach(result,picks,b)
        self.assertEqual(report['matched_selected'],1)
        self.assertIn(a.OBS,b[p.slot(picks[0]['symbol'])+'_active'])
        self.assertNotIn(a.OBS,b[p.slot(picks[1]['symbol'])+'_active'])

    def test_runner_unknown_never_assumed_miss(self):
        import alfa_target10_adaptive as a
        c={**candidate(),'v171_runner':True}
        rows=[{**closed(c,i,hit=False),'v171_runner':True,'peak_r':.8} for i in range(32)]
        result=a.evidence(c,rows,NOW)
        self.assertEqual(result['tp_unknown'],32)
        self.assertEqual(result['tp_reach_range'],[0.,1.])
        self.assertIsNone(result['p_target_calibrated'])

    def test_correlation_aligned_fresh_and_no_future(self):
        import alfa_target10_adaptive as a
        x,y=bars(),bars(-1)
        corr=a.signed_correlation(x,y,NOW,1,-1)
        self.assertGreater(corr,.99)
        self.assertEqual(corr,a.signed_correlation(x+[SimpleNamespace(ts=NOW,close=400.)],y,NOW,1,-1))
        self.assertIsNone(a.signed_correlation(x[:-1],y,NOW,1,-1))
        self.assertIsNone(a.signed_correlation(x[:-3]+x[-2:],y,NOW,1,-1))

    def test_two_slots_plan_keeps_constraints_and_inputs(self):
        import alfa_target10_adaptive as a
        x,y=candidate(),candidate('SOL_USDT',-1)
        b=book(); history=[closed(c,i) for c in (x,y) for i in range(32)]
        before=deepcopy((x,y,b,history))
        result=a.plan([x,y],b,history,{x['symbol']:bars(),y['symbol']:bars()},NOW)
        self.assertEqual(len(result['picks']),2)
        self.assertEqual(len({z['candidate']['symbol'] for z in result['picks']}),2)
        self.assertLessEqual(result['report']['proposed_reserved_risk_usdt'],15.)
        self.assertLessEqual(result['report']['proposed_collateral_usdt'],100.)
        for q in result['picks']:
            self.assertGreaterEqual(q['sizing']['v168_net_tp_usd'],10)
            self.assertLessEqual(q['sizing']['portfolio_reserved_risk_usd'],7.5)
            self.assertLessEqual(q['sizing']['contracts'],q['max_contracts'])
            self.assertGreaterEqual(q['sizing']['contracts'],q['baseline_contracts'])
        self.assertEqual((x,y,b,history),before)
        self.assertNotIn('LINK_USDT',str(result['report']))

    def test_no_fake_model_from_v171_placeholders_or_uncertain_correlation(self):
        import alfa_target10_adaptive as a
        x={**candidate(),'v171_runner':True,'v167_expected':{'expected_r':10,'p_fill':1,'p_target':1}}
        result=a.plan([x],book(),[],{},NOW)
        self.assertEqual(result['picks'],[])
        self.assertFalse(result['report']['promotion_evidence'])
        y=candidate('SOL_USDT',-1)
        history=[closed(c,i) for c in (candidate(),y) for i in range(32)]
        result=a.plan([candidate(),y],book(),history,{},NOW)
        self.assertLessEqual(len(result['picks']),1)
        self.assertIsNone(a.signed_correlation([],[],NOW,1,1))

if __name__=='__main__':
    unittest.main()
