"""OFF-only causal DNA reachability hypothesis, no PAPER runtime hook."""
import copy
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import mexc_asset_dna_v171 as dna


def bar(ts,o,h,l,c):
    return SimpleNamespace(ts=ts,open=o,high=h,low=l,close=c)


def fixture(side=1, dip=.0009, zone=True):
    now=1_798_183_000_000
    base=.3554
    start=(now//300000)*300000-30*300000
    five=[bar(start+i*300000,base,base+.0003 if side==1 else base+dip,base-dip if side==1 else base-.0003,base+side*.0001) for i in range(30)]
    start=(now//3600000)*3600000-24*3600000
    hour=[bar(start+i*3600000,.354,.358,.3463 if i==10 else .351,.355) if side==1 else bar(start+i*3600000,.356,.3645 if i==10 else .3595,.352,.355) for i in range(24)]
    z={'kind':'ORDER_BLOCK','side':side,'low':.3539 if side==1 else .3555,'high':.3555 if side==1 else .3563,'known':now-600000}
    c={'symbol':'APT_USDT','side':side,'tick':.0001,'bid':base-.0001 if side==1 else base,'ask':base if side==1 else base+.0001,'entry':base,'stop':base-side*.008,'structural_stop':base-side*.008,'signal_id':'APT:event:limit','v167_route':'SMC_ORDER_BLOCK' if zone else 'ST_M1_SHORT_PULLBACK','order_type':'MARKET'}
    if zone:c['v1686_zone']=z
    return c,([],five,[],hour),[z],now


class TestDnaReachabilityOff(unittest.TestCase):
    def test_no_environment_activation_and_immutable_input(self):
        c,series,z,now=fixture()
        saved=copy.deepcopy((c,series,z))
        off=dna.displaced(c,series,z,now)
        with patch.dict(os.environ,{'ALFA_DNA_REACHABILITY_GUARD':'true'}):
            self.assertEqual(dna.displaced(c,series,z,now),off)
        self.assertEqual((c,series,z),saved)

    def test_unknown_ttl_reuses_native_exact_result(self):
        c,series,z,now=fixture()
        receipt={}
        self.assertEqual(dna.displaced(c,series,z,now,reachability_research=receipt),dna.displaced(c,series,z,now))
        self.assertEqual(receipt['status'],'UNKNOWN')
        self.assertEqual(receipt['screened'],0)

    def test_screen_valid_native_geometry_only(self):
        c,series,z,now=fixture()
        native,why=dna.displaced(c,series,z,now)
        self.assertEqual(why,'V171_DISPLACED_LIMIT')
        receipt={'ttl_seconds':900}
        screened,why=dna.displaced(c,series,z,now,reachability_research=receipt)
        self.assertEqual(why,'V171_DISPLACED_LIMIT')
        self.assertEqual([v['entry'] for v in screened],[.3547])
        self.assertTrue(all(v in native for v in screened))
        self.assertGreater(receipt['screened'],0)
        self.assertEqual(receipt['window_seconds'],900)
        self.assertEqual(receipt['status'],'CONDITIONAL_HISTORICAL_SCREEN')
        self.assertEqual(screened[0]['target_kind'],'SMC_PLACEHOLDER')
        self.assertEqual(screened[0]['limit_ttl_min'],45) # native pre-target placeholder unchanged

    def test_short_executable_bid_and_prefix_invariance(self):
        c,series,z,now=fixture(side=-1,dip=.0012)
        receipt={'ttl_seconds':900}
        out=dna.displaced(c,series,z,now,reachability_research=receipt)
        self.assertTrue(any(v['entry']==.3563 for v in out[0]))
        receipt2={'ttl_seconds':900}
        future=bar((now//300000)*300000,.3554,.5,.1,.3554)
        self.assertEqual(dna.displaced(c,(series[0],series[1]+[future],series[2],series[3]),z,now,reachability_research=receipt2),out)
        self.assertEqual(receipt2,receipt)

    def test_window_never_exceeds_actual_ttl_and_stale_gaps_unknown(self):
        c,series,z,now=fixture()
        five=series[1]
        atr=dna.scale(five)
        for ttl,window in ((480,300),(600,600),(900,900)):
            r=dna.ttl_reach_budget(five,1,atr,now,ttl)
            self.assertEqual(r['window_seconds'],window)
            self.assertLessEqual(r['budget'],4*atr)
        self.assertEqual(dna.ttl_reach_budget(five[:-1],1,atr,now,900)['status'],'UNKNOWN')
        self.assertEqual(dna.ttl_reach_budget(five[:8]+five[9:],1,atr,now,900)['status'],'UNKNOWN')
        self.assertEqual(dna.ttl_reach_budget(five,1,atr,now,True)['status'],'UNKNOWN')
        self.assertEqual(dna.ttl_reach_budget(five,1,atr,now,299)['status'],'UNKNOWN')


if __name__=='__main__':
    unittest.main()
