import os
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import mexc_asset_dna_v171 as dna

def fixture(side):
    now=2000000000//3600000*3600000
    def bars(step):
        out=[]
        for i in range(30):
            lo=97.4 if step==3600000 and i==20 and side==1 else 99.5
            hi=102.6 if step==3600000 and i==20 and side==-1 else 100.5
            out.append(SimpleNamespace(ts=now-(30-i)*step,open=100.,close=100.,low=lo,high=hi))
        return out
    lo,hi=(98.8,99.4) if side==1 else (100.6,101.2)
    c=dict(symbol='SOL_USDT',side=side,tick=.01,bid=100.,ask=100.01,entry=99.4 if side==1 else 100.6,
           stop=97.4 if side==1 else 102.6,tp=104. if side==1 else 96.,signal_id='id',
           v167_route='SMC_ORDER_BLOCK',quote_ts=now-1,quote_valid=True,analysis_fresh=True,
           v1686_zone=dict(kind='ORDER_BLOCK',low=lo,high=hi,known=now-300000,side=side))
    return c,[[],bars(300000),[],bars(3600000)],now

class LimitEntryResearchPR2V2Tests(unittest.TestCase):
    def test_true_off_false_native_geometry_exact_both_sides(self):
        for side in (-1,1):
            c,series,now=fixture(side)
            with patch.dict(os.environ,{},clear=False):
                os.environ.pop('BZU_DNA_PROXIMAL_SHADOW',None)
                off=dna.displaced(c,series,[],now)
            self.assertEqual(len(off[0]),2)
            self.assertEqual({x['v171_entry']['kind'] for x in off[0]},{'ORIGIN_MID','ORIGIN_DISTAL'})
            for flag in ('false','true'):
                with patch.dict(os.environ,{'BZU_DNA_PROXIMAL_SHADOW':flag}):
                    self.assertEqual(dna.displaced(c,series,[],now),off)
    def test_readonly_levels_no_net_cost_or_fill_claim(self):
        for side in (-1,1):
            c,series,now=fixture(side);before=deepcopy((c,series))
            rows=dna.evaluate_origin_levels_research(c,series,[],now)
            self.assertEqual([r['entry_type'] for r in rows],['ORIGIN_PROXIMAL','ORIGIN_MID','ORIGIN_DISTAL'])
            self.assertEqual([r['entry'] for r in rows],[99.4,99.1,98.8] if side==1 else [100.6,100.9,101.2])
            self.assertTrue(all(r['net_rr'] is None and r['status']=='OFFLINE_PRICE_GEOMETRY_ONLY' for r in rows))
            self.assertEqual((c,series),before)
    def test_future_zone_side_conflict_and_quote_unknown(self):
        c,series,now=fixture(1)
        self.assertEqual(dna.evaluate_origin_levels_research({**c,'v1686_zone':{**c['v1686_zone'],'known':now+1}},series,[],now),[])
        self.assertEqual(dna.evaluate_origin_levels_research({**c,'v1686_zone':{**c['v1686_zone'],'side':-1}},series,[],now),[])
        rows=dna.evaluate_origin_levels_research({**c,'quote_ts':now+1},series,[],now)
        self.assertTrue(rows and all(r['dist_ticks'] is None and r['sl'] is None and r['net_rr'] is None for r in rows))
if __name__=='__main__':unittest.main()
