import unittest
from copy import deepcopy
import alfa_ict_risk_targets as m

BASE=1800000000000

def bar(i,step,o=100.1,h=100.3,l=99.8,c=100.1):
    return dict(ts=BASE+i*step,open=o,high=h,low=l,close=c)

def mirror(rows):
    return [dict(ts=b["ts"],open=round(200-b["open"],8),high=round(200-b["low"],8),
                 low=round(200-b["high"],8),close=round(200-b["close"],8)) for b in rows]

def c(side=1):
    return dict(symbol="XRP_USDT",side=side,entry=100.,stop=99. if side==1 else 101.,
                tick=.01,bid=99.99,ask=100.01)

def range_bars(n=24):
    step=900000;r=[bar(i,step) for i in range(n)]
    r[12]=bar(12,step,h=104.0);r[17]=bar(17,step,l=98.)
    return r

class RiskICT(unittest.TestCase):
    def test_propulsion_exact_body_not_wick_midpoint_both_sides(self):
        step=300000
        r=[bar(i,step) for i in range(20)]
        r[16]=bar(16,step,o=100.2,h=100.7,l=99.5,c=100.)
        r[17]=bar(17,step,o=100.,h=101.7,l=99.9,c=101.5)
        now=BASE+20*step;known=BASE+18*step
        m1=[bar(i,60000,o=100.2,h=100.4,l=100.08,c=100.2) for i in range(90,100)]
        for side in (1,-1):
            rr=r if side==1 else mirror(r);mm=m1 if side==1 else mirror(m1)
            z=dict(kind="ORDER_BLOCK",side=side,step=step,known=known,
                   low=99.5 if side==1 else 99.3,high=100.7 if side==1 else 100.5)
            x=m.assess(c(side),{"M5":rr,"M1":mm},now,working_ob=z)["propulsion"]
            self.assertEqual(x["status"],"WEAKNESS",x)
            self.assertEqual(x["body_mid"],100.1 if side==1 else 99.9)
            self.assertEqual(x["breach_known"],known+60000)
            mm2=mm[1:]
            self.assertEqual(m.assess(c(side),{"M5":rr,"M1":mm2},now,working_ob=z)["propulsion"]["status"],"UNKNOWN")
            forged={**z,"low":z["low"]-.01}
            self.assertEqual(m.assess(c(side),{"M5":rr,"M1":mm},now,working_ob=forged)["propulsion"]["status"],"UNKNOWN")

    def test_trendline_false_break_reclaim_prefix(self):
        step=300000;n=26;r=[bar(i,step,l=99.8,c=100.2) for i in range(n)]
        r[14]=bar(14,step,l=99.0,c=100.2)
        r[20]=bar(20,step,l=99.5,c=100.2)
        r[-1]=bar(n-1,step,l=99.7,c=100.2)
        now=BASE+n*step
        for side in (1,-1):
            rr=r if side==1 else mirror(r)
            saved=deepcopy(rr)
            result=m.assess(c(side),{"M5":rr},now)
            self.assertEqual(result["traps"]["ICT_FALSE_TRENDLINE"]["status"],"OBSERVED",result)
            future=bar(n,step,h=150.,l=50.)
            self.assertEqual(result,m.assess(c(side),{"M5":rr+[future]},now))
            self.assertEqual(saved,rr)
            self.assertEqual(m.assess(c(side),{"M5":rr[:7]+rr[8:]},now)["traps"]["ICT_FALSE_TRENDLINE"]["status"],"UNKNOWN")

    def test_fake_head_shoulders_confirmed_neckline_reclaim(self):
        step=300000;n=32;r=[bar(i,step,o=100.2,c=100.2,h=101.0,l=99.8) for i in range(n)]
        for i,h in [(14,102.),(20,104.),(26,102.1)]:r[i]=bar(i,step,o=100.2,c=100.2,h=h,l=99.8)
        r[17]=bar(17,step,o=100.2,c=100.2,h=101.,l=99.5)
        r[23]=bar(23,step,o=100.2,c=100.2,h=101.,l=99.6)
        r[-2]=bar(n-2,step,o=100.2,c=99.4,h=101.,l=99.3)
        r[-1]=bar(n-1,step,o=99.4,c=100.2,h=101.,l=99.2)
        now=BASE+n*step
        for side in (1,-1):
            rr=r if side==1 else mirror(r)
            self.assertEqual(m.assess(c(side),{"M5":rr},now)["traps"]["ICT_FAKE_HS"]["status"],"OBSERVED")

    def test_nearest_equal_level_both_directions_no_projection(self):
        m15=range_bars();now=BASE+24*900000;step=300000;n=72
        five=[bar(i,step) for i in range(n)]
        for i,p in ((30,101.8),(40,101.8),(50,101.5),(60,101.5)):
            five[i]=bar(i,step,h=p)
        for side in (1,-1):
            series={"M15":m15 if side==1 else mirror(m15),"M5":five if side==1 else mirror(five)}
            original=deepcopy(series)
            x=m.select_target(c(side),series,now)
            self.assertIsNotNone(x)
            self.assertEqual(x["tp"],101.49 if side==1 else 98.51)
            self.assertEqual(x["unoffset_level"],101.5 if side==1 else 98.5)
            self.assertEqual(x["source"]["kind"],"EQUAL_HIGH" if side==1 else "EQUAL_LOW")
            self.assertEqual(x["target_authority"],"UNPROVEN_NATIVE_REISSUE_REQUIRED")
            self.assertEqual(x,m.select_target(c(side),{**series,"M5":series["M5"]+[bar(n,step,h=130,l=90)]},now))
            self.assertEqual(series,original)
            wrong={**c(side),"entry":102. if side==1 else 98.}
            self.assertIsNone(m.select_target(wrong,series,now))
            forged={**x["range"],"high":x["range"]["high"]+1}
            self.assertIsNone(m.select_target(c(side),series,now,dealing_range=forged))

    def test_confirmed_opposing_gap_only(self):
        now=BASE+24*900000;step=300000;n=72
        five=[bar(i,step) for i in range(n)]
        five[50]=bar(50,step,o=102.2,h=102.5,l=102.,c=102.4)
        five[51]=bar(51,step,o=102.4,h=102.5,l=100.9,c=101.)
        five[52]=bar(52,step,o=101.2,h=101.4,l=100.6,c=100.7)
        for side in (1,-1):
            series={"M5":five if side==1 else mirror(five),"M15":range_bars() if side==1 else mirror(range_bars())}
            z=dict(kind="FVG",side=-side,step=step,known=BASE+53*step,
                   low=101.4 if side==1 else 98.,high=102. if side==1 else 98.6)
            x=m.select_target(c(side),series,now,zones=[z])
            self.assertIsNotNone(x)
            self.assertEqual(x["tp"],101.39 if side==1 else 98.61)
            self.assertEqual(x["source"]["kind"],"FVG")
            self.assertIsNone(m.select_target(c(side),series,now,zones=[{**z,"known":now+step}]))
            self.assertIsNone(m.select_target(c(side),series,now,zones=[{**z,"low":z["low"]-.01}]))
            zz=deepcopy(series)
            zz["M5"].pop(53)
            self.assertIsNone(m.select_target(c(side),zz,now,zones=[z]))

    def test_prior_body_source_rejection_and_false_flag(self):
        now=BASE+24*900000;step=300000;n=72
        five=[bar(i,step) for i in range(n)]
        five[54]=bar(54,step,o=101.5,c=101.0,h=101.7,l=100.9)
        for side in (1,-1):
            series={"M5":five if side==1 else mirror(five),"M15":range_bars() if side==1 else mirror(range_bars())}
            candidate={**c(side),"ict_model":"ICT_REJECTION_BLOCK","signal_known_ts":now-60000}
            hint=dict(target_level=101.5 if side==1 else 98.5,target_known_ms=BASE+55*step,
                      target_type="PRIOR_CANDLE_BODY_LIQUIDITY",target_pad_ticks=1,setup_tf="M5")
            frozen=deepcopy((series,candidate,hint))
            x=m.select_target(candidate,series,now,body_hint=hint)
            self.assertIsNotNone(x)
            self.assertEqual(x["tp"],101.49 if side==1 else 98.51)
            self.assertEqual(x["target_kind"],"CONFIRMED_LIQUIDITY")
            self.assertEqual(x["source"]["open"],101.5 if side==1 else 98.5)
            self.assertEqual(x["source"]["close"],101. if side==1 else 99.)
            self.assertEqual(x["source"]["known"],hint["target_known_ms"])
            self.assertIsNone(m.select_target(candidate,series,now))
            for bad in ({**hint,"target_level":hint["target_level"]+side*.2},
                        {**hint,"target_known_ms":now+step},
                        {**hint,"target_known_ms":hint["target_known_ms"]+step},
                        {**hint,"target_pad_ticks":2},
                        {**hint,"target_pad_ticks":True},
                        {**hint,"target_type":"SYNTHETIC"}):
                self.assertIsNone(m.select_target(candidate,series,now,body_hint=bad),bad)
            self.assertEqual(x,m.select_target(candidate,{**series,"M5":series["M5"]+[bar(n,step,h=110,l=90)]},now,body_hint=hint))
            self.assertEqual(frozen,(series,candidate,hint))
            # A nearer genuine equal liquidity level cannot be skipped; Rejection
            # fails rather than changing the designated model-specific target.
            rr=deepcopy(five)
            for i in (60,66):rr[i]=bar(i,step,h=100.9)
            changed={**series,"M5":rr if side==1 else mirror(rr)}
            self.assertIsNone(m.select_target(candidate,changed,now,body_hint=hint))
            alt={**candidate,"ict_model":"ICT_FALSE_FLAG"}
            y=m.select_target(alt,changed,now,body_hint=hint)
            # The nearer source sits in the same PD half; both models reject.
            self.assertIsNone(y)
            # Previously consumed body is not eligible despite valid detector hint.
            rr=deepcopy(five);rr[62]=bar(62,step,h=101.6)
            self.assertIsNone(m.select_target(candidate,{**series,"M5":rr if side==1 else mirror(rr)},now,body_hint=hint))

    def test_nearest_same_half_or_midpoint_not_skipped_and_mirrored(self):
        m15=range_bars();now=BASE+24*900000;step=300000;n=72
        for side in (1,-1):
            for close_level,expected in ((100.8,None),(101.01,None),(101.02,101.01 if side==1 else 98.99)):
                five=[bar(i,step) for i in range(n)]
                for i,p in ((30,101.8),(40,101.8),(50,close_level),(60,close_level)):
                    five[i]=bar(i,step,h=p)
                series={"M15":m15 if side==1 else mirror(m15),"M5":five if side==1 else mirror(five)}
                result=m.select_target(c(side),series,now)
                if expected is None:
                    self.assertIsNone(result,(side,close_level))
                else:
                    self.assertEqual(result["tp"],expected)
                    self.assertEqual(result["range"]["midpoint"],101.0 if side==1 else 99.0)
                    mid_entry={**c(side),"entry":result["range"]["midpoint"]}
                    self.assertIsNone(m.select_target(mid_entry,series,now))
                    forged={**result["range"],"midpoint":result["range"]["midpoint"]+side*.01}
                    self.assertIsNone(m.select_target(c(side),series,now,dealing_range=forged))

    def test_outside_range_source_not_rescued_by_front_run(self):
        m15=range_bars();now=BASE+24*900000;step=300000;n=72
        five=[bar(i,step) for i in range(n)]
        for i in (50,60):five[i]=bar(i,step,h=104.01)
        for side in (1,-1):
            series={"M15":m15 if side==1 else mirror(m15),"M5":five if side==1 else mirror(five)}
            self.assertIsNone(m.select_target(c(side),series,now))

    def test_missing_neutral_and_forged_inputs(self):
        x=m.assess(c(),{"M5":[]},BASE)
        self.assertEqual(x["propulsion"]["status"],"UNKNOWN")
        self.assertTrue(all(v["status"]=="UNKNOWN" for v in x["traps"].values()))
        self.assertIsNone(m.select_target(c(),{},BASE))
        self.assertIsNone(m.select_target({"side":True}, {}, BASE))

if __name__=="__main__":unittest.main()
