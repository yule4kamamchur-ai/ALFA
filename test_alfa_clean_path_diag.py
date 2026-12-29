"""Passive clean-path diagnostic: read-only exact native fixtures, zero added GET."""
import os,json,unittest
from copy import deepcopy
from unittest.mock import patch
from test_alfa_atr_raw_detector_fixture import phase2_fixture
import mexc_profit_v168 as p


KEY='clean_path_diagnostics'
FLAG='ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED'

class CleanPathDiagnostics(unittest.TestCase):
    def test_native_on_off_exact_state_and_transport(self):
        for atr in (False, True):
            with patch.dict(os.environ,{FLAG:'false'}):
                off,book_a,gets_a=phase2_fixture(enabled=atr)
            with patch.dict(os.environ,{FLAG:'true'}):
                on,book_b,gets_b=phase2_fixture(enabled=atr)
            self.assertNotIn(KEY,off)
            out=on[KEY]
            self.assertEqual(out['status'],'OBSERVED')
            self.assertEqual(out['observed'],on['decision_audit']['raw_candidates'])
            self.assertEqual(out['omitted'],0)
            self.assertEqual(out['raw_admitted'],1)
            self.assertEqual(out['raw_admitted_omitted'],0)
            self.assertGreater(out['clean_ref_targets'],0)
            paths=[x for x in out['records'] if x['canonical_route']=='BREAKOUT_RETEST' and x['clean_targets']>0]
            self.assertEqual(len(paths),1)
            self.assertEqual(paths[0]['market_reason'],'OK')
            self.assertEqual(paths[0]['target_outcomes']['clean']['ADMITTED'],1)
            self.assertEqual(gets_a,gets_b)
            self.assertEqual(len(gets_a),2)
            self.assertEqual(len(p.positions(book_b)),1)
            # Entire book and summary identity except additive passive receipt.
            clean_b=deepcopy(book_b); clean_b['last_summary'].pop(KEY)
            clean_on=deepcopy(on);clean_on.pop(KEY)
            self.assertEqual(clean_b,book_a);self.assertEqual(clean_on,off)
            json.dumps(out,allow_nan=False)

    def test_observer_fault_keeps_trading_unchanged(self):
        import alfa_clean_path_diag as diag
        with patch.dict(os.environ,{FLAG:'false'}):
            off,book_a,gets_a=phase2_fixture(enabled=True)
        with patch.dict(os.environ,{FLAG:'true'}),patch.object(diag,'_reason',side_effect=ValueError('test bad observer input')):
            on,book_b,gets_b=phase2_fixture(enabled=True)
        self.assertEqual(on[KEY]['status'],'INCOMPLETE')
        b=deepcopy(book_b);b['last_summary'].pop(KEY)
        on=deepcopy(on);on.pop(KEY)
        self.assertEqual(b,book_a);self.assertEqual(on,off);self.assertEqual(gets_a,gets_b)


class CleanPathDetails(unittest.TestCase):
    def trace(self):
        import alfa_clean_path_diag as d
        c=d.Cycle(1)
        rec=c.begin(1,'SUI_USDT','LIQUIDITY_SWEEP',{'signal_event_key':'private:must-not-leak','signal_id':'raw:must-not-leak','side':1,'order_type':'MARKET'})
        c.mark(rec,scope='ALLOWED',prepare='READY',dna_path='ACTIVE')
        return d,c,rec

    def test_nearest_known_below_band_is_not_missing_target(self):
        import mexc_potential_v1684 as potential
        from test_alfa_clean_structural import candidate,zone,NOW
        d,c,rec=self.trace()
        c.mark(rec,entries_before_retry=1,entries_after_retry=1)
        with d.scope(c,rec,'target'),patch.object(potential,'zones',return_value=[zone(3.),zone(5.)]):
            self.assertEqual(p.potential_targets(candidate(),([],[],[],[]),NOW,clean_primary=True),[])
        c.classify(rec)
        out=c.report([],[])
        self.assertEqual(rec['generation_reason'],'NO_CLEAN_TARGETS')
        self.assertEqual(rec['checks']['target'],{'NEAREST_OBSERVED_TARGET_FOUND':1,'NEAREST_TARGET_R_BAND_NONE':1})
        self.assertEqual(rec['nearest_targets'][0]['gross_rr'],1.5)
        self.assertIsNone(rec['nearest_targets'][0]['band'])
        self.assertNotIn('must-not-leak',json.dumps(out))
        with d.scope(c,rec,'target'),patch.object(potential,'zones',return_value=[]):
            self.assertEqual(p.potential_targets(candidate(),([],[],[],[]),NOW,clean_primary=True),[])
        self.assertEqual(rec['checks']['target']['NO_REACHABLE_OBSERVED_TARGET'],1)

    def test_exact_invalidation_and_anchor_reasons_both_sides(self):
        import mexc_asset_dna_v171 as dna
        from test_dna_limit_reachability import fixture
        for side in (-1,1):
            d,c,rec=self.trace()
            raw,series,z,now=fixture(side=side,zone=False)
            raw.update(v167_route='LIQUIDITY_SWEEP',setup='M5_LIQUIDITY_SWEEP_RECLAIM',
                       structural_stop=.34 if side==1 else .37)
            with d.scope(c,rec,'limit'):
                actual,why=dna.displaced(raw,series,z,now,clean_primary=True)
            self.assertEqual(actual,[])
            self.assertEqual(why,'V171_NO_DISPLACED_STRUCTURE')
            self.assertGreater(rec['checks']['limit']['H1_ORIGINAL_INVALIDATION_BUFFER_BLOCKED'],0)
            with d.scope(c,rec,'market'):
                actual,why=dna.market_variant_reason(dict(raw,status='READY',rejection_codes=[]),series,now,clean_primary=True)
            self.assertIsNone(actual)
            self.assertEqual(why,'V171_MKT_NO_H1_ANCHOR_IN_BAND')
            self.assertGreater(rec['checks']['market']['H1_ORIGINAL_INVALIDATION_BUFFER_BLOCKED'],0)

    def test_bounded_full_aggregate_and_sanitization(self):
        import alfa_clean_path_diag as d
        c=d.Cycle(10)
        for i in range(d.MAX_RECORDS+3):
            rec=c.begin(i,'SUI_USDT','LIQUIDITY_SWEEP',{'side':1,'order_type':'MARKET','signal_event_key':'private-key:'+str(i)})
            c.mark(rec,scope='DUPLICATE_RAW')
            c.classify(rec)
        out=c.report([],[])
        self.assertEqual(out['recorded'],d.MAX_RECORDS)
        self.assertEqual(out['omitted'],3)
        self.assertEqual(out['generation_reasons'],{'DUPLICATE_RAW':d.MAX_RECORDS+3})
        self.assertEqual(out['status'],'OBSERVED')
        self.assertNotIn('private-key',json.dumps(out))
        self.assertEqual(len(out['records'][0]['event_sha256']),64)
        self.assertIsNone(d.make_cycle(10,ordinary=False,clean_scope=True))

    def test_prepare_not_ready_reason_native_predicate(self):
        import mexc_profit_v167 as prev
        d,c,rec=self.trace()
        with d.scope(c,rec,'prepare'):
            x=prev.prepare(None,{},dict(status='WATCH'),[],[],{},1,[],[],[],[],{}, {},supertrend_route=True,clean_primary=True)
        self.assertIsNone(x)
        self.assertEqual(rec['checks']['prepare'],{'PREPARE_DETECTOR_NOT_READY':1})

    def test_exact_floor_and_ceiling_reason_explains_existing_predicate(self):
        import alfa_clean_path_diag as d
        d,c,rec=self.trace()
        with d.scope(c,rec,'limit'):
            d.h1_refusal(99.,1.,100.,.9,.012,.030)
            d.h1_refusal(96.,4.,100.,.9,.012,.030)
            d.h1_refusal(98.,2.,100.,-.1,.012,.030)
        self.assertEqual(rec['checks']['limit'],dict(H1_STOP_BELOW_MIN_1_2_PCT=1,H1_STOP_ABOVE_MAX_3_PCT=1,H1_STOP_WRONG_QUOTE_SIDE=1))

class ExactGeometryTelemetry(unittest.TestCase):
    def trace(self, now):
        import alfa_clean_path_diag as d
        c=d.Cycle(now)
        rec=c.begin(1,'SUI_USDT','SMC_ORDER_BLOCK',
            {'side':1,'order_type':'MARKET','signal_event_key':'private-opaque-id'})
        return d,c,rec

    def test_exact_representative_not_merged_group_and_same_price_sources(self):
        from test_alfa_clean_structural import candidate
        from test_dna_limit_reachability import bar
        import mexc_potential_v1684 as potential
        now=1800000000000;step=300000
        for side in (-1,1):
            c=candidate(side)
            # A crossed M5 pivot is the closest representative. A nearby
            # untouched H4 zone joins its group but not its exact source.
            # An H1 opposing zone at the exact same price remains separately
            # attributed. Its touches cannot prove a historical crossing.
            high=(101.,101.2,102.,101.3,101.1,102.15)
            m5=[bar(now-(len(high)-i)*step,100.,h,99.5,100.5) if side==1
                else bar(now-(len(high)-i)*step,100.,100.5,200.-h,99.5)
                for i,h in enumerate(high)]
            def zone(dist,tf,touches,kind):
                level=100.+side*dist
                lo,hi=(level,level+.2) if side==1 else (level-.2,level)
                return dict(kind=kind,side=-side,low=lo,high=hi,step=tf,touches=touches,known=now-tf)
            zones=[zone(2.,3600000,1,'FVG'),zone(2.15,14400000,0,'ORDER_BLOCK')]
            series=([],m5,[],[],[])
            expected=potential.levels(c,series,now,zones,clean_primary=True)
            saved=deepcopy((c,series,zones))
            d,cycle,rec=self.trace(now)
            with d.scope(cycle,rec,'target'):
                observed=potential.levels(c,series,now,zones,clean_primary=True)
                self.assertEqual(observed,expected)
            with d.scope(cycle,rec,'target'):
                self.assertEqual(p.potential_targets(c,series,now,zones,clean_primary=True),[])
            self.assertEqual((c,series,zones),saved)
            row=rec['nearest_targets'][0]
            self.assertEqual(row['tp_price'],100.+side*2)
            self.assertEqual(row['source_status'],'OBSERVED')
            self.assertEqual(row['target_origin'],'STRUCTURAL_REPRESENTATIVE')
            rep=row['representative'];self.assertEqual(rep['source_type'],'SWING')
            self.assertEqual(rep['timeframe'],'M5')
            self.assertEqual(rep['source_price'],100.+side*2)
            self.assertEqual(rep['pivot_center_ms'],now-4*step)
            self.assertEqual(rep['confirmed_ms'],now-step)
            self.assertIs(rep['native_crossed'],True)
            self.assertIs(rep['native_untouched'],False)
            other=row['same_price_other_sources'];self.assertEqual(len(other),1)
            self.assertEqual(other[0]['timeframe'],'H1')
            self.assertEqual(other[0]['source_type'],'OPPOSING_ZONE')
            self.assertEqual(other[0]['zone_kind'],'FVG')
            self.assertEqual(other[0]['zone_touch_count'],1)
            self.assertIsNone(other[0]['native_crossed'])
            self.assertIs(other[0]['native_untouched'],False)
            self.assertEqual(row['merged_group']['strongest_timeframe'],'H4')
            self.assertIs(row['merged_group']['any_native_untouched'],True)
            self.assertEqual(row['merged_group']['level_count'],3)
            self.assertNotIn('private-opaque-id',json.dumps(rec,allow_nan=False))

    def test_detector_native_and_unknown_source_never_borrow_group(self):
        from test_alfa_clean_structural import candidate,zone
        import mexc_potential_v1684 as potential
        now=1800000000000;d,cycle,rec=self.trace(now)
        c=candidate(kind='CONFIRMED_LIQUIDITY');c['tp']=102.
        opposing=dict(kind='FVG',side=-1,step=3600000,known=now-3600000,low=102.,high=102.3,touches=0)
        with d.scope(cycle,rec,'target'):
            self.assertEqual(p.potential_targets(c,([],[],[],[],[]),now,[opposing],clean_primary=True),[])
        row=rec['nearest_targets'][0]
        self.assertEqual(row['tp_price'],102.)
        self.assertEqual(row['target_origin'],'DETECTOR_NATIVE')
        self.assertEqual(row['source_status'],'UNKNOWN')
        self.assertIsNone(row['representative'])
        self.assertIsNone(row['merged_group'])
        with d.scope(cycle,rec,'target'),patch.object(potential,'zones',return_value=[zone(2.)]):
            self.assertEqual(p.potential_targets(candidate(),([],[],[],[]),now,clean_primary=True),[])
        row=rec['nearest_targets'][1]
        self.assertEqual(row['tp_price'],102.)
        self.assertEqual(row['source_status'],'UNKNOWN')
        self.assertIsNone(row['representative'])

    def test_zone_representative_same_price_cap_and_no_cross_inference(self):
        from test_alfa_clean_structural import candidate
        now=1800000000000;d,cycle,rec=self.trace(now)
        z=dict(kind='ORDER_BLOCK',side=-1,step=900000,known=now-900000,low=102.,high=102.5,touches=1)
        zones=[dict(z,known=z['known']-i*900000) for i in range(d.MAX_SAME_PRICE_OTHERS+3)]
        with d.scope(cycle,rec,'target'):
            self.assertEqual(p.potential_targets(candidate(),([],[],[],[],[]),now,zones,clean_primary=True),[])
        row=rec['nearest_targets'][0]
        self.assertEqual(row['representative']['zone_kind'],'ORDER_BLOCK')
        self.assertEqual(row['representative']['timeframe'],'M15')
        self.assertIsNone(row['representative']['native_crossed'])
        self.assertFalse(row['representative']['native_untouched'])
        self.assertEqual(len(row['same_price_other_sources']),d.MAX_SAME_PRICE_OTHERS)
        self.assertEqual(row['same_price_other_sources_omitted'],2)

    def test_source_observer_failure_is_isolated_and_never_changes_candidates(self):
        from test_alfa_clean_structural import candidate
        now=1800000000000
        z=dict(kind='FVG',side=-1,step=900000,known=now-900000,low=104.,high=104.5,touches=0)
        c=candidate()
        expected=p.potential_targets(c,([],[],[],[],[]),now,[z],clean_primary=True)
        self.assertTrue(expected)
        d,cycle,rec=self.trace(now)
        with d.scope(cycle,rec,'target'),patch.object(d,'_source_clock',side_effect=RuntimeError('observer only')):
            got=p.potential_targets(c,([],[],[],[],[]),now,[z],clean_primary=True)
        self.assertEqual(got,expected)
        self.assertGreater(cycle.errors,0)
        self.assertEqual(cycle.report([],[])['status'],'INCOMPLETE')
        self.assertNotIn('representative',got[0])
        self.assertNotIn('source_status',got[0])

    def test_h1_exact_refusal_percent_per_stage_and_cap(self):
        import mexc_asset_dna_v171 as dna
        from test_dna_limit_reachability import fixture,bar
        for side in (-1,1):
            raw,series,z,now=fixture(side=side,zone=True)
            raw.update(status='READY',rejection_codes=[],stop=raw['entry']-side*.001,
                       structural_stop=raw['entry']-side*.001)
            # One strict H1 pivot near entry, three actual directional stop
            # checks (two resting zone levels and the original MARKET).
            hour=[bar(b.ts,.354,.358,.353 if i==10 else .354,.355) if side==1
                else bar(b.ts,.3568,.3578 if i==10 else .3568,.3528,.3558)
                for i,b in enumerate(series[3])]
            series=(*series[:3],hour)
            d,cycle,rec=self.trace(now)
            with d.scope(cycle,rec,'limit'):
                entries,why=dna.displaced(raw,series,z,now,clean_primary=True)
            self.assertEqual(entries,[])
            self.assertEqual(why,'V171_NO_DISPLACED_STRUCTURE')
            with d.scope(cycle,rec,'market'):
                actual,why=dna.market_variant_reason(raw,series,now,clean_primary=True)
            self.assertIsNone(actual)
            self.assertEqual(why,'V171_MKT_NO_H1_ANCHOR_IN_BAND')
            rows=rec['h1_below_min_stop_pct']
            expected_n=sum(v.get('H1_STOP_BELOW_MIN_1_2_PCT',0) for v in rec['checks'].values())
            self.assertGreater(expected_n,0)
            self.assertEqual(len(rows),expected_n)
            self.assertEqual(rows[-1]['stage'],'market')
            q=raw['ask'] if side==1 else raw['bid'];e=dna.directional_round(q,raw['tick'],side)
            anchor=.353 if side==1 else .3578
            stop=dna.directional_round(anchor-side*max(2*raw['tick'],.1*dna.scale(hour)),raw['tick'],-side)
            self.assertEqual(rows[-1]['stop_pct'],100*side*(e-stop)/e)
            self.assertEqual(rec['h1_below_min_stop_pct_omitted'],0)
        d,cycle,rec=self.trace(now)
        with d.scope(cycle,rec,'limit'):
            for i in range(d.MAX_H1_BELOW_MIN+2):d.h1_refusal(99.,1.,100.,.9,.012,.030)
            d.h1_refusal(96.,4.,100.,.9,.012,.030)
        self.assertEqual(rec['h1_below_min_stop_pct'],[dict(stage='limit',stop_pct=1.)]*d.MAX_H1_BELOW_MIN)
        self.assertEqual(rec['h1_below_min_stop_pct_omitted'],2)
        self.assertEqual(rec['checks']['limit']['H1_STOP_BELOW_MIN_1_2_PCT'],d.MAX_H1_BELOW_MIN+2)

class CleanPathZero(unittest.TestCase):
    def test_no_clean_entries_no_extra_requests_identical_native_state(self):
        import mexc_asset_dna_v171 as dna
        a,b=dna.displaced,dna.market_variant_reason
        def no_limit(*args,**kw):
            return ([], 'V171_NO_DISPLACED_STRUCTURE') if kw.get('clean_primary') is True else a(*args,**kw)
        def no_market(*args,**kw):
            return (None,'V171_MKT_NO_H1_ANCHOR_IN_BAND') if kw.get('clean_primary') is True else b(*args,**kw)
        with patch.object(dna,'displaced',side_effect=no_limit),patch.object(dna,'market_variant_reason',side_effect=no_market):
            with patch.dict(os.environ,{FLAG:'false'}):
                off,old,gets_a=phase2_fixture(enabled=True)
            with patch.dict(os.environ,{FLAG:'true'}):
                on,new,gets_b=phase2_fixture(enabled=True)
        self.assertEqual(gets_a,[]);self.assertEqual(gets_a,gets_b)
        self.assertEqual(p.positions(new),[]);self.assertEqual(p.positions(old),[])
        d=on[KEY];self.assertEqual(d['raw_admitted'],0);self.assertEqual(d['clean_ref_targets'],0)
        self.assertEqual(d['status'],'OBSERVED')
        rows=[r for r in d['records'] if r['generation_reason']=='NO_CLEAN_ENTRIES']
        self.assertTrue(rows)
        self.assertEqual(rows[0]['market_reason'],'V171_MKT_NO_H1_ANCHOR_IN_BAND')
        self.assertEqual(rows[0]['limit_reason'],'V171_NO_DISPLACED_STRUCTURE')
        self.assertEqual(rows[0]['clean_targets'],0)
        on=deepcopy(on);on.pop(KEY)
        new=deepcopy(new);new['last_summary'].pop(KEY)
        self.assertEqual(on,off);self.assertEqual(new,old)

    def test_init_failure_is_observational_only(self):
        import alfa_clean_path_diag as d
        with patch.dict(os.environ,{FLAG:'false'}):
            off,old,gets_a=phase2_fixture(enabled=True)
        with patch.dict(os.environ,{FLAG:'true'}),patch.object(d,'Cycle',side_effect=RuntimeError('diagnostic only')):
            on,new,gets_b=phase2_fixture(enabled=True)
        self.assertEqual(on[KEY]['status'],'INCOMPLETE')
        on=deepcopy(on);on.pop(KEY)
        new=deepcopy(new);new['last_summary'].pop(KEY)
        self.assertEqual(on,off);self.assertEqual(new,old);self.assertEqual(gets_a,gets_b)


    def test_nonready_st_row_cannot_be_inherited_sweep_raw_candidate(self):
        # Exact 09:03/09:06 shape: actual sweep raw MARKET shares event
        # identity with a WATCH scaffold whose side/order are not candidates.
        import test_alfa_atr_raw_detector_fixture as native
        import alfa_high_freq_paper as hf
        import mexc_supertrend_v166 as st
        from mexc_direction import signal_event_key
        fx=native.state_fixture
        def with_raw(inherit):
            state,inputs,flow,book,series,now=fx()
            known=now-60000
            ident='SUI_USDT:1:LIQUIDITY_SWEEP:M1:'+str(known-60000)
            event=signal_event_key('SUI_USDT',1,known)
            c=dict(symbol='SUI_USDT',setup='M5_LIQUIDITY_SWEEP_RECLAIM',
                family='LIQUIDITY_SWEEP',side=1,order_type='MARKET',status='WATCH',
                signal_id=ident,signal_event_key=event,signal_known_ts=known,trigger_tf='M1',
                entry=100.1,stop=98.,tp=105.1,risk=2.1,tick=.01,valid=True,
                structural_stop=98.1,reference=100.1,retest_level=99.8,
                rejection_codes=['CURRENT_WAVE_OPPOSES'])
            src=inputs['SUI_USDT'];src['_alpha_candidates']=[c]
            # The top display thesis is present only in one case.
            if inherit:
                src.update(family=c['family'],signal_id=ident,signal_event_key=event)
            else:
                src.update(family=None,signal_id=None,signal_event_key=None)
            return state,inputs,flow,book,series,now
        def run(inherit):
            with patch.dict(os.environ,{FLAG:'true','HIGH_FREQ_PAPER':'true'}),hf.cycle(True), \
                    patch.object(native,'state_fixture',side_effect=lambda:with_raw(inherit)), \
                    patch.object(st,'micro_pullback',return_value=None):
                return phase2_fixture(enabled=False)
        clear,book_a,gets_a=run(False)
        inherited,book_b,gets_b=run(True)
        for out in (clear,inherited):
            rows=[x for x in out[KEY]['records'] if x['route']=='LIQUIDITY_SWEEP']
            self.assertEqual(len(rows),1,rows)
            self.assertEqual(rows[0]['canonical_route'],'LIQUIDITY_SWEEP')
            self.assertEqual(rows[0]['order_type'],'MARKET')
            self.assertEqual(rows[0]['prepare'],'CLEAN_PREPARE_FAILED')
            self.assertEqual(out[KEY]['observed'],out['decision_audit']['raw_candidates'])
        self.assertEqual(clear[KEY]['observed'],inherited[KEY]['observed'])
        self.assertEqual(p.positions(book_a),p.positions(book_b))
        self.assertEqual(book_a.get('consumed_signals'),book_b.get('consumed_signals'))
        for k in ('v168_probes','v168_probe_history','v168_probe_unfilled'):
            self.assertEqual(book_a.get(k),book_b.get(k))
        self.assertEqual(gets_a,gets_b)

if __name__=='__main__':unittest.main()
