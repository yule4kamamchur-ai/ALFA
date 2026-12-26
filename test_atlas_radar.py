import unittest
from copy import deepcopy
from types import SimpleNamespace as Bar
from atlas_opportunities import CRYPTO, M, depth_queue, detect, shortlist, observe

NOW = 1798106400000//3600000*3600000 + 5*M


class Radar(unittest.TestCase):
    def test_rank_by_turnover_excludes_stale_wide_and_missing_specs(self):
        symbols = sorted(CRYPTO)[:31]
        quotes = {s:dict(timestamp=NOW,bid1=100,ask1=100.01,amount24=i)
                  for i,s in enumerate(symbols)}
        quotes[symbols[30]]['timestamp'] -= 10001
        quotes[symbols[29]]['ask1'] = 101
        quotes[symbols[28]]['amount24'] = 'NaN'
        for s in ('SPY_USDT','XAU_USDT','NVIDIA_USDT'):
            quotes[s] = dict(quotes[symbols[1]],amount24=1000000)
        specs = dict(quotes)
        del specs[symbols[27]]
        self.assertEqual(shortlist(quotes,specs,NOW),symbols[26:1:-1])

    def test_same_requests_fresh_tape_last(self):
        rows = [dict(symbol=s,quote_valid=True,analysis_fresh=True) for s in 'ABC']
        rows[0]['status']='READY'
        flow = dict.fromkeys('AB',dict(trade_ts=NOW-1,trade_received_ts=NOW))
        self.assertEqual(depth_queue(list('ABC'),flow,rows,NOW),list('CBA'))

    def fixture(self,limit):
        def seq(step,n):
            end = NOW//(step*M)*step*M
            return [Bar(ts=end-(n-i)*step*M,open=100.,close=100.,low=99.90,high=100.10)
                    for i in range(n)]
        m,f,q,h = seq(1,15),seq(5,30),seq(15,96),seq(60,48)
        for b in f:
            b.low=99.87
        h[-5].close = 99
        q[-4].close = 99.95
        q[-20].high = 101.30
        m[-2].high = 100.01
        for b in m[-6:]:
            b.low=99.99
        ask=100.11 if limit else 100.04
        m[-1].close=m[-1].high=ask
        return dict(symbol='ABC_USDT',quote_ts=NOW,bid=ask-.01,ask=ask,tick=.01),[m,f,q,h]

    def test_routes_and_causality(self):
        spec = dict(min_stop_pct=.005,max_stop_pct=.02)
        for limit in (False,True):
            base, series = self.fixture(limit)
            row, = detect(base,series,NOW,(),spec)
            self.assertEqual(row['order_type'],'LIMIT' if limit else 'MARKET')
            self.assertGreaterEqual(row['rr'],2)
            self.assertFalse(row['reachable'])
            self.assertTrue(row['alpha_limit_strict'])
            self.assertEqual(detect(base,series,NOW,(row['signal_id'],),spec),[])
            series[0].append(Bar(ts=NOW))
            self.assertEqual(detect(base,series,NOW,(),spec),[row])
            del series[1][-3]
            self.assertEqual(detect(base,series,NOW,(),spec),[])

    def test_breakout_needs_retest_after_close(self):
        base, series = self.fixture(False)
        m,f,q,h = series
        for b in q[-9:-1]:
            b.high=100.
        q[-1].close=100.04
        spec = dict(min_stop_pct=.005,max_stop_pct=.02)
        self.assertIn('M15_BREAK_RETEST',[c['model'] for c in detect(base,series,NOW,(),spec)])
        h[-5].close=100
        for b in m[-5:]:
            b.low=100.035
        self.assertEqual(detect(base,series,NOW,(),spec),[])

    def test_quote_movement_never_rewrites_entry(self):
        r = dict(symbol='A',bid=10,ask=11,liquidation_mark=dict(bid=10,ask=11))
        flow = {'A':dict(best_bid=11,best_ask=12)}
        original = deepcopy((r,flow))
        report = observe({}, {}, [r], {}, flow, [r], NOW)
        self.assertEqual(report['inputs']['A']['bbo'],'BBO_MOVED')
        self.assertEqual(original,(r,flow))


class PrimaryScheduling(unittest.TestCase):
    def test_control_first_with_identical_transaction(self):
        import os
        import time
        from unittest.mock import patch
        import alfa_runtime
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as parallel
        import mexc_profit_v168 as primary
        from test_alfa_runtime import fixture
        observations = []
        native = primary.transfer_rows

        def capture(books,ledger):
            observations.append(set(books))
            return native(books,ledger)

        with patch.dict(os.environ), patch.object(time,'time',return_value=NOW/1000), \
                patch.object(time,'time_ns',return_value=NOW*1000000), \
                patch.object(primary,'transfer_rows',capture):
            alfa_runtime._paper_environment()
            state = sc.run_scan(fetcher=fixture,now_ms=NOW,primary_profit=True)
            inputs = state.pop('_v164_inputs')
            flow = state.pop('_v164_flow')
            def cycle(allow):
                book = {}
                result = parallel.update(sc,book,deepcopy(state),deepcopy(inputs),deepcopy(flow),
                                         primary_profit=True,allow_new_primary=allow,
                                         opposing_zone=True,jit_depth_fetcher=fixture)
                self.assertNotIn('error',result['accounts'][primary.PROFILE])
                return result,book
            ordinary = cycle(None)
            priority = cycle(True)
            self.assertEqual(priority,ordinary)
            self.assertEqual(observations[1],{'ST_M15_CONTROL'})
            self.assertGreater(len(observations[0]),1)
