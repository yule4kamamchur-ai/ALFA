"""OFF-only detector origin preservation proposal.

Actual public SUI predecessor prefix proves the M1 retest detector only.
Original H1/zone source was not retained; no real alternative trade claim.
Hybrid fixture substitutes clearly synthetic H1 and tests native pipeline.
"""
import copy
import os
import unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_asset_dna_v171 as dna
import mexc_entry_v1683 as entries
import mexc_profit_v168 as p
import test_alfa_runtime as stock

NOW=1798189187283
KNOWN=1798189140000
QUOTE_TS=1798189182321
EVENT='SUI_USDT:1:EVENT:5993963'
SOURCE_COMMIT='5bfff815d02f159d2a4de36294410b50cbac3e15'
# Bounded public pre-decision rows ONLY, exact t/OHLCV.
M1=[[1798187340000,0.5942,0.5942,0.5936,0.5937,30690],[1798187400000,0.5937,0.5944,0.5937,0.5944,121051],[1798187460000,0.5944,0.5952,0.5944,0.5949,109718],[1798187520000,0.5949,0.5951,0.594,0.594,35035],[1798187580000,0.594,0.5942,0.5933,0.5937,36875],[1798187640000,0.5937,0.5937,0.5932,0.5932,107018],[1798187700000,0.5932,0.5933,0.5928,0.5932,13254],[1798187760000,0.5932,0.5932,0.5927,0.593,8608],[1798187820000,0.593,0.5933,0.593,0.5933,5679],[1798187880000,0.5933,0.594,0.5931,0.5938,635],[1798187940000,0.5938,0.5938,0.5923,0.5923,17966],[1798188000000,0.5923,0.5931,0.5923,0.5931,1790],[1798188060000,0.5931,0.5932,0.5929,0.5932,118],[1798188120000,0.5932,0.5935,0.5931,0.5933,32432],[1798188180000,0.5933,0.5933,0.5923,0.593,7569],[1798188240000,0.593,0.593,0.5923,0.5923,9569],[1798188300000,0.5923,0.5931,0.5922,0.5927,22792],[1798188360000,0.5927,0.5928,0.5926,0.5926,669],[1798188420000,0.5926,0.5928,0.5926,0.5927,61258],[1798188480000,0.5927,0.5936,0.5927,0.5936,66288],[1798188540000,0.5936,0.5939,0.5935,0.5937,5829],[1798188600000,0.5937,0.5938,0.5933,0.5938,50381],[1798188660000,0.5938,0.5956,0.5938,0.5952,140458],[1798188720000,0.5952,0.5952,0.5942,0.5943,99277],[1798188780000,0.5943,0.5949,0.5943,0.5944,4088],[1798188840000,0.5944,0.5945,0.5938,0.5938,26395],[1798188900000,0.5938,0.5951,0.5938,0.5947,64023],[1798188960000,0.5947,0.5949,0.5945,0.5946,40185],[1798189020000,0.5946,0.5948,0.5946,0.5948,4812],[1798189080000,0.5948,0.5952,0.5948,0.595,26264]]
M5=[[1798179900000,0.5886,0.5892,0.588,0.588,18490],[1798180200000,0.588,0.5891,0.588,0.5887,13235],[1798180500000,0.5887,0.5891,0.5882,0.5889,32552],[1798180800000,0.5889,0.5889,0.588,0.5881,39265],[1798181100000,0.5881,0.5887,0.5878,0.5881,8739],[1798181400000,0.5881,0.5883,0.5874,0.5879,30532],[1798181700000,0.5879,0.5883,0.5878,0.5883,24635],[1798182000000,0.5883,0.5883,0.5874,0.5881,67286],[1798182300000,0.5881,0.5886,0.5879,0.5885,39020],[1798182600000,0.5885,0.5887,0.5882,0.5884,6297],[1798182900000,0.5884,0.5896,0.5882,0.5894,73667],[1798183200000,0.5894,0.5896,0.5884,0.5884,38441],[1798183500000,0.5884,0.5886,0.5848,0.5854,126759],[1798183800000,0.5854,0.5871,0.5854,0.5871,41223],[1798184100000,0.5871,0.5878,0.5869,0.5873,504907],[1798184400000,0.5873,0.5874,0.5856,0.5864,205339],[1798184700000,0.5864,0.5889,0.5864,0.5888,33903],[1798185000000,0.5888,0.5936,0.5886,0.593,952643],[1798185300000,0.593,0.5932,0.5913,0.5913,157804],[1798185600000,0.5913,0.5939,0.5902,0.5936,238960],[1798185900000,0.5936,0.5941,0.5925,0.5931,50137],[1798186200000,0.5931,0.5939,0.5917,0.5918,117755],[1798186500000,0.5918,0.5925,0.5911,0.5923,39064],[1798186800000,0.5923,0.5931,0.592,0.5931,105899],[1798187100000,0.5931,0.5946,0.5931,0.5937,228770],[1798187400000,0.5937,0.5952,0.5932,0.5932,409697],[1798187700000,0.5932,0.594,0.5923,0.5923,46142],[1798188000000,0.5923,0.5935,0.5923,0.5923,51478],[1798188300000,0.5923,0.5939,0.5922,0.5937,156836],[1798188600000,0.5937,0.5956,0.5933,0.5938,320599]]
M15=[[1798129800000,0.5915,0.593,0.5901,0.5901,543988],[1798130700000,0.5901,0.5914,0.5872,0.5874,265543],[1798131600000,0.5874,0.5892,0.5868,0.5868,313573],[1798132500000,0.5868,0.5886,0.5866,0.5869,195383],[1798133400000,0.5869,0.5891,0.5857,0.5879,402262],[1798134300000,0.5879,0.5884,0.5844,0.5859,622158],[1798135200000,0.5859,0.5863,0.5813,0.5829,388721],[1798136100000,0.5829,0.5833,0.5778,0.5795,834760],[1798137000000,0.5795,0.5795,0.5747,0.5753,439753],[1798137900000,0.5753,0.5758,0.5719,0.5758,648020],[1798138800000,0.5758,0.5762,0.5714,0.5722,970765],[1798139700000,0.5722,0.5729,0.5705,0.5715,412085],[1798140600000,0.5715,0.5728,0.5693,0.5718,329036],[1798141500000,0.5718,0.5727,0.5713,0.5719,149217],[1798142400000,0.5719,0.5719,0.5679,0.5692,782416],[1798143300000,0.5692,0.5718,0.5683,0.5714,142161],[1798144200000,0.5714,0.5729,0.5699,0.5726,309724],[1798145100000,0.5726,0.5754,0.5723,0.5747,746684],[1798146000000,0.5747,0.5758,0.573,0.5745,448116],[1798146900000,0.5745,0.5747,0.5725,0.5737,175751],[1798147800000,0.5737,0.5747,0.5731,0.5744,143301],[1798148700000,0.5744,0.5762,0.5743,0.5758,375133],[1798149600000,0.5758,0.579,0.5753,0.5779,201716],[1798150500000,0.5779,0.5859,0.5779,0.5849,389643],[1798151400000,0.5849,0.5859,0.5805,0.5809,629396],[1798152300000,0.5809,0.5843,0.5795,0.5815,669949],[1798153200000,0.5815,0.5839,0.5812,0.5837,722211],[1798154100000,0.5837,0.5841,0.582,0.5824,322023],[1798155000000,0.5824,0.5855,0.5813,0.5846,332566],[1798155900000,0.5846,0.5858,0.5834,0.5834,450031],[1798156800000,0.5834,0.5836,0.5809,0.5814,1892925],[1798157700000,0.5814,0.5834,0.5813,0.5815,365959],[1798158600000,0.5815,0.5816,0.5801,0.5809,1034971],[1798159500000,0.5809,0.5828,0.5808,0.5812,249032],[1798160400000,0.5812,0.584,0.5812,0.5836,467750],[1798161300000,0.5836,0.5836,0.5819,0.5819,505825],[1798162200000,0.5819,0.585,0.5816,0.585,266784],[1798163100000,0.585,0.5856,0.5843,0.5849,237471],[1798164000000,0.5849,0.5869,0.5847,0.5852,279667],[1798164900000,0.5852,0.586,0.5837,0.5839,197120],[1798165800000,0.5839,0.5858,0.5837,0.5844,253115],[1798166700000,0.5844,0.585,0.5826,0.5829,165502],[1798167600000,0.5829,0.5829,0.5811,0.5819,348679],[1798168500000,0.5819,0.5837,0.5816,0.5816,501940],[1798169400000,0.5816,0.5838,0.5812,0.5832,413658],[1798170300000,0.5832,0.5842,0.5825,0.5834,393379],[1798171200000,0.5834,0.5846,0.5832,0.584,404370],[1798172100000,0.584,0.5856,0.584,0.5844,376223],[1798173000000,0.5844,0.5852,0.5834,0.5842,415743],[1798173900000,0.5842,0.585,0.5833,0.5844,201703],[1798174800000,0.5844,0.5874,0.5842,0.5868,528462],[1798175700000,0.5868,0.5893,0.5861,0.5893,265206],[1798176600000,0.5893,0.5915,0.5889,0.5893,216066],[1798177500000,0.5893,0.5901,0.5886,0.5895,186473],[1798178400000,0.5895,0.5916,0.5884,0.5886,244620],[1798179300000,0.5886,0.5892,0.588,0.588,64530],[1798180200000,0.588,0.5891,0.588,0.5881,85052],[1798181100000,0.5881,0.5887,0.5874,0.5883,63906],[1798182000000,0.5883,0.5887,0.5874,0.5884,112603],[1798182900000,0.5884,0.5896,0.5848,0.5854,238867],[1798183800000,0.5854,0.5878,0.5854,0.5864,751469],[1798184700000,0.5864,0.5936,0.5864,0.5913,1144350],[1798185600000,0.5913,0.5941,0.5902,0.5918,406852],[1798186500000,0.5918,0.5946,0.5911,0.5937,373733],[1798187400000,0.5937,0.5952,0.5923,0.5923,507317]]
H4=[[1797609600000,0.5768,0.5905,0.5731,0.5855,None],[1797624000000,0.5855,0.5961,0.5813,0.5904,None],[1797638400000,0.5904,0.6133,0.5904,0.6091,None],[1797652800000,0.6091,0.6186,0.6071,0.6159,None],[1797667200000,0.6159,0.6248,0.614,0.6172,None],[1797681600000,0.6172,0.6178,0.6009,0.6022,None],[1797696000000,0.6022,0.6036,0.5917,0.6018,None],[1797710400000,0.6018,0.6119,0.5993,0.6101,None],[1797724800000,0.6101,0.6104,0.5909,0.5969,None],[1797739200000,0.5969,0.5982,0.5915,0.5949,None],[1797753600000,0.5949,0.5974,0.5918,0.5934,None],[1797768000000,0.5934,0.6074,0.5854,0.5923,None],[1797782400000,0.5923,0.599,0.5908,0.5933,None],[1797796800000,0.5933,0.5972,0.5743,0.5848,None],[1797811200000,0.5848,0.5862,0.5755,0.5825,None],[1797825600000,0.5825,0.5873,0.5793,0.5829,None],[1797840000000,0.5829,0.5832,0.568,0.571,None],[1797854400000,0.571,0.5721,0.5637,0.5664,None],[1797868800000,0.5664,0.568,0.5586,0.5606,None],[1797883200000,0.5606,0.5653,0.554,0.5595,None],[1797897600000,0.5595,0.5628,0.5534,0.5619,None],[1797912000000,0.5619,0.5636,0.5473,0.5512,None],[1797926400000,0.5512,0.5628,0.5492,0.5562,None],[1797940800000,0.5562,0.557,0.5495,0.5547,None],[1797955200000,0.5547,0.556,0.5444,0.5521,None],[1797969600000,0.5521,0.5964,0.5499,0.5775,None],[1797984000000,0.5775,0.5781,0.5534,0.5568,None],[1797998400000,0.5568,0.5654,0.556,0.5618,None],[1798012800000,0.5618,0.5703,0.5601,0.563,None],[1798027200000,0.563,0.5684,0.5519,0.5605,None],[1798041600000,0.5605,0.5762,0.5604,0.5715,None],[1798056000000,0.5715,0.5738,0.5654,0.5734,None],[1798070400000,0.5734,0.5739,0.5684,0.5698,None],[1798084800000,0.5698,0.5755,0.5674,0.5746,None],[1798099200000,0.5746,0.5828,0.5745,0.5804,None],[1798113600000,0.5804,0.5944,0.5741,0.5913,None],[1798128000000,0.5913,0.5942,0.5693,0.5719,None],[1798142400000,0.5719,0.5859,0.5679,0.5834,None],[1798156800000,0.5834,0.5869,0.5801,0.5834,None],[1798171200000,0.5834,0.5936,0.5832,0.5913,None]]

def native_rows(rows):
    return [sc.Bar(*v) for v in rows]

def hybrid_series():
    # Synthetic H1 just to exercise actual native target/geometry gates.
    # This is NOT reconstructed SUI H1 and is not a historical opportunity.
    start=(NOW//3600000)*3600000-24*3600000
    hour=[]
    for i in range(24):
        mid=.585+i*.0004
        lo=.5811 if i==18 else mid-.0018
        hour.append(sc.Bar(start+i*3600000,mid-.0005,mid+.0015,lo,mid+.0005,1000.))
    # Public H4 chart has no volume; synthetic fixture volume only, never evidence.
    four=[sc.Bar(*v[:5],1000.) if v[5] is None else sc.Bar(*v) for v in H4]
    return (native_rows(M1),native_rows(M5),native_rows(M15),hour,four)

def fixture_base(spec):
    # Synthetic contract metadata with actual original public quote; the
    # missing actual H1/contract source means no factual economic verdict.
    h=stock.TwoRiskSlotsTests();h.p=p;h.NOW=NOW
    b=h.candidate('SUI_USDT',side=1,order='LIMIT')
    b.update(entry=.5952,stop=.5804,tp=.6248,risk=.0148,tick=.0001,bid=.5951,ask=.5952,
             price=.5952,quote_ts=QUOTE_TS,quote_valid=True,analysis_fresh=True,trend_tick_valid=True,
             contract_spec=dict(contractSize=1,volUnit=1,minVol=1,maxVol=600000,maxLeverage=10),
             funding_rate=0.,funding_pct=0.,funding_regime='NEUTRAL',
             setup='ST_LIMIT_RETEST',setup_ua='synthetic fixture',family='TREND_PULLBACK',
             valid=True,rejection_codes=[],volume_24h=1000000.,rvol=1.,range_pos=.5)
    h.liquidation_fixture(b)
    b.update(bid=.5951,ask=.5952,price=.5952,quote_ts=QUOTE_TS)
    return b

def prepare_retest(base,series,spec):
    rows,reasons=entries.select(sc,base,{},NOW,m1=series[0],m5=series[1],m15=series[2],h1=series[3],spec=spec,defer_target=True)
    hit=[x for x in rows if x['setup']==entries.RETEST]
    if len(hit)!=1:
        raise AssertionError(f'Native hybrid detector did not confirm {reasons}')
    raw=hit[0]
    c=p.prepare(sc,base,raw,[],[],{},NOW,*series[:4],spec)
    if not c:raise AssertionError('Native hybrid prepare returned no candidate')
    return raw,c

class DetectorRetestOriginOff(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ)
        self.env.start();self.addCleanup(self.env.stop)
        stock.a._paper_environment()
        os.environ.pop('GITHUB_RUN_ID',None)
        os.environ['GITHUB_SHA']='a'*40
        self.spec=sc.instrument_spec('SUI_USDT')
        self.base=fixture_base(self.spec)
        self.series=hybrid_series()

    def test_actual_public_prefix_only_no_H1_holds(self):
        m1=native_rows(M1)
        self.assertEqual(m1[-1].ts+60000,KNOWN)
        t=entries.short_pullback(m1,1,.0001,sc.atr)
        self.assertIsNotNone(t)
        self.assertEqual(t['pullback_bars'],2);self.assertAlmostEqual(t['atr'],.0007)
        self.assertAlmostEqual(t['level'],.5947);self.assertAlmostEqual(t['anchor'],.5945)
        self.assertEqual(t['known'],KNOWN)
        self.assertLessEqual(max(.0002,.1*t['atr']),.5952-t['level'])
        self.assertLessEqual(.5952-t['level'],t['atr'])
        # Exact public prefix cannot substitute missing native H1/zone proof.
        raw_hint=dict(self.base,v167_route=entries.RETEST,status='READY')
        missing=(m1,self.series[1],self.series[2],[],self.series[4])
        out=dna.detector_retest_origin_proposal(sc,raw_hint,missing,[],NOW,base=self.base,consumed={},spec=self.spec)
        self.assertEqual(out['status'],'HOLD_NATIVE_H1_UNKNOWN');self.assertEqual(out['additional'],[])

    def test_native_hybrid_detector_preserved_only_explicit_proposal(self):
        raw,c=prepare_retest(self.base,self.series,self.spec)
        self.assertEqual(raw['signal_known_ts'],KNOWN)
        self.assertAlmostEqual(raw['entry'],.5947)
        before=copy.deepcopy((c,self.series,self.base))
        baseline,why=dna.displaced(c,self.series,[],NOW)
        self.assertNotIn(.5947,[a['entry'] for a in baseline])  # old generic path
        out=dna.detector_retest_origin_proposal(sc,c,self.series,[],NOW,base=self.base,consumed={},spec=self.spec)
        self.assertEqual(out['baseline'],baseline)
        self.assertEqual(out['status'],'NATIVE_ORIGIN_CANDIDATE_ONLY',out)
        self.assertEqual([a['entry'] for a in out['additional']],[.5947])
        extra=out['additional'][0]
        self.assertEqual(extra['v171_entry']['kind'],'ORIGIN_RETEST')
        self.assertEqual(extra['v171_entry']['known'],KNOWN)
        self.assertEqual(extra['target_kind'],'SMC_PLACEHOLDER')
        self.assertEqual(extra['order_type'],'LIMIT')
        self.assertTrue(extra['alpha_limit_strict'])
        self.assertLessEqual(.012,extra['risk']/extra['entry']);self.assertLessEqual(extra['risk']/extra['entry'],.03)
        self.assertEqual((c,self.series,self.base),before)
        # Existing B definition and no-opt-in path are untouched.
        receipt={'ttl_seconds':900}
        a=dna.displaced(c,self.series,[],NOW,reachability_research=receipt)
        self.assertEqual(a,dna.displaced(c,self.series,[],NOW,reachability_research={'ttl_seconds':900}))
        self.assertEqual(dna.displaced(c,self.series,[],NOW,_confirmed_detector_retest=raw),([], 'V171_DETECTOR_RETEST_PROOF_UNKNOWN'))
        bad=copy.deepcopy(c);bad['retest_level']+=.0001
        with self.assertRaises(ValueError):
            dna.displaced(c,self.series,[],NOW,reachability_research={'ttl_seconds':900},_confirmed_detector_retest=raw)
        self.assertEqual(dna.detector_retest_origin_proposal(sc,bad,self.series,[],NOW,base=self.base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_DETECTOR_NOT_CONFIRMED')
        # A future bar cannot establish the native retest source.
        future=sc.Bar((NOW//60000)*60000,.595,.8,.1,.5,1.)
        self.assertEqual(dna.detector_retest_origin_proposal(sc,c,(self.series[0]+[future],*self.series[1:]),[],NOW,base=self.base,consumed={},spec=self.spec),out)

    def test_hybrid_extra_traverses_actual_native_pipeline(self):
        # Explicit synthetic replay only. The native candidate generator is
        # the sole injection; no target, rank, gate, sizing or admission mock.
        # Full H1/contract truth of original SUI remains UNKNOWN.
        with patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW-1)*1000000):
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=NOW,memory={},apply_locks=False,primary_profit=True)
        row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
        base={**row,**self.base}
        base.update(symbol='SUI_USDT',quote_valid=True,analysis_fresh=True,trend_tick_valid=True)
        for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),self.series):
            rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in bars]
            base[key]=rs;base.setdefault('_potential_series',{})[tf]=rs
        state['instruments']=[base]
        # Use the same frozen prepared input, not the stock fixture's old tick/quote overlay.
        state['_v164_inputs']['SUI_USDT']={**copy.deepcopy(base),'_alpha_candidates':[]}
        seed=dict(_v168_asof=NOW,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
        native_displaced=dna.displaced;native_targets=p.potential_targets
        seen=[];target_calls=[]
        def inject(c,series,zones,now,**kw):
            if c.get('v167_route')!=entries.RETEST:return native_displaced(c,series,zones,now,**kw)
            with patch.object(dna,'displaced',native_displaced):
                result=dna.detector_retest_origin_proposal(sc,c,series,zones,now,base=base,consumed={},spec=self.spec)
            seen.append(result)
            return result['baseline']+result['additional'],result['baseline_reason']
        def observe_target(c,series,now,zones=()):
            out=native_targets(c,series,now,zones)
            if c.get('v167_route')==entries.RETEST and (c.get('v171_entry') or {}).get('kind')=='ORIGIN_RETEST':
                target_calls.append((c['entry'],[(v['entry'],v['stop'],v['tp']) for v in out]))
            return out
        results=[];before_calls=len(calls)
        for proposed in (False,True):
            x=copy.deepcopy(state);b=copy.deepcopy(seed)
            with patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW-1)*1000000),patch.object(dna,'displaced',side_effect=inject if proposed else native_displaced),patch.object(p,'potential_targets',side_effect=observe_target):
                out=p.update(sc,b,x,x.pop('_v164_inputs'),allow_new=True,flow=x.pop('_v164_flow'))
            results.append((b,out))
        self.assertEqual(len(calls),before_calls)  # no external market fetch
        self.assertTrue(seen,[v[1].get('v168',{}).get('SUI_USDT',{}).get('entry_routes') for v in results]);self.assertTrue(any(v['additional'] for v in seen),seen)
        self.assertTrue(any(e==.5947 for e,_ in target_calls),target_calls)
        # The actual native update owns every downstream decision; we don't
        # turn the synthetic candidate into an actual PAPER outcome.
        for b,out in results:
            self.assertEqual(out['mode'],'PAPER_SEPARATE_ACCOUNT')
            for active in p.positions(b):
                self.assertGreaterEqual(active['sizing']['v168_net_tp_usd']+1e-7,10)
                self.assertLessEqual(active['sizing']['portfolio_reserved_risk_usd'],7.5+1e-7)
                self.assertLessEqual(active['expires_ts']-active['placed_ts'],900000)
        print('DETECTOR_ORIGIN_SYNTHETIC_NATIVE_TARGETS',target_calls)
        print('DETECTOR_ORIGIN_SYNTHETIC_ACTUAL_ADMISSIONS',[v[1]['admissions'] for v in results])


# Purely generated SMC source to exercise the same native detector,
# not a reconstruction of any market event or prospective result.
SMC_NOW=1798200000000


def smc_fixture_series():
    def rows(n,step,ohlc):
        return [sc.Bar(SMC_NOW-n*step+i*step,*ohlc,1000.) for i in range(n)]
    one=rows(40,60000,(.6000,.6002,.5998,.6000))
    five=rows(30,300000,(.5904,.5952,.5856,.5904))
    five[-3]=sc.Bar(five[-3].ts,.5904,.6012,.5898,.6000,1000.)
    five[-2]=sc.Bar(five[-2].ts,.6000,.6030,.5982,.6000,1000.)
    five[-1]=sc.Bar(five[-1].ts,.6000,.6024,.5988,.6000,1000.)
    fifteen=rows(30,900000,(.6000,.6050,.5960,.6000))
    hour=rows(30,3600000,(.6000,.6072,.5904,.6000))
    hour[-8]=sc.Bar(hour[-8].ts,.6000,.6072,.5832,.6000,1000.)
    # An earlier complete high is a natural target candidate for this
    # generated series. It is not a fitted real price.
    hour[-18]=sc.Bar(hour[-18].ts,.6200,.6380,.6150,.6250,1000.)
    four=rows(20,14400000,(.6000,.6300,.5850,.6000))
    return (one,five,fifteen,hour,four)


class DetectorSmcOriginOff(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ)
        self.env.start();self.addCleanup(self.env.stop)
        stock.a._paper_environment()
        os.environ.pop('GITHUB_RUN_ID',None)
        os.environ['GITHUB_SHA']='a'*40
        self.spec=sc.instrument_spec('SUI_USDT')
        self.base=fixture_base(self.spec)
        self.base.update(price=.6000,bid=.5999,ask=.6000,quote_ts=SMC_NOW-1000)
        if isinstance(self.base.get('liquidation_metadata'),dict):
            self.base['liquidation_metadata']['received_ts']=SMC_NOW-2000
        if isinstance(self.base.get('liquidation_mark'),dict):
            self.base['liquidation_mark'].update(exchange_ts=SMC_NOW-1000,received_ts=SMC_NOW-500,fair_price=.6000,bid=.5999,ask=.6000)
        self.series=smc_fixture_series()

    def detector_inputs(self,base,series):
        import mexc_smc_v1686 as smc
        import mexc_early_v1687 as early
        zones=smc.structure_map(series,SMC_NOW,float(base['tick']),symbol=base['symbol'])
        _,_,local=early.select(sc,base,{},SMC_NOW,m1=series[0],m5=series[1],m15=series[2],h1=series[3],spec=self.spec)
        rows,reasons=smc.select(sc,base,series,self.spec,SMC_NOW,{},zones,local=local)
        hits=[r for r in rows if r['setup']=='SMC_ACCUMULATION' and r['side']==1 and r['order_type']=='LIMIT']
        self.assertEqual(len(hits),1,(reasons,zones))
        raw=hits[0]
        self.assertEqual(raw['retest_level'],raw['v1686_zone']['high'])
        return raw,zones

    def test_native_generated_smc_proximal_exact_zone_and_source(self):
        raw,zones=self.detector_inputs(self.base,self.series)
        c={**raw,'v167_route':raw['setup']}
        before=copy.deepcopy((c,self.series,zones,self.base))
        baseline,why=dna.displaced(c,self.series,zones,SMC_NOW)
        out=dna.detector_smc_origin_proposal(sc,c,self.series,zones,SMC_NOW,base=self.base,consumed={},spec=self.spec)
        self.assertEqual(out['baseline'],baseline)
        self.assertEqual(out['status'],'NATIVE_ORIGIN_CANDIDATE_ONLY',out)
        self.assertEqual(len(out['additional']),1,out)
        extra=out['additional'][0]
        self.assertEqual(extra['entry'],raw['retest_level'])
        self.assertEqual(extra['v171_entry']['kind'],'ORIGIN_PROXIMAL')
        self.assertEqual(extra['v171_entry']['known'],raw['signal_known_ts'])
        self.assertEqual(extra['target_kind'],'SMC_PLACEHOLDER')
        self.assertGreaterEqual(extra['risk']/extra['entry'],.012)
        self.assertLessEqual(extra['risk']/extra['entry'],.03)
        self.assertEqual((c,self.series,zones,self.base),before)
        self.assertEqual(dna.displaced(c,self.series,zones,SMC_NOW,_confirmed_smc_origin=raw),([], 'V171_DETECTOR_SMC_PROOF_UNKNOWN'))
        with self.assertRaises(ValueError):
            dna.displaced(c,self.series,zones,SMC_NOW,_confirmed_smc_origin=raw,reachability_research={'ttl_seconds':900})
        wrong=copy.deepcopy(c);wrong['retest_level']-=raw['tick']
        self.assertEqual(dna.detector_smc_origin_proposal(sc,wrong,self.series,zones,SMC_NOW,base=self.base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_DETECTOR_NOT_CONFIRMED')
        altered=copy.deepcopy(zones);altered[0]['known']-=60000
        self.assertEqual(dna.detector_smc_origin_proposal(sc,c,self.series,altered,SMC_NOW,base=self.base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_ZONE_SOURCE_UNKNOWN')
        future=sc.Bar(SMC_NOW,.6,.9,.1,.7,1000.)
        self.assertEqual(dna.detector_smc_origin_proposal(sc,c,(self.series[0]+[future],*self.series[1:]),zones,SMC_NOW,base=self.base,consumed={},spec=self.spec),out)

    def test_generated_smc_proximal_enters_only_the_native_pipeline(self):
        # No synthetic admission override: inject only the separately scoped
        # detached generator, and call the same native target/economics path.
        with patch('time.time',return_value=SMC_NOW/1000),patch('time.time_ns',return_value=(SMC_NOW-1)*1000000):
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=SMC_NOW,memory={},apply_locks=False,primary_profit=True)
        row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
        base={**row,**self.base}
        base.update(symbol='SUI_USDT',quote_valid=True,analysis_fresh=True,trend_tick_valid=True)
        for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),self.series):
            rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in bars]
            base[key]=rs;base.setdefault('_potential_series',{})[tf]=rs
        state['instruments']=[base]
        state['_v164_inputs']['SUI_USDT']={**copy.deepcopy(base),'_alpha_candidates':[]}
        seed=dict(_v168_asof=SMC_NOW,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
        native_displaced=dna.displaced;native_targets=p.potential_targets
        seen=[];target_calls=[]
        def inject(c,series,zones,now,**kw):
            if c.get('v167_route')!='SMC_ACCUMULATION':return native_displaced(c,series,zones,now,**kw)
            with patch.object(dna,'displaced',native_displaced):
                result=dna.detector_smc_origin_proposal(sc,c,series,zones,now,base=base,consumed={},spec=self.spec)
            seen.append(result)
            return result['baseline']+result['additional'],result['baseline_reason']
        def observe(c,series,now,zones=()):
            out=native_targets(c,series,now,zones)
            if (c.get('v171_entry') or {}).get('kind')=='ORIGIN_PROXIMAL':
                target_calls.append((c['entry'],[(v['entry'],v['stop'],v['tp']) for v in out]))
            return out
        results=[];before_calls=len(calls)
        for proposed in (False,True):
            x=copy.deepcopy(state);b=copy.deepcopy(seed)
            with patch('time.time',return_value=SMC_NOW/1000),patch('time.time_ns',return_value=(SMC_NOW-1)*1000000),patch.object(dna,'displaced',side_effect=inject if proposed else native_displaced),patch.object(p,'potential_targets',side_effect=observe):
                out=p.update(sc,b,x,x.pop('_v164_inputs'),allow_new=True,flow=x.pop('_v164_flow'))
            results.append((b,out))
        self.assertEqual(len(calls),before_calls)
        self.assertTrue(any(v['additional'] for v in seen),seen)
        self.assertTrue(any(rows for e,rows in target_calls),target_calls)
        for b,out in results:
            self.assertEqual(out['mode'],'PAPER_SEPARATE_ACCOUNT')
            for active in p.positions(b):
                self.assertGreaterEqual(active['sizing']['v168_net_tp_usd']+1e-7,10)
                self.assertLessEqual(active['sizing']['portfolio_reserved_risk_usd'],7.5+1e-7)
                self.assertLessEqual(active['expires_ts']-active['placed_ts'],900000)
        print('SMC_ORIGIN_GENERATED_NATIVE_TARGETS',target_calls)
        print('SMC_ORIGIN_GENERATED_NATIVE_ADMISSIONS',[v[1]['admissions'] for v in results])

if __name__=='__main__':unittest.main()
