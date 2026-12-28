"""Owner-gated H1 Flag + RelVol nomination. No I/O, order or ledger capability.

Detection frozen from PR181 (813fe9ab); native execution uses the actual
quote, normal protected admission and existing lifecycle, not a replay fill.
"""
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from math import isfinite
import os

MODEL = 'H1_FLAG_RELVOL'
TARGET = 'H1_FLAG_RELVOL_2R'
PERSISTED_SCHEMA = 'MEXC_V1711_ALT_H1_FLAG_RELVOL_BASE'
SWITCH = 'ALFA_FLAG_RELVOL_ENABLED'
HOUR = 3600000
BTC_KEY = ('BTC_USDT', 'Min60')
BTC_LEGACY_COUNT = 40
BTC_FLAG_COUNT = 500
_FIELDS = ('symbol','side','setup','signal_id','signal_event_key','order_type',
           'entry','stop','risk','tp','target_kind','signal_known_ts','trigger_tf',
           'quote_ts','bid','ask','tick')


def enabled():
    return os.getenv(SWITCH) == 'true'


def scanner_enabled(primary_profit):
    return (primary_profit is True and enabled()
            and os.getenv('ALFA_ATLAS_NATIVE_ALLOWED') == 'true'
            and os.getenv('GITHUB_REPOSITORY')=='yule4kamamchur-ai/ALFA'
            and os.getenv('GITHUB_REPOSITORY_ID')=='1503999681'
            and os.getenv('GITHUB_ACTIONS')=='true'
            and os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and os.getenv('GITHUB_REF')=='refs/heads/main'
            and os.getenv('GITHUB_REF_PROTECTED')=='true'
            and os.getenv('GITHUB_RUN_ATTEMPT')=='1')


def legacy_btc_prefix(rows, cut):
    """Reconstruct original count40+10 query's inclusive timestamp window."""
    start = (cut//1000 - (BTC_LEGACY_COUNT+10)*3600)*1000
    return [b for b in rows if b.ts >= start]


def packed_bars(raw, bar_type):
    # Do not use the old display adapter that substitutes zero for absent volume.
    try:
        if not isinstance(raw,list):return []
        out=[]
        for b in raw:
            if (not isinstance(b,dict) or type(b.get('t')) is not int
                    or any(type(b.get(k)) not in (float,int) or not isfinite(b[k]) for k in 'ohlcv')):
                return []
            out.append(bar_type(b['t']*1000,b['o'],b['h'],b['l'],b['c'],b['v']))
        return out
    except (TypeError,ValueError,AttributeError,ArithmeticError,KeyError):
        return []


def _rows(rows, cutoff, minimum):
    # Raw scanner Bar objects only; require real finite closed contiguous input.
    clean=[]
    for b in rows:
        if type(b.ts) is not int or b.ts % HOUR or b.ts < 0:
            return []
        if b.ts+HOUR > cutoff:
            continue
        x=(b.open,b.high,b.low,b.close,b.volume)
        if any(type(v) not in (float,int) or not isfinite(v) for v in x):
            return []
        if not (0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high
                and b.volume>=0):
            return []
        if clean and b.ts != clean[-1].ts+HOUR:
            return []
        clean.append(b)
    return clean if (len(clean)>=minimum and clean[-1].ts+HOUR == cutoff//HOUR*HOUR) else []


def btc_feature(rows, now):
    """BTC EMA50, SMA seeded; only the received closed prefix is usable."""
    try:
        b=_rows(rows, now, 50)
        if not b:
            return {'status':'BTC_H1_WARMUP_OR_GAP','hours':0}
        ema=sum(x.close for x in b[:50])/50
        for x in b[50:]:
            ema+=2/51*(x.close-ema)
        return {'status':'OBSERVED','hours':len(b),'known':b[-1].ts+HOUR,
                'close':b[-1].close,'ema50':ema}
    except (TypeError,ValueError,AttributeError,ArithmeticError):
        return {'status':'BTC_H1_WARMUP_OR_GAP','hours':0}


def detect(rows, btc, now):
    """Frozen H1 detector, latest complete H1 only. No quote or lifecycle."""
    try:
        b=_rows(rows, now, 20)
        if not b:
            return None,'PAIR_H1_WARMUP_OR_GAP'
        known=b[-1].ts+HOUR
        if (btc.get('status')!='OBSERVED' or btc.get('known')!=known
                or type(btc.get('hours')) is not int or btc['hours']<50
                or any(type(btc.get(k)) not in (int,float) or not isfinite(btc[k]) or btc[k]<=0 for k in ('close','ema50'))):
            return None,'BTC_H1_WARMUP_OR_GAP'
        bar=b[-1]
        if bar.close==bar.open:
            return None,'FLAT_CANDLE'
        side=1 if bar.close>bar.open else -1
        atr=sum(max(y.high-y.low,abs(y.high-x.close),abs(y.low-x.close))
                for x,y in zip(b[-15:-1],b[-14:]))/14
        pole=side*(b[-6].close-b[-13].close)
        hi=max(x.high for x in b[-6:-1]);lo=min(x.low for x in b[-6:-1])
        vol=sum(x.volume for x in b[-20:])/20
        if (atr<=0 or vol<=0 or side*(btc['close']-btc['ema50'])<=0
                or pole<=0 or pole<2.5*atr or hi-lo>0.7*pole
                or bar.volume<1.5*vol or not (bar.close>hi if side==1 else bar.close<lo)):
            return None,'NO_FLAG_RELVOL'
        return dict(side=side,known=known,atr=atr,break_edge=hi if side==1 else lo,
                    relvol=bar.volume/vol,btc_hours=btc['hours']),'SIGNAL'
    except (TypeError,ValueError,AttributeError,ArithmeticError,KeyError):
        return None,'SOURCE_INVALID'


def _scope():
    import atlas_intraday
    return atlas_intraday._SCOPE.get()


def scope_enabled(now,book=None):
    s=_scope()
    return bool(enabled() and s and s.get('nominal_ms')==now
                and s.get('coexistence') is True and s.get('persistent_coexistence') is True
                and s.get('coexistence_admission') is True and s.get('two_phase') is True
                and (book is None or s.get('book') is book))


def identity(c):
    return tuple((type(c.get(k)),c.get(k)) for k in _FIELDS)


def marked(c):
    return (c.get('setup')==MODEL or c.get('v167_route')==MODEL
            or isinstance(c.get('v171_entry'),dict) and c['v171_entry'].get('kind')==MODEL)


def verified(c, now=None):
    s=_scope()
    if s is None:
        return False
    if now is None:now=s.get('nominal_ms')
    m=c.get('v171_entry')
    return (scope_enabled(now) and c.get('setup')==MODEL
            and c.get('v167_route',MODEL)==MODEL and c.get('status')=='READY'
            and not c.get('rejection_codes') and isinstance(m,dict) and m.get('kind')==MODEL
            and type(c.get('side')) is int and c['side'] in (-1,1) and m.get('flag_side')==('LONG' if c['side']==1 else 'SHORT')
            and (c.get('v171_runner') is not True or c.get('model_schema')==PERSISTED_SCHEMA)
            and s.get('flag_issued',{}).get(c.get('signal_id'))==(now,identity(c),dict(m)))


def _price_units(value, tick, side):
    return (Decimal(str(value))/tick).to_integral_value(rounding=ROUND_CEILING if side==1 else ROUND_FLOOR)


def nominate(base, h1, btc, now, consumed, spec, book):
    """One exact native MARKET geometry for an observed Flag; no rerouting."""
    if not scope_enabled(now,book):
        return [],'SCOPE_UNAVAILABLE'
    signal,reason=detect(h1,btc,now)
    if signal is None:return [],reason
    try:
        from mexc_direction import trigger_age_limit, signal_event_key
        from mexc_opportunity import rates, cost_r
        side=signal['side'];known=signal['known']
        if not 0<=now-known<trigger_age_limit('H1'):
            return [],'H1_SIGNAL_STALE'
        q=base['ask'] if side==1 else base['bid']
        if (base.get('quote_valid') is not True or base.get('analysis_fresh') is not True
                or base.get('trend_tick_valid') is not True or not base.get('contract_spec')
                or type(base.get('quote_ts')) is not int or not known<=base['quote_ts']<=now
                or not 0<=now-base['quote_ts']<=60000
                or any(type(base[k]) not in (int,float) or not isfinite(base[k]) or base[k]<=0
                       for k in ('bid','ask','tick')) or base['bid']>base['ask']
                or side*(q-signal['break_edge'])<=0):
            return [],'QUOTE_OR_BREAKOUT_INVALID'
        tick=Decimal(str(base['tick']))
        eu=_price_units(q,tick,side)
        e=eu*tick
        raw_d=max(Decimal('1.5')*Decimal(str(signal['atr'])),Decimal('.005')*e)
        du=(raw_d/tick).to_integral_value(rounding=ROUND_CEILING)
        stop=(eu-side*du)*tick;tp=(eu+side*2*du)*tick;risk=du*tick
        if (min(e,stop,tp,risk)<=0 or not Decimal(str(spec['min_stop_pct']))<=risk/e<=Decimal(str(spec['max_stop_pct']))
                or Decimal(str(base['ask']))-Decimal(str(base['bid']))>Decimal('.20')*risk):
            return [],'NATIVE_GEOMETRY_REJECTED'
        event=signal_event_key(base['symbol'],side,known)
        ident=f"{base['symbol']}:{side}:{MODEL}:H1:{known}"
        if ident in consumed or event in consumed:
            return [],'CONSUMED'
        fees=rates(base['symbol'],'MARKET')
        title='H1 Flag + RelVol'
        c={k:v for k,v in base.items() if not k.startswith(('v177_','v1684_','v1686_','v1688_','primary_target_','primary_alt_'))}
        for key in ('v171_runner','model_schema','context'):c.pop(key,None)
        c.update(fees)
        c.update(status='READY',status_ua=title,reason_ua=title,valid=True,rejection_codes=[],
                 side=side,side_ua='LONG' if side==1 else 'SHORT',entry=float(e),stop=float(stop),
                 risk=float(risk),tp=float(tp),rr=2.,order_type='MARKET',
                 setup=MODEL,v167_route=MODEL,setup_ua=title,family='FLAG_CONTINUATION',regime='TREND',
                 signal_id=ident,signal_event_key=event,signal_known_ts=known,trigger_tf='H1',
                 trigger_ts=known-HOUR,setup_timeframe='H1',trigger_offset=0,
                 score=82,structural_stop=float(stop),structural_anchor=float(stop),reference=q,
                 research_variant=None,alpha_limit_strict=True,limit_ttl_min=15,maker_pullback=False,
                 tp1_enabled=False,partial_pct=0.,time_stop_enabled=False,idea_review_enabled=False,
                 risk_multiplier=1.,target_kind=TARGET,trail_atr_m5=None,
                 fee_rate=(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,
                 slippage_rate=(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,
                 spread_cost_rate=.0004+(base['ask']-base['bid'])/(2*float(e)),
                 v171_entry=dict(kind=MODEL,flag_side='LONG' if side==1 else 'SHORT',known=known,
                                 atr=signal['atr'],relvol=signal['relvol'],btc_hours=signal['btc_hours']))
        c['net_rr']=c['net_rr_estimate']=2-cost_r(c,c['tp'],partial=False)
        _scope().setdefault('flag_issued',{})[ident]=(now,identity(c),dict(c['v171_entry']))
        return [c],'NOMINATED'
    except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError,OverflowError):
        return [],'SOURCE_INVALID'


def prioritize(queue, now):
    if not scope_enabled(now):return queue
    return sorted(queue,key=lambda c:not verified(c,now))


def report(nominations,selected,active,history):
    """Distinct native route + direction, only retained actual rows."""
    out={}
    for side,label in ((1,'LONG'),(-1,'SHORT')):
        def is_side(row):
            return row.get('v167_route')==MODEL and row.get('side')==side
        h=[x for x in history if is_side(x)]
        out[label]=dict(nominated=sum(x.get('side')==side for x in nominations),
                        selected=sum(is_side(x) for x in selected),
                        active=sum(is_side(x) for x in active),
                        retained_closed=len(h),retained_net_usd=sum(x['net_usd'] for x in h))
    return {'model':MODEL,'enabled':enabled(),'scope':'RETAINED_NATIVE_ONLY','by_side':out}
