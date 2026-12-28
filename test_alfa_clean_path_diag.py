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

if __name__=='__main__':unittest.main()
