"""Offline synthetic native receipts."""
import unittest
from copy import deepcopy
from unittest.mock import patch

import mexc_profit_v168 as engine
import test_alfa_runtime as fixtures
from research.p0_capital import capital


class CapitalTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.TwoRiskSlotsTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.first = self.receipt('LINK_USDT', 1)
        self.state = dict(updated_ts=self.fx.NOW, instruments=[self.first])

    def candidate(self, symbol, side, max_lev=10):
        c = self.fx.candidate(symbol, side)
        c.update(v171_runner=True, spread_cost_rate=.0001, signal_event_key='event:' + symbol,
                 tp=100. + side * 8., rr=4.)
        c['contract_spec']['maxLeverage'] = max_lev
        self.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage'] = max_lev
        return c

    def receipt(self, symbol, side, max_lev=10):
        c = self.candidate(symbol, side, max_lev)
        z = engine.size(c, self.fx.book, primary_final=True)
        self.assertIsNotNone(z)
        return dict(c, sizing=z, phase='OPEN', opened_ts=self.fx.NOW,
                    initial_stop=c['stop'], placed_ts=self.fx.NOW)

    def test_native_same_side_conflict_even_when_tp_clears_floor(self):
        # At 10x the second trade has sufficient collateral and net TP even after halving.
        a = deepcopy(self.first)
        a['sizing'] = engine._size_at_leverage(a, self.fx.book, primary_final=True, selected_leverage=10)
        self.fx.book[engine.slot('LINK_USDT') + '_active'] = a
        c = self.candidate('SOL_USDT', 1)
        self.assertEqual(engine.side_heat(c, self.fx.book), (1, .5))
        self.assertIsNone(engine._size_at_leverage(c, self.fx.book, primary_final=True,
                                                   selected_leverage=10))
        self.assertEqual(c['alpha_execution_reason'], 'ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE')

    def test_proxy_is_not_a_second_fill_and_uses_only_entry_clock(self):
        before = deepcopy(self.state)
        r = capital(self.state)
        self.assertEqual(self.state, before)
        self.assertEqual(r['status'], 'RESERVE_PROXY_ONLY')
        self.assertTrue(r['side_heat']['conflict'])
        self.assertEqual(r['side_heat']['risk_ceiling_usdt'], 3.75)
        self.assertEqual(r['selected_leverage'], 7)
        self.assertEqual(len(r['rows']), 10)
        self.assertFalse(r['rows'][0]['funded'])
        self.assertGreater(r['rows'][6]['cushion_usdt'], 0)
        self.state.update(updated_ts=self.fx.NOW + 9999999, portfolio={'equity_usdt': 1})
        self.first.update(stop=105., tp=122., bid=103., ask=104.)
        self.assertEqual(r, capital(self.state))

    def test_independent_same_clock_receipts(self):
        second = self.receipt('SOL_USDT', -1)
        result = capital(self.state, second)
        self.assertEqual(result['status'], 'PAIR_CAPACITY_ONLY')
        self.assertLessEqual(result['pair_margin_usdt'], 100.)
        self.assertLessEqual(result['pair_risk_usdt'], 15.)
        self.assertEqual(result['selected_leverage'], 7)
        self.assertEqual(result['second_leverage'], 7)
        same = self.receipt('SOL_USDT', 1)
        self.assertEqual(capital(self.state, same)['status'], 'SIDE_HEAT_CONFLICT')
        self.assertEqual(capital(self.state, self.first)['status'], 'SYMBOL_BUSY')
        second['opened_ts'] += 1
        self.assertIsNone(capital(self.state, second)['selected_leverage'])

    def test_invalid_or_missing_receipts_hold(self):
        for key in ('symbol', 'signal_id', 'sizing', 'initial_stop'):
            bad = deepcopy(self.state)
            del bad['instruments'][0][key]
            self.assertIsNone(capital(bad)['selected_leverage'])
        self.assertIsNone(capital({})['selected_leverage'])
        self.first['sizing']['primary_leverage_witness']['candidate']['liquidation_mark']['fair_price'] = 1
        self.assertIsNone(capital(self.state)['selected_leverage'])

    def test_venue_cap_and_stress_veto(self):
        state = dict(self.state, instruments=[self.receipt('LINK_USDT', 1, 5)])
        self.assertIsNone(capital(state)['selected_leverage'])
        native = engine.liquidation.verify

        def stress(c, z, lev, *args, **kwargs):
            if lev >= 7:
                return engine.liquidation.RISK, None
            return native(c, z, lev, *args, **kwargs)

        with patch.object(engine.liquidation, 'verify', side_effect=stress):
            r = capital(self.state)
        self.assertIsNone(r['selected_leverage'])
        self.assertEqual(r['rows'][6]['liquidation'], engine.liquidation.RISK)

    def test_out_of_clock_and_incompatible_budgets(self):
        second = self.receipt('SOL_USDT', -1)
        self.fx.book['_v168_asof'] += 1
        self.fx.NOW += 1
        self.state['updated_ts'] += 1
        later = self.receipt('SOL_USDT', -1)
        self.assertEqual(capital(self.state, later)['status'], 'UNPAIRED_CLOCK_OR_BUDGET')
        self.state['updated_ts'] -= 2
        self.assertIsNone(capital(self.state, second)['selected_leverage'])

    def test_wrong_heat_profile_or_route_holds(self):
        with patch.dict('os.environ', {'BZU_SIDE_HEAT': 'false'}):
            self.assertIsNone(capital(self.state)['selected_leverage'])
        self.first['v167_route'] = 'MEMORY_RETEST'
        self.assertIsNone(capital(self.state)['selected_leverage'])
