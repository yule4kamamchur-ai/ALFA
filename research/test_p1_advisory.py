from copy import deepcopy
import json
import unittest

from research.p1_advisory import build
from research.test_p1_continuity import extended, M, T


def snap(n,short=False):
    p,f,g=extended(short)
    p.update(quality='OBSERVED_M1',processed_until_ts=T+n*M)
    bars=[dict(t=b['t']+60*i, **{k:b[k] for k in 'ohlc'}) for b in f for i in range(5)]
    item=dict(p,candles_5m=f,candles_15m=g,chart_candles_1m=bars,
              trend_tick_valid=True,analysis_fresh=True)
    return dict(main_profile='V168_PROFIT_5_7',updated_ts=T+n*M,main_status='OK',
                health=dict(status='OK'),main_summary=dict(mode='PAPER_SEPARATE_ACCOUNT'),
                cm_slot=dict(active_positions=[p]),instruments=[item])


class Advisory(unittest.TestCase):
    def test_both_sides_break_persistence_recovery_and_no_writes(self):
        for short in (False,True):
            prior=None
            for n,status in [(15,'WATCH'),(20,'EXIT_RECOMMENDED'),(45,'EXIT_RECOMMENDED'),(50,'PULLBACK')]:
                s=snap(n,short)
                original=deepcopy((s,prior))
                out=build(s,prior)
                self.assertEqual((s,prior),original)
                self.assertEqual(out['positions'][0]['status'],status)
                prior=json.loads(json.dumps(dict(s,p1_advisory=out),allow_nan=False))

    def test_uncertain_or_changed_data_fail_closed(self):
        for bad in ('data_gap','tick','side','signal_id','missing','stale','revision','duplicate'):
            s=snap(20)
            x=s['instruments'][0]
            prior=snap(15)
            prior['p1_advisory']=build(prior,None)
            if bad=='data_gap': s['cm_slot']['active_positions'][0]['data_gap']=True
            if bad=='tick': x['trend_tick_valid']=False
            if bad=='side': x['side']=-1
            if bad=='signal_id': x['signal_id']='another'
            if bad=='missing': x['chart_candles_1m'].pop(17)
            if bad=='stale': x['analysis_fresh']=False
            if bad=='revision': x['candles_5m'][0]['h']+=1
            if bad=='duplicate': s['instruments'].append(x)
            self.assertEqual(build(s,prior)['positions'][0]['status'],'UNKNOWN',bad)

    def test_pending_closed_and_other_profiles_ignored(self):
        s=snap(20)
        for phase in ('CLOSED','PENDING_LIMIT'):
            s['cm_slot']['active_positions'][0]['phase']=phase
            self.assertFalse(build(s,None)['positions'])
        s=snap(20)
        s['main_profile']='other'
        self.assertFalse(build(s,None)['positions'])

    def test_late_attach_only_when_recent_data_complete(self):
        s=snap(20)
        for p in [s['instruments'][0],s['cm_slot']['active_positions'][0]]:
            p.update(opened_ts=T-180*M,placed_ts=T-180*M)
            p['v1686_zone']['known']=T-181*M
        self.assertEqual(build(s,None)['positions'][0]['status'],'UNKNOWN')
        s=snap(20)
        s['instruments'][0]['chart_candles_1m'].pop(0)
        self.assertEqual(build(s,None)['positions'][0]['status'],'UNKNOWN')

    def test_runtime_isolation(self):
        import alfa_runtime
        from unittest.mock import patch
        s=snap(20)
        original=deepcopy(s)
        alfa_runtime._display_p1(s,None,False)
        self.assertEqual(s,original)
        with patch('research.p1_advisory.build',side_effect=RuntimeError()):
            alfa_runtime._display_p1(s,None,True)
        self.assertEqual(s,original)
        alfa_runtime._display_p1(s,None,True)
        self.assertEqual(s.pop('p1_advisory')['positions'][0]['status'],'EXIT_RECOMMENDED')
        self.assertEqual(s,original)

    def test_failed_retest_needs_consistent_intrabar_extremes(self):
        for short in (False,True):
            s=snap(20,short)
            for b in s['instruments'][0]['chart_candles_1m'][15:20]:
                if short:
                    b['l']=101.5
                else:
                    b['h']=98.5
            self.assertEqual(build(s,None)['positions'][0]['status'],'UNKNOWN')
