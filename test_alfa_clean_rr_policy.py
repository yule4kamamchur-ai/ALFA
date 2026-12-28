"""Clean native PAPER economic policy, unchanged old receipts and geometry."""
from copy import deepcopy
import unittest
from unittest.mock import patch
import alfa_clean_profile as clean
import mexc_profit_v168 as p
import test_alfa_clean_profile_integration as clean_fixtures

class CleanRRPolicy(unittest.TestCase):
    def setUp(self):
        self.fx=clean_fixtures.CleanIntegration(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.book=self.fx.fx.book;self.now=self.fx.now
    def candidate(self, side=1, gain=2.04, distance=1.2):
        c=self.fx.candidate(1.,gain,distance=distance)
        c.update(side=side,stop=100.-side*distance,tp=100.+side*gain,risk=distance,
                 target_kind='V1684_CONFIRMED_ZONE',fee_rate=.0002,slippage_rate=.0001,
                 entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=0.,exit_slip_rate=.0001,
                 spread_cost_rate=.0002,funding_rate=0.)
        self.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        return c
    def test_off_and_cost_cap(self):
        c=self.candidate()
        with clean.cycle(True):
            self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
        with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}):
            for bad in (self.candidate(gain=2.03999),{**c,'spread_cost_rate':.005}):
                self.fx.fx.fx.native_target(bad)
                self.assertIsNone(p.size(bad,self.book,primary_final=True))
    def test_raw_prepare_old_money_rejection_independent_native_path(self):
        import mexc_multi_scanner as scanner
        for side in (-1,1):
            c=self.candidate(side)
            c.update(entry_fee_rate=.00144,exit_fee_rate=0.,entry_slip_rate=0.,exit_slip_rate=0.,
                     spread_cost_rate=0.,family='BREAKOUT_RETEST',signal_known_ts=self.now-60000,
                     trigger_tf='M5',rejection_codes=[],order_type='MARKET',reference=100.,chase_cap=1.)
            spec=scanner.instrument_spec(c['symbol'])
            def prepare(raw,*,clean_primary=False,consumed=None):
                return p.prepare(scanner,raw,raw,[],[],consumed or {},self.now,[],[],[],[],spec,clean_primary=clean_primary)
            self.assertIsNone(prepare(c))
            # Explicit flag alone is not enough outside the protected clean scope.
            self.assertIsNone(prepare(c,clean_primary=True))
            with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}):
                self.assertIsNone(prepare(c))
                native=prepare(c,clean_primary=True)
                self.assertIsNotNone(native)
                self.assertAlmostEqual(native['net_rr'],1.58)
                self.assertEqual((native['entry'],native['stop'],native['tp']),(c['entry'],c['stop'],c['tp']))
                self.assertIsNone(clean.gross_reason(native))
                for bad in ({**c,'status':'WATCH'},{**c,'signal_known_ts':self.now-600000},{**c,'stop':100.}):
                    self.assertIsNone(prepare(bad,clean_primary=True))
                self.assertIsNone(prepare(c,clean_primary=True,consumed={c['signal_id']:self.now-1}))
    def test_route_proof_and_cost_boundary(self):
        import mexc_early_v1687 as early
        import mexc_multi_scanner as sc
        import test_market_break_retest as retest
        for side in (1,-1):
            for route in sorted(clean.ROUTES):
                c=self.candidate(side)
                if route=='BREAKOUT_RETEST':
                    base,m,f,m15,h,now=retest.fixture(side)
                    det=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,spec={'min_stop_pct':.003,'max_stop_pct':.03},existing=[])[0][0]
                    c.update(symbol=det['symbol'],order_type='MARKET',
                             setup=det['setup'],v167_route=early.BOS,v178_context={'entry_model':early.BREAK_RETEST},
                             signal_id=det['signal_id'],signal_event_key=det['signal_event_key'],
                             signal_known_ts=det['signal_known_ts'],v168_market_break_retest=det['v168_market_break_retest'])
                elif route=='LIQUIDITY_SWEEP':
                    c.update(setup='M5_LIQUIDITY_SWEEP_RECLAIM',v167_route=route,family=route)
                else:c.update(setup=route,v167_route=route)
                self.fx.fx.fx.native_target(c)
                c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
                with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}):
                    self.assertEqual(clean.canonical_route(c),route)
                    z=p.size(c,self.book,primary_final=True)
                    self.assertIsNotNone(z,(route,c.get('alpha_execution_reason')))
                    a=self.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=self.now,clean_profile=clean.PROFILE)
                self.assertTrue(p._valid_primary_leverage_record(a,z),route)
                self.book[p.slot(c['symbol'])+'_active']=None
        c=self.candidate()
        c.update(entry_fee_rate=.00144,exit_fee_rate=0.,entry_slip_rate=0.,exit_slip_rate=0.,spread_cost_rate=0.)
        self.assertTrue(clean.cost_proof(c)['within_cap'])
        self.assertIsNone(clean.gross_reason(c))
        c['entry_fee_rate']=.00144000001
        self.assertEqual(clean.gross_reason(c),'ALFA_CLEAN_COST_R_GT_0_12')
        c.pop('spread_cost_rate')
        self.assertEqual(clean.gross_reason(c),'ALFA_CLEAN_COST_R_UNKNOWN')
    def test_requote_retains_natural_levels_and_rechecks_cost(self):
        import atlas_requote as rq
        c=self.candidate();c.update(order_type='LIMIT',alpha_limit_strict=True,limit_ttl_min=15,
                                   quote_ts=self.now,v168_tp_band='BASE',signal_event_key='fixture-event')
        self.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        snap={'best_bid':100.01,'best_ask':100.02}
        ticker=dict(timestamp=self.now+1,symbol=c['symbol'],bid1=100.01,ask1=100.02,
                    lastPrice=100.01,fairPrice=100.02)
        with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}),patch.object(rq.jit,'_fresh_quote',return_value=True):
            fresh=rq._geometry(c,snap,ticker,self.now+1)
            self.assertEqual((fresh['entry'],fresh['stop'],fresh['tp']),(c['entry'],c['stop'],c['tp']))
            with patch.object(p,'_cat_a_admit_check',return_value=(True,None)) as category,patch.object(p,'is_quiet_hours',return_value=False):
                z=rq._fund(fresh,self.book,p.budget(self.book),self.now+1)
                category.assert_called_once()
                self.assertTrue(7.5<z['portfolio_reserved_risk_usd']<=8.25)
            expensive={**c,'spread_cost_rate':.01}
            with self.assertRaisesRegex(ValueError,'GROSS_RR_COST'):
                rq._geometry(expensive,snap,ticker,self.now+1)
        with clean.cycle(True),patch.object(rq.jit,'_fresh_quote',return_value=True):
            with self.assertRaisesRegex(ValueError,'GROSS_RR'):
                rq._geometry(c,snap,ticker,self.now+1)
    def test_exception_fails_portfolio_and_no_larger_qty(self):
        c=self.candidate()
        with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}):
            with patch.object(p,'reservations',return_value=(6.9,0.,0.)):
                self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
            with patch.object(p,'side_heat',return_value=(1,.5)):
                self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
            z=p.size(c,self.book,primary_final=True)
            a=self.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=self.now,clean_profile=clean.PROFILE)
        bad=deepcopy(a)
        w=bad['sizing']['primary_leverage_witness']
        w['risk_exception']['gross_loss_usd']=0.
        bad['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
    def test_minimal_exception_and_retained_receipt(self):
        for side in (1,-1):
            c=self.candidate(side)
            with clean.cycle(True),patch.dict('os.environ',{'ALFA_CLEAN_ECONOMICS_V2':'true'}):
                z=p.size(c,self.book,primary_final=True)
                self.assertIsNotNone(z,c.get('alpha_execution_reason'))
                self.assertEqual(z['contracts'],6.)
                self.assertLessEqual(z['risk_usd'],7.5)
                self.assertGreater(z['portfolio_reserved_risk_usd'],7.5)
                self.assertLessEqual(z['portfolio_reserved_risk_usd'],8.25)
                self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
            a=self.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=self.now,clean_profile=clean.PROFILE)
            self.assertTrue(p._valid_primary_leverage_record(a,z))
            self.assertIsNone(p.pending_policy_reason(a))
            self.book[p.slot(c['symbol'])+'_active']=None
if __name__=='__main__':unittest.main()
