"""Primary MARKET/LIMIT passive funnel checks; no trade or network side effects."""
import copy
import json
import os
import unittest
from unittest.mock import patch
import alfa_market_diagnostics as md
import alfa_decision_audit as da

NOW=1800000000000

def cand(order='MARKET',n=1,**kw):
    c={'symbol':'SOL_USDT','side':1,'v167_route':'SMC_ORDER_BLOCK','order_type':order,
       'signal_event_key':f'SOL_USDT:1:EVENT:{n}','signal_id':f'PRIVATE-SIGNAL-{n}',
       'model_schema':'MEXC_V1711_ALT_SMC_ORDER_BLOCK_BASE',
       'entry':100.,'stop':98.,'tp':104.,'v168_tp_band':'BASE'}
    c.update(kw)
    return c

def exercise(enabled):
    a=da.CycleAudit(NOW,market_diagnostics=enabled)
    rows=[cand(n=i) for i in range(8)]+[cand('LIMIT',8)]
    # Two raw MARKET observations share a known event, and one lacks identity.
    for c in (rows[0],dict(rows[0]),cand(n=2,signal_event_key=None),rows[8]):
        idx=a.candidate(c['symbol'],c['v167_route'],c)
        a.dna_variant(idx,[{'order_type':'LIMIT'}] if c['order_type']=='LIMIT' else [],None,'V171_MKT_STRUCTURE_STALE')
        a.raw_result(idx,'TARGET_VARIANTS')
    rw=cand(n=99)
    idx=a.candidate('SOL_USDT','RESEARCH',rw,primary_route=False);a.raw_result(idx,'IGNORED')
    opts=[]
    for i,c in enumerate(rows):
        o={'reason':'ALT_UNKNOWN' if i==0 else None,'reference_money_ok':True,'money_ok':i>=5}
        if i==0:o.pop('reference_money_ok')
        a.target(i,c,o);opts.append(o)
    # Every actual gate path in the native CycleAudit.
    pools=[rows[1:],rows[2:],rows[3:],rows[4:],rows[5:],rows[7:]]
    active=[{**rows[7],'phase':'OPEN','opened_ts':NOW},{**rows[8],'phase':'PENDING_LIMIT','placed_ts':NOW}]
    before=copy.deepcopy((rows,active))
    out=a.finish({},*pools[:4],pools[5],after_pilot=pools[4],
        pilot_reasons={id(rows[4]):'WEAK_ROUTE'},final_rejections={id(rows[5]):'RISK_CAP'},native_active=active)
    assert before==(rows,active)
    return out,opts

class TestMarketCycleFunnel(unittest.TestCase):
    def test_funded_unavailable_reason_preserves_the_stage(self):
        audit = da.CycleAudit(NOW, market_diagnostics=True)
        market, limit, unfunded = cand(), cand('LIMIT', 1), cand(n=2)
        for i, c in enumerate((market, limit, unfunded)):
            audit.target(i, c, {'money_ok': i < 2})
        reasons = {id(market): 'NO_FREE_RISK_SLOT_OR_REPLACEMENT',
                   id(limit): 'QUIET_HOURS', id(unfunded): 'QUIET_HOURS'}
        out = audit.finish({}, [market, limit, unfunded], [], [], [], [], unavailable_reasons=reasons)
        self.assertEqual(out['target_outcomes'], {'ADMISSION_UNAVAILABLE': 3})
        self.assertEqual(out['funded_admission_unavailable'], {
            'MARKET': {'NO_FREE_RISK_SLOT_OR_REPLACEMENT': 1},
            'LIMIT': {'QUIET_HOURS': 1}})

    def test_full_stage_order_and_identity_receipts(self):
        out,opts=exercise(True)
        f=out['market_limit_funnel'];self.assertEqual(f['status'],'OBSERVED')
        m,l=f['by_raw_and_target_order']['MARKET'],f['by_raw_and_target_order']['LIMIT']
        self.assertEqual(m['raw_observations'],3)
        self.assertEqual(m['raw_known_unique_events'],1)
        self.assertEqual(m['raw_unknown_event_observations'],1)
        self.assertEqual(m['dna_variant_observations'],{'NO_VARIANT':3})
        self.assertEqual(m['dna_market_absence_reasons'],{'V171_MKT_STRUCTURE_STALE':3})
        self.assertEqual(f['excluded_research_raw_observations'],1)
        self.assertEqual(m['target_observations'],8)
        self.assertEqual(m['target_known_unique_variants'],8)
        self.assertEqual(m['stages'],{
            'PRE_FINAL_NOT_ELIGIBLE':1,'ADMISSION_UNAVAILABLE':1,'SIGNAL_GATE_FILTER':1,
            'BTC_PRESSURE_FILTER':1,'POST_PRESSURE_FILTER':1,'FINAL_REJECTED':1,
            'FINAL_NOT_SELECTED':1,'NATIVE_SELECTED':1})
        self.assertEqual(m['funded_preview'],{'NOT_EVALUATED_OR_UNOBSERVED':1,
            'FUNDED_PREVIEW_NOT_CONFIRMED':4,'FUNDED_PREVIEW_PASS':3})
        self.assertEqual(m['final_rejection_reasons'],{'RISK_CAP':1})
        self.assertEqual(m['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        self.assertEqual(l['native_selected_receipts'],{'LIMIT_PLACED_CONFIRMED':1})
        self.assertEqual(l['stages'],{'NATIVE_SELECTED':1})
        self.assertNotIn('PRIVATE-',json.dumps(f));self.assertNotIn('SOL_USDT:1:EVENT:1',json.dumps(f))
        self.assertEqual(m['target_from_raw_order'],{'UNKNOWN':4,'MARKET':3,'LIMIT':1})
        self.assertEqual(opts[5]['final_admission_status'],'REJECTED')
        self.assertEqual(opts[4]['final_admission_status'],'NOT_EVALUATED')

    def test_preview_pass_joint_exact_stage_and_fixed_reason(self):
        a=md.MarketCycle(NOW)
        stages=md.PREVIEW_JOINT_STAGES
        reasons=('ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN','ADMISSION_UNAVAILABLE',
            'SIGNAL_GATE_FILTER','BTC_PRESSURE_FILTER','ALFA_WEAK_ROUTE_PAPER_V1',
            'ALFA_PRIMARY_GROSS_RR_LT_2_00','NOT_SELECTED','ADMITTED')
        candidates=[cand(n=100+i) for i in range(len(stages))]
        for i,c in enumerate(candidates):
            # Membership rises one level at each stage; simulate the same
            # native id-set contract, never reinterpret a gate.
            depth=min(i,5)
            pools=[{id(c)} if j<depth else set() for j in range(6)]
            if i==7:pools[5].add(id(c))
            reject={id(c):reasons[i]} if i==5 else {}
            active=[{**c,'phase':'OPEN','opened_ts':NOW}] if i==7 else []
            a.target(1,c,{'reference_money_ok':False,'money_ok':True},
                reasons[i],pools,reject,active)
        # money_ok without the native reference marker is NOT a funded PASS.
        a.target(1,cand(n=200),{'money_ok':True},'NOT_ELIGIBLE',[set()]*6,{},[])
        # Arbitrary strings cannot become public labels in the new joint map.
        a.target(1,cand(n=201),{'reference_money_ok':True,'money_ok':True},
            'PRIVATE_SIGNAL_987654321',[set()]*6,{},[])
        row=a.report()['by_raw_and_target_order']['MARKET']
        joint=row['funded_preview_pass_joint']
        self.assertEqual(row['funded_preview']['FUNDED_PREVIEW_PASS'],9)
        self.assertEqual(joint['observations'],9)
        self.assertEqual(joint['expected_funded_preview_pass'],9)
        self.assertEqual(joint['unknown_reason_observations'],1)
        self.assertEqual(joint['status'],'UNKNOWN_REASON_PRESENT')
        self.assertEqual(joint['version'],md.PREVIEW_JOINT_VERSION)
        expected={stage:{reason:1} for stage,reason in zip(stages,reasons)}
        expected['PRE_FINAL_NOT_ELIGIBLE']['UNKNOWN_REASON']=1
        self.assertEqual(joint['by_stage_and_reason'],expected)
        self.assertNotIn('PRIVATE_SIGNAL',json.dumps(joint))
        self.assertNotIn('SOL_USDT',json.dumps(joint))
        self.assertEqual(row['native_selected_receipts'],{'MARKET_OPEN_CONFIRMED':1})
        self.assertEqual(row['final_rejection_reasons'],{'ALFA_PRIMARY_GROSS_RR_LT_2_00':1})
        self.assertEqual(a.report()['by_raw_and_target_order']['LIMIT']['funded_preview_pass_joint']['observations'],0)
        a.errors=1
        self.assertEqual(a.report()['by_raw_and_target_order']['MARKET']['funded_preview_pass_joint']['status'],'INCOMPLETE')

    def test_primary_observer_off_preserves_legacy_audit_and_options(self):
        new,newopts=exercise(True);old,oldopts=exercise(False)
        self.assertNotIn('market_limit_funnel',old)
        new.pop('market_limit_funnel')
        self.assertEqual(new,old)
        self.assertEqual(newopts,oldopts)

    def test_native_receipt_missing_stale_or_ambiguous_unknown(self):
        for active in ([],[{**cand(),'phase':'OPEN','opened_ts':NOW-1}],
                [{**cand(),'phase':'OPEN','opened_ts':NOW},{**cand(),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(signal_event_key=None),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(model_schema='WRONG'),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(tp=105.),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(v167_route='WRONG'),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(side=True),'phase':'OPEN','opened_ts':NOW}],
                [{**cand(),'phase':'OPEN','opened_ts':float(NOW)}]):
            a=da.CycleAudit(NOW,market_diagnostics=True);c=cand();a.target(1,c,{'money_ok':True})
            out=a.finish({},[c],[c],[c],[c],[c],final_rejections={},native_active=active)
            m=out['market_limit_funnel']['by_raw_and_target_order']['MARKET']
            self.assertEqual(m['native_selected_receipts'],{'UNKNOWN':1})
            self.assertEqual(m['funded_preview'],{'NOT_EVALUATED_OR_UNOBSERVED':1})
        a=da.CycleAudit(NOW,market_diagnostics=True);c=cand(signal_event_key=None);a.target(1,c,{})
        active=[{**c,'phase':'OPEN','opened_ts':NOW}]
        out=a.finish({},[c],[c],[c],[c],[c],final_rejections={},native_active=active)
        self.assertEqual(out['market_limit_funnel']['by_raw_and_target_order']['MARKET']['native_selected_receipts'],{'UNKNOWN':1})

    def test_bounded_identity_and_reason_failure_is_explicit(self):
        with patch.object(md,'MAX_IDENTITIES',2),patch.object(md,'MAX_REASONS',4):
            a=da.CycleAudit(NOW,market_diagnostics=True)
            for i in range(8):
                c=cand(n=i);idx=a.candidate(c['symbol'],c['v167_route'],c)
                a.raw_result(idx,'R'+str(i));a.target(idx,c,{'reason':'R'+str(i)})
            out=a.finish({},[],[],[],[],[])['market_limit_funnel']
            m=out['by_raw_and_target_order']['MARKET']
            self.assertEqual(out['status'],'INCOMPLETE')
            self.assertGreater(out['identity_overflow'],0)
            self.assertEqual(m['raw_observations'],8);self.assertEqual(m['target_observations'],8)
            self.assertEqual(m['target_known_unique_variants'],2)
            self.assertLessEqual(len(m['outcomes']),4)
            self.assertEqual(sum(m['outcomes'].values()),8)
        a=da.CycleAudit(NOW,market_diagnostics=True)
        # Failure within passive observer must not contaminate native audit.
        row=cand();a.target(1,row,{})
        with patch.object(a.market_cycle,'target',side_effect=RuntimeError('observer')):
            out=a.finish({},[],[],[],[],[])
        self.assertEqual(out['status'],'OBSERVED')
        self.assertEqual(out['market_limit_funnel']['status'],'INCOMPLETE')

    def test_primary_native_full_cycle_parity(self):
        # Exercise the real scanner entry point and parallel primary update
        # with the existing generated offline market fixture (no network).
        from test_alfa_runtime import fixture
        import alfa_runtime as runtime
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as profit
        base=profit.CycleAudit
        with patch.dict(os.environ),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW-1)*1000000):
            runtime._paper_environment()
            os.environ.pop('GITHUB_RUN_ID',None)
            state=sc.run_scan(fetcher=fixture,now_ms=NOW,memory={},apply_locks=False,primary_profit=True)
            state['health']['timings']={}
            stock=copy.deepcopy(state)
            # Stock fixture has no raw nominations. Seed an explicit WATCH
            # input at the genuine native raw-candidate boundary, not the
            # audit itself. Native revalidation must reject both types.
            row=next(r for r in state['instruments'] if r['symbol']=='SOL_USDT')
            self.assertTrue(row.get('contract_spec') and 0<float(row['bid'])<=float(row['ask']))
            self.assertTrue(all(row.get(k) for k in ('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4')))
            # Synthetic frozen quote/analysis fixture is explicitly fresh;
            # this does not alter production eligibility.
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=NOW)
            source=state['_v164_inputs']['SOL_USDT']
            extra=[]
            for i,kind in enumerate(('MARKET','LIMIT')):
                extra.append(dict(symbol='SOL_USDT',side=1,setup='SUPERTREND_M15_M1_PULLBACK' if kind=='MARKET' else 'SMC_ORDER_BLOCK',
                    order_type=kind,status='WATCH',rejection_codes=['FIXTURE_NO_ENTRY'],
                    signal_id=f'FIXTURE_WATCH_{i}',signal_event_key=f'SOL_USDT:1:EVENT:{99990000+i}',
                    signal_known_ts=NOW-60000,entry=100.-i,stop=97.,tp=106.))
            source['_alpha_candidates']=list(source.get('_alpha_candidates',[]))+extra
            def run(enable,seeded):
                def factory(*args,**kw):
                    kw['market_diagnostics']=enable and kw.get('market_diagnostics',False)
                    return base(*args,**kw)
                with patch.object(profit,'CycleAudit',side_effect=factory):
                    x=copy.deepcopy(state if seeded else stock);root={}
                    inputs=x.pop('_v164_inputs');flow=x.pop('_v164_flow')
                    if seeded:
                        # The sparse rejection fixture belongs only to native
                        # primary; other parallel legacy profiles receive the
                        # untouched healthy stock fixture in their own check.
                        out=profit.update(sc,root,x,inputs,allow_new=True,flow=flow)
                        self.assertEqual(out.get('mode'),'PAPER_SEPARATE_ACCOUNT')
                        json.dumps(root,allow_nan=False);json.dumps(out,allow_nan=False)
                    else:
                        out=par.update(sc,root,x,inputs,flow,allow_new=True,
                                       primary_profit=True,allow_new_primary=True)
                        self.assertFalse(any(r.get('mode')=='ERROR' for r in out['accounts'].values()))
                    return root,out
            stock_on,stock_report=run(True,False);stock_off,stock_baseline=run(False,False)
            on,report=run(True,True);off,baseline=run(False,True)
        primary=report
        audit=primary['decision_audit'];self.assertGreaterEqual(audit['raw_candidates'],2)
        funnel=audit['market_limit_funnel'];self.assertEqual(funnel['scope'],'PRIMARY_PAPER_ONLY')
        self.assertEqual(sum(g['raw_observations'] for g in funnel['by_raw_and_target_order'].values())+funnel['excluded_research_raw_observations'],audit['raw_candidates'])
        for kind in ('MARKET','LIMIT'):
            self.assertGreaterEqual(funnel['by_raw_and_target_order'][kind]['raw_outcomes'].get('V168_ROUTE_REVALIDATION',0),1)
        def remove(x):
            if isinstance(x,dict):
                return {k:remove(v) for k,v in x.items() if k!='market_limit_funnel'}
            if isinstance(x,list):return [remove(v) for v in x]
            return x
        self.assertEqual(remove(stock_report),stock_baseline)
        self.assertEqual(remove(stock_on),stock_off)
        self.assertEqual(remove(report),baseline)
        self.assertEqual(remove(on),off)

if __name__=='__main__':unittest.main()
