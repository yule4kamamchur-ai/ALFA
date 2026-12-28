"""Generated mechanical fixtures only. No profitability evidence."""
from copy import deepcopy
import unittest
from research.trade_quality_engine import (FEATURES, GROUPS, score, evaluate, DAY_MS, evidence_digest)

T = 1767225600000
CONTEXT = dict(event_namespace='SCOPE_VENUE_SESSION_NATIVE_EVENT_KEY',
               variant_namespace='CANDIDATE_V2_DEPTH_VARIANT_ID', venue='MEXC_FUTURES',
               account='V168_PROFIT_5_7', session_id='ALFA_PAPER_CLEAN_START_20261223_V2',
               policy_sha256='3'*64, entry_build_sha='4'*40)
VALS = dict(structure_confirmed=True, htf_alignment='ALIGNED', false_breakout_confirmed=False,
            entry_distance_atr=0., liquidity_coverage=1., execution_cost_bps=0.,
            tp_first_p=1., headroom_r=4., regime_match=True, directional_relative_atr=1.,
            impulse_atr=0., net_tp_usdt=20., analog_expectancy_lower_r=1.)


def witness(c, index, value=None):
    locator=f"event/{c['event_key']}/receipt[{index}]"
    return dict(event_key=c['event_key'],variant_sha256=c['variant_sha256'],symbol=c['symbol'],
                side=c['side'],order_type=c['order_type'],source_mode='MEXC_PAPER_NATIVE',
                source_ref='1'*40,source_blob='2'*40,effective_ms=c['decision_ms']-2,
                known_ms=c['decision_ms']-1,source_locator=locator,
                evidence_id=evidence_digest('1'*40,'2'*40,locator),
                status='VERIFIED_PREDECISION',value=value,source_build_sha=c['entry_build_sha'],
                **{k:c[k] for k in CONTEXT})


def fixture(i=1):
    c=dict(event_key=f'{i+100000:064x}',variant_sha256=f'{i:064x}',symbol='LINK_USDT',
           side=1,order_type='LIMIT',decision_ms=T+i*DAY_MS,**CONTEXT)
    c['features']={}
    for j,(name,value) in enumerate(VALS.items(),1):
        w=witness(c,j,value)
        if name in ('tp_first_p','analog_expectancy_lower_r'):
            w.update(forecast_status='PRIOR_OOS_CALIBRATED', independent_n=100,
                     costs_complete=True, trained_until_ms=c['decision_ms']-DAY_MS*2,
                     label_cutoff_ms=c['decision_ms']-DAY_MS)
        c['features'][name]=w
    c['final_native_gate']=dict(witness(c,40),status='FINAL_NATIVE_PASS',
                                effective_ms=c['decision_ms'],known_ms=c['decision_ms'])
    c['baseline_rank']=dict(witness(c,41,float(i%7)),status='VERIFIED_NATIVE_RANK',kind='HIGHER_IS_BETTER_NATIVE_RANK_SCORE')
    return c


def pair(i=1):
    c=fixture(i)
    row=witness(c,42)
    row.update(status='NATIVE_PAPER_CLOSED_NET', fill_status='NATIVE_PAPER_FILL',
               costs_complete=True, opened_ms=c['decision_ms']+60_000,
               effective_ms=c['decision_ms']+1_800_000, closed_ms=c['decision_ms']+1_800_000,
               known_ms=c['decision_ms']+3_600_000, net_usdt=2. if i%3 else -1.,
               roundtrip_cost_usdt=.1, closure_policy_sha256=c['policy_sha256'],
               source_build_sha='5'*40)
    return dict(candidate=c,outcome=row)


class TradeQualityEngineTests(unittest.TestCase):
    def test_exact_native_scope_and_entry_build(self):
        for key,value in [('event_namespace','NATIVE_AB'),('variant_namespace','MODEL'),
                          ('variant_namespace','V2_DEPTH'),
                          ('venue','BINANCE_FUTURES'),('account','OTHER'),
                          ('session_id',''),('entry_build_sha','0'*40),('policy_sha256','bad')]:
            with self.subTest(key=key):
                c=fixture()
                c[key]=value
                self.assertEqual(score(c,enabled=True)['status'],'UNKNOWN_INPUT')
        c=fixture()
        c['features']['net_tp_usdt']['session_id']='OTHER_SESSION'
        self.assertIsNone(score(c,enabled=True)['score'])
        c=fixture()
        c['final_native_gate']['source_build_sha']='5'*40
        self.assertEqual(score(c,enabled=True)['status'],'UNKNOWN_NATIVE_GATE')

    def test_mixed_cohort_scope_hold(self):
        for key,value in [('policy_sha256','6'*64),('entry_build_sha','6'*40),
                          ('session_id','OTHER_SESSION')]:
            with self.subTest(key=key):
                a,b=pair(1),pair(2)
                c=b['candidate']; c[key]=value
                for w in list(c['features'].values())+[c['final_native_gate'],c['baseline_rank'],b['outcome']]:
                    w[key]=value
                c['final_native_gate']['source_build_sha']=c['entry_build_sha']
                b['outcome']['closure_policy_sha256']=c['policy_sha256']
                out=evaluate([a,b],asof_ms=T+4*DAY_MS,enabled=True)
                self.assertEqual(out['status'],'MIXED_COHORT')
                self.assertEqual(out['cohort_n'],2)
                self.assertNotIn('holdout_actual_closed_metrics',out)

    def test_closure_source_build_can_differ_but_policy_must_match(self):
        a=pair()
        self.assertNotEqual(a['outcome']['source_build_sha'],a['candidate']['entry_build_sha'])
        args=dict(asof_ms=T+4*DAY_MS,enabled=True)
        self.assertEqual(evaluate([a],**args)['evaluated_closed_n'],1)
        for key,value in [('closure_policy_sha256','6'*64),('session_id','OTHER_SESSION'),
                          ('entry_build_sha','6'*40),('source_build_sha','bad')]:
            b=deepcopy(a)
            b['outcome'][key]=value
            self.assertEqual(evaluate([b],**args)['evaluated_closed_n'],0)

    def test_default_off_reads_no_input(self):
        self.assertEqual(score(None)['status'],'OFF')
        self.assertEqual(score(None,enabled=1)['status'],'OFF')
        self.assertEqual(evaluate(None,asof_ms=T)['status'],'OFF')

    def test_declared_weights_grade_and_group_cap(self):
        self.assertEqual(len(FEATURES),13)
        self.assertEqual(sum(weight for weight,_ in GROUPS.values()),100)
        c=fixture()
        before=deepcopy(c)
        out=score(c,enabled=True)
        self.assertEqual((out['status'],out['score'],out['grade']),('HYPOTHESIS_SCORE',100.,'A+'))
        self.assertEqual(c,before)
        c['features']['structure_confirmed']['value']=False
        self.assertEqual((score(c,enabled=True)['score'],score(c,enabled=True)['grade']),(80.,'A'))
        c['features']['htf_alignment']['value']='OPPOSED'
        # Same structure family cannot add a second penalty/reward.
        self.assertEqual(score(c,enabled=True)['score'],80.)

    def test_future_wrong_namespace_and_bool_numeric_fail_closed(self):
        for name,changes in [('entry_distance_atr',{'value':False}),
                             ('net_tp_usdt',{'value':9.99}),
                             ('liquidity_coverage',{'source_mode':'BINANCE_FUTURES_CHART'}),
                             ('headroom_r',{'known_ms':T+DAY_MS+1}),
                             ('htf_alignment',{'event_key':'wrong'}),
                             ('regime_match',{'variant_sha256':'a'*64}),
                             ('directional_relative_atr',{'source_ref':'0'*40}),
                             ('impulse_atr',{'effective_ms':T+DAY_MS})]:
            with self.subTest(name=name,changes=changes):
                c=fixture()
                c['features'][name].update(changes)
                out=score(c,enabled=True)
                self.assertEqual(out['status'],'MISSING_EVIDENCE')
                self.assertIsNone(out['score'])
                self.assertIn(name,out['unknown_features'])

    def test_unknown_forecast_no_probability_grade(self):
        for name,changes in [('tp_first_p',{'independent_n':49}),
                             ('tp_first_p',{'forecast_status':'TRAIN_ONLY'}),
                             ('tp_first_p',{'costs_complete':False}),
                             ('analog_expectancy_lower_r',{'label_cutoff_ms':T+DAY_MS}),
                             ('analog_expectancy_lower_r',{'value':float('nan')})]:
            c=fixture()
            c['features'][name].update(changes)
            out=score(c,enabled=True)
            self.assertIn(name,out['unknown_features'])
            self.assertIsNone(out['grade'])

    def test_blocked_or_unverified_native_gate_no_score(self):
        c=fixture()
        c['final_native_gate']['status']='FINAL_NATIVE_BLOCK'
        self.assertEqual(score(c,enabled=True)['status'],'BLOCKED_NATIVE_GATE')
        c['final_native_gate']['status']='FINAL_NATIVE_PASS'
        c['final_native_gate']['known_ms']+=1
        self.assertEqual(score(c,enabled=True)['status'],'UNKNOWN_NATIVE_GATE')
        c['final_native_gate']['known_ms']-=1
        c['final_native_gate']['effective_ms']-=1
        self.assertEqual(score(c,enabled=True)['status'],'UNKNOWN_NATIVE_GATE')

    def test_same_evidence_cross_groups_holds_within_group_does_not_inflate(self):
        c=fixture()
        for key in ('evidence_id','source_locator'):
            c['features']['htf_alignment'][key]=c['features']['structure_confirmed'][key]
        self.assertEqual(score(c,enabled=True)['score'],100.)
        for key in ('evidence_id','source_locator'):
            c['features']['headroom_r'][key]=c['features']['structure_confirmed'][key]
        out=score(c,enabled=True)
        self.assertEqual(out['status'],'DEPENDENT_EVIDENCE')
        self.assertIsNone(out['score'])

    def test_forged_evidence_identity_and_unverified_event_digest(self):
        c=fixture()
        c['features']['headroom_r']['source_locator']=c['features']['structure_confirmed']['source_locator']
        out=score(c,enabled=True)
        self.assertEqual(out['status'],'MISSING_EVIDENCE')
        self.assertIn('headroom_r',out['unknown_features'])
        c['event_key']='plaintext_event'
        self.assertEqual(score(c,enabled=True)['status'],'UNKNOWN_INPUT')

    def test_missing_evidence_not_neutral_future_extra_not_used(self):
        c=fixture()
        s=score(c,enabled=True)
        c['future_profit']={'known_ms':c['decision_ms']+900000,'net':100}
        c['features']['future_outcome']={'value':100.,'known_ms':c['decision_ms']+900000}
        self.assertEqual(score(c,enabled=True),s)
        del c['features']['tp_first_p']
        out=score(c,enabled=True)
        self.assertEqual(out['unknown_features'],['tp_first_p'])
        self.assertIsNone(out['score'])

    def test_native_cohort_missing_and_conflicting_event_not_counted(self):
        a=pair()
        b=deepcopy(a)
        b['candidate']['variant_sha256']='f'*64
        missing=pair(2)
        missing['candidate']['features'].pop('tp_first_p')
        chart=pair(3)
        chart['outcome']['status']='CHART_PROXY'
        later=pair(4)
        later['outcome']['known_ms']=T+10*DAY_MS
        result=evaluate([a,deepcopy(a),b,missing,chart,later,pair(5)],
                        asof_ms=T+6*DAY_MS,enabled=True)
        self.assertEqual(result['status'],'INSUFFICIENT_NATIVE_CLOSED_COHORT')
        self.assertEqual(result['duplicate_n'],2)
        self.assertEqual(result['conflict_n'],1)
        self.assertEqual(result['evaluated_closed_n'],1)
        self.assertEqual(result['reason_counts'],{'MISSING_EVIDENCE':1,'UNKNOWN_NATIVE_CLOSED_NET':2})
        self.assertNotIn('holdout_actual_closed_metrics',result)
        self.assertEqual(result['p_fill'],'UNKNOWN')

    def test_purged_train_and_block_bootstrap_mechanics(self):
        rows=[pair(i) for i in range(1,301)]
        # Fixed synthetic variation; no claims from generated P&L.
        for i,item in enumerate(rows,1):
            c=item['candidate']
            c['features']['net_tp_usdt']['value']=10.+float(i%11)
            c['features']['headroom_r']['value']=float(i%5)
        # Labels for two earlier trades become known only across next split,
        # therefore they are purged; no training leakage.
        rows[175]['outcome']['known_ms']=T+182*DAY_MS
        rows[235]['outcome']['known_ms']=T+242*DAY_MS
        before=deepcopy(rows)
        a=evaluate(rows,asof_ms=T+302*DAY_MS,enabled=True)
        self.assertEqual(a['status'],'CONDITIONAL_NATIVE_ASSOCIATION')
        self.assertEqual(a['split_counts'],[179,59,60])
        self.assertEqual(a['purged_n'],2)
        self.assertEqual(a['test_day_blocks'],60)
        self.assertEqual(a['holdout_actual_closed_metrics']['trades'],60)
        self.assertEqual(a['holdout_baseline_rank_n'],60)
        self.assertFalse(a['promotion_evidence'])
        self.assertEqual(a['net_effect'],'UNKNOWN')
        self.assertEqual(a['p_fill'],'UNKNOWN')
        self.assertEqual(len(a['train_group_correlations']),15)
        self.assertEqual(len(a['train_group_ablation_rho']),6)
        self.assertEqual(a['holdout_expectancy_block_bootstrap_95'],
                         evaluate(rows,asof_ms=T+302*DAY_MS,enabled=True)['holdout_expectancy_block_bootstrap_95'])
        self.assertEqual(rows,before)
        self.assertLess(a['cost_stress_scenarios']['1.0']['net_usdt'],a['holdout_actual_closed_metrics']['net_usdt'])

    def test_realized_drawdown_known_closure_batches_not_decision_order(self):
        from research.trade_quality_engine import _closed_metrics
        rows=[dict(event='a',closed=T+1000,net=-10.,costs=0.),
              dict(event='b',closed=T+1000,net=10.,costs=0.)]
        self.assertEqual(_closed_metrics(rows)['realized_max_drawdown_usdt'],0.)
        self.assertEqual(_closed_metrics(rows)['trades'],2)
        rows[1]['closed']=T
        self.assertEqual(_closed_metrics(rows)['realized_max_drawdown_usdt'],10.)

    def test_short_independent_time_blocks_no_metrics(self):
        rows=[pair(i) for i in range(1,301)]
        # Pack 300 events in a single UTC day; even labels known, no independent
        # holdout time blocks. Preserve each event's exact witness clocks.
        for i,item in enumerate(rows,1):
            c=item['candidate']; shift=c['decision_ms']-(T+i*120_000)
            c['decision_ms']-=shift
            for w in list(c['features'].values())+[c['final_native_gate'],c['baseline_rank'],item['outcome']]:
                for key in ('known_ms','effective_ms','trained_until_ms','label_cutoff_ms','opened_ms','closed_ms'):
                    if key in w:w[key]-=shift
        out=evaluate(rows,asof_ms=T+DAY_MS,enabled=True)
        self.assertEqual(out['status'],'INSUFFICIENT_PURGED_TIME_BLOCKS')
        self.assertNotIn('holdout_actual_closed_metrics',out)


    def test_cross_event_exact_native_receipt_collision_rejected(self):
        a,b=pair(1),pair(2)
        for role in ('outcome','gate'):
            with self.subTest(role=role):
                aa,bb=deepcopy(a),deepcopy(b)
                witness_a=aa['outcome'] if role=='outcome' else aa['candidate']['final_native_gate']
                witness_b=bb['outcome'] if role=='outcome' else bb['candidate']['final_native_gate']
                for k in ('source_ref','source_blob','source_locator','evidence_id'):
                    witness_b[k]=witness_a[k]
                result=evaluate([aa,bb],asof_ms=T+4*DAY_MS,enabled=True)
                self.assertEqual(result['evaluated_closed_n'],0)
                self.assertEqual(result['receipt_collision_event_n'],2)

    def test_split_boundaries_frozen_before_outcome_or_feature_completeness(self):
        rows=[pair(i) for i in range(1,301)]
        complete=evaluate(rows,asof_ms=T+302*DAY_MS,enabled=True)
        masked=deepcopy(rows)
        for row in masked[:40]:
            row['outcome']['status']='UNAVAILABLE'
        result=evaluate(masked,asof_ms=T+302*DAY_MS,enabled=True)
        self.assertEqual(result['validation_start_ms'],complete['validation_start_ms'])
        self.assertEqual(result['holdout_start_ms'],complete['holdout_start_ms'])
        self.assertEqual(result['roster_split_counts'],complete['roster_split_counts'])
        self.assertEqual(result['unknown_by_split']['TRAIN']['UNKNOWN_NATIVE_CLOSED_NET'],40)
        for row in masked[:40]:
            row['candidate']['features'].pop('tp_first_p')
        result2=evaluate(masked,asof_ms=T+302*DAY_MS,enabled=True)
        self.assertEqual(result2['validation_start_ms'],complete['validation_start_ms'])
        self.assertEqual(result2['holdout_start_ms'],complete['holdout_start_ms'])
        self.assertEqual(result2['unknown_by_split']['TRAIN']['MISSING_EVIDENCE'],40)


    def test_future_terminal_does_not_erase_prior_known_and_malformed_does_not_win(self):
        a=pair(1)
        future=deepcopy(a)
        future['outcome']['known_ms']=T+10*DAY_MS
        future['outcome']['net_usdt']=999.
        result=evaluate([a,future],asof_ms=T+3*DAY_MS,enabled=True)
        self.assertEqual((result['evaluated_closed_n'],result['conflict_n']),(1,0))
        malformed=deepcopy(a)
        malformed['outcome']['extra_invalid']=float('nan')
        result=evaluate([malformed],asof_ms=T+3*DAY_MS,enabled=True)
        self.assertEqual(result['evaluated_closed_n'],0)
        self.assertEqual(result['reason_counts'],{'UNKNOWN_NATIVE_CLOSED_NET':1})
        result=evaluate([a,malformed],asof_ms=T+3*DAY_MS,enabled=True)
        self.assertEqual((result['evaluated_closed_n'],result['conflict_n']),(0,1))
        same_role=deepcopy(a)
        gate=same_role['candidate']['final_native_gate']
        for k in ('source_ref','source_blob','source_locator','evidence_id'):
            same_role['outcome'][k]=gate[k]
        result=evaluate([same_role],asof_ms=T+3*DAY_MS,enabled=True)
        self.assertEqual((result['evaluated_closed_n'],result['receipt_collision_event_n']),(0,1))


if __name__=='__main__':
    unittest.main()
