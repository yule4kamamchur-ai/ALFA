"""Offline wire/collector/fresh/V176 regression, with no network or trading."""
import json
import os
import unittest
from unittest.mock import patch

import mexc_microstructure_v164 as micro
import mexc_signal_gate_v176 as gate


T = 1797850000000
SYMBOL = 'SOL_USDT'
BASE = 'https://fixture.invalid'
LAYOUT = 'MEXC_CONTRACT_REST_PRICE_CONTRACTS_ORDERS_V1'
DIAGNOSTICS = ('depth_count_imbalance', 'depth_qty_imbalance')


def payload(bid=(6, 10), ask=(14, 10), stamp=T):
    return {'data': {'timestamp': stamp, 'version': 284,
                     'bids': [[99.99, *bid]], 'asks': [[100.01, *ask]]}}


def candidate(side=1, stock_time=T):
    return {'symbol': SYMBOL, 'side': side, 'signal_id': 'fixed-fixture',
            'signal_known_ts': stock_time, 'order_type': 'LIMIT',
            'bid': 99.99, 'ask': 100.01}


def native_wire(book, deals=None):
    def fetch(url):
        if url == BASE + '/api/v1/contract/depth/SOL_USDT?limit=10':
            return book
        if url == BASE + '/api/v1/contract/deals/SOL_USDT?limit=100':
            return {'data': deals if deals is not None else []}
        raise AssertionError('unexpected fixture endpoint')
    return micro.collect([SYMBOL], BASE, fetch, clock=lambda: T)[SYMBOL]


def unmarked(snap):
    return {key: value for key, value in snap.items() if key != 'depth_layout'}


class RestDepthLayoutTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def check(self, snap, side=1, cfg=None, book=None, now=T):
        return gate.check(candidate(side, now), micro.fresh(snap, now),
                          book or {}, now, cfg)

    def test_quantity_veto_now_uses_contracts(self):
        snap = native_wire(payload())
        exact = self.check(snap)
        self.assertEqual((exact['ok'], exact['reason'], exact['dq'], exact['dc']),
                         (False, 'V176_DEPTH_QTY_AGAINST', -0.4, 0.0))
        # At exactly -.40 both original count and corrected qty veto.
        old = self.check(unmarked(snap))
        self.assertEqual(old['reason'], 'V176_DEPTH_COUNT_AGAINST')

    def test_comparison_before_after_same_mild_quantities(self):
        snap = native_wire(payload((13, 20), (27, 20)))
        before, after = self.check(unmarked(snap)), self.check(snap)
        self.assertEqual((before['ok'], before['reason'], before['dq'], before['dc']),
                         (True, None, 0.0, -0.35))
        self.assertEqual((after['ok'], after['reason'], after['dq'], after['dc']),
                         (False, 'V176_DEPTH_QTY_AGAINST', -0.35, 0.0))

    def test_comparison_before_after_same_mild_order_counts(self):
        snap = native_wire(payload((20, 13), (20, 27)))
        before, after = self.check(unmarked(snap)), self.check(snap)
        self.assertEqual((before['ok'], before['reason'], before['dq'], before['dc']),
                         (False, 'V176_DEPTH_QTY_AGAINST', -0.35, 0.0))
        self.assertEqual((after['ok'], after['reason'], after['dq'], after['dc']),
                         (True, None, 0.0, -0.35))

    def test_short_side_and_count_threshold_boundary_unchanged(self):
        snap = native_wire(payload((20, 14), (20, 6)))
        self.assertTrue(self.check(snap, side=1)['ok'])
        short = self.check(snap, side=-1)
        self.assertEqual((short['reason'], short['dq'], short['dc']),
                         ('V176_DEPTH_COUNT_AGAINST', -0.0, -0.4))
        cfg = gate.settings()
        self.assertEqual((cfg['depth_qty_adverse'], cfg['depth_count_adverse']), (.30, .40))

    def test_actual_native_pool_admission_and_diagnostics_both_tagged(self):
        good_snap = native_wire(payload((20, 13), (20, 27)))
        bad_snap = native_wire(payload((13, 20), (27, 20)))
        book, good = {gate.KEY: {'log': [{'ts': T-1, 'dq': -.12}]}}, candidate()
        kept, reports = gate.filter_pool([good], {SYMBOL: good_snap}, book, T)
        self.assertEqual(reports, {})
        self.assertIs(kept[0], good)
        self.assertEqual(good['v176_gate']['depth_layout'], LAYOUT)
        gate.record_pick(book, good, T)
        kept, reports = gate.filter_pool([candidate()], {SYMBOL: bad_snap}, book, T)
        self.assertEqual(kept, [])
        self.assertEqual(reports[SYMBOL][0]['depth_layout'], LAYOUT)
        recent = gate.summary(book)['recent']
        self.assertEqual(recent[0], {'ts': T-1, 'dq': -.12})
        self.assertEqual([row['depth_layout'] for row in recent[1:]], [LAYOUT, LAYOUT])

    def test_v164_checkpoint_compact_fields_and_values_not_reinterpreted(self):
        snap = micro.parse_depth(payload((13, 3), (27, 9)), T)
        old = unmarked(snap)
        self.assertEqual([snap[key] for key in DIAGNOSTICS], [-.35, -.5])
        old_book, new_book = {}, {}
        micro.record(old_book, T, {SYMBOL: old})
        micro.record(new_book, T, {SYMBOL: snap})
        self.assertEqual(old_book, new_book)
        self.assertNotIn('depth_layout', new_book['sample_fields'])
        self.assertNotIn('depth_layout', new_book['samples'][0])
        row = json.loads(new_book['samples'][0])[1][0]
        self.assertEqual([row[new_book['sample_fields'].index(key)+1]
                          for key in DIAGNOSTICS], [-.35, -.5])

    def test_missing_stale_future_and_boundary(self):
        stale = native_wire(payload(stamp=T - micro.MAX_AGE_MS - 1))
        future = native_wire(payload(stamp=T + 1))
        at_limit = native_wire(payload(stamp=T - micro.MAX_AGE_MS))
        for snap in (stale, future):
            with self.subTest(snap=snap):
                self.assertEqual(snap['depth_error'], 'ValueError')
                self.assertNotIn('depth_layout', self.check(snap))
                self.assertEqual(self.check(snap)['status'], 'FLOW_UNAVAILABLE')
        self.assertEqual(self.check(at_limit)['depth_layout'], LAYOUT)
        self.assertNotIn('depth_layout', micro.fresh(at_limit, T + 1))
        self.assertNotIn('depth_layout', self.check(at_limit, now=T + 1))
        self.assertEqual(self.check(at_limit, now=T + 1)['status'], 'FLOW_UNAVAILABLE')

    def test_malformed_fixture_is_not_inferred_or_filled(self):
        for row in ([99.99, 13], [99.99, 13, 0], [99.99, 0, 13],
                    [99.99, 13, 'bad'], [99.99, float('nan'), 13],
                    [99.99, 13, None], []):
            with self.subTest(row=row):
                wire = payload()
                wire['data']['bids'] = [row]
                snap = native_wire(wire)
                self.assertIn('depth_error', snap)
                info = self.check(snap)
                self.assertEqual((info['status'], info['dq'], info['dc']),
                                 ('FLOW_UNAVAILABLE', None, None))
                self.assertNotIn('depth_layout', info)

    def test_empty_and_crossed_remain_unknown(self):
        for rows in ([], [[100.01, 13, 20]]):
            with self.subTest(rows=rows):
                wire = payload()
                wire['data']['bids'] = rows
                self.assertEqual(self.check(native_wire(wire))['status'], 'FLOW_UNAVAILABLE')

    def test_explicit_unknown_layout_is_not_treated_as_known_units(self):
        snap = {**unmarked(native_wire(payload())), 'depth_layout': 'UNKNOWN_FIXTURE'}
        verdict = self.check(snap)
        self.assertEqual((verdict['ok'], verdict['status'], verdict['dq'], verdict['dc']),
                         (True, 'FLOW_UNAVAILABLE', None, None))
        strict = self.check(snap, cfg={**gate.settings(), 'flow_required': True})
        self.assertEqual(strict['reason'], 'V176_FLOW_UNAVAILABLE')

    def test_nonfinite_out_of_range_and_bool_depth_ratios_stay_unknown(self):
        snap = native_wire(payload())
        for invalid in (False, float('nan'), 1.01, '0'):
            with self.subTest(invalid=invalid):
                bad = {**snap, 'depth_qty_imbalance': invalid, 'depth_count_imbalance': invalid}
                verdict = self.check(bad)
                self.assertEqual((verdict['status'], verdict['dq'], verdict['dc']),
                                 ('FLOW_UNAVAILABLE', None, None))

    def test_spread_has_priority_under_either_layout(self):
        wire = payload((13, 20), (27, 20))
        wire['data']['asks'][0][0] = 103
        snap = native_wire(wire)
        self.assertEqual(self.check(snap)['reason'], 'V176_SPREAD_WIDE')
        self.assertEqual(self.check(unmarked(snap))['reason'], 'V176_SPREAD_WIDE')

    def test_native_deals_and_book_absent_do_not_change(self):
        deals = [{'t': T, 'T': 2, 'M': 2, 'p': 100, 'v': 1} for _ in range(8)]
        snap = native_wire(payload((20, 20), (20, 20)), deals=deals)
        new, old = self.check(snap), self.check(unmarked(snap))
        self.assertEqual(new['reason'], 'V176_TRADE_FLOW_AGAINST')
        self.assertEqual(unmarked(new), old)
        without_book = native_wire(payload(stamp=T - micro.MAX_AGE_MS - 1), deals=deals)
        self.assertEqual(self.check(without_book)['reason'], 'V176_TRADE_FLOW_AGAINST')
        self.assertNotIn('depth_layout', self.check(without_book))

    def test_untagged_legacy_does_not_emit_layout_or_swap(self):
        legacy = unmarked(native_wire(payload((20, 13), (20, 27))))
        verdict = self.check(legacy)
        self.assertEqual(verdict['reason'], 'V176_DEPTH_QTY_AGAINST')
        self.assertNotIn('depth_layout', verdict)
        self.assertNotIn('depth_layout', gate._log_row(candidate(), verdict, T))
