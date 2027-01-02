"""Separate observation clocks must never become an entry decision."""
import copy
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import alfa_entry_context as ec
import alfa_entry_clock_telemetry as ct
from test_alfa_entry_context import BASE, active, bars, scan

SYMS = ('SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT','ORDI_USDT','SUI_USDT',
        'NEAR_USDT','ETH_USDT','XRP_USDT','DOGE_USDT','BNB_USDT','AVAX_USDT')


def fixture(clock, asof, received, computed, *, omit=None, missing_bars=None):
    data = {(sym,'Min15'):bars(ec.M15,asof) for sym in (*SYMS,'BTC_USDT')}
    data[('BTC_USDT','Min60')] = bars(ec.H1,asof)
    if missing_bars is not None:data.pop(missing_bars,None)
    ticker = {'timestamp':asof-2000,'_observed_ts':asof-2000}
    for key, rows in data.items():
        if key != omit:
            clock.bars(*key,rows,received-1000,received-900)
    clock.tickers({'BTC_USDT':ticker},received)
    clock.macro_ts = computed
    clock.rank_ts = computed
    state = {'updated_ts':computed+1,'instruments':[
        dict(symbol=sym,tick=.001,analysis_fresh=True,
             relative_alpha=dict(available=True,label='LEADER' if i<2 else 'NEUTRAL',
                                 absolute_label='NEUTRAL',cross_rank=i+1))
        for i,sym in enumerate(SYMS)],'btc_macro':dict(state='BEARISH',side=-1)}
    with patch.object(ct,'now_ms',return_value=computed):
        ec.remember_scan(state,data,ticker,asof,True,True,clock_capture=clock)
    return state


class ClockTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{ct.FLAG:'true',ec.FLAG:'true'})
        env.start();self.addCleanup(env.stop)

    def test_future_and_expired_prior_logged_without_changing_native_unknown(self):
        place=BASE+30000; fill=BASE+151000
        a=active(place)
        prior=fixture(ct.Capture(),place-1000,place-1000,place-900)
        with ec.primary_scope(prior,allowed=True):ec.note_created(a)
        self.assertIn(ct.PENDING,a)
        a.update(phase='OPEN',opened_ts=fill,
                 eval_events=[dict(step='FILL_QUOTE',ts=fill)])
        current=fixture(ct.Capture(),fill+2000,fill+2000,fill+3000)
        with ec.primary_scope(current,allowed=True):ec.after_advance(a,True)
        self.assertEqual(a['entry_context']['reason'],'STALE_OR_FUTURE_SOURCE')
        r=a[ct.KEY]
        self.assertEqual(r['fill_ts'],fill)
        self.assertEqual(r['event_clock'],'NATIVE_LIMIT_QUOTE')
        self.assertEqual(r['current']['fields']['btc_macro']['clock_relation'],'AFTER_FILL')
        self.assertEqual(r['previous']['fields']['relative_alpha']['clock_relation'],'BEFORE_OR_AT_FILL')
        self.assertEqual(r['previous']['fields']['relative_alpha']['m15_close_ts'],BASE)
        self.assertEqual(len(r['previous']['rank_members']),12)
        self.assertNotIn(ct.PENDING,a)
        self.assertEqual(ec.copy_receipts(a)[ct.KEY],r)
        # A receipt is immutable after fill.
        frozen=copy.deepcopy(r)
        with ec.primary_scope(current,allowed=True):ec.after_advance(a,False)
        self.assertEqual(a[ct.KEY],frozen)

    def test_market_and_missing_sources(self):
        fill=BASE+30000
        st=fixture(ct.Capture(),fill-4000,fill-4000,fill-2000,omit=('DOGE_USDT','Min15'))
        a=active(fill,order='MARKET',phase='OPEN')
        with ec.primary_scope(st,allowed=True):ec.note_created(a)
        r=a[ct.KEY]
        self.assertEqual(r['event_clock'],'NATIVE_MARKET_ADMISSION')
        self.assertIsNone(r['fill_observed_ts'])
        self.assertEqual(r['current']['fields']['btc_macro']['clock_relation'],'BEFORE_OR_AT_FILL')
        self.assertIsNone(r['current']['fields']['relative_alpha']['received_ts'])
        self.assertEqual(r['current']['fields']['relative_alpha']['clock_relation'],'UNKNOWN')
        self.assertEqual(r['current']['fields']['smt']['clock_relation'],'BEFORE_OR_AT_FILL')

    def test_off_and_identity_no_borrow(self):
        place=BASE+30000; fill=place+20000
        st=fixture(ct.Capture(),place-2000,place-2000,place-1000)
        a=active(place)
        with ec.primary_scope(st,allowed=True):ec.note_created(a)
        a['signal_id']='replaced'
        a.update(phase='OPEN',opened_ts=fill)
        current=fixture(ct.Capture(),fill-1000,fill-1000,fill-500)
        with ec.primary_scope(current,allowed=True):ec.after_advance(a,True)
        self.assertIsNone(a[ct.KEY]['previous'])
        self.assertNotIn(ct.PENDING,a)
        with patch.dict(os.environ,{ct.FLAG:'false'}):
            b=active(fill,order='MARKET',phase='OPEN')
            with ec.primary_scope(current,allowed=True):ec.note_created(b)
            self.assertNotIn(ct.KEY,b)
            self.assertIn(ct.KEY,ec.copy_receipts(a))

    def test_no_causal_inference_if_bar_not_received(self):
        fill=BASE+30000
        st=fixture(ct.Capture(),fill-1000,fill-1000,fill-500,omit=('APT_USDT','Min15'))
        a=active(fill,order='MARKET',phase='OPEN')
        with ec.primary_scope(st,allowed=True):ec.note_created(a)
        r=a[ct.KEY]['current']['fields']
        self.assertIsNone(r['smt']['received_ts'])
        self.assertEqual(r['smt']['clock_relation'],'UNKNOWN')
        self.assertEqual(r['relative_alpha']['clock_relation'],'UNKNOWN')

    def test_native_scanner_off_on_exact_requests_public_inputs(self):
        from collections import Counter
        from threading import Lock
        import mexc_multi_scanner as sc
        import atlas_roster
        import alfa_runtime as runtime
        import test_alfa_runtime as fx
        snapshots=[];calls=[];now=BASE+30000
        for mode in ('false','true'):
            seen=[];lock=Lock()
            def fetch(url):
                with lock:seen.append(url)
                return fx.fixture(url)
            with patch.dict(os.environ,{},clear=True),patch.object(fx,'SYMBOLS',('BTC_USDT',*SYMS)),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.):
                runtime._paper_environment()
                os.environ.update({ct.FLAG:mode,ec.FLAG:'true','ALFA_ICT_SMT_ENABLED':'true'})
                with atlas_roster.cycle({'universe':{'active_symbols':list(SYMS)}},False):
                    st=sc.run_scan(fetcher=fetch,now_ms=now,primary_profit=True,two_phase=True,apply_locks=False)
                self.assertEqual(st['health']['assets'],12)
                with ec.primary_scope(st,allowed=True):
                    if mode=='true':
                        self.assertIn('APT_USDT',ct._SCOPE.get())
                        c=ct._SCOPE.get()['APT_USDT']
                        self.assertEqual(c['fields']['btc_macro']['ticker_received_ts'],now)
                        self.assertEqual(c['fields']['smt']['received_ts'],now)
                        self.assertEqual(c['fields']['relative_alpha']['received_ts'],now)
                        self.assertTrue(c['rank_members_complete'])
                        self.assertEqual(len(c['rank_members']),12)
                    else:self.assertIsNone(ct._SCOPE.get())
                snapshots.append(st);calls.append(Counter(seen))
        self.assertEqual(calls[0],calls[1])
        self.assertEqual(snapshots[0],snapshots[1])

    def test_native_market_and_limit_fill_exact_book_parity(self):
        import test_alfa_runtime as native
        import mexc_profit_v168 as profit
        import mexc_multi_scanner as sc
        from mexc_pending_priority import diagnostics_scope
        fx=native.TwoRiskSlotsTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        for order in ('MARKET','LIMIT'):
            books=[]
            for mode in ('false','true'):
                with patch.dict(os.environ,{ct.FLAG:mode,ec.FLAG:'true','ALFA_PAPER_TARGET10':'false'}):
                    b=copy.deepcopy(fx.book)
                    if order=='MARKET':
                        c=fx.target10_apt();c['order_type']='MARKET';c.update(tp=c['entry']-2.85*c['risk'],rr=2.85)
                        fx.native_target(c)
                    else:c=fx.floor_candidate('APT_USDT',side=1,order='LIMIT')
                    c['sizing']=profit.size(c,b);self.assertIsNotNone(c['sizing'])
                    place=fx.NOW;k=profit.slot(c['symbol'])
                    with ec.primary_scope(fixture(ct.Capture(),place-1000,place-1000,place-500),allowed=True),diagnostics_scope(True):
                        sc._advance_single_slot(k,'CRYPTO',{'instruments':[copy.deepcopy(c)]},b,now_ms=place,budget=profit.budget(b))
                    a=b[k+'_active']
                    if order=='LIMIT':
                        self.assertEqual(a['phase'],'PENDING_LIMIT')
                        import json
                        b=json.loads(json.dumps(b));a=b[k+'_active'];fill=place+30000
                        row=dict(symbol='APT_USDT',quote_valid=True,quote_ts=fill,tick=a['tick'],bid=a['entry']-.03,ask=a['entry']-.02,candles_1m=[])
                        with ec.primary_scope(fixture(ct.Capture(),fill+1000,fill+1000,fill+2000),allowed=True),diagnostics_scope(True):
                            sc._advance_single_slot(k,'CRYPTO',{'instruments':[row]},b,now_ms=fill,advance_only=True)
                        a=b[k+'_active']
                    self.assertEqual(a['phase'],'OPEN')
                    if mode=='true':
                        r=a.pop(ct.KEY)
                        self.assertEqual(r['fill_ts'],a['opened_ts'])
                    else:self.assertNotIn(ct.KEY,a)
                    self.assertNotIn(ct.PENDING,a)
                    books.append(b)
            self.assertEqual(books[0],books[1])

    def test_failure_independent_and_no_unknown_borrow(self):
        fill=BASE+30000
        with patch.object(ct.Capture,'snapshot',side_effect=RuntimeError('observer only')):
            s=fixture(ct.Capture(),fill-3000,fill-3000,fill-2000)
        a=active(fill,order='MARKET',phase='OPEN')
        with ec.primary_scope(s,allowed=True):ec.note_created(a)
        self.assertEqual(a['entry_context']['status'],'OBSERVED')
        self.assertIsNone(a[ct.KEY]['current'])
        self.assertIsNone(a[ct.KEY]['previous'])

    def test_bar_open_bound_and_unknown_clock(self):
        place=BASE+10000; fill=BASE+120000
        a=active(place)
        with ec.primary_scope(fixture(ct.Capture(),place-1000,place-1000,place-500),allowed=True):ec.note_created(a)
        a.update(phase='OPEN',opened_ts=fill,eval_events=[dict(step='FILL_BAR',ts=fill)])
        with ec.primary_scope(fixture(ct.Capture(),fill-2000,fill-2000,fill-1000),allowed=True):ec.after_advance(a,True)
        self.assertEqual(a[ct.KEY]['causal_cutoff_ts'],fill-60000)
        self.assertEqual(a[ct.KEY]['current']['fields']['smt']['clock_relation'],'AFTER_FILL')

    def test_same_bar_stop_receipt_survives_actual_native_close(self):
        import mexc_multi_scanner as sc
        from mexc_pending_priority import diagnostics_scope
        place=BASE+5000;fill=BASE+120000;now=fill+1000
        a={**active(place),'processed_until_ts':BASE+60000,'expires_ts':place+900000,
           'alpha_limit_strict':True,'label':'APT','cluster_ua':'Крипта','side_ua':'Лонг',
           'setup':'SMC_ORDER_BLOCK','family':'SMC','fee_rate':.0002,'slippage_rate':.0001,
           'sizing':{'risk_usd':4.5},'model_schema':'TEST','v171_runner':False}
        row={'symbol':'APT_USDT','candles_1m':[dict(t=(BASE+60000)//1000,o=.354,h=.355,l=.345,c=.35)],
             'quote_valid':False,'tick':.0001}
        books=[]
        for mode in ('false','true'):
            b={'cm_active':copy.deepcopy(a),'_v167_slots':['cm']}
            with patch.dict(os.environ,{ct.FLAG:mode}):
                with ec.primary_scope(fixture(ct.Capture(),place-100,place-100,place-50),allowed=True):
                    ec.note_created(b['cm_active'])
                with ec.primary_scope(fixture(ct.Capture(),now,now,now+1),allowed=True),diagnostics_scope(True):
                    sc._advance_single_slot('cm','CRYPTO',{'instruments':[copy.deepcopy(row)]},b,now_ms=now,advance_only=True)
            h=b['cm_history'][0]
            self.assertEqual(h['reason'],'STOP')
            if mode=='true':
                r=h.pop(ct.KEY)
                self.assertEqual(r['fill_ts'],fill)
                self.assertEqual(r['causal_cutoff_ts'],fill-60000)
                self.assertEqual(r['previous']['fields']['smt']['clock_relation'],'BEFORE_OR_AT_FILL')
                self.assertEqual(r['current']['fields']['smt']['clock_relation'],'AFTER_FILL')
                self.assertLess(len(__import__('json').dumps(r).encode()),ct.MAX_RECEIPT_BYTES)
            self.assertIsNone(b['cm_active'])
            books.append(b)
        self.assertEqual(books[0],books[1])

    def test_boundary_is_descriptive_and_receipt_immutable(self):
        place=BASE+899000;fill=BASE+901000
        a=active(place)
        with ec.primary_scope(fixture(ct.Capture(),place-500,place-500,place-400),allowed=True):ec.note_created(a)
        a.update(phase='OPEN',opened_ts=fill,eval_events=[dict(step='FILL_QUOTE',ts=fill,observed_at_ms=fill+2000)])
        with ec.primary_scope(fixture(ct.Capture(),fill+500,fill+500,fill+1000),allowed=True):ec.after_advance(a,True)
        r=a[ct.KEY]
        self.assertEqual(r['fill_observed_ts'],fill+2000)
        self.assertFalse(r['previous']['fields']['smt']['same_m15_as_cutoff'])
        self.assertEqual(a['entry_context']['reason'],'M15_BOUNDARY_CHANGED')

    def test_missing_boundary_and_forged_relation_rejected(self):
        fill=BASE+30000
        st=fixture(ct.Capture(),fill-1000,fill-1000,fill-500)
        a=active(fill,order='MARKET',phase='OPEN')
        with ec.primary_scope(st,allowed=True):ec.note_created(a)
        r=a[ct.KEY]
        self.assertIn(ct.KEY,ec.copy_receipts(a))
        good=copy.deepcopy(r)
        for corrupt in (
                lambda x:x['current']['fields']['btc_macro'].update(clock_relation='AFTER_FILL'),
                lambda x:x['current']['fields']['smt'].update(observation_value={'unknown_extra':1}),
                lambda x:x['current'].update(raw_payload='not public'),
                lambda x:x.update(fill_observed_ts=fill-1),
                lambda x:x.update(receipt_recorded_ts='BAD'),
                lambda x:x.update(event_clock='NATIVE_LIMIT_QUOTE')):
            a[ct.KEY]=copy.deepcopy(good)
            corrupt(a[ct.KEY]);self.assertNotIn(ct.KEY,ec.copy_receipts(a))
        broken=fixture(ct.Capture(),fill-1000,fill-1000,fill-500,missing_bars=('APT_USDT','Min15'))
        b=active(fill,order='MARKET',phase='OPEN')
        with ec.primary_scope(broken,allowed=True):ec.note_created(b)
        for key in ('relative_alpha','smt'):
            obs=b[ct.KEY]['current']['fields'][key]
            self.assertIsNone(obs['m15_close_ts'])
            self.assertEqual(obs['expected_m15_close_ts'],BASE)
            self.assertIsNone(obs['received_ts'])
        cap=ct.Capture()
        self.assertEqual(cap._bars_clock('APT_USDT','Min15',[],fill),(None,None,None))
        self.assertEqual(cap._bars_clock('APT_USDT','Min15',bars(ec.M15,fill-ec.M15),fill),(None,None,None))

if __name__=='__main__':unittest.main()
