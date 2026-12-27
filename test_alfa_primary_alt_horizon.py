import unittest
from copy import deepcopy
import alfa_primary_alt_horizon as h

class PricePath(unittest.TestCase):
    def fixture(self):
        start=3600000*500000
        m=[[start+i*h.M15,80+i*.5,80+i*.5+.3,80+i*.5-.3,80+i*.5] for i in range(60)]
        m[40][2]=102.
        hour=[[start+i*h.H1,80+i*2,80+i*2+.6,80+i*2-.6,80+i*2] for i in range(15)]
        signal=start+60*h.M15+1;now=signal+200
        c=dict(symbol='LTC_USDT',signal_event_key='evt',signal_id='sig',side=1,entry=100.,stop=99.,tp=102.,order_type='MARKET',tick=.01,
            target_kind='V1684_CONFIRMED_ZONE',v168_tp_band='BASE',primary_target_origin='ALTERNATIVE_BASE',signal_known_ts=signal,v167_route='ST_M15_CONTROL')
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        c[h.SOURCE]=dict(step=h.M15,center_ts=m[40][0],native_level=102.,distance=2.,confirmed_ms=m[42][0])
        c[h.READY]=signal+100
        return c,m,hour,now
    def test_real_closed_path_fixture_is_not_a_forecast(self):
        c,m,hr,now=self.fixture();p=h.verify_alt_horizon(c,m,hr,now);self.assertIsNotNone(p)
        self.assertEqual(p['status'],'OBSERVED_CONDITIONAL_PRICE_PATH')
        self.assertEqual(p['horizon_min'],240)
        self.assertTrue(any(x[3]=='TP' for x in p['paths']))
        self.assertTrue(all(x[1]<c['signal_known_ts'] for x in p['paths']))
        self.assertGreater(p['atr_h1'],0)
        self.assertEqual(h.verify_alt_horizon(c,m+[[m[-1][0]+h.M15,1.,2.,.5,1.]],hr,now),p)
    def test_first_predicate_diagnostics_preserve_proof_and_none(self):
        from unittest.mock import patch
        c,m,hr,now=self.fixture()
        good=h.verify_alt_horizon(c,m,hr,now);notes=[]
        self.assertEqual(h.verify_alt_horizon(c,m,hr,now,_diagnostic=notes.append),good)
        self.assertEqual(notes,[])
        edits=[
            ({'primary_target_origin':'ALTERNATIVE_EXT'},m,hr,'TARGET_POLICY_UNKNOWN'),
            ({'tp':102.01},m,hr,'TARGET_IDENTITY_UNKNOWN'),
            ({h.READY:now},m,hr,'TARGET_CLOCK_UNKNOWN'),
            ({'stop':101.,'primary_target_frozen':[c[k] if k!='stop' else 101. for k in h.FIELDS]},m,hr,'TARGET_GEOMETRY_UNKNOWN'),
            ({h.SOURCE:None},m,hr,'SOURCE_UNKNOWN'),
            ({},m[:50]+m[51:],hr,'FRAME_UNKNOWN'),
            ({h.SOURCE:{**c[h.SOURCE],'center_ts':m[0][0]-h.M15}},m,hr,'SOURCE_PIVOT_UNKNOWN'),
            ({h.SOURCE:{**c[h.SOURCE],'confirmed_ms':1}},m,hr,'SOURCE_CLOCK_UNKNOWN'),
            ({h.SOURCE:{**c[h.SOURCE],'native_level':102.01}},m,hr,'SOURCE_GEOMETRY_UNKNOWN'),
            ({},m[-30:],hr,'ATR_HISTORY_UNKNOWN')]
        for changes,mm,hh,want in edits:
            with self.subTest(reason=want):
                cc={**c,**changes};notes=[]
                self.assertIsNone(h.verify_alt_horizon(cc,mm,hh,now,_diagnostic=notes.append))
                self.assertEqual(notes,[want])
                self.assertIsNone(h.verify_alt_horizon(cc,mm,hh,now))
        real_atr=h._atr;calls=[]
        def no_history(rows):
            calls.append(None)
            return real_atr(rows) if len(calls)<=2 else 0.
        notes=[]
        with patch.object(h,'_atr',side_effect=no_history):
            self.assertIsNone(h.verify_alt_horizon(c,m,hr,now,_diagnostic=notes.append))
        self.assertEqual(notes,['NO_COMPATIBLE_WINDOWS'])
        flat=[[b[0],100.,100.2,99.8,100.] for b in m];flat[20][2]=102.
        c2={**c,h.SOURCE:dict(step=h.M15,center_ts=flat[20][0],native_level=102.,distance=2.,confirmed_ms=flat[22][0])}
        notes=[]
        self.assertIsNone(h.verify_alt_horizon(c2,flat,hr,now,_diagnostic=notes.append))
        self.assertEqual(notes,['NO_TP_FIRST'])
        notes=[]
        with patch.object(h,'_frame',side_effect=ValueError('fixture')):
            self.assertIsNone(h.verify_alt_horizon(c,m,hr,now,_diagnostic=notes.append))
        self.assertEqual(notes,['EVALUATION_ERROR'])

    def test_exact_issue_diagnostics_and_final_outcome_counts(self):
        import alfa_target_origin_diagnostics as diag
        from alfa_decision_audit import CycleAudit
        c,m,hr,now=self.fixture()
        c.update(signal_event_key='LTC_USDT:1:EVENT:123',model_schema='TEST_NATIVE')
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        source=c[h.SOURCE];ready=c[h.READY]
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:ready}],True):
            before=deepcopy(c);h.issue(c,m,hr,now,source)
            self.assertEqual(c[h.PROOF],h.verify_alt_horizon(before,m,hr,now))
            self.assertTrue(h.live_verified(c))
            self.assertEqual(h.diagnostic_status(deepcopy(c),now),'VERIFIED_CONDITIONAL_PRICE_PATH')
            ext={**before,'primary_target_origin':'ALTERNATIVE_EXT'}
            bad={**before,'tp':101.8};bad['primary_target_frozen']=[bad[k] for k in h.FIELDS]
            h.note_diagnostic(bad,now,'NOT_ATTEMPTED_SOURCE_MISSING')
            audit=CycleAudit(now,origin_diagnostics=True)
            for row,reason in ((c,'ALFA_PRIMARY_NET_TP_LT_10'),(ext,diag.ALT_REASON),(bad,diag.ALT_REASON)):
                audit.target(0,row,{'reason':reason})
            out=audit.finish({},[],[],[],[],[],final_rejections={})['alt_origin_audit']
            self.assertEqual(out['status'],'OBSERVED')
            self.assertEqual(out['base_horizon_status']['VERIFIED_CONDITIONAL_PRICE_PATH'],1)
            self.assertEqual(out['base_horizon_status']['NOT_ATTEMPTED_SOURCE_MISSING'],1)
            self.assertEqual(out['base_horizon_refused_status']['VERIFIED_CONDITIONAL_PRICE_PATH'],0)
            self.assertEqual((out['base_attempted_observations'],out['base_unattempted_observations'],out['base_verified_observations'],out['base_unknown_observations']),(1,1,1,1))
            self.assertEqual(out['history_status'],{'NOT_EVALUATED_BY_CATEGORICAL_GATE':1,'NOT_ATTEMPTED_SOURCE_MISSING':1})
            self.assertEqual(out['known_unique_base_events'],1)
            self.assertEqual(out['known_unique_base_variants'],2)
            self.assertNotIn(c['signal_event_key'],str(out))
            self.assertTrue(h.diagnostic_complete(now))
            impossible=diag.summarize([diag.snapshot(bad)],['ADMITTED'],now,history_statuses=['NOT_ATTEMPTED_SOURCE_MISSING'])
            self.assertEqual(impossible['status'],'INCOMPLETE')
            h.note_diagnostic(bad,now,'NO_TP_FIRST') # contradictory duplicate
            self.assertFalse(h.diagnostic_complete(now))
            self.assertEqual(audit.finish({},[],[],[],[],[])['alt_origin_audit']['status'],'INCOMPLETE')
            self.assertTrue(h.live_verified(c)) # diagnostic cannot affect proof
        self.assertFalse(h.diagnostic_complete(now))
        self.assertFalse(h.live_verified(c))
        with h.cycle(now,[{'symbol':before['symbol'],h.READY:None}],True):
            h.issue(before,m,hr,now,source)
            self.assertNotIn(h.PROOF,before)
            self.assertEqual(h.diagnostic_status(before,now),'NOT_ATTEMPTED_INPUT_CLOCK')
        with h.cycle(now,[{'symbol':before['symbol'],h.READY:ready}],False):
            h.issue(before,m,hr,now,source)
            self.assertIsNone(h.diagnostic_status(before,now))
            self.assertNotIn(h.PROOF,before)
        with h.cycle(now,[{'symbol':before['symbol'],h.READY:ready}],True):
            issued=deepcopy(before);h.issue(issued,m,hr,now,source)
            changed=deepcopy(issued);changed[h.DIGEST]='0'*64
            self.assertIsNone(h.diagnostic_status(changed,now))
            self.assertFalse(h.diagnostic_complete(now))
            self.assertTrue(h.live_verified(issued))
        with h.cycle(now,[{'symbol':before['symbol'],h.READY:ready}],True):
            partial=deepcopy(before);h.note_diagnostic(partial,now,'NOT_ATTEMPTED_SOURCE_MISSING')
            self.assertFalse(h.diagnostic_complete(now)) # missing audit observation
            partial[h.DIGEST]='0'*64
            self.assertIsNone(h.diagnostic_status(partial,now))
            self.assertFalse(h.diagnostic_complete(now))

    def test_source_clock_geometry_fail_closed(self):
        c,m,hr,now=self.fixture()
        for edits in ({'primary_target_origin':'ALTERNATIVE_EXT'},{'tp':102.01},{h.READY:now},{h.SOURCE:{**c[h.SOURCE],'center_ts':m[41][0]}},{'signal_known_ts':now+1},{'v168_tp_band':'EXT_35'}):
            self.assertIsNone(h.verify_alt_horizon({**c,**edits},m,hr,now))
        self.assertIsNone(h.verify_alt_horizon(c,m[:50]+m[51:],hr,now))
        self.assertIsNone(h.verify_alt_horizon(c,m,hr[:-1],now))
        self.assertIsNone(h.verify_alt_horizon(c,m,hr,now-100))
    def test_truncated_series_preserves_native_choice_and_alt_unknown(self):
        import mexc_profit_v168 as p
        from unittest.mock import patch
        from test_alfa_runtime import TwoRiskSlotsTests
        fx=TwoRiskSlotsTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        raw=fx.candidate('LINK_USDT',order='LIMIT');raw.update(tp=102.,target_kind='SMC_PLACEHOLDER',spread_cost_rate=0.)
        near={**raw,'tp':104.8,'target_kind':'V1684_CONFIRMED_ZONE'}
        far={**raw,'tp':105.,'target_kind':'V1684_CONFIRMED_ZONE',h.SOURCE:dict(step=h.M15,center_ts=fx.NOW-h.M15*3,native_level=105.,distance=5.,confirmed_ms=fx.NOW-h.M15)}
        for series in ((),([],[],[]),None):
            with self.subTest(series=series),h.cycle(fx.NOW,[{'symbol':raw['symbol'],h.READY:fx.NOW-1}],True),patch.object(p.potential,'levels',return_value=[deepcopy(far),deepcopy(near)]):
                targets=p.potential_targets(raw,series,fx.NOW)
                self.assertEqual([x['tp'] for x in targets if x[p.PRIMARY_TARGET_ORIGIN]=='NATIVE_BASE'],[104.8])
                alt=next(x for x in targets if x[p.PRIMARY_TARGET_ORIGIN]=='ALTERNATIVE_BASE')
                self.assertNotIn(h.PROOF,alt)
                self.assertEqual(h.diagnostic_status(alt,fx.NOW),'NOT_ATTEMPTED_FRAME_MISSING')
                self.assertEqual(p._primary_target_origin_reason(alt,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')

    def test_actual_origin_gate(self):
        import mexc_profit_v168 as p
        c,m,hr,now=self.fixture()
        self.assertEqual(p._primary_target_origin_reason(c,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            h.issue(c,m,hr,now,c[h.SOURCE]);self.assertIsNone(p._primary_target_origin_reason(c,required=True))
            self.assertEqual(p._primary_target_origin_reason({**c,'primary_target_origin':'ALTERNATIVE_EXT'},required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
        self.assertEqual(p._primary_target_origin_reason(c,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')

    def test_funded_historical_receipt_rechecks_alt_geometry(self):
        import mexc_profit_v168 as p
        from test_alfa_runtime import TwoRiskSlotsTests
        fx=TwoRiskSlotsTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        now=fx.NOW;start=now-16*h.H1;signal=now-200
        m=[[start+i*h.M15,80+i*.5,80+i*.5+.3,80+i*.5-.3,80+i*.5] for i in range(64)]
        m[40][2]=105.
        hr=[[start+i*h.H1,80+i*2,80+i*2+.6,80+i*2-.6,80+i*2] for i in range(16)]
        c=fx.candidate('LTC_USDT',side=1,order='LIMIT')
        c.update(tp=105.,rr=2.5,spread_cost_rate=0.,signal_event_key='event',signal_known_ts=signal,
            v168_tp_band='BASE',target_kind='V1684_CONFIRMED_ZONE',v167_route='ST_M15_CONTROL')
        fx.native_target(c);c['primary_target_origin']='ALTERNATIVE_BASE'
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        source=dict(step=h.M15,center_ts=m[40][0],native_level=105.,distance=5.,confirmed_ms=m[42][0])
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:now-100}],True):
            h.issue(c,m,hr,now,source)
            self.assertTrue(h.live_verified(c))
            z=p.size(c,fx.book,primary_final=True);self.assertIsNotNone(z,c.get('alpha_execution_reason'))
            a=fx.put(c,'PENDING_LIMIT',sizing=z);a['placed_ts']=now;a.pop(h.PROOF,None)
        self.assertTrue(p._valid_primary_leverage_record(a,z))
        broken=deepcopy(a);w=broken['sizing']['primary_leverage_witness']
        w['candidate'][h.PROOF]['source']['center_ts']+=h.M15
        w['candidate'][h.DIGEST]=h._digest(w['candidate'][h.PROOF]);broken[h.DIGEST]=w['candidate'][h.DIGEST]
        broken['sizing']['primary_leverage_witness_sha256']=p._leverage_witness_digest(w)
        self.assertFalse(p._valid_primary_leverage_record(broken,broken['sizing']))

    def test_exact_cycle_issuance_and_historical_replay(self):
        c,m,hr,now=self.fixture();p=h.verify_alt_horizon(c,m,hr,now);forged={**c,h.PROOF:p,h.DIGEST:h._digest(p)}
        self.assertFalse(h.live_verified(forged))
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            self.assertFalse(h.live_verified(forged))
            h.issue(c,m,hr,now,c[h.SOURCE]);self.assertTrue(h.live_verified(c))
            self.assertTrue(h.live_verified(deepcopy(c)))
            self.assertFalse(h.live_verified({**c,'tp':102.01}))
            self.assertFalse(h.live_verified({**c,'primary_target_origin':'ALTERNATIVE_EXT'}))
            fake=deepcopy(c);fake[h.PROOF]['closed_m15'][0][1]+=.01
            self.assertFalse(h.live_verified(fake))
            self.assertFalse(h.live_verified({**c,'side':True}))
            fake2=deepcopy(c);fake2[h.PROOF]['frozen'][3]=True
            self.assertFalse(h.live_verified(fake2))
            self.assertFalse(h.historical_verified(fake,now))
            self.assertTrue(h.historical_verified(c,now))
        self.assertFalse(h.live_verified(c))
        self.assertFalse(h.historical_verified(c,now+1))


class H4SwingPricePath(unittest.TestCase):
    H4 = 14400000
    M1 = 60000

    def fixture(self, side=1, order='MARKET'):
        from types import SimpleNamespace

        candidate, m15, h1, _ = PricePath().fixture()
        m15[40][2] = m15[40][4] + .3  # Only H4 owns the exact alternative price.
        signal = candidate['signal_known_ts']
        now = signal + 2 * self.M1 + 22000
        minute = signal // self.M1 * self.M1
        hour4 = signal // self.H4 * self.H4
        m1 = [[t, 100., 100.3, 99.8, 100.] for t in range(minute, minute + 2 * self.M1, self.M1)]
        h4 = [[hour4 - (16-i)*self.H4, 100., 102. if i == 6 else 100.4, 99.6, 100.] for i in range(16)]

        def bars(rows):
            if side == -1:
                rows = [[t, 200-o, 200-lo, 200-hi, 200-cl] for t,o,hi,lo,cl in rows]
            return [SimpleNamespace(ts=t, open=o, high=hi, low=lo, close=cl) for t,o,hi,lo,cl in rows]

        native = {**candidate, 'side':side, 'stop':100.-side, 'tp':100.+2.25*side, 'risk':1.,
                  'target_kind':'NATIVE_TEST', 'order_type':order, 'quote_valid':True, 'quote_ts':now-10,
                  'bid':100.+.1*side, 'ask':100.+.1*side+.01}
        for key in (h.SOURCE, h.READY, 'primary_target_frozen', 'primary_target_origin'):
            native.pop(key)
        return native, (bars(m1), [], bars(m15), bars(h1), bars(h4)), now

    def alternative(self, c, series, now):
        from mexc_profit_v168 import potential_targets

        price = 100. + 2. * c['side']
        return next(x for x in potential_targets(c,series,now) if x['tp'] == price)

    def test_exact_native_h4_producer_live_and_historical_both_sides(self):
        for side in (1,-1):
            for order in ('MARKET','LIMIT'):
                with self.subTest(side=side, order=order):
                    c,series,now = self.fixture(side,order)
                    with h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True):
                        alt = self.alternative(c,series,now)
                        self.assertEqual(alt['primary_target_origin'],'ALTERNATIVE_BASE')
                        self.assertTrue(h.live_verified(alt))
                        self.assertEqual(alt[h.PROOF]['source']['step'],self.H4)
                        self.assertEqual(alt['primary_target_frozen'],[alt[k] for k in h.FIELDS])
                        self.assertTrue(any(path[-1] == 'TP' for path in alt[h.PROOF]['paths']))
                        self.assertFalse(h.live_verified({**alt,'quote_ts':alt['quote_ts']-1}))
                    persisted = {k:v for k,v in alt.items() if k not in ('quote_ts','quote_valid')}
                    self.assertTrue(h.historical_verified(persisted,now))
                    self.assertFalse(h.historical_verified({**persisted,'ask':alt['ask']+.01},now))

    def test_h4_requires_causal_neighbor_and_observed_untouched_path(self):
        for edit, expected in (('gap','H4_LIVENESS_UNKNOWN'),('touch','H4_TARGET_ALREADY_TOUCHED'),
                               ('quote','H4_LIVENESS_UNKNOWN'),('future','SOURCE_CLOCK_UNKNOWN')):
            with self.subTest(edit=edit):
                c,series,now = self.fixture()
                m1, m5, m15, h1, h4 = series
                if edit == 'gap':m1 = m1[1:]
                elif edit == 'touch':m1[0].high = 102.
                elif edit == 'quote':c['quote_ts'] = c['signal_known_ts'] - 1
                else:
                    h4[6].high, h4[-2].high = h4[-2].high, h4[6].high
                    # The pivot's right neighbor is closed on decision time only.
                    c['signal_known_ts'] = h4[-1].ts + self.H4
                with h.cycle(now,[{'symbol':c['symbol'],h.READY:now-30}],True):
                    alt = self.alternative(c,(m1,m5,m15,h1,h4),now)
                    self.assertFalse(h.live_verified(alt))
                    self.assertEqual(h.diagnostic_status(alt,now),expected)

    def test_switch_blocks_new_h4_issuance_and_preserves_historical_witnesses(self):
        import os
        from unittest.mock import patch

        c,series,now = self.fixture()
        rows = [{'symbol':c['symbol'],h.READY:now-30}]
        with h.cycle(now,rows,True):
            placed = self.alternative(c,series,now)
            self.assertTrue(h.live_verified(placed))
        legacy,m15,h1,legacy_now = PricePath().fixture()
        with patch.dict(os.environ,{'ALFA_PRIMARY_H4_BASE_PROOF':'false'}):
            with h.cycle(now,rows,True):
                disabled = self.alternative(c,series,now)
                self.assertNotIn(h.PROOF,disabled)
                self.assertEqual(h.diagnostic_status(disabled,now),'NOT_ATTEMPTED_H4_DISABLED')
                self.assertTrue(h.diagnostic_complete(now))
            self.assertTrue(h.historical_verified(placed,now))
            with h.cycle(legacy_now,[{'symbol':legacy['symbol'],h.READY:legacy[h.READY]}],True):
                preissue = h.verify_alt_horizon(legacy,m15,h1,legacy_now)
                h.issue(legacy,m15,h1,legacy_now,legacy[h.SOURCE])
                self.assertEqual(preissue,legacy[h.PROOF])
                self.assertTrue(h.live_verified(legacy))


class MissingSourceProvenance(unittest.TestCase):
    NOW=3600000*500000

    def candidate(self):
        return dict(symbol='LTC_USDT',signal_event_key='LTC_USDT:1:EVENT:42',signal_id='test-sig',
                    side=1,entry=100.,stop=95.,risk=5.,tp=109.,order_type='MARKET',tick=.1,
                    signal_known_ts=self.NOW-1,v167_route='ST_M15_CONTROL',target_kind='V1684_CONFIRMED_ZONE',
                    model_schema='TEST_BASE',v168_tp_band='BASE',ask=100.1)

    def bars(self,step,high):
        from types import SimpleNamespace
        highs=[101.,102.,103.,high,103.,102.,101.]
        return [SimpleNamespace(ts=self.NOW-(len(highs)-i)*step,open=100.,high=v,low=99.,close=100.)
                for i,v in enumerate(highs)]

    def missing(self,x):
        y={**x,'primary_target_origin':'ALTERNATIVE_BASE'}
        y['primary_target_frozen']=[y[k] for k in h.FIELDS]
        return y

    def report(self,candidates,*,outcomes=None,statuses=None):
        import alfa_target_origin_diagnostics as origin
        return h.source_missing_report([(1,c,{}) for c in candidates],[origin.snapshot(c) for c in candidates],
               statuses or ['NOT_ATTEMPTED_SOURCE_MISSING']*len(candidates),
               outcomes or ['ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN']*len(candidates),self.NOW)

    def test_native_producer_merge_and_source_diagnostic_is_passive(self):
        from unittest.mock import patch
        import mexc_potential_v1684 as p
        c=self.candidate();before=deepcopy(c)
        # Actual native merge representative M5=110, M15=110.2 is a
        # different-price member, not an allowed witness for 110.
        for tail,expected in (([], 'UNSUPPORTED_PRODUCER'),
                              (self.bars(h.M15,110.2),'MERGED_ALLOWED_DIFFERENT_PRICE')):
            series=([],self.bars(300000,110.),tail,[],[])
            with self.subTest(expected=expected),h.cycle(self.NOW,[{'symbol':c['symbol'],h.READY:self.NOW-2}],True):
                with patch.object(h,'source_trace',return_value=None):
                    control=p.levels(c,series,self.NOW,capture_alt=True)
                observed=p.levels(c,series,self.NOW,capture_alt=True)
                self.assertEqual(observed,control)
                self.assertEqual(c,before)
                target=self.missing(next(x for x in observed if x['tp']==110.))
                self.assertNotIn(h.SOURCE,target)
                h.note_diagnostic(target,self.NOW,'NOT_ATTEMPTED_SOURCE_MISSING')
                self.assertEqual(h.diagnostic_status(target,self.NOW),'NOT_ATTEMPTED_SOURCE_MISSING')
                result=self.report([target,target])
                self.assertEqual(result['status'],'OBSERVED')
                self.assertEqual(result['observations'],2)
                self.assertEqual(result['by_reason'][expected],2)
                self.assertEqual(result['by_producer']['SWING_M5'],2)
                self.assertEqual(result['known_unique_variants'],1)
                self.assertEqual(result['unique_variants_by_reason'][expected],1)
                self.assertEqual(result['by_handoff']['NOT_APPLICABLE'],2)
                self.assertTrue(h.diagnostic_complete(self.NOW))
                import json
                public=json.dumps(result)
                for secret in ('LTC_USDT','test-sig','EVENT:42','110.0'):
                    self.assertNotIn(secret,public)

    def test_exact_allowed_match_remains_native_and_not_counted_as_missing(self):
        import mexc_potential_v1684 as p
        c=self.candidate();series=([],self.bars(300000,110.),self.bars(h.M15,110.),[],[])
        with h.cycle(self.NOW,[{'symbol':c['symbol'],h.READY:self.NOW-2}],True):
            rows=p.levels(c,series,self.NOW,capture_alt=True)
            x=self.missing(next(x for x in rows if x['tp']==110.))
            self.assertEqual(x[h.SOURCE]['step'],h.M15)
            self.assertEqual(self.report([x],statuses=['FRAME_UNKNOWN'])['observations'],0)
            # Detached fault-injection only: classify exact allowed source
            # when native handoff were lost, without mutating a real candidate.
            lost={k:v for k,v in x.items() if k!=h.SOURCE}
            result=self.report([lost])
            self.assertEqual(result['by_reason']['EXACT_ALLOWED_SOURCE_PRESENT_BUT_MISSING'],1)
            self.assertEqual(result['by_handoff']['MISSING_BEFORE_ISSUE'],1)
            self.assertIn(h.SOURCE,x)

    def test_bounded_unknown_and_handoff_classification_does_not_change_horizon(self):
        from unittest.mock import patch
        c=self.missing(self.candidate())
        for merged,forwarded,phase in ((False,False,'MISSING_AT_MERGE'),(True,False,'MISSING_AT_FORWARD')):
            with h.cycle(self.NOW,[{'symbol':c['symbol'],h.READY:self.NOW-2}],True):
                trace=h.source_trace(self.NOW);raw=(10.,h.M15,True)
                h.source_raw(trace,raw,'SWING',h.M15)
                m={h.SOURCE:{}} if merged else {}
                h.source_merge(trace,m,raw,new=True,exact=True)
                h.source_target(trace,m,{**c,**({h.SOURCE:{}} if forwarded else {})},self.NOW)
                report=self.report([c])
                self.assertEqual(report['by_handoff'][phase],1)
                self.assertNotIn(h.SOURCE,c)
        with h.cycle(self.NOW,[{'symbol':c['symbol'],h.READY:self.NOW-2}],True):
            h.note_diagnostic(c,self.NOW,'NOT_ATTEMPTED_SOURCE_MISSING')
            self.assertEqual(h.diagnostic_status(c,self.NOW),'NOT_ATTEMPTED_SOURCE_MISSING')
            self.assertEqual(self.report([c])['by_reason']['UNKNOWN'],1)
            trace=h.source_trace(self.NOW)
            with patch.object(h,'MAX_DIAGNOSTIC_ROWS',0):
                h.source_raw(trace,(10.,h.M15,True),'SWING',h.M15)
            self.assertTrue(trace['failed'])
            self.assertTrue(h.diagnostic_complete(self.NOW))
            # Outside the original scope no report masquerades as observed.
        self.assertEqual(self.report([c])['status'],'INCOMPLETE')

    def test_ordinary_cycle_audit_joins_native_stable_variant_and_refusal(self):
        import mexc_potential_v1684 as p
        from alfa_decision_audit import CycleAudit
        c=self.candidate();series=([],self.bars(300000,110.),[],[],[])
        with h.cycle(self.NOW,[{'symbol':c['symbol'],h.READY:self.NOW-2}],True):
            targets=p.levels(c,series,self.NOW,capture_alt=True)
            x=self.missing(next(x for x in targets if x['tp']==110.))
            h.note_diagnostic(x,self.NOW,'NOT_ATTEMPTED_SOURCE_MISSING')
            audit=CycleAudit(self.NOW,origin_diagnostics=True)
            audit.target(1,x,{'reason':'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'})
            report=audit.finish({},[],[],[],[],[])['alt_origin_audit']
            self.assertEqual(report['status'],'OBSERVED')
            self.assertEqual(report['base_horizon_refused_status']['NOT_ATTEMPTED_SOURCE_MISSING'],1)
            r=report['base_source_missing_provenance']
            self.assertEqual(r['observations'],1)
            self.assertEqual(r['by_reason']['UNSUPPORTED_PRODUCER'],1)
            self.assertEqual(r['known_unique_variants'],1)


class H1OpposingZoneDetachedProof(unittest.TestCase):
    """Synthetic, native-producer OFF fixtures only. No actual PAPER outcomes."""
    def fixture(self):
        import alfa_h1_opposing_zone_alt_off as off
        import alfa_market_receipt_provenance as market
        import alfa_target_origin_diagnostics as origins
        from types import SimpleNamespace
        start=3600000*500000
        hr=[]
        for i in range(40):
            o,hi,lo,cl=103.,103.6,102.5,103.3
            if i==19:o,hi,lo,cl=102.3,103.,102.,102.7
            elif i==20:o,hi,lo,cl=103.,103.1,99.7,100.
            elif i>20:o,hi,lo,cl=100.,100.5,99.5,100.1
            hr.append(SimpleNamespace(ts=start+i*h.H1,open=o,high=hi,low=lo,close=cl,volume=100.))
        signal=start+40*h.H1+1;now=signal+200;ready=signal+100
        m=[[start+25*h.H1+i*h.M15,70.5+i*.5,70.8+i*.5,70.2+i*.5,70.5+i*.5] for i in range(60)]
        # An exact causal native H1 bearish OB, not a manually constructed zone.
        zones=off._native_zones(hr,now,.1)
        hits=[z for z in zones if z['kind']=='ORDER_BLOCK' and z['side']==-1 and z['known']==hr[20].ts+h.H1 and z['low']==102.]
        self.assertEqual(len(hits),1)
        zone=deepcopy(hits[0])
        c=dict(symbol='LTC_USDT',signal_event_key='LTC_USDT:1:EVENT:42',signal_id='synthetic-h1-zone',side=1,
               entry=100.,stop=99.,tp=102.,order_type='MARKET',tick=.1,target_kind='V1684_CONFIRMED_ZONE',
               v168_tp_band='BASE',primary_target_origin='ALTERNATIVE_BASE',signal_known_ts=signal,
               v167_route='ST_M15_CONTROL',model_schema='MEXC_V1711_ALT_ST_M15_CONTROL_BASE')
        c[h.READY]=ready;c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        records={};ids=[]
        for b in hr[5:]:
            rid='fixture-h1:'+str(b.ts);ids.append(rid)
            records[rid]=dict(symbol=c['symbol'],tf='Min60',open_ms=b.ts,
                              bar_sha256=market.sha(market.bar_tuple(b)),known=[signal+10,10])
        source=dict(source_kind='OPPOSING_ZONE',symbol=c['symbol'],step=h.H1,native_level=102.,
                    confirmed_ms=zone['known'],input_decode_receipt_clock=[signal+5,5],
                    input_known_clock=[signal+10,10],observed_clock=[now+1,20],input_receipt_ids=ids,
                    side=-1,zone=zone)
        source['source_id']=market.sha(source)
        receipt=dict(status='OBSERVED_SOURCE_FIELDS_ONLY',variant_id=market.sha(list(origins.snapshot(c)[5])),
            event_id=c['signal_event_key'],signal_id=c['signal_id'],origin=c['primary_target_origin'],
            target_kind=c['target_kind'],frozen=c['primary_target_frozen'],native_rounded_tp=c['tp'],
            target_assembly=[now+2,30],raw_signal=dict(event_id=c['signal_event_key'],signal_known_ts=signal,
            actual_raw_observed=[now,15]),target_source=source)
        receipt['source_receipt_sha256']=market.sha(receipt)
        return c,m,hr,now,receipt,dict(records=records)

    def rehash(self,receipt):
        import alfa_market_receipt_provenance as market
        s=receipt['target_source'];s['source_id']=market.sha({k:v for k,v in s.items() if k!='source_id'})
        receipt['source_receipt_sha256']=market.sha({k:v for k,v in receipt.items() if k!='source_receipt_sha256'})

    def test_same_frozen_target_A_unknown_B_causal_native_H1_zone(self):
        import alfa_h1_opposing_zone_alt_off as off
        import mexc_profit_v168 as p
        c,m,hr,now,r,b=self.fixture();before=deepcopy((c,r,b))
        q=off.compare_off(c,m,hr,now,target_receipt=r,bar_receipts=b)
        self.assertEqual(q['mode'],'OFF_ONLY')
        self.assertEqual(q['baseline']['reason'],'NOT_ATTEMPTED_SOURCE_MISSING')
        self.assertEqual(q['alternative']['status'],'CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY',q)
        self.assertTrue(any(x[3]=='TP' for x in q['alternative']['paths']))
        self.assertEqual((q['financial_status'],q['execution_status'],q['activation_allowed']),
                         ('NOT_EVALUATED','NOT_EVALUATED',False))
        self.assertEqual((c,r,b),before)
        self.assertNotIn(h.PROOF,c);self.assertNotIn(h.DIGEST,c)
        # OFF receipt never grants current PAPER's native gate.
        self.assertEqual(p._primary_target_origin_reason(c,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')

    def test_no_convenient_zone_without_original_representative_receipt(self):
        import alfa_h1_opposing_zone_alt_off as off
        c,m,hr,now,r,b=self.fixture()
        q=off.compare_off(c,m,hr,now,bar_receipts=b)
        self.assertEqual(q['alternative']['reason'],'ORIGINAL_TARGET_RECEIPT_UNKNOWN')
        for edit in ('bad_digest','changed_level','changed_zone','wrong_tf','wrong_identity','wrong_time','missing_bar','bad_hash'):
            with self.subTest(edit=edit):
                rr,bb=deepcopy((r,b));s=rr['target_source']
                if edit=='bad_digest':rr['source_receipt_sha256']='bad'
                elif edit=='changed_level':s['native_level']+=.1
                elif edit=='changed_zone':s['zone']['high']+=.1
                elif edit=='wrong_tf':s['step']=h.M15
                elif edit=='wrong_identity':rr['event_id']='other'
                elif edit=='wrong_time':s['input_known_clock']=[now+10,25]
                elif edit=='missing_bar':bb['records'].pop(s['input_receipt_ids'][0])
                elif edit=='bad_hash':bb['records'][s['input_receipt_ids'][0]]['bar_sha256']='bad'
                if edit!='bad_digest':self.rehash(rr)
                q=off.compare_off(c,m,hr,now,target_receipt=rr,bar_receipts=bb)
                self.assertEqual(q['alternative']['status'],'UNKNOWN',q)

    def test_future_prefix_invariance_and_no_proof_after_signal(self):
        import alfa_h1_opposing_zone_alt_off as off
        from types import SimpleNamespace
        c,m,hr,now,r,b=self.fixture()
        q=off.compare_off(c,m,hr,now,target_receipt=r,bar_receipts=b)
        future=SimpleNamespace(ts=hr[-1].ts+h.H1,open=100.,high=150.,low=90.,close=140.,volume=100.)
        # Future frame cannot change either arm or the exact source receipt.
        self.assertEqual(q,off.compare_off(c,m+[[m[-1][0]+h.M15,100.,150.,90.,140.]],hr+[future],now,target_receipt=r,bar_receipts=b))
        after=deepcopy(r);after['target_source']['confirmed_ms']=c['signal_known_ts']
        after['target_source']['zone']['known']=c['signal_known_ts'];self.rehash(after)
        self.assertEqual(off.compare_off(c,m,hr,now,target_receipt=after,bar_receipts=b)['alternative']['status'],'UNKNOWN')
        # A gap or absence of original H1 bars is not reconstructed.
        self.assertEqual(off.compare_off(c,m,hr[:10]+hr[11:],now,target_receipt=r,bar_receipts=b)['alternative']['status'],'UNKNOWN')

    def test_short_mirror_native_proximal_and_existing_gross_protection(self):
        import alfa_h1_opposing_zone_alt_off as off
        import alfa_market_receipt_provenance as market
        import alfa_target_origin_diagnostics as origins
        from types import SimpleNamespace
        c,m,hr,now,r,b=self.fixture()
        mirror=lambda x:200.-x
        hr2=[SimpleNamespace(ts=x.ts,open=mirror(x.open),high=mirror(x.low),low=mirror(x.high),close=mirror(x.close),volume=x.volume) for x in hr]
        m2=[[x[0],mirror(x[1]),mirror(x[3]),mirror(x[2]),mirror(x[4])] for x in m]
        c={**c,'side':-1,'stop':101.,'tp':98.,'signal_event_key':'LTC_USDT:-1:EVENT:42'}
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        r=deepcopy(r);z=r['target_source']['zone']
        matched=[x for x in off._native_zones(hr2,now,c['tick']) if x['kind']==z['kind'] and x['side']==1 and x['known']==z['known'] and x['high']==98.]
        self.assertEqual(len(matched),1)
        r['target_source'].update(zone=matched[0],side=1,native_level=98.)
        r.update(event_id=c['signal_event_key'],frozen=c['primary_target_frozen'],native_rounded_tp=98.,
                 variant_id=market.sha(list(origins.snapshot(c)[5])))
        r['raw_signal']['event_id']=c['signal_event_key'];self.rehash(r)
        for rid,x in zip(r['target_source']['input_receipt_ids'],hr2[5:]):
            b['records'][rid]['bar_sha256']=market.sha(market.bar_tuple(x))
        self.assertEqual(off.compare_off(c,m2,hr2,now,target_receipt=r,bar_receipts=b)['alternative']['status'],'CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY')
        bad={**c,'tp':98.1};bad['primary_target_frozen']=[bad[k] for k in h.FIELDS]
        self.assertEqual(off.compare_off(bad,m2,hr2,now,target_receipt=r,bar_receipts=b)['alternative']['reason'],'PROTECTED_GROSS_OR_BASE_BAND')

    def test_path_criterion_exact_native_swing_parity_and_no_scope_activation(self):
        import alfa_h1_opposing_zone_alt_off as off
        orig=PricePath();c,m,hr,now=orig.fixture()
        native=h.verify_alt_horizon(c,m,hr,now)
        self.assertIsNotNone(native)
        cutoff=c['signal_known_ts']
        x=off._paths(h._frame(m,h.M15,cutoff),h._frame(hr,h.H1,cutoff),c['side'],c['entry'],c['stop'],c['tp'])
        self.assertEqual(x,{k:native[k] for k in x})
        c,m,hr,now,r,b=self.fixture()
        with h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            self.assertEqual(off.compare_off(c,m,hr,now,target_receipt=r,bar_receipts=b)['alternative']['reason'],'ACTIVE_NATIVE_OR_PRIVATE_SCOPE_FORBIDDEN')


class H1ExactFrameReplayDetachedAdapter(unittest.TestCase):
    def test_actual_native_target_representative_detached_trace_and_pair(self):
        import alfa_h1_opposing_zone_frame_off as adapter
        import alfa_alt_target_receipt_provenance as provenance
        import mexc_potential_v1684 as p
        from types import SimpleNamespace
        fixture=H1OpposingZoneDetachedProof()
        c,m,hr,now,receipt,_=fixture.fixture()
        zone=receipt['target_source']['zone']
        series=([],[],[SimpleNamespace(ts=x[0],open=x[1],high=x[2],low=x[3],close=x[4],volume=100.) for x in m],hr,[])
        raw={**c,'risk':1.,'tp':101.,'target_kind':'SMC_PLACEHOLDER'}
        control=p.levels(raw,series,now,[zone],capture_alt=True)
        trace=adapter._Trace()
        with trace.capture():
            rows=p.levels(raw,series,now,[zone],capture_alt=True)
            self.assertEqual(rows,control)
            final=next(x for x in rows if x['tp']==102.)
            final={**final,'primary_target_origin':'ALTERNATIVE_BASE','v168_tp_band':'BASE',
                   'primary_target_frozen':[final[k] for k in h.FIELDS]}
            provenance.target(None,final)
        self.assertFalse(trace.failed)
        self.assertEqual(len(trace.targets),1)
        cand,z,used=next(iter(trace.targets.values()))
        self.assertEqual(z,zone)
        self.assertEqual(adapter._pair(cand,z,used,c[h.READY],now),'CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY')
        self.assertEqual(adapter._pair(cand,{**z,'known':cand['signal_known_ts']},used,c[h.READY],now),'FROZEN_SOURCE_UNKNOWN')
        self.assertEqual(adapter._pair(cand,z,used,now,now),'FROZEN_SOURCE_UNKNOWN')
        # No new horizon witness exists on the original candidate.
        self.assertNotIn(h.PROOF,final);self.assertNotIn(h.DIGEST,final)

    def test_actual_variant_match_requires_exact_identity_and_final_missing_outcome(self):
        import alfa_h1_opposing_zone_frame_off as adapter
        from hashlib import sha256
        c,_,_,_,_,_=H1OpposingZoneDetachedProof().fixture()
        r={k:c[k] for k in ('symbol','signal_event_key','signal_known_ts','side','model_schema','order_type','entry','stop','tp','target_kind')}
        r.update(identity_status='OBSERVED',signal_id_sha256=sha256(c['signal_id'].encode()).hexdigest(),
                 route=c['v167_route'],target_origin='ALTERNATIVE_BASE',horizon_status=adapter.MISSING,outcome=adapter.REFUSAL)
        self.assertTrue(adapter._match_actual(c,r))
        for edit in ({'identity_status':'UNKNOWN'},{'signal_id_sha256':'x'},{'entry':100.1},
                     {'target_origin':'ALTERNATIVE_EXT'},{'horizon_status':'NO_TP_FIRST'},{'outcome':'ADMITTED'}):
            self.assertFalse(adapter._match_actual(c,{**r,**edit}))

    def test_no_manual_trace_or_missing_frame_can_claim_custody(self):
        import alfa_h1_opposing_zone_frame_off as adapter
        from unittest.mock import patch
        with patch.object(adapter.replay,'_arm',side_effect=AssertionError('second native A forbidden')):
            q=adapter.evaluate_existing_a_off(None,{}, {},{},None,None)
            self.assertEqual(q['reason'],'SOURCE_UNAVAILABLE')
            trace=adapter._Trace();trace.targets['synthetic']=None
            q=adapter.evaluate_existing_a_off({}, {}, {}, {}, {}, trace)
            self.assertEqual(q['reason'],'EXISTING_A_CUSTODY_REQUIRED')
            self.assertEqual(trace.targets,{})
        self.assertEqual(q['status'],'HOLD')
        self.assertFalse(q['activation_allowed'])
        self.assertFalse(q['raw_publication'])
        self.assertEqual(q['actual_execution_status'],'NOT_EVALUATED')

    def test_opaque_custody_wrong_A_digest_single_use_and_active_refusal_cleanup(self):
        # Synthetic custody fault-injection only, not a market/baseline claim.
        import alfa_h1_opposing_zone_frame_off as adapter
        from unittest.mock import patch
        from time import perf_counter_ns
        now=3600000*500000
        prior={};depth={};baseline={};ctx={};alt={}
        frame=dict(code_build_sha='a'*40,prior_runtime_sha='b'*40,asof_ts=now,state={'updated_ts':now})
        meta=dict(status='SOURCE_STORED_EPHEMERAL',code_build_sha=frame['code_build_sha'],prior_runtime_sha=frame['prior_runtime_sha'],
                  asof_ts=now,frame_sha256=adapter.source.digest(frame),prior_book_sha256=adapter.source.digest(prior),
                  baseline_receipt_sha256=adapter.source.digest(baseline))
        state=dict(updated_ts=now,main_summary=dict(primary_depth_final_gate=depth,decision_audit=dict(
            native_dna_ab_source=meta,native_dna_ab_receipts=baseline,base_context_diag=ctx,alt_origin_audit=alt)))
        a=dict(depth_status='EXACT_ACTUAL_WALL_PROOF',placements={},summary=dict(decision_audit=dict(
            native_dna_ab_receipts=baseline,base_context_diag=ctx,alt_origin_audit=alt)))
        deadline=lambda:perf_counter_ns()+5_000_000_000
        def prepare():
            with patch.object(adapter.replay,'_arm',return_value=deepcopy(a)) as arm:
                owned,bound=adapter.capture_existing_a_once(frame,prior,depth,meta,deadline_ns=deadline())
            self.assertEqual(arm.call_count,1);self.assertIsNotNone(bound)
            return owned,bound,adapter._CUSTODY[bound][3]
        owned,bound,trace=prepare()
        q=adapter.evaluate_existing_a_off(frame,prior,{},state,deepcopy(owned),bound,deadline_ns=deadline())
        self.assertEqual(q['reason'],'EXISTING_A_CUSTODY_REQUIRED')
        self.assertNotIn(bound,adapter._CUSTODY);self.assertEqual(trace.targets,{})
        # Same object but changed source evidence after seal is refused by the
        # detached custody digest, independently of the existing A parity.
        owned,bound,trace=prepare();owned['placements']['bad']=True
        # The actual state context is intentionally synthetic; use observed
        # context gates so the independent digest check is reached.
        ctx.update(status='OBSERVED',truncated=False)
        alt.update(status='OBSERVED',base_source_missing_provenance={'status':'OBSERVED','by_producer':{'OPPOSING_ZONE_H1':1}})
        q=adapter.evaluate_existing_a_off(frame,prior,{},state,owned,bound,deadline_ns=deadline())
        self.assertEqual(q['reason'],'EXISTING_A_CUSTODY_DIGEST_MISMATCH')
        self.assertNotIn(bound,adapter._CUSTODY);self.assertEqual(trace.targets,{})
        owned,bound,trace=prepare()
        trace.pending['raw-test']=('synthetic',)
        with h.cycle(now,[{'symbol':'LTC_USDT',h.READY:now-1}],True):
            q=adapter.evaluate_existing_a_off(frame,prior,{},state,owned,bound,deadline_ns=deadline())
        self.assertEqual(q['reason'],'ACTIVE_NATIVE_OR_PRIVATE_SCOPE_FORBIDDEN')
        self.assertNotIn(bound,adapter._CUSTODY);self.assertEqual(trace.pending,{})
        # Opaque token is one-use even after refusal; no resumption.
        q=adapter.evaluate_existing_a_off(frame,prior,{},state,owned,bound,deadline_ns=deadline())
        self.assertEqual(q['reason'],'EXISTING_A_CUSTODY_REQUIRED')

    def test_existing_A_reuse_exact_sealed_generated_native_frame_no_second_replay(self):
        # New parity fixture. Ordinary native A evidence is generated once
        # from the saved test fetcher; detached A is then executed once with
        # the explicit observer. Consumer cannot call A again or publish raw.
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from time import perf_counter_ns
        from unittest.mock import patch
        import mexc_profit_v168 as p
        import mexc_multi_scanner as sc
        import test_alfa_runtime as stock
        from test_market_diagnostics import _series
        from test_native_dna_ab_source_replay import SourceReplayTests,src,replay
        from mexc_storage_v1716 import archival_cycle
        import alfa_h1_opposing_zone_frame_off as adapter
        now=stock.DepthLastScheduleTests.NOW
        with TemporaryDirectory() as tmp,patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
            root=Path(tmp);SourceReplayTests().cfg(root);os.environ.pop('GITHUB_RUN_ID',None)
            os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
            calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            state=sc.run_scan(fetcher=fetch,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(r for r in state['instruments'] if r['symbol']=='LINK_USDT')
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=99.99,ask=100.,price=100.,tick=.01)
            series=_series(now,100.)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1'),('Min1','Min5','Min15','Min60'),series):
                rs=[dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=1000.) for b in bars]
                row[key]=rs;row.setdefault('_potential_series',{})[tf]=rs
            helper=stock.TwoRiskSlotsTests();helper.p=p;helper.NOW=now
            raw=helper.candidate('LINK_USDT',side=1,order='MARKET')
            raw.update(setup='SUPERTREND_M15_M1_PULLBACK',family='TREND_PULLBACK',regime='TREND',
                       signal_id='FIXTURE_REUSE_A',signal_event_key='LINK_USDT:1:EVENT:999992',
                       signal_known_ts=now-1000,trigger_tf='M1',status='READY',rejection_codes=[],
                       entry=100.,stop=99.,tp=105.,risk=1.,tick=.01,net_rr=4.8,target_kind='DETECTOR',
                       spread_cost_rate=.0004,rank_score=90.,score=90.,bid=99.99,ask=100.,price=100.)
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            inputs['LINK_USDT']['_alpha_candidates']=[raw]
            prior=dict(_v168_asof=now,_v167_slots=[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS])
            prior[p.paper_session.KEY]={'id':'ALFA_PAPER_CLEAN_START_20261223_V2','started_ts':now-60000,
                 'baseline':dict(trades=0,wins=0,net_usd=0.,gross_profit=0.,gross_loss=0.),
                 'prior_cycles':0,'prior_admissions':0,'asset_baseline':{},'origin_baseline':{}}
            before=deepcopy(prior);n_calls=len(calls)
            cap=src.before(state,inputs,flow,[],True);self.assertEqual(cap['status'],'PREPARED')
            book=deepcopy(prior)
            @archival_cycle
            def actual():
                return p.update(sc,book,state,inputs,[],allow_new=True,flow=flow)
            summary=actual();src.finish(cap,prior,summary);replay._persist_shape(book)
            da=summary['decision_audit'];meta=da['native_dna_ab_source']
            frame,error=src.load_exact(root/'alfa-private',meta,prior,da['native_dna_ab_receipts'])
            self.assertIsNone(error)
            a,bound=adapter.capture_existing_a_once(frame,prior,summary['primary_depth_final_gate'],meta,
                                                    deadline_ns=perf_counter_ns()+5_000_000_000)
            self.assertIsNotNone(bound)
            trace=adapter._CUSTODY[bound][3]
            self.assertGreater(da['target_count'],0)
            self.assertEqual(a['summary']['decision_audit']['native_dna_ab_receipts'],da['native_dna_ab_receipts'])
            self.assertEqual(a['summary']['decision_audit']['base_context_diag'],da['base_context_diag'])
            self.assertEqual(a['summary']['decision_audit']['alt_origin_audit'],da['alt_origin_audit'])
            self.assertFalse(trace.failed)
            actual_state={'updated_ts':now,'main_summary':summary}
            with patch.object(replay,'_arm',side_effect=AssertionError('second native A forbidden')):
                q=adapter.evaluate_existing_a_off(frame,prior,book,actual_state,a,bound,deadline_ns=perf_counter_ns()+5_000_000_000)
            self.assertTrue(q.get('actual_context_parity'),q)
            self.assertTrue(q.get('actual_placement_parity'),q)
            self.assertIn(q['status'],('NO_ELIGIBLE_SOURCE','OBSERVED_DETACHED_SOURCE_PARITY'))
            self.assertEqual(prior,before);self.assertEqual(len(calls),n_calls)
            self.assertFalse(q['activation_allowed']);self.assertFalse(q['raw_publication'])
            self.assertEqual(trace.targets,{})
            self.assertNotIn(bound,adapter._CUSTODY)
            self.assertEqual(len(q['custody_sha256']),64)
            print('H1_OFF_EXISTING_A_PARITY observer_ms=',q['observer_ms'],'preflight_ms=',q['custody_preflight_ms'],'seal_ms=',q['custody_seal_ms'],'generated fixture only')


class M15OpposingZoneDetachedExtension(unittest.TestCase):
    """Generated native M15 zone fixtures only; no real PAPER result."""
    NOW=1798200000000
    TICK=.0001

    def series(self,kind,zside):
        # Deterministic native-zone formation fixture plus one disjoint
        # favorable historical window; not a fitted market or actual order.
        from types import SimpleNamespace
        now=self.NOW;step=h.M15;end=now//step*step;count=58
        start=end-(count+1)*step
        def bar(ts,o,hi,lo,cl):
            if zside==1:o,hi,lo,cl=2-o,2-lo,2-hi,2-cl
            return SimpleNamespace(ts=ts,open=round(o,4),high=round(hi,4),low=round(lo,4),close=round(cl,4),volume=100.)
        tail=[]
        for i in range(count):
            if i<20:o,hi,lo,c=1.,1.0012,.9992,1.0004
            elif i<26:
                o,c=1.0200,1.0204
                hi,lo=(1.0260 if kind=='ORDER_BLOCK' and i==22 else 1.0218),(1.0188 if kind!='ORDER_BLOCK' else 1.0192)
                if i==25:o,hi,lo,c=1.0200,1.0220,1.0190,1.0216
                if kind=='FVG' and i==24:o,hi,lo,c=1.0210,1.0225,1.0200,1.0215
                if kind=='FVG' and i==25:o,hi,lo,c=1.0215,1.0220,1.0130,1.0135
            elif i==26:
                if kind=='FVG':o,hi,lo,c=1.0135,1.0155,1.0110,1.0115
                elif kind=='SWEEP_MSS':o,hi,lo,c=1.0218,1.0245,1.0170,1.0172
                else:o,hi,lo,c=1.0215,1.0218,1.0140,1.0145
            else:
                move=.0004 if (i-27)%3!=0 else .0001
                o=.9960+((i-27)%10)*.0005;c=o+move;hi=c+.0004;lo=o-.0002
            tail.append(bar(start+i*step,o,hi,lo,c))
        prefix=[]
        for i in range(64):
            if i<=25:
                o=.9600+(.0003 if i%2==0 else 0);c=o+.0001;hi=o+.0008;lo=o-.0007
            elif i<=41:
                o=.9601+(i-26)*.0017;c=o+.0016;hi=c+.0002;lo=o-.0002
            else:
                o=.9873;c=o+.0001;hi=o+.0008;lo=o-.0007
            prefix.append(bar(start-64*step+i*step,o,hi,lo,c))
        endh=now//h.H1*h.H1
        hr=[SimpleNamespace(ts=endh-(30-i)*h.H1,open=1.,high=1.005,low=.995,close=1.,volume=100.) for i in range(30)]
        return ([],[],prefix+tail,hr,[])

    def native_fixture(self,kind,zside):
        import mexc_smc_v1686 as smc
        import mexc_profit_v168 as p
        import alfa_h1_opposing_zone_frame_off as adapter
        import alfa_alt_target_receipt_provenance as provenance
        series=self.series(kind,zside);now=self.NOW;side=-zside
        zones=smc.structure_map(series,now,self.TICK)
        z=next(q for q in zones if q['kind']==kind and q['side']==zside and q['step']==h.M15)
        tp=z['low'] if side==1 else z['high'];e=round(tp-side*.0200,4);sl=round(e-side*.0095,4)
        # Original fixture entry geometry is fixed BEFORE native target generation.
        # Native detector target is separate: the zone TP must be a natural ALT_BASE
        # emitted by the unchanged native generator, not an assigned replacement.
        raw=dict(symbol='SUI_USDT',signal_event_key=f'SUI_USDT:{side}:EVENT:9001',signal_id=f'synthetic:{side}:{kind}',
                 side=side,entry=e,stop=sl,risk=round(side*(e-sl),6),tp=round(e+side*.0190,4),
                 tick=self.TICK,order_type='MARKET',v167_route='ST_M1_SHORT_PULLBACK',
                 signal_known_ts=now-10000,target_kind='DETECTOR')
        before=deepcopy(raw)
        control=p.potential_targets(raw,series,now,zones)
        trace=adapter._Trace(source_steps=(h.M15,))
        with trace.capture():
            observed=p.potential_targets(raw,series,now,zones)
            self.assertEqual(observed,control);self.assertEqual(raw,before)
            matches=[c for c in observed if c['tp']==tp and c['primary_target_origin']=='ALTERNATIVE_BASE']
            self.assertEqual(len(matches),1,(kind,zside,observed))
            final=matches[0]
            provenance.target(None,final)
        self.assertFalse(trace.failed)
        self.assertEqual(len(trace.targets),1,(kind,zside,trace.pending))
        c,source_zone,retained_series=next(iter(trace.targets.values()))
        self.assertEqual(source_zone,z)
        self.assertEqual(c['primary_target_frozen'],[c[k] for k in h.FIELDS])
        return c,source_zone,retained_series,now,final

    def test_native_M15_all_four_kinds_long_short_frozen_source_positive(self):
        import alfa_h1_opposing_zone_frame_off as adapter
        import mexc_profit_v168 as p
        for kind in ('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS'):
            for zside in (-1,1):
                with self.subTest(kind=kind,zside=zside):
                    c,z,series,now,final=self.native_fixture(kind,zside)
                    prior=deepcopy(c)
                    self.assertEqual(adapter._pair(c,z,series,now-5000,now,source_steps=(h.M15,)),
                                     'CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY')
                    self.assertEqual(adapter._pair(c,z,series,now-5000,now),'FROZEN_SOURCE_UNKNOWN')
                    self.assertEqual(c,prior)
                    self.assertNotIn(h.PROOF,final);self.assertNotIn(h.DIGEST,final)
                    self.assertEqual(p._primary_target_origin_reason(final,required=True),'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')

    def test_M15_distal_breach_before_decision_future_prefix_and_frozen_negative(self):
        from types import SimpleNamespace
        import alfa_h1_opposing_zone_frame_off as adapter
        c,z,series,now,_=self.native_fixture('ORDER_BLOCK',-1)
        self.assertEqual(adapter._pair(c,z,series,now-5000,now,source_steps=(h.M15,)),
                         'CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY')
        # Same frozen original source has a newly closed distal breach after
        # signal but before delayed decision; native zone no longer live.
        breach=SimpleNamespace(ts=series[2][-1].ts+h.M15,open=z['high']+.001,high=z['high']+.005,
                          low=z['low']-.003,close=z['high']+.002,volume=100.)
        breached=(*series[:2],series[2]+[breach],*series[3:])
        self.assertGreater(breach.ts+h.M15,c['signal_known_ts'])
        self.assertEqual(adapter._pair(c,z,breached,now-5000,now+h.M15+1000,source_steps=(h.M15,)),
                         'M15_ZONE_REPLAY_UNKNOWN')
        future=SimpleNamespace(ts=now+h.M15,open=1.,high=2.,low=.1,close=1.,volume=100.)
        appended=(*series[:2],series[2]+[future],*series[3:])
        self.assertEqual(adapter._pair(c,z,appended,now-5000,now,source_steps=(h.M15,)),
                         'CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY')
        for changed in ({**c,'tp':c['tp']+.0001},{**c,'primary_target_origin':'ALTERNATIVE_EXT'},
                        {**c,'entry':c['entry']+.0001},{**c,'stop':c['stop']-.0001}):
            self.assertEqual(adapter._pair(changed,z,series,now-5000,now,source_steps=(h.M15,)),
                             'FROZEN_SOURCE_UNKNOWN')
        self.assertEqual(adapter._pair(c,z,series,now-5000,now,source_steps=(300000,)),
                         'FROZEN_SOURCE_UNKNOWN')


    def test_H1_existing_frame_short_signed_proximal_regression(self):
        import alfa_h1_opposing_zone_frame_off as adapter
        import alfa_h1_opposing_zone_alt_off as off
        from types import SimpleNamespace
        c,m,hr,now,r,_=H1OpposingZoneDetachedProof().fixture()
        mirror=lambda x:200.-x
        hr2=[SimpleNamespace(ts=x.ts,open=mirror(x.open),high=mirror(x.low),low=mirror(x.high),close=mirror(x.close),volume=x.volume) for x in hr]
        m2=[SimpleNamespace(ts=x[0],open=mirror(x[1]),high=mirror(x[3]),low=mirror(x[2]),close=mirror(x[4]),volume=100.) for x in m]
        c={**c,'side':-1,'stop':101.,'tp':98.,'signal_event_key':'LTC_USDT:-1:EVENT:42'}
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        z0=r['target_source']['zone']
        matches=[z for z in off._native_zones(hr2,now,c['tick']) if z['kind']==z0['kind'] and z['side']==1 and z['known']==z0['known'] and z['high']==98.]
        self.assertEqual(len(matches),1)
        self.assertEqual(adapter._pair(c,matches[0],([],[],m2,hr2,[]),c[h.READY],now),'CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY')



class OpposingZoneNativeProof(unittest.TestCase):
    def formation(self, kind, side, step, order='MARKET'):
        from types import SimpleNamespace
        import mexc_smc_v1686 as smc

        fixture=M15OpposingZoneDetachedExtension()
        original=fixture.series(kind,-side)
        end=fixture.NOW//step*step
        signal=end+1;now=end+125000
        def convert(b,t,shift=0):
            return SimpleNamespace(ts=t,open=b.open+shift,high=b.high+shift,
                low=b.low+shift,close=b.close+shift, volume=100.)
        source=[convert(b,end-(len(original[2])-i)*step) for i,b in enumerate(original[2])]
        m15=[convert(b,end-(len(original[2])-i)*h.M15,-side*.05) for i,b in enumerate(original[2])]
        h1=[convert(b,end//h.H1*h.H1-(len(original[3])-i)*h.H1) for i,b in enumerate(original[3])]
        frames=[[],[],m15,h1,[]]
        index=h.SWING_SOURCE_STEPS.index(step)+2;frames[index]=source
        zones=smc.structure_map(frames,now,fixture.TICK)
        zone=next(z for z in zones if z['kind']==kind and z['step']==step and z['side']==-side)
        tp=zone['low'] if side==1 else zone['high']
        entry=round(tp-side*.02,4);stop=round(entry-side*.0095,4)
        frames[0]=[SimpleNamespace(ts=t,open=entry,high=entry+.0005,low=entry-.0005,close=entry)
                   for t in (end,end+h.M1)]
        raw=dict(symbol='SUI_USDT',signal_event_key=f'SUI_USDT:{side}:EVENT:9001',signal_id=f'{side}:{step}:{kind}',
            side=side,entry=entry,stop=stop,risk=round(side*(entry-stop),6),tp=round(entry+side*.019,4),
            tick=fixture.TICK,order_type=order,v167_route='ST_M1_SHORT_PULLBACK',signal_known_ts=signal,
            target_kind='DETECTOR',bid=entry-.0001,ask=entry+.0001,quote_ts=now-10,quote_valid=True)
        return raw,frames,zones,zone,now,tp

    def issued(self, raw, series, zones, now, tp, *, enabled):
        import mexc_profit_v168 as profit

        ready=[{'symbol':raw['symbol'],h.READY:now-30}]
        with h.cycle(now,ready,True,opposing_zone=enabled):
            witnesses=profit.potential_targets(raw,series,now,zones)
            c=next(x for x in witnesses if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
            observed=h.live_verified(c)
        return c,observed

    def test_native_all_timeframes_kinds_directions_and_order_types(self):
        for step in h.SWING_SOURCE_STEPS:
            for kind in ('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS'):
                for side in (1,-1):
                    for order in ('MARKET','LIMIT'):
                        with self.subTest(step=step,kind=kind,side=side,order=order):
                            raw,series,zones,z,now,tp=self.formation(kind,side,step,order)
                            ctrl,off=self.issued(raw,series,zones,now,tp,enabled=False)
                            self.assertFalse(off);self.assertNotIn(h.PROOF,ctrl)
                            c,on=self.issued(raw,series,zones,now,tp,enabled=True)
                            self.assertTrue(on)
                            self.assertEqual(c[h.PROOF]['version'],h.ZONE_VERSION)
                            self.assertEqual(c[h.PROOF]['source']['zone'],z)
                            self.assertEqual({k:v for k,v in c.items() if k not in (h.PROOF,h.DIGEST)},ctrl)
                            self.assertTrue(h.historical_verified(c,now,opposing_zone=True))
                            with h.cycle(now,[{'symbol':raw['symbol'],h.READY:now-30}],True):
                                self.assertFalse(h.live_verified(c))
                                self.assertFalse(h.historical_verified(c,now))
                                self.assertTrue(h.historical_verified(c,now,opposing_zone=True))
                            from types import SimpleNamespace
                            more=[list(frame) for frame in series]
                            more[h.SWING_SOURCE_STEPS.index(step)+2].append(
                                SimpleNamespace(ts=now//step*step+step,open=1.,high=1.5,low=.5,close=1.))
                            candidate,_=self.issued(raw,more,zones,now,tp,enabled=True)
                            self.assertEqual(candidate[h.DIGEST],c[h.DIGEST])

    def test_same_distance_after_unsupported_m5_pivot_preserves_exact_zone(self):
        from types import SimpleNamespace
        import mexc_potential_v1684 as potential

        for step in h.SWING_SOURCE_STEPS:
            for side in (1,-1):
                with self.subTest(step=step,side=side):
                    raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',side,step)
                    start=now//300000*300000-30*300000
                    e=raw['entry']
                    def m5(p):
                        return [SimpleNamespace(ts=start+i*300000,open=e,close=e,
                            high=p if side==1 and i==15 else e+.001,
                            low=p if side==-1 and i==15 else e-.001) for i in range(30)]
                    series[1]=m5(tp)
                    ready=[{'symbol':raw['symbol'],h.READY:now-30}]
                    with h.cycle(now,ready,True,opposing_zone=False):
                        old=potential.zones(raw,series,now,zones,capture_alt=True)
                        exact=next(x for x in old if x['distance']==side*(tp-e))
                        self.assertNotIn(h.SOURCE,exact)
                    with h.cycle(now,ready,True,opposing_zone=True):
                        new=potential.zones(raw,series,now,zones,capture_alt=True)
                        exact=next(x for x in new if x['distance']==side*(tp-e))
                        self.assertEqual(exact[h.SOURCE],{'source_type':h.ZONE_SOURCE,'zone':z})
                        self.assertEqual([{k:v for k,v in x.items() if k!=h.SOURCE} for x in new],
                            [{k:v for k,v in x.items() if k!=h.SOURCE} for x in old])
                    candidate,verified=self.issued(raw,series,zones,now,tp,enabled=True)
                    self.assertTrue(verified)
                    self.assertEqual(candidate[h.PROOF]['source']['zone'],z)
                    # A nearby but distinct representative price cannot inherit the zone.
                    near=round(tp-side*raw['tick'],4)
                    series[1]=m5(near)
                    with h.cycle(now,ready,True,opposing_zone=True):
                        merged=potential.zones(raw,series,now,zones,capture_alt=True)
                        shifted=next(x for x in merged if x['distance']==side*(near-e))
                        self.assertNotIn(h.SOURCE,shifted)

    def test_historical_zone_requires_explicit_opt_in(self):
        raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',1,h.H4)
        c,on=self.issued(raw,series,zones,now,tp,enabled=True)
        self.assertTrue(on)
        self.assertFalse(h.historical_verified(c,now))
        self.assertFalse(h.historical_verified(c,now,opposing_zone=False))
        self.assertFalse(h.historical_verified(c,now,opposing_zone=1))
        self.assertTrue(h.historical_verified(c,now,opposing_zone=True))
        with h.cycle(now,[{'symbol':raw['symbol'],h.READY:now-30}],True):
            self.assertFalse(h.live_verified(c))

    def test_retained_zone_order_witness_survives_flag_off(self):
        import mexc_profit_v168 as profit
        from test_alfa_runtime import TwoRiskSlotsTests

        for side in (1,-1):
            with self.subTest(side=side):
                raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',side,h.H4,'LIMIT')
                fx=TwoRiskSlotsTests(methodName='runTest')
                fx.NOW=now;fx.setUp();self.addCleanup(fx.doCleanups)
                c={**fx.candidate(raw['symbol'],side,'LIMIT'),**raw,
                    'spread_cost_rate':0.,'funding_rate':0.}
                c['contract_spec'].update(contractSize=.1,maxLeverage=10,maxVol=100000)
                fx.native_target(c)
                c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
                ready=[{'symbol':c['symbol'],h.READY:now-30}]
                with h.cycle(now,ready,True,opposing_zone=True):
                    alt=next(x for x in profit.potential_targets(c,series,now,zones)
                        if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
                    self.assertTrue(h.live_verified(alt))
                    sizing=profit.size(alt,fx.book,primary_final=True)
                    self.assertIsNotNone(sizing,alt.get('alpha_execution_reason'))
                    self.assertGreaterEqual(sizing['v168_net_tp_usd'],10)
                    self.assertLessEqual(sizing['portfolio_reserved_risk_usd'],7.5)
                    placed=fx.put(alt,'PENDING_LIMIT',sizing=sizing)
                    placed['placed_ts']=now;placed.pop(h.PROOF,None)
                # ON receipt may be retained and validated at original placement;
                # rollback must not cancel this order or free its occupied risk slot.
                with h.cycle(now,ready,True,opposing_zone=False):
                    self.assertFalse(h.historical_verified(alt,now))
                    self.assertEqual(profit._primary_target_origin_reason(alt,required=True),
                        'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN')
                    self.assertTrue(profit._valid_primary_leverage_record(placed,sizing))
                    self.assertEqual(profit.exposure(placed,now+120000),
                        (sizing['portfolio_reserved_risk_usd'],sizing['position_usdt'],
                         sizing['v168_reserved_margin_usd']))
                broken=deepcopy(placed);bs=broken['sizing'];w=bs['primary_leverage_witness']
                w['candidate'][h.PROOF]['source']['zone']['touches']+=1
                w['candidate'][h.DIGEST]=h._digest(w['candidate'][h.PROOF])
                broken[h.DIGEST]=w['candidate'][h.DIGEST]
                bs['primary_leverage_witness_sha256']=profit._leverage_witness_digest(w)
                self.assertFalse(profit._valid_primary_leverage_record(broken,bs))

    def test_memory_retest_zone_source_never_marked_supported(self):
        import mexc_potential_v1684 as potential

        raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',1,h.H4)
        raw['v167_route']='MEMORY_RETEST'
        with h.cycle(now,[{'symbol':raw['symbol'],h.READY:now-30}],True,opposing_zone=True):
            trace=h.source_trace(now)
            levels=potential.zones(raw,series,now,zones,capture_alt=True,_source_trace=trace)
            self.assertFalse(trace['failed'])
            zone_entries=[allowed for producer,allowed in trace['raw'].values()
                if producer.startswith('OPPOSING_ZONE_')]
            self.assertTrue(zone_entries)
            self.assertFalse(any(zone_entries))
            target=next(x for x in levels if x['distance']==raw['side']*(tp-raw['entry']))
            self.assertNotIn(h.SOURCE,target)

    def test_off_origin_diagnostic_status_keys_unchanged(self):
        import alfa_target_origin_diagnostics as diag
        legacy=('VERIFIED_CONDITIONAL_PRICE_PATH','NOT_ATTEMPTED_INPUT_CLOCK',
            'NOT_ATTEMPTED_SOURCE_MISSING','NOT_ATTEMPTED_FRAME_MISSING','NOT_ATTEMPTED_H4_DISABLED',
            'TARGET_POLICY_UNKNOWN','TARGET_IDENTITY_UNKNOWN','TARGET_CLOCK_UNKNOWN','TARGET_GEOMETRY_UNKNOWN',
            'SOURCE_UNKNOWN','FRAME_UNKNOWN','SOURCE_PIVOT_UNKNOWN','SOURCE_CLOCK_UNKNOWN',
            'SOURCE_GEOMETRY_UNKNOWN','ATR_HISTORY_UNKNOWN','H4_LIVENESS_UNKNOWN','H4_TARGET_ALREADY_TOUCHED',
            'NO_COMPATIBLE_WINDOWS','NO_TP_FIRST','EVALUATION_ERROR','ISSUE_ERROR')
        raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',1,h.H4)
        ready=[{'symbol':raw['symbol'],h.READY:now-30}]
        for enabled in (False,True):
            with self.subTest(enabled=enabled),h.cycle(now,ready,True,opposing_zone=enabled):
                # Explicit history status keeps this test independent of source capture.
                c={**raw,'primary_target_origin':'ALTERNATIVE_BASE','v168_tp_band':'BASE',
                    'target_kind':'V1684_CONFIRMED_ZONE','model_schema':'FIXTURE'}
                c['primary_target_frozen']=[c[k] for k in h.FIELDS]
                report=diag.summarize([diag.snapshot(c)],[diag.ALT_REASON],now,
                    history_statuses=['NOT_ATTEMPTED_SOURCE_MISSING'])
                self.assertEqual(report['status'],'OBSERVED')
                keys=set(report['base_horizon_status'])
                self.assertEqual(keys,set(h.BASE_STATUS if enabled else legacy))

    def test_partial_source_frame_distal_liveness_pre_signal_both_sides(self):
        from types import SimpleNamespace

        for step in h.SWING_SOURCE_STEPS:
            for side in (1,-1):
                with self.subTest(step=step,side=side):
                    raw,series,zones,zone,now,tp=self.formation('ORDER_BLOCK',side,step)
                    original_end=raw['signal_known_ts']-1
                    end=original_end+5*h.M1
                    now=end+125000
                    e=raw['entry'];tick=raw['tick']
                    raw.update(signal_known_ts=end+1,quote_ts=now-10)
                    series[0]=[SimpleNamespace(ts=t,open=e,high=e+.0005,
                        low=e-.0005,close=e) for t in range(original_end,end+2*h.M1,h.M1)]
                    c={**raw,'tp':tp,'target_kind':'V1684_CONFIRMED_ZONE',
                        'v168_tp_band':'BASE','primary_target_origin':'ALTERNATIVE_BASE',
                        h.READY:now-30,h.SOURCE:{'source_type':h.ZONE_SOURCE,'zone':zone}}
                    c['primary_target_frozen']=[c[k] for k in h.FIELDS]
                    def verify(m1):
                        notes=[]
                        proof=h.verify_alt_horizon(c,series[2],series[3],now,
                            closed_h4=series[4],closed_m1=m1,opposing_zone=True,_diagnostic=notes.append)
                        return proof,notes
                    good=series[0]
                    proof,reasons=verify(good)
                    self.assertIsNotNone(proof,reasons)
                    accepted={**c,h.PROOF:proof,h.DIGEST:h._digest(proof)}
                    self.assertTrue(h.historical_verified(accepted,now,opposing_zone=True))
                    conflict=deepcopy(accepted)
                    # Distal and signal-minute witnesses overlap. A conflicting
                    # report of the same actual minute must fail historical replay.
                    conflict[h.PROOF]['distal_liveness']['coverage'][-1][1][-1][2]+=.0001
                    conflict[h.DIGEST]=h._digest(conflict[h.PROOF])
                    self.assertFalse(h.historical_verified(conflict,now,opposing_zone=True))
                    pierced=[SimpleNamespace(**vars(b)) for b in good]
                    if side==1:pierced[0].high=zone['high']+5*tick
                    else:pierced[0].low=zone['low']-5*tick
                    self.assertEqual(verify(pierced),(None,['OPPOSING_ZONE_DISTAL_BREACHED']))
                    self.assertEqual(verify(good[1:]),(None,['OPPOSING_ZONE_LIVENESS_UNKNOWN']))
                    self.assertEqual(verify(good[:1]+good),(None,['OPPOSING_ZONE_LIVENESS_UNKNOWN']))
                    extra=SimpleNamespace(ts=end+3*h.M1,open=e,high=zone['high']+.1,
                        low=max(tick,zone['low']-.1),close=e)
                    self.assertEqual(verify(good+[extra]),(proof,[]))

    def test_distal_liveness_exact_hierarchical_closed_intervals(self):
        # Test all source/lower-frame boundaries and both native distal sides.
        # Same native tick tolerance as structure_map; no duplicated aggregation.
        start=1800000000000//h.H4*h.H4;tick=.01
        for step,units in ((h.H4,(h.H1,h.M15,h.M1)),(h.H1,(h.M15,h.M1)),(h.M15,(h.M1,))):
            for side in (1,-1):
                with self.subTest(step=step,side=side):
                    zone=dict(step=step,side=-side,low=101.,high=102.)
                    lower_counts={h.H1:2,h.M15:2,h.M1:3}
                    # Build nonoverlapping fully closed ranges plus one open minute.
                    e=100. if side==1 else 103.
                    cursor=start;frames={h.H1:[],h.M15:[],h.M1:[]};expected=[]
                    for lower in units:
                        bars=[[cursor+i*lower,e,e+.1,e-.1,e] for i in range(lower_counts[lower])]
                        frames[lower]=bars;expected.append([lower,bars])
                        cursor+=lower*len(bars)
                    now=cursor+5
                    self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,frames,now),({'coverage':expected,'overlap':[]},None))
                    for lower in units:
                        gap=deepcopy(frames);gap[lower].pop(0)
                        self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,gap,now),
                            (None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'))
                        duplicate=deepcopy(frames);duplicate[lower].append(deepcopy(duplicate[lower][0]))
                        self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,duplicate,now),
                            (None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'))
                        pierced=deepcopy(frames)
                        if side==1:pierced[lower][0][2]=zone['high']+5*tick
                        else:pierced[lower][0][3]=zone['low']-5*tick
                        self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,pierced,now),
                            (None,'OPPOSING_ZONE_DISTAL_BREACHED'))
                    future=deepcopy(frames)
                    future[h.M1].append([cursor,e,max(e,zone['high'])+1.,min(e,zone['low'])-1.,e])
                    self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,future,now),({'coverage':expected,'overlap':[]},None))
                    self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,{},start),({'coverage':[],'overlap':[]},None))

    def test_redundant_closed_lower_distal_breach_is_not_ignored(self):
        start=1800000000000//h.H4*h.H4;tick=.01
        for step,coarse,smaller in ((h.H4,h.H1,h.M15),(h.H4,h.H1,h.M1),
                                    (h.H1,h.M15,h.M1)):
            for side in (1,-1):
                with self.subTest(step=step,coarse=coarse,smaller=smaller,side=side):
                    zone=dict(step=step,side=-side,low=101.,high=102.)
                    e=100. if side==1 else 103.
                    end=start+coarse+2*h.M1;now=end+5
                    def row(t):return [t,e,e+.1,e-.1,e]
                    frames={h.H1:[],h.M15:[],h.M1:[row(t) for t in range(start+coarse,end,h.M1)]}
                    frames[coarse]=[row(start)]
                    observed=row(start+smaller)
                    frames[smaller].insert(0,observed)
                    accepted,reason=h._opposing_zone_distal_liveness(zone,tick,frames,now)
                    self.assertIsNotNone(accepted,reason)
                    self.assertEqual(accepted['overlap'],[[smaller,[observed]]])
                    duplicate=deepcopy(frames);duplicate[smaller].append(deepcopy(observed))
                    self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,duplicate,now),
                        (None,'OPPOSING_ZONE_LIVENESS_UNKNOWN'))
                    adverse=deepcopy(frames)
                    if side==1:adverse[smaller][0][2]=zone['high']+5*tick
                    else:adverse[smaller][0][3]=zone['low']-5*tick
                    self.assertEqual(h._opposing_zone_distal_liveness(zone,tick,adverse,now),
                        (None,'OPPOSING_ZONE_DISTAL_BREACHED'))

    def test_rejects_forged_sources_and_noncausal_frames(self):
        from types import SimpleNamespace

        raw,series,zones,z,now,tp=self.formation('ORDER_BLOCK',1,h.H4)
        candidate,_=self.issued(raw,series,zones,now,tp,enabled=True)
        receipt=candidate[h.PROOF]
        row={**candidate,h.READY:now-30,h.SOURCE:receipt['source']}

        def verify(c,frames=series):
            reasons=[]
            result=h.verify_alt_horizon(c,frames[2],frames[3],now,
                closed_h4=frames[4],closed_m1=frames[0],opposing_zone=True,_diagnostic=reasons.append)
            return result,reasons

        self.assertEqual(verify(row),(receipt,[]))
        for name,value in (('touches',z['touches']+1),('high',z['high']+.001),
                           ('low',z['low']-.001),('atr',z['atr']*1.01),
                           ('known',now+h.H4),('known',z['known']+1),('side',1)):
            with self.subTest(field=name,value=value):
                bad={**row,h.SOURCE:{'source_type':h.ZONE_SOURCE,'zone':{**z,name:value}}}
                self.assertEqual(verify(bad),(None,['OPPOSING_ZONE_REPLAY_UNKNOWN']))
        breach=[list(s) for s in series]
        stamp=breach[4][-2].ts
        breach[4][-2]=SimpleNamespace(ts=stamp,open=z['high'],high=z['high']+.003,
            low=z['low']-.003,close=z['high'])
        self.assertEqual(verify(row,breach),(None,['OPPOSING_ZONE_REPLAY_UNKNOWN']))
        gap=[list(s) for s in series];gap[4].pop(-2)
        self.assertEqual(verify(row,gap),(None,['OPPOSING_ZONE_REPLAY_UNKNOWN']))
        touched=[list(s) for s in series]
        touched[0][0]=SimpleNamespace(ts=touched[0][0].ts,open=raw['entry'],high=tp,
            low=raw['entry']-.0001,close=raw['entry'])
        self.assertEqual(verify(row,touched),(None,['OPPOSING_ZONE_TARGET_ALREADY_TOUCHED']))
        self.assertEqual(verify({**row,'primary_target_origin':'ALTERNATIVE_EXT'}),(None,['TARGET_POLICY_UNKNOWN']))
        self.assertEqual(verify({**row,'v167_route':'MEMORY_RETEST'}),(None,['SOURCE_UNKNOWN']))
        mixed={**row,h.SOURCE:{**row[h.SOURCE],'center_ts':z['known']-h.H4,'step':h.H4}}
        self.assertEqual(verify(mixed),(None,['OPPOSING_ZONE_REPLAY_UNKNOWN']))
        forged=deepcopy(candidate)
        forged[h.PROOF]['source_type']='SWING'
        forged[h.DIGEST]=h._digest(forged[h.PROOF])
        self.assertFalse(h.historical_verified(forged,now,opposing_zone=True))

class FirstPassagePassiveDiagnostic(unittest.TestCase):
    def fixture(self,mode,side=1):
        from mexc_direction import signal_event_key
        c,_,_,_=PricePath().fixture()
        start=3600000*500000;n=145;level=101.5 if mode=='TIMEOUT' else 100.
        m=[[start+i*h.M15,level,level+.2,level-.2,level] for i in range(n)]
        m[20][2]=102.
        if mode=='MIXED':m[20][3]=98.
        if mode=='STOP':
            for i in range(n-h.N-1,14,-h.N):m[i+4][3]=98.
        signal=start+n*h.M15+1;now=signal+200;end=signal//h.H1*h.H1
        hr=[[end-(16-i)*h.H1,100.,100.6,99.4,100.] for i in range(16)]
        if side==-1:
            mirror=lambda x:[x[0],200-x[1],200-x[3],200-x[2],200-x[4]]
            m=list(map(mirror,m));hr=list(map(mirror,hr));c.update(side=-1,stop=101.,tp=98.)
        c.update(signal_known_ts=signal,signal_event_key=signal_event_key(c['symbol'],side,signal),
                 model_schema='TEST_NATIVE',**{h.SOURCE:dict(step=h.M15,center_ts=m[20][0],native_level=c['tp'],
                    distance=2.,confirmed_ms=m[22][0]),h.READY:signal+100})
        c['primary_target_frozen']=[c[k] for k in h.FIELDS]
        return c,m,hr,now

    def observe(self,c,m,hr,now,enabled,*,duplicate=False):
        from alfa_decision_audit import CycleAudit
        from alfa_alt_first_passage_diag import capture
        with capture(enabled),h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            audit=CycleAudit(now,origin_diagnostics=True)
            h.issue(c,m,hr,now,c[h.SOURCE])
            status=h.diagnostic_status(c,now)
            reason='NOT_ELIGIBLE' if status=='VERIFIED_CONDITIONAL_PRICE_PATH' else 'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'
            audit.target(0,c,{'reason':reason})
            if duplicate:
                twin=deepcopy(c);h.issue(twin,m,hr,now,twin[h.SOURCE]);audit.target(0,twin,{'reason':reason})
            out=audit.finish({},[],[],[],[],[])['alt_origin_audit']
            return status,out

    def test_stop_timeout_mixed_native_terminal_counts_no_double_count(self):
        for mode,expected in [('STOP','STOP_ONLY'),('TIMEOUT','TIMEOUT_ONLY'),('MIXED','MIXED_STOP_TIMEOUT')]:
            for side in (1,-1):
                with self.subTest(mode=mode,side=side):
                    c,m,hr,now=self.fixture(mode,side)
                    status,out=self.observe(c,m,hr,now,True,duplicate=True)
                    self.assertEqual(status,'NO_TP_FIRST')
                    d=out['first_passage_diagnostics']
                    self.assertEqual(d['status'],'OBSERVED')
                    self.assertEqual(d['unique_variants'],1);self.assertEqual(d['observed_base_rows'],2)
                    self.assertEqual(d['duplicate_observations'],1)
                    row=d['records'][0]
                    self.assertEqual(row['path_class'],expected,row)
                    self.assertEqual(row['m15_frame_bars'],145)
                    self.assertEqual(row['compatible_windows'],sum(row['window_outcomes'].values()))
                    self.assertEqual(row['window_outcomes']['TP_FIRST'],0)
                    self.assertEqual(d['by_source']['SWING_M15']['no_tp_first_variants'],1)
                    self.assertEqual(d['by_source']['SWING_M15']['no_tp_first_windows'],row['window_outcomes'])
                    self.assertNotIn(c['signal_event_key'],str(d));self.assertNotIn(str(m[0]),str(d))

    def test_off_byte_parity_and_native_proof_unchanged(self):
        c,m,hr,now=self.fixture('TP')
        a,b=deepcopy(c),deepcopy(c)
        _,off=self.observe(a,m,hr,now,False)
        _,on=self.observe(b,m,hr,now,True)
        self.assertNotIn('first_passage_diagnostics',off)
        self.assertEqual(a,b)
        d=on.pop('first_passage_diagnostics')
        self.assertEqual(on,off)
        self.assertEqual(d['status'],'OBSERVED')
        self.assertIn(h.PROOF,b)
        paths=b[h.PROOF]['paths'];row=d['records'][0]
        self.assertEqual(row['compatible_windows'],len(paths))
        self.assertEqual(row['window_outcomes']['TP_FIRST'],sum(p[-1]=='TP' for p in paths))
        _,nonbool=self.observe(deepcopy(c),m,hr,now,1)
        self.assertEqual(nonbool,off)

    def test_gap_and_missing_path_are_unknown_not_zero(self):
        c,m,hr,now=self.fixture('TIMEOUT')
        status,out=self.observe(c,m[:80]+m[81:],hr,now,True)
        self.assertEqual(status,'FRAME_UNKNOWN')
        d=out['first_passage_diagnostics'];row=d['records'][0]
        self.assertEqual(row['path_class'],'NOT_EVALUATED')
        self.assertIsNone(row['compatible_windows']);self.assertIsNone(row['window_outcomes'])
        self.assertEqual(d['by_source']['SWING_M15']['path_not_evaluated_variants'],1)


    def test_exact_native_h4_swing_and_opposing_zone_no_tp_source_join(self):
        from types import SimpleNamespace
        from mexc_direction import signal_event_key
        from mexc_profit_v168 import potential_targets
        from alfa_decision_audit import CycleAudit
        from alfa_alt_first_passage_diag import capture
        for kind in ('SWING','OPPOSING_ZONE'):
            for side in (1,-1):
                with self.subTest(kind=kind,side=side):
                    if kind=='SWING':
                        raw,series,now=H4SwingPricePath().fixture(side,'MARKET');zones=[];tp=100.+2*side
                        level=100.+.5*side;span=.2
                    else:
                        raw,series,zones,_,now,tp=OpposingZoneNativeProof().formation('FVG',side,h.H4,'MARKET')
                        level=raw['entry']+.01*side;span=.0005
                    raw['signal_event_key']=signal_event_key(raw['symbol'],side,raw['signal_known_ts'])
                    series=list(series)
                    # Preserve native H4 source and actual M1/H1 liveness;
                    # replace ONLY generated M15 price path with flat analogues
                    # that cannot reach this natural frozen target.
                    series[2]=[SimpleNamespace(ts=x.ts,open=level,high=level+span,low=level-span,close=level,volume=100.) for x in series[2]]
                    with capture(True),h.cycle(now,[{'symbol':raw['symbol'],h.READY:now-30}],True,opposing_zone=kind=='OPPOSING_ZONE'):
                        vs=potential_targets(raw,series,now,zones)
                        c=next(x for x in vs if x['tp']==tp and x['primary_target_origin']=='ALTERNATIVE_BASE')
                        self.assertEqual(h.diagnostic_status(c,now),'NO_TP_FIRST')
                        audit=CycleAudit(now,origin_diagnostics=True)
                        for v in vs:
                            reason='ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN' if v.get('primary_target_origin') in ('ALTERNATIVE_BASE','ALTERNATIVE_EXT') and not h.live_verified(v) else 'NOT_ELIGIBLE'
                            audit.target(0,v,{'reason':reason})
                        out=audit.finish({},[],[],[],[],[])['alt_origin_audit']['first_passage_diagnostics']
                        self.assertEqual(out['status'],'OBSERVED',out)
                        r=out['by_source'][kind+'_H4']
                        self.assertGreaterEqual(r['no_tp_first_variants'],1)
                        self.assertGreater(r['no_tp_first_windows']['TIMEOUT'],0)
                        self.assertEqual(r['no_tp_first_windows']['TP_FIRST'],0)

    def test_scope_and_observation_failure_are_passive_and_immutable(self):
        from alfa_alt_first_passage_diag import capture,Observer
        from alfa_decision_audit import CycleAudit
        from unittest.mock import patch
        c,m,hr,now=self.fixture('TP')
        baseline=h.verify_alt_horizon(c,m,hr,now)
        self.assertIsNotNone(baseline)
        observed=h.verify_alt_horizon(c,m,hr,now,_path_observation=lambda *a:a[-1][0].__setitem__(3,'STOP'))
        self.assertEqual(observed,baseline)  # immutable tuples, no proof change
        with capture(True),h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            outer=h._DIAGNOSTIC.get()['first_passage'];self.assertIsNotNone(outer)
            with h.cycle(now+10,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
                self.assertIsNone(h._DIAGNOSTIC.get()['first_passage'])
            self.assertIs(h._DIAGNOSTIC.get()['first_passage'],outer)
            with patch.object(Observer,'paths',side_effect=RuntimeError('observer fail')):
                h.issue(c,m,hr,now,c[h.SOURCE])
            self.assertEqual(c[h.PROOF],baseline);self.assertTrue(h.live_verified(c))
            audit=CycleAudit(now,origin_diagnostics=True);audit.target(0,c,{'reason':'NOT_ELIGIBLE'})
            report=audit.finish({},[],[],[],[],[])['alt_origin_audit']['first_passage_diagnostics']
            self.assertEqual(report['status'],'INCOMPLETE')
            self.assertIsNone(report['records'][0]['window_outcomes'])

    def test_conflict_and_capture_cap_never_count_unknown_as_no_tp(self):
        from alfa_alt_first_passage_diag import capture,Observer
        from alfa_decision_audit import CycleAudit
        from unittest.mock import patch
        c,m,hr,now=self.fixture('TIMEOUT')
        with capture(True),h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            with patch('alfa_alt_first_passage_diag.MAX_VARIANTS',0):
                h.issue(c,m,hr,now,c[h.SOURCE])
            audit=CycleAudit(now,origin_diagnostics=True);audit.target(0,c,{'reason':'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'})
            report=audit.finish({},[],[],[],[],[])['alt_origin_audit']['first_passage_diagnostics']
            self.assertEqual(report['status'],'INCOMPLETE') # capture cap prevented exact evidence
        with capture(True),h.cycle(now,[{'symbol':c['symbol'],h.READY:c[h.READY]}],True):
            h.issue(c,m,hr,now,c[h.SOURCE])
            o=h._DIAGNOSTIC.get()['first_passage'];o.status(h._diagnostic_key(c),'NO_COMPATIBLE_WINDOWS')
            audit=CycleAudit(now,origin_diagnostics=True);audit.target(0,c,{'reason':'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'})
            report=audit.finish({},[],[],[],[],[])['alt_origin_audit']['first_passage_diagnostics']
            self.assertEqual(report['status'],'INCOMPLETE')
            self.assertIsNone(report['records'][0]['window_outcomes'])
            self.assertEqual(report['by_source']['SWING_M15']['no_tp_first_variants'],0)


    def test_full_native_update_hot_scope_exact_existing_jit_result(self):
        from alfa_alt_first_passage_diag import capture
        from test_atlas_combined_native import FullNativeUpdate
        # Existing independently verified complete generated lifecycle, not
        # a second implementation or bypassed financial gate. Observer is
        # enabled OUTSIDE p.update; the inner actual JIT t1 scope stays OFF.
        for zone in (False,True):
            with self.subTest(zone=zone):
                base=FullNativeUpdate(methodName='runTest')
                off=base.run_model_alt('MARKET',True,zone=zone)
                with capture(True):
                    on=base.run_model_alt('MARKET',True,zone=zone)
                d=on['decision_audit']['alt_origin_audit'].pop('first_passage_diagnostics')
                self.assertEqual(d['status'],'OBSERVED',d)
                self.assertEqual(off['decision_audit']['alt_origin_audit'],on['decision_audit']['alt_origin_audit'])
                self.assertEqual(off['primary_depth_final_gate'],on['primary_depth_final_gate'])
                for field in ('admissions','open_count','reserved_usdt','margin_used_usdt','balance_usdt'):
                    self.assertEqual(off[field],on[field])
                self.assertEqual(d['by_source']['OPPOSING_ZONE_H4' if zone else 'SWING_H4']['path_evaluated_variants'],2)

    def test_display_omission_does_not_truncate_exact_aggregate(self):
        from unittest.mock import patch
        c,m,hr,now=self.fixture('MIXED')
        with patch('alfa_alt_first_passage_diag.MAX_RECORDS',0):
            _,out=self.observe(c,m,hr,now,True)
        r=out['first_passage_diagnostics']
        self.assertEqual(r['status'],'OBSERVED')
        self.assertEqual(r['records'],[]);self.assertEqual(r['omitted'],1)
        a=r['by_source']['SWING_M15']
        self.assertEqual(a['no_tp_first_variants'],1);self.assertEqual(sum(a['no_tp_first_windows'].values()),a['no_tp_first_compatible_windows'])
        self.assertEqual(a['no_tp_first_classes'],{'MIXED_STOP_TIMEOUT':1})


    def test_existing_persisted_runtime_explicit_scope_no_extra_get(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import os,shutil
        from unittest.mock import patch
        import alfa_runtime as rt
        import test_alfa_runtime as stock
        from alfa_alt_first_passage_diag import capture
        now=1798200120000
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            a=Path(d)/'a'/'.alfa-state';b=Path(d)/'b'/'.alfa-state';a.parent.mkdir();b.parent.mkdir()
            previous=now-120000
            with patch('time.time',return_value=previous/1000),patch('time.time_ns',return_value=previous*1_000_000):
                rt.run_one(a,bootstrap=True,fetcher=stock.fixture)
            shutil.copytree(a,b,symlinks=True)
            rosters=[[],[]]
            def fetch(arm):
                def read(url,timeout=7.):
                    rosters[arm].append(url)
                    return stock.fixture(url)
                return read
            with patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1_000_000):
                off=rt.run_one(a,fetcher=fetch(0))
                with capture(True):on=rt.run_one(b,fetcher=fetch(1))
            self.assertEqual(sorted(rosters[0]),sorted(rosters[1]))
            before=off['main_summary'];after=on['main_summary']
            self.assertNotIn('first_passage_diagnostics',before['decision_audit']['alt_origin_audit'])
            observed=after['decision_audit']['alt_origin_audit'].pop('first_passage_diagnostics')
            self.assertEqual(observed['status'],'OBSERVED')
            self.assertEqual(before['decision_audit']['alt_origin_audit'],after['decision_audit']['alt_origin_audit'])
            for field in ('admissions','trades','balance_usdt','equity_usdt','reserved_usdt','free_slots','open_count'):
                self.assertEqual(before[field],after[field])

    def test_constructor_status_failure_does_not_change_native_audit(self):
        from alfa_alt_first_passage_diag import Observer
        from unittest.mock import patch
        c,m,hr,now=self.fixture('TP')
        before=deepcopy(c)
        _,expected=self.observe(before,m,hr,now,False)
        for obj,method in ((Observer,'__init__'),(Observer,'status')):
            with self.subTest(method=method),patch.object(obj,method,side_effect=RuntimeError('passive failure')):
                after=deepcopy(c)
                _,recorded=self.observe(after,m,hr,now,True)
                diag=recorded.pop('first_passage_diagnostics')
                self.assertEqual(diag['status'],'INCOMPLETE')
                self.assertEqual(diag['reason'],'OBSERVER_FAILURE')
                self.assertEqual(recorded,expected)
                self.assertEqual(before,after)


    def test_cli_authority_only_and_capture_cleanup(self):
        import alfa_runtime as rt
        from alfa_alt_first_passage_diag import requested
        from unittest.mock import patch
        import sys
        records=[]
        def fake_run(*a,**kw):
            records.append(requested())
            return dict(updated_ts=1,health=dict(status='OK',fresh_quotes=7))
        with patch.object(rt,'run_one',side_effect=fake_run),patch('os.umask'):
            # A detached normal CLI invocation never enables the observer.
            with patch.object(sys,'argv',['alfa_runtime.py']):
                self.assertEqual(rt.main(),0)
            # Exact native authority rejection must prevent the call.
            with patch.object(sys,'argv',['alfa_runtime.py','--atlas-native']), \
                    patch.object(rt,'_ordinary_atlas_cli',side_effect=ValueError('authority')):
                self.assertEqual(rt.main(),2)
            # Only the successfully authorized ordinary native CLI reaches it.
            with patch.object(sys,'argv',['alfa_runtime.py','--atlas-native']), \
                    patch.object(rt,'_ordinary_atlas_cli',return_value=dict(keep_alive=True,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True)):
                self.assertEqual(rt.main(),0)
        self.assertEqual(records,[False,True])
        self.assertFalse(requested())

    def test_guarded_native_cli_persisted_and_same_market_roster(self):
        import alfa_runtime as rt
        import test_alfa_runtime as stock
        from alfa_public_market_session import MarketSession
        from alfa_alt_first_passage_diag import requested
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Lock
        from unittest.mock import patch
        import json,os,shutil,sys
        now=1798310000000
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True):
            roots=[Path(tmp)/tag/'alfa-private'/'.alfa-state' for tag in ('base','observer')]
            for root in roots:root.parent.mkdir(parents=True)
            first=now-120000
            with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                rt.run_one(roots[0],bootstrap=True,fetcher=stock.fixture)
            shutil.copytree(roots[0],roots[1],symlinks=True)
            summaries=[];memories=[];rosters=[]
            for i,root in enumerate(roots):
                env={'RUNNER_TEMP':str(root.parent.parent),'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                     'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                     'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                     'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                     'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234',
                     'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
                calls=[];lock=Lock()
                def collect(session,url,timeout=7.):
                    with lock:calls.append(url)
                    return stock.fixture(url)
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.),patch.object(MarketSession,'__call__',new=collect):
                    if i:
                        # Isolate PR153 observer parity from the separately
                        # tested, intentionally different Two-Phase request roster.
                        with patch.object(sys,'argv',['alfa_runtime.py','--atlas-native','--atlas-two-phase-off','--state-dir',str(root)]),patch('os.umask'):
                            self.assertEqual(rt.main(),0)
                    else:
                        rt.run_one(root,**rt._ordinary_atlas_cli(root,False),jit_deals_refresh=True)
                    self.assertFalse(requested())
                state=json.loads((root/'current'/rt.STATE).read_text())
                summary=state['main_summary']
                native=summary['decision_audit']['alt_origin_audit']
                report=native.pop('first_passage_diagnostics',None)
                if i:
                    self.assertIsNotNone(report)
                    self.assertEqual(report['version'],'ATLAS_ALT_FIRST_PASSAGE_DIAG_V1')
                    self.assertEqual(report['status'],'OBSERVED')
                else:self.assertIsNone(report)
                summaries.append(summary)
                rosters.append(sorted(calls))
                memories.append(json.loads((root/'current'/rt.MEMORY).read_text()))
            self.assertEqual(rosters[0],rosters[1])
            self.assertEqual(summaries[0],summaries[1])
            def strip_observer(obj):
                if type(obj) is dict:return {k:strip_observer(v) for k,v in obj.items() if k!='first_passage_diagnostics'}
                if type(obj) is list:return [strip_observer(v) for v in obj]
                return obj
            self.assertEqual(strip_observer(memories[0]),strip_observer(memories[1]))


if __name__=='__main__':unittest.main()
