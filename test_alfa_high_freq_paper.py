import os
import unittest
from copy import deepcopy
from unittest.mock import patch
import alfa_clean_profile as clean
import mexc_asset_dna_v171 as dna
import mexc_potential_v1684 as potential
import mexc_signal_gate_v176 as gate
from test_alfa_clean_structural import candidate
from test_dna_limit_reachability import fixture,bar

class HighFreqTests(unittest.TestCase):
    def test_micro_before_merge_both_sides(self):
        n=1800000000000
        for side in (-1,1):
            c=candidate(side)
            def z(p):
                return dict(side=-side,low=p if side==1 else p-.1,high=p+.1 if side==1 else p,step=900000,known=n-900000,kind='FVG',touches=0)
            zones=[z(100+side*.3),z(100+side*.4),z(100+side*2)]
            original=deepcopy((c,zones))
            self.assertEqual(potential.levels(c,([],[],[],[],[]),n,zones,clean_primary=True,high_freq=True)[0]['tp'],100+side*.4)
            self.assertEqual((c,zones),original)
            self.assertEqual(potential.levels(c,([],[],[],[],[]),n,zones,clean_primary=True)[0]['tp'],100+side*.3)

    def test_market_never_displaces(self):
        c,series,z,n=fixture(side=1,zone=True)
        c.update(order_type='MARKET',status='READY',rejection_codes=[])
        self.assertEqual(dna.displaced(c,series,z,n,clean_primary=True,high_freq=True)[0],[])

    def test_scope_requires_authorized_cycle(self):
        import alfa_high_freq_paper as hf
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}):
            self.assertFalse(hf.active())
            with clean.cycle(True):
                self.assertFalse(hf.active())
                with hf.cycle(True):self.assertTrue(hf.active())
                self.assertFalse(hf.active())
            with clean.cycle(True,drain=True),hf.cycle(True):self.assertFalse(hf.active())
        self.assertFalse(hf.active())

    def test_limit_distance_exact(self):
        import alfa_high_freq_paper as hf
        for s in (-1,1):
            c=dict(side=s,order_type='LIMIT',tick=.01,bid=100.,ask=100.,entry=100.-s)
            self.assertTrue(hf.resting(c))
            c['entry']=100.-s*1.01
            self.assertFalse(hf.resting(c))
            c['entry']=100.
            self.assertFalse(hf.resting(c))

if __name__=='__main__':unittest.main()
