import unittest
from dataclasses import dataclass, replace
from alfa_ict_block_entries import detect, STEP, ROUTES, MAX_AGE

BASE=1_796_000_400_000
BASE-=BASE%STEP
@dataclass(frozen=True)
class Bar:
    ts:int
    open:float
    high:float
    low:float
    close:float

def bars(kind="breaker"):
    p=[
        (103,104,102,103), (102.9,103.7,101.9,102.8),
        (102.7,103.5,101.7,102.6), (102.4,103.2,101.5,102.3),
        (102.1,102.9,101.3,102), (101.9,102.6,101.1,101.8),
        (101.7,102.3,100.8,101.4), (101.1,102,100.3,100.5),
        (100.4,101.2,99,99.5), (99.8,101.4,99.4,101),
        (101,102.1,100,101.9), (102,103.1,101,102.9),
        (103,104,102,103.7), (103.5,103.7,102,102.7),
        (102.6,103,101.9,102.2), (102,102.5,101.8,102.4),
        (100.9,101.3,98.3 if kind=="breaker" else 99.1,99.9),
        (100.1,102,99.5,101.7), (101.7,103.5,100.1,103.2),
        (103,105,102.9,104.5),
    ]
    return [Bar(BASE+i*STEP,*v) for i,v in enumerate(p)]

def mirror(xs):
    return [Bar(b.ts,200-b.open,200-b.low,200-b.high,200-b.close) for b in xs]

def call(xs,side=1,q=None,now=None,tick=.05,**over):
    if q is None:q=103 if side==1 else 97
    if now is None:now=xs[-1].ts+STEP
    quote={"bid":q,"ask":q,"quote_ts":now,"quote_valid":True,**over}
    return detect({"M15":xs},side,quote,tick,now)

def route(out,name):return [x for x in out if x["route"]==name]

class ICTBlocks(unittest.TestCase):
    def test_breaker_long_two_real_levels(self):
        xs=bars();y=route(call(xs),ROUTES[0]);self.assertEqual(len(y),2)
        self.assertEqual({r["entry"] for r in y},{102.5,102.15})
        for r in y:
            self.assertEqual((r["side"],r["order_type"],r["invalidation"],r["anchor_tf"]),(1,"LIMIT",98.3,"M15"))
            self.assertEqual(r["anchor_known_ms"],xs[18].ts+STEP)
            self.assertEqual(r["known_ms"],xs[19].ts+STEP)
            self.assertEqual(r["ict_tags"]["entry_zone"]["low"],101.8)
            self.assertEqual(r["ict_tags"]["entry_zone"]["high"],102.5)
            self.assertNotIn("tp",r)
        self.assertEqual(route(call(xs),ROUTES[1]),[])
    def test_breaker_short_mirror(self):
        y=route(call(mirror(bars()),-1),ROUTES[0]);self.assertEqual(len(y),2)
        self.assertEqual({r["entry"] for r in y},{97.5,97.85})
        self.assertTrue(all(r["invalidation"]==101.7 for r in y))
    def test_mitigation_long_w(self):
        xs=bars("mitigation");y=route(call(xs),ROUTES[1]);self.assertEqual(len(y),1)
        r=y[0];self.assertEqual((r["entry"],r["invalidation"]),(102.5,101.8))
        self.assertEqual(r["anchor_known_ms"],xs[15].ts+STEP)
        self.assertEqual(r["known_ms"],xs[19].ts+STEP)
        self.assertEqual(route(call(xs),ROUTES[0]),[])
    def test_mitigation_short_m(self):
        y=route(call(mirror(bars("mitigation")),-1),ROUTES[1]);self.assertEqual(len(y),1)
        self.assertEqual((y[0]["entry"],y[0]["invalidation"]),(97.5,98.2))
    def test_future_unclosed_append_prefix_invariance(self):
        xs=bars();t=xs[-1].ts+STEP
        a=call(xs,now=t)
        extra=Bar(t,104,106,88,100)
        self.assertEqual(a,call(xs+[extra],now=t))
        self.assertEqual(call(xs,now=t-1),[])
        self.assertEqual(call(xs+[extra],now=t-1),[])
    def test_stable_known_after_fresh_non_touch(self):
        xs=bars();a=call(xs);t=xs[-1].ts+STEP
        nxt=Bar(t,104,106,103,105)
        self.assertEqual(a,call(xs+[nxt]))
    def test_gap_duplicate_and_stale_closed(self):
        xs=bars();self.assertEqual(call(xs[:14]+xs[15:]),[])
        self.assertEqual(call(xs[:14]+[xs[14],xs[14]]+xs[15:]),[])
        self.assertEqual(call(xs,now=xs[-1].ts+2*STEP),[])
    def test_break_before_last_confirmation_rejected(self):
        xs=bars();xs[17]=replace(xs[17],high=105,close=104.5)
        self.assertEqual(route(call(xs),ROUTES[0]),[])
        m=bars("mitigation");m[17]=replace(m[17],high=105,close=104.5)
        self.assertEqual(route(call(m),ROUTES[1]),[])
    def test_close_not_wick_confirmation(self):
        xs=bars();xs[19]=replace(xs[19],close=103.8)
        self.assertEqual(call(xs),[])
    def test_equal_pivot_not_confirmed(self):
        xs=bars();xs[17]=replace(xs[17],low=98.3)
        self.assertEqual(route(call(xs),ROUTES[0]),[])
    def test_prior_retest_after_break_invalidates_both(self):
        for k in ("breaker","mitigation"):
            for side in (-1,1):
                xs=bars(k);t=xs[-1].ts+STEP
                nxt=Bar(t,104,105,102.4,104.5)
                ys=xs+[nxt]; ys=ys if side==1 else mirror(ys)
                self.assertEqual(call(ys,side),[])
    def test_quote_inside_zone_and_distance(self):
        xs=bars()
        self.assertEqual(call(xs,q=102.4),[])
        self.assertEqual(call(xs,q=104),[])
        self.assertEqual([r['entry'] for r in call(xs,q=102.52)],[102.15]) # proximal under one tick; midpoint remains valid
    def test_invalid_quote_and_bad_bar(self):
        xs=bars();t=xs[-1].ts+STEP
        self.assertEqual(call(xs,quote_ts=t-60001),[])
        self.assertEqual(call(xs,bid=104,ask=103),[])
        self.assertEqual(call(xs,quote_valid=False),[])
        xs[10]=replace(xs[10],high=95)
        self.assertEqual(call(xs),[])
    def test_expiry(self):
        xs=bars(); start=xs[-1].ts+STEP
        nxt=[Bar(start+i*STEP,104,105,103,104) for i in range(4)]
        self.assertEqual(call(xs+nxt,now=start+MAX_AGE),[])
    def test_native_financial_stop_band_possible(self):
        xs=[Bar(b.ts,*[100+(p-100)/2 for p in (b.open,b.high,b.low,b.close)]) for b in bars()]
        y=route(call(xs,q=101.5,tick=.025),ROUTES[0]);self.assertEqual(len(y),2)
        for r in y:
            self.assertGreater((r['entry']-r['invalidation'])/r['entry'],.006)
            self.assertLess((r['entry']-r['invalidation']+.1)/r['entry'],.03)
    def test_closed_m1_tail_first_retest_and_gap(self):
        xs=bars();t=xs[-1].ts+STEP;now=t+120000
        safe=[Bar(t,103.5,104,103,103.7),Bar(t+60000,103.7,104,103,103.8)]
        q={"bid":103,"ask":103,"quote_ts":now}
        self.assertEqual(detect({"M15":xs,"M1":safe},1,q,.05,now),call(xs))
        touched=[replace(safe[0],low=102.4),safe[1]]
        self.assertEqual(detect({"M15":xs,"M1":touched},1,q,.05,now),[])
        self.assertEqual(detect({"M15":xs,"M1":safe[1:]},1,q,.05,now),[])
        future=Bar(now,103.7,104,90,102)
        self.assertEqual(detect({"M15":xs,"M1":safe+[future]},1,q,.05,now),call(xs))
    def test_native_tuple_contract(self):
        xs=bars();t=xs[-1].ts+STEP;q={"bid":103,"ask":103,"quote_ts":t}
        self.assertEqual(detect(([],[],xs,[],[]),1,q,.05,t),call(xs))

if __name__=="__main__":unittest.main()

