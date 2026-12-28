"""Independent owner-approved clean-profile route tests; synthetic, never live."""
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import alfa_clean_profile as profile
import alfa_target10_shadow as shadow
import mexc_early_v1687 as early
import mexc_multi_scanner as sc
import mexc_profit_v168 as engine
import test_alfa_runtime as stock
import test_market_break_retest as br

BLOCK='ALFA_CLEAN_PROFILE_ROUTE_BLOCKED'
STOP='ALFA_CLEAN_PROFILE_H1_STOP_RANGE'
ALLOWED=('LIQUIDITY_SWEEP','SMC_SWEEP_MSS','SMC_FVG','SMC_ORDER_BLOCK')
DENIED=('EARLY_TREND_M1','LOCAL_M1_IGNITION','RETEST_12','SMC_ACCUMULATION',
        'MEMORY_RETEST','ST_M15_CONTROL','ST_LIMIT_RETEST','LOCAL_M5_CONTINUATION',
        'ST_M1_SHORT_PULLBACK','LOCAL_M5_BOS','ST_M5_STRUCTURE',
        'R24_PULLBACK_CONTINUATION','R24_FRESH_BASE_CONTINUATION',
        'R24_MOMENTUM_NO_PULLBACK_CONTINUATION','R24_TREND_IGNITION','R24_FUTURE_UNKNOWN')
CRYPTO=('SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT','ORDI_USDT','SUI_USDT',
        'NEAR_USDT','ETH_USDT','XRP_USDT','DOGE_USDT','BNB_USDT','AVAX_USDT')

def candidate(route='SMC_ORDER_BLOCK', side=1, order='MARKET', symbol='LINK_USDT'):
    setup='M5_LIQUIDITY_SWEEP_RECLAIM' if route=='LIQUIDITY_SWEEP' else route
    family='LIQUIDITY_SWEEP' if route in ('LIQUIDITY_SWEEP','SMC_SWEEP_MSS') else 'BREAKOUT_RETEST'
    return dict(symbol=symbol,cluster='CRYPTO',v167_route=route,setup=setup,family=family,
                research_variant=None,side=side,entry=100.,stop=100.-side*2.,
                initial_stop=100.-side*2.,tp=100.+side*5.,risk=2.,order_type=order)

def actual_retest(side):
    base,m,f,m15,h,now=br.fixture(side)
    rows,why=early.break_retest_market(sc,base,{},now,m=m,f=f,fifteen=m15,hour=h,
          spec={'min_stop_pct':.003,'max_stop_pct':.03},existing=[])
    assert why=='READY' and len(rows)==1
    c=rows[0]
    c.update(v167_route=early.BOS,v178_context={'entry_model':early.BREAK_RETEST},
             cluster='CRYPTO')
    # Keep actual native detector receipt; final H1 DNA naturally adapts
    # geometry later, so synthesize approved H1 distance for profile-only test.
    c.update(stop=c['entry']*(1-.02*side),initial_stop=c['entry']*(1-.02*side),
             tp=c['entry']*(1+.05*side),risk=c['entry']*.02)
    return c

class CleanProfilePureIndependent(unittest.TestCase):
    def test_exact_positive_crypto_route_allowlist_both_sides_and_orders(self):
        for symbol in CRYPTO:
            for route in ALLOWED:
                for side in (1,-1):
                    for order in ('MARKET','LIMIT'):
                        with self.subTest(symbol=symbol,route=route,side=side,order=order):
                            c=candidate(route,side,order,symbol)
                            before=deepcopy(c)
                            self.assertEqual(profile.canonical_route(c),route)
                            self.assertIsNone(profile.reason(c))
                            self.assertEqual(c,before)

    def test_all_removals_unknown_and_non_crypto_fail_closed(self):
        for route in (*DENIED,None,'','UNKNOWN','SMC_FVG_SUFFIX','smc_fvg',123,[],{}):
            with self.subTest(route=route):
                c=candidate()
                c.update(v167_route=route,setup=route)
                self.assertIsNone(profile.canonical_route(c))
                self.assertEqual(profile.reason(c),BLOCK)
        for symbol in ('UKOIL_USDT','XPT_USDT','ATOM_USDT','GOLD_USDT','UNKNOWN_USDT',None,[],{}):
            with self.subTest(symbol=symbol):
                self.assertEqual(profile.reason(candidate(symbol=symbol)),BLOCK)

    def test_family_or_v167_route_spoof_cannot_reenable_research(self):
        for route in DENIED:
            with self.subTest(route=route):
                c=candidate('LIQUIDITY_SWEEP')
                c['setup']=route
                c['family']='LIQUIDITY_SWEEP'
                self.assertEqual(profile.reason(c),BLOCK)
        # Literal memory detector setup is not a legal canonical route.
        for marker in ('MEMORY_RETEST','RETEST_12'):
            c=candidate('SMC_FVG')
            c.update(setup='BREAKOUT_RETEST',family='BREAKOUT_RETEST',research_variant=marker)
            self.assertEqual(profile.reason(c),BLOCK)
        for marker in ('MEMORY_RETEST','RETEST_12','STRUCTURE_CONTINUATION','COUNTERTREND_WAVE'):
            c=candidate('SMC_FVG');c['v167_variant']=marker
            self.assertEqual(profile.reason(c),BLOCK)

    def test_native_breakout_retest_requires_real_receipt_and_exact_market_model(self):
        for side in (1,-1):
            with self.subTest(side=side):
                c=actual_retest(side)
                self.assertTrue(early.is_break_retest_candidate(c))
                self.assertEqual(profile.canonical_route(c),'BREAKOUT_RETEST')
                self.assertIsNone(profile.reason(c))
                bad=[]
                for field,value in (('signal_id','FAKE'),('signal_event_key','FAKE'),
                                    ('order_type','LIMIT'),('setup','BREAKOUT_RETEST'),
                                    ('v167_route','MEMORY_RETEST')):
                    d=deepcopy(c);d[field]=value;bad.append((field,d))
                d=deepcopy(c);d.pop('v168_market_break_retest');bad.append(('no native receipt',d))
                d=deepcopy(c);d['v178_context']={};bad.append(('no native model context',d))
                d=deepcopy(c);d['v178_context']='FORGED';bad.append(('malformed context',d))
                d=deepcopy(c);d['v168_market_break_retest']['retest_ts']+=1;bad.append(('bad causal clock',d))
                d=deepcopy(c);d['research_variant']='MEMORY_RETEST';bad.append(('forbidden variant',d))
                for kind,d in bad:
                    with self.subTest(forgery=kind):
                        self.assertIsNone(profile.canonical_route(d))
                        self.assertEqual(profile.reason(d),BLOCK)

    def test_natural_h1_stop_boundaries_and_no_geometry_mutation(self):
        for side in (1,-1):
            for distance in (1.2,2.,3.):
                c=candidate(side=side)
                c.update(stop=100.-side*distance,initial_stop=100.-side*distance,risk=distance)
                before=deepcopy(c)
                self.assertIsNone(profile.reason(c),(side,distance))
                self.assertEqual(c,before)
            for distance in (1.199999,3.000001,0.,-1.,float('inf'),float('nan')):
                c=candidate(side=side)
                c.update(stop=100.-side*distance,initial_stop=100.-side*distance,risk=distance)
                self.assertEqual(profile.reason(c),STOP,(side,distance))
        for e in (None,True,0.,-1.,float('inf'),float('nan')):
            c=candidate();c['entry']=e
            self.assertEqual(profile.reason(c),STOP,e)
        for side in (None,True,0,2,'1'):
            c=candidate();c['side']=side;self.assertEqual(profile.reason(c),STOP,side)
        for sl in (None,True,'98'):
            c=candidate();c['stop']=sl;self.assertEqual(profile.reason(c),STOP,sl)

    def test_scope_default_strict_bool_nested_and_restored(self):
        self.assertFalse(profile.enabled())
        with profile.cycle(True):
            self.assertTrue(profile.enabled())
            with profile.cycle(False):
                self.assertFalse(profile.enabled())
            self.assertTrue(profile.enabled())
        self.assertFalse(profile.enabled())
        for value in (None,'true',1,{}):
            with profile.cycle(value):
                self.assertFalse(profile.enabled())
        try:
            with profile.cycle(True):
                raise RuntimeError('scope restore')
        except RuntimeError:
            pass
        self.assertFalse(profile.enabled())

class CleanProfileBoundaryIndependent(unittest.TestCase):
    def setUp(self):
        self.fx=stock.TwoRiskSlotsTests(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.now=self.fx.NOW

    def blocked_fixture(self, symbol='LINK_USDT',order='MARKET'):
        c=self.fx.floor_candidate(symbol,order=order)
        c.update(v167_route='ST_M15_CONTROL',setup='SUPERTREND_M15_M1_PULLBACK',
                 family='TREND_PULLBACK',research_variant=None,alpha_limit_strict=True,
                 limit_ttl_min=15,signal_event_key=f'{symbol}:1:EVENT:12345',
                 initial_stop=c['stop'],model_schema=engine.potential_schema('ST_M15_CONTROL','BASE'))
        return self.fx.native_target(c)

    def test_ranked_denied_before_native_size_or_flow(self):
        for order in ('MARKET','LIMIT'):
            c=self.blocked_fixture(order=order);book=deepcopy(self.fx.book)
            diag={c['symbol']:{'entry_routes':{}}};rejected={}
            with profile.cycle(True),patch.object(engine,'entry_quiet_hours',return_value=False), \
                 patch.object(engine,'size',side_effect=AssertionError('size called')) as sizing, \
                 patch.object(sc,'_advance_single_slot',side_effect=AssertionError('creation called')) as create:
                selected=engine.admit_ranked(sc,book,[c],self.now,diag,{},None,rejected,
                                             primary_depth_required=True)
            self.assertEqual(selected,[])
            self.assertEqual(rejected[id(c)],BLOCK)
            sizing.assert_not_called();create.assert_not_called()
            self.assertEqual(engine.positions(book),[])
            self.assertFalse(book.get('consumed_signals'))

    def test_direct_replacement_denied_before_cancellation(self):
        book=deepcopy(self.fx.book)
        old=self.fx.put(self.blocked_fixture('LINK_USDT','LIMIT'),'PENDING_LIMIT')
        book=deepcopy(self.fx.book);old=book[engine.slot('LINK_USDT')+'_active']
        before=deepcopy(book); c=self.blocked_fixture('SOL_USDT','MARKET');rejected={}
        diag={c['symbol']:{'entry_routes':{}}}
        with profile.cycle(True),patch.object(engine,'entry_quiet_hours',return_value=False), \
             patch.object(engine,'market_beats_pending',return_value=True), \
             patch.object(engine,'replacement_book',side_effect=AssertionError('reference pending mutated')) as trial:
            result=engine.admit_market_replacement(sc,book,old,c,self.now,engine.budget(book),diag,rejected)
        self.assertIsNone(result);trial.assert_not_called()
        self.assertEqual(rejected[id(c)],BLOCK)
        self.assertEqual(book,before)
        self.assertIs(book[engine.slot('LINK_USDT')+'_active'],old)

    def test_private_policy_admission_not_filtered_by_primary_profile(self):
        # Scope deliberately true inside private model; caller must not block
        # the previously established private-policy path merely due primary flag.
        for arm in ('A','B','C'):
            outcome=[]
            for enabled in (False,True):
                book=deepcopy(self.fx.book);c=self.blocked_fixture();diag={c['symbol']:{'entry_routes':{}}};rej={}
                def fake_size(pick,*args,**kwargs):
                    pick['alpha_execution_reason']='PRIVATE_FIXTURE_SIZE_REFUSED'
                    return None
                with shadow.policy(arm),profile.cycle(enabled),patch.object(engine,'entry_quiet_hours',return_value=False), \
                     patch.object(engine,'size',side_effect=fake_size) as sizing:
                    result=engine.admit_ranked(sc,book,[c],self.now,diag,{},None,rej)
                outcome.append((result,rej.get(id(c)),sizing.call_count,book))
            self.assertEqual(outcome[0],outcome[1],arm)

    def test_existing_pending_management_fills_even_after_profile_enabled(self):
        # Create a real native pending LIMIT under old OFF profile, then enable
        # only for the next lifecycle pass. This proves a disabled new route
        # never cancels/blocks already-existing management.
        c=self.blocked_fixture(order='LIMIT')
        diag={c['symbol']:{'entry_routes':{}}};reject={}
        snapshot=dict(symbol=c['symbol'],depth_ts=self.now-100,depth_received_ts=self.now-50,
                 best_bid=99.99,best_ask=100.,depth_layout='REST_DEPTH_MEXC_CONTRACT')
        import alfa_primary_depth_gate as dg
        snapshot['depth_layout']=dg.REST_DEPTH_LAYOUT
        with profile.cycle(False),patch.dict(os.environ,{'ALFA_PAPER_CAT_A_GUARDS':'false'}), \
             patch.object(sc.time,'time_ns',return_value=self.now*1000000):
            selected=engine.admit_ranked(sc,self.fx.book,[c],self.now,diag,{},None,reject,
                     primary_depth_required=True,primary_depth_snapshots={c['symbol']:snapshot})
        self.assertEqual(len(selected),1,reject)
        key=engine.slot(c['symbol']);a=self.fx.book[key+'_active'];sizing=deepcopy(a['sizing'])
        consumed=deepcopy(self.fx.book['consumed_signals']);end=self.now+60000
        item={'symbol':c['symbol'],'cluster':'CRYPTO','tick':.01,'price':100.,'bid':99.99,
              'ask':100.,'quote_valid':False,'quote_ts':end,'trend_tick_valid':True,
              'candles_1m':[{'t':self.now//1000,'o':100.1,'h':100.2,'l':99.9,'c':100.}],
              'funding_events':[],'funding_history_incomplete':False}
        with profile.cycle(True):
            sc._advance_single_slot(key,sc._slot_group('CRYPTO'),{'instruments':[item]},
                  self.fx.book,now_ms=end,advance_only=True,primary_depth_required=True,primary_depth_snapshot=None)
        self.assertEqual(self.fx.book[key+'_active']['phase'],'OPEN')
        self.assertEqual(self.fx.book[key+'_active']['sizing'],sizing)
        self.assertEqual(self.fx.book['consumed_signals'],consumed)
        self.assertEqual(self.fx.book['admissions'],1)

if __name__=='__main__':
    unittest.main()
