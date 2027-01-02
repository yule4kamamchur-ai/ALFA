"""Native entry-context telemetry: causal timestamp, immutable fill/placement, no policy changes."""
import copy
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import alfa_entry_context as ec
import mexc_multi_scanner as sc
import test_limit_expiry_boundary as expiry

BASE = 1800000000000  # exact M15 and H1 boundary
SYMBOL = 'APT_USDT'

def bars(step, now, n=16):
    end=now//step*step
    return [SimpleNamespace(ts=end-(n-i)*step,open=100.,high=101.,low=99.,close=100.) for i in range(n)]

def scan(asof, *, macro='BEARISH', timestamp=True, label='LEADER', smt=True):
    b15,b60=bars(900000,asof),bars(3600000,asof)
    data={(SYMBOL,'Min15'):bars(900000,asof),('BTC_USDT','Min15'):b15,('BTC_USDT','Min60'):b60}
    ticker={'_observed_ts':asof-1000}
    if timestamp:ticker['timestamp']=asof-1000
    state={'updated_ts':asof+1000,'instruments':[dict(symbol=SYMBOL,tick=.001,analysis_fresh=True,
            relative_alpha=dict(available=True,label=label,absolute_label='NEUTRAL',cross_rank=1))],
           'btc_macro':dict(state=macro,side={'BULLISH':1,'BEARISH':-1,'NEUTRAL':0}.get(macro,0))}
    ec.remember_scan(state,data,ticker,asof,True,smt)
    return state

def active(ts, *, order='LIMIT', phase='PENDING_LIMIT', side=1):
    return dict(symbol=SYMBOL,side=side,order_type=order,phase=phase,opened_ts=ts if phase=='OPEN' else None,
                placed_ts=ts,alpha_profile='V168_PROFIT_5_7',signal_id='signal-1',trade_id='signal-1',
                entry=.3531,stop=.3459,risk=.0072,tp=.3678,tick=.0001,peak_r=0.,quality='OBSERVED_M1')

class EntryContextTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{ec.FLAG:'true'});self.env.start();self.addCleanup(self.env.stop)
    def test_ordinary_workflow_owner_on_with_explicit_false_rollback(self):
        from pathlib import Path
        workflow = (Path(__file__).resolve().parent / '.github/workflows/alfa-paper.yml').read_text()
        mapping = "ALFA_ENTRY_CONTEXT_TELEMETRY_ENABLED: ${{ vars.ALFA_ENTRY_CONTEXT_TELEMETRY_ENABLED != 'false' }}"
        self.assertEqual(workflow.count(mapping), 1)
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(ec.enabled())
        with patch.dict(os.environ, {ec.FLAG: 'false'}):
            self.assertFalse(ec.enabled())
        with patch.dict(os.environ, {ec.FLAG: 'true'}):
            self.assertTrue(ec.enabled())

    def test_market_exact_event_and_provenance(self):
        ts=BASE+30000;state=scan(ts-2000);a=active(ts,order='MARKET',phase='OPEN')
        with ec.primary_scope(state,allowed=True):ec.note_created(a)
        r=a['entry_context']
        self.assertEqual((r['version'],r['event_kind'],r['entry_context_timestamp'],r['opened_ts']),
                         (ec.VERSION,'FILL',ts,ts))
        self.assertEqual((r['btc_macro_at_entry'],r['btc_alignment_at_entry'],r['is_leader'],r['smt_status'],r['smt_aligned']),
                         ('BEARISH','AGAINST',True,'NO_SIGNAL',False))
        self.assertEqual(r['status'],'OBSERVED')
        self.assertEqual(r['source']['btc_macro']['known_ms'],ts-3000)
        self.assertEqual(r['source']['btc_macro']['age_ms'],3000)
        self.assertEqual(r['source']['relative_alpha']['known_ms'],BASE)
        self.assertNotIn('placement_context',a)
        self.assertEqual(json.loads(json.dumps(r,allow_nan=False)),r)
    def test_limit_separates_pending_and_fill_context_no_future(self):
        place=BASE+30000; fill=place+20000
        a=active(place); state=scan(place-1000,macro='BULLISH',label='LAGGARD')
        with ec.primary_scope(state,allowed=True):ec.note_created(a)
        saved=copy.deepcopy(a['placement_context'])
        self.assertNotIn('entry_context',a)
        # Current scan arrived after actual historical fill: cannot overwrite.
        a=json.loads(json.dumps(a));a.update(phase='OPEN',opened_ts=fill)
        a['eval_events']=[{'step':'FILL_BAR','ts':fill,'observed_at_ms':fill+1000}]
        future=scan(fill+5000,macro='BEARISH',label='LEADER')
        with ec.primary_scope(future,allowed=True):ec.after_advance(a,True)
        self.assertEqual(a['placement_context'],saved)
        r=a['entry_context'];self.assertEqual(r['entry_context_timestamp'],fill)
        self.assertEqual(r['btc_macro_at_entry'],'BULLISH')
        self.assertEqual(r['relative_label'],'LAGGARD')
        self.assertEqual(r['event_clock'],'NATIVE_LIMIT_BAR_CLOSE')
        self.assertLess(r['source']['btc_macro']['asof_ms'],fill)
        self.assertNotIn(ec.PENDING_KEY,a)
        # Persisted receipt never changes with fresh/future snapshots, even after restart.
        frozen=json.loads(json.dumps(r));fresh=scan(fill+10000)
        with ec.primary_scope(fresh,allowed=True):ec.after_advance(a,False);ec.after_advance(a,True)
        self.assertEqual(a['entry_context'],frozen)
        self.assertEqual(ec.copy_receipts(a)['entry_context'],frozen)
    def test_limit_quote_uses_current_causal_scan_if_available(self):
        place=BASE+10000;fill=place+30000;a=active(place)
        with ec.primary_scope(scan(place-1000,macro='BULLISH'),allowed=True):ec.note_created(a)
        a.update(phase='OPEN',opened_ts=fill,eval_events=[dict(step='FILL_QUOTE',ts=fill)])
        with ec.primary_scope(scan(fill,macro='BEARISH'),allowed=True):ec.after_advance(a,True)
        self.assertEqual(a['entry_context']['btc_macro_at_entry'],'BEARISH')
        self.assertEqual(a['entry_context']['event_clock'],'NATIVE_LIMIT_QUOTE')
        self.assertEqual(a['entry_context']['source']['btc_macro']['asof_ms'],fill)
    def test_unknown_without_causal_sample_and_timestamp_missing(self):
        ts=BASE+120000;a=active(ts,order='MARKET',phase='OPEN')
        with ec.primary_scope(scan(ts+1000),allowed=True):ec.note_created(a)
        r=a['entry_context'];self.assertEqual(r['status'],'UNKNOWN')
        self.assertEqual(r['reason'],'NO_CAUSAL_SNAPSHOT')
        self.assertTrue(all(v['known_ms'] is None for v in r['source'].values()))
        b=active(ts,order='MARKET',phase='OPEN')
        with ec.primary_scope(scan(ts-1000,timestamp=False),allowed=True):ec.note_created(b)
        self.assertEqual(b['entry_context']['btc_macro_at_entry'],'UNKNOWN')
        self.assertEqual(b['entry_context']['source']['btc_macro']['reason'],'MISSING_BTC_TICKER_TIMESTAMP')
        self.assertEqual(b['entry_context']['status'],'PARTIAL')
    def test_staleness_and_timeframe_boundary(self):
        place=BASE+30000; a=active(place)
        with ec.primary_scope(scan(place-2000),allowed=True):ec.note_created(a)
        fill=place+121000;a.update(phase='OPEN',opened_ts=fill)
        with ec.primary_scope(scan(fill+1000),allowed=True):ec.after_advance(a,True)
        self.assertEqual(a['entry_context']['status'],'UNKNOWN')
        self.assertEqual(a['entry_context']['reason'],'STALE_OR_FUTURE_SOURCE')
        place=BASE+899000;b=active(place)
        with ec.primary_scope(scan(place-1000),allowed=True):ec.note_created(b)
        fill=BASE+900000;b.update(phase='OPEN',opened_ts=fill)
        with ec.primary_scope(scan(fill+1000),allowed=True):ec.after_advance(b,True)
        self.assertEqual(b['entry_context']['status'],'UNKNOWN')
        self.assertEqual(b['entry_context']['source']['relative_alpha']['reason'],'M15_BOUNDARY_CHANGED')
    def test_off_private_scope_and_no_historical_backfill(self):
        ts=BASE+10000;state=scan(ts-1000);a=active(ts,order='MARKET',phase='OPEN');raw=copy.deepcopy(a)
        with ec.primary_scope(state,allowed=False):ec.note_created(a)
        with patch.dict(os.environ,{ec.FLAG:'false'}),ec.primary_scope(state,allowed=True):ec.note_created(a)
        with ec.primary_scope(state,allowed=True):ec.after_advance(a,False)
        self.assertEqual(a,raw)
    def test_native_bar_fill_same_bar_stop_metadata_frozen_and_economics_equal(self):
        # Exact _advance_single_slot real lifecycle call, not a synthetic fill.
        place=BASE+10000;fill=BASE+60000;now=fill+1000
        a=active(place);a= {**a, 'processed_until_ts':place,'expires_ts':place+900000,
                'alpha_limit_strict':True,'label':'APT','cluster_ua':'Крипта','side_ua':'Лонг',
                'setup':'SMC_ORDER_BLOCK','family':'SMC','fee_rate':.0002,'slippage_rate':.0001,
                'sizing':{'risk_usd':4.5},'model_schema':'TEST','v171_runner':False}
        # Use one full bar after placement so SL ambiguity is conservative.
        place=BASE+1000;fill=BASE+120000;now=fill+1000
        a.update(placed_ts=place,processed_until_ts=BASE+60000,expires_ts=place+900000)
        row={'symbol':SYMBOL,'candles_1m':[dict(t=(BASE+60000)//1000,o=.354,h=.355,l=.345,c=.35)],
             'quote_valid':False,'tick':.0001}
        b0={'cm_active':copy.deepcopy(a),'_v167_slots':['cm']}
        b1=copy.deepcopy(b0)
        # Last pending observation must be causal to closed fill candle, not current ticker.
        b1['cm_active'][ec.PENDING_KEY]=None
        with ec.primary_scope(scan(BASE+85000),allowed=True):ec.after_advance(b1['cm_active'],False)
        with ec.primary_scope(scan(now,macro='BULLISH'),allowed=True):
            sc._advance_single_slot('cm','CRYPTO',{'instruments':[copy.deepcopy(row)]},b1,now_ms=now,advance_only=True)
        sc._advance_single_slot('cm','CRYPTO',{'instruments':[copy.deepcopy(row)]},b0,now_ms=now,advance_only=True)
        h=b1['cm_history'][0];r=h.pop('entry_context')
        self.assertEqual((r['entry_context_timestamp'],r['btc_macro_at_entry']), (fill,'BEARISH'))
        self.assertEqual(h['reason'],'STOP');self.assertEqual(h,b0['cm_history'][0])
        self.assertEqual(b1['cm_daily'],b0['cm_daily'])
        self.assertIsNone(b1['cm_active'])
    def test_real_native_market_admission_on_off_equal(self):
        import test_alfa_runtime as fixture
        import mexc_profit_v168 as profit
        fx=fixture.TwoRiskSlotsTests(methodName='runTest');fx.setUp()
        self.addCleanup(fx.doCleanups)
        # Same funded fixture used by the existing native economics tests.
        c=fx.target10_apt();c['order_type']='MARKET';c.update(tp=c['entry']-2.85*c['risk'],rr=2.85)
        fx.native_target(c);c['sizing']=profit.size(c,fx.book)
        self.assertIsNotNone(c['sizing'])
        books=[]
        for mode in ('false','true'):
            b=copy.deepcopy(fx.book);pick=copy.deepcopy(c)
            with patch.dict(os.environ,{ec.FLAG:mode,'ALFA_PAPER_TARGET10':'false'}):
                state=scan(fx.NOW,macro='BEARISH')
                with ec.primary_scope(state,allowed=True):
                    sc._advance_single_slot(profit.slot(c['symbol']),'CRYPTO',{'instruments':[pick]},b,
                        now_ms=fx.NOW,budget=profit.budget(b))
            a=b[profit.slot(c['symbol'])+'_active'];self.assertEqual(a['phase'],'OPEN')
            if mode=='true':
                rec=a.pop('entry_context')
                self.assertEqual(rec['entry_context_timestamp'],a['opened_ts'])
                self.assertEqual(rec['event_clock'],'NATIVE_MARKET_ADMISSION')
                self.assertEqual(rec['btc_alignment_at_entry'],'WITH')
            else:self.assertNotIn('entry_context',a)
            books.append(b)
        self.assertEqual(books[0],books[1])

    def test_real_native_limit_quote_admission_and_fill(self):
        import test_alfa_runtime as fixture
        import mexc_profit_v168 as profit
        from mexc_pending_priority import diagnostics_scope
        fx=fixture.TwoRiskSlotsTests(methodName='runTest');fx.setUp()
        self.addCleanup(fx.doCleanups)
        c=fx.floor_candidate(SYMBOL,side=1,order='LIMIT')
        c['sizing']=profit.size(c,fx.book);self.assertIsNotNone(c['sizing'])
        place=fx.NOW;k=profit.slot(SYMBOL);b=copy.deepcopy(fx.book)
        with ec.primary_scope(scan(place,macro='BULLISH'),allowed=True),diagnostics_scope(True):
            sc._advance_single_slot(k,'CRYPTO',{'instruments':[copy.deepcopy(c)]},b,now_ms=place,budget=profit.budget(b))
        a=b[k+'_active'];self.assertEqual(a['phase'],'PENDING_LIMIT')
        self.assertEqual(a['placement_context']['btc_alignment_at_entry'],'WITH')
        self.assertNotIn('entry_context',a)
        # Persisted pending state survives a process/restart round trip.
        b=json.loads(json.dumps(b));a=b[k+'_active'];fill=place+30000
        row=dict(symbol=SYMBOL,quote_valid=True,quote_ts=fill,tick=a['tick'],bid=a['entry']-.03,
                 ask=a['entry']-.02,candles_1m=[])
        with ec.primary_scope(scan(fill,macro='BEARISH'),allowed=True),diagnostics_scope(True):
            sc._advance_single_slot(k,'CRYPTO',{'instruments':[row]},b,now_ms=fill,advance_only=True)
        a=b[k+'_active'];self.assertEqual(a['phase'],'OPEN');self.assertEqual(a['opened_ts'],fill)
        self.assertEqual(a['entry_context']['btc_alignment_at_entry'],'AGAINST')
        self.assertEqual(a['entry_context']['event_clock'],'NATIVE_LIMIT_QUOTE')
        self.assertEqual(a['placement_context']['btc_alignment_at_entry'],'WITH')

    def test_full_native_scanner_same_fetches_and_public_inputs(self):
        from collections import Counter
        from threading import Lock
        import test_alfa_runtime as fixture
        import alfa_runtime as runtime
        totals=[];snapshots=[];now=BASE+30000
        for mode in ('false','true'):
            calls=[];lock=Lock()
            def fetch(url):
                with lock:calls.append(url)
                return fixture.fixture(url)
            with patch.dict(os.environ,{},clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.):
                runtime._paper_environment();os.environ[ec.FLAG]=mode
                os.environ['ALFA_ICT_SMT_ENABLED']='true'
                state=sc.run_scan(fetcher=fetch,now_ms=now,primary_profit=True,two_phase=True,apply_locks=False)
                if mode=='true':
                    cached=ec._SCAN.get();self.assertIs(cached[0],state)
                    self.assertIn(SYMBOL,cached[1]);self.assertEqual(cached[1][SYMBOL]['fields']['btc_macro']['source']['known_ms'],now)
                else:self.assertIsNone(ec._SCAN.get())
                # No ephemeral input or raw observer context in public state.
                self.assertNotIn('_entry_context_scan',state)
                with ec.primary_scope(state,allowed=True):pass
                self.assertIsNone(ec._SCAN.get())
                totals.append(Counter(calls));snapshots.append(state)
        self.assertEqual(totals[0],totals[1])
        self.assertTrue(totals[0])
        self.assertEqual(snapshots[0],snapshots[1])

    def test_invalid_pending_and_rollback_receipts(self):
        place=BASE+10000;fill=place+20000;a=active(place)
        with ec.primary_scope(scan(place-1000),allowed=True):ec.note_created(a)
        saved=copy.deepcopy(a['placement_context'])
        a[ec.PENDING_KEY]['asof_ms']='bad'
        with ec.primary_scope(scan(place+1000),allowed=True):ec.after_advance(a,False)
        self.assertEqual(a[ec.PENDING_KEY]['asof_ms'],place+1000)
        a.update(phase='OPEN',opened_ts=fill)
        with ec.primary_scope(scan(fill+1000),allowed=True):ec.after_advance(a,True)
        receipt=copy.deepcopy(a['entry_context'])
        with patch.dict(os.environ,{ec.FLAG:'false'}):
            self.assertEqual(ec.copy_receipts(a),{'placement_context':saved,'entry_context':receipt})
        a['entry_context']['symbol']='OTHER_USDT'
        self.assertEqual(ec.copy_receipts(a),{'placement_context':saved})
        a['entry_context']=receipt;a['entry_context']['source']['btc_macro']['age_ms']=float('nan')
        self.assertEqual(ec.copy_receipts(a),{'placement_context':saved})

        # A malformed/replaced pending record cannot borrow the old order's
        # causal snapshot even when symbol, side and timestamps still match.
        other=active(place)
        with ec.primary_scope(scan(place-1000),allowed=True):ec.note_created(other)
        other.update(signal_id='replacement',trade_id='replacement',phase='OPEN',opened_ts=fill)
        with ec.primary_scope(scan(fill+1000),allowed=True):ec.after_advance(other,True)
        self.assertEqual(other['entry_context']['reason'],'NO_CAUSAL_SNAPSHOT')

    def test_observer_failure_never_raises_or_changes_trade_fields(self):
        ts=BASE+10000;a=active(ts,order='MARKET',phase='OPEN');before=copy.deepcopy(a)
        with ec.primary_scope(scan(ts-1000),allowed=True),patch.object(ec,'_receipt',side_effect=RuntimeError('fixture observer failure')):
            ec.note_created(a)
        rec=a.pop('entry_context');self.assertEqual(rec['reason'],'OBSERVER_ERROR')
        self.assertEqual(a,before)

if __name__=='__main__':
    unittest.main()

