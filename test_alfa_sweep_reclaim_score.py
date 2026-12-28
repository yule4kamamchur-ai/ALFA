"""Frozen detector-source sweep/reclaim scoring, observation only."""
import copy
import unittest
from types import SimpleNamespace as Bar
from unittest.mock import patch
import mexc_hybrid as hybrid
import mexc_smc_v1686 as smc
import atlas_intraday as pilot
import mexc_multi_scanner as scanner
from test_atlas_intraday import fixture as adaptive_fixture, NOW
from alfa_sweep_reclaim_score import sweep_features

TICK=.01

def candle(ts,o,h,l,c,side,vol=100):
    if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
    return Bar(ts=ts,open=o,high=h,low=l,close=c,volume=vol)

def history(step,side,*,mss=False):
    now=NOW//step*step
    rows=[candle(now-(24-i)*step,100,101,99,100,side) for i in range(24)]
    rows[-1]=candle(rows[-1].ts,99.6,101.7,98.5,101.5,side,160) if mss else candle(rows[-1].ts,99.8,101,98.5,100.8,side,160)
    return rows,now

def legacy(side,tf='M5'):
    step=60000 if tf=='M1' else 300000
    rows,now=history(step,side)
    with patch.dict('os.environ',{'BZU_V177_STRICT_GEOMETRY':'true'}):
        source=hybrid.detect(rows,side=side,atr=scanner.atr(rows[:-1]),tick=TICK,min_rvol=1.1,
            trend=False,zone=None,timeframe=tf)
    c=next(x for x in source if x['setup']=='M5_LIQUIDITY_SWEEP_RECLAIM')
    c.update(side=side,tick=TICK,symbol='SUI_USDT',signal_known_ts=now,v167_route='LIQUIDITY_SWEEP')
    series=(rows,[],[],[],[]) if tf=='M1' else ([],rows,[],[],[])
    return c,series,now

def zone(side,step):
    rows,now=history(step,side,mss=True)
    series=[[],[],[],[],[]];series[(300000,900000,3600000,14400000).index(step)+1]=rows
    z=next(x for x in smc.structure_map(series,now,TICK) if x['kind']=='SWEEP_MSS' and x['side']==side and x['known']==now)
    c=dict(symbol='SUI_USDT',setup='SMC_SWEEP_MSS',v167_route='SMC_SWEEP_MSS',family='LIQUIDITY_SWEEP',side=side,tick=TICK,
        signal_known_ts=now,trigger_tf='M1',trigger_ts=now-60000,v1686_zone=z)
    return c,tuple(series),now

class SweepScore(unittest.TestCase):
    def test_actual_native_legacy_both_sides_and_timeframes(self):
        for tf in ('M1','M5'):
            scores=[]
            for side in (1,-1):
                c,series,now=legacy(side,tf);before=copy.deepcopy((c,series))
                r=sweep_features(c,series,now)
                self.assertEqual(r['sweep_source'],'LEGACY_HYBRID')
                self.assertEqual(r['sweep_tf'],tf)
                self.assertAlmostEqual(r['sweep_penetration_atr'],.25)
                self.assertEqual(r['sweep_reclaim_delay_bars'],0)
                self.assertAlmostEqual(r['sweep_wick_rejection'],1.3/2.5)
                self.assertAlmostEqual(r['sweep_score'],.40*.25+.35+.25*(1.3/2.5))
                self.assertEqual((c,series),before);scores.append(r['sweep_score'])
            self.assertAlmostEqual(scores[0],scores[1])

    def test_actual_native_smc_formation_four_scales(self):
        for step in (300000,900000,3600000,14400000):
            out=[]
            for side in (1,-1):
                c,series,now=zone(side,step);r=sweep_features(c,series,now)
                self.assertEqual(r['sweep_source'],'NATIVE_SMC_SWEEP_MSS')
                self.assertAlmostEqual(r['sweep_penetration_atr'],.25)
                self.assertEqual(r['sweep_reclaim_delay_bars'],0)
                self.assertAlmostEqual(r['sweep_wick_rejection'],1.1/3.2)
                out.append(r['sweep_score'])
            self.assertAlmostEqual(out[0],out[1])

    def test_actual_adaptive_reclaim_delay(self):
        for side in (1,-1):
            base,series=adaptive_fixture(side)
            c=pilot.detect(base,series,NOW,{},scanner.instrument_spec('SUI_USDT'),clean_primary=False)[0]
            c['v167_route']='SMC_SWEEP_MSS'
            r=sweep_features(c,series,NOW)
            self.assertEqual(r['sweep_source'],'ADAPTIVE_SWEEP_RECLAIM')
            self.assertEqual(r['sweep_tf'],'M1')
            self.assertEqual(r['sweep_reclaim_delay_bars'],1)
            self.assertGreater(r['sweep_penetration_atr'],0)
            self.assertGreaterEqual(r['sweep_score'],0)
            self.assertLessEqual(r['sweep_score'],1)

    def test_adaptive_tied_sweep_uses_native_first_and_future_is_inert(self):
        for side in (1,-1):
            base,series=adaptive_fixture(side)
            m,f,*_=series;b=m[-2];a=m[-3]
            m[-2]=scanner.Bar(b.ts,b.open,b.high if side==1 else a.high,
                              a.low if side==1 else b.low,b.close,b.volume)
            c=pilot.detect(base,series,NOW,{},scanner.instrument_spec('SUI_USDT'),clean_primary=False)[0]
            c['v167_route']='SMC_SWEEP_MSS'
            self.assertEqual(c['v171_entry']['sweep_ts'],a.ts)
            score=sweep_features(c,series,NOW)
            self.assertEqual(score['sweep_source'],'ADAPTIVE_SWEEP_RECLAIM')
            extended=(m+[candle(NOW,100,150,50,100,side)],f+[candle(NOW,100,150,50,100,side)],*series[2:])
            self.assertEqual(score,sweep_features(c,extended,NOW+3600000))
            forged=copy.deepcopy(c);forged['v171_entry']['sweep_ts']=b.ts
            self.assertIsNone(sweep_features(forged,series,NOW)['sweep_score'])
            self.assertIsNone(sweep_features(c,(m[:-4]+m[-3:],f,*series[2:]),NOW)['sweep_score'])

    def test_future_and_gap_and_mismatched_proof(self):
        for factory,args in ((legacy,(1,'M5')),(legacy,(-1,'M1')),(zone,(1,3600000)),(zone,(-1,300000))):
            c,series,now=factory(*args)
            expected=sweep_features(c,series,now)
            step=(60000,300000,900000,3600000,14400000)
            future=tuple(rows+[candle(now,100,150,50,100,1)] if rows else [] for rows in series)
            self.assertEqual(sweep_features(c,future,now+step[-1]),expected)
            idx=next(i for i,r in enumerate(series) if r);broken=list(series);broken[idx]=series[idx][:-3]+series[idx][-2:]
            self.assertIsNone(sweep_features(c,broken,now)['sweep_score'])
            conflict=list(series);conflict[idx]=series[idx][:-2]+[series[idx][-2]]+series[idx][-2:]
            self.assertIsNone(sweep_features(c,conflict,now)['sweep_score'])
            invalid=copy.deepcopy(c)
            if 'v1686_zone' in invalid:invalid['v1686_zone']['low']+=.01
            else:invalid['retest_level']+=.01
            self.assertIsNone(sweep_features(invalid,series,now)['sweep_score'])
            self.assertIsNone(sweep_features(c,series,now-1)['sweep_score'])
            self.assertIsNone(sweep_features(dict(c,trigger_ts=c['trigger_ts']+1),series,now)['sweep_score'])
            self.assertIsNone(sweep_features(dict(c,v167_route='SMC_FVG'),series,now)['sweep_score'])

    def test_missing_and_non_finite_no_exception_or_fake_neutral_score(self):
        c,series,now=legacy(1)
        for invalid in (None,{},dict(c,side=True),dict(c,tick=float('nan')),dict(c,signal_known_ts=True),dict(c,research_variant='MEMORY_RETEST')):
            self.assertIsNone(sweep_features(invalid,series,now)['sweep_score'])
        self.assertIsNone(sweep_features(c,None,now)['sweep_score'])
        self.assertIsNone(sweep_features(c,series,None)['sweep_score'])

if __name__=='__main__':unittest.main()
