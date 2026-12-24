import copy
import unittest
from unittest.mock import patch

import alfa_paper_entry_guards_cat_a as cat_a
import mexc_profit_v168 as p


def _complete_cost_model(ef=0.0002, xf=0.0002, es=0.0001, xs=0.0001, sp=0.0002, fr=0.0001):
    return {
        "entry_fee_rate": ef,
        "exit_fee_rate": xf,
        "entry_slip_rate": es,
        "exit_slip_rate": xs,
        "spread_cost_rate": sp,
        "funding_rate": fr,
    }


class _DummyScanner:
    def __init__(self):
        self.calls = 0

    def _slot_group(self, cluster):
        return "ALT"

    def _advance_single_slot(self, k, group, payload, book, now_ms=0, budget=None, **kw):
        self.calls += 1
        inst = payload["instruments"][0]
        book[k + "_active"] = {
            "symbol": inst["symbol"],
            "phase": inst.get("order_type", "MARKET"),
            "opened_ts": now_ms,
            "entry": inst["entry"],
            "stop": inst["stop"],
            "tp": inst["tp"],
        }


class CatAEntryGuardsTests(unittest.TestCase):
    def test_blocks_ltc_like_neutral_htf_and_break_only(self):
        ltc = {
            "symbol": "LTC_USDT",
            "side": -1,
            "order_type": "MARKET",
            "entry": 41.24,
            "initial_stop": 42.40,
            "tp": 39.08,
            "cost_model": _complete_cost_model(),
            "context": {
                "htf_state": "TRANSITION",
                "relative": "ALIGNED",
                "local_move_atr": 1.1,
                "alt_trend_v1": {"h1_side": 0, "m15_side": 0, "confirmation": "BREAK_ONLY"},
            },
        }
        res = cat_a.evaluate_entry_cat_a(ltc)
        self.assertFalse(res["allowed"])
        self.assertEqual(res["order_type"], "MARKET")
        self.assertIn("CAT_A_HTF_NEUTRAL_BOTH_ZERO", res["triggered_guards"])
        self.assertIn("CAT_A_BREAK_ONLY_IN_TRANSITION", res["triggered_guards"])
        self.assertFalse(res["exit_logic_modified"])
        self.assertFalse(res["risk_rules_modified"])

    def test_relative_opposed_is_separate_opt_in_toggle(self):
        sui = {
            "symbol": "SUI_USDT",
            "side": 1,
            "order_type": "LIMIT",
            "entry": 0.5545,
            "initial_stop": 0.5467,
            "tp": 0.5730,
            "cost_model": _complete_cost_model(),
            "context": {
                "htf_state": "FLAT",
                "relative": "OPPOSED",
                "local_move_atr": 0.9,
                "alt_trend_v1": {"h1_side": 1, "m15_side": 1, "confirmation": "NONE"},
            },
        }
        # Default OFF: relative opposed does NOT trigger
        res_off = cat_a.evaluate_entry_cat_a(sui)
        self.assertFalse(res_off["relative_opposed_enabled"])
        self.assertNotIn("CAT_A_RELATIVE_OPPOSED_UNCONFIRMED", res_off["triggered_guards"])
        # Opt-in ON: triggers explicitly
        res_on = cat_a.evaluate_entry_cat_a(sui, cfg=cat_a.CatAGuardConfig(enable_relative_opposed_guard=True))
        self.assertTrue(res_on["relative_opposed_enabled"])
        self.assertIn("CAT_A_RELATIVE_OPPOSED_UNCONFIRMED", res_on["triggered_guards"])

    def test_blocks_exhausted_impulse_stale_quote_and_low_net_rr_193(self):
        cand = {
            "symbol": "SOL_USDT",
            "side": -1,
            "order_type": "MARKET",
            "entry": 100.0,
            "initial_stop": 102.0,
            "tp": 96.3,  # gross_rr = 1.85 < 1.93
            "quote_ts": 1_000,
            "cost_model": _complete_cost_model(),
            "context": {
                "htf_state": "BEAR",
                "local_move_atr": 3.0,
                "alt_trend_v1": {"h1_side": -1, "m15_side": -1, "confirmation": "RETEST"},
            },
        }
        res = cat_a.evaluate_entry_cat_a(cand, now_ts=200_000)
        self.assertEqual(res["min_net_rr"], 1.93)
        self.assertFalse(res["allowed"])
        self.assertIn("CAT_A_STALE_QUOTE", res["triggered_guards"])
        self.assertIn("CAT_A_LOW_NET_RR", res["triggered_guards"])
        self.assertIn("CAT_A_EXHAUSTED_IMPULSE", res["triggered_guards"])

    def test_incomplete_cost_model_never_marked_observed_source_cost(self):
        # Only 1 of 6 cost components provided -> MUST NOT be OBSERVED_SOURCE_COST
        partial = {
            "symbol": "ETH_USDT",
            "side": 1,
            "entry": 2000.0,
            "initial_stop": 1960.0,
            "tp": 2090.0,
            "cost_model": {"entry_fee_rate": 0.0002},
        }
        rr_est = cat_a.compute_net_rr(partial)
        self.assertNotEqual(rr_est["cost_source"], "OBSERVED_SOURCE_COST")
        self.assertEqual(rr_est["cost_source"], "ESTIMATE_UNCONFIRMED")
        self.assertFalse(rr_est["cost_complete"])
        self.assertIn("exit_fee_rate", rr_est["missing_cost_components"])
        self.assertIn("funding_rate", rr_est["missing_cost_components"])
        self.assertEqual(rr_est["cost_components"]["spread_cost_rate"], "UNKNOWN")

        # Strict mode with incomplete data -> UNKNOWN and net_rr None
        rr_strict = cat_a.compute_net_rr(partial, strict_no_fallback=True)
        self.assertEqual(rr_strict["cost_source"], "UNKNOWN")
        self.assertIsNone(rr_strict["net_rr"])

        # All 6 components present -> OBSERVED_SOURCE_COST
        complete = {**partial, "cost_model": _complete_cost_model()}
        rr_ok = cat_a.compute_net_rr(complete)
        self.assertEqual(rr_ok["cost_source"], "OBSERVED_SOURCE_COST")
        self.assertTrue(rr_ok["cost_complete"])
        self.assertEqual(rr_ok["missing_cost_components"], [])

    @patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'})
    def test_real_paper_admit_ranked_blocks_market_and_limit_and_duplicates(self):
        sc = _DummyScanner()
        now = 1_797_940_000_000  # daytime Europe/Kyiv
        book = {"consumed_signals": {}, "deposit_usdt": 100.0}
        diag = {"LTC_USDT": {"entry_routes": {}, "rejections": []}, "SUI_USDT": {"entry_routes": {}, "rejections": []}}
        cap = {"risk_usd": 9.0, "notional_usd": 500.0, "deposit_usdt": 100.0}

        weak_market = {
            "symbol": "LTC_USDT",
            "cluster": "ALT",
            "signal_id": "SIG_MKT_1",
            "side": -1,
            "order_type": "MARKET",
            "entry": 41.24,
            "stop": 42.40,
            "tp": 39.20,
            "rr": 1.76,
            "v167_route": "ST_M15_CONTROL",
            "v167_expected": {"expected_usd": 2.0, "eligible": True},
            "context": {"htf_state": "TRANSITION", "alt_trend_v1": {"h1_side": 0, "m15_side": 0, "confirmation": "BREAK_ONLY"}},
        }
        weak_limit = {
            "symbol": "SUI_USDT",
            "cluster": "ALT",
            "signal_id": "SIG_LMT_1",
            "side": 1,
            "order_type": "LIMIT",
            "entry": 1.0,
            "stop": 0.98,
            "tp": 1.032,
            "rr": 1.60,  # gross_rr = 1.6 < 1.93
            "v167_route": "SMC_FVG",
            "v167_expected": {"expected_usd": 2.0, "eligible": True},
            "context": {"htf_state": "BULL", "local_move_atr": 2.5, "alt_trend_v1": {"h1_side": 1, "m15_side": 1, "confirmation": "RETEST"}},
        }
        fake_sizing = {"v168_net_tp_usd": 3.5, "portfolio_reserved_risk_usd": 2.2, "risk_usd": 2.2}
        with patch.object(p, "is_quiet_hours", return_value=False), \
             patch.object(p, "budget", return_value=cap), \
             patch.object(p, "risk_slots", return_value={"free_slots": 2, "unprotected_count": 0}), \
             patch.object(p, "size", return_value=copy.deepcopy(fake_sizing)):
            sel = p.admit_ranked(sc, book, [weak_market, weak_limit], now, diag, {})
            self.assertEqual(sel, [])
            self.assertEqual(sc.calls, 0)
            self.assertNotIn("ltc_usdt_active", book)
            self.assertNotIn("sui_usdt_active", book)
            self.assertEqual(len(book["cat_a_rejections"]), 2)

            # Duplicate signal_id is blocked even with strong RR & aligned HTF
            dup_book = {"consumed_signals": {"SIG_DUP": now}, "deposit_usdt": 100.0}
            dup_diag = {"BTC_USDT": {"entry_routes": {}, "rejections": []}}
            dup_cand = {
                "symbol": "BTC_USDT",
                "cluster": "BTC",
                "signal_id": "SIG_DUP",
                "side": 1,
                "order_type": "MARKET",
                "entry": 100.0,
                "stop": 98.0,
                "tp": 105.0,
                "rr": 2.50,
                "v167_route": "ST_M15_CONTROL",
                "context": {"htf_state": "BULL", "alt_trend_v1": {"h1_side": 1, "m15_side": 1, "confirmation": "RETEST"}},
            }
            sel_dup = p.admit_ranked(sc, dup_book, [dup_cand], now, dup_diag, {})
            self.assertEqual(sel_dup, [])
            self.assertEqual(sc.calls, 0)
            self.assertEqual(dup_diag["BTC_USDT"]["entry_routes"]["ST_M15_CONTROL"], "CAT_A_DUPLICATE_SIGNAL")

    @patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'})
    def test_real_paper_admit_market_replacement_blocks_weak_and_keeps_limit(self):
        sc = _DummyScanner()
        now = 1_797_940_000_000
        cap = {"risk_usd": 9.0, "notional_usd": 500.0, "deposit_usdt": 100.0}
        pending = {"symbol": "LINK_USDT", "phase": "PENDING_LIMIT", "opened_ts": None, "entry": 10.0}
        book = {p.slot("LINK_USDT") + "_active": pending, "consumed_signals": {}}
        weak_pick = {
            "symbol": "LTC_USDT",
            "cluster": "ALT",
            "side": -1,
            "order_type": "MARKET",
            "entry": 41.24,
            "stop": 42.40,
            "tp": 39.20,
            "rr": 1.76,
            "v167_route": "ST_M15_CONTROL",
            "context": {"htf_state": "TRANSITION", "alt_trend_v1": {"h1_side": 0, "m15_side": 0, "confirmation": "BREAK_ONLY"}},
        }
        with patch.object(p, "is_quiet_hours", return_value=False):
            rec = p.admit_market_replacement(sc, book, pending, weak_pick, now, cap)
            self.assertIsNone(rec)
            self.assertEqual(sc.calls, 0)
            self.assertIs(book[p.slot("LINK_USDT") + "_active"], pending)

    def test_allows_clean_aligned_setup_and_computes_split_ablation(self):
        good = {
            "symbol": "LINK_USDT",
            "side": -1,
            "order_type": "LIMIT",
            "entry": 10.0,
            "initial_stop": 10.2,
            "tp": 9.52,  # gross_rr = 2.4 -> net_rr > 1.93
            "net_r": 1.8,
            "cost_model": _complete_cost_model(),
            "context": {
                "htf_state": "BEAR",
                "relative": "OPPOSED",
                "local_move_atr": 0.9,
                "alt_trend_v1": {"h1_side": -1, "m15_side": -1, "confirmation": "RETEST"},
            },
        }
        bad = {
            "symbol": "LTC_USDT",
            "side": -1,
            "order_type": "MARKET",
            "entry": 41.24,
            "initial_stop": 42.40,
            "tp": 39.08,
            "net_r": -1.04,
            "cost_model": _complete_cost_model(),
            "context": {
                "htf_state": "TRANSITION",
                "local_move_atr": 2.9,
                "alt_trend_v1": {"h1_side": 0, "m15_side": 0, "confirmation": "BREAK_ONLY"},
            },
        }
        res_good = cat_a.evaluate_entry_cat_a(good)
        self.assertTrue(res_good["allowed"])
        self.assertEqual(res_good["order_type"], "LIMIT")
        ab = cat_a.evaluate_ablation([good, bad])
        self.assertEqual(ab["baseline"]["n"], 2)
        self.assertEqual(ab["combined_core_without_relative_opposed"]["n"], 1)
        self.assertEqual(ab["combined_core_without_relative_opposed"]["net_r"], 1.8)
        self.assertIn("combined_with_relative_opposed", ab)
        self.assertGreater(ab["per_guard"]["enable_exhausted_impulse_guard"]["delta_net_r"], 0)


if __name__ == "__main__":
    unittest.main()

class CatAReleaseRegression(unittest.TestCase):
    def pick(self, **fields):
        return {'symbol':'LINK_USDT','side':1,'order_type':'LIMIT','entry':100.,'stop':99.,
                'tp':103.,'signal_id':'event-1','signal_event_key':'source-1','v167_route':'R',
                'cost_model':dict.fromkeys(cat_a.COST_COMPONENT_KEYS,0.),**fields}

    def test_fails_closed_on_unset_invalid_or_false_flag(self):
        for v in [None,'','no','unexpected','false']:
            with self.subTest(v=v), patch.dict('os.environ',{} if v is None else {'ALFA_PAPER_CAT_A_GUARDS':v},clear=True):
                self.assertFalse(cat_a.guards_enabled())

    def test_unrounded_rr_floor(self):
        r=cat_a.evaluate_entry_cat_a(self.pick(tp=101.92996))
        self.assertEqual(r['rr_audit']['net_rr'],1.93)
        self.assertIn('CAT_A_LOW_NET_RR',r['triggered_guards'])

    def test_flag_on_primary_only_and_no_shadow_audit(self):
        book={}
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'}), patch.object(p.independent_shadow,'current_policy',return_value='C'):
            self.assertEqual(p._cat_a_admit_check(book,self.pick(tp=101.),1000),(True,None))
            self.assertEqual(book,{})

    def test_multi_trigger_counters_atr_and_rejection_idempotent(self):
        x=self.pick(tp=101.,context={'htf_state':'TRANSITION','alt_trend_v1':dict(h1_side=0,m15_side=0,confirmation='BREAK_ONLY')})
        bk={}
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'}):
            for n in range(211):
                for repeat in range(2):p._cat_a_admit_check(bk,x,1000+n)
            p._cat_a_admit_check(bk,self.pick(context={'local_move_atr':0.}),1211)
            p._cat_a_admit_check(bk,self.pick(context={'local_move_atr':2.5}),1212)
        s=bk['cat_a_counts']
        self.assertEqual((s['gate_pass'],s['gate_reject'],s['atr_unknown'],s['atr_known']),(1,212,211,2))
        self.assertEqual(s['by_reason']['CAT_A_LOW_NET_RR'],0)
        self.assertEqual(s['by_reason']['CAT_A_HTF_NEUTRAL_BOTH_ZERO'],211)
        self.assertEqual(s['by_reason']['CAT_A_BREAK_ONLY_IN_TRANSITION'],211)
        self.assertEqual(s['by_reason']['CAT_A_EXHAUSTED_IMPULSE'],1)
        self.assertEqual(len(bk['cat_a_rejections']),200)
        self.assertEqual(bk['cat_a_rejections'][-1]['signal_event_key'],'source-1')

    def test_native_estimates_used_but_never_claimed_as_observed(self):
        candidate=self.pick(cost_model=None,**dict.fromkeys(cat_a.COST_COMPONENT_KEYS,0.0005))
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'}):
            _,r=p._cat_a_admit_check({},candidate,123)
        self.assertEqual(r['rr_audit']['cost_source'],'NATIVE_PLAN_ESTIMATE')
        self.assertFalse(r['rr_audit']['cost_complete'])
        self.assertAlmostEqual(r['rr_audit']['cost_frac'],0.003)

    def test_unknown_atr_is_distinct_from_valid_zero(self):
        for value,expected in [(None,'UNKNOWN'),(float('nan'),'UNKNOWN'),(0.,'KNOWN')]:
            r=cat_a.evaluate_entry_cat_a(self.pick(context={'local_move_atr':value}))
            self.assertEqual(r['atr_status'],expected)


    def test_invalid_activation_tuple_blocks_new_only(self):
        for rr,rel in [('1.92','false'),('nan','false'),('1.93','false'),('disabled','true'),('','false')]:
            with self.subTest(rr=rr,rel=rel), patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':rr,'ALFA_CAT_A_RELATIVE_OPPOSED':rel}):
                b={'untouched_open':{'entry':88,'tp':90,'stop':87}}
                allowed,res=p._cat_a_admit_check(b,self.pick(),123)
                self.assertFalse(allowed); self.assertEqual(res['primary_reason'],'CAT_A_CONFIGURATION_HOLD')
                self.assertEqual(b['untouched_open'],{'entry':88,'tp':90,'stop':87})

    def test_primary_preserves_legacy_counts_but_no_new_fixed_min_rr(self):
        b={'cat_a_counts':{'gate_pass':0,'gate_reject':0,'atr_known':0,'atr_unknown':0,'by_reason':{'CAT_A_LOW_NET_RR':158}}}
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}):
            ok,r=p._cat_a_admit_check(b,self.pick(tp=101.50),1000)
        self.assertTrue(ok);self.assertIsNone(r['min_net_rr'])
        self.assertNotIn('CAT_A_LOW_NET_RR',r['triggered_guards'])
        self.assertEqual(b['cat_a_counts']['by_reason']['CAT_A_LOW_NET_RR'],158)

    def test_nonprimary_target10_legacy_rr_setting_is_not_removed(self):
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_PAPER_TARGET10':'true','ALFA_CAT_A_MIN_NET_RR':'1.93','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}):
            ok,r=p._cat_a_admit_check({},self.pick(tp=101.50),1000)
        self.assertFalse(ok);self.assertEqual(r['min_net_rr'],1.93)
        self.assertIn('CAT_A_LOW_NET_RR',r['triggered_guards'])

    def test_native_invalid_wave_zero_and_consumed_event_key(self):
        x=self.pick(context={'local_move_atr':0.})
        diag={x['symbol']:{'cat_a_source':{'atr_valid':False,'quote_ts':100}}}
        with patch.dict('os.environ',{'ALFA_PAPER_CAT_A_GUARDS':'true'}):
            ok,r=p._cat_a_admit_check({},x,100,diag)
            self.assertTrue(ok);self.assertEqual(r['atr_status'],'UNKNOWN')
            b={'consumed_signals':{'source-1':99}}
            ok,r=p._cat_a_admit_check(b,x,100,diag)
            self.assertFalse(ok);self.assertEqual(r['primary_reason'],'CAT_A_DUPLICATE_SIGNAL')
