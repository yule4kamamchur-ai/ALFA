"""Synthetic paired controls. All clocks in milliseconds."""
import unittest
from copy import deepcopy
from research.p1_opportunity import compare, aggregate

T = 1800000000000
H = 3600000


def case():
    p = dict(symbol='X_USDT', signal_id='X:1', opened_ts=T, phase='OPEN', side=1, entry=100,
             sizing=dict(contracts=10, contract_size=1, portfolio_reserved_risk_usd=5,
                         v168_reserved_margin_usd=85))
    obs = dict(asof_ms=T+H, thesis=dict(state='AT_RISK'),
               clock=dict(status='OBSERVED', review=True))
    def close(ts, price):
        return dict(ts=ts, price=price, qty=10, entry_fee=.1, exit_fee=.1, funding=.1,
                    funding_complete=True, signal_id='X:1', symbol='X_USDT', source='SHADOW')
    early = dict(close(T+H+1000,100), bid=100, ask=100.1, quote_ts=T+H+500, full_depth=True, first_executable=True)
    proposal = dict(signal_id='Y:1', symbol='Y_USDT', side=-1, known_ms=T+H,
                    sole_blocker='MARGIN', other_gates_pass=True)
    replacement = dict(signal_id='Y:1', symbol='Y_USDT', side=-1, entry=10, qty=10,
                       initial_stop=10.55, tp=8.845,
                       sizing=dict(contracts=100,contract_size=.1,position_usdt=100,
                                   v168_leverage=6,portfolio_reserved_risk_usd=6,
                                   v168_net_tp_usd=11,v168_reserved_margin_usd=20),
                       order_type='MARKET', placed_ms=T+H+2000, filled_ms=T+H+2000,
                       native_recheck=True, risk_usdt=6, total_risk_usdt=6, margin_usdt=20,
                       free_margin_usdt=90, unprotected_after=1, leverage=6, gross_rr=2.1,
                       net_tp_usdt=11, status='CLOSED', route='SMC_FVG', origin='NATIVE_BASE',
                       close=dict(close(T+2*H,9.5), signal_id='Y:1',symbol='Y_USDT'))
    evidence = dict(decision_ms=T+H, opened_ts=T, early=early, baseline=close(T+3*H,100.2),
                    candidate=proposal, replacement=replacement)
    return p, obs, evidence


class Comparison(unittest.TestCase):
    def test_regret_and_margin(self):
        p,o,e=case()
        before=deepcopy((p,o,e))
        r=compare(p,o,e,T+4*H)
        self.assertEqual((p,o,e),before)
        self.assertEqual(r['status'],'PAIRED')
        self.assertAlmostEqual(r['missed_profit_r'],.4)
        self.assertAlmostEqual(r['replacement_net_usdt'],4.7)
        self.assertAlmostEqual(r['delta_usdt'],2.7)
        self.assertEqual(r['hold_margin_hours'],255.)
        self.assertAlmostEqual(r['switch_margin_hours'],85*(1+1/3600)+20*(1-2/3600))
        self.assertEqual(aggregate([r,r])['pairs'],1)

    def test_no_replacement_and_regret(self):
        p,o,e=case()
        e['baseline']['price']=99.6
        del e['candidate'], e['replacement']
        r=compare(p,o,e,T+4*H)
        self.assertEqual(r['status'],'EXIT_ONLY')
        self.assertAlmostEqual(r['saved_loss_r'],.8)
        self.assertIsNone(r['replacement_net_usdt'])
        self.assertEqual(aggregate([r])['pairs'],0)

    def test_gaps_and_lookahead(self):
        for key,val in [('qty',9), ('funding_complete',False), ('full_depth',False),
                        ('quote_ts',T+H-1), ('price',101), ('source','MANUAL')]:
            p,o,e=case()
            e['early'][key]=val
            self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
        p,o,e=case()
        self.assertEqual(compare(p,o,e,T+2*H)['status'],'PENDING')
        e['candidate']['known_ms'] += 1
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
        o['thesis']['state']='HEALTHY'
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'HOLD')

    def test_recheck_and_expiry_are_counted(self):
        p,o,e=case()
        a=e['replacement']
        e['replacement']=dict(signal_id='Y:1', symbol='Y_USDT', side=-1,
                              status='RECHECK_FAILED', checked_ms=T+H+2000)
        r=compare(p,o,e,T+4*H)
        self.assertEqual(r['status'],'PAIRED')
        self.assertAlmostEqual(r['delta_usdt'],-2.)
        a.update(order_type='LIMIT', status='EXPIRED', expiry_verified=True,
                 expired_ms=a['placed_ms']+900000)
        del a['filled_ms'], a['close']
        e['replacement']=a
        r=compare(p,o,e,T+4*H)
        self.assertAlmostEqual(r['switch_margin_hours'],85*(1+1/3600)+5)
        a['expired_ms']-=1
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')

    def test_admission_constraints(self):
        for key,val in [('total_risk_usdt',16),('risk_usdt',8),('gross_rr',1.99),('net_tp_usdt',31),
                        ('leverage',11),('placed_ms',T),('native_recheck',False),('unprotected_after',3),
                        ('free_margin_usdt',1),('route','MEMORY_RETEST'),('origin','ALTERNATIVE_EXT')]:
            p,o,e=case()
            e['replacement'][key]=val
            self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')

    def test_limit_confirmation_and_incomplete_replacement(self):
        p,o,e = case()
        a=e['replacement']
        a.update(order_type='LIMIT', filled_ms=a['placed_ms']+10)
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
        a['one_tick_confirmed']=True
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'PAIRED')
        a['filled_ms'] = a['placed_ms'] + 900000
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
        del e['replacement']
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'PENDING')

    def test_aggregate_excludes_overlaps_and_conflicts(self):
        p,o,e=case()
        a=compare(p,o,e,T+4*H)
        b=dict(a,key=['Y_USDT','B',T+1],decision_ms=a['decision_ms']+1)
        self.assertEqual(aggregate([b,a])['pairs'],1)
        self.assertEqual(aggregate([b,a])['overlaps'],1)
        self.assertEqual(aggregate([a,dict(a,delta_usdt=100)])['pairs'],0)

    def test_no_counterfactual_until_close(self):
        p,o,e=case()
        e['baseline']=None
        r=compare(p,o,e,T+2*H)
        self.assertEqual(r['status'],'PENDING')
        self.assertNotIn('delta_usdt',r)

    def test_no_switch_after_original_close_or_delayed_early_quote(self):
        p,o,e=case()
        a=e['replacement']
        a.update(placed_ms=T+4*H,filled_ms=T+4*H)
        a['close']['ts']=T+5*H
        self.assertEqual(compare(p,o,e,T+6*H)['status'],'INCOMPLETE')
        a.update(status='RECHECK_FAILED',checked_ms=T+3*H)
        del a['filled_ms'],a['close']
        self.assertEqual(compare(p,o,e,T+6*H)['status'],'INCOMPLETE')
        p,o,e=case()
        e['early'].update(ts=T+H+8000,quote_ts=T+H+7999)
        del e['candidate'],e['replacement']
        self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')

    def test_inconsistent_size_or_funding(self):
        for k,v in [('leverage',6.5), ('qty',10000), ('margin_usdt',15), ('risk_usdt',5)]:
            p,o,e=case()
            a=e['replacement']
            a[k]=v
            a['close']['qty']=a['qty']
            self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
            a.update(status='EXPIRED',order_type='LIMIT',expiry_verified=True,expired_ms=a['placed_ms']+900000)
            del a['filled_ms'],a['close']
            self.assertEqual(compare(p,o,e,T+4*H)['status'],'INCOMPLETE')
