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

    def test_m15_native_market_prefix_and_order(self):
        import alfa_high_freq_paper as hf
        now=1800000000000
        for side in (-1,1):
            c=candidate(side)
            c.update(status='READY',rejection_codes=[],entry=100.,stop=100.-side*.5,
                     structural_stop=100.-side*.5,ask=100. if side==1 else 100.01,
                     bid=99.99 if side==1 else 100.,signal_id='fixture',signal_event_key='fixture-event')
            five=[bar(now-(20-i)*300000,100.,100.1,99.9,100.) for i in range(20)]
            m15=[bar(now-(20-i)*900000,100.,100.7 if side==-1 and i==10 else 100.1,
                     99.3 if side==1 and i==10 else 99.9,100.) for i in range(20)]
            series=([],five,m15,[],[])
            saved=deepcopy((c,series))
            self.assertIsNone(dna.market_variant_reason(c,series,now,clean_primary=True)[0])
            x,why=dna.market_variant_reason(c,series,now,clean_primary=True,high_freq=True)
            self.assertIsNotNone(x,why)
            self.assertEqual(x['order_type'],'MARKET')
            self.assertTrue(.006<=x['risk']/x['entry']<.012)
            self.assertEqual(x[hf.KEY]['anchor_tf'],'M15')
            self.assertEqual(x[hf.KEY]['anchor_known'],m15[10].ts+2700000)
            future=bar(now,100.,101.,99.,100.)
            self.assertEqual(x,dna.market_variant_reason(c,([],five,m15+[future],[],[]),now,clean_primary=True,high_freq=True)[0])
            self.assertEqual((c,series),saved)
            self.assertFalse(hf.registered(x))
            broken=m15[:-1]
            self.assertIsNone(dna.market_variant_reason(c,([],five,broken,[],[]),now,clean_primary=True,high_freq=True)[0])

    def test_retained_funded_receipt_ttl_rollback_and_cooldown(self):
        import alfa_high_freq_paper as hf
        import mexc_profit_v168 as p
        import atlas_cooldown
        from test_alfa_clean_rr_policy import CleanRRPolicy
        fx=CleanRRPolicy(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        c=fx.candidate(gain=2.5,distance=.8);now=fx.now
        c.update(order_type='LIMIT',alpha_limit_strict=True,limit_ttl_min=60,stop=99.2,risk=.8,tp=102.5,
                 tick=.01,structural_stop=99.5,signal_event_key='fixture-hf-event',bid=100.01,ask=100.02)
        from alfa_primary_liquidation import capture_mark
        # Fixture supplies the real native quote & liquidation metadata.
        fx.fx.fx.fx.native_target(c)
        c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
        c.update(bid=100.01,ask=100.02)
        c['liquidation_mark']=capture_mark(dict(symbol=c['symbol'],timestamp=now-100,bid1=c['bid'],ask1=c['ask'],fairPrice=100.02),now-100)
        with patch.dict(os.environ,{'HIGH_FREQ_PAPER':'true','ALFA_CLEAN_ECONOMICS_V2':'true'}),clean.cycle(True),hf.cycle(True):
            self.assertIsNotNone(clean.final_reason(c))
            hf.issue(c,99.3,now-900000,.1,99.5,now)
            self.assertIsNone(clean.final_reason(c))
            z=p.size(c,fx.book,primary_final=True)
            self.assertIsNotNone(z,c.get('alpha_execution_reason'))
            self.assertGreaterEqual(z['v168_net_tp_usd'],10.)
            self.assertLessEqual(z['portfolio_reserved_risk_usd'],8.25)
            a=fx.fx.fx.fx.put(c,'PENDING_LIMIT',sizing=z);a.update(placed_ts=now,expires_ts=now+hf.TTL_MS,clean_profile=clean.PROFILE)
            self.assertTrue(p._valid_primary_leverage_record(a,z))
            old={'phase':'PENDING_LIMIT','opened_ts':None,'placed_ts':now,'expires_ts':now+900000}
            self.assertEqual(gate.cap_pending_expiry([a,old],now+120000),0)
            k=fx.book['_v167_slots'][0]
            history={'_v167_slots':[k],k+'_history':[dict(symbol=c['symbol'],side=c['side'],placed_ts=now)]}
            self.assertTrue(atlas_cooldown.cooling(history,c,now+3599999))
            self.assertFalse(atlas_cooldown.cooling(history,c,now+3600000))
        self.assertTrue(p._valid_primary_leverage_record(a,z))
        self.assertIsNone(p.pending_policy_reason(a))
        self.assertTrue(atlas_cooldown.cooling(history,c,now+3600000))
        self.assertEqual(gate.cap_pending_expiry([a,old],now+240000),0)
        self.assertEqual(a['expires_ts'],now+3600000)
        self.assertIsNotNone(clean.final_reason(c))
        bad=deepcopy(a);bad[hf.KEY]['anchor_tf']='H1'
        self.assertFalse(p._valid_primary_leverage_record(bad,bad['sizing']))
        self.assertEqual(gate.cap_pending_expiry([bad],now+240000),1)
        self.assertEqual(bad['expires_ts'],now+900000)

if __name__=='__main__':unittest.main()
