"""Synthetic mechanics only; never evidence of trading efficacy."""
import copy
import math
import unittest

from research import entry_probability as ep

BASE=1700000000000
SHA="a"*64
SCOPE=dict(population="VERIFIED_EXECUTABLE_REPLAY",venue="MEXC_FUTURES",
           policy_id="fixed-barriers-240",order_type="LIMIT",horizon_min=240)

def fixture(i=0, scope=None, *, expiry=False, decision=None, received=None):
    scope=dict(scope or SCOPE)
    d=decision if decision is not None else BASE+(i//8)*ep.DAY+(i%8)*15*ep.MINUTE
    f=dict(symbol=("APT_USDT" if i%2 else "SOL_USDT"),
           side=("LONG" if i%2 else "SHORT"),setup="FIXTURE",
           regime=("RANGE" if i%3 else "TREND"),btc_regime="BALANCED",time_bucket="UTC00",
           atr_pct=.02,sl_distance_atr=1.,tp_distance_atr=2.2,relative_strength=(i%9-4)/10.,
           fee_frac=.001,funding_frac=-.0001,spread_frac=.0002,slippage_frac=.0001)
    c=dict(event_id=f"event-{i}",variant_id=f"variant-{i}",decision_ms=d,
           candidate_ref=f"fixture:{i}",candidate_sha256=SHA,eligibility_verified=True,
           features=f,known_ms={k:d for k in f})
    if expiry:
        label=dict(label_ref=f"expiry:{i}",label_sha256=SHA,fill="EXPIRED",
                   fill_ms=None,fill_known_ms=d+ep.TTL_MS,terminal=None,terminal_ms=None,
                   path_known_ms=None,max_r=None,net_usdt=0.,cost_known_ms=d+ep.TTL_MS,
                   complete_execution=True,complete_path=False,complete_costs=True)
        received=received if received is not None else d+ep.TTL_MS+1
    else:
        fill=d+1000
        terminal=("TP","SL","TIMEOUT")[i%3]
        close=fill+scope["horizon_min"]*ep.MINUTE if terminal=="TIMEOUT" else fill+ep.MINUTE
        max_r=2.4 if terminal=="TP" else (.1,.7,1.1,1.6,2.1)[i%5]
        label=dict(label_ref=f"terminal:{i}",label_sha256=SHA,fill="FILLED",
                   fill_ms=fill,fill_known_ms=fill+1,terminal=terminal,terminal_ms=close,
                   path_known_ms=close+1,max_r=max_r,
                   net_usdt=12. if terminal=="TP" else -6. if terminal=="SL" else .2,
                   cost_known_ms=close+2,complete_execution=True,complete_path=True,complete_costs=True)
        received=received if received is not None else close+3
    return dict(received_ms=received,scope=scope,candidate=c,label=label)

def snapshot(n=520):
    return [fixture(i,expiry=i%7==0) for i in range(n)]

class Integrity(unittest.TestCase):
    def test_unknown_empty_tiny(self):
        e=ep.evaluate([],SCOPE,BASE+100*ep.DAY)
        self.assertEqual(e["status"],"UNKNOWN")
        self.assertIsNone(e["probabilities"])
        self.assertIsNone(ep.evaluate(snapshot(10),SCOPE,BASE+100*ep.DAY)["test_metrics"])

    def test_chart_scope_rejected(self):
        with self.assertRaises(ValueError):
            ep.evaluate([],dict(SCOPE,population="BAR_REPLAY"),BASE)

    def test_future_malformed_payload_inert(self):
        cutoff=BASE+ep.DAY
        here=fixture()
        old,c=ep.prepare([here],SCOPE,cutoff)
        got,a=ep.prepare([here,dict(received_ms=cutoff+1,scope=[])],SCOPE,cutoff)
        self.assertEqual(old,got)
        self.assertEqual(a["future_receipts"],1)
        self.assertTrue(a["complete"])
        with self.assertRaises(ValueError):
            ep.prepare([here,{}],SCOPE,cutoff)

    def test_pending_mature_is_not_dropped(self):
        a=fixture()
        a["label"]=None
        x,c=ep.prepare([a],SCOPE,BASE+ep.DAY)
        self.assertEqual(x,[])
        self.assertEqual(c["mature_unknown"],1)
        self.assertFalse(c["complete"])
        out=ep.evaluate([a],SCOPE,BASE+ep.DAY)
        self.assertEqual(out["reason"],"incomplete_frozen_population")

    def test_pending_receipt_then_label(self):
        a=fixture()
        p=copy.deepcopy(a)
        p["label"]=None
        p["received_ms"]=BASE
        x,c=ep.prepare([p,a],SCOPE,BASE+ep.DAY)
        self.assertEqual(len(x),1)
        self.assertTrue(c["complete"])

    def test_fast_winner_waits_worst_horizon(self):
        a=fixture()
        cutoff=a["received_ms"]+100
        x,c=ep.prepare([a],SCOPE,cutoff)
        self.assertEqual(x,[])
        self.assertEqual(c["immature"],1)
        self.assertTrue(c["complete"])

    def test_duplicate_label_earliest_receipt(self):
        a=fixture()
        later=copy.deepcopy(a)
        later["received_ms"]+=99*ep.MINUTE
        p,c=ep.prepare([later,a],SCOPE,BASE+ep.DAY)
        q,_=ep.prepare([a],SCOPE,BASE+ep.DAY)
        self.assertEqual(p,q)
        self.assertEqual(c["duplicate_labels"],1)

    def test_same_event_variant_conflict(self):
        a=fixture()
        b=copy.deepcopy(a)
        b["candidate"]["variant_id"]="other-variant"
        p,c=ep.prepare([a,b],SCOPE,BASE+ep.DAY)
        self.assertEqual(p,[])
        self.assertEqual(c["conflict"],1)
        self.assertFalse(c["complete"])

    def test_same_event_label_conflict(self):
        a=fixture()
        b=copy.deepcopy(a)
        b["label"]["net_usdt"]=1.
        p,c=ep.prepare([a,b],SCOPE,BASE+ep.DAY)
        self.assertEqual(p,[])
        self.assertEqual(c["conflict"],1)

    def test_future_feature_rejected(self):
        a=fixture()
        a["candidate"]["known_ms"]["atr_pct"]=BASE+1
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])

    def test_invalid_geometry_and_missing_cost(self):
        a=fixture()
        a["candidate"]["features"]["tp_distance_atr"]=1.99
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        b=fixture()
        b["label"]["complete_costs"]=False
        self.assertFalse(ep.prepare([b],SCOPE,BASE+ep.DAY)[1]["complete"])

    def test_no_uncovered_expiry(self):
        a=fixture(expiry=True)
        a["label"]["fill_known_ms"]=BASE+ep.TTL_MS-1
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        b=fixture(expiry=True)
        b["label"]["net_usdt"]=-1
        self.assertFalse(ep.prepare([b],SCOPE,BASE+ep.DAY)[1]["complete"])
        c=fixture(expiry=True)
        x,coverage=ep.prepare([c],SCOPE,BASE+ep.DAY)
        self.assertTrue(coverage["complete"])
        self.assertEqual(ep._targets(x)["terminal"][0],[])
        self.assertEqual(x[0]["fill"],"EXPIRED")

    def test_strict_limit_ttl_and_caller_proof(self):
        a=fixture()
        a["label"]["fill_ms"]=BASE
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        b=fixture()
        b["label"]["fill_ms"]=BASE+ep.TTL_MS
        b["label"]["fill_known_ms"]=BASE+ep.TTL_MS+1
        b["label"]["terminal_ms"]=BASE+ep.TTL_MS+ep.MINUTE
        b["label"]["path_known_ms"]=b["label"]["terminal_ms"]+1
        b["label"]["cost_known_ms"]=b["label"]["terminal_ms"]+2
        b["received_ms"]=b["label"]["terminal_ms"]+3
        self.assertFalse(ep.prepare([b],SCOPE,BASE+ep.DAY)[1]["complete"])
        c=fixture()
        c["candidate"]["eligibility_verified"]=False
        self.assertFalse(ep.prepare([c],SCOPE,BASE+ep.DAY)[1]["complete"])

    def test_terminal_time_and_target_mfe(self):
        a=fixture(2)
        a["label"]["terminal_ms"]-=ep.MINUTE
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        b=fixture()
        b["label"]["max_r"]=1
        self.assertFalse(ep.prepare([b],SCOPE,BASE+ep.DAY)[1]["complete"])

    def test_no_non_tp_reach_beyond_frozen_tp(self):
        for i in (1,2):  # SL and TIMEOUT
            a=fixture(i)
            a["label"]["max_r"]=3
            p,c=ep.prepare([a],SCOPE,BASE+ep.DAY)
            self.assertEqual(p,[])
            self.assertFalse(c["complete"])

    def test_native_non_mexc_scope_rejected(self):
        s=dict(SCOPE,population="NATIVE_PAPER",venue="BINANCE_FUTURES")
        with self.assertRaises(ValueError):
            ep.prepare([fixture(scope=s)],s,BASE+ep.DAY)

    def test_label_availability_and_cost_clock(self):
        a=fixture()
        a["label"]["cost_known_ms"]=a["label"]["terminal_ms"]-1
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        b=fixture()
        b["label"]["path_known_ms"]=b["received_ms"]+1
        self.assertFalse(ep.prepare([b],SCOPE,BASE+ep.DAY)[1]["complete"])

    def test_huge_untrusted_numbers_fail_closed(self):
        for where,key in (("label","net_usdt"),("label","max_r"),("features","atr_pct")):
            with self.subTest(where=where,key=key):
                a=fixture()
                dst=a["label"] if where=="label" else a["candidate"]["features"]
                dst[key]=10**1000
                p,c=ep.prepare([a],SCOPE,BASE+ep.DAY)
                self.assertEqual(p,[])
                self.assertFalse(c["complete"])

    def test_extreme_ratio_and_clock(self):
        a=fixture()
        a["candidate"]["features"]["sl_distance_atr"]=1e-320
        self.assertFalse(ep.prepare([a],SCOPE,BASE+ep.DAY)[1]["complete"])
        with self.assertRaises(ValueError):
            ep.prepare([],SCOPE,10**1000)

    def test_scopes_separate(self):
        a=fixture()
        b=fixture(scope=dict(SCOPE,venue="BINANCE_FUTURES"))
        n,c=ep.prepare([a,b],SCOPE,BASE+ep.DAY)
        self.assertEqual(len(n),1)
        self.assertEqual(c["other_scope"],1)
        self.assertTrue(c["complete"])

    def test_common_time_boundaries_reject_cross_clock(self):
        with self.assertRaises(ValueError):
            ep.common_split_plan([dict(event_id="a",decision_ms=1),
                                  dict(event_id="a",decision_ms=2)])
        events=[dict(event_id=str(i),decision_ms=i) for i in range(100)]
        self.assertEqual(ep.common_split_plan(events+events),
                         dict(validation_start_ms=60,holdout_start_ms=80))

    def test_group_and_worst_horizon_purge(self):
        rows=snapshot(520)
        # Same time in different event => group remains intact.
        extra=fixture(999,decision=rows[100]["candidate"]["decision_ms"])
        data,c=ep.prepare(rows+[extra],SCOPE,BASE+100*ep.DAY)
        self.assertTrue(c["complete"])
        train,val,test,split=ep._split(data)
        self.assertTrue(all(r["available_ms"]<split["validation_start_ms"] for r in train))
        self.assertTrue(all(r["available_ms"]<split["holdout_start_ms"] for r in val))
        self.assertTrue(all(r["decision_ms"]>=split["holdout_start_ms"] for r in test))
        self.assertFalse(set(r["decision_ms"] for r in train)&set(r["decision_ms"] for r in val+test))
        self.assertFalse(set(r["decision_ms"] for r in val)&set(r["decision_ms"] for r in test))
        self.assertTrue(all(r["available_ms"]>=r["decision_ms"]+ep.TTL_MS+240*ep.MINUTE+ep.RECEIPT_BUFFER_MS for r in data))

class ModelStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=snapshot()
        cls.cut=BASE+100*ep.DAY
        cls.out=ep.evaluate(cls.rows,SCOPE,cls.cut)
    def test_all_algorithms_and_probability_mass(self):
        o=self.out
        self.assertEqual(o["status"],"OOS_RESEARCH_ONLY")
        self.assertEqual(set(o["validation"]),set(ep.MODEL_NAMES))
        self.assertIn(o["selected_on_validation"],o["test_metrics"])
        self.assertGreater(len(o["probabilities"]),40)
        for p in o["probabilities"]:
            self.assertAlmostEqual(sum(p["p_terminal_given_fill"].values()),1.)
            self.assertAlmostEqual(sum(p["p_terminal_unconditional"].values())+p["p_unfilled"],1.)
            z=list(p["p_reach_given_fill"].values())
            self.assertTrue(all(a>=b-1e-12 for a,b in zip(z,z[1:])))
            self.assertAlmostEqual(p["expected_net_usdt"],p["expected_positive_usdt"]-p["expected_loss_usdt"])
            self.assertGreater(p["expected_duration_given_fill_min"],0)

    def test_brier_reliability_and_cluster_ci(self):
        for scores in self.out["test_metrics"].values():
            self.assertTrue(0<=scores["mean_brier"]<=1)
            for head in ("fill","terminal","reach"):
                a=scores[head]
                self.assertEqual(a["n"],sum(a["class_counts"].values()))
                self.assertIsNotNone(a["brier_ci_day_blocks"])
                self.assertTrue(0<=a["brier_ci_day_blocks"][0]<=a["brier_ci_day_blocks"][1]<=1)
                self.assertEqual(sum(v["n"] for v in next(iter(a["reliability"].values()))),a["n"])
            self.assertEqual(len(scores["reach"]["milestone_brier"]),4)

    def test_model_numerical_failure_is_unknown(self):
        from unittest.mock import patch
        with patch.object(ep,"_fit",side_effect=FloatingPointError("fixture")):
            o=ep.evaluate(self.rows,SCOPE,self.cut)
        self.assertEqual(o["status"],"UNKNOWN")
        self.assertEqual(o["reason"],"model_numeric_failure")
        self.assertIsNone(o["probabilities"])

    def test_outcomes_in_holdout_cannot_reselect(self):
        altered=copy.deepcopy(self.rows)
        start=self.out["split"]["holdout_start_ms"]
        for r in altered:
            if r["candidate"]["decision_ms"]>=start:
                d=r["candidate"]["decision_ms"]
                l=r["label"]
                l.update(fill="EXPIRED",fill_ms=None,fill_known_ms=d+ep.TTL_MS,
                         terminal=None,terminal_ms=None,path_known_ms=None,max_r=None,
                         net_usdt=0.,cost_known_ms=d+ep.TTL_MS,complete_path=False)
                r["received_ms"]=d+ep.TTL_MS+1
        o=ep.evaluate(altered,SCOPE,self.cut)
        self.assertEqual(o["selected_on_validation"],self.out["selected_on_validation"])
        self.assertEqual(o["validation"],self.out["validation"])
        self.assertEqual(o["status"],"OOS_SPARSE_HOLDOUT")
        self.assertIsNone(o["probabilities"])
        self.assertIsNone(o["diagnostic_oos_predictions"])
        self.assertIsNone(o["expected_holdout_net_usdt"])
        self.assertEqual(o["test_metrics"]["empirical"]["terminal"]["n"],0)
        self.assertIsNone(o["test_metrics"]["empirical"]["mean_brier"])

if __name__=="__main__":
    unittest.main()
