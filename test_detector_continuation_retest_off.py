"""OFF-only detector-owned LOCAL_M5_CONTINUATION retest. Generated fixtures only."""
import copy
import os
import unittest
from unittest.mock import patch
import mexc_multi_scanner as sc
import mexc_asset_dna_v171 as dna
import mexc_early_v1687 as early
import mexc_profit_v168 as p
import test_alfa_runtime as stock

NOW=1798200000000


def generated_series():
    def bars(n,step,fn):
        return [sc.Bar(NOW-n*step+i*step,*fn(i),1000.) for i in range(n)]
    m1=bars(40,60000,lambda i:(.5965,.5969,.5962,.5965))
    m5=bars(30,300000,lambda i:(.5890,.5900,.5880,.5890))
    for j,close in zip(range(25,29),(.5920,.5930,.5940,.5950)):
        m5[j]=sc.Bar(m5[j].ts,close-.0005,close+.0010,close-.0010,close,1000.)
    m5[-1]=sc.Bar(m5[-1].ts,.5950,.5972,.5947,.5968,1000.)
    def m15bar(i):
        close=.5400+i*.00085
        return close-.0007,close+.0006,close-.0011,close
    m15=bars(64,900000,m15bar)
    def h1bar(i):
        close=.5600+i*.0014
        return close-.0010,close+.0022,close-.0022,close
    h1=bars(30,3600000,h1bar)
    h1[-8]=sc.Bar(h1[-8].ts,.5880,.5940,.5814,.5908,1000.)
    h1[-18]=sc.Bar(h1[-18].ts,.5780,.6380,.5750,.5800,1000.)
    # Separate generated structural high within the native BASE band; retain
    # the more distant structural high as an EXT rejection test.
    h1[-13]=sc.Bar(h1[-13].ts,.5840,.6310,.5810,.5850,1000.)
    h4=bars(20,14400000,lambda i:(.5850,.6200,.5600,.5900))
    h4[-8]=sc.Bar(h4[-8].ts,.5850,.6380,.5600,.5900,1000.)
    return m1,m5,m15,h1,h4


def synthetic_base():
    h=stock.TwoRiskSlotsTests();h.p=p;h.NOW=NOW
    b=h.candidate('SUI_USDT',side=1,order='LIMIT')
    b.update(entry=.5970,stop=.5814,tp=.6380,risk=.0156,tick=.0001,bid=.5969,ask=.5970,price=.5970,
             quote_ts=NOW,quote_valid=True,analysis_fresh=True,trend_tick_valid=True,
             contract_spec=dict(contractSize=1,volUnit=1,minVol=1,maxVol=600000,maxLeverage=10),
             funding_rate=0.,funding_pct=0.,funding_regime='NEUTRAL',valid=True,rejection_codes=[],
             volume_24h=1000000.,rvol=1.,range_pos=.5)
    h.liquidation_fixture(b)
    b.update(bid=.5969,ask=.5970,price=.5970,quote_ts=NOW)
    # Generated native mark must bind to exactly the generated bid/ask.
    # stock.liquidation_fixture had bid=ask=entry, not the supplied spread.
    import alfa_primary_liquidation as liq
    b['liquidation_mark']=liq.capture_mark(dict(symbol=b['symbol'],timestamp=NOW,
        bid1=b['bid'],ask1=b['ask'],fairPrice=b['price']),NOW)
    return b


class DetectorContinuationRetestOff(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ);self.env.start();self.addCleanup(self.env.stop)
        stock.a._paper_environment()
        os.environ.pop('GITHUB_RUN_ID',None);os.environ['GITHUB_SHA']='a'*40
        os.environ['ALFA_PAPER_CAT_A_GUARDS']='true'
        os.environ.pop('ALFA_LIMIT_CONTINUATION_NATIVE_RETEST_ENABLED',None)
        self.spec=sc.instrument_spec('SUI_USDT')
        self.base=synthetic_base();self.series=generated_series()

    def exact_detector(self,base,series):
        rows,reasons,_=early.select(sc,base,{},NOW,m1=series[0],m5=series[1],m15=series[2],h1=series[3],spec=self.spec)
        hits=[x for x in rows if x['setup']==early.CONTINUATION and x['order_type']=='LIMIT' and x['side']==1]
        self.assertEqual(len(hits),1,reasons)
        return hits[0]

    def test_exact_native_detector_level_and_regime_only(self):
        raw=self.exact_detector(self.base,self.series)
        c={**raw,'v167_route':raw['setup']}
        self.assertEqual(raw['retest_level'],.596)
        self.assertEqual(raw['signal_known_ts'],NOW)
        before=copy.deepcopy((c,self.series,self.base))
        baseline=dna.displaced(c,self.series,[],NOW)
        result=dna.detector_continuation_retest_proposal(sc,c,self.series,[],NOW,base=self.base,consumed={},spec=self.spec)
        self.assertEqual((result['baseline'],result['baseline_reason']),baseline)
        self.assertEqual(result['status'],'NATIVE_ORIGIN_CANDIDATE_ONLY',result)
        self.assertEqual(len(result['additional']),1)
        extra=result['additional'][0]
        self.assertEqual(extra['entry'],raw['entry'])
        self.assertEqual(extra['v171_entry']['known'],NOW)
        self.assertEqual(extra['target_kind'],'SMC_PLACEHOLDER')
        self.assertTrue(extra['alpha_limit_strict'])
        self.assertLessEqual(extra['stop'],raw['structural_stop'])
        self.assertEqual((c,self.series,self.base),before)
        self.assertEqual(dna.displaced(c,self.series,[],NOW,_confirmed_continuation_retest_token=raw),([], 'V171_CONTINUATION_RETEST_PROOF_UNKNOWN'))
        with self.assertRaises(ValueError):
            dna.displaced(c,self.series,[],NOW,_confirmed_continuation_retest_token=raw,reachability_research={'ttl_seconds':900})
        bad=copy.deepcopy(c);bad['retest_level']-=.0001
        self.assertEqual(dna.detector_continuation_retest_proposal(sc,bad,self.series,[],NOW,base=self.base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_DETECTOR_NOT_CONFIRMED')
        future=sc.Bar(NOW,.60,.90,.10,.80,1000.)
        self.assertEqual(dna.detector_continuation_retest_proposal(sc,c,(self.series[0]+[future],*self.series[1:]),[],NOW,base=self.base,consumed={},spec=self.spec),result)
        self.assertEqual(dna.detector_continuation_retest_proposal(sc,c,(self.series[0],self.series[1],self.series[2],[],self.series[4]),[],NOW,base=self.base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_H1_UNKNOWN')

    def test_short_mirror_and_consumed_gap_fail_closed(self):
        # Mirror generated inputs, not market history. Exact native detector
        # must independently confirm the SHORT retest before any proposal.
        def mirror(b):
            return sc.Bar(b.ts,round(1.2-b.open,7),round(1.2-b.low,7),round(1.2-b.high,7),round(1.2-b.close,7),b.volume)
        series=tuple([mirror(b) for b in rows] for rows in self.series)
        base={**self.base,'bid':.6030,'ask':.6031,'price':.6030}
        rows,reasons,_=early.select(sc,base,{},NOW,m1=series[0],m5=series[1],m15=series[2],h1=series[3],spec=self.spec)
        hits=[r for r in rows if r['setup']==early.CONTINUATION and r['side']==-1 and r['order_type']=='LIMIT']
        self.assertEqual(len(hits),1,reasons)
        raw=hits[0];c={**raw,'v167_route':raw['setup']}
        out=dna.detector_continuation_retest_proposal(sc,c,series,[],NOW,base=base,consumed={},spec=self.spec)
        self.assertEqual(out['status'],'NATIVE_ORIGIN_CANDIDATE_ONLY',out)
        self.assertEqual(out['additional'][0]['entry'],raw['entry'])
        self.assertGreaterEqual(out['additional'][0]['stop'],raw['structural_stop'])
        consumed={raw['signal_event_key']:NOW}
        self.assertEqual(dna.detector_continuation_retest_proposal(sc,c,series,[],NOW,base=base,consumed=consumed,spec=self.spec)['status'],'HOLD_NATIVE_DETECTOR_NOT_CONFIRMED')
        broken=(series[0][:-1],*series[1:])
        self.assertEqual(dna.detector_continuation_retest_proposal(sc,c,broken,[],NOW,base=base,consumed={},spec=self.spec)['status'],'HOLD_NATIVE_DETECTOR_NOT_CONFIRMED')

    def test_native_generated_alternative_economics_and_gate_pipeline(self):
        with patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW+100)*1000000):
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
        state['_v164_inputs']['SUI_USDT']={**copy.deepcopy(base),'_alpha_candidates':[]}
        seed=dict(_v168_asof=NOW,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
        native_proposal=dna.detector_continuation_retest_proposal;native_targets=p.potential_targets;native_size=p.size
        seen=[];targets=[];funded=[];pilot_blocks=[]
        marker='LOCAL_M5_CONTINUATION_NATIVE_RETEST'
        flag='ALFA_LIMIT_CONTINUATION_NATIVE_RETEST_ENABLED'
        def marked(c):return (c.get('v178_context') or {}).get('entry_model')==marker
        def proposal(*args,**kw):
            c=args[1]
            self.assertEqual(c.get('v167_route'),early.CONTINUATION)
            self.assertEqual(c.get('order_type'),'LIMIT')
            result=native_proposal(*args,**kw)
            seen.append(result)
            return result
        native_pilot=p.alt_trend_pilot.filter_pool
        def pilot(candidates,frames,now,**kw):
            kept,blocked,report=native_pilot(candidates,frames,now,**kw)
            pilot_blocks.extend((c.get('entry'),c.get('tp'),blocked[id(c)]) for c in candidates if marked(c) and id(c) in blocked)
            return kept,blocked,report
        def target(c,series,now,zones=()):
            out=native_targets(c,series,now,zones)
            if marked(c):
                self.assertEqual(c.get('v167_route'),early.CONTINUATION)
                self.assertEqual((c.get('v171_entry') or {}).get('kind'),'ORIGIN_RETEST')
                targets.extend((v['entry'],v['stop'],v['tp'],v.get('primary_target_origin')) for v in out)
            return out
        def size(c,book,cap=None,**kw):
            out=native_size(c,book,cap,**kw)
            if marked(c) and not kw.get('research'):
                funded.append((c.get('entry'),c.get('stop'),c.get('tp'),c.get('limit_ttl_min'),p._primary_funded_preview_money_ok(c,out),out,c.get('alpha_execution_reason'),c.get('primary_target_origin')))
            return out
        results=[];enrollments=[];before_calls=len(calls)
        for proposed, aligned in ((False,False),(None,False),(True,False),(True,True)):
            if proposed is None:os.environ.pop(flag,None)
            else:os.environ[flag]='true' if proposed else 'false'
            x=copy.deepcopy(state);b=copy.deepcopy(seed)
            if aligned:
                from mexc_microstructure_v164 import REST_DEPTH_LAYOUT
                x['instruments'][0]['v178_relative']={
                    'asof':NOW//900000*900000,'z30':.3,'z60':.4,'z240':.6,'turn':.1}
                x['_v164_flow']['SUI_USDT']={
                    'depth_ts':NOW-200,'depth_received_ts':NOW-100,
                    'best_bid':.5969,'best_ask':.5970,'depth_layout':REST_DEPTH_LAYOUT,
                    'depth_count_imbalance':0.,'depth_qty_imbalance':0.}
            observed={'probes':[],'pair_selected':[],'pair_candidates':[]}
            def ident(c):
                return (c.get('signal_id'),c.get('entry'),c.get('stop'),c.get('tp'),(c.get('v178_context') or {}).get('entry_model'))
            def probe_spy(book,c,t):
                observed['probes'].append(ident(c));return original_probe(book,c,t)
            def pair_spy(book,selected,candidates,t):
                candidates=list(candidates)
                observed['pair_selected'].extend(map(ident,selected))
                observed['pair_candidates'].extend(map(ident,candidates))
                return original_pair(book,selected,iter(candidates),t)
            original_probe=p.probe_start;original_pair=p.paired.register_candidates
            n=len(seen)
            with patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW+100)*1000000),patch.object(dna,'detector_continuation_retest_proposal',side_effect=proposal),patch.object(p,'potential_targets',side_effect=target),patch.object(p,'size',side_effect=size),patch.object(p.alt_trend_pilot,'filter_pool',side_effect=pilot),patch.object(p,'probe_start',side_effect=probe_spy),patch.object(p.paired,'register_candidates',side_effect=pair_spy):
                out=p.update(sc,b,x,x.pop('_v164_inputs'),allow_new=True,flow=x.pop('_v164_flow'))
            if proposed is not True:self.assertEqual(len(seen),n)
            enrollments.append(observed);results.append((b,out))
        self.assertEqual(len(calls),before_calls)
        self.assertEqual(results[0],results[1])
        self.assertEqual(enrollments[0],enrollments[1])
        self.assertTrue(any(v['additional'] for v in seen),seen)
        self.assertTrue(enrollments[0]['probes'] or enrollments[0]['pair_candidates'])
        self.assertEqual(enrollments[0],enrollments[2])
        for observed in enrollments:
            for entries in observed.values():self.assertFalse(any(v[-1]==marker for v in entries),observed)
        self.assertTrue(targets,targets)
        self.assertTrue(any(v[3] in ('NATIVE_BASE','NATIVE_DETECTOR') for v in targets),targets)
        self.assertTrue(funded,funded)
        passed=[row for row in funded if row[4] and row[5] and row[7] in ('NATIVE_BASE','NATIVE_DETECTOR')]
        self.assertTrue(passed,[(r[:5],r[6:],None if r[5] is None else (r[5].get('v168_net_tp_usd'),r[5].get('portfolio_reserved_risk_usd'))) for r in funded])
        for e,sl,tp,ttl,ok,z,reason,origin in passed:
            self.assertIn(origin,('NATIVE_BASE','NATIVE_DETECTOR'))
            self.assertGreaterEqual((tp-e)/(e-sl),2-1e-9)
            self.assertGreaterEqual(z['v168_net_tp_usd'],10)
            self.assertLessEqual(z['portfolio_reserved_risk_usd'],7.5+1e-8)
            self.assertLessEqual(z['v168_net_rr_usd'],5+1e-8)
            self.assertTrue(0<ttl<=15)
        for b,out in results:
            self.assertEqual(out['mode'],'PAPER_SEPARATE_ACCOUNT')
            for active in p.positions(b):
                self.assertGreaterEqual(active['sizing']['v168_net_tp_usd']+1e-7,10)
                self.assertLessEqual(active['sizing']['portfolio_reserved_risk_usd'],7.5+1e-7)
                self.assertLessEqual(active['expires_ts']-active['placed_ts'],900000)
        print('CONTINUATION_RETEST_GENERATED_NATIVE_TARGETS',targets)
        print('CONTINUATION_RETEST_GENERATED_FUNDED_PREVIEW',[(r[:5],r[6:],None if r[5] is None else (r[5]['v168_net_tp_usd'],r[5]['portfolio_reserved_risk_usd'])) for r in funded])
        opt=[v for v in results[-1][1]['v168']['SUI_USDT']['target_options']
             if v.get('route')==early.CONTINUATION and (v.get('v171_entry') or {}).get('kind')=='ORIGIN_RETEST']
        self.assertTrue(opt,opt)
        self.assertEqual(pilot_blocks,[(.596,.631,p.alt_trend_pilot.UNAVAILABLE)])
        self.assertEqual([out['admissions'] for _,out in results],[0,0,0,1])
        active,=p.positions(results[-1][0])
        self.assertEqual(active['phase'],'PENDING_LIMIT')
        self.assertEqual((active['entry'],active['initial_stop'],active['tp']),(.596,.5805,.631))
        self.assertEqual(active['primary_depth_admission']['status'],'PASS')
        self.assertEqual(active['expires_ts']-active['placed_ts'],900000)
        print('CONTINUATION_RETEST_GENERATED_PRIMARY_PILOT_BLOCKS',pilot_blocks)
        print('CONTINUATION_RETEST_GENERATED_NATIVE_OPTIONS',[(v.get('entry'),v.get('tp'),v.get('reason'),v.get('admission'),v.get('eligible'),v.get('money_ok')) for v in opt])
        print('CONTINUATION_RETEST_GENERATED_FINAL_REJECTIONS',results[-1][1]['v168']['SUI_USDT'].get('rejections'))
        print('CONTINUATION_RETEST_GENERATED_NATIVE_ADMISSIONS',[x[1]['admissions'] for x in results])

if __name__=='__main__':unittest.main()
