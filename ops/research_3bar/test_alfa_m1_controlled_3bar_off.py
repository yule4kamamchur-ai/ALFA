import copy,unittest
from mexc_entry_v1683 import short_pullback
from alfa_m1_controlled_3bar_off import observe,M1
def fixture():
    end=1800000000000
    items=[(10,10.1,9.9,10)]*17+[(10,10.95,9.9,10.9)]+[(10.9,11.05,10.8,11)]*4+[(11,11.02,10.5,10.7),(10.7,10.8,10.2,10.4),(10.4,10.5,10,10.2),(10.2,10.7,10.1,10.6)]
    raw=[dict(ts=end-(26-i)*M1,received_ts=end-(25-i)*M1,open=o,high=h,low=l,close=c) for i,(o,h,l,c) in enumerate(items)]
    clocks=[end,end-M1,end-2*M1,end+100]
    return dict(asof=end+100,source_sha='a'*40,side=1,tick=.01,m1=raw,
        trend_contexts=[dict(asof=t,h1_received_ts=t-1,m15_received_ts=t-1,h1_side=1,m15_side=1,state='TREND') for t in clocks])
def call(f,**kw):
    args=dict(verify_source=lambda sha,t:copy.deepcopy(f),native_a=short_pullback,native_atr=lambda rows:1.)
    args.update(kw)
    return observe(f,**args)
class ThreeBar(unittest.TestCase):
    def test_real_native_a_none_and_three_bar_pattern_only(self):
        f=fixture();old=copy.deepcopy(f);r=call(f)
        self.assertEqual(r['status'],'PATTERN_ONLY');self.assertEqual(r['trigger']['pullback_bars'],3)
        self.assertIsNone(r['candidate']);self.assertIsNone(r['execution']);self.assertIsNone(r['pnl'])
        self.assertEqual(f,old)
    def test_existing_native_pattern_blocks_even_if_gate_rejected(self):
        f=fixture();r=call(f,native_a=lambda *args:{'pattern':True})
        self.assertEqual(r['reason'],'NATIVE_A_PATTERN_EXISTS')
    def test_future_or_gap_unknown(self):
        f=fixture();f['m1'][-1]['received_ts']=f['asof']+1
        self.assertEqual(call(f)['reason'],'M1_CLOCK_OR_GAP_UNKNOWN')
        f=fixture();f['m1'].pop(0);self.assertEqual(call(f)['reason'],'EXACT_26_NATIVE_M1_UNKNOWN')
    def test_trend_not_aligned(self):
        f=fixture();f['trend_contexts'][0]['h1_side']=-1
        self.assertEqual(call(f)['reason'],'TREND_NOT_ALIGNED')
    def test_unknown_atr_no_proxy(self):
        self.assertEqual(call(fixture(),native_atr=lambda rows:float('nan'))['reason'],'NATIVE_ATR_UNKNOWN')
    def test_source_mismatch(self):
        f=fixture();other=copy.deepcopy(f);other['m1'][-1]['close']=10.5
        self.assertEqual(call(f,verify_source=lambda s,t:other)['reason'],'SOURCE_PROOF_UNKNOWN')
