"""Frozen offline fixtures; never create a private record or launch a live scanner."""
from copy import deepcopy
import os, unittest
from unittest.mock import patch
import alfa_target10_d_offline as d
import alfa_target10_adaptive as a
import alfa_target10_shadow as s
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import test_alfa_runtime as runtime_fixture
from test_alfa_target10_adaptive import closed, NOW, bars

def cand(sym='LINK_USDT',side=1,order='MARKET'):
    fx=runtime_fixture.TwoRiskSlotsTests();fx.p=p
    c=fx.candidate(sym,side,order)
    c.update(tp=100+side*8.,rr=4.,alpha_exit_policy='V168_STRUCTURAL',alpha_limit_strict=True,
        model_schema=p.SCHEMAS[0],regime='TREND',signal_event_key='event:'+sym,signal_known_ts=NOW-1000,
        funding_rate=0.,entry_fee_rate=.0005,exit_fee_rate=.0005,entry_slip_rate=.0002,exit_slip_rate=.0002,
        spread_cost_rate=.0001,quote_ts=NOW-500,quote_valid=True,analysis_fresh=True)
    return d.bind_market_evidence([c],{sym:{'symbol':sym,'_v164_funding':0.,'quote_valid':True,'quote_ts':c['quote_ts'],'_v164_d_wire_funding':d.wire_funding({'symbol':sym,'timestamp':c['quote_ts'],'fundingRate':0.})}},NOW)[0]
def b0():return {**d.new()['book'],'_v168_asof':NOW,'_v167_slots':[p.slot(k) for k in p.universe.ACTIVE_SYMBOLS]}
def hist(c):
    rows=[closed(c,i) for i in range(32)]
    for row in rows:row[a.COHORT]['source']='SHADOW_BASELINE_ADMISSION'
    return rows
def nom(pool,b=None,history=None):
    b=b if b is not None else b0()
    if history is None:history=[row for c in pool for row in hist(c)]
    t=d._SOURCE.set(('a'*40,'cycle1','b'*64))
    try:
        with s.policy('D'): result=d.nominate(sc,b,pool,NOW,{c['symbol']:{'entry_routes':{}} for c in pool},{},{c['symbol']:bars(c['side']) for c in pool},history)
        return b,result
    finally:d._SOURCE.reset(t)
def feed(t):return [(sc,{'updated_ts':t,'instruments':[]},{},{})]
def adv(x,t,src='1',rid='r1',previous=None,baseline=None):
    base=s.new_ledger() if baseline is None else baseline
    return d.advance(x,feed(t),base,source_commit=src*40,cycle_id=rid,previous_commit=previous,expected_feed_sha256=d.feed_digest(feed(t)),expected_a_sha256=d.digest(base),expected_prior_d_sha256=d.digest(x),offline=True)
class DTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false','ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE':'true',
            'BZU_QUIET_HOURS_ENABLED':'false','BZU_SIDE_HEAT':'true','BZU_SIDE_HEAT_STEPS':'1,0.5'})
        env.start();self.addCleanup(env.stop)
    def test_only_offline_separate_empty_book(self):
        x=d.new();base=s.new_ledger();before=deepcopy(base)
        with self.assertRaisesRegex(ValueError,'offline only'):d.advance(x,feed(NOW),base,source_commit='1'*40,cycle_id='r1',previous_commit=None)
        out=adv(x,NOW,baseline=base);self.assertEqual(x,d.new());self.assertEqual(base,before)
        self.assertEqual(out['receipts'][0]['planner']['mode'],d.SCOPE)
        self.assertEqual(p.account_equity(out['book']),(100.,100.))
        self.assertEqual(p.risk_slots(out['book'],NOW)['free_slots'],2)
        self.assertIsNone(out['receipts'][0]['metrics']['net_usdt_all'])
        self.assertEqual(set(base['books']),{'A','B','C'});self.assertIsNone(s.current_policy())
    def test_checkpoint_requires_monotonic_source_and_unique_cycle(self):
        x=adv(d.new(),NOW);before=deepcopy(x)
        cases=[(NOW,'2','r2','1'*40),(NOW+1,'1','r2','1'*40),(NOW+1,'2','r1','1'*40),(NOW+1,'2','r2','f'*40)]
        for t,src,cycle,prev in cases:
            with self.subTest(src=src,cycle=cycle,t=t),self.assertRaises(ValueError):adv(x,t,src,cycle,prev)
        self.assertEqual(x,before);y=adv(x,NOW+120000,'2','r2','1'*40)
        self.assertEqual(len(y['receipts']),2)
    def test_mutated_prior_book_or_wrong_a_manifest_rejected(self):
        x=adv(d.new(),NOW)
        x['book']['mdd']=900;self.assertEqual(x['book']['cycles'],1)
        with self.assertRaisesRegex(ValueError,'chronology'):adv(x,NOW+120000,'2','r2','1'*40)
        zero=d.new();base=s.new_ledger()
        with self.assertRaisesRegex(ValueError,'not bound'):
            d.advance(zero,feed(NOW),base,source_commit='a'*40,cycle_id='r1',previous_commit=None,
                      expected_feed_sha256=d.feed_digest(feed(NOW)),expected_a_sha256='f'*64,
                      expected_prior_d_sha256=d.digest(zero),offline=True)

    def test_foreign_or_damaged_book_not_bootstrapped(self):
        with self.assertRaises(ValueError):adv(s.new_ledger(),NOW)
        x=d.new();x['book']['unexpected']=1
        with self.assertRaises(ValueError):adv(x,NOW)
        full=adv(d.new(),NOW);full['book']['cycles']=0
        with self.assertRaises(ValueError):adv(full,NOW+120000,'2','r2','1'*40)
        with self.assertRaises(ValueError):adv(d.new(),NOW,baseline={'books':{'A':{}}})
    def test_predecision_input_unknown_no_fake_no_trade_returns(self):
        for k in ('signal_event_key','quote_ts','analysis_fresh','funding_rate','entry_fee_rate','spread_cost_rate'):
            c=cand();del c[k];b,(_,r)=nom([c],history=[])
            self.assertEqual(r['final_pool'][0]['decision'],'INPUT_UNKNOWN')
            self.assertEqual(p.positions(b),[]);self.assertIsNone(d.performance(b)['net_usdt_all'])
        c=cand();c['quote_ts']=NOW+1;self.assertFalse(d.inputs_ok(c,NOW))
        c=cand();c['quote_ts']=NOW-60001;self.assertFalse(d.inputs_ok(c,NOW))
        c=cand();c['tp1_enabled']=True;self.assertFalse(d.inputs_ok(c,NOW))
    def test_limit_abstains_no_zeros(self):
        c=cand(order='LIMIT');b,(selected,r)=nom([c])
        self.assertEqual(selected,[]);self.assertEqual(r['final_pool'][0]['evidence'],'LIMIT_FILL_NOT_IDENTIFIED')
        self.assertFalse(p.positions(b));self.assertIsNone(r['final_pool'][0]['attempt_id'])
    def test_future_labels_not_used(self):
        c=cand();history=hist(c);history=[{**h,a.TERMINAL:{**h[a.TERMINAL],'label_known_ts':NOW}} for h in history]
        b,(selected,r)=nom([c],history=history);self.assertFalse(selected)
        self.assertEqual(r['final_pool'][0]['evidence'],'INSUFFICIENT_LABELS')
    def test_native_open_native_close_historical_model_attribution_and_unknown(self):
        c=cand();initial=deepcopy(c);b,(selected,r)=nom([c])
        self.assertEqual(len(selected),1,r)
        active=p.positions(b)[0];ids=deepcopy(active[d.MARK])
        for f in ('entry','stop','tp'):self.assertEqual(active[f],initial[f])
        self.assertEqual(active[d.MARK]['attempt_id'],r['final_pool'][0]['attempt_id'])
        self.assertEqual(active['sizing']['alfa_target10_policy'],d.VERSION)
        self.assertGreaterEqual(active['sizing']['v168_net_tp_usd'],10)
        self.assertLessEqual(p.reservations(b,NOW)[2],33.33);self.assertLessEqual(p.reservations(b,NOW)[0],7.5)
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],1)
        # Only the native engine's on-bar result and funding observation are fixtures.
        close={'reason':'STOP_LOSS','quality':'OBSERVED_M1','closed_ts':NOW+60000,'exit':initial['stop']}
        self.assertEqual(active['model_schema'],initial['model_schema'])
        with s.policy('D'),patch.object(sc,'advance',return_value=close),patch.object(sc,'funding_accrual',return_value=(0.,p.GOOD_FUND)):
            sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[{'symbol':c['symbol']}]},b,now_ms=NOW+60000,advance_only=True)
        h=p.rows(b,'_history')[0];self.assertEqual(h[d.MARK],ids)
        self.assertEqual(h['alfa_target10_policy'],d.VERSION)
        self.assertTrue(d.performance(b)['net_usdt_all']<0);self.assertFalse(p.positions(b))
        self.assertEqual(p.risk_slots(b,NOW+60000)['free_slots'],2)
        h['cost_status']='UNAVAILABLE';self.assertEqual(d.performance(b)['unknown'],1)
        self.assertIsNone(d.performance(b)['net_usdt_all'])
        h[d.MARK]['native_signal_id']='wrong'
        with self.assertRaisesRegex(ValueError,'identity'):d.performance(b)
    def test_unmocked_native_tp_stop_and_gap_do_not_become_zero(self):
        for scenario,reason,quality in (('tp','TAKE_PROFIT','OBSERVED_M1'),('stop','STOP','OBSERVED_M1'),('gap','STOP','DATA_GAP')):
            c=cand();b,(_,rec)=nom([c]);ident=rec['final_pool'][0]['attempt_id'];now=NOW+120000
            tickup=scenario=='tp';end=108.2 if tickup else 97.
            bars1=[{'t':NOW//1000,'o':100.,'h':100.1,'l':99.9,'c':100.,'v':5.},
                {'t':(NOW+60000)//1000,'o':100.,'h':108.5 if tickup else 100.1,
                 'l':99.9 if tickup else 96.,'c':end,'v':9.}]
            row={'symbol':c['symbol'],'cluster':'CRYPTO','quote_valid':True,'quote_ts':now,'trend_tick_valid':True,
                 'tick':.01,'bid':end,'ask':end+.01,'price':end,'funding_data_status':'OK','funding_events':[],
                 'candles_1m':bars1[1:] if scenario=='gap' else bars1}
            with s.policy('D'):
                sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[row]},b,now_ms=now,advance_only=True)
            h=p.rows(b,'_history')[0]
            self.assertEqual(h[d.MARK]['attempt_id'],ident)
            self.assertEqual((h['reason'],h['quality']),(reason,quality))
            self.assertEqual(h['exit'],108. if tickup else 98.)
            self.assertEqual(d.performance(b)['net_usdt_all'],None if scenario=='gap' else h['net_usd'])
            self.assertEqual(d.performance(b)['unknown'],int(scenario=='gap'))

    def test_stressed_margin_and_net_rr_gate(self):
        c=cand();b=b0()
        with s.policy('D'):z=p.size(c,b,p.budget(b),target10_override=True)
        self.assertTrue(d.size_ok(c,z,b,p,NOW))
        for z2 in ({**z,'portfolio_reserved_risk_usd':7.51},
                    {**z,'portfolio_reserved_risk_usd':7.,'v168_net_tp_usd':12.},
                    {**z,'v168_net_tp_usd':9.99},
                    {**z,'position_usdt':166.65},
                    {**z,'v168_net_tp_usd':float('nan')}):
            self.assertFalse(d.size_ok(c,z2,b,p,NOW))
        # No upper bound imposed on forecast profit by D guard.
        self.assertTrue(d.size_ok(c,{**z,'v168_net_tp_usd':100.},b,p,NOW))
    def test_paper_b_and_d_margin_isolation(self):
        c=cand()
        z_a=p.size(deepcopy(c),b0())
        with s.policy('B'):z_b=p.size(deepcopy(c),b0())
        with s.policy('D'):
            z_d=p.size(deepcopy(c),b0(),target10_override=True)
            self.assertIsNone(p.size(deepcopy(c),{},target10_override=True))
        self.assertGreater(z_b['contracts'],z_d['contracts'])
        self.assertGreaterEqual(z_d['contracts'],z_a['contracts'])
        self.assertEqual(z_a,p.size(deepcopy(c),b0()))
    def test_two_slots_same_asset_and_side_heat(self):
        x,y,z=cand(),cand('SOL_USDT',-1),cand('NEAR_USDT')
        b,(sel,r)=nom([x,y,z])
        self.assertEqual(len(sel),2,r)
        self.assertEqual(len({a['symbol'] for a in p.positions(b)}),2)
        self.assertLessEqual(p.reservations(b,NOW)[0],15.)
        self.assertEqual(p.risk_slots(b,NOW)['free_slots'],0)
        before=deepcopy(b);_,(sel,_) = nom([deepcopy(z)],b=b)
        self.assertFalse(sel);self.assertEqual(before,b)
    def test_empty_or_disabled_planner_does_not_fallback(self):
        c=cand()
        for flag in ('true','false'):
            with patch.dict(os.environ,{'ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE':flag}):
                b,(sel,r)=nom([c],history=[])
                self.assertEqual(len(sel),0);self.assertFalse(p.positions(b))
    def test_observed_zero_and_unobserved_upstream_default_are_different(self):
        c=cand();sym=c['symbol'];qt=c['quote_ts']
        raw={'symbol':sym,'quote_valid':True,'quote_ts':qt,'_v164_funding':0.,'_v164_d_wire_funding':d.wire_funding({'symbol':sym,'timestamp':qt,'fundingRate':0.})}
        before=deepcopy(c);good=d.bind_market_evidence([c],{sym:raw},NOW)[0]
        self.assertTrue(d.inputs_ok(good,NOW));self.assertEqual(c,before)
        for patch0 in ({'_v164_funding':None},{'_v164_funding':float('nan')},{'_v164_funding':.001},
                       {'quote_ts':qt-1},{'quote_valid':False},{'symbol':'SOL_USDT'}):
            tagged=d.bind_market_evidence([c],{sym:{**raw,**patch0}},NOW)[0]
            self.assertFalse(d.inputs_ok(tagged,NOW))
            b,(sel,r)=nom([tagged]);self.assertFalse(sel);self.assertFalse(p.positions(b))
            self.assertEqual(r['final_pool'][0]['decision'],'INPUT_UNKNOWN')
        for src in ({},{sym:{k:v for k,v in raw.items() if k!='_v164_funding'}}):
            self.assertFalse(d.inputs_ok(d.bind_market_evidence([c],src,NOW)[0],NOW))
        nonzero=d.bind_market_evidence([{**c,'funding_rate':.001}],{sym:{**raw,'_v164_funding':.001,'_v164_d_wire_funding':d.wire_funding({'symbol':sym,'timestamp':qt,'fundingRate':.001})}},NOW)[0]
        self.assertTrue(d.inputs_ok(nonzero,NOW))

    def test_typed_witness_and_single_unchanged_http_response(self):
        c=cand();sym=c['symbol'];qt=c['quote_ts'];raw={sym:{'symbol':sym,'_v164_funding':0.,'quote_valid':True,'quote_ts':qt}}
        for value,status in ((False,'INPUT_UNKNOWN'),(True,'INPUT_UNKNOWN'),(None,'INPUT_UNKNOWN'),('', 'INPUT_UNKNOWN'),
                             (0,'NATIVE_SHADOW_OPEN'),('0','NATIVE_SHADOW_OPEN')):
            pack={'success':True,'code':0,'data':[{'symbol':sym,'fundingRate':value,'timestamp':qt}]};from unittest.mock import Mock
            spy=Mock(return_value=pack);tap=d.TickerWitness(spy);self.assertIs(tap(d.PUBLIC_TICKER),pack);spy.assert_called_once()
            candidate=deepcopy(c);src=tap.seal([(sc,{'updated_ts':NOW},raw,{})])[0][2]
            self.assertNotIn('_v164_d_wire_funding',raw[sym])
            known=d.bind_market_evidence([candidate],src,NOW)
            _,(_,r)=nom(known);self.assertEqual(r['final_pool'][0]['decision'],status)
            with self.assertRaisesRegex(ValueError,'consumed'):tap.seal([(sc,{},raw,{})])
        for rows in ([{'symbol':sym,'fundingRate':0,'timestamp':qt}]*2,
                     [{'symbol':sym,'fundingRate':0}], [{'symbol':sym,'fundingRate':0,'timestamp':True}]):
            tap=d.TickerWitness(lambda url:{'success':True,'code':0,'data':rows});tap(d.PUBLIC_TICKER)
            self.assertFalse(d.inputs_ok(d.bind_market_evidence([c],tap.seal([(sc,{},raw,{})])[0][2],NOW)[0],NOW))

    def test_exact_mexc_envelope_and_repeated_response_never_authorize(self):
        c=cand();sym=c['symbol'];qt=c['quote_ts'];raw={sym:{'symbol':sym,'_v164_funding':0.,'quote_valid':True,'quote_ts':qt}}
        data=[{'symbol':sym,'fundingRate':0,'timestamp':qt}];valid={'success':True,'code':0,'data':data}
        for envelope in ({'success':True,'code':403,'data':data},{'success':0,'code':0,'data':data},
                         {'data':data},{'success':True,'data':data},{'code':0,'data':data},
                         {'success':True,'code':False,'data':data},{'success':True,'code':'0','data':data},
                         {'success':True,'code':0.,'data':data},{'success':False,'code':0,'data':data}):
            for sequence in ((envelope,), (valid,envelope), (envelope,valid), (valid,valid)):
                it=iter(sequence);tap=d.TickerWitness(lambda url:next(it))
                for want in sequence:self.assertIs(tap(d.PUBLIC_TICKER),want)
                bound=d.bind_market_evidence([c],tap.seal([(sc,{},raw,{})])[0][2],NOW)
                self.assertFalse(d.inputs_ok(bound[0],NOW))
                _,(sel,report)=nom(bound);self.assertFalse(sel)
                self.assertEqual(report['final_pool'][0]['decision'],'INPUT_UNKNOWN')
    def test_one_native_seven_asset_fixture_feed_sealed_to_d(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import alfa_runtime as rt
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state'
            def provider_fixture(url):
                obj=runtime_fixture.fixture(url)
                return {**obj,'code':0} if url==d.PUBLIC_TICKER else obj
            w=d.TickerWitness(provider_fixture)
            with s.capture_feed() as captured: committed=rt.run_one(root,bootstrap=True,fetcher=w)
            self.assertEqual(len(captured),1)
            before=(root/'current'/rt.MEMORY).read_bytes();clean=d.new();A=s.new_ledger()
            frozen=w.seal(captured);self.assertEqual(frozen[0][1]['updated_ts'],committed['updated_ts'])
            self.assertEqual(len(frozen[0][2]),7)
            self.assertTrue(all(row['_v164_d_wire_funding']['wire_type']=='int' for row in frozen[0][2].values()))
            self.assertTrue(all('_v164_d_wire_funding' not in row for row in captured[0][2].values()))
            out=d.advance(clean,frozen,A,source_commit='a'*40,cycle_id='fixture7',previous_commit=None,
                          expected_feed_sha256=d.feed_digest(frozen),expected_a_sha256=d.digest(A),expected_prior_d_sha256=d.digest(clean),offline=True)
            self.assertEqual(before,(root/'current'/rt.MEMORY).read_bytes())
            self.assertEqual(A,s.new_ledger());self.assertEqual(clean,d.new())
            self.assertEqual(out['book']['cycles'],1);self.assertIsNone(out['receipts'][0]['metrics']['net_usdt_all'])

    def test_unknown_terminal_blocks_new_admissions_without_resetting_book(self):
        c=cand();b,(_,r)=nom([c]);rec=r['final_pool'][0];ident=deepcopy(p.positions(b)[0][d.MARK])
        b[p.slot(c['symbol'])+'_active']=None
        b[p.slot(c['symbol'])+'_history']=[{d.MARK:ident,'trade_id':c['signal_id'],'signal_event_key':c['signal_event_key'],
                'quality':'DATA_GAP','net_usd':50.,'closed_ts':NOW-1}]
        before=deepcopy(b);_,(sel,r)=nom([cand('SOL_USDT')],b=b)
        self.assertEqual(sel,[]);self.assertEqual(r['status'],'ACCOUNT_ECONOMICS_UNRESOLVED');self.assertEqual(b,before)
        self.assertIsNone(d.performance(b)['net_usdt_all'])

    def test_source_digest_rejects_modified_data_under_same_identity(self):
        original=feed(NOW);mark=d.feed_digest(original);original[0][1]['instruments'].append({'symbol':'FAULT'})
        before=deepcopy(d.new())
        with self.assertRaisesRegex(ValueError,'not bound'):
            d.advance(before,original,s.new_ledger(),source_commit='a'*40,cycle_id='r1',previous_commit=None,expected_feed_sha256=mark,expected_a_sha256=d.digest(s.new_ledger()),expected_prior_d_sha256=d.digest(before),offline=True)
        self.assertEqual(before,d.new())

    def test_cost_free_day_not_assumed_and_public_size_unmodified(self):
        c=cand();b=b0();native=p.size(deepcopy(c),b)
        c['funding_rate']=float('nan');self.assertFalse(d.inputs_ok(c,NOW))
        self.assertIsNone(s.current_policy());self.assertEqual(native,p.size(cand(),b))
    def test_no_lookahead_or_accidental_private_book_reference(self):
        b=b0();c=cand()
        with self.assertRaisesRegex(ValueError,'isolated D only'):d.nominate(sc,b,[c],NOW,{},{},{},[])
        with s.policy('D'), self.assertRaisesRegex(ValueError,'isolated D only'):d.nominate(sc,b,[c],NOW,{},{},{},[])
        with self.assertRaises(ValueError):d.advance(d.new(),feed(NOW),s.new_ledger(),source_commit='main',cycle_id='cycle',previous_commit=None,offline=True)
if __name__=='__main__':unittest.main()
