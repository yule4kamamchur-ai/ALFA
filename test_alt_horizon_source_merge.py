"""Exact-distance structural source preservation; no changed price levels."""
import unittest
from types import SimpleNamespace
from copy import deepcopy
import mexc_potential_v1684 as pot
import alfa_primary_alt_horizon as h


def bars(step, now, pivot, side=1):
    end=(now//step)*step-step
    return [SimpleNamespace(ts=end-(29-i)*step,open=100.,close=100.,
             high=(pivot if i==15 and side==1 else 100.5),
             low=(pivot if i==15 and side==-1 else 99.5))
            for i in range(30)]


class TestAltHorizonSourceMerge(unittest.TestCase):
    NOW=1_798_100_000_000

    def test_exact_same_distance_long_short_m15_h1(self):
        for side in (1,-1):
            for sources in ((h.M15,), (h.H1,), (h.M15,h.H1)):
                with self.subTest(side=side, sources=sources):
                    p=100.+side*4.
                    series=[bars(step,self.NOW,p if step in (300000,*sources) else 100.+side*.6,side) for step in pot.STEPS[:4]]
                    c={'entry':100.,'side':side,'tick':.01,'risk':2.}
                    off=pot.zones(c,series,self.NOW,capture_alt=False)
                    on=pot.zones(c,series,self.NOW,capture_alt=True)
                    self.assertEqual([{k:v for k,v in z.items() if k!=h.SOURCE} for z in on],off)
                    z=next(z for z in on if z['distance']==4.)
                    self.assertEqual(z['strength'],max(sources))
                    src=z[h.SOURCE]
                    self.assertEqual(src['step'],min(sources))
                    self.assertEqual(src['distance'],4.)
                    self.assertEqual(src['native_level'],p)
                    self.assertEqual(src['confirmed_ms'],src['center_ts']+2*src['step'])
                    self.assertFalse(any(h.SOURCE in z for z in off))

    def test_near_different_level_never_donates_source(self):
        for side in (1,-1):
            p=100.+side*4.
            for higher in (h.M15,h.H1):
                with self.subTest(side=side,higher=higher):
                    series=[bars(step,self.NOW,p if step==300000 else p+side*.01 if step==higher else 100.+side*.6,side) for step in pot.STEPS[:4]]
                    c={'entry':100.,'side':side,'tick':.01,'risk':2.}
                    near=next(z for z in pot.zones(c,series,self.NOW,capture_alt=True) if z['distance']==4.)
                    self.assertEqual(near['strength'],higher)
                    self.assertNotIn(h.SOURCE,near)

    def test_source_preserves_native_target_and_real_causal_proof(self):
        # Same past-only price-path fixture used by the existing verifier.
        # Build a matching M5 pivot, and preserve native M15 provenance.
        start=3600000*500000
        m=[[start+i*h.M15,80+i*.5,80+i*.5+.3,80+i*.5-.3,80+i*.5] for i in range(60)]
        m[40][2]=102.
        hr=[[start+i*h.H1,80+i*2,80+i*2+.6,80+i*2-.6,80+i*2] for i in range(15)]
        signal=start+60*h.M15+1;now=signal+200
        def ns(rows):
            return [SimpleNamespace(ts=t,open=o,high=hi,low=lo,close=c) for t,o,hi,lo,c in rows]
        series=[[],bars(300000,now,102.),ns(m),ns(hr)]
        c=dict(symbol='LTC_USDT',signal_event_key='evt',signal_id='sig',side=1,
            entry=100.,stop=99.,risk=1.,tp=101.8,order_type='MARKET',tick=.01,
            target_kind='NATIVE_TEST',signal_known_ts=signal,v167_route='ST_M15_CONTROL')
        before=deepcopy(c)
        old=pot.levels(c,series,now,capture_alt=False)
        new=pot.levels(c,series,now,capture_alt=True)
        self.assertEqual(c,before)
        self.assertEqual([{k:v for k,v in q.items() if k!=h.SOURCE} for q in new],old)
        alt=next(q for q in new if q['tp']==102.)
        self.assertEqual((alt['entry'],alt['stop'],alt['tp']),(100.,99.,102.))
        src=alt[h.SOURCE]
        self.assertEqual(src['step'],h.M15)
        alt.update(v168_tp_band='BASE',primary_target_origin='ALTERNATIVE_BASE')
        alt['primary_target_frozen']=[alt[k] for k in h.FIELDS]
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:signal+100}],True):
            h.issue(alt,series[2],series[3],now,src)
            self.assertTrue(h.live_verified(alt))
            self.assertEqual(alt[h.PROOF]['status'],'OBSERVED_CONDITIONAL_PRICE_PATH')
            self.assertTrue(any(v[3]=='TP' for v in alt[h.PROOF]['paths']))
            self.assertFalse(h.live_verified({**alt,'primary_target_origin':'ALTERNATIVE_EXT'}))
            self.assertFalse(h.live_verified({**alt,'tp':102.01}))
        self.assertFalse(h.live_verified(alt))


if __name__=='__main__':unittest.main()
