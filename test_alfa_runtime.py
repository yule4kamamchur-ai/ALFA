"""ALFA-only isolated checks using generated synthetic market data."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import alfa_runtime as a

SYMBOLS = ('BTC_USDT', 'SOL_USDT', 'LINK_USDT', 'LTC_USDT', 'APT_USDT',
           'ORDI_USDT', 'SUI_USDT', 'NEAR_USDT')
INTERVAL = {'Min1': 60, 'Min5': 300, 'Min15': 900, 'Min30': 1800,
            'Min60': 3600, 'Hour4': 14400, 'Hour8': 28800, 'Day1': 86400}


def fixture(url):
    a._market_url(url)
    u = urlsplit(url)
    q = parse_qs(u.query)
    now = int(time.time() * 1000)
    if u.path.endswith('/detail'):
        return {'success': True, 'data': [
            {'symbol': s, 'priceUnit': .001, 'contractSize': .1,
             'volUnit': 1, 'minVol': 1, 'maxVol': 10000, 'maxLeverage': 5}
            for s in SYMBOLS]}
    if u.path.endswith('/ticker'):
        return {'success': True, 'data': [
            {'symbol': s, 'lastPrice': 100, 'bid1': 99.99, 'ask1': 100.01,
             'holdVol': 50000, 'fundingRate': 0, 'timestamp': now}
            for s in SYMBOLS]}
    if '/depth/' in u.path:
        return {'data': {'timestamp': now, 'asks': [[100.01, 3, 80]],
                         'bids': [[99.99, 3, 80]]}}
    if '/deals/' in u.path:
        return {'data': [{'t': now, 'T': 1, 'M': 2, 'p': 100, 'v': .1}]}
    if u.path.endswith('/funding_rate/history'):
        return {'data': {'resultList': [], 'totalCount': 0}}
    step = INTERVAL[q['interval'][0]]
    end = int(q['end'][0]) // step * step
    times = list(range(end - 180 * step, end, step))
    close = [99.9 + .001 * i for i in range(len(times))]
    return {'success': True, 'data': {'time': times, 'open': close, 'close': close,
            'high': [p+.02 for p in close], 'low': [p-.02 for p in close],
            'vol': [1_000] * len(times)}}


class MarketBoundaryTests(unittest.TestCase):
    def test_only_public_get_paths_and_queries(self):
        domain = a.PUBLIC_ORIGIN
        good = ['/api/v1/contract/ticker', '/api/v1/contract/detail',
                '/api/v1/contract/kline/SOL_USDT?interval=Min1&start=0&end=120',
                '/api/v1/contract/depth/SOL_USDT?limit=10',
                '/api/v1/contract/deals/SOL_USDT?limit=100',
                '/api/v1/contract/funding_rate/history?symbol=SOL_USDT&page_num=1&page_size=40']
        for path in good:
            self.assertEqual(a._market_url(domain + path), domain + path)
        bad = [domain + '/api/v1/private/order/submit',
               domain + '/api/v1/contract/ticker?token=none',
               domain + '/api/v1/contract/deals/SOL_USDT?limit=10&limit=100',
               domain + '/api/v1/contract/kline/SOL_USDT?interval=Min1&start=-1&end=120',
               domain + '/api/v1/contract/ticker#anchor',
               'https://api.mexc.com.evil.invalid/api/v1/contract/ticker',
               'http://api.mexc.com/api/v1/contract/detail']
        for url in bad:
            with self.subTest(url=url), self.assertRaises(ValueError):
                a._market_url(url)

    def test_inherited_profile_and_credentials_removed(self):
        with patch.dict(os.environ, {
                'BZU_PAPER_FINANCIAL_RESET':'true', 'BZU_ALLOW_NEW_ENTRIES':'false',
                'MEXC_FUTURES_BASE':'https://wrong.invalid', 'TELEGRAM_TOKEN':'fake',
                'GH_TOKEN':'fake', 'GITHUB_TOKEN':'fake'}):
            a._paper_environment()
            self.assertEqual(os.environ['MEXC_FUTURES_BASE'], a.PUBLIC_ORIGIN)
            self.assertEqual(os.environ['BZU_PAPER_FINANCIAL_RESET'], 'false')
            self.assertEqual(os.environ['BZU_DEPOSIT_USDT'], '100')
            self.assertTrue(all(k not in os.environ for k in
                ('TELEGRAM_TOKEN','GH_TOKEN','GITHUB_TOKEN','BZU_ALLOW_NEW_ENTRIES')))


class RuntimeTests(unittest.TestCase):
    def test_foreign_state_is_not_bootstrapped(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            root.mkdir()
            (root / a.STATE).write_text('{}')
            with self.assertRaisesRegex(ValueError, 'empty independent ALFA state'):
                a.run_one(root, bootstrap=True, fetcher=fixture)
            self.assertFalse((root / 'current').exists())

    def test_actual_paper_entry_point_fixture_failure_and_resume(self):
        def denied(url):
            raise HTTPError(url, 403, 'Forbidden', None, None)

        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            root = Path(tmp) / '.alfa-state'
            first = a.run_one(root, bootstrap=True, fetcher=fixture)
            before = (root / 'current').resolve()
            self.assertEqual(first['alfa_runtime']['project'], 'ALFA')
            self.assertEqual(first['alfa_runtime']['mode'], 'PAPER')
            self.assertEqual(first['main_summary']['initial_deposit'], 100)
            self.assertEqual(first['main_summary']['trades'], 0)
            self.assertEqual(first['manual_control']['mode'], 'DISABLED')
            self.assertEqual(first['health']['fresh_quotes'], 7)
            self.assertEqual(first['health']['fresh_analysis_count'], 7)
            self.assertEqual(first['closed_history'], [])
            self.assertTrue((before / a.EVENTS).is_file())
            with self.assertRaisesRegex(ValueError, 'Market data not ready'):
                a.run_one(root, fetcher=denied)
            self.assertEqual((root / 'current').resolve(), before)
            self.assertEqual(json.loads((before / a.STATE).read_text())['updated_ts'],
                             first['updated_ts'])
            second = a.run_one(root, fetcher=fixture)
            self.assertEqual(first['alfa_runtime'], second['alfa_runtime'])
            self.assertGreater(second['updated_ts'], first['updated_ts'])
            self.assertEqual(second['main_summary']['initial_deposit'], 100)

    def test_private_close_outbox_deduplicates(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = {'closed_history': [{'trade_id':'SOL:fixture', 'closed_ts': 123,
                                         'symbol':'SOL_USDT', 'net_usd':2}]}
            a._reconcile_closures(root, state)
            a._reconcile_closures(root, state)
            entries = list((root / 'closure_events').glob('*.json'))
            self.assertEqual(len(entries), 1)
            self.assertEqual(json.loads(entries[0].read_text())['source'], 'ALFA_PAPER')


if __name__ == '__main__':
    unittest.main()
