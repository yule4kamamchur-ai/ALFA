"""Native 24-hour PAPER admissions and lifecycle independently of notification silence."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from test_atlas_persistent_coexistence import native, ts, APPROVAL, SWITCH
import test_atlas_coexistence as fixture
import atlas_intraday as pilot
import atlas_comparison as comparison
import mexc_profit_v168 as p
import mexc_multi_scanner as sc
import mexc_lifecycle as life
import os
FLAG='ALFA_ATLAS_24H_ENTRY_ENABLED'

class Entry24(TestCase):
    def create(self,now,enabled=True,order='MARKET',wall=None):
        fx=fixture.NativeAdmissions(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        a,b=fx.fixtures(now,order=order);book=fx.fx.book
        def execute(sc,book,state,**kw):
            self.assertEqual(pilot.entry_24h(now),enabled)
            self.assertEqual(p.is_quiet_hours(now),ts(28,0)<=now<ts(28,7))
            if not enabled:
                self.assertFalse(kw['allow_new'])
                return {}
            self.assertTrue(kw['allow_new'])
            self.assertFalse(p.entry_quiet_hours(now))
            self.assertTrue(kw['jit_deals_refresh']);self.assertTrue(kw['two_phase'])
            pilot._SCOPE.get()['issued'][a['signal_id']]=(now,pilot.identity(a))
            self.assertTrue(pilot.legacy_deals_authorized(b,now,now))
            self.assertFalse(pilot.legacy_deals_authorized(a,now,now))
            self.assertTrue(pilot.phase_two_authorized(a,now,now))
            self.assertTrue(pilot.phase_two_authorized(b,now,now))
            # Ordinary native admission with authentic Depth fixture and both models.
            diag={c['symbol']:{'entry_routes':{}} for c in (a,b)}
            picks=p.admit_ranked(sc,book,[a,b],now,diag,{},
                primary_depth_required=True,primary_depth_snapshots={c['symbol']:fx.fx.snapshot(symbol=c['symbol'],age=100 if wall is not None else 2000) for c in (a,b)})
            self.assertEqual(len(picks),2,diag)
            return {}
        summary=native(now,book,execute,wall=wall,extra={FLAG:'true' if enabled else 'false'})['intraday_pilot']
        self.assertFalse(summary['exclusive'])
        if enabled:
            self.assertEqual(summary['entry_policy'],'24H')
            self.assertTrue(summary['coexistence_admission_open'])
            self.assertIsNone(summary['coexistence_admission_end_ms'])
            self.assertEqual({r[pilot.ADMISSION_MODEL] for r in p.positions(book)},{pilot.MODEL,pilot.LEGACY_PAPER})
            for a in p.positions(book):
                self.assertTrue(pilot.entry24_record(a),a.get(pilot.ENTRY24_MARKER))
                self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
                if a['phase']=='PENDING_LIMIT':
                    self.assertEqual(a['expires_ts']-a['placed_ts'],900000)
        return book

    def test_native_both_models_at_closed_window_boundaries(self):
        for now in (ts(27,23,45),ts(27,23,59),ts(28,0),ts(28,6,59),ts(28,7)):
            for order in ('MARKET','LIMIT'):
                with self.subTest(now=now,order=order): self.create(now,order=order)
        self.create(ts(28,0),enabled=False)
        for boundary in (ts(27,23,45),ts(28,0),ts(28,7)):
            for order in ('MARKET','LIMIT'):
                with self.subTest(boundary=boundary,order=order):
                    self.create(boundary-50,order=order,wall=boundary+20)

    def test_existing_and_new_pending_expiry_rollback(self):
        now=ts(27,23,59)
        b=self.create(now)
        new=next(a for a in p.positions(b) if a['phase']=='PENDING_LIMIT')
        old=deepcopy(new);old.pop(pilot.ENTRY24_MARKER)
        e=new['expires_ts']
        with patch.dict(os.environ,{FLAG:'false','BZU_QUIET_HOURS_ENABLED':'true'}):
            p.cap_night_limit(new);p.cap_night_limit(old)
            self.assertEqual(new['expires_ts'],e)
            self.assertEqual(old['expires_ts'],ts(28,0)-1)
            self.assertFalse('alfa_night_expiry_ts' in new)
        active=next(a for a in p.positions(b) if a[pilot.ADMISSION_MODEL]==pilot.MODEL)
        start=active.get('opened_ts') or active['placed_ts']
        self.assertEqual(pilot.deadline(start,active),start+240*60000)
        prior=deepcopy(active);prior.pop(pilot.ENTRY24_MARKER)
        self.assertEqual(pilot.deadline(start,prior),pilot.deadline(start))

    def test_scope_fail_closed_and_historical_attribution(self):
        now=ts(28,0)
        for extra,ordinary,sw in (({FLAG:'true'},False,'true'),({FLAG:'true','GITHUB_RUN_ATTEMPT':'2'},True,'true'),({FLAG:'true'},True,'false'),({FLAG:'junk'},True,'true')):
            def check(*a,**kw):
                self.assertFalse(pilot.entry_24h(now))
                self.assertTrue(p.is_quiet_hours(now));self.assertTrue(p.entry_quiet_hours(now))
                return {}
            native(now,{},check,ordinary=ordinary,switch=sw,extra=extra)
        b=self.create(now);old=deepcopy(b)
        stats=comparison.primary_reports(b,APPROVAL,now)
        self.assertEqual(stats['legacy_paper']['LIMIT']['orders'],1);self.assertEqual(stats['adaptive_paper']['MARKET']['filled'],1)
        self.assertEqual(b,old)
        bad=deepcopy(b)
        for row in p.positions(bad):row.pop(pilot.ENTRY24_MARKER,None)
        self.assertEqual(comparison.primary_reports(bad,APPROVAL,now)['legacy_paper']['LIMIT']['status'],'UNKNOWN')

    def test_native_cross_midnight_fill_stop_and_untouched_expiry(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import alfa_runtime as rt,json
        now=ts(27,23,59)
        b=self.create(now,order='LIMIT')
        for a in list(p.positions(b)):
            symbol=a['symbol'];key=p.slot(symbol);tag=deepcopy(a[pilot.ENTRY24_MARKER])
            first=ts(28,0)+10000;side=a['side'];px=a['entry']-side*.03
            item=dict(symbol=symbol,quote_valid=True,analysis_fresh=False,trend_tick_valid=True,
                      quote_ts=first,bid=px-.01,ask=px,price=px,candles_1m=[])
            b['last_run_ts']=now
            p.cap_night_limit(a)
            with patch.dict(os.environ,{FLAG:'false','BZU_QUIET_HOURS_ENABLED':'true'}):
                if a[pilot.ADMISSION_MODEL]==pilot.MODEL:
                    sc._advance_single_slot(key,'crypto',{'instruments':[item]},b,now_ms=first,advance_only=True)
                    opened=b[key+'_active'];self.assertEqual(opened['phase'],'OPEN')
                    self.assertEqual(opened[pilot.ENTRY24_MARKER],tag)
                    self.assertEqual(pilot.deadline(opened['opened_ts'],opened),opened['opened_ts']+240*60000)
                    stop=opened['stop']-side*.03;when=first+10000
                    item.update(quote_ts=when,bid=stop-.01,ask=stop,price=stop)
                    sc._advance_single_slot(key,'crypto',{'instruments':[item]},b,now_ms=when,advance_only=True)
                    self.assertFalse(b.get(key+'_active'))
                    final=b[key+'_history'][-1];self.assertEqual(final['reason'],'STOP')
                    self.assertEqual(final[pilot.ENTRY24_MARKER],tag)
                    with TemporaryDirectory() as d:
                        rt._reconcile_closures(Path(d),{'closed_history':[final]})
                        receipt=json.loads(next((Path(d)/'closure_events').glob('*.json')).read_text())
                        self.assertEqual(receipt[pilot.ENTRY24_MARKER],tag)
                else:
                    expires=a['expires_ts'];p.cap_night_limit(a);self.assertEqual(a['expires_ts'],expires)
                    px=a['entry']+side*.3
                    item.update(quote_ts=expires+1,bid=px-.01,ask=px,price=px)
                    sc._advance_single_slot(key,'crypto',{'instruments':[item]},b,now_ms=expires+1,advance_only=True)
                    self.assertFalse(b.get(key+'_active'))
                    self.assertEqual(b[key+'_unfilled'][-1][pilot.ENTRY24_MARKER],tag)

    def test_actual_detector_and_legacy_market_deals_at_night(self):
        import test_atlas_intraday as detector
        from test_atlas_coexist_jit_deals import LegacyTargetedDeals
        now=ts(28,0)
        with patch.object(detector,'NOW',now):
            base,series=detector.fixture()
            self.assertFalse(pilot.detect(base,series,now,{},sc.instrument_spec('SUI_USDT')))
            def check(*a,**kw):
                self.assertTrue(pilot.nominate(base,series,now,{},sc.instrument_spec('SUI_USDT')))
                return {}
            native(now,{},check,extra={FLAG:'true'})
        fx=LegacyTargetedDeals(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        c,f=fx.candidate('MARKET',now=now)
        def execute(*a,**kw):
            cycle=fx.cycle(c,now)
            selected,book,reject=fx.execute(c,f,cycle,now=now)
            self.assertTrue(selected,(reject,cycle.report()))
            self.assertEqual(len(fx.calls),2)
            self.assertTrue(pilot.entry24_record(p.positions(book)[0]))
            return {}
        native(now,fx.fx.fx.book,execute,two_phase=False,extra={FLAG:'true'})
