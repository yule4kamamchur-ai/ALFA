import unittest
from copy import deepcopy

import alfa_primary_alt_horizon as native
from research.p0_passage import passage, forward, history


T = 1_800_000_000_000
M = 60_000
Q = 15*M


def bars(n=80):
    return [[T+i*Q, 100., 100.2, 99.8, 100.] for i in range(n)]


def candidate():
    known = T+80*Q+1
    return dict(symbol='APT_USDT', signal_event_key=f'APT_USDT:1:EVENT:{(known-1)//300000}',
                signal_known_ts=known, asof_ts=known+10, identity_status='OBSERVED',
                signal_id_sha256='a'*64, route='SMC_FVG', target_origin='ALTERNATIVE_BASE',
                side=1, entry=100., stop=99., tp=102., order_type='LIMIT')


class History(unittest.TestCase):
    def test_native_parity(self):
        from test_alfa_primary_alt_horizon import PricePath
        c, m, h, now = PricePath().fixture()
        receipt = native.verify_alt_horizon(c, m, h, now)
        self.assertEqual(history(c, m)['240']['windows'], receipt['paths'])

    def test_strict_cutoff_gap_and_insufficient(self):
        c = candidate()
        m = bars()
        expected = history(c, m)
        self.assertEqual(expected, history(c, bars(100)))
        self.assertEqual(expected['60']['counts']['TIMEOUT'], 16)
        self.assertEqual(expected['240']['counts']['TIMEOUT'], 4)
        self.assertEqual(expected['720']['counts']['TIMEOUT'], 1)
        self.assertEqual(history(c, m[-36:])['720']['status'], 'INSUFFICIENT_HISTORY')
        self.assertEqual(history(c, m[:21]+m[22:])['240']['status'], 'FRAME_UNKNOWN')
        self.assertEqual(history(dict(c, signal_known_ts=T+80*Q), m)['bars'], 79)

    def test_common_anchors_and_stop_first(self):
        m = bars()
        m[40][2] = 103.
        result = history(candidate(), m)
        self.assertEqual(result['paired'][0]['outcomes'],
                         {'60':'TIMEOUT', '240':'TP', '720':'TP'})
        m[40][3] = 98.
        result = history(candidate(), m)
        self.assertEqual(result['720']['counts']['STOP'], 1)
        self.assertEqual(result['720']['ambiguous'], 1)

    def test_events_not_variants(self):
        c = candidate()
        diag = {'records':[c, c, dict(c, tp=103.), dict(c, route='MEMORY_RETEST'),
                           dict(c, target_origin='ALTERNATIVE_EXT'), dict(c, signal_event_key=None)]}
        candles = [dict(t=t//1000,o=o,h=h,l=l,c=cl) for t,o,h,l,cl in bars()]
        state = dict(main_summary={'decision_audit':{'base_context_diag':diag}},
                     instruments=[dict(symbol='APT_USDT', candles_15m=candles)], updated_ts=c['asof_ts'])
        before = deepcopy(state)
        result = passage(state)
        self.assertEqual(before, state)
        self.assertEqual((result['unique_events'], result['unique_variants'],
                          result['duplicates'],result['excluded']), (1,2,1,3))
        self.assertEqual(passage({})['status'], 'UNAVAILABLE')
        self.assertEqual(passage(dict(state, instruments=[]))['missing_frames'],2)


class Forward(unittest.TestCase):
    def test_delay_unknown_ambiguous_and_short(self):
        c = candidate()
        start = T+81*Q
        m = [[start+i*M,100.,100.1,99.9,100.] for i in range(720)]
        now = start+720*M
        self.assertEqual(forward(dict(c,signal_known_ts=start+1),start,m,now)['60']['status'],'INVALID')
        self.assertEqual(forward(c,start,m,start+59*M)['60']['status'],'PENDING')
        self.assertEqual(forward(c,start,m,now)['720']['status'],'TIMEOUT')
        self.assertEqual(forward(c,start+1,m,now)['60']['status'],'TIMEOUT')
        self.assertEqual(forward(c,start,m[1:],now)['60']['status'],'GAP')
        self.assertEqual(forward(c,start,m[:2]+m[1:],now)['60']['status'],'GAP')
        m[60][2] = 103.
        out = forward(c,start,m,now)
        self.assertEqual(out['60']['status'],'TIMEOUT')
        self.assertEqual(out['240'],dict(status='TP', label_available_ms=start+61*M))
        self.assertEqual(forward(c,start,m,start+60*M)['240']['status'],'PENDING')
        m[60][3] = 98.
        self.assertEqual(forward(c,start,m,now)['240']['status'],'AMBIGUOUS')
        short = dict(c,side=-1,stop=101.,tp=98.)
        m[60][2] = 100.
        self.assertEqual(forward(short,start,m,now)['240']['status'],'TP')

class CausalIntegrity(unittest.TestCase):
    def _state(self, records, n=80):
        c=candidate()
        return dict(main_summary={'decision_audit':{'base_context_diag':{'records':records,'status':'OBSERVED'}}},
                    instruments=[dict(symbol='APT_USDT',candles_15m=[dict(t=t//1000,o=o,h=h,l=l,c=cl) for t,o,h,l,cl in bars(n)])],
                    updated_ts=c['asof_ts'])

    def test_hashed_identity_and_conflicting_provenance_fail_closed(self):
        c=candidate()
        bad=dict(c,signal_id_sha256='fake-id')
        out=passage(self._state([bad]))
        self.assertEqual(out['unique_variants'],0)
        self.assertEqual(out['excluded'],1)
        opposed=dict(c,route='OTHER_ROUTE')
        out=passage(self._state([c,opposed]))
        self.assertEqual(out['unique_variants'],0)
        self.assertEqual(out['conflicts'],1)
        self.assertEqual(out['status'],'INCOMPLETE')

    def test_m15_coverage_denominators(self):
        c=candidate()
        out=passage(self._state([c],80))
        self.assertEqual(out['history_coverage']['720']['minimum_m15_bars'],64)
        self.assertEqual(out['history_coverage']['720']['eligible_windows'],1)
        # A contiguous 63-bar prefix ending at the original signal is short
        # of the strict native 720-minute anchor requirement.
        m=bars()[-63:]
        hist=history(c,m)
        self.assertEqual(hist['720']['status'],'INSUFFICIENT_HISTORY')
        self.assertEqual(hist['720']['counts'],None)

    def test_partial_boundary_proof_only_when_no_barrier_in_full_bar(self):
        c=candidate()
        start=T+81*Q
        fill=start+1000
        h=start+60*M
        m=[[start+i*M,100.,100.1,99.9,100.] for i in range(62)]
        self.assertEqual(forward(c,fill,m,h+1000)['60']['status'],'PENDING')
        self.assertEqual(forward(c,fill,m,h+M)['60'],dict(status='TIMEOUT',label_available_ms=h+M))
        # Whole first minute touches TP, but before/after fill unknown.
        m[0][2]=103.
        self.assertEqual(forward(c,fill,m,h+M)['60']['status'],'PARTIAL_START')
        m[0][2]=100.1
        # A complete post-fill bar is a known first passage.
        m[1][2]=103.
        self.assertEqual(forward(c,fill,m,h+M)['60'],dict(status='TP',label_available_ms=start+2*M))
        m[1][2]=100.1
        # Last enclosing minute touches TP, but may have been after horizon.
        m[60][2]=103.
        self.assertEqual(forward(c,fill,m,h+M)['60']['status'],'PARTIAL_END')
        self.assertEqual(forward(c,fill,m,h+M)['240'],dict(status='TP',label_available_ms=h+M))
