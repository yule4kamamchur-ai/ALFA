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

if __name__=='__main__':unittest.main()
