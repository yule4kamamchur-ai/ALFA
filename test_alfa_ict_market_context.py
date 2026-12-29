import unittest
from dataclasses import dataclass, replace
from alfa_ict_market_context import evaluate, smt_divergence, liquidity_void

STEP=900_000
END=1800000000000
@dataclass(frozen=True)
class Bar:
    ts:int
    open:float
    high:float
    low:float
    close:float

def flat(n=18,base=100):
    return [Bar(END-(n-i)*STEP,base,base+1,base-1,base) for i in range(n)]

def last(rows, **kwargs):
    return rows[:-1]+[replace(rows[-1],**kwargs)]

def smt(alt,btc,side=1,now=END):
    return smt_divergence(alt,btc,now_ms=now,step_ms=STEP,side=side,alt_tick=.01,btc_tick=.1)

def void(bars,side=1,now=END):
    return liquidity_void(bars,now_ms=now,step_ms=STEP,side=side)

class TestSMT(unittest.TestCase):
    def test_both_directions(self):
        a,b=flat(),flat(base=1000)
        bullish=smt(last(a,low=97),b)
        bearish=smt(last(a,high=103),b,-1)
        self.assertEqual(bullish['tag'],'ICT_SMT_DIVERGENCE_BULLISH')
        self.assertEqual(bearish['tag'],'ICT_SMT_DIVERGENCE_BEARISH')
        self.assertGreater(bullish['rank_delta'],0)
        self.assertGreater(bearish['rank_delta'],0)
        self.assertLess(smt(last(a,high=103),b)['rank_delta'],0)
        self.assertLessEqual(bullish['rank_delta'],.025)
    def test_btc_only(self):
        a,b=flat(),flat(base=1000)
        self.assertEqual(smt(a,last(b,low=995))['tag'],'ICT_SMT_DIVERGENCE_BULLISH')
        self.assertEqual(smt(a,last(b,high=1005),-1)['tag'],'ICT_SMT_DIVERGENCE_BEARISH')
    def test_both_break_and_equality(self):
        a,b=flat(),flat(base=1000)
        self.assertEqual(smt(a,b)['rank_delta'],0)
        self.assertEqual(smt(last(a,low=97),last(b,low=995))['rank_delta'],0)
        self.assertEqual(smt(last(a,low=98.999),b)['rank_delta'],0)
    def test_ambiguous(self):
        a,b=flat(),flat(base=1000)
        self.assertEqual(smt(last(a,high=103,low=97),b)['rank_delta'],0)
    def test_missing_stale_alignment_and_malformed(self):
        a,b=flat(),flat(base=1000)
        for x,y in [(a[:-1],b),(a,b[:-1]),(a[:-2]+a[-1:],b),(a+a[-1:],b),
                    (a,last(b,ts=b[-1].ts+1)),(last(a,low=float('nan')),b)]:
            self.assertEqual(smt(x,y)['status'],'UNKNOWN')
            self.assertEqual(smt(x,y)['rank_delta'],0)
    def test_prefix_no_future_or_partial(self):
        a,b=last(flat(),low=97),flat(base=1000)
        expected=smt(a,b)
        junk=Bar(END,0,float('nan'),-1,0)
        self.assertEqual(smt(a+[junk],b+[junk],now=END+STEP-1),expected)
        self.assertEqual(smt(a+[junk],b+[junk]),expected)
    def test_no_input_mutation(self):
        a,b=last(flat(),low=97),flat(base=1000)
        before=(list(a),list(b))
        smt(a,b)
        self.assertEqual((a,b),before)

class TestVoid(unittest.TestCase):
    def test_impulse_and_prior_atr(self):
        a=last(flat(18),close=105,high=106)
        result=void(a)
        self.assertEqual(result['tag'],'ICT_LIQUIDITY_VOID_BULLISH')
        self.assertEqual(result['evidence']['impulse_count'],1)
        self.assertEqual(result['evidence']['prior_atr'][0],2)
        self.assertEqual(result['evidence']['body_atr'][0],2.5)
        self.assertGreater(result['rank_delta'],0)
        self.assertLess(void(a,-1)['rank_delta'],0)
    def test_strict_body_gt_two_atr(self):
        self.assertEqual(void(last(flat(18),close=104,high=105))['rank_delta'],0)
    def test_three_impulses_and_fvg(self):
        a=flat(18)
        a[-3]=Bar(a[-3].ts,100,107,99,106)
        a[-2]=Bar(a[-2].ts,108,116,108,115)
        a[-1]=Bar(a[-1].ts,118,128,118,127)
        r=void(a)
        self.assertEqual(r['evidence']['impulse_count'],3)
        self.assertEqual(r['evidence']['fvg_range'],[107,118])
        self.assertEqual(r['evidence']['known_ms'],END)
        self.assertLessEqual(r['rank_delta'],.025)
    def test_bearish(self):
        a=last(flat(18),close=95,low=94)
        r=void(a,-1)
        self.assertEqual(r['tag'],'ICT_LIQUIDITY_VOID_BEARISH')
        self.assertGreater(r['rank_delta'],0)
    def test_neutral_missing_and_stale(self):
        a=flat(18)
        for x in [a[:-1],a[:-2]+a[-1:],a+a[-1:],last(a,high=float('inf'))]:
            self.assertEqual(void(x)['status'],'UNKNOWN')
            self.assertEqual(void(x)['rank_delta'],0)
        self.assertEqual(void(a)['rank_delta'],0)
    def test_prefix_and_pure(self):
        a=last(flat(18),close=105,high=106)
        before=list(a);r=void(a)
        garbage=Bar(END,float('nan'),0,0,0)
        self.assertEqual(void(a+[garbage],now=END+STEP-1),r)
        self.assertEqual(a,before)

class TestWrapper(unittest.TestCase):
    def test_flags(self):
        a,b=last(flat(18),low=97),flat(18,1000)
        series=([],[],a,[],[]);btc={'M15':b}
        disabled=evaluate(series,btc,1,100,.01,END,set())
        self.assertEqual(disabled['smt']['status'],'OFF')
        self.assertEqual(disabled['liquidity_void']['status'],'OFF')
        result=evaluate(series,btc,1,100,.01,END,{'SMT'})
        self.assertGreater(result['smt']['rank_delta'],0)
        self.assertEqual(result['liquidity_void']['status'],'OFF')
        result=evaluate(series,{},1,100,.01,END,{'SMT','LIQUIDITY_VOID'})
        self.assertEqual(result['smt']['status'],'UNKNOWN')
        self.assertEqual(result['liquidity_void']['status'],'NO_SIGNAL')
    def test_invalid_side_and_ticks_neutral(self):
        a=last(flat(18),low=97)
        self.assertEqual(smt_divergence(a,flat(base=1000),now_ms=END,step_ms=STEP,side=True,alt_tick=.01)['status'],'UNKNOWN')
        self.assertEqual(smt_divergence(a,flat(base=1000),now_ms=END,step_ms=STEP,side=1,alt_tick=0)['status'],'UNKNOWN')

if __name__=='__main__':
    unittest.main()
