import copy
from collections import namedtuple
import unittest
from mexc_microstructure_v164 import parse_deals
from mexc_early_v1687 import BOS,BREAK_RETEST
from mexc_direction import signal_event_key
import alfa_volume_delta as delta

Bar = namedtuple('Bar','ts open high low close volume')
STEP=60_000
T0=1_800_000_000_000
TRIGGER=T0+15*STEP
KNOWN=TRIGGER+STEP
NOW=KNOWN+500


def candidate(side=1,route='SMC_FVG',family='BREAKOUT_RETEST',tf='M1'):
    return dict(setup=route,v167_route=route,family=family,symbol='APT_USDT',
                side=side,trigger_tf=tf,trigger_ts=TRIGGER,signal_known_ts=KNOWN)


def bars(*,trigger_close=103.0):
    rows=[Bar(T0+i*STEP,100.,101.,99.,100.,1.) for i in range(15)]
    rows.append(Bar(TRIGGER,100.,104.,99.,trigger_close,1.))
    return rows


def series(rows=None):
    return (bars() if rows is None else rows,[],[],[],[])


def real_tape():
    return {'symbol':'APT_USDT',**parse_deals({'data':[
        {'t':NOW-400,'T':1,'p':3,'v':4,'M':2},
        {'t':NOW-300,'T':1,'p':1,'v':1,'M':2},
        {'t':NOW-200,'T':2,'p':2,'v':3,'M':2},
        {'t':NOW-100,'T':2,'p':1,'v':1,'M':1},
        {'t':NOW+100,'T':1,'p':9,'v':99,'M':2}]},NOW)}


class VolumeDelta(unittest.TestCase):
    def test_native_notional_not_trade_count_ratio_side_symmetry(self):
        tape=real_tape()
        before=copy.deepcopy(tape)
        for side,want in ((1,.65),(-1,.35)):
            r=delta.delta_features(candidate(side),series(),tape,NOW)
            self.assertEqual(r['delta_source'],'DEALS_PRICE_X_CONTRACTS')
            self.assertEqual(r['delta_unit'],'NORMALIZED_NOTIONAL_DELTA')
            self.assertAlmostEqual(r['delta_ratio'],(13.-6.)/19.)
            self.assertAlmostEqual(r['delta_score'],.5*(1+side*7/19))
            self.assertEqual(r['delta_age_ms'],200)
        self.assertEqual(tape,before)

    def test_proxy_exact_formula_clipped_score_only(self):
        for close,ratio in ((103.,1.5),(99.,-.5),(100.,0.)):
            for side in (1,-1):
                r=delta.delta_features(candidate(side),series(bars(trigger_close=close)),{},NOW)
                self.assertEqual(r['delta_source'],'CANDLE_PROXY')
                self.assertEqual(r['delta_unit'],'BODY_ATR_INDEX')
                self.assertAlmostEqual(r['delta_ratio'],ratio)
                self.assertAlmostEqual(r['delta_score'],.5*(1+side*max(-1.,min(1.,ratio))))
                self.assertEqual(r['delta_ts'],KNOWN)
                self.assertEqual(r['delta_age_ms'],500)

    def test_sparse_and_noncausal_deals_fallback_never_count_proxy(self):
        tape=real_tape()
        invalid=[
            {**tape,'trade_count':1},
            {**tape,'trade_imbalance':None},
            {**tape,'trade_imbalance':1.1},
            {**tape,'trade_imbalance':float('nan')},
            {**tape,'trade_received_ts':NOW+1},
            {**tape,'trade_ts':NOW+1},
            {**tape,'trade_ts':NOW-30001},
            {**tape,'trade_window_ms':30001},
            {**tape,'deals_error':'broken'}]
        for snap in invalid:
            with self.subTest(snap=snap):
                self.assertEqual(delta.delta_features(candidate(),series(),snap,NOW)['delta_source'],'CANDLE_PROXY')
                self.assertIsNone(delta.delta_features(candidate(),series([]),snap,NOW)['delta_ratio'])

    def test_confirmed_trigger_prefix_future_append_invariance(self):
        original=bars()
        ref=delta.delta_features(candidate(),series(original),{},NOW)
        extra=Bar(TRIGGER+STEP,999.,1000.,500.,999.,123.)
        self.assertEqual(delta.delta_features(candidate(),series(original+[extra]),{},NOW+10_000),{**ref,'delta_age_ms':10_500})
        c=candidate();c['signal_known_ts']=KNOWN-1
        self.assertEqual(delta.delta_features(c,series(original),{},NOW)['delta_source'],'UNKNOWN')
        c=candidate();c['trigger_ts']+=STEP
        self.assertEqual(delta.delta_features(c,series(original+[extra]),{},NOW)['delta_source'],'UNKNOWN')
        self.assertEqual(delta.delta_features(candidate(),series(original[1:]),{},NOW)['delta_source'],'UNKNOWN')
        self.assertEqual(delta.delta_features(candidate(),series(original[:3]+original[4:]),{},NOW)['delta_source'],'UNKNOWN')
        self.assertEqual(delta.delta_features(candidate(),series(original+[original[-1]]),{},NOW)['delta_source'],'UNKNOWN')

    def test_scope_and_invalid_values(self):
        for route,family,allowed in [('SMC_ORDER_BLOCK','BREAKOUT_RETEST',True),
                                     ('BREAKOUT_RETEST','BREAKOUT_RETEST',True),
                                     ('LEGACY_BREAK_RETEST','BREAKOUT_RETEST',False),
                                     ('SMC_ACCUMULATION','BREAKOUT_RETEST',False),
                                     ('SMC_SWEEP_MSS','LIQUIDITY_SWEEP',False),
                                     ('OTHER','MOMENTUM',False)]:
            r=delta.delta_features(candidate(route=route,family=family),series(),real_tape(),NOW)
            if not allowed:self.assertEqual(r['delta_source'],'NOT_APPLICABLE')
            self.assertEqual(r['delta_source']=='DEALS_PRICE_X_CONTRACTS',allowed)
            if not allowed:self.assertIsNone(r['delta_score'])
        # PR123 uses the native BOS model receipt and an exact event ID.
        c=candidate(route=BOS,family='EARLY_STRUCTURE_SHIFT')
        bk=TRIGGER-STEP
        c.update(order_type='MARKET',signal_event_key=signal_event_key(c['symbol'],c['side'],bk),
                 signal_id=f"{c['symbol']}:{c['side']}:{BREAK_RETEST}:{bk-300000}:{TRIGGER}:MARKET",
                 v168_market_break_retest=dict(model=BREAK_RETEST,break_ts=bk-300000,
                    break_known_ts=bk,retest_ts=TRIGGER,retest_known_ts=KNOWN,quote_ts=NOW))
        self.assertEqual(delta.delta_features(c,series(),{},NOW)['delta_source'],'CANDLE_PROXY')
        c['v168_market_break_retest']['quote_ts']=NOW+1
        self.assertIsNone(delta.delta_features(c,series(),{},NOW)['delta_score'])
        tape=real_tape();del tape['symbol']
        self.assertEqual(delta.delta_features(candidate(),series(),tape,NOW)['delta_source'],'CANDLE_PROXY')
        self.assertEqual(delta.delta_features(candidate(),series(),{**real_tape(),'symbol':'NEAR_USDT'},NOW)['delta_source'],'CANDLE_PROXY')
        shifted=[x._replace(ts=x.ts+1) for x in bars()]
        c=candidate();c['trigger_ts']+=1;c['signal_known_ts']+=1
        self.assertIsNone(delta.delta_features(c,series(shifted),{},NOW)['delta_score'])
        c=candidate();c['trigger_tf']=[]
        self.assertIsNone(delta.delta_features(c,series(),{},NOW)['delta_score'])
        c=candidate();c['side']=True
        self.assertIsNone(delta.delta_features(c,series(),{},NOW)['delta_score'])
        original=bars()
        for bad in [original[-1]._replace(high=99.),original[-1]._replace(high=float('inf')),
                    original[-1]._replace(open=0.),original[-1]._replace(close=float('nan'))]:
            self.assertIsNone(delta.delta_features(candidate(),series(original[:-1]+[bad]),{},NOW)['delta_ratio'])
        flat=[x._replace(high=100.,low=100.,close=100.) for x in original[:15]]
        self.assertIsNone(delta.delta_features(candidate(),series(flat+[original[-1]]),{},NOW)['delta_score'])


    def test_exact_volume_aggregate_separate_from_notional_no_mutation(self):
        payload={'success':True,'data':[
            {'t':NOW-400,'T':1,'p':3,'v':4,'M':2},
            {'t':NOW-300,'T':1,'p':1,'v':1,'M':2},
            {'t':NOW-200,'T':2,'p':2,'v':3,'M':2},
            {'t':NOW-100,'T':2,'p':100,'v':100,'M':1},
            {'t':NOW+100,'T':1,'p':9,'v':99,'M':2},
            {'t':NOW-30001,'T':1,'p':1,'v':999.,'M':2}]}
        snap={'symbol':'APT_USDT',**parse_deals(payload,NOW)}
        before=copy.deepcopy((payload,snap))
        r=delta.aggregate_contract_volume(payload,snap,NOW)
        self.assertEqual((r['buy_contract_volume'],r['sell_contract_volume']),(5.,3.))
        self.assertEqual(r['buy_sell_volume_ratio'],5./3.)
        self.assertEqual(r['contract_volume_delta_ratio'],.25)
        self.assertEqual(r['volume_side'],'TWO_SIDED')
        self.assertEqual(r['volume_source'],'DEALS_CONTRACT_VOLUME')
        self.assertEqual(r['volume_unit'],'CONTRACTS')
        self.assertEqual(r['trade_count'],snap['trade_count'])
        self.assertAlmostEqual(snap['trade_imbalance'],7./19.)
        self.assertEqual((payload,snap),before)
        for bad in ({**snap,'trade_count':4},{**snap,'trade_ts':snap['trade_ts']-1},
                    {**snap,'trade_imbalance':0.0},{**snap,'trade_received_ts':NOW+1}):
            self.assertIsNone(delta.aggregate_contract_volume(payload,bad,NOW))
        self.assertIsNone(delta.aggregate_contract_volume(payload,snap,NOW+30_001))
        self.assertIsNone(delta.aggregate_contract_volume({'success':False,'data':payload['data']},snap,NOW))
        self.assertIsNone(delta.aggregate_contract_volume(payload,{k:v for k,v in snap.items() if k!='symbol'},NOW))

    def test_contract_volume_one_sided_and_sparse(self):
        for side,want_ratio,want_delta,label in ((1,None,1.,'BUY_ONLY'),(2,0.,-1.,'SELL_ONLY')):
            payload={'data':[{'t':NOW-100*(i+1),'T':side,'p':1.,'v':1.+i} for i in range(3)]}
            tape={'symbol':'APT_USDT',**parse_deals(payload,NOW)}
            r=delta.aggregate_contract_volume(payload,tape,NOW)
            self.assertEqual(r['buy_sell_volume_ratio'],want_ratio)
            self.assertEqual(r['contract_volume_delta_ratio'],want_delta)
            self.assertEqual(r['volume_side'],label)
            payload['data'].pop()
            tape={'symbol':'APT_USDT',**parse_deals(payload,NOW)}
            self.assertIsNone(delta.aggregate_contract_volume(payload,tape,NOW))

if __name__=='__main__':
    unittest.main()
