import unittest
from copy import deepcopy
from research.test_p1_thesis import fixture, T, M
from research.p1_shadow import report


def fixture_series():
    p,five,fifteen=fixture()
    one=[dict(t=T//1000+60*i,o=100,h=100,l=100,c=100) for i in range(25)]
    return [dict(updated_ts=T+n*M,instruments=[
        dict(p,chart_candles_1m=one[max(0,n-15):n],candles_5m=five,candles_15m=fifteen)])
        for n in (15,20,25)]


class Replay(unittest.TestCase):
    def test_one_opportunity_per_position_and_no_retroactive_changes(self):
        s=fixture_series()
        saved=deepcopy(s)
        a=report(s)
        self.assertEqual(saved,s)
        self.assertEqual(report(s[:2])['observations'],a['observations'][:2])
        self.assertEqual([x['thesis']['state'] for x in a['observations']],
                         ['AT_RISK','INVALIDATED','NORMAL_PULLBACK'])
        self.assertEqual(a['observations'][-1]['clock']['complete_bars'],25)
        self.assertEqual(a['observations'][-1]['review'],'HOLD')
        self.assertEqual(len(a['episodes']),1)
        self.assertEqual(a['episodes'][0]['status'],'NO_EVIDENCE')
        self.assertIsNone(a['summary']['delta_usdt'])

    def test_conflict_does_not_overwrite_old_clock(self):
        s=deepcopy(fixture_series())
        r=s[1]['instruments'][0]
        r['chart_candles_1m'][0]=dict(r['chart_candles_1m'][0],h=101)
        a=report(s)
        self.assertEqual(a['observations'][0]['clock']['status'],'OBSERVED')
        self.assertEqual(a['observations'][1]['clock']['status'],'DATA_UNKNOWN')

    def test_excludes_changed_entry_data(self):
        s=fixture_series()
        s[1]['instruments'][0]['initial_stop']=95.
        self.assertEqual(report(s)['observations'][1]['review'],'UNKNOWN')
        self.assertEqual(report(s)['episodes'],[])
        with self.assertRaises(ValueError):
            report(s[::-1])

    def test_flat_snapshot_and_no_survivor_backfill(self):
        self.assertEqual(report([dict(updated_ts=T,instruments=[])])['episodes'],[])
        s=fixture_series()
        s[0]['instruments'][0]['chart_candles_1m']=[]
        self.assertIsNone(report(s)['observations'][0]['clock']['volatility_clock'])
