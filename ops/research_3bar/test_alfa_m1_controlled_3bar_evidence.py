import unittest
from test_alfa_m1_controlled_3bar_off import fixture,call
class ExactEvidence(unittest.TestCase):
    def test_bool_float_trend_side_unknown(self):
        for wrong in (True,1.0):
            f=fixture();f["trend_contexts"][0]["h1_side"]=wrong
            self.assertEqual(call(f)["reason"],"TREND_SIDE_UNKNOWN")
            f=fixture();f["trend_contexts"][1]["m15_side"]=wrong
            self.assertEqual(call(f)["reason"],"TREND_SIDE_UNKNOWN")
    def test_float_bar_and_context_timestamp_unknown(self):
        f=fixture();f["m1"][0]["ts"]=float(f["m1"][0]["ts"])
        self.assertEqual(call(f)["reason"],"M1_CLOCK_OR_GAP_UNKNOWN")
        f=fixture();f["trend_contexts"][0]["asof"]=float(f["trend_contexts"][0]["asof"])
        self.assertEqual(call(f)["reason"],"TREND_CLOCK_UNKNOWN")
    def test_receipt_cutoff_distinct_from_theoretical_known(self):
        f=fixture();end=f["asof"]-100
        f["m1"][-1]["received_ts"]=end+50
        f["trend_contexts"][-1]["h1_received_ts"]=end+75
        f["trend_contexts"][-1]["m15_received_ts"]=end+70
        r=call(f);self.assertEqual(r["status"],"PATTERN_ONLY")
        self.assertEqual(r["trigger"]["known"],end)
        self.assertEqual(r["decision_asof"],end+100)
        self.assertEqual(r["receipt_cutoff"],end+75)
        self.assertIsNone(r["candidate"]);self.assertIsNone(r["execution"]);self.assertIsNone(r["pnl"])
