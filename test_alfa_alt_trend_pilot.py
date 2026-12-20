"""New admission filter is PAPER only; no lifecycle, geometry or risk edits."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch
from alfa_alt_trend_research import market_frame, trend_verdict, STEP
from alfa_alt_trend_pilot import filter_pool, enabled, VERSION, CONFLICT, UNAVAILABLE, annotate_pass, apply_diagnostics, paper_results
from alfa_decision_audit import CycleAudit

NOW=1_800_000_000_000
NOW=NOW//STEP*STEP

def frame(h1=1,m15=1,long='NONE',short='NONE'):
    return dict(status='OBSERVED',asof=NOW,h1_side=h1,m15_side=m15,
                long_confirmation=long,short_confirmation=short)

def candidate(sym='LTC_USDT',side=-1,f=None,z30=1.,z60=2.,z240=2.,turn=.5,order='MARKET'):
    f=f or frame()
    ctx=dict(residual=dict(asof=NOW,z30=z30,z60=z60,z240=z240,turn=turn))
    ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
    return dict(symbol=sym,side=side,v167_route='SMC_ACCUMULATION',
                order_type=order,entry=43.52,stop=44.29,tp=41.9,
                sizing=dict(contracts=337,position_usdt=146.66),v178_context=ctx)

class PilotTests(unittest.TestCase):
    def test_inactive_keeps_every_candidate(self):
        rows=[candidate(),candidate('LINK_USDT',1)]
        result,reason,stats=filter_pool(rows,{},NOW,active=False)
        self.assertEqual(result,rows);self.assertEqual(reason,{})
        self.assertEqual(stats['mode'],'DISABLED')
    def test_blocks_unconfirmed_both_order_types_and_keeps_original(self):
        f=frame();market=candidate(f=f);limit=candidate('LINK_USDT',f=f,order='LIMIT')
        rows=[market,limit];before=deepcopy(rows)
        kept,blocked,stats=filter_pool(rows,{r['symbol']:f for r in rows},NOW,active=True)
        self.assertEqual(kept,[]);self.assertEqual(blocked,{id(market):CONFLICT,id(limit):CONFLICT})
        self.assertEqual(rows,before);self.assertEqual(stats['blocked_conflict'],2)
    def test_allows_existing_aligned_or_confirmed_reversal_only(self):
        f=frame(short='BREAK_RETEST_CONFIRMED');counter=candidate(f=f,z30=-1,turn=-.5)
        aligned=candidate('LINK_USDT',side=1,f=f)
        kept,blocked,stats=filter_pool([counter,aligned],{'LTC_USDT':f,'LINK_USDT':f},NOW,active=True)
        self.assertEqual(kept,[counter,aligned]);self.assertEqual(blocked,{})
        self.assertEqual(stats['passed'],2)
        self.assertIs(kept[0],counter)
    def test_no_confirmation_repair_means_no_entry(self):
        f=frame(short='BREAK_RETEST_CONFIRMED')
        row=candidate(f=f,z30=1,turn=.5)
        self.assertEqual(filter_pool([row],{'LTC_USDT':f},NOW,active=True)[1],{id(row):CONFLICT})
    def test_missing_stale_or_changed_side_fails_closed(self):
        f=frame();c=candidate(side=1,f=f)
        broken=deepcopy(c);broken['v178_context']['alt_trend_v1']['asof']-=STEP
        changed=deepcopy(c);changed['side']=-1
        absent=deepcopy(c);absent.pop('v178_context')
        for row,frames,ts in ((c,{},NOW),(broken,{'LTC_USDT':f},NOW),(changed,{'LTC_USDT':f},NOW),
                              (absent,{'LTC_USDT':f},NOW),(c,{'LTC_USDT':f},NOW+STEP)):
            with self.subTest(row=row,frames=frames,now=ts):
                self.assertEqual(filter_pool([row],frames,ts,active=True)[1],{id(row):UNAVAILABLE})
    def test_runtime_profile_only_enables_paper(self):
        import alfa_runtime
        with patch.dict(os.environ,{},clear=True):
            self.assertFalse(enabled());alfa_runtime._paper_environment();self.assertTrue(enabled())
    def test_audit_does_not_mislabel_pilot_as_btc_pressure(self):
        c=candidate();a=CycleAudit(NOW)
        a.target(None,c,{'eligible':True})
        reason={id(c):CONFLICT}
        result=a.finish({},[c],[c],[c],[c],[],after_pilot=[],pilot_reasons=reason)
        self.assertEqual(result['target_outcomes'],{CONFLICT:1})
    def test_marker_is_not_fill_and_keeps_geometry_and_history(self):
        f=frame();c=candidate(side=1,f=f);before=deepcopy(c)
        filtered,_,_=filter_pool([c],{'LTC_USDT':f},NOW,active=True)
        annotate_pass(filtered[0],NOW)
        other={k:v for k,v in c.items() if k!='v178_context'}
        self.assertEqual(other,{k:v for k,v in before.items() if k!='v178_context'})
        self.assertEqual(c['v178_context']['alt_trend_v1'],before['v178_context']['alt_trend_v1'])
        old={**before,'net_usd':-6.8,'placed_ts':NOW-STEP}
        passed={**c,'net_usd':1.1,'placed_ts':NOW}
        future={**c,'net_usd':-4,'placed_ts':NOW+STEP}
        self.assertEqual(paper_results([old,passed,future],[{**passed,'phase':'PENDING_LIMIT'}])['closed'],1)
        self.assertEqual(paper_results([old,passed,future],[])['net_usdt'],1.1)
    def test_diagnostics_route_stays_eligible_when_variant_survives(self):
        a=candidate();b=candidate(side=1);d={'LTC_USDT':{'entry_routes':{'SMC_ACCUMULATION':'ELIGIBLE'}}}
        apply_diagnostics([a,b],[b],{id(a):CONFLICT},d)
        self.assertEqual(d['LTC_USDT']['entry_routes']['SMC_ACCUMULATION'],'ELIGIBLE')
        apply_diagnostics([a],[],{id(a):CONFLICT},d)
        self.assertEqual(d['LTC_USDT']['entry_routes']['SMC_ACCUMULATION'],CONFLICT)
    def test_all_variants_fail_closed_when_observer_raises(self):
        f=frame();c=candidate(side=1,f=f)
        with patch('alfa_alt_trend_pilot.trend_verdict',side_effect=RuntimeError('fixture')):
            self.assertEqual(filter_pool([c],{'LTC_USDT':f},NOW,active=True)[1],{id(c):UNAVAILABLE})

if __name__=='__main__':unittest.main()
