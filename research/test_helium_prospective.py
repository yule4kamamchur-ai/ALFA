import unittest
from research.impulse_band_gate import evaluate_impulse_band
from research.shadow_impulse_rehab import ShadowImpulseRehabBook, evaluate_shadow_candidate
from research.helium_prospective import initialize, advance, summary

class AuditTests(unittest.TestCase):
    def test_invalid_thresholds(self):
        for f in (lambda **k:evaluate_impulse_band({},**k),lambda **k:evaluate_shadow_candidate("RETEST_12",{},**k)):
            for a,b in [(float("nan"),2),(.5,float("inf")),(True,2),(.5,False)]:
                with self.assertRaises(ValueError): f(min_move_atr=a,max_move_atr=b)
    def test_duplicate_decision_and_invalid_outcome(self):
        b=ShadowImpulseRehabBook()
        v=b.record_decision("id","RETEST_12",{"local_move_atr":1.})
        self.assertEqual(v,b.record_decision("id","EARLY_TREND_M1",{"local_move_atr":9.}))
        for bad in [None,True,"invalid",float("nan"),10**1000]:
            self.assertFalse(b.record_outcome("id",bad))

def active(route,atr,ts):
    return {"route":route,"placed_ts":ts,"context":{"local_move_atr":atr},"arms":{"A":{"phase":"OPEN"}}}
def closed(identity,p,ts,r=1.,quality="OBSERVED_M1",status="closed"):
    return {**p,"identity":identity,"end_ts":ts,"arms":{"A":{"status":status,"quality":quality,"net_r":r,"opened_ts":p["placed_ts"],"end_ts":ts}}}
class ProspectiveTests(unittest.TestCase):
    def test_strict_forward_and_cohort(self):
        s=initialize("a"*40,100)
        old=active("RETEST_12",1.,90)
        p=active("RETEST_12",1.,110);q=active("OTHER",.7,111);z=active("OTHER",0.,112)
        a=advance(s,"b"*40,120,{"active":{"old":old,"p":p,"q":q,"z":z},"results":[]})
        self.assertEqual(len(a["entries"]),3)
        self.assertEqual(a["entries"]["p"]["verdicts"],{"CONTROL":"VETO","HELIUM-1":"VETO","HELIUM-2":"ALLOW"})
        self.assertEqual(a["entries"]["z"]["verdicts"]["HELIUM-1"],"UNKNOWN")
        self.assertEqual(a["entries"]["z"]["verdicts"]["CONTROL"],"ALLOW")
        unseen=closed("unseen",active("OTHER",1.,121),130)
        b=advance(a,"c"*40,140,{"active":{},"results":[closed("p",p,130),closed("q",q,131,-1.),closed("z",z,132),unseen]})
        self.assertEqual(summary(b)["missed_unseen"],1)
        self.assertEqual(summary(b)["models"]["HELIUM-2"]["closed"],2)
        self.assertEqual(summary(b)["models"]["HELIUM-2"]["net_r"],0.)
        self.assertEqual(summary(b)["models"]["CONTROL"]["closed"],2)
        self.assertEqual(b,advance(b,"c"*40,140,{"active":{},"results":[]}))
        self.assertEqual(len(s["entries"]),0)
    def test_censored_and_invalid_chronology(self):
        p=active("OTHER",1.,110)
        a=advance(initialize("a"*40,100),"b"*40,120,{"active":{"p":p},"results":[]})
        for bad in [closed("p",p,119),closed("p",p,150),closed("p",p,130,quality="PARTIAL_ENTRY_BAR")]:
            b=advance(a,"c"*40,140,{"active":{},"results":[bad]})
            self.assertEqual(summary(b)["models"]["CONTROL"]["closed"],0)
        with self.assertRaises(ValueError):advance(a,"c"*40,119,{"active":{},"results":[]})
