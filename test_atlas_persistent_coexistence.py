"""Owner-approved persistent model coexistence and native risk-slot nomination."""
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest import TestCase
from unittest.mock import patch
import os

import atlas_intraday as pilot
import atlas_comparison as comparison
import alfa_alt_trend_pilot as trend
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import alfa_runtime as runtime
import test_atlas_coexistence as coex_fixtures
import test_alfa_runtime as risk_fixtures
KYIV=ZoneInfo('Europe/Kyiv')
SWITCH='ALFA_ATLAS_PERSISTENT_COEXISTENCE_ENABLED'
def ts(day,hour,minute=0,second=0):
    return int(datetime(2026,12,day,hour,minute,second,tzinfo=KYIV).timestamp()*1000)
NOW=ts(28,12)
APPROVAL=ts(27,12,41,5)
ENV=dict(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
    ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
    ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
    GITHUB_REPOSITORY_ID='1503999681',GITHUB_ACTIONS='true',
    GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_REF='refs/heads/main',
    GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')

def native(now,book,callback,*,wall=None,ordinary=True,switch='true',two_phase=True,extra=None):
    once=dict(ENV);once.update(extra or {})
    with patch.dict(os.environ):
        runtime._paper_environment();os.environ.update(once)
        if switch is None:os.environ.pop(SWITCH,None)
        else:os.environ[SWITCH]=switch
        with patch('time.time_ns',return_value=(now if wall is None else wall)*1000000):
            return pilot.run(callback,ordinary,sc,book,dict(updated_ts=now,health={'source':'GITHUB_ACTIONS'}),
                allow_new=True,two_phase=two_phase,depth_fallback=two_phase,jit_deals_refresh=True)

class PersistentCoexistence(TestCase):
    def test_mode_stays_nonexclusive_but_day_admission_stays_bounded(self):
        # Bounded old day is not extended or replaced by a midnight permission;
        # exact effective owner boundary and future days are separate modes.
        for now,wall,admission in ((APPROVAL,APPROVAL,True),(ts(27,23,44),ts(27,23,44),True),
            (ts(27,23,45)-1,ts(27,23,45),False),(ts(27,23,45),ts(27,23,45),False),
            (ts(28,0),ts(28,0),False),(ts(28,6,59),ts(28,6,59),False),
            (ts(28,7),ts(28,7),True),(ts(29,12),ts(29,12),True)):
            with self.subTest(now=now,wall=wall):
                def record(*args,**kw):
                    self.assertTrue(pilot.coexistence_active());self.assertTrue(pilot.coexistence_mode(now))
                    scope=pilot._SCOPE.get()
                    self.assertTrue(scope['persistent_coexistence'])
                    self.assertEqual(scope['coexistence_admission'],admission)
                    self.assertEqual(kw['allow_new'],admission)
                    self.assertEqual(bool(kw.get('two_phase')),admission)
                    self.assertEqual(bool(kw.get('depth_fallback')),admission)
                    self.assertEqual(bool(kw.get('jit_deals_refresh')),admission)
                    if not admission:self.assertFalse(scope.get('passive_probation'));self.assertFalse(scope.get('sparse_limit_tape'))
                    return {}
                out=native(now,{},record,wall=wall)['intraday_pilot']
                self.assertFalse(out['exclusive'])
                self.assertTrue(out['persistent_coexistence_enabled'])
                self.assertIsNone(out['coexistence_end_ms'])
                self.assertEqual(out['coexistence_admission_open'],admission)
                self.assertEqual(out['coexistence_started_ms'],APPROVAL)
                self.assertIsNone(pilot._SCOPE.get())

    def test_explicit_off_stale_or_wrong_scope_fail_closed(self):
        for now,wall,switch,ordinary,extra in ((ts(27,13),ts(27,13),'false',True,{}),
            (NOW,NOW,'false',True,{}),(ts(27,13),ts(27,13),'junk',True,{}),(NOW,NOW+60000,'true',True,{}),
            (NOW,NOW-1,'true',True,{}),(NOW,NOW,'true',False,{}),
            (NOW,NOW,'true',True,{'GITHUB_RUN_ATTEMPT':'2'}),
            (ts(27,13),ts(27,13),'true',True,{'GITHUB_REPOSITORY_ID':'wrong'}),
            (NOW,NOW,None,True,{})):
            with self.subTest(now=now,switch=switch,extra=extra):
                def probe(*args,**kw):
                    self.assertFalse(pilot.coexistence_active())
                    self.assertFalse(kw.get('jit_deals_refresh'))
                    return {}
                out=native(now,{},probe,wall=wall,switch=switch,ordinary=ordinary,extra=extra)
                if 'intraday_pilot' in out:self.assertTrue(out['intraday_pilot']['exclusive'])
        # Historical fixture mode before new effective authorization unchanged.
        out=native(APPROVAL-1,{},lambda *a,**kw:{},switch='true')
        self.assertFalse(out['intraday_pilot']['exclusive'])
        self.assertNotIn('persistent_coexistence_enabled',out['intraday_pilot'])

    def test_targeted_deals_ordinary_legacy_next_day_and_old_window_denied(self):
        from test_atlas_coexist_jit_deals import LegacyTargetedDeals
        fx=LegacyTargetedDeals(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        for order in ('MARKET','LIMIT'):
            fx.calls.clear();c,f=fx.candidate(order,now=NOW)
            def execute(*args,**kw):
                cycle=fx.cycle(c,NOW)
                selected,book,reject=fx.execute(c,f,cycle,now=NOW)
                self.assertTrue(selected,(reject,cycle.report()))
                self.assertEqual(len(fx.calls),2)
                self.assertEqual(cycle.report()['jit_deals_final_pass'],1)
                self.assertEqual(p.positions(book)[0][pilot.ADMISSION_MODEL],pilot.LEGACY_PAPER)
                return {}
            native(NOW,fx.fx.fx.book,execute,two_phase=False)
        old=ts(27,8);c,f=fx.candidate(now=old)
        token=pilot._SCOPE.set(fx.scope(c,old))
        try:
            fx.calls.clear();cycle=fx.cycle(c,old)
            selected,book,reject=fx.execute(c,f,cycle,now=old)
            self.assertFalse(selected);self.assertEqual(fx.calls,[])
        finally:pilot._SCOPE.reset(token)

    def test_actual_native_both_models_next_day_and_legacy_only_deals(self):
        fx=coex_fixtures.NativeAdmissions(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        a,b=fx.fixtures(NOW);book=fx.fx.book
        def run(sc,book,state,**kw):
            self.assertTrue(kw['jit_deals_refresh'])
            pilot._SCOPE.get()['issued'][a['signal_id']]=(NOW,pilot.identity(a))
            self.assertTrue(pilot.legacy_deals_authorized(b,NOW,NOW))
            self.assertFalse(pilot.legacy_deals_authorized(a,NOW,NOW))
            self.assertTrue(pilot.phase_two_authorized(a,NOW,NOW))
            self.assertTrue(pilot.phase_two_authorized(b,NOW,NOW))
            for mutated in (dict(b,v167_route='MEMORY_RETEST'),dict(b,primary_target_origin='ALTERNATIVE_EXT')):
                self.assertFalse(pilot.legacy_deals_authorized(mutated,NOW,NOW))
                self.assertFalse(pilot.phase_two_authorized(mutated,NOW,NOW))
            self.assertIsNone(pilot.final_coexistence_model(b,NOW,NOW,ts(28,23,45)))
            diag={c['symbol']:{'entry_routes':{}} for c in (a,b)}
            picks=p.admit_ranked(sc,book,[a,b],NOW,diag,{},
                primary_depth_required=True,primary_depth_snapshots={c['symbol']:fx.fx.snapshot(symbol=c['symbol']) for c in (a,b)})
            self.assertEqual([c['symbol'] for c in picks],['LINK_USDT','SOL_USDT'],diag)
            return {}
        out=native(NOW,book,run)
        self.assertFalse(out['intraday_pilot']['exclusive'])
        actual=p.positions(book)
        self.assertEqual({r[pilot.ADMISSION_MODEL] for r in actual},{pilot.MODEL,pilot.LEGACY_PAPER})
        self.assertLessEqual(p.reservations(book,NOW)[0],15)
        self.assertLessEqual(p.reservations(book,NOW)[2],100)
        for row in actual:
            self.assertFalse(row['tp1_enabled'])
            self.assertLessEqual(row['sizing']['portfolio_reserved_risk_usd'],7.5)
            self.assertGreaterEqual(row['sizing']['v168_net_tp_usd'],10)
            if row[pilot.ADMISSION_MODEL]==pilot.LEGACY_PAPER:
                self.assertNotIn('atlas_session_end_ms',row)
                self.assertEqual(row['expires_ts']-row['placed_ts'],900000)
        # Attribution survives explicit OFF; no present-state switch dependence.
        before=deepcopy(book)
        with patch.dict(os.environ,{SWITCH:'false'}):
            stats=comparison.primary_reports(book,APPROVAL,NOW)
        self.assertEqual(stats['legacy_paper']['LIMIT']['orders'],1)
        self.assertEqual(stats['adaptive_paper']['MARKET']['filled'],1)
        self.assertEqual(book,before)

    def test_frozen_historical_windows_and_unmarked_rows(self):
        original=(pilot.COEXIST_START_MS,pilot.COEXIST_END_MS,pilot.COEXIST_DAY_START_MS,pilot.COEXIST_DAY_END_MS)
        self.assertEqual(pilot.COEXIST_PERSISTENT_START_MS,APPROVAL)
        for now,want in ((original[0],True),(original[1],False),(original[2]-1,False),
            (original[2],True),(original[3],False),(ts(28,0),False),(ts(28,7),True),(NOW,True)):
            self.assertEqual(pilot.historical_legacy_window(now),want)
        self.assertFalse(pilot.coexistence_window(NOW))
        row=dict(symbol='LTC_USDT',side=-1,signal_id='legacy-future',placed_ts=NOW,ts=NOW+1,
                order_type='LIMIT',v167_route='SMC_FVG',atlas_admission_model='LEGACY_PAPER')
        book={'_v167_slots':['x'],'x_unfilled':[row]}
        for sw in ('true','false'):
            with patch.dict(os.environ,{SWITCH:sw}):
                self.assertEqual(comparison.primary_reports(book,APPROVAL,NOW+2)['legacy_paper']['LIMIT']['unfilled'],1)
        bad=deepcopy(book);bad['x_unfilled'][0].pop('atlas_admission_model')
        self.assertEqual(comparison.primary_reports(bad,APPROVAL,NOW+2)['legacy_paper']['LIMIT']['status'],'UNKNOWN')

    def test_existing_open_position_untouched_while_mode_idle_or_off(self):
        fx=coex_fixtures.NativeAdmissions(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        a,b=fx.fixtures(NOW);book=fx.fx.book
        def open_one(sc,book,state,**kw):
            diag={b['symbol']:{'entry_routes':{}}}
            self.assertTrue(p.admit_ranked(sc,book,[b],NOW,diag,{},
                primary_depth_required=True,primary_depth_snapshots={b['symbol']:fx.fx.snapshot(symbol=b['symbol'])}))
            return {}
        native(NOW,book,open_one)
        before=deepcopy(book)
        for now,sw in ((ts(28,23,45),'true'),(ts(29,0),'true'),(NOW,'false')):
            def lifecycle(*args,**kw):
                self.assertEqual(book,before)
                if sw=='true':self.assertFalse(kw['allow_new'])
                return {}
            native(now,book,lifecycle,switch=sw)
            self.assertEqual(book,before)

class RiskSlotNomination(TestCase):
    def setUp(self):
        self.fx=risk_fixtures.TwoRiskSlotsTests(methodName='runTest')
        self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.fx.NOW=NOW;self.fx.book['_v168_asof']=NOW
    def probe(self,book,symbol,want,*,switch='true',reason=None):
        import atlas_intraday_diagnostics as diag
        base={'symbol':symbol};candidate={**base,'signal_id':'nom:'+symbol,'order_type':'LIMIT',
                 'signal_event_key':'event:'+symbol,'status':'READY','v167_route':'SMC_SWEEP_MSS',
                 'v171_entry':{'kind':pilot.MODEL},'side':1,'entry':100.,'stop':99.,'risk':1.,'tp':103.}
        before=deepcopy(book)
        def detect(*a,**kw):
            return [deepcopy(candidate)]
        def run(*args,**kw):
            with diag.capture(True) as obs,patch.object(pilot,'detect',side_effect=detect) as detector:
                actual=pilot.nominate(base,[],NOW,{},None)
                self.assertEqual(bool(actual),want)
                self.assertEqual(detector.call_count,int(want))
                if reason:self.assertEqual(obs.report()['by_stage']['NOMINATION'][reason],1)
            return {}
        native(NOW,book,run,switch=switch)
        self.assertEqual(book,before)

    def test_zero_one_two_native_slots_pending_and_same_symbol(self):
        b=self.fx.book
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],2)
        self.probe(b,'SUI_USDT',True)
        self.fx.put(self.fx.candidate('LINK_USDT'))
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],1)
        self.probe(b,'SUI_USDT',True)
        self.probe(b,'LINK_USDT',False,reason='SYMBOL_BUSY')
        self.probe(b,'SUI_USDT',False,switch='false',reason='ACTIVE_POSITION')
        self.fx.put(self.fx.candidate('SOL_USDT',-1,order='LIMIT'),'PENDING_LIMIT')
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],0)
        self.probe(b,'SUI_USDT',False,reason='RISK_SLOTS_UNAVAILABLE')
        # A single unfilled LIMIT also occupies precisely one risk slot.
        only_pending=deepcopy(b);only_pending.pop(p.slot('LINK_USDT')+'_active')
        self.assertEqual(p.risk_slots(only_pending,NOW)['free_slots'],1)
        self.probe(only_pending,'SUI_USDT',True)

    def test_confirmed_protection_releases_only_risk_not_symbol_or_margin(self):
        b=self.fx.book
        first=self.fx.put(self.fx.candidate('LINK_USDT'))
        self.fx.put(self.fx.candidate('SOL_USDT',-1))
        first.update(stop=102.,be_armed=True)
        self.assertGreater(p.locked_profit(first,NOW),0)
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],1)
        self.probe(b,'SUI_USDT',True)
        self.probe(b,'LINK_USDT',False,reason='SYMBOL_BUSY')
        first['v168_checked_ts']=NOW-120000
        self.assertIsNone(p.locked_profit(first,NOW))
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],0)
        self.probe(b,'SUI_USDT',False,reason='RISK_SLOTS_UNAVAILABLE')

    def test_tiny_funded_room_allows_scan_not_forced_admission(self):
        b=self.fx.book
        self.fx.put(self.fx.candidate('LINK_USDT'))
        used,nom,margin=p.reservations(b,NOW)
        b[p.CAPITAL_KEY]={'starting_balance_usdt':margin+.001,'pre_upgrade_realised_usdt':0}
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],1)
        self.probe(b,'SUI_USDT',True)
        c=self.fx.floor_candidate('SUI_USDT',side=-1)
        # Native allocator remains binding despite a genuinely free slot.
        self.assertIsNone(p.size(c,b,primary_final=True))
        b[p.CAPITAL_KEY]['starting_balance_usdt']=margin
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],0)
        self.probe(b,'SUI_USDT',False,reason='RISK_SLOTS_UNAVAILABLE')

