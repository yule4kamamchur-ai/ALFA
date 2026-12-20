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


class LedgerRecoveryRegressionTests(unittest.TestCase):
    START = 1_797_752_700_000
    PROFILE = 'V168_PROFIT_5_7'

    def generation(self, when, cycles, *, close=False):
        closed = ([{'symbol': 'SOL_USDT', 'side': -1, 'trade_id': 'SOL:recovery-fixture',
                    'opened_ts': self.START - 120_000, 'closed_ts': self.START - 60_000,
                    'net_usd': -12.0}] if close else [])
        cash = 88.0 if close else 100.0
        summary = {'mode': 'PAPER_SEPARATE_ACCOUNT', 'started_ts': self.START - 180_000,
                   'asof_ts': when, 'initial_deposit': 100, 'cycles': cycles,
                   'balance_usdt': cash, 'equity_usdt': cash, 'trades': len(closed),
                   'wins': 0, 'realised_usdt': cash - 100.0, 'open_count': 0}
        state = {'main_profile': self.PROFILE, 'main_status': 'OK', 'main_summary': dict(summary),
                 'updated_ts': when, 'last_attempt_ts': when, 'instruments': [],
                 'manual_control': {'mode': 'DISABLED'},
                 'health': {'status': 'OK', 'fresh_quotes': 1, 'fresh_analysis_count': 1},
                 'closed_history': closed,
                 **{key: {'active_positions': []} for key in ('oil_slot', 'cm_slot', 'metal_slot')}}
        memory = {'last_run_ts': when, 'parallel_v164': {'books': {self.PROFILE: {
            'last_run_ts': when, 'started_ts': summary['started_ts'], 'cycles': cycles,
            'last_summary': dict(summary), '_v167_slots': ['v168_sol_usdt'],
            'v168_sol_usdt_history': closed,
        }}}}
        return state, memory

    def seed(self, root, *, orphan=False):
        from mexc_dashboard_events_v1717 import event_index

        root.mkdir()
        (root / '.lock').write_bytes(b'')
        identity = a._identity(root, True)
        state, memory = self.generation(self.START, 2, close=True)
        state['alfa_runtime'] = identity
        snapshots = root / 'snapshots'
        snapshots.mkdir()
        a._reconcile_closures(root, state)
        if orphan:
            return None
        previous = snapshots / f'{self.START}-000000000000'
        previous.mkdir()
        for name, value in ((a.STATE, state), (a.MEMORY, memory), (a.EVENTS, event_index(state))):
            (previous / name).write_text(json.dumps(value), encoding='utf-8')
        (root / 'current').symlink_to(Path('snapshots') / previous.name, target_is_directory=True)
        return previous

    def bytes_at(self, root, previous=None):
        paths = [root / 'identity.json', root / '.lock', *(root / 'closure_events').iterdir()]
        if previous is not None:
            paths.extend(previous / name for name in (a.STATE, a.MEMORY, a.EVENTS))
        return {path: path.read_bytes() for path in paths}

    def assert_retained(self, root, previous, before):
        self.assertEqual(self.bytes_at(root, previous), before)
        self.assertEqual(list((root / 'snapshots').iterdir()), [previous])
        self.assertEqual((root / 'current').resolve(), previous)

    def test_existing_valid_empty_memory_fails_before_scanner_or_outbox(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            previous = self.seed(root)
            (previous / a.MEMORY).write_bytes(b'{}')
            before = self.bytes_at(root, previous)
            with patch.object(a, '_reconcile_closures') as reconcile, patch.object(a, '_write_json') as publish:
                engine = unittest.mock.Mock()
                with self.assertRaisesRegex(ValueError, 'parallel PAPER container'):
                    a.run_one(root, run=engine, fetcher=fixture)
                engine.assert_not_called()
                reconcile.assert_not_called()
                publish.assert_not_called()
            self.assert_retained(root, previous, before)

    def test_consistent_staged_zero_ledger_cannot_overwrite_established_ledger(self):
        from ops.alfa_ledger_guard import validate_pair

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            previous = self.seed(root)
            before = self.bytes_at(root, previous)
            state, memory = self.generation(self.START + 120_000, 3)
            validate_pair(state, memory)
            staged = []

            def engine(output, memory_path, **kwargs):
                staged.append(output.parent)
                output.write_text(json.dumps(state), encoding='utf-8')
                memory_path.write_text(json.dumps(memory), encoding='utf-8')

            with patch.object(a, '_write_json', wraps=a._write_json) as publish:
                with self.assertRaisesRegex(ValueError, 'trade counts or cash policy reset'):
                    a.run_one(root, run=engine, fetcher=fixture)
                publish.assert_not_called()
            self.assertEqual(len(staged), 1)
            self.assertFalse(staged[0].exists())
            self.assert_retained(root, previous, before)

    def test_orphaned_outbox_blocks_bootstrap_without_ledger_or_outbox_writes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / '.alfa-state'
            self.seed(root, orphan=True)
            self.assertTrue(list((root / 'closure_events').iterdir()))
            before = self.bytes_at(root)
            with patch.object(a, '_reconcile_closures') as reconcile, patch.object(a, '_write_json') as publish:
                engine = unittest.mock.Mock()
                with self.assertRaisesRegex(ValueError, 'Restore it; do not reset ALFA'):
                    a.run_one(root, bootstrap=True, run=engine, fetcher=fixture)
                engine.assert_not_called()
                reconcile.assert_not_called()
                publish.assert_not_called()
            self.assertEqual(self.bytes_at(root), before)
            self.assertEqual(list((root / 'snapshots').iterdir()), [])
            self.assertFalse((root / 'current').exists())
            self.assertFalse((root / 'current').is_symlink())


if __name__ == '__main__':
    unittest.main()
