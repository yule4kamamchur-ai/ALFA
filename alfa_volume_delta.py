"""Causal order-only volume-delta feature, never a trading gate.

The caller supplies the native per-symbol flow snapshot already in this cycle.
No exchange I/O, no raw tape access, no lookahead and no candidate mutation.
The existing native imbalance is price×contracts weighted, not literal
contract volume. Its source and units must remain distinct from candle proxy.
"""
import math
import re
from mexc_microstructure_v164 import parse_deals
from mexc_early_v1687 import is_break_retest_candidate

POLICY='ALFA_VOLUME_DELTA_RANK_V1'
TRADE_MAX_AGE_MS=30_000
MIN_TRADE_COUNT=3  # Sparse sample fallback, not a trading threshold.
MAX_TRADE_COUNT=100
ATR_PERIOD=14
TF_STEPS={'M1':(0,60_000),'M5':(1,300_000),'M15':(2,900_000),
          'H1':(3,3_600_000),'H4':(4,14_400_000)}
ROUTES=frozenset(('SMC_FVG','SMC_ORDER_BLOCK','BREAKOUT_RETEST'))


def _number(v):
    return type(v) in (int,float) and -1e100<v<1e100 and math.isfinite(v)


def _stamp(v):
    return type(v) is int and 0<v<=10**16


def _unknown(reason):
    return dict(delta_policy=POLICY,delta_source='UNKNOWN',delta_unit=None,
                delta_ratio=None,delta_score=None,delta_ts=None,
                delta_age_ms=None,delta_reason=reason)


def _feature(value,side,source,unit,ts,now,**detail):
    if not _number(value):
        return _unknown('NUMERIC_UNAVAILABLE')
    # Directional preference in [0,1], deliberately separate from raw index.
    # This is a rank feature, not an empirically calibrated probability.
    return dict(delta_policy=POLICY,delta_source=source,delta_unit=unit,
                delta_ratio=float(value),delta_score=.5*(1.+side*max(-1.,min(1.,value))),
                delta_ts=ts,delta_age_ms=now-ts,delta_reason=None,**detail)


def _eligible(candidate,now):
    # Specific SMC setup identity takes precedence over generic family.
    names=(candidate.get('setup'),candidate.get('v167_route'))
    if any(isinstance(x,str) and x.startswith('SMC_') and x not in ROUTES for x in names):
        return False
    if any(isinstance(x,str) and x in ROUTES for x in names):return True
    # PR123 occupies the existing BOS setup, not a generic family name. Use
    # its native receipt validator; ordinary BOS/family labels are ineligible.
    return (is_break_retest_candidate(candidate)
            and candidate['v168_market_break_retest']['quote_ts']<=now)


def _trade(candidate,snap,now):
    if not isinstance(snap,dict) or snap.get('deals_error'):
        return None
    symbol=candidate.get('symbol')
    if (type(symbol) is not str or re.fullmatch(r'[A-Z0-9]{1,24}_USDT',symbol) is None
            or snap.get('symbol')!=symbol):
        return None
    source=snap.get('trade_ts');received=snap.get('trade_received_ts')
    window=snap.get('trade_window_ms');count=snap.get('trade_count')
    imbalance=snap.get('trade_imbalance')
    if (not _stamp(source) or not _stamp(received)
            or not 0<source<=received<=now
            or type(window) is not int or not 0<=window<=TRADE_MAX_AGE_MS
            or not 0<source-window<=source or now-(source-window)>TRADE_MAX_AGE_MS
            or type(count) is not int or not MIN_TRADE_COUNT<=count<=MAX_TRADE_COUNT
            or not _number(imbalance) or not -1<=imbalance<=1):
        return None
    return _feature(imbalance,candidate['side'],'DEALS_PRICE_X_CONTRACTS',
                    'NORMALIZED_NOTIONAL_DELTA',source,now,
                    delta_trade_count=count,delta_trade_window_ms=window,
                    delta_received_ts=received)



def aggregate_contract_volume(payload,parsed_tape,now_ms):
    """Pure, optional same-response observer for literal accepted contracts.

    Call only with the exact already received deals payload and native parser
    result bound to the caller's request symbol (the exchange rows do not
    encode a symbol). Recompute the native tape witness before summing the
    same accepted v quantities. No raw row retention, exchange requests,
    native parser/result mutation or admission authority. A standalone
    aggregate is not consumed by delta_features or the ranking path.
    """
    try:
        if (not isinstance(parsed_tape,dict) or not _stamp(now_ms)
                or _trade({'symbol':parsed_tape.get('symbol'),'side':1},parsed_tape,now_ms) is None
                or type(payload) is not dict
                or ('success' in payload and payload['success'] is not True)
                or ('code' in payload and not (type(payload['code']) is int and payload['code']==0
                                               or type(payload['code']) is str and payload['code']=='0'))):
            return None
        rows=payload.get('data')
        if (type(rows) is not list or not 0<len(rows)<=MAX_TRADE_COUNT
                or any(type(r) is not dict or type(r.get('t')) is not int or r['t']<=0
                       or type(r.get('T')) is not int or type(r.get('M',2)) is not int
                       or any(type(r.get(k)) not in (int,float,str) for k in ('p','v'))
                       for r in rows)):
            return None
        received=parsed_tape['trade_received_ts']
        witness=parse_deals(payload,received)
        fields=('trade_received_ts','trade_ts','trade_count','trade_window_ms','trade_imbalance')
        if any(witness[k]!=parsed_tape.get(k) for k in fields):
            return None
        buy=[];sell=[]
        for row in rows:
            # Same native accepted filters and ordering, no side/count proxy.
            if not 0<=received-row['t']<=TRADE_MAX_AGE_MS:continue
            if row['T'] not in (1,2) or row.get('M',2)==1:continue
            price,quantity=float(row['p']),float(row['v'])
            if not all(math.isfinite(v) and v>0 for v in (price,quantity)):
                return None
            (buy if row['T']==1 else sell).append(quantity)
        if len(buy)+len(sell)!=witness['trade_count']:
            return None
        b,s=math.fsum(buy),math.fsum(sell)
        total=b+s
        if not all(_number(v) for v in (b,s,total)) or total<=0:
            return None
        ratio=b/s if s>0 else None
        if ratio is not None and not _number(ratio):return None
        return dict(volume_source='DEALS_CONTRACT_VOLUME',volume_unit='CONTRACTS',
                    symbol=parsed_tape['symbol'],buy_contract_volume=b,
                    sell_contract_volume=s,buy_sell_volume_ratio=ratio,
                    contract_volume_delta_ratio=(b-s)/total,
                    volume_side='BUY_ONLY' if s==0 else 'SELL_ONLY' if b==0 else 'TWO_SIDED',
                    **{k:witness[k] for k in fields})
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        return None


def _bar(b):
    # Native Bar objects only. OHLC bounds and strict positive prices.
    vals=(b.open,b.high,b.low,b.close)
    if (not _stamp(b.ts) or not all(_number(x) and x>0 for x in vals)
            or not b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high):
        return False
    return True


def _candle(candidate,series,now):
    tf=candidate.get('trigger_tf');trigger=candidate.get('trigger_ts')
    known=candidate.get('signal_known_ts')
    if (type(tf) is not str or tf not in TF_STEPS or not _stamp(trigger) or not _stamp(known)
            or not isinstance(series,(tuple,list))):
        return _unknown('CONFIRMATION_CLOCK_UNKNOWN')
    idx,step=TF_STEPS[tf]
    close_ts=trigger+step
    if trigger%step!=0 or idx>=len(series) or not close_ts<=known<=now:
        return _unknown('CONFIRMATION_CLOCK_UNKNOWN')
    rows=series[idx]
    if not isinstance(rows,(list,tuple)):
        return _unknown('CANDLE_SOURCE_UNKNOWN')
    try:
        # Need 15 preceding bars (14 true ranges, each previous close) plus
        # exactly the confirmed trigger. Ignore all strictly later bars even
        # when appended to a replay; no latest-bar or partial-bar substitution.
        wanted={trigger-i*step for i in range(ATR_PERIOD+2)}
        selected={}
        for b in rows:
            if b.ts not in wanted:continue
            if b.ts in selected or not _bar(b) or b.ts+step>known:
                return _unknown('CANDLE_PREFIX_INVALID')
            selected[b.ts]=b
        if set(selected)!=wanted:
            return _unknown('CANDLE_PREFIX_INCOMPLETE')
        ordered=[selected[k] for k in sorted(wanted)]
        prev=ordered[:-1];bar=ordered[-1]
        atr=math.fsum(max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
                      for a,b in zip(prev,prev[1:]))/ATR_PERIOD
        span=bar.high-bar.low
        if not _number(atr) or atr<=0 or not _number(span) or span<=0:
            return _unknown('CANDLE_ATR_OR_RANGE_UNKNOWN')
        index=((bar.close-bar.open)/span)*(span/atr)
        return _feature(index,candidate['side'],'CANDLE_PROXY','BODY_ATR_INDEX',
                        close_ts,now,delta_tf=tf,delta_atr_period=ATR_PERIOD)
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        return _unknown('CANDLE_SOURCE_UNKNOWN')


def delta_features(candidate,series,instrument,now_ms):
    """Return a typed rank feature for SMC FVG / OB and breakout-retest only."""
    if (not isinstance(candidate,dict) or not _stamp(now_ms)
            or type(candidate.get('side')) is not int or candidate.get('side') not in (-1,1)
            or not _stamp(candidate.get('signal_known_ts'))
            or candidate['signal_known_ts']>now_ms):
        return _unknown('CANDIDATE_UNAVAILABLE')
    if not _eligible(candidate,now_ms):
        return {**_unknown('ROUTE_OUT_OF_SCOPE'),'delta_source':'NOT_APPLICABLE'}
    value=_trade(candidate,instrument,now_ms)
    return value if value is not None else _candle(candidate,series,now_ms)
