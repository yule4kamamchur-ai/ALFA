"""Behavioral regression test for MARKET shadow deduplication in dna.admission().

Ensures that a LIMIT shadow probe sharing the same (symbol, signal_event_key)
with an earlier timestamp or lexicographically smaller model_schema/signal_id
does NOT overwrite or hide a valid MARKET shadow probe in `sh_market`.
"""
import unittest
import mexc_asset_dna_v171 as dna


class TestMarketShadowDedup(unittest.TestCase):
    def test_limit_probe_does_not_hide_market_probe_same_event(self):
        now = 1_798_100_000_000
        # Construct 10 distinct winning MARKET shadow probes for a non-PREF_ALT route
        # so nonpref_market_proven MUST be True (eff_w >= 10, sum_r > 0).
        # For every event, pair it with an EARLIER LIMIT shadow probe sharing the
        # exact same (symbol, signal_event_key).
        route = 'LOCAL_M5_BOS'
        history = []
        for i in range(10):
            ev_key = f'SOL_USDT:1:EVENT:{5993000 + i}'
            t0 = now - (i + 2) * 3_600_000
            # Earlier LIMIT probe on same event
            history.append({
                'source': 'SHADOW',
                'symbol': 'SOL_USDT',
                'side': 1,
                'v167_route': route,
                'order_type': 'LIMIT',
                'route': 'LIMIT',
                'signal_event_key': ev_key,
                'signal_id': f'SOL_USDT:1:{route}:{t0}:LIMIT:DNA:100.0',
                'model_schema': f'MEXC_V1711_ALT_{route}_BASE',
                'alpha_exit_policy': dna.POLICY,
                'quality': 'OBSERVED_M1',
                'cost_status': 'FUNDING_SETTLED_RATE_MARK_PROXY',
                'placed_ts': t0 - 60_000,
                'opened_ts': t0,
                'closed_ts': t0 + 600_000,
                'net_r': -0.5,
            })
            # Later MARKET probe on same event (positive outcome)
            history.append({
                'source': 'SHADOW',
                'symbol': 'SOL_USDT',
                'side': 1,
                'v167_route': route,
                'order_type': 'MARKET',
                'route': 'MARKET',
                'signal_event_key': ev_key,
                'signal_id': f'SOL_USDT:1:{route}:{t0}:MARKET',
                'model_schema': f'MEXC_V1711_ALT_{route}_BASE',
                'alpha_exit_policy': dna.POLICY,
                'quality': 'OBSERVED_M1',
                'cost_status': 'FUNDING_SETTLED_RATE_MARK_PROXY',
                'placed_ts': t0,
                'opened_ts': t0,
                'closed_ts': t0 + 600_000,
                'net_r': 1.2,
            })

        cand = {
            'symbol': 'SOL_USDT',
            'side': 1,
            'v167_route': route,
            'order_type': 'MARKET',
            'entry': 100.0,
            'stop': 98.0,
            'tp': 105.0,
            'risk': 2.0,
            'v168_tp_band': 'BASE',
            'model_schema': f'MEXC_V1711_ALT_{route}_BASE',
            'v1685_features': {'target_atr': 2.0},
            'v1684_barrier_strength': 0,
        }
        sizing = {'v168_net_tp_usd': 12.0, 'portfolio_reserved_risk_usd': 6.0}
        res = dna.admission(
            cand, sizing, history, now,
            htf={'state': 'TREND', 'side': 1},
            local={'side': 1, 'er': 0.7, 'move_atr': 1.5},
        )
        self.assertNotEqual(
            res['status'],
            'V171_NONPREF_MARKET_NEEDS_PROOF',
            'LIMIT shadow probes from the same event must not shadow MARKET shadow proofs',
        )
        self.assertTrue(res['eligible'], f'Expected eligible=True, got {res}')

    def _proof_history(self, markets=10):
        now = 1_798_100_000_000
        route = 'LOCAL_M5_BOS'
        rows = []
        for i in range(markets):
            t=now-(i+2)*3_600_000
            base=dict(source='SHADOW',symbol='SOL_USDT',side=1,v167_route=route,
                      signal_event_key=f'SOL_USDT:1:EVENT:{6000000+i}',
                      model_schema=dna.SCHEMA_PREFIX+'ALT_'+route+'_BASE',
                      alpha_exit_policy=dna.POLICY,quality='OBSERVED_M1',
                      cost_status='FUNDING_SETTLED_RATE_MARK_PROXY',
                      opened_ts=t,closed_ts=t+600000)
            rows.extend([{**base,'order_type':'LIMIT','route':'LIMIT','signal_id':f'L{i}','placed_ts':t-60000,'net_r':-0.5},
                         {**base,'order_type':'MARKET','route':'MARKET','signal_id':f'M{i}','placed_ts':t,'net_r':1.2}])
        return now, route, rows

    def _review(self, rows, order_type='MARKET', side=1):
        now=1_798_100_000_000
        route='LOCAL_M5_BOS'
        cand=dict(symbol='SOL_USDT',side=side,v167_route=route,order_type=order_type,
                  entry=100.,stop=98. if side==1 else 102.,tp=105. if side==1 else 95.,
                  model_schema=dna.SCHEMA_PREFIX+'ALT_'+route+'_BASE',
                  v1685_features={'target_atr':2.})
        return dna.admission(cand,{'v168_net_tp_usd':12.,'portfolio_reserved_risk_usd':6.},
                             rows,now,htf={'state':'TREND','side':side},
                             local={'side':side,'er':.7,'move_atr':1.5})

    def test_distinct_market_proofs_not_duplicates_or_other_side(self):
        _,_,rows=self._proof_history(9)
        duplicate={**rows[-1],'signal_id':'duplicate-market','placed_ts':rows[-1]['placed_ts']+1}
        self.assertEqual(self._review(rows+[duplicate])['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')
        _,_,ten=self._proof_history(10)
        opposite={**ten[-1],'side':-1}
        self.assertEqual(self._review(ten[:-1]+[opposite])['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')
        self.assertTrue(self._review(ten)['eligible'])
        nonpositive=[{**r,'net_r':-.1} if r['order_type']=='MARKET' else r for r in ten]
        self.assertEqual(self._review(nonpositive)['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')

    def test_limit_route_health_and_exact_evidence_unchanged(self):
        _,_,rows=self._proof_history(10)
        limit_only=[r for r in rows if r['order_type']=='LIMIT']
        self.assertEqual(self._review(rows,'LIMIT'),self._review(limit_only,'LIMIT'))
        a=self._review(rows);b=self._review(limit_only)
        self.assertEqual(a['v171_route_health'],b['v171_route_health'])
        self.assertEqual(a['v171_evidence'],b['v171_evidence'])
        self.assertEqual(a['v171_rank'],b['v171_rank'])

    def test_market_does_not_count_unsettled_future_manual_or_cross_asset(self):
        now,_,rows=self._proof_history(10)
        last=rows[-1]
        for bad in ({'cost_status':'UNKNOWN'},{'closed_ts':now},{'close_origin':'MANUAL'},
                    {'symbol':'UKOIL_USDT'},{'net_r':float('nan')}):
            with self.subTest(bad=bad):
                self.assertEqual(self._review(rows[:-1]+[{**last,**bad}])['status'],'V171_NONPREF_MARKET_NEEDS_PROOF')


if __name__ == '__main__':
    unittest.main()
