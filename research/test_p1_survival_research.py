"""Mechanics only, not profitability or execution evidence."""
from copy import deepcopy
import unittest

from research.p1_survival_research import observe, first_observations
from research.p1_thesis import thesis
from research.p1_clock import clock

START = 900000
M = 60000
F = 300000


def aggregate(rows, width):
    out = []
    for i in range(0, len(rows), width):
        part = rows[i:i+width]
        if len(part) != width:
            break
        b = dict(t=part[0]["t"], o=part[0]["o"], c=part[-1]["c"],
                 h=max(x["h"] for x in part), l=min(x["l"] for x in part),
                 symbol="X_USDT")
        b["received_ms"] = b["t"] * 1000 + width * M
        out.append(b)
    return out


def fixture(side=1, reclaim_early=False, volatile=False):
    transform = lambda x: x if side == 1 else 20-x
    p = dict(symbol="X_USDT", phase="OPEN", signal_id="example", side=side,
             placed_ts=START-1000, opened_ts=START, entry=10., tick=.1,
             initial_stop=transform(9.), v167_route="SMC_FVG",
             v1686_zone=dict(side=side, low=min(10., transform(10.3)),
                             high=max(10., transform(10.3)), known=START-1000))
    end_closes = [10.4, 10.2, 9.8, 9.7, 10.0 if reclaim_early else 9.6, 9.5, 10.0]
    if volatile:
        end_closes = [9.9, 9.7, 9.8, 9.6, 9.5, 9.4, 10.0]
    rows = []
    prev = 10.
    for j, end in enumerate(end_closes):
        first = prev
        for k in range(5):
            raw = first + (end-first)*(k+1)/5
            if volatile and j < 3 and k < 4:
                raw = 10.2 if j == 0 and k == 0 else (9.1 if k % 2 == 0 else 9.9)
            high, low = max(prev, raw), min(prev, raw)
            if j == 3 and k == 0:
                high = max(high, 10.1)  # subsequent actual touch of origin
            o, c, h, l = transform(prev), transform(raw), transform(high), transform(low)
            ts = START + len(rows)*M
            rows.append(dict(t=ts//1000, o=o, h=max(h,l), l=min(h,l), c=c,
                             received_ms=ts+M, symbol="X_USDT"))
            prev = raw
    return p, rows, aggregate(rows,5), aggregate(rows,15)


class SurvivalResearchTest(unittest.TestCase):
    def assess(self, data, n, **kw):
        p, one, five, fifteen = data
        return observe(p, one, five, fifteen, START+n*M, series_symbol="X_USDT",
                       enabled=True, **kw)

    def test_off_requires_literal_bool(self):
        p, one, five, fifteen = fixture()
        for knob in (False, None, 1, "true", [], {}):
            self.assertEqual(observe(p,one,five,fifteen,START+20*M,
                                    series_symbol="X_USDT",enabled=knob)["status"], "OFF")

    def test_wait_full_post_fill_m15(self):
        r = self.assess(fixture(), 14)
        self.assertEqual(r["status"],"WAIT")
        self.assertTrue(all(x is False for x in r["hypothetical_flags"].values()))

    def test_break_by_itself_is_not_confirmation(self):
        r = self.assess(fixture(), 15)
        self.assertEqual(r["structural_state"],"AT_RISK")
        self.assertFalse(r["hypothetical_flags"]["C"])

    def test_long_short_native_c_then_d_e_g(self):
        for side in (1,-1):
            d = fixture(side)
            for n in (15,20,25,30,35):
                r = self.assess(d,n)
                p,one,five,fifteen = d
                s = thesis(p,five,fifteen,START+n*M)
                self.assertEqual(r["hypothetical_flags"]["C"],s["state"]=="INVALIDATED")
                self.assertEqual(r["hypothetical_flags"]["D"],n==25)
                self.assertEqual(r["hypothetical_flags"]["G"],n==30)
                self.assertFalse(r["auto_exit"])
                if n==20:
                    self.assertTrue(r["hypothetical_flags"]["E"])

    def test_f_uses_native_clock_review(self):
        d = fixture(volatile=True)
        p,one,five,fifteen = d
        r = self.assess(d,20)
        v = clock(p,one,START+20*M)
        self.assertTrue(v["review"])
        self.assertTrue(r["hypothetical_flags"]["F"])
        self.assertEqual(r["clock_review"],v["review"])

    def test_reclaim_cancels_d_and_g(self):
        d=fixture(reclaim_early=True)
        self.assertTrue(self.assess(d,20)["hypothetical_flags"]["C"])
        r=self.assess(d,25)
        self.assertFalse(r["hypothetical_flags"]["C"])
        self.assertFalse(r["hypothetical_flags"]["D"])
        self.assertFalse(self.assess(d,30)["hypothetical_flags"]["G"])

    def test_missed_clock_not_backdated(self):
        p,one,five,fifteen=fixture()
        r=first_observations(p,one,five,fifteen,[START+15*M,START+31*M],
                             series_symbol="X_USDT",enabled=True)
        self.assertIsNone(r["first_known"]["D"])
        self.assertEqual(r["first_known"]["C"]["observed_at_ms"],START+31*M)
        self.assertEqual(r["first_known"]["G"]["observed_at_ms"],START+31*M)

    def test_prefix_physical_and_future_malformed(self):
        d=fixture()
        p,one,five,fifteen=d
        cutoff=START+20*M
        expect=self.assess(d,20)
        # Future malformed OHLC with valid future opening clock is irrelevant.
        extra=dict(t=(START+60*M)//1000, o="malformed", received_ms="bad")
        d2=(p,one+[extra],five+[extra],fifteen+[extra])
        self.assertEqual(self.assess(d2,20),expect)
        sliced=tuple([x for x in rows if x["t"]*1000+step<=cutoff]
                     for rows,step in ((one,M),(five,F),(fifteen,3*F)))
        self.assertEqual(self.assess((p,*sliced),20),expect)

    def test_late_witness_ignored_before_known(self):
        d=fixture()
        p,one,five,fifteen=d
        # A late duplicate past opening arrives after asof; exclude before OHLC.
        late=dict(one[0], received_ms=START+40*M, h="not yet known")
        self.assertEqual(self.assess((p,one+[late],five,fifteen),20),self.assess(d,20))

    def test_missing_receipt_strict_fail_or_explicit_archive(self):
        d=fixture()
        p,one,five,fifteen=d
        stripped=tuple([{k:v for k,v in b.items() if k!="received_ms"} for b in rows]
                       for rows in (one,five,fifteen))
        self.assertEqual(self.assess((p,*stripped),20)["reason"],"BAR_RECEIPT")
        r=self.assess((p,*stripped),20,source_mode="ARCHIVE_CLOSE")
        self.assertEqual(r["source_mode"],"ARCHIVE_CLOSE")
        self.assertTrue(r["hypothetical_flags"]["C"])

    def test_unknown_before_flag_is_not_first_proof(self):
        p,one,five,fifteen=deepcopy(fixture())
        one[14]["received_ms"]=START+16*M
        r=first_observations(p,one,five,fifteen,[START+15*M,START+20*M],
                             series_symbol="X_USDT",enabled=True)
        self.assertEqual(r["unknown_count"],1)
        self.assertEqual(r["first_known"]["C"]["coverage"],"FIRST_KNOWN_AFTER_UNKNOWN")

    def test_unknown_clock_or_symbol_or_duplicates(self):
        p,one,five,fifteen=fixture()
        bad=observe(p,one,five,fifteen,START+20*M,series_symbol="Y",enabled=True)
        self.assertEqual(bad["status"],"UNKNOWN")
        for rows in (one+[one[0]], [dict(one[0],symbol="Y")]+one[1:],
                     [dict(one[0],t=True)]+one[1:]):
            self.assertEqual(self.assess((p,rows,five,fifteen),20)["status"],"UNKNOWN")

    def test_gaps_or_aggregate_conflict_fail_closed(self):
        p,one,five,fifteen=fixture()
        self.assertEqual(self.assess((p,one[1:],five,fifteen),20)["status"],"UNKNOWN")
        self.assertEqual(self.assess((p,one,five[1:],fifteen),20)["status"],"UNKNOWN")
        revised=deepcopy(five)
        revised[3]["h"]+=.2
        self.assertEqual(self.assess((p,one,revised,fifteen),20)["reason"],"TIMEFRAME_OHLC_CONFLICT")

    def test_no_mutation_no_ev_or_autoexit_authority(self):
        d=fixture()
        before=deepcopy(d)
        r=self.assess(d,20)
        self.assertEqual(d,before)
        self.assertEqual(r["A"],"UNCHANGED_NATIVE")
        self.assertEqual(r["B"],"INFORMATIONAL_ONLY")
        self.assertEqual(r["H"],"UNKNOWN_NO_CALIBRATED_OOS_EV")
        self.assertEqual(r["I"],"UNKNOWN_NO_MATCHED_ALL_GATE_REPLACEMENT")
        self.assertFalse(r["auto_exit"])
        self.assertNotIn("order",r)
        self.assertNotIn("exit_price",r)

    def test_no_untrusted_source_mode_echo(self):
        p,one,five,fifteen=fixture()
        for mode in ({"raw_input":"should-not-echo"}, [], True, 1, "BAD"):
            for result in (
                self.assess((p,one,five,fifteen),20,source_mode=mode),
                first_observations(p,one,five,fifteen,[START+20*M],series_symbol="X_USDT",
                                   enabled=True,source_mode=mode),
            ):
                self.assertEqual(result["status"],"UNKNOWN")
                self.assertIsNone(result["source_mode"])
                self.assertNotIn("should-not-echo",str(result))

    def test_explicit_ext_memory_and_malformed_native_witness_blocked(self):
        p,one,five,fifteen=fixture()
        records = (
            dict(p,primary_target_origin="ALTERNATIVE_EXT"),
            dict(p,target_origin="ALTERNATIVE_EXT"),
            dict(p,sizing={"primary_leverage_witness":{"candidate":{
                 "primary_target_origin":"ALTERNATIVE_EXT"}}}),
            dict(p,v167_route="MEMORY_RETEST"),
            dict(p,sizing={"primary_leverage_witness":{"candidate":{
                 "v167_route":"MEMORY_RETEST"}}}),
            dict(p,sizing={"primary_leverage_witness":{"candidate":None}}),
        )
        for record in records:
            self.assertEqual(self.assess((record,one,five,fifteen),20)["status"],"UNKNOWN")
        # Older records may have historical EXT_30 bands without an explicit
        # ALTERNATIVE_EXT target-origin marker. Not an admission test.
        self.assertTrue(self.assess((dict(p,v168_tp_band="EXT_30"),one,five,fifteen),20)
                        ["hypothetical_flags"]["C"])

    def test_resource_cap_is_explicit_unknown(self):
        p,one,five,fifteen=fixture()
        future=dict(t=(START+100*M)//1000,received_ms=START+101*M)
        self.assertEqual(self.assess((p,[future]*20001,five,fifteen),20)["reason"],
                         "BAR_LIMIT_OR_TYPE")

    def test_invalid_observation_grid(self):
        p,one,five,fifteen=fixture()
        for ticks in ([],[START,START],[START+M,START],[True]):
            self.assertEqual(first_observations(p,one,five,fifteen,ticks,
                            series_symbol="X_USDT",enabled=True)["reason"],"OBSERVATION_CLOCKS")


if __name__=="__main__":
    unittest.main()
