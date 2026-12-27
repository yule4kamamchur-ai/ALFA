"""Decision-time shortlist versus independently settled exit comparisons."""
from copy import deepcopy
import unittest

from research.p1_opportunity import aggregate, compare, review
from research.test_p1_opportunity import case, H, T


def ranked():
    p, o, e = case()
    a = e['replacement']
    first = dict(e.pop('candidate'), native_rank=1, blockers=['MARGIN'],
                 **{k: a[k] for k in ('margin_usdt', 'route', 'origin', 'order_type')})
    second = dict(first, native_rank=2, signal_id='Z:1', symbol='Z_USDT')
    e['shortlist'] = dict(decision_ms=T+H, audited=True, complete=True,
                          free_margin_usdt=5, unprotected_before=1, releases_slot=True,
                          candidates=[second, first])
    return p, o, e


class Attribution(unittest.TestCase):
    def test_no_review_on_gap(self):
        _, o, _ = case()
        o['thesis']['state'] = 'INVALIDATED'
        self.assertEqual(review(dict(o, blocked_reason='GAP')), 'UNKNOWN')
        o['clock']['status'] = 'DATA_UNKNOWN'
        self.assertEqual(review(o), 'UNKNOWN')

    def test_native_order_only(self):
        p, o, e = ranked()
        before = deepcopy(e)
        r = compare(p, o, e, T+4*H)
        self.assertEqual(e, before)
        self.assertEqual(r['switch_proof'], 'RANKED')
        summary = aggregate([r, r])
        self.assertAlmostEqual(summary['ranked_switch']['delta_usdt'], 2.7)
        self.assertAlmostEqual(summary['exit_only']['delta_usdt'], -2.)
        self.assertEqual(summary['exit_only']['pairs'], 1)
        # Even a better realized outcome cannot move #2 ahead of #1.
        a = e['replacement']
        for d in (a, a['close']):
            d.update(signal_id='Z:1', symbol='Z_USDT')
        a['close']['price'] = 8.9
        b = compare(p, o, e, T+4*H)
        self.assertEqual(b['status'], 'INCOMPLETE')
        self.assertEqual(aggregate([b])['ranked_switch']['pairs'], 0)
        self.assertAlmostEqual(aggregate([b])['exit_only']['delta_usdt'], -2.)

    def test_untrusted_or_inconsistent_shortlist(self):
        for key, value in [('audited', False), ('complete', False), ('decision_ms', T+H+1),
                           ('free_margin_usdt', 20), ('unprotected_before', 2)]:
            p, o, e = ranked()
            e['shortlist'][key] = value
            self.assertEqual(compare(p, o, e, T+4*H)['status'], 'INCOMPLETE', key)
        for key, value in [('native_rank', 2), ('known_ms', T+H+1), ('other_gates_pass', False),
                           ('blockers', ['MARGIN', 'DEPTH']), ('origin', 'ALTERNATIVE_EXT'),
                           ('route', 'MEMORY_RETEST'), ('order_type', 'LIMIT')]:
            p, o, e = ranked()
            e['shortlist']['candidates'][1][key] = value
            self.assertEqual(compare(p, o, e, T+4*H)['status'], 'INCOMPLETE', key)

    def test_capacity_and_recheck(self):
        p, o, e = ranked()
        s = e['shortlist']
        s.update(free_margin_usdt=30, unprotected_before=2)
        for c in s['candidates']:
            c.update(blockers=['SLOT'], sole_blocker='SLOT')
        e['replacement']['unprotected_after'] = 2
        self.assertEqual(compare(p, o, e, T+4*H)['switch_proof'], 'RANKED')
        s['releases_slot'] = False
        self.assertEqual(compare(p, o, e, T+4*H)['status'], 'INCOMPLETE')
        s['releases_slot'] = True
        e['replacement']['native_recheck'] = False
        self.assertEqual(compare(p, o, e, T+4*H)['status'], 'INCOMPLETE')

    def test_legacy_and_pending_do_not_certify_switch(self):
        p, o, e = case()
        legacy = compare(p, o, e, T+4*H)
        self.assertEqual(legacy['switch_proof'], 'UNVERIFIED_SHORTLIST')
        self.assertEqual(aggregate([legacy])['ranked_switch']['pairs'], 0)
        self.assertIsNone(aggregate([legacy])['delta_usdt'])
        del e['replacement']
        pending = compare(p, o, e, T+4*H)
        self.assertEqual(pending['status'], 'PENDING')
        self.assertAlmostEqual(aggregate([pending])['exit_only']['delta_usdt'], -2.)
        del e['candidate']
        self.assertEqual(aggregate([compare(p, o, e, T+4*H)])['exit_only']['pairs'], 1)
        e['baseline']['close_origin'] = 'MANUAL'
        self.assertEqual(aggregate([compare(p, o, e, T+4*H)])['exit_only']['pairs'], 0)
