"""Tests for passive MARKET diagnostics (zero trading-decision impact)."""
import unittest
from types import SimpleNamespace
import mexc_asset_dna_v171 as dna
import alfa_market_diagnostics as mdiag


def _series(now, base=100.0):
    # Minimal valid M1, M5, M15, H1 contiguous candles with a confirmed H1 pivot
    def make(step, n, pivot_idx=None, pivot_low=None):
        out = []
        end = (now // step) * step - step
        start = end - (n - 1) * step
        for i in range(n):
            ts = start + i * step
            c = base
            h = base + 0.5
            l = base - 0.5
            if pivot_idx is not None and i == pivot_idx:
                l = pivot_low
            out.append(SimpleNamespace(ts=ts, open=c, high=h, low=l, close=c))
        return out
    return [
        make(60_000, 30),
        make(300_000, 30),
        make(900_000, 30),
        make(3_600_000, 24, pivot_idx=15, pivot_low=base - 1.8),
    ]


class TestMarketDiagnosticsPassive(unittest.TestCase):
    def test_market_variant_reason_explicit_drop_codes(self):
        now = 1_798_100_000_000
        series = _series(now, base=100.0)
        base_c = {
            'symbol': 'SOL_USDT',
            'order_type': 'MARKET',
            'status': 'READY',
            'rejection_codes': [],
            'side': 1,
            'tick': 0.01,
            'bid': 99.99,
            'ask': 100.0,
            'entry': 100.0,
            'stop': 99.0,
            'tp': 105.0,
            'target_kind': 'V1684_CONFIRMED_ZONE',
            'v167_route': 'SMC_ORDER_BLOCK',
        }
        # 1. Valid candidate -> returns (dict, 'OK') matching market_variant()
        v, reason = dna.market_variant_reason(base_c, series, now)
        self.assertIsNotNone(v)
        self.assertEqual(reason, 'OK')
        self.assertEqual(v, dna.market_variant(base_c, series, now))

        # 2. Entry slipped > 1 tick from ask -> explicit reason
        slipped = {**base_c, 'entry': 100.05}
        v2, r2 = dna.market_variant_reason(slipped, series, now)
        self.assertIsNone(v2)
        self.assertEqual(r2, 'V171_MKT_ENTRY_SLIPPED_FROM_QUOTE')

        # 3. Not MARKET -> explicit reason
        lim = {**base_c, 'order_type': 'LIMIT'}
        v3, r3 = dna.market_variant_reason(lim, series, now)
        self.assertIsNone(v3)
        self.assertEqual(r3, 'V171_MKT_NOT_MARKET_OR_NOT_READY')

        # 4. No H1 anchor inside 1.2%-3.0% band -> explicit reason
        tight_stop = {**base_c, 'stop': 99.8}  # old_stop tighter than H1 pivot => s*(old_stop-stop) > 0, test far anchor
        no_h1_series = _series(now, base=100.0)
        no_h1_series[3] = [
            SimpleNamespace(ts=b.ts, open=100.0, high=100.2, low=99.8, close=100.0)
            for b in no_h1_series[3]
        ]
        v4, r4 = dna.market_variant_reason(tight_stop, no_h1_series, now)
        self.assertIsNone(v4)
        self.assertEqual(r4, 'V171_MKT_NO_H1_ANCHOR_IN_BAND')

    def test_passive_summary_counts_substitutions_and_symmetry(self):
        book = {}
        mdiag.record_variant(book, symbol='SOL_USDT', route='SMC_ORDER_BLOCK', side=1,
                             raw_order_type='MARKET', had_limit=True, had_market=False,
                             drop_reason='V171_MKT_NO_H1_ANCHOR_IN_BAND')
        mdiag.record_variant(book, symbol='SOL_USDT', route='LOCAL_M5_BOS', side=-1,
                             raw_order_type='MARKET', had_limit=False, had_market=True,
                             drop_reason='OK')
        mdiag.record_admission_block(book, side=1, route='ST_M15_CONTROL',
                                     reason='V171_NONPREF_MARKET_NEEDS_PROOF')
        snap = mdiag.summary(book)
        self.assertEqual(snap['raw_market_seen'], 2)
        self.assertEqual(snap['market_retained'], 1)
        self.assertEqual(snap['market_substituted_to_limit'], 1)
        self.assertEqual(snap['market_dropped_total'], 0)
        self.assertEqual(snap['variant_drop_reasons']['V171_MKT_NO_H1_ANCHOR_IN_BAND'], 1)
        self.assertEqual(snap['admission_blocks']['V171_NONPREF_MARKET_NEEDS_PROOF'], 1)
        self.assertEqual(snap['sides']['LONG'], 1)
        self.assertEqual(snap['sides']['SHORT'], 1)


# Frozen prepatch native function, exact source from baseline e79f5301.
_BASELINE_NATIVE = "def market_variant(c,series,now):\n    \"\"\"Keep an independently READY MARKET signal, not a converted pending LIMIT.\n    Same confirmed H1 anchors, stop band, spread and cost requirements as DNA.\n    Rebuild TP for the actual executable entry; never chase a displaced level.\n    \"\"\"\n    if c.get('order_type')!='MARKET' or c.get('status')!='READY' or c.get('rejection_codes'):return None\n    try:\n        s=int(c['side']);tick=float(c['tick']);bid=float(c['bid']);ask=float(c['ask']);old_stop=float(c['stop']);old_entry=float(c['entry'])\n        if s not in (-1,1) or not all(math.isfinite(v) and v>0 for v in (tick,bid,ask,old_stop,old_entry)) or bid>ask:return None\n        q=ask if s==1 else bid;e=directional_round(q,tick,s)\n        if abs(old_entry-q)>tick*1.01 or s*(e-old_stop)<=0:return None\n    except (KeyError,ValueError,TypeError,OverflowError):return None\n    five=complete(series[1],300000,now);hour=complete(series[3],3600000,now)\n    if not contiguous(five,300000,16) or not contiguous(hour,3600000,12) or now-five[-1].ts-300000>=300000 or now-hour[-1].ts-3600000>=3600000:return None\n    ah=scale(hour)\n    if not ah:return None\n    stops=[]\n    for anchor,known in _pivots(hour[-96:],s,3600000):\n        stop=directional_round(anchor-s*max(2*tick,.1*ah),tick,-s);d=s*(e-stop)\n        if stop>0 and H1_STOP_MIN-1e-10<=d/e<=H1_STOP_MAX+1e-10 and s*(old_stop-stop)>=-tick*1e-6 and s*((bid if s==1 else ask)-stop)>0 and ask-bid<=.20*d:\n            stops.append((d,stop,anchor,known))\n    if not stops:return None\n    d,stop,anchor,known=min(stops);cost=rates(c['symbol'],'MARKET')\n    # Original detector TP is preserved only if its structural level remains\n    # valid with the new stop. Otherwise potential_targets searches fresh zones.\n    tp=float(c['tp']);kind=c.get('target_kind')\n    if kind=='SMC_PLACEHOLDER' or not math.isfinite(tp) or s*(tp-e)<1.8*d:\n        tp=e+s*d;kind='SMC_PLACEHOLDER'\n    return {**c,**cost,'entry':e,'stop':stop,'risk':d,'tp':tp,'target_kind':kind,'order_type':'MARKET','maker_pullback':False,\n            'fee_rate':(cost['entry_fee_rate']+cost['exit_fee_rate'])/2,'slippage_rate':(cost['entry_slip_rate']+cost['exit_slip_rate'])/2,\n            'spread_cost_rate':st.EXTRA_SPREAD+(ask-bid)/(2*e),'v1684_entry_optimizer':True,'structural_anchor':anchor,\n            'v171_entry':{'kind':'MARKET_H1_CONFIRMED','level':e,'known':now,'h1_anchor':anchor,'h1_known':known}}\n"
def _baseline_native():
    scope=dict(vars(dna))
    exec(compile(_BASELINE_NATIVE,'<frozen prepatch market_variant>','exec'),scope)
    return scope['market_variant']

class TestNativeVariantParity(unittest.TestCase):
    def test_both_sides_and_rejection_branches_preserve_exact_candidate(self):
        now=1_798_100_000_000
        old=_baseline_native()
        for side in (1,-1):
            s=_series(now,base=100.)
            if side==-1:
                for series in s:
                    for b in series:
                        b.high,b.low=200.-b.low,200.-b.high
            c={'symbol':'SOL_USDT','order_type':'MARKET','status':'READY','rejection_codes':[],
               'side':side,'tick':.01,'bid':100. if side==-1 else 99.99,'ask':100. if side==1 else 100.01,
               'entry':100.,'stop':100.-side,'tp':100.+5*side,'target_kind':'V1684_CONFIRMED_ZONE','v167_route':'SMC_ORDER_BLOCK'}
            mutations=({}, {'status':'WATCH'}, {'order_type':'LIMIT'}, {'rejection_codes':['BLOCK']}, {'bid':0.},
                {'ask':float('nan')}, {'tick':0.}, {'side':0}, {'entry':100.+side*.04},
                {'stop':100.+side}, {'stop':100.-side*4.}, {'tp':100.+side*.2}, {'target_kind':'SMC_PLACEHOLDER'},
                {'ask':99.}, {'bid':101.}, {'entry':None}, {'tp':float('nan')})
            self.assertIsNotNone(old(c,s,now))
            for change in mutations:
                row={**c,**change}
                with self.subTest(side=side,change=change):
                    expected=old(row,s,now)
                    variant,reason=dna.market_variant_reason(row,s,now)
                    self.assertEqual(expected,variant)
                    self.assertEqual(expected,dna.market_variant(row,s,now))
                    self.assertEqual(reason=='OK',expected is not None)
            for series in (s[:1]+[[]]+s[2:],s[:3]+[[]],s[:1]+[s[1][:-1]]+s[2:],s[:3]+[s[3][:-1]]):
                expected=old(c,series,now)
                variant,reason=dna.market_variant_reason(c,series,now)
                self.assertEqual(expected,variant)
                self.assertEqual(expected,dna.market_variant(c,series,now))
                self.assertEqual(reason=='OK',expected is not None)


if __name__ == '__main__':
    unittest.main()
