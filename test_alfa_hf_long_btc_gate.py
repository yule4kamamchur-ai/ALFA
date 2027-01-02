"""Causal HF PAPER BTC gate regression; all fixtures offline."""
import copy
import os
import unittest
from unittest.mock import patch
import alfa_entry_context as ec
import alfa_hf_long_btc_gate as gate
import alfa_high_freq_paper as hf
import alfa_clean_profile as clean
import mexc_profit_v168 as profit
import mexc_lifecycle as lifecycle
from test_alfa_entry_context import BASE,SYMBOL,active,bars,scan

class HfLongBtcGate(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{gate.FLAG:'true',ec.FLAG:'false',
            hf.FLAG:'true','ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_TARGET10':'false'})
        env.start();self.addCleanup(env.stop)
        s=clean.cycle(True);s.__enter__();self.addCleanup(s.__exit__,None,None,None)
        s=hf.cycle(True);s.__enter__();self.addCleanup(s.__exit__,None,None,None)
        self.ts=BASE+30000

    def test_owner_workflow_default_on_and_explicit_rollback(self):
        from pathlib import Path
        mapping="ALFA_HF_BLOCK_LONG_BTC_DOWN: ${{ vars.ALFA_HF_BLOCK_LONG_BTC_DOWN != 'false' }}"
        self.assertEqual((Path(__file__).resolve().parent/'.github/workflows/alfa-paper.yml').read_text().count(mapping),1)

    def candidate(self,side=1):
        c=dict(symbol=SYMBOL,side=side,entry=100.,stop=100.-side*.8,
               order_type='MARKET',signal_id='hf',signal_event_key='hf-event',tick=.01)
        hf.issue(c,100.-side*.7,BASE-900000,.1,100.-side*.5,self.ts)
        self.assertTrue(hf.registered(c))
        return c

    def observe(self,c=None,**kwargs):
        s=scan(self.ts-1000,**kwargs)
        with ec.primary_scope(s,allowed=True):
            return gate.check(c if c is not None else self.candidate(),self.ts)

    def test_bearish_nonleader_long_block(self):
        d=self.observe(label='NEUTRAL')
        self.assertEqual((d['reason'],d['status'],d['smt']), (gate.REASON,'BLOCK','NO_SIGNAL'))
        self.assertEqual(d['source']['btc_macro']['known_ms'],self.ts-2000)

    def test_rank_leader_exempt_absolute_neutral(self):
        d=self.observe(label='LEADER')
        self.assertEqual((d['status'],d['leader'],d['reason']),('EXEMPT',True,None))

    def test_real_bullish_smt_exempt(self):
        asof=self.ts-1000; alt=bars(900000,asof); btc=bars(900000,asof)
        btc[-1].low=98.
        row=dict(symbol=SYMBOL,tick=.01,analysis_fresh=True,
                 relative_alpha=dict(available=True,label='NEUTRAL',absolute_label='NEUTRAL',cross_rank=5))
        s=dict(updated_ts=self.ts,instruments=[row],btc_macro=dict(state='BEARISH',side=-1))
        data={(SYMBOL,'Min15'):alt,('BTC_USDT','Min15'):btc,('BTC_USDT','Min60'):bars(3600000,asof)}
        ec.remember_scan(s,data,dict(timestamp=asof-1000,_observed_ts=asof-1000),asof,True,True)
        with ec.primary_scope(s,allowed=True):
            d=gate.check(self.candidate(),self.ts)
        self.assertEqual((d['status'],d['bullish_smt'],d['reason']),('EXEMPT',True,None))

    def test_short_off_old_scope_and_flat_unchanged(self):
        self.assertIsNone(self.observe(self.candidate(-1),label='NEUTRAL'))
        for m in ('NEUTRAL','BULLISH'):
            self.assertEqual(self.observe(label='NEUTRAL',macro=m)['status'],'ALLOW')
        with patch.dict(os.environ,{gate.FLAG:'false'}):
            self.assertIsNone(self.observe(label='NEUTRAL'))
        c=self.candidate();c.pop(hf.KEY)
        self.assertIsNone(self.observe(c,label='NEUTRAL'))
        state=scan(self.ts-1000,label='NEUTRAL')
        with ec.primary_scope(state,allowed=False):
            self.assertIsNone(gate.check(self.candidate(),self.ts))

    def test_unknown_stale_future_btc_not_bearish(self):
        self.assertEqual(self.observe(label='NEUTRAL',timestamp=False)['status'],'UNKNOWN')
        for age in (61000,-1000):
            s=scan(self.ts-age,label='NEUTRAL')
            with ec.primary_scope(s,allowed=True):
                self.assertEqual(gate.check(self.candidate(),self.ts)['status'],'UNKNOWN')

    def test_stale_exemption_not_reused_and_telemetry_independent(self):
        s=scan(self.ts-1000,label='LEADER')
        # Corrupt the source boundary only; BTC remains confirmed.
        ec._SCAN.get()[1][SYMBOL]['fields']['relative_alpha']['source']['m15_closed_ms']=BASE-900000
        with ec.primary_scope(s,allowed=True):
            c=self.candidate();d=gate.check(c,self.ts)
            self.assertEqual((d['leader'],d['reason']), (None,gate.REASON))
            a=active(self.ts,order='MARKET',phase='OPEN');before=copy.deepcopy(a)
            ec.note_created(a)
            self.assertEqual(a,before) # telemetry rollback, gate still active

    def test_ranked_native_admission_blocks_before_size_or_jit(self):
        c=self.candidate();c['v167_route']='SMC_ORDER_BLOCK'
        s=scan(self.ts-1000,label='NEUTRAL')
        reasons={};diag={};book={}
        with ec.primary_scope(s,allowed=True),patch.object(profit,'ranked_candidates',return_value=[c]),patch.object(profit,'entry_quiet_hours',return_value=False),patch.object(profit,'size',side_effect=AssertionError('blocked before sizing')):
            self.assertEqual(profit.admit_ranked(None,book,[c],self.ts,diag,{},final_rejections=reasons),[])
        self.assertEqual(reasons[id(c)],gate.REASON)
        self.assertEqual(diag[SYMBOL]['hf_long_btc_gate']['counts'],{'BLOCK':1})
        self.assertEqual(book,{})

    def pending(self):
        a=active(BASE+1000)
        a.update(initial_stop=a['stop'],processed_until_ts=BASE+60000,expires_ts=BASE+900000,
                 stop_effective_ts=BASE+1000,alpha_limit_strict=True,v171_runner=False)
        s=scan(BASE+1000,macro='BULLISH',label='NEUTRAL')
        with ec.primary_scope(s,allowed=True):
            gate.note_created(a,gate.observe(a,BASE+1000))
        return a

    def test_native_new_pending_bar_veto_and_old_pending_fills(self):
        for new in (True,False):
            for carry in (False,True):
                a=self.pending()
                if not new:a.pop(gate.PENDING)
                if carry:a['v1713_policy']='TEST'
                # Prior causal scan before the bar opened, not current future.
                s=scan(BASE+59000,label='NEUTRAL')
                row=dict(symbol=SYMBOL,candles_1m=[dict(t=(BASE+60000)//1000,o=.354,h=.355,l=.352,c=.353)],
                         quote_valid=False,tick=.0001)
                with ec.primary_scope(s,allowed=True),gate.pending_scope(a):
                    r=lifecycle.advance(a,row,BASE+121000,round_price=lambda v,t:v)
                if new:
                    self.assertEqual(r['reason'],gate.LIMIT_REASON);self.assertIsNone(a['opened_ts'])
                else:
                    self.assertIsNone(r);self.assertEqual(a['phase'],'OPEN')

    def test_new_pending_quote_veto_and_rollback(self):
        for mode in ('true','false'):
            a=self.pending();s=scan(BASE+69000,label='NEUTRAL')
            row=dict(symbol=SYMBOL,candles_1m=[],quote_valid=True,quote_ts=BASE+70000,
                     tick=.0001,bid=.3528,ask=.3529)
            with ec.primary_scope(s,allowed=True),patch.dict(os.environ,{gate.FLAG:mode}),gate.pending_scope(a):
                r=lifecycle.advance(a,row,BASE+71000,round_price=lambda v,t:v)
            if mode=='true':
                self.assertEqual(r['reason'],gate.LIMIT_REASON);self.assertIsNone(a['opened_ts'])
            else:
                self.assertIsNone(r);self.assertEqual(a['phase'],'OPEN')

    def test_future_context_cannot_cancel_historical_bar_fill(self):
        a=self.pending()
        s=scan(BASE+121000,label='NEUTRAL')
        row=dict(symbol=SYMBOL,candles_1m=[dict(t=(BASE+60000)//1000,o=.354,h=.355,l=.352,c=.353)],
                 quote_valid=False,tick=.0001)
        with ec.primary_scope(s,allowed=True),gate.pending_scope(a):
            r=lifecycle.advance(a,row,BASE+121000,round_price=lambda v,t:v)
        self.assertIsNone(r);self.assertEqual(a['phase'],'OPEN')
        self.assertEqual(a[gate.KEY]['btc_macro'],'BULLISH')

    def test_open_short_is_never_mutated_by_gate(self):
        a=active(self.ts,order='MARKET',phase='OPEN',side=-1)
        saved=copy.deepcopy(a);s=scan(self.ts-1000,label='NEUTRAL')
        with ec.primary_scope(s,allowed=True),gate.pending_scope(a):
            self.assertIsNone(gate.before_fill(a,self.ts));gate.after_advance(a)
        self.assertEqual(a,saved)

    def test_actual_native_slot_records_unfilled_not_trade_and_private_cache_removed(self):
        import mexc_multi_scanner as sc
        a=self.pending()
        s=scan(BASE+59000,label='NEUTRAL')
        row=dict(symbol=SYMBOL,candles_1m=[dict(t=(BASE+60000)//1000,o=.354,h=.355,l=.352,c=.353)],
                 quote_valid=False,tick=.0001)
        b={'cm_active':a,'_v167_slots':['cm']}
        with ec.primary_scope(s,allowed=True):
            sc._advance_single_slot('cm','CRYPTO',{'instruments':[row]},b,now_ms=BASE+121000,advance_only=True)
        self.assertIsNone(b['cm_active'])
        self.assertFalse(b.get('cm_history'))
        h=b['cm_unfilled'][0]
        self.assertEqual((h['reason'],h[gate.KEY]['status']), (gate.LIMIT_REASON,'BLOCK'))
        self.assertNotIn(gate.PENDING,h)
        self.assertEqual(b['cm_daily']['trades'],0)

    def test_full_generated_scanner_exchange_requests_unchanged(self):
        from collections import Counter
        from threading import Lock
        import test_alfa_runtime as fixture
        import alfa_runtime as runtime
        import mexc_multi_scanner as sc
        results=[]
        for mode in ('false','true'):
            calls=[];lock=Lock()
            def fetch(url):
                with lock:calls.append(url)
                return fixture.fixture(url)
            with patch.dict(os.environ,{},clear=True),patch('time.time',return_value=self.ts/1000),patch('time.time_ns',return_value=self.ts*1000000),patch('time.monotonic',return_value=1.):
                runtime._paper_environment()
                os.environ.update({ec.FLAG:'false',gate.FLAG:mode})
                state=sc.run_scan(fetcher=fetch,now_ms=self.ts,primary_profit=True,two_phase=True,apply_locks=False)
                if mode=='true':self.assertIs(ec._SCAN.get()[0],state)
                else:self.assertIsNone(ec._SCAN.get())
                with ec.primary_scope(state,allowed=True):pass
                results.append((Counter(calls),state))
        self.assertEqual(results[0],results[1])
        self.assertTrue(results[0][0])
