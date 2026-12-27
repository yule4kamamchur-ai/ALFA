import unittest
import tempfile
import pathlib
import json
from decimal import Decimal as D
from dataclasses import replace
import alfa_alternative_ext_retro_audit as r

T=1_800_000_000_000

def cand(symbol="SOL_USDT",origin="ALTERNATIVE_BASE",order="MARKET",side=1,ts=T):
    e=D(100);s=e-side*D(5);p=e+side*D(10)
    # Native price quote; limit placement one tick away.
    bid,ask=(D(99),D(100)) if side==1 else (D(100),D(101))
    if order=="LIMIT":bid+=side*2;ask+=side*2
    return r.Candidate("a"*40,ts,symbol,origin,order,side,"SMC_FVG",e,s,p,D(1),bid,ask,ts,D(".0001"),
                       D(10),D(5),False,True,None)

def bar(o=100,h=102,l=99,c=100):return tuple(map(D,(o,h,l,c)))

class Replay(unittest.TestCase):
    def test_all12_both_origins_orders_sides(self):
        for s in r.SYMBOLS:
            for origin in r.ORIGINS:
                for order in r.ORDERS:
                    for side in (1,-1):
                        with self.subTest(symbol=s,origin=origin,order=order,side=side):
                            c=cand(s,origin,order,side)
                            if side==1:tp=bar(101,111,99,109)
                            else:tp=bar(99,101,89,91)
                            bars={T:tp} if order=="MARKET" else {T:bar(),T+r.M:tp}
                            if order=="LIMIT" and side==-1:bars[T]=bar(100,101,98,100)
                            z=r.replay(c,bars,4)
                            self.assertEqual(z["reason"],"TP_FIRST")
                            self.assertLess(z["net_r_model"],2)
                            self.assertLess(z["net_r_stress"],z["net_r_model"])
    def test_missing_no_future_inference(self):
        c=cand();z=r.replay(c,{T+r.M:bar(100,110,99,109)},4)
        self.assertEqual(z["reason"],"UNKNOWN_MISSING_M1")
        self.assertIsNone(z["net_r_model"])
    def test_same_bar_sl_first_conservative_both_sides(self):
        for side in (1,-1):
            c=cand(side=side)
            z=r.replay(c,{T:bar(100,112,88,100)},4)
            self.assertEqual(z["reason"],"SL_FIRST")
            self.assertLess(z["net_r_model"],-1)
    def test_limit_one_tick_and_ttl(self):
        c=cand(order="LIMIT")
        bars={T+i*r.M:bar(101,102,100,101) for i in range(15)}
        bars[T+15*r.M]=bar()
        z=r.replay(c,bars,4);self.assertEqual(z["reason"],"LIMIT_EXPIRED")
        self.assertFalse(z["filled"])
        bars[T+14*r.M]=bar(100,102,99,101);bars[T+15*r.M]=bar(100,111,99,110)
        self.assertEqual(r.replay(c,bars,4)["reason"],"TP_FIRST")
    def test_limit_short_exact_one_tick(self):
        c=cand(order="LIMIT",side=-1)
        bars={T+i*r.M:bar(99,100,98,99) for i in range(15)}
        self.assertFalse(r.replay(c,bars,4)["filled"])
        bars[T+14*r.M]=bar(100,101,98,100);bars[T+15*r.M]=bar(99,100,89,90)
        self.assertEqual(r.replay(c,bars,4)["reason"],"TP_FIRST")
    def test_partial_bar_censored(self):
        c=cand(order="LIMIT",ts=T+30_000)
        z=r.replay(c,{T:bar()},4);self.assertEqual(z["reason"],"UNKNOWN_PARTIAL_BAR");self.assertFalse(z["filled"])
        c=cand(ts=T+30_000)
        self.assertEqual(r.replay(c,{T:bar(100,110,99,105)},4)["reason"],"UNKNOWN_PARTIAL_BAR")
    def test_partial_expiry_bar_censored(self):
        c=cand(order="LIMIT",ts=T+30_000)
        bars={T+i*r.M:bar(101,102,100,101) for i in range(16)}
        bars[T+15*r.M]=bar()
        self.assertEqual(r.replay(c,bars,4)["reason"],"UNKNOWN_PARTIAL_BAR")
    def test_limit_fill_target_sequence_unknown(self):
        c=cand(order="LIMIT")
        out=r.replay(c,{T:bar(100,110,99,108)},4)
        self.assertEqual(out["reason"],"UNKNOWN_FILL_TARGET_ORDER")
        self.assertFalse(out["filled"])
        self.assertEqual(r.stats([(c,out)])["fill_unknown"],1)
        self.assertEqual(r.replay(c,{T:bar(100,110,95,105)},4)["reason"],"SL_FIRST")
    def test_gap_stop_worse_open(self):
        c=cand()
        z=r.replay(c,{T:bar(91,100,90,96)},4)
        self.assertEqual(z["exit_price"],"91")
    def test_timeout_prefix_invariance(self):
        c=cand()
        for h in r.HORIZONS:
            bars={T+i*r.M:bar() for i in range(h*60)}
            a=r.replay(c,bars,h)
            bars[T+h*60*r.M]=bar(100,112,90,100)
            self.assertEqual(a,r.replay(c,bars,h))
            self.assertEqual(a["reason"],"TIMEOUT")
    def test_partial_horizon_timeout_uses_last_closed_timestamp(self):
        c=cand(ts=T+30_000)
        bars={T+i*r.M:bar() for i in range(4*60+1)}
        a=r.replay(c,bars,4)
        self.assertEqual(a["reason"],"TIMEOUT")
        self.assertEqual(a["closed_ms"],T+4*3600_000)

    def test_simultaneous_realized_mdd_order_invariant(self):
        a=cand(symbol="LINK_USDT"); b=cand(symbol="SOL_USDT")
        x=r.result(a,"TP_FIRST",filled=True,opened=T,closed=T+r.M,exit_price=D(110))
        y=r.result(b,"SL_FIRST",filled=True,opened=T,closed=T+r.M,exit_price=D(95))
        self.assertGreater(x["net_r_model"]+y["net_r_model"],0)
        self.assertEqual(r.stats([(a,x),(b,y)])["mdd_r"],0)
        self.assertEqual(r.stats([(b,y),(a,x)])["mdd_r"],0)

    def test_unknown_quote_and_funding(self):
        c=replace(cand(),bid=None)
        self.assertEqual(r.replay(c,{T:bar()},4)["reason"],"UNKNOWN_QUOTE")
        c=replace(cand(),funding_rate=None)
        z=r.replay(c,{T:bar(100,111,99,110)},4)
        self.assertIsNotNone(z["net_r_model"]);self.assertIsNone(z["net_r_stress"])
    def test_risk_cap_upper_bound_not_funded(self):
        c=cand(origin="ALTERNATIVE_EXT")
        g=c.net_r(c.tp)[1];l=c.net_r(c.stop)[1]
        self.assertEqual(c.risk_cap_tp_upper_bound(),D("7.50")*g/(-l))
        self.assertFalse(c.funded_preview)
        self.assertIsNone(replace(c,tp=D(150)).risk_cap_tp_upper_bound())
        self.assertIsNone(replace(c,funding_rate=None).risk_cap_tp_upper_bound())

    def test_stats_do_not_convert_missing_to_zero(self):
        c=cand();z=r.replay(c,{},4);s=r.stats([(c,z)])
        self.assertEqual(s["unknown"],1)
        self.assertIsNone(s["net_r"]);self.assertIsNone(s["wr"]);self.assertIsNone(s["pf"]);self.assertIsNone(s["mdd_r"])

def state(origin="ALTERNATIVE_BASE"):
    return dict(updated_ts=T,instruments=[dict(symbol="SOL_USDT",tick=1,bid=99,ask=100,quote_ts=T,
       quote_valid=True,funding_rate=.0001,v168_best_potential=dict(primary_target_origin=origin,side=1,
       band="EXT_40",entry=100,stop=95,tp=110,order_type="MARKET",route="SMC_FVG",
       v171_entry=dict(known=T),net_tp_usd=10,planned_loss_usd=5),chart_candles_1m=[])])

class Archive(unittest.TestCase):
    def test_no_band_proxy_or_future_source(self):
        z=state(None);self.assertIsNone(r.from_state("a",z,z["instruments"][0]))
        z=state();z["instruments"][0]["v168_best_potential"]["v171_entry"]["known"]=T+1
        self.assertIsNone(r.from_state("a",z,z["instruments"][0]))
    def test_explicit_origin_no_native_event_borrow(self):
        z=state("ALTERNATIVE_EXT");row=z["instruments"][0];row["signal_id"]="OTHER_ACTIVE_TRADE"
        c=r.from_state("a",z,row);self.assertEqual(c.origin,"ALTERNATIVE_EXT")
        self.assertNotIn("OTHER_ACTIVE_TRADE",c.key)
        self.assertFalse(c.funded_preview)
    def test_preview_requires_exact_quantity_cost_reconciliation(self):
        z=state();row=z["instruments"][0];o=row["v168_best_potential"]
        o["tp"]=115
        c=r.from_state("a",z,row)
        o["net_tp_usd"]=float(c.net_r(c.tp)[1]*c.risk)
        o["planned_loss_usd"]=float(-c.net_r(c.stop)[1]*c.risk)
        o["primary_liquidation_proof"]=dict(symbol=c.symbol,side=c.side,
          entry=float(c.entry),initial_stop=float(c.stop),original_tp=float(c.tp),
          verified_ts=T,contracts=1.,contract_size=1.,selected_leverage=5,
          status="CONSERVATIVE_TIER_STRESS_PASS_PAPER")
        self.assertTrue(r.from_state("a",z,row).funded_preview)
        o["net_tp_usd"]+=.1
        self.assertFalse(r.from_state("a",z,row).funded_preview)

    def test_dedup_conflicting_bar_censors_and_blob_integrity(self):
        with tempfile.TemporaryDirectory() as p:
            root=pathlib.Path(p);rows=[]
            for i in range(2):
                z=state();z["updated_ts"]=T+i*r.M
                z["instruments"][0]["chart_candles_1m"]=[dict(t=T//1000-60,o=100,h=102+i,l=99,c=100)]
                raw=json.dumps(z).encode();sha=str(i)*40
                (root/(sha+".json")).write_bytes(raw);rows.append(dict(sha=sha,blob=r.git_blob(raw),epoch=(T+i*r.M)//1000,candidates=True))
            f=root/"manifest.json";f.write_text(json.dumps(dict(anchor="x",rows=rows)))
            cs,bars,c=r.load_archive(f,root)
            self.assertEqual(len(cs),1);self.assertEqual(c["raw_origins"]["ALTERNATIVE_BASE"],2)
            self.assertEqual(c["conflicts"]["SOL_USDT"],1);self.assertEqual(len(bars["SOL_USDT"]),0)
            bad=[dict(rows[0],epoch=rows[0]["epoch"]-1)]
            f.write_text(json.dumps(dict(anchor="x",rows=bad)))
            with self.assertRaisesRegex(ValueError,"timestamp"):
                r.load_archive(f,root)
            f.write_text(json.dumps(dict(anchor="x",rows=rows)))
            (root/(rows[0]["sha"]+".json")).write_bytes(b"bad")
            with self.assertRaises(ValueError):r.load_archive(f,root)
if __name__=="__main__":unittest.main()
