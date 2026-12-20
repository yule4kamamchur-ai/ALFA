"""Constraints for a causal, symmetric, observation-only trend study."""
import unittest
from copy import deepcopy
from alfa_alt_trend_research import market_frame, trend_verdict, STEP

T=1_800_000_000_000
T=T//3600000*3600000

def bar(t,o,h,l,c):
    return {'t':t//1000,'o':o,'h':h,'l':l,'c':c}

def example(direction=1, confirm=True):
    # 24 ascending closed M15 candles followed by break, retest, confirmation.
    # Reflection about 200 gives an exactly symmetric falling sequence.
    start=T-27*STEP
    b=[bar(start+i*STEP,100+i,101.25+i,99.75+i,101+i) for i in range(24)]
    # Prior support 119.75: SHORT break, retest, then continuation.
    support=min(x['l'] for x in b[-8:])
    b.extend([bar(T-3*STEP,support+1,support+1.1,support-.8,support-.65),
              bar(T-2*STEP,support-.65,support+.12,support-.8,support-.25),
              bar(T-STEP,support-.25,support-.12,support-1.25,support-1.05 if confirm else support-.18)])
    if direction==-1:
        b=[bar(x['t']*1000,200-x['o'],200-x['l'],200-x['h'],200-x['c']) for x in b]
    return b

def ctx(side):
    return {'relative_label':'LEADER' if side==-1 else 'LAGGARD',
            'residual':dict(asof=T,z30=side*.4,z60=-side*1.5,z240=-side*2.,turn=side*.3)}

class TrendTests(unittest.TestCase):
    def test_h1_structure_and_confirmed_reversal_are_symmetric(self):
        for trend in (1,-1):
            with self.subTest(trend=trend):
                side=-trend
                f=market_frame(example(trend),T)
                self.assertEqual(f['h1_side'],trend)
                self.assertEqual(f['m15_side'],trend)
                self.assertEqual(trend_verdict(f,side,ctx(side),T)['confirmation'],'BREAK_RETEST_CONFIRMED')
                self.assertEqual(trend_verdict(f,side,ctx(side),T)['joint_retest'],'PASS')
    def test_incomplete_reversal_is_not_confirmation(self):
        f=market_frame(example(confirm=False),T)
        v=trend_verdict(f,-1,ctx(-1),T)
        self.assertEqual(v['own_bos'],'PASS')
        self.assertEqual(v['own_retest'],'SKIP')
        self.assertEqual(v['joint_retest'],'SKIP')
    def test_relative_repair_required_even_after_structural_confirmation(self):
        f=market_frame(example(),T)
        c=ctx(-1);c['residual']['turn']=.4
        self.assertEqual(trend_verdict(f,-1,c,T)['own_retest'],'PASS')
        self.assertEqual(trend_verdict(f,-1,c,T)['joint_retest'],'SKIP')
    def test_missing_bars_and_conflicting_duplicates_unknown(self):
        b=example()
        for broken in (b[:-1],b[:10]+b[11:],b+[{**b[-1],'c':b[-1]['c']+.1}]):
            self.assertEqual(market_frame(broken,T)['status'],'UNKNOWN')
    def test_future_bars_cannot_change_past_verdict(self):
        b=example();before=deepcopy(b)
        f=market_frame(b,T)
        poison=[bar(T,100.,1000.,1.,900.),bar(T+STEP,5.,500.,.1,499.)]
        self.assertEqual(f,market_frame(b+poison,T))
        self.assertEqual(b,before)
    def test_missing_or_stale_relative_is_neither_pass_nor_skip(self):
        f=market_frame(example(),T);c=ctx(-1);c['residual']['asof']-=STEP
        self.assertEqual(trend_verdict(f,-1,c,T)['joint_retest'],'UNKNOWN')
        self.assertEqual(trend_verdict(f,-1,c,T)['own_retest'],'PASS')
    def test_unknown_frame_not_a_trade_decision(self):
        self.assertEqual(trend_verdict(market_frame([],T),-1,ctx(-1),T)['own_retest'],'UNKNOWN')
    def test_flat_or_aligned_not_reversal_requirement(self):
        f=market_frame(example(),T)
        c=ctx(1);c['residual'].update(z30=1,z60=1,z240=1,turn=1)
        v=trend_verdict(f,1,c,T)
        self.assertEqual(v['own_retest'],'PASS')
        self.assertEqual(v['joint_retest'],'PASS')
        self.assertFalse(v['own_counter'])


# The pinned isolated research environment supplies Hypothesis. Production
# uses no new dependency.
from hypothesis import given, settings, strategies as st
from alfa_alt_trend_research import prospective_summary, RULES
from research.alt_trend_study import archive_map, score

class EvidenceTests(unittest.TestCase):
    @given(st.lists(st.tuples(st.integers(min_value=1,max_value=50),
                              st.integers(min_value=1,max_value=100000)), min_size=0,max_size=25))
    @settings(max_examples=50,deadline=None,derandomize=True)
    def test_prefix_invariance_under_future_poison(self,poison):
        source=example();known=market_frame(source,T)
        future=[bar(T+shift*STEP,1.,float(price+1),.5,float(price)) for shift,price in poison]
        self.assertEqual(market_frame(source+future,T),known)
    def test_contiguous_hour_aggregate_no_unfinished_bar(self):
        b=example()
        self.assertEqual(market_frame(b,T+STEP-1),market_frame(b,T))
        self.assertEqual(market_frame(b,T+STEP)['status'],'UNKNOWN')
    def test_duplicate_public_archive_conflict_excludes_window(self):
        b=example()
        archive=[{'asof':T,'instruments':[{'symbol':'X','bars':b}]},
                 {'asof':T+STEP,'instruments':[{'symbol':'X','bars':[{**b[-1],'c':b[-1]['c']+.05}]}]}]
        rows,n=archive_map(archive)
        self.assertEqual(n,1)
        self.assertEqual(market_frame(rows['X'],T)['status'],'UNKNOWN')
    def row(self,i,side=-1,value=-1.):
        c=ctx(side);f=market_frame(example(),T)
        v=trend_verdict(f,side,c,T);c['alt_trend_v1']=v
        return dict(identity=str(i),symbol='X',side=side,source='INDEPENDENT',route='R',
                    context=c,placed_ts=T,arms={'A':dict(status='closed',quality='OBSERVED_M1',
                    opened_ts=T,end_ts=T+1000,net_r=value)})
    def test_frozen_metrics_exclude_old_unknown_partial_future_and_selected(self):
        eligible=self.row(1);old=self.row(2);old['context'].pop('alt_trend_v1')
        bad=self.row(3);bad['arms']['A']['quality']='PARTIAL_ENTRY_BAR'
        future=self.row(4);future['arms']['A']['end_ts']=T+1001
        selected=self.row(5);selected['source']='SELECTED'
        unknown=self.row(6);unknown['context']['alt_trend_v1']['joint_retest']='UNKNOWN'
        rows=[eligible,old,bad,future,selected,unknown]
        before=deepcopy(rows);p=prospective_summary(rows,T+1000)
        self.assertEqual(p['baseline']['n'],1)
        self.assertEqual(p['coverage'],dict(matched=1,not_frozen=1,no_strict_closed=2,unknown_context=1))
        self.assertEqual(rows,before)
        self.assertFalse(p['automatic_promotion'])
        self.assertEqual(prospective_summary([eligible,eligible],T+1000)['status'],'DUPLICATE_OR_MISSING_ID')
    def test_identical_population_cost_adjustment_and_frozen_context(self):
        good=self.row(1,1,.75);bad=self.row(2,-1,-1.)
        good['context']['residual'].update(z30=1,z60=1,z240=1,turn=1)
        good['context']['alt_trend_v1']=trend_verdict(market_frame(example(),T),1,good['context'],T)
        bad['context']['alt_trend_v1']['joint_retest']='SKIP'
        result=score([good,bad],{},T+1000)
        self.assertEqual(result['baseline']['n'],2)
        self.assertEqual(result['rules']['joint_retest']['kept']['net_r'],.75)
        self.assertEqual(result['rules']['joint_retest']['stressed']['0.1']['candidate'],.65)
        self.assertEqual(result['coverage']['FROZEN_AT_DECISION'],2)
    def test_frozen_unknown_is_not_repaired_with_later_archive(self):
        r=self.row(1)
        r['context']['alt_trend_v1']['status']='UNKNOWN'
        v=score([r],{'X':example()},T+1000)
        self.assertEqual(v['coverage']['unknown_context'],1)
        self.assertEqual(v['baseline']['n'],0)
        self.assertEqual(prospective_summary([r],T+1000)['baseline']['n'],0)
    def test_model_summary_never_changes_candidate_fields(self):
        from alfa_alt_trend_research import summarize
        rows=[{'side':-1,'v178_context':self.row(1)['context']}]
        frames={'X':market_frame(example(),T)}
        markets={'X':{'v178_relative':ctx(-1)['residual']}}
        before=deepcopy((rows,frames,markets))
        summary=summarize(rows,rows,frames,markets,T)
        self.assertEqual(summary['mode'],'OBSERVATION_ONLY')
        self.assertEqual((rows,frames,markets),before)
        self.assertEqual(set(summary['symbols']['X']),{'LONG','SHORT'})
if __name__=='__main__':unittest.main()
