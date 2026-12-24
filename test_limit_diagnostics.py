import time
import unittest
from mexc_lifecycle import advance
from mexc_pending_priority import (
    MAX_EVAL_EVENTS,
    diagnostics_scope,
    UNKNOWN,
    cancel_record,
    capture_placement_snapshot,
    diagnostic_fields,
    record_eval_event,
    record_pending_observation,
    retrospective_post_cancel,
)


class LimitDiagnosticsPR1V3Tests(unittest.TestCase):
    def setUp(self):
        self.scope=diagnostics_scope(True);self.scope.__enter__()
    def tearDown(self):self.scope.__exit__(None,None,None)
    def test_placement_snapshot_and_no_static_freshness_guess(self):
        now=1_800_000_000
        active = {"side": 1, "entry": 42.00, "risk": 0.50, "tick": 0.01, "placed_ts": now, "expires_ts": now+900000}
        old_rec = diagnostic_fields(active, now+900000, "LIMIT_EXPIRED")
        self.assertEqual(old_rec["quote_at_placement"], UNKNOWN)
        self.assertEqual(old_rec["initial_distance_atr_m1"], UNKNOWN)
        self.assertEqual(old_rec["data_source"], UNKNOWN)
        self.assertEqual(old_rec["data_freshness"], UNKNOWN)
        self.assertEqual(old_rec["eval_events"], UNKNOWN)
        pick = {"side": 1, "ask": 42.20, "trail_atr_m5": 0.25}
        item = {
            "ask": 42.20, "quote_source": "MEXC_TICKER_V1", "analysis_fresh": True, "quote_valid": True, "quote_ts": now-100,
            "candles_1m": [{"t": now//1000+i*60, "o":42.2,"h": 42.25, "l": 42.15, "c": 42.20} for i in range(-15, 0)],
        }
        capture_placement_snapshot(active, pick, item, now)
        capture_placement_snapshot(active, pick, {**item,'ask':43.0},now+1)
        rec = diagnostic_fields(active, now+900000, "LIMIT_EXPIRED")
        self.assertEqual(rec["quote_at_placement"], 42.20)
        self.assertEqual(rec["quote_ts_at_placement"],now-100)
        self.assertEqual(rec["initial_distance_atr_m1"], 2.0)
        self.assertEqual(rec["initial_distance_atr_m5"], 0.8)
        self.assertEqual(rec["data_source"], "MEXC_TICKER_V1")
        self.assertEqual(rec["data_freshness"], "FRESH")
        self.assertEqual(rec["eval_events"][0]["step"], "PLACED")
        self.assertEqual(rec["eval_events"][0]["ts"], now)
        self.assertEqual(rec["eval_events"][0]["observed_at_ms"], now)

    def test_timestamped_eval_events_prove_order_and_are_bounded(self):
        active = {
            "symbol": "LTC_USDT", "side": 1, "entry": 42.00, "stop": 41.50, "tp": 43.20,
            "risk": 0.50, "tick": 0.01, "phase": "PENDING_LIMIT", "placed_ts": 0,
            "expires_ts": 900000, "processed_until_ts": 0, "alpha_limit_strict": True,
            "quality": "OBSERVED_M1",
        }
        item = {
            "bid": 42.20, "ask": 42.21,
            "candles_1m": [
                {"t": 60, "o": 42.20, "h": 42.25, "l": 42.08, "c": 42.15},
                {"t": 900, "o": 42.15, "h": 42.16, "l": 41.90, "c": 41.95},
            ],
        }
        record_eval_event(active, "PLACED", 0)
        res = advance(active, item, 960000, round_price=lambda x: x, legacy_cursor=0)
        self.assertEqual(res["reason"], "LIMIT_EXPIRED")
        self.assertAlmostEqual(active["closest_price"], 42.08)
        rec = cancel_record(active, 960000, "LIMIT_EXPIRED")
        self.assertEqual([e["step"] for e in rec["eval_events"]], ["PLACED", "ADVANCE_EXPIRED", "CANCEL:LIMIT_EXPIRED"])
        for i in range(25):
            record_eval_event(active, f"S{i}", i)
        self.assertEqual(len(active["eval_events"]), MAX_EVAL_EVENTS)

    def test_retrospective_post_cancel_isolated_and_non_mutating(self):
        rec = {"side": 1, "entry": 42.00, "sl": 41.50, "tp": 43.20, "tick": 0.01, "ts": 900_000}
        snap = dict(rec)
        bars = [
            {"t": 840, "o":42.1,"h": 42.50, "l": 41.90, "c": 42.10},
            {"t": 960, "o":42.1,"h": 42.15, "l": 41.98, "c": 42.05},
            {"t": 1020, "o":42.1,"h": 43.25, "l": 42.05, "c": 43.20},
        ]
        out = retrospective_post_cancel(rec, bars, horizon_min=3)
        self.assertEqual(rec, snap)
        self.assertEqual(out["status"], "PRICE_PATH_PROXY_NOT_EXECUTION")
        self.assertEqual(out["first_post_cancel_1t_ts"], 960_000)
        self.assertEqual(out["post_cancel_outcome"], "TP_FIRST")
        self.assertEqual(retrospective_post_cancel(rec,bars[2:],horizon_min=3)["status"],UNKNOWN)
        amb=[dict(x) for x in bars];amb[1]["l"]=41.4;amb[1]["h"]=43.3
        self.assertEqual(retrospective_post_cancel(rec,amb,horizon_min=3)["post_cancel_outcome"],"AMBIGUOUS")

    def test_causal_unknown_and_native_sizing_fields(self):
        now=1_800_000_000
        a=dict(side=1,entry=42.,stop=41.5,tp=43.2,risk=.5,tick=.01,placed_ts=now,expires_ts=now+60000,
          sizing={'v168_reserved_margin_usd':75.,'v168_leverage':6,'portfolio_reserved_risk_usd':7.4},v171_entry={'kind':'ORIGIN_MID'})
        pick={'side':1,'reference':42.5}
        capture_placement_snapshot(a,pick,{'ask':42.5,'quote_valid':True,'analysis_fresh':True,'quote_ts':now+1},now)
        d=diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')
        self.assertEqual(d['quote_at_placement'],UNKNOWN)
        self.assertEqual(d['initial_distance_atr_m1'],UNKNOWN)
        self.assertEqual(d['margin_usd'],75.)
        self.assertEqual(d['leverage'],6.)
        self.assertEqual(d['selected_entry_type'],'ORIGIN_MID')
        unknown=diagnostic_fields({'v177_two_step_limit':True,'limit_ttl_min':15},now,'LIMIT_EXPIRED')
        self.assertEqual(unknown['selected_entry_type'],UNKNOWN)
        self.assertEqual(unknown['ttl_seconds'],UNKNOWN)
        self.assertEqual(unknown['nominal_ttl_seconds'],900)

    def test_nonprimary_scope_off_does_not_mutate_or_add_record(self):
        import copy
        a=dict(side=1,entry=42.,risk=.5,tick=.01,placed_ts=0,expires_ts=60000)
        before=copy.deepcopy(a)
        with diagnostics_scope(False):
            capture_placement_snapshot(a,{},None,0)
            record_eval_event(a,'PLACED',0)
            record_pending_observation(a,60000,42.2,42.05,tick=.01,bar_start=0)
            r=cancel_record(a,60000,'LIMIT_EXPIRED')
        self.assertEqual(a,before)
        self.assertNotIn('eval_events',r)
        self.assertNotIn('cancel_reason',r)

    def test_stale_placement_and_pre_reprice_quote_stay_unknown(self):
        now=1_800_000_000
        a=dict(side=1,entry=42.,risk=.5,tick=.01,placed_ts=now,expires_ts=now+60000)
        stale={'ask':42.2,'quote_ts':now-60001,'quote_valid':True,'analysis_fresh':True,
               'candles_1m':[{'t':now//1000-600+i*60,'o':42.1,'h':42.2,'l':42.,'c':42.1} for i in range(-15,0)]}
        capture_placement_snapshot(a,{},stale,now)
        d=diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')
        self.assertEqual(d['quote_at_placement'],UNKNOWN)
        self.assertNotIn('placed_atr_m1',a)
        a.update(v177_repriced_ts=now+30000,last_quote=42.2,last_quote_ts=now+20000,risk=1.)
        self.assertEqual(diagnostic_fields(a,now+60000,'LIMIT_EXPIRED')['last_observed_distance_ticks'],UNKNOWN)

    def test_no_bar_expiry_persists_native_scanner_record(self):
        import mexc_multi_scanner as scanner
        now=1_800_000_000
        active=dict(symbol='LTC_USDT',side=1,entry=42.,stop=41.5,tp=43.2,risk=.5,tick=.01,phase='PENDING_LIMIT',
                    placed_ts=now-60000,expires_ts=now,processed_until_ts=now-60000,
                    alpha_limit_strict=True,quality='OBSERVED_M1',signal_id='TEST',model_schema=scanner.MODEL_SCHEMA)
        record_eval_event(active,'PLACED',now-60000,now-60000)
        memory={'oil_active':active,'_v167_slots':['oil']}
        state={'instruments':[{'symbol':'LTC_USDT','candles_1m':[],'quote_valid':False,'bid':42.2,'ask':42.21}]}
        scanner._advance_single_slot('oil','oil',state,memory,now_ms=now,advance_only=True)
        row=memory['oil_unfilled'][0]
        self.assertEqual(row['reason'],'LIMIT_EXPIRED')
        self.assertEqual(row['ts'],now)
        self.assertEqual(row['cancel_reason'],'LIMIT_EXPIRED')
        self.assertEqual([x['step'] for x in row['eval_events']],['PLACED','ADVANCE_EXPIRED','CANCEL:LIMIT_EXPIRED'])
        self.assertIsNone(memory['oil_active'])

    def test_overhead_under_100ms_per_1000(self):
        active = {"side": 1, "entry": 42.0, "risk": 0.5, "tick": 0.01, "placed_ts": 0, "expires_ts": 900000}
        t0 = time.perf_counter()
        for i in range(1000):
            record_pending_observation(active, 60000, 42.2, 42.05, tick=0.01,bar_start=0)
            diagnostic_fields(active, 900000, "LIMIT_EXPIRED")
        self.assertLess((time.perf_counter() - t0) * 1000.0, 100.0)


if __name__ == "__main__":
    unittest.main()
