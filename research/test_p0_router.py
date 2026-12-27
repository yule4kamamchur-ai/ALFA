"""Synthetic offline execution fixtures, with no live account or network."""
import unittest
from copy import deepcopy

from alfa_primary_depth_gate import REST_DEPTH_LAYOUT, variant_id, check, _hash
from alfa_depth_fallback import VERSION
from research.p0_router import router, markouts, choose, summarize

T = 1_800_000_000_000
SYM = 'X_USDT'


def quote(dt, bid, ask):
    return dict(symbol=SYM, ts=T+dt, received=T+dt, bid=bid, ask=ask)


def example():
    depth = dict(symbol=SYM, depth_ts=T-2000, depth_received_ts=T-1000,
                 best_bid=99.99, best_ask=100., depth_layout=REST_DEPTH_LAYOUT,
                 bids=[[99.99, 10]], asks=[[100., 3], [100.02, 3]])
    event = dict(decision_ms=T, tick=.01, symbol=SYM, side=1, stop=99., tp=102.5,
                 signal_event_key='E1', v167_route='SMC_FVG', model_schema='TEST',
                 primary_target_origin='NATIVE_BASE', depth=depth, arms={})
    for k, px in [('LIMIT', 99.95), ('MARKET', 100.01)]:
        c = dict(event, signal_id=k, entry=px, order_type=k)
        event['arms'][k] = dict(signal_id=k, entry=px, qty=6., entry_fee=.0002,
                                exit_fee=.0002, funding_reserve=.0006, exit_slip=.0001,
                                extra_cost=.0004, leverage=7, other_risk=7.5, free_margin=95.,
                                native_pass_id=variant_id(c), native_decision_ms=T)
    return event


def tape():
    return [quote(1000, 99.94, 99.95), quote(2000, 99.93, 99.94)] + [
        quote(dt, 100.09, 100.11) for dt in [30000, 32000, 60000, 62000,
                                               180000, 182000, 300000, 302000]]


class TestRouter(unittest.TestCase):
    def test_two_arms(self):
        x = example()
        original = deepcopy(x)
        result = router(x, tape(), T+302000, T+302000)
        self.assertEqual(x, original)
        m, l = result['MARKET'], result['LIMIT']
        self.assertEqual((m['fill_ms'], l['fill_ms']), (T, T+2000))
        self.assertAlmostEqual(m['arrival_bps'], 1.5, places=3)
        self.assertAlmostEqual(l['markout_bps']['30'], 10000*.15/99.95)
        self.assertEqual(len(m['markout_bps']), 4)
        self.assertTrue(all(v is not None for v in m['markout_bps'].values()))

    def test_causal_and_gap(self):
        x = example()
        partial = router(x, tape(), T+30000, T+1000)
        self.assertIsNone(partial['MARKET']['markout_bps']['60'])
        self.assertEqual(partial['LIMIT']['status'], 'INCOMPLETE')
        self.assertEqual(partial, router(x, tape()[:3], T+30000, T+1000))
        self.assertIsNone(markouts(SYM, 1, 100, T, [quote(27000, 99, 100)], T+30000)['30'])
        self.assertIsNone(markouts(SYM, 1, 100, T, [quote(30001, 99, 100)], T+31000)['30'])

    def test_ttl_and_short(self):
        x = example()
        late = [quote(i, 99.94, 99.95) for i in range(1000, 900000, 2000)]
        late.append(quote(900000, 99.93, 99.94))
        self.assertEqual(router(x, late[2:], T+900000, T+900000)['LIMIT']['status'], 'INCOMPLETE')
        self.assertEqual(router(x, late, T+900000, T+900000)['LIMIT']['status'], 'EXPIRED')
        self.assertEqual(router(x, late, T+900000, None)['LIMIT']['status'], 'INCOMPLETE')
        self.assertAlmostEqual(markouts(SYM, -1, 100., T, [quote(30000, 98, 100)], T+30000)['30'], 100)

    def test_rejections(self):
        for name in ['stale', 'volume', 'wrong_event', 'risk', 'funding', 'banned', 'cap', 'badclock']:
            with self.subTest(name=name):
                x = example()
                a = x['arms']['MARKET']
                if name == 'stale': x['depth']['depth_ts'] -= 1
                if name == 'volume': x['depth']['asks'].pop()
                if name == 'wrong_event': x['signal_event_key'] = 'E2'
                if name == 'risk': a['other_risk'] = 10.
                if name == 'funding': a['funding_reserve'] = None
                if name == 'banned': x['v167_route'] = 'MEMORY_RETEST'
                if name == 'cap': a['leverage'] = 11
                if name == 'badclock': a['native_decision_ms'] += 1
                self.assertEqual(router(x, [], T, T)['MARKET']['status'], 'UNAVAILABLE')

    def test_plan_b(self):
        x = example()
        d = x['depth']
        d['depth_ts'] = T-3000
        a = x['arms']['MARKET']
        mark = dict(symbol=SYM, exchange_ts=T-50, received_ts=T, bid=99.99, ask=100.)
        a['liquidation_mark'] = mark
        a['quote_ts'] = T-50
        a['fresh_bbo_recheck'] = dict(version=VERSION, variant_sha256=a['native_pass_id'],
            original_variant_sha256='f'*64, source_ts=T-3000, receive_ts=T-1000,
            decision_ms=T, ticker_source_ts=T-50, snapshot_sha256=check(dict(x, **a, order_type='MARKET'),d,T,T)['snapshot_sha256'],
            mark_sha256=_hash(mark))
        self.assertEqual(router(x, [], T, T)['MARKET']['status'], 'MODELED')
        mark['bid'] = 99.98
        self.assertEqual(router(x, [], T, T)['MARKET']['status'], 'UNAVAILABLE')

    def test_chooser(self):
        x = example()
        self.assertEqual(choose(x, [])['choice'], 'INSUFFICIENT')
        records = [router(x, tape(), T+302000, T+302000)]
        self.assertEqual(summarize(records*100)['unique_events'], 1)
        self.assertEqual(choose(x, records*100)['choice'], 'INSUFFICIENT')

    def test_missing_bbo_and_late_conflict(self):
        for rows in ([], [dict(quote(1000, 99, 100), symbol='Y')]):
            self.assertEqual(router(example(), rows, T+900000, T+900000)['LIMIT']['status'], 'INCOMPLETE')
        rows = [quote(30000, 99, 101), dict(quote(30000, 98, 99), received=T+31000)]
        result = markouts(SYM, 1, 100., T, rows, T+320000)
        self.assertEqual(result['30'], 0.)
        self.assertIsNone(result['60'])

    def test_maturity_and_duplicate_events(self):
        r = router(example(), tape(), T+302000, T+302000)
        self.assertEqual(summarize([r])['paired'], 1)
        self.assertEqual(summarize([dict(r, asof_ms=T+301999)])['paired'], 0)
        expired = dict(r, LIMIT=dict(status='EXPIRED'))
        self.assertEqual(summarize([expired])['paired'], 0)
        self.assertEqual(summarize([r, expired])['paired'], 0)
        self.assertEqual(summarize([dict(expired, asof_ms=T+900000)])['paired'], 1)

    def test_challenger_is_strictly_past(self):
        r = router(example(), tape(), T+302000, T+302000)
        past = [dict(r, signal_event_key=str(i)) for i in range(300)]
        x = example()
        x['decision_ms'] = T+302000
        self.assertEqual(choose(x, past)['choice'], 'INSUFFICIENT')
        x['decision_ms'] += 1
        for a in x['arms'].values():
            a['native_decision_ms'] = x['decision_ms']
        for k in ('depth_ts', 'depth_received_ts'):
            x['depth'][k] += 302001
        self.assertEqual(choose(x, past)['choice'], 'LIMIT')
        self.assertEqual(choose(x, [dict(e, asof_ms=T-1) for e in past])['choice'], 'INSUFFICIENT')

    def test_cli_report_is_pure(self):
        from research.p0_offline import report
        evidence = dict(samples=[dict(event=example(), quotes=tape(), asof_ms=T+302000,
                                      complete_through_ms=T+302000)])
        saved = deepcopy(evidence)
        result = report({}, evidence)
        self.assertEqual(evidence, saved)
        self.assertEqual(result['execution']['summary']['paired'], 1)
        self.assertEqual(result['execution']['choices'][0]['choice'], 'INSUFFICIENT')

class CausalLimitFill(unittest.TestCase):
    def test_later_conflict_does_not_retroactively_erase_fill(self):
        original=router(example(),tape()[:2],T+2000,T+2000)['LIMIT']
        self.assertEqual(original['fill_ms'],T+2000)
        later=tape()+[dict(quote(2000,99.99,100.),received=T+4000)]
        updated=router(example(),later,T+302000,T+302000)['LIMIT']
        self.assertEqual(updated['status'],'MODELED')
        self.assertEqual(updated['fill_ms'],T+2000)
        self.assertEqual(updated['fill_known_ms'],T+2000)
        self.assertIsNotNone(updated['markout_bps']['300'])

    def test_simultaneous_conflict_is_not_confirmed_fill(self):
        bad=tape()[:2]+[quote(2000,99.99,100.)]
        self.assertNotEqual(router(example(),bad,T+2000,T+2000)['LIMIT']['status'],'MODELED')

    def test_late_conflict_before_fill_fails_closed(self):
        bad=tape()[:2]+[dict(quote(1000,99.99,100.),received=T+1500)]
        self.assertNotEqual(router(example(),bad,T+2000,T+2000)['LIMIT']['status'],'MODELED')

    def test_future_malformed_payload_does_not_erase_prefix(self):
        malformed={'symbol':SYM,'received':T+5000}
        now=router(example(),tape()[:2]+[malformed],T+2000,T+2000)['LIMIT']
        self.assertEqual(now['status'],'MODELED')
        # Receipt becomes known later, but first fill is already established.
        later=router(example(),tape()+[malformed],T+302000,T+302000)['LIMIT']
        self.assertEqual(later['status'],'MODELED')
        self.assertEqual(later['fill_ms'],T+2000)

    def test_unlocatable_receipt_is_not_assumed_future(self):
        malformed={'symbol':SYM,'ts':T+5000}
        result=router(example(),tape()[:2]+[malformed],T+2000,T+2000)['LIMIT']
        self.assertNotEqual(result['status'],'MODELED')
