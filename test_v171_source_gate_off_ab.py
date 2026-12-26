import copy
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import alfa_v171_source_gate_off_ab as check
import mexc_asset_dna_v171 as dna
import mexc_supertrend_v166 as st
import mexc_early_v1687 as early
from mexc_direction import signal_event_key


NOW = 1_800_000_000_000
FRAME = 'a'*64


def bars(step, count, asof=NOW):
    end = asof - asof % step
    return [SimpleNamespace(ts=end-(count-i)*step, open=100.+i,
                            high=101.2+i, low=99.8+i, close=101.+i)
            for i in range(count)]


def candidate(route='LOCAL_M5_BOS', order='MARKET'):
    return {'symbol':'LINK_USDT', 'signal_event_key':signal_event_key('LINK_USDT',1,NOW-60000),
            'signal_id':'synthetic-native-source-fixture', 'signal_known_ts':NOW-60000,
            'v167_route':route, 'model_schema':dna.SCHEMA_PREFIX+'ALT_'+route+'_BASE',
            'side':1,'order_type':order,'entry':100.,'stop':96.,'tp':109.,'tick':.01}


def shadow(c, i, *, end=None, gain=.5, duplicate=False):
    start = NOW-300000*(i+2)
    return {'symbol':c['symbol'],'signal_event_key':signal_event_key(c['symbol'],1,start),
            'signal_id':'shadow-fixture-'+str(i)+('-duplicate' if duplicate else ''),
            'v167_route':c['v167_route'],'model_schema':c['model_schema'],
            'source':'SHADOW','side':1,'order_type':'MARKET','route':'MARKET',
            'placed_ts':start+(10 if duplicate else 0),
            'closed_ts':end if end is not None else start+60000,
            'quality':'OBSERVED_M1','cost_status':'FUNDING_SETTLED_RATE_MARK_PROXY',
            'alpha_exit_policy':dna.POLICY,'net_r':gain}


class SourceGateAudit(unittest.TestCase):
    def fixture(self,c=None,history=None,htf=None,local=None,series=None,market=None):
        c=c or candidate(); history=[] if history is None else history
        f,m,h=series or (bars(300000,16),bars(900000,60),bars(3600000,9))
        z={'v168_net_tp_usd':12.,'portfolio_reserved_risk_usd':7.5}
        if htf is None: htf=st.context(m,h,NOW)
        if local is None: local=early.local_context(f,m,h,NOW)
        p,r,b=market or (None,None,None)
        a=dna.admission(c,z,history,NOW,htf,local,evidence_cache=dna.EvidenceCache(history,NOW),
                        btc_pressure=p,rel_alpha=r,btc_macro=b)
        receipt=check.source_receipt(c,z,history,NOW,f,m,h,htf,local,p,r,b,a,FRAME)
        return (c,z,history,NOW,f,m,h,htf,local), dict(
            btc_pressure=p,rel_alpha=r,btc_macro=b,original_meta=a,receipt=receipt,
            expected_receipt_sha256=check._hash(receipt),verified_source_frame_sha256=FRAME)

    def test_route_health_is_reused_without_changing_verdicts(self):
        market = candidate()
        limit = {**market, 'order_type': 'LIMIT'}
        other_side = {**market, 'side': -1}
        history = [shadow(market, i) for i in range(10)]
        history.extend((shadow(market, 0, gain=-6., duplicate=True),
                        shadow(market, 40, end=NOW, gain=-6.)))
        z = {'v168_net_tp_usd': 12., 'portfolio_reserved_risk_usd': 7.5}
        htf = {'side': 1, 'state': 'TREND'}
        local = {'side': 1, 'er': .7, 'move_atr': 1.5}
        rows = (market, limit, other_side, market)
        baseline = [dna.admission(c, z, history, NOW, htf, local) for c in rows]
        with patch.object(dna, '_route_health', wraps=dna._route_health) as route_health:
            cache = dna.EvidenceCache(history, NOW)
            observed = [dna.admission(c, z, history, NOW, htf, local, evidence_cache=cache) for c in rows]
            self.assertEqual(route_health.call_count, 1)
            self.assertEqual(observed, baseline)
            self.assertTrue(observed[0]['eligible'])
            self.assertEqual(observed[2]['status'], 'V171_PROBATION_NEEDS_EXPANSION')

    def test_off_native_match_and_no_mutation(self):
        self.assertFalse(check.enabled())
        args,kwargs=self.fixture()
        self.assertEqual(kwargs['original_meta']['status'],check.GATES[2])
        before=[copy.deepcopy(args[0]),copy.deepcopy(args[1]),copy.deepcopy(args[2])]
        out=check.compare(*args,**kwargs)
        self.assertEqual(out['status'],'MATCH_NO_INPUT_DEFECT')
        self.assertTrue(out['native_context_same'])
        self.assertTrue(out['native_cache_same'])
        self.assertFalse(out['execution_evaluated'])
        self.assertFalse(out['terminal_evaluated'])
        self.assertEqual([args[0],args[1],args[2]],before)

    def test_memory_and_flat_overlap_does_not_count_twice(self):
        c=candidate('MEMORY_RETEST','MARKET')
        htf={'side':-1,'state':'FLAT'}
        local={'side':0,'er':0.,'move_atr':0.,'atr':1.}
        args,kw=self.fixture(c=c,htf=htf,local=local)
        self.assertEqual(kw['original_meta']['status'],check.GATES[0])
        out=check.compare(*args,**kw)
        self.assertEqual(out['status'],'SOURCE_OR_CACHE_DISCREPANCY')
        self.assertEqual(out['recomputed_gate'],check.GATES[2])
        self.assertTrue(all(out['scope_observations_a'].values()))
        self.assertFalse(out['scope_observations_b'][check.GATES[0]])
        self.assertFalse(out['scope_observations_b'][check.GATES[1]])
        self.assertTrue(out['scope_observations_b'][check.GATES[2]])
        self.assertFalse(out['execution_evaluated'])
        # Same event, distinct geometry/variant; the output never claims two events.
        c2=copy.deepcopy(c); c2['tp']=110.
        a2,k2=self.fixture(c=c2,htf=htf,local=local)
        o2=check.compare(*a2,**k2)
        self.assertEqual(out['event_sha256'],o2['event_sha256'])
        self.assertNotEqual(out['candidate_sha256'],o2['candidate_sha256'])

    def test_flat_gate_independent_and_other_reason_preserved(self):
        c=candidate()
        args,kw=self.fixture(c=c,htf={'side':1,'state':'FLAT'},
            local={'side':0,'er':0.,'move_atr':0.,'atr':1.})
        self.assertEqual(kw['original_meta']['status'],check.GATES[1])
        out=check.compare(*args,**kw)
        self.assertEqual(out['recomputed_gate'],check.GATES[2])
        self.assertFalse(out['execution_evaluated'])
        self.assertTrue(out['scope_observations_a'][check.GATES[1]])

    def test_missing_stale_and_gap_unknown(self):
        args,kw=self.fixture()
        f,m,h=args[4:7]
        for bad in ((f,m,[]), (f[:-1],m,h), (f[:7]+f[8:],m,h)):
            with self.subTest(lengths=[len(x) for x in bad]):
                a,k=self.fixture(series=bad,htf=args[7],local=args[8])
                out=check.compare(*a,**k)
                self.assertEqual(out['status'],'UNKNOWN')
                self.assertEqual(out['reason'],'CLOSED_SOURCE_INCOMPLETE_OR_STALE')

    def test_exact_receipt_and_frame_binding(self):
        args,kw=self.fixture()
        wrong=dict(kw,verified_source_frame_sha256='b'*64)
        self.assertEqual(check.compare(*args,**wrong)['reason'],'ORIGINAL_SOURCE_MISMATCH')
        wrong=dict(kw,expected_receipt_sha256='c'*64)
        self.assertEqual(check.compare(*args,**wrong)['reason'],'ORIGINAL_RECEIPT_UNKNOWN')
        wrong=copy.deepcopy(kw); wrong['original_meta']['status']='V1711_FLAT_WITHOUT_BREAK'
        self.assertEqual(check.compare(*args,**wrong)['reason'],'ORIGINAL_SOURCE_MISMATCH')

    def test_future_candle_prefix_invariance_and_shadow_dedup(self):
        c=candidate()
        past=[shadow(c,i) for i in range(9)]
        duplicates=[shadow(c,i,duplicate=True,gain=9.) for i in range(9)]
        future=[shadow(c,100,end=NOW+1)]
        a,k=self.fixture(c=c,history=past+duplicates+future)
        out=check.compare(*a,**k)
        self.assertEqual(out['status'],'MATCH_NO_INPUT_DEFECT')
        p=out['market_proof_a']
        self.assertEqual(p['causal_shadow_market_observations'],18)
        self.assertEqual(p['native_shadow_market_dedup_keys'],9)
        self.assertEqual(p['duplicate_shadow_market_observations'],9)
        self.assertEqual(p['verified_shadow_event_keys'],9)
        self.assertEqual(p['shadow_trade_id_fallback_keys'],0)
        self.assertEqual(p['same_side_class_weight'],9.)
        self.assertFalse(p['shadow_proven'])
        self.assertEqual(out['market_proof_a'],out['market_proof_b'])
        # An unclosed future row must not change the already-bound closed source.
        aa=list(a)
        for slot,step in ((4,300000),(5,900000),(6,3600000)):
            aa[slot]=aa[slot]+[SimpleNamespace(ts=NOW+step,open=1.,high=100.,low=.5,close=99.)]
        self.assertEqual(check.compare(*aa,**k),out)

    def test_native_legacy_key_is_not_true_event_and_input_cap(self):
        c=candidate()
        old=shadow(c,1)
        del old['signal_event_key']
        old['trade_id']='legacy-native-fixture'
        a,k=self.fixture(c=c,history=[old,shadow(c,2)])
        out=check.compare(*a,**k)
        self.assertEqual(out['status'],'MATCH_NO_INPUT_DEFECT')
        p=out['market_proof_a']
        self.assertEqual(p['native_shadow_market_dedup_keys'],2)
        self.assertEqual(p['verified_shadow_event_keys'],1)
        self.assertEqual(p['shadow_trade_id_fallback_keys'],1)
        with patch.object(check,'MAX_HISTORY_ROWS',1):
            self.assertEqual(check.compare(*a,**k)['reason'],'SOURCE_INPUT_CAP')
        with patch.object(check,'MAX_HASH_BYTES',16):
            self.assertEqual(check.compare(*a,**k)['reason'],'SOURCE_INPUT_CAP')

    def test_moderate_market_exception_kept(self):
        c=candidate()
        market=({'level':1,'pressure_side':1,'z_15m':.1},{'label':'LEADER'}, {})
        htf={'side':1,'state':'FLAT'}
        local={'side':0,'er':0.,'move_atr':0.,'atr':1.}
        a,k=self.fixture(c=c,htf=htf,local=local,market=market)
        out=check.compare(*a,**k)
        self.assertFalse(out['market_proof_a']['predicate'])
        self.assertTrue(out['market_proof_b']['moderate_market_exception'])
        self.assertEqual(out['recomputed_gate'],'V176_MODERATE_ALPHA_MARKET')
        self.assertFalse(out['execution_evaluated'])


if __name__ == '__main__':
    unittest.main()
