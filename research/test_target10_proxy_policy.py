import unittest
from datetime import datetime,timezone
from research import target10_v3_shadow as v, target10_proxy_policy as pp

DAY=int(datetime(2026,12,22,12,tzinfo=timezone.utc).timestamp()*1000)
def episode(sym='LINK_USDT',now=DAY,*,phase='OPEN',partial=False,tp=109.):
    z=dict(position_usdt=120.,v168_margin_usd=24.,v168_leverage=5.,portfolio_reserved_risk_usd=2.52,
       contracts=12,contract_size=.1,contract_step=1,v168_net_tp_usd=120*((tp-100)/100-.001))
    if partial:z.pop('contract_step')
    return {'symbol':sym,'side':1,'route':'RETEST_12','placed_ts':now,'risk_usd':2.4,
            'context':{'local_move_atr':1},'arms':{'A':{'entry':100.,'initial_stop':98.,'tp':tp,'phase':phase,'opened_ts':now if phase=='OPEN' else None,'sizing':z}}}

def step(state,ts,active=None,results=None,config=None):
    cfg=config or pp.protected_config(v.load_model_config())
    return v.advance(state,format(int(state['cycles'])+2,'040x'),ts,{'active':active or {},'results':results or []},model_config=cfg)
def state():return v.initialize('1'*40,DAY-1,model_config=pp.protected_config(v.load_model_config()))
class PolicyTests(unittest.TestCase):
    def test_distinct_native_cash_arms(self):
        s=step(state(),DAY,{'id':episode()})
        for name in ['A_CONTROL','B_TARGET10','E2_CONFIRMED_PULLBACK','E5_BEST_ASSET_30M_BUCKET']:
            h=s['accounts'][name]['open_positions']['id']
            self.assertEqual(h['cost_source'],'NATIVE_PLAN_COST_ESTIMATE')
            self.assertLessEqual(h['leverage'],5);self.assertLessEqual(h['margin'],33.33)
            self.assertLessEqual(h['planned_loss'],7.5)
            self.assertEqual(h['notional']%10,0)
        self.assertFalse(s['accounts']['C_TARGET10_REALIZED_EV']['open_positions'])
    def test_null_size_and_cost_are_not_observed(self):
        s=step(state(),DAY,{'a':episode(partial=True)})
        for a in s['accounts'].values():self.assertFalse(a['open_positions'])
    def test_night_entry_and_late_signal_blocked(self):
        n=DAY+12*3600000
        s=step(state(),n,{'a':episode(now=n),'late':episode(now=n-120000)})
        self.assertFalse(s['accounts']['B_TARGET10']['open_positions'])
        self.assertNotIn('late',s['seen_entries'])
    def test_stressed_rr_and_tp_all_four(self):
        s=step(state(),DAY,{'id':episode(tp=103.89)})
        self.assertTrue(s['accounts']['A_CONTROL']['open_positions'])
        for name,a in s['accounts'].items():
            if name!='A_CONTROL':self.assertFalse(a['open_positions'])
    def test_expired_or_unknown_fill_not_closed_as_profit(self):
        s=step(state(),DAY,{'id':episode(phase='PENDING_LIMIT')})
        self.assertEqual(s['accounts']['B_TARGET10']['open_positions']['id']['native_kind'],'PENDING_RESERVATION')
        r={'identity':'id','arms':{'A':{'status':'closed','quality':'OBSERVED_M1','end_ts':DAY+10,'net_r':1}}}
        n=step(s,DAY+100,results=[r])
        self.assertEqual(n['accounts']['B_TARGET10']['balance_usdt'],100)
        self.assertFalse(n['accounts']['B_TARGET10']['trades'])
    def test_pnl_basis_and_publication_clock(self):
        s=step(state(),DAY,{'id':episode()});a=s['accounts']['B_TARGET10'];g=a['open_positions']['id']['gross_r_basis']
        r={'identity':'id','arms':{'A':{'status':'closed','quality':'OBSERVED_M1','opened_ts':DAY,'end_ts':DAY+1,'exit_quality_ts':DAY+1,'exit_quality':'OBSERVED_M1','net_r':-1}}}
        n=step(s,DAY+10,results=[r]);tr=n['accounts']['B_TARGET10']['trades'][-1]
        self.assertEqual(tr['net_usd'],-g);self.assertEqual(tr['end_ts'],DAY+1);self.assertEqual(tr['observed_ts'],DAY+10)
    def test_protected_books_and_drawdown_local_only(self):
        s=state();s['accounts']['B_TARGET10']['max_dd_usdt']=8
        n=step(s,DAY,{'id':episode()});self.assertFalse(n['accounts']['B_TARGET10']['open_positions']);self.assertTrue(n['accounts']['E2_CONFIRMED_PULLBACK']['open_positions'])
        with self.assertRaises(v.IntegrityError):v.advance(n,'e'*40,DAY+1,{})
    def test_duplicate_symbol_and_pending_margin(self):
        s=step(state(),DAY,{'id':episode(phase='PENDING_LIMIT')})
        n=step(s,DAY+10,{'later':episode(now=DAY+10)})
        self.assertEqual(len(n['accounts']['B_TARGET10']['open_positions']),1)

    def test_fractional_source_contracts_invalid_even_for_control(self):
        e=episode(); s=e['arms']['A']['sizing'];s.update(contracts=12.5,position_usdt=125.,v168_margin_usd=25.)
        self.assertIsNone(pp.evidence(e,e['arms']['A']))

    def test_no_exchange_bounds_cannot_increase_or_decrease_source_contracts(self):
        e=episode();s=step(state(),DAY,{'a':e})
        self.assertEqual(s['accounts']['B_TARGET10']['open_positions']['a']['notional'],120.)
        e=episode(tp=107.);s=step(state(),DAY,{'a':e})
        self.assertFalse(s['accounts']['B_TARGET10']['open_positions'])

    def test_late_night_limit_fill_rejected_and_no_pnl(self):
        n=DAY+12*3600000;e=episode(phase='PENDING_LIMIT');e['arms']['A']['order_type']='LIMIT'
        s=step(state(),DAY,{'x':e});f=episode();f['arms']['A'].update(phase='OPEN',order_type='LIMIT',opened_ts=n)
        s=step(s,n,{'x':f})
        self.assertEqual(s['accounts']['B_TARGET10']['rejection_reasons'].get('QUIET_HOURS_LIMIT_FILL'),1)
        self.assertNotIn('x',s['accounts']['B_TARGET10']['open_positions'])
        r={'identity':'x','arms':{'A':{'status':'closed','quality':'OBSERVED_M1','exit_quality':'OBSERVED_M1','opened_ts':n,'end_ts':n+10,'net_r':1}}}
        s=step(s,n+10,results=[r]);self.assertEqual(s['accounts']['B_TARGET10']['trades'],[])

    def test_censor_and_unattested_close_explicit_no_identity_release_or_pnl(self):
        for status,reason in [('censored','OBSERVATION_HORIZON'),('closed','STOP')]:
            e=episode();e['arms']['A'].update(opened_ts=DAY,order_type='MARKET');s=step(state(),DAY,{'x':e})
            r={'identity':'x','arms':{'A':{'status':status,'quality':'OBSERVED_M1','reason':reason,'opened_ts':DAY,'end_ts':DAY+10,'net_r':1}}}
            s=step(s,DAY+10,results=[r]);a=s['accounts']['B_TARGET10']
            self.assertTrue(a['unknown_events']);self.assertEqual(a['trades'],[])
            self.assertIn('x',a['open_positions']);self.assertFalse(a['open_positions']['x']['protected'])

    def test_native_attested_close_without_nonexistent_exit_quality_field(self):
        cfg=pp.protected_config(v.load_model_config());s=step(state(),DAY,{'a':episode()})
        r={'identity':'a','arms':{'A':{'status':'closed','quality':'OBSERVED_M1','opened_ts':DAY,'end_ts':DAY+1,'net_r':1}}}
        n=v.advance(s,'3'*40,DAY+2,{'results':[r]},model_config=cfg,native_terminal_provenance=True)
        self.assertEqual(n['accounts']['B_TARGET10']['trades'][0]['net_usd'],2.4)
        rr={'identity':'a','arms':{'A':{**r['arms']['A'],'quality':'AMBIGUOUS_LIMIT_FILL'}}}
        n=v.advance(s,'3'*40,DAY+2,{'results':[rr]},model_config=cfg,native_terminal_provenance=True)
        self.assertFalse(n['accounts']['B_TARGET10']['trades'])
    def test_stale_protection_reclaims_slot_each_cycle(self):
        s=step(state(),DAY,{'a':episode()});a=s['accounts']['B_TARGET10'];a['open_positions']['a']['protected']=True
        n=step(s,DAY+1,{})
        self.assertFalse(n['accounts']['B_TARGET10']['open_positions']['a']['protected'])
    def test_ev_uses_same_gross_r_units_as_proxy_cash(self):
        from unittest.mock import patch
        s=state();s['baseline_history']=[{'identity':str(i),'net_r':1}for i in range(10)]
        with patch.object(v,'empirical_baseline_ev',wraps=v.empirical_baseline_ev) as ev:
            n=step(s,DAY,{'a':episode()})
        x=n['accounts']['C_TARGET10_REALIZED_EV']['open_positions']['a']
        self.assertAlmostEqual(ev.call_args.args[1],x['gross_r_basis'])

    def test_single_known_contract_bound_is_enforced(self):
        for spec in ({'maxVol':10},{'minVol':19},{'minVol':0},{'maxVol':-1},{'maxVol':'invalid'}):
            e=episode();e['arms']['A']['contract_spec']=spec
            self.assertIsNone(pp.evidence(e,e['arms']['A']))
        e=episode();e['arms']['A']['contract_spec']={'maxVol':12}
        self.assertFalse(pp.evidence(e,e['arms']['A'])['bounded'])

    def test_cancel_only_releases_proven_unfilled_reservation(self):
        for phase in ('OPEN','PENDING_LIMIT'):
            s=step(state(),DAY,{'h':episode(phase=phase)})
            r={'identity':'h','arms':{'A':{'status':'expired','reason':'LIMIT_EXPIRED','end_ts':DAY+99}}}
            n=step(s,DAY+100,results=[r]);a=n['accounts']['B_TARGET10']
            self.assertEqual('h' in a['open_positions'],phase=='OPEN')
            self.assertEqual(len(a['cancelled_orders']),int(phase=='PENDING_LIMIT'))
            self.assertEqual(a['balance_usdt'],100);self.assertFalse(a['trades'])

    def test_new_source_open_only_with_contemporaneous_observed_fill(self):
        for when in (None,DAY-1,DAY+12*3600_000,DAY+1):
            e=episode();e['arms']['A']['opened_ts']=when;n=step(state(),DAY,{'h':e})
            for a in n['accounts'].values():
                self.assertFalse(a['open_positions'])
                self.assertEqual(a['rejection_reasons'].get('INITIAL_OPEN_FILL_TIME_UNKNOWN'),1)
                self.assertTrue(a['unknown_events'])
        n=step(state(),DAY,{'h':episode()})
        self.assertEqual(n['accounts']['A_CONTROL']['open_positions']['h']['fill_observed_ts'],DAY)
