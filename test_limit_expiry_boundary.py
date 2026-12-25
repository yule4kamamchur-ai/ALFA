"""Native primary delayed-quote TTL boundary: exact observed quote, no retrofill."""
import unittest
import hashlib
import json
from copy import deepcopy
import mexc_lifecycle as lc
import mexc_lifecycle_v172_carry as carry
from mexc_pending_priority import diagnostics_scope

STEP=60_000
PLACED=1_000_000
EXPIRY=1_900_000
CURSOR=1_860_000
QT=1_895_000
NOW=1_925_000
POLICY='ALFA_PRIMARY_ADAPTIVE_LEVERAGE_1_10_V2'

def _round(price,tick):
    return round(round(price/tick)*tick,8)

def _order(side=1,cursor=CURSOR):
    a=dict(phase='PENDING_LIMIT',symbol='APT_USDT',order_type='LIMIT',side=side,
        alpha_profile='V168_PROFIT_5_7',entry=.3531,stop=.3459 if side==1 else .3603,
        tp=.3678 if side==1 else .3384,tick=.0001,placed_ts=PLACED,processed_until_ts=cursor,
        expires_ts=EXPIRY,alpha_limit_strict=True,v171_runner=False,quality='OBSERVED_M1',
        signal_id='APT_NATIVE_BOUNDARY_TEST',signal_event_key='APT_NATIVE_EVENT_TEST')
    a.update(initial_stop=a['stop'],risk=abs(a['entry']-a['stop']))
    w=dict(policy=POLICY,verified_ts=PLACED,candidate={k:a[k] for k in ('symbol','side','order_type','signal_id','signal_event_key','entry','stop','tp')})
    a['sizing']=dict(primary_leverage_policy=POLICY,primary_leverage_witness=w,
        primary_leverage_witness_sha256=hashlib.sha256(json.dumps(w,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())
    return a

def _item(side=1,qt=QT,price=None,bars=()):
    p=(.3530 if side==1 else .3532) if price is None else price
    return dict(symbol='APT_USDT',tick=.0001,trend_tick_valid=True,quote_valid=True,
        quote_ts=qt,candles_1m=list(bars),price=p,
        ask=p if side==1 else round(p+.0001,4),bid=p if side==-1 else round(p-.0001,4))

def _bar(ts,o,h,l,c):
    return dict(t=ts//1000,o=o,h=h,l=l,c=c)

class TestLimitExpiryBoundary(unittest.TestCase):
    def _paths(self):
        return (lc._advance_v1712,carry.advance)

    def _advance(self,fn,a,item,now=NOW,diag=False):
        with diagnostics_scope(diag):
            return fn(a,item,now,round_price=_round)

    def _assert_fill(self,fn,side,bars=(),diag=False):
        a=_order(side)
        self.assertIsNone(self._advance(fn,a,_item(side,bars=bars),diag=diag))
        self.assertEqual(a['phase'],'OPEN')
        self.assertEqual(a['opened_ts'],QT)
        self.assertEqual(a['expires_ts'],EXPIRY)
        self.assertEqual(a['entry'],.3531)
        self.assertEqual(a['stop'],a['initial_stop'])
        self.assertEqual(a['processed_until_ts'],QT)
        return a

    def test_delayed_valid_quote_both_directions(self):
        for fn in self._paths():
            for side in (1,-1):
                with self.subTest(engine=fn.__module__,side=side):
                    self._assert_fill(fn,side)

    def test_expiry_straddling_bar_uses_quote_not_ohlc(self):
        crossing=_bar(CURSOR,.3531,.4,.3,.3531)
        for fn in self._paths():
            for side in (1,-1):
                with self.subTest(engine=fn.__module__,side=side):
                    a=self._assert_fill(fn,side,[crossing])
                    self.assertFalse(a.get('data_gap',False))
                    # A straddling wick (even both fill and TP/SL) is not evidence.
                    a=_order(side)
                    q=_item(side,price=.3531,bars=[crossing])
                    r=self._advance(fn,a,q)
                    self.assertEqual(r['reason'],'LIMIT_EXPIRED')
                    self.assertEqual(r['closed_ts'],EXPIRY)
                    self.assertEqual(a['phase'],'PENDING_LIMIT')

    def test_full_earlier_missed_target_precedence(self):
        for fn in self._paths():
            for side,bar in ((1,_bar(CURSOR-STEP,.354,.365,.354,.364)),(-1,_bar(CURSOR-STEP,.352,.352,.340,.341))):
                a=_order(side,cursor=CURSOR-STEP)
                r=self._advance(fn,a,_item(side,bars=[bar]))
                self.assertEqual(r['reason'],'LIMIT_MISSED_TARGET')
                self.assertEqual(r['closed_ts'],CURSOR)
                self.assertEqual(a['phase'],'PENDING_LIMIT')

    def test_full_earlier_fill_precedence(self):
        for fn in self._paths():
            for side,bar in ((1,_bar(CURSOR-STEP,.3531,.354,.3530,.3533)),(-1,_bar(CURSOR-STEP,.3531,.3532,.3529,.3530))):
                a=_order(side,cursor=CURSOR-STEP)
                r=self._advance(fn,a,_item(side,bars=[bar]))
                self.assertIsNone(r)
                self.assertEqual(a['phase'],'OPEN')
                self.assertEqual(a['opened_ts'],CURSOR)

    def test_invalid_or_off_tick_delayed_quote_expires(self):
        for fn in self._paths():
            for side in (1,-1):
                for label,change in (
                    ('invalid',{'quote_valid':False}),('missing_ts',{'quote_ts':None}),
                    ('bad_type',{'quote_ts':str(QT)}),('exact_expiry',{'quote_ts':EXPIRY}),
                    ('after_expiry',{'quote_ts':EXPIRY+1}),('future',{'quote_ts':NOW+1}),
                    ('stale',{'quote_ts':NOW-60001}),('missing_ask',{'ask':None}),
                    ('missing_bid',{'bid':None}),('crossed',{'bid':.355,'ask':.352}),
                    ('nan',{'ask':float('nan')}),('bad_tick',{'tick':.0002}),
                    ('off_grid',{'ask':.3530000000001}),('touch_only',_item(side,price=.3531)),
                    ('wrong_symbol',{'symbol':'SOL_USDT'}),('unverified_tick',{'trend_tick_valid':False})):
                    with self.subTest(engine=fn.__module__,side=side,label=label):
                        a=_order(side);q=_item(side);q.update(change)
                        if label=='missing_ts':q.pop('quote_ts')
                        r=self._advance(fn,a,q)
                        self.assertEqual(r['reason'],'LIMIT_EXPIRED')
                        self.assertEqual(a['phase'],'PENDING_LIMIT')

    def test_causal_coverage_cursor_and_witness_fail_closed(self):
        for fn in self._paths():
            for label,mutate in (
                ('cursor_after_quote',lambda a:a.update(processed_until_ts=QT+1)),
                ('missing_full_bar',lambda a:a.update(processed_until_ts=CURSOR-STEP)),
                ('gap',lambda a:a.update(data_gap=True)),
                ('wrong_scope',lambda a:a.update(alpha_profile='RESEARCH')),
                ('paired',lambda a:a.update(v178_pair=True)),
                ('shadow',lambda a:a.update(source='SHADOW')),
                ('missing_witness',lambda a:a.update(sizing={})),
                ('mutated_witness',lambda a:a['sizing']['primary_leverage_witness']['candidate'].update(entry=.3530)),
            ):
                with self.subTest(engine=fn.__module__,label=label):
                    a=_order();mutate(a)
                    r=self._advance(fn,a,_item())
                    self.assertEqual(r['reason'],'LIMIT_EXPIRED')
                    self.assertEqual(a['phase'],'PENDING_LIMIT')

    def test_no_repeat_fill_and_passive_diag_independent(self):
        for fn in self._paths():
            for diag in (False,True):
                a=self._assert_fill(fn,1,diag=diag)
                self.assertIsNone(self._advance(fn,a,_item(),now=NOW+1,diag=diag))
                self.assertEqual(a['opened_ts'],QT)
                self.assertEqual(a['phase'],'OPEN')

    def test_actual_APT_six_ticks_not_fill(self):
        for fn in self._paths():
            a=_order()
            # This uses only the reported closest M1/quote level as a test input,
            # not a historical fill reconstruction.
            r=self._advance(fn,a,_item(1,price=.3537))
            self.assertEqual(r['reason'],'LIMIT_EXPIRED')
            self.assertEqual(a['phase'],'PENDING_LIMIT')

if __name__=='__main__':
    unittest.main()
