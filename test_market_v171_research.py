"""Tests for isolated OFF-by-default prospective MARKET V171 research observer."""
import os
import unittest
from unittest import mock
import alfa_market_v171_research as res

def patch_env(value):
    return mock.patch.dict(os.environ, {'ALFA_MARKET_V171_RESEARCH':value})


class TestMarketV171Research(unittest.TestCase):
    def _cand(self, side=1, route='ST_M15_CONTROL', ev='SOL_USDT:1:EVENT:100', order_type='MARKET'):
        return {
            'symbol': 'SOL_USDT',
            'side': side,
            'v167_route': route,
            'order_type': order_type,
            'signal_event_key': ev,
            'entry': 100.0,
            'stop': 98.0 if side == 1 else 102.0,
            'tp': 104.0 if side == 1 else 96.0,
        }

    def test_off_by_default_no_side_effects(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ALFA_MARKET_V171_RESEARCH', None)
            self.assertFalse(res.enabled())
            book = {}
            self.assertFalse(res.observe_rejected_market(book, self._cand(), 1000, reason='V171_NONPREF_MARKET_NEEDS_PROOF'))
            self.assertEqual(book, {})
            self.assertEqual(res.resolve_closed_bar(book, 'SOL_USDT', 2000, 105.0, 99.0, 104.0), 0)
    def test_env_cannot_activate_and_proxy_not_paper_profit(self):
        for value in ('true','1','on','false'):
            with patch_env(value):
                self.assertFalse(res.enabled())
                book={}
                self.assertFalse(res.observe_rejected_market(book,self._cand(),1000,reason='X'))
                self.assertEqual(res.resolve_closed_bar(book,'SOL_USDT',2000,105.,99.,104.),0)
                self.assertEqual(book,{})
        book={}
        self.assertTrue(res.observe_rejected_market(book,self._cand(),1000,reason='X',force_enable=True))
        self.assertEqual(res.resolve_closed_bar(book,'SOL_USDT',2000,105.,99.,104.,force_enable=True),1)
        rec=book[res.KEY]['closed'][0]
        self.assertIsNone(rec['net_r'])
        self.assertEqual(rec['execution_status'],'UNVERIFIED')
        self.assertEqual(rec['evidence_kind'],'OFFLINE_GROSS_PRICE_PATH_PROXY')
        self.assertNotIn('realized_r',rec)
        self.assertEqual(res.summary(book)['activation'],'NOT_APPROVED')


    def test_dedup_no_lookahead_and_strict_bucket_separation(self):
        book = {}
        c_long = self._cand(side=1, ev='SOL_USDT:1:EVENT:1')
        c_short = self._cand(side=-1, ev='SOL_USDT:-1:EVENT:2')
        c_limit = self._cand(side=1, ev='SOL_USDT:1:EVENT:3', order_type='LIMIT')
        self.assertTrue(res.observe_rejected_market(book, c_long, 1000, reason='V171_NONPREF_MARKET_NEEDS_PROOF', regime='TREND', force_enable=True))
        self.assertFalse(res.observe_rejected_market(book, c_long, 1001, reason='V171_NONPREF_MARKET_NEEDS_PROOF', regime='TREND', force_enable=True))
        self.assertTrue(res.observe_rejected_market(book, c_short, 1000, reason='V171_NONPREF_MARKET_NEEDS_PROOF', regime='FLAT', force_enable=True))
        self.assertFalse(res.observe_rejected_market(book, c_limit, 1000, reason='V171_NONPREF_MARKET_NEEDS_PROOF', regime='TREND', force_enable=True))

        # Look-ahead guard: bar_ts <= placed_ts must be ignored
        self.assertEqual(res.resolve_closed_bar(book, 'SOL_USDT', 1000, 110.0, 90.0, 105.0, force_enable=True), 0)
        # Subsequent bar hits TP for LONG (+2R) and SL for SHORT (-1R)
        self.assertEqual(res.resolve_closed_bar(book, 'SOL_USDT', 2000, 105.0, 99.0, 104.0, force_enable=True), 2)
        snap = res.summary(book)
        self.assertEqual(snap['open'], 0)
        self.assertEqual(snap['closed'], 2)
        self.assertEqual(len(snap['buckets']), 2)
        l_key = f"{res.POLICY_VERSION}|SOL_USDT|ST_M15_CONTROL|MARKET|LONG|TREND"
        s_key = f"{res.POLICY_VERSION}|SOL_USDT|ST_M15_CONTROL|MARKET|SHORT|FLAT"
        self.assertEqual(snap['buckets'][l_key]['sum_gross_barrier_proxy_r'], 2.0)
        self.assertEqual(snap['buckets'][s_key]['sum_gross_barrier_proxy_r'], -1.0)


if __name__ == '__main__':
    unittest.main()
