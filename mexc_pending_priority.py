"""Causal PAPER-only cancellation / replacement of an unfilled LIMIT.
No fill probability claim; preserve lifecycle, current risk and dedup.
"""
import math
from contextvars import ContextVar
from contextlib import contextmanager
import alfa_target10 as target10_audit
from mexc_limit_review_v172 import _closed
from mexc_direction import contiguous, scale

M1=60_000
M5=300_000
QUALITY='ADMIN_CANCEL'  # excluded from historical fill/edge labels
STALE='LIMIT_PRICE_MOVED_AWAY'
MARKET='LIMIT_REPLACED_BY_MARKET'


def safe_pending(active,item,now):
    """Only AFTER chronological M1 advancement, never erase a possible fill."""
    try:
        if (active.get('phase')!='PENDING_LIMIT' or active.get('opened_ts') is not None or
            active.get('alpha_profile')!='V168_PROFIT_5_7' or active.get('data_gap') or
            active.get('quality') not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR') or
            not item.get('analysis_fresh') or not item.get('quote_valid')):return False
        placed,cursor,qt,expiry=(active['placed_ts'],active['processed_until_ts'],item['quote_ts'],active['expires_ts'])
        side=int(active['side']);entry,tick,bid,ask,risk=map(float,(active['entry'],active['tick'],item['bid'],item['ask'],active['risk']))
        if not all(type(t) is int for t in (placed,cursor,qt,expiry,now)):return False
        if not (placed<=cursor<=qt<=now<expiry and now-qt<=M1 and cursor>=qt//M1*M1 and now-cursor<=2*M1):return False
        if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (entry,tick,bid,ask,risk)) or bid>ask:return False
        # A price touching the old order is not a safely replaceable order,
        # even when strict fill requires one additional tick.
        return side*((ask if side==1 else bid)-entry)>tick*.5
    except (KeyError,ValueError,TypeError,OverflowError):return False


def departure(active,item,now):
    """Require persistent separation from the order on two closed post-placement M5s.
    Normalize by frozen initial risk AND pre-placement ATR; a wick/retest or
    temporary spike is not enough. No probability that price will never return.
    """
    if not safe_pending(active,item,now):return None
    placed=active['placed_ts'];qt=item['quote_ts'];side=int(active['side'])
    entry,tick,risk=map(float,(active['entry'],active['tick'],active['risk']))
    five=_closed((item.get('_potential_series') or {}).get('Min5') or item.get('candles_5m'),M5,qt,80)
    before=[b for b in five if b.ts+M5<=placed];after=[b for b in five if b.ts>=placed]
    if not contiguous(before,M5,7) or placed-before[-1].ts-M5>=M5 or len(after)<2:return None
    join=[b for b in five if b.ts>=before[-min(15,len(before))].ts]
    if not contiguous(join,M5,len(join)) or qt-five[-1].ts-M5>=M5:return None
    atr=scale(before)
    if not math.isfinite(atr) or atr<=0:return None
    # Use the side of the market that would execute the resting order.
    q=float(item['ask' if side==1 else 'bid']);distance=side*(q-entry)
    min_close=max(.60*risk,2*atr,4*tick);min_wick=max(.30*risk,atr,2*tick)
    last=after[-2:]
    if distance<min_close or any(side*(b.close-entry)<min_close for b in last):return None
    if any(side*((b.low if side==1 else b.high)-entry)<min_wick for b in last):return None
    # Any earlier fully post-placement touch makes the old fill ambiguous.
    if any(side*((b.low if side==1 else b.high)-entry)<=0 for b in after):return None
    return dict(reason=STALE,quote=q,distance_r=round(distance/risk,4),distance_atr=round(distance/atr,4),atr_m5=atr,evidence_ts=last[-1].ts+M5,asof_ts=now)


UNKNOWN = 'UNKNOWN'
_LIMIT_DIAG_SCOPE=ContextVar('alfa_primary_limit_diagnostics',default=False)

@contextmanager
def diagnostics_scope(enabled):
    token=_LIMIT_DIAG_SCOPE.set(enabled is True)
    try:yield
    finally:_LIMIT_DIAG_SCOPE.reset(token)

def diagnostics_enabled():return _LIMIT_DIAG_SCOPE.get() is True


def primary_expiry_quote_fill(active,item,now,start,cursor,expires,side):
    """A still-pending primary LIMIT may use an actually observed pre-TTL quote
    delivered to a delayed scan. No future/straddling OHLC or generic quote.
    Ordinary pre-expiry execution and non-primary books are unchanged.
    """
    try:
        z=active.get('sizing') or {}
        receipt=z.get('primary_leverage_witness_sha256')
        if (z.get('primary_leverage_policy')!='ALFA_PRIMARY_ADAPTIVE_LEVERAGE_1_10_V2' or
                not isinstance(receipt,str) or len(receipt)!=64 or any(ch not in '0123456789abcdef' for ch in receipt) or
                active.get('source')=='SHADOW' or active.get('phase')!='PENDING_LIMIT' or active.get('opened_ts') is not None or
                active.get('alpha_profile')!='V168_PROFIT_5_7' or active.get('order_type')!='LIMIT' or
                active.get('v178_pair') or active.get('data_gap') or active.get('alpha_limit_strict') is not True or
                active.get('quality') not in ('OBSERVED_M1','PARTIAL_ENTRY_BAR') or
                not active.get('symbol') or item.get('symbol')!=active.get('symbol') or
                'candles_1m' not in item or item.get('quote_valid') is not True or
                item.get('trend_tick_valid') is not True or type(active.get('side')) is not int or side not in (-1,1)):
            return False
        qt=item.get('quote_ts')
        if (not all(type(t) is int for t in (now,start,cursor,expires,qt,active.get('placed_ts'),
                active.get('expires_ts'),active.get('processed_until_ts'))) or
                start!=active['placed_ts'] or expires!=active['expires_ts'] or
                not start<=cursor<=qt<expires<=now or qt<=start or now-qt>60000 or
                cursor<qt//60000*60000):
            return False
        import hashlib,json
        w=z.get('primary_leverage_witness')
        if (type(w) is not dict or w.get('policy')!=z['primary_leverage_policy'] or
                w.get('verified_ts')!=start or
                hashlib.sha256(json.dumps(w,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()!=receipt):
            return False
        c=w.get('candidate')
        if (type(c) is not dict or any(c.get(k)!=active.get(k) for k in ('symbol','side','order_type','signal_id','signal_event_key','entry','tp')) or
                c.get('stop')!=active.get('initial_stop') or not active.get('signal_id') or not active.get('signal_event_key')):
            return False
        from decimal import Decimal
        entry,tick,live_tick,bid,ask=(active.get('entry'),active.get('tick'),item.get('tick'),item.get('bid'),item.get('ask'))
        if (not all(type(v) in (int,float) and 0<v<math.inf for v in (entry,tick,live_tick,bid,ask)) or
                tick!=live_tick or bid>ask):return False
        n,d=Decimal(str(tick)).as_integer_ratio()
        def index(value):
            nn,dd=Decimal(str(value)).as_integer_ratio()
            return divmod(nn*d,dd*n)
        ei,er=index(entry);bi,br=index(bid);ai,ar=index(ask)
        if er or br or ar:return False
        return side*((ai if side==1 else bi)-ei)<=-1
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError):
        return False

APPROACH_TICKS = (1, 3, 5, 10)
MAX_EVAL_EVENTS = 12


def _num(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _parse_timeframe(active):
    for key in ('setup_timeframe', 'trigger_tf', 'timeframe'):
        val = active.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().upper()
    # Do not infer timeframes from arbitrary signal-id tokens.
    return UNKNOWN


def _signed_dist_ticks(side, price, entry, tick):
    """Positive = still away from entry, 0 = exact touch, negative = traded through."""
    if side not in (-1, 1) or price is None or entry is None or tick is None or tick <= 0:
        return UNKNOWN
    return round((side * (price - entry)) / tick, 2)


def record_eval_event(active, step, ts, observed_at_ms=None):
    """Append a bounded timestamped event proving actual runtime order (max 12 events)."""
    if not diagnostics_enabled():return
    try:
        ev = active.get('eval_events')
        if not isinstance(ev, list):
            ev = []
            active['eval_events'] = ev
        event={'step':str(step),'ts':int(ts)}
        if type(observed_at_ms) is int and observed_at_ms>=event['ts']:event['observed_at_ms']=observed_at_ms
        ev.append(event)
        if len(ev) > MAX_EVAL_EVENTS:
            del ev[:-MAX_EVAL_EVENTS]
    except (TypeError, ValueError, OverflowError):
        return


def _valid_quote(item,side,placed,expires):
    if not isinstance(item,dict) or item.get('quote_valid') is not True:return None
    ts=item.get('quote_ts');q=_num(item.get('ask' if side==1 else 'bid'))
    if type(ts) is not int or not placed<=ts<=expires or q is None or q<=0:return None
    return q,ts


def capture_placement_snapshot(active,pick,item,now_ms):
    """Freeze observed placement data once; unknown stays unknown."""
    if not diagnostics_enabled():return
    try:
        if active.get('limit_diag_placement_captured') is True:return
        active['limit_diag_placement_captured']=True
        side=active.get('side');record_eval_event(active,'PLACED',now_ms,now_ms)
        active['limit_diag_placed_entry']=_num(active.get('entry'))
        active['limit_diag_placed_risk']=_num(active.get('risk'))
        if side not in (-1,1):return
        # Only observed executable-side item quote with native valid timestamp.
        # Never use candidate reference or retrospective quote as observation.
        obs=_valid_quote(item,side,max(0,now_ms-60000),now_ms)
        if obs:
            active['quote_at_placement'],active['quote_ts_at_placement']=obs
            if item.get('analysis_fresh') is True:active['data_freshness']='FRESH'
            else:active['data_freshness']='STALE_OR_INVALID'
            source=item.get('quote_source') or item.get('data_source')
            if isinstance(source,str) and source.strip():active['data_source']=source.strip()
        if isinstance(item,dict):
            raw=(item.get('_potential_series') or {}).get('Min1') or item.get('candles_1m')
            if isinstance(raw,list):
                rows=[]
                for b in raw:
                    if not isinstance(b,dict):continue
                    stamp=b.get('t')
                    if type(stamp) is not int or stamp<=0:continue
                    ts=stamp*1000
                    if ts+60000<=now_ms:rows.append((ts,b))
                rows=rows[-15:]
                if len(rows)==15 and len({ts for ts,_ in rows})==15 and 0<=now_ms-rows[-1][0]-60000<=60000 and all(rows[i][0]-rows[i-1][0]==60000 for i in range(1,15)):
                    vals=[tuple(_num(b.get(k)) for k in ('o','h','l','c')) for _,b in rows]
                    if all(all(v is not None for v in bar) and 0<bar[2]<=min(bar[0],bar[3])<=max(bar[0],bar[3])<=bar[1] for bar in vals):
                        tr=[max(vals[i][1]-vals[i][2],abs(vals[i][1]-vals[i-1][3]),abs(vals[i][2]-vals[i-1][3])) for i in range(1,15)]
                        a1=sum(tr)/len(tr)
                        if a1>0:active['placed_atr_m1']=round(a1,10)
        a5=_num(pick.get('trail_atr_m5') if pick.get('trail_atr_m5') is not None else pick.get('atr_m5'))
        if a5 is not None and a5>0:active['placed_atr_m5']=a5
    except Exception:
        return


def record_pending_quote(active,item,now):
    """Only actual timestamped executable quote, never inferred from bars."""
    if not diagnostics_enabled():return
    try:
        placed=active.get('placed_ts');expires=active.get('expires_ts');side=active.get('side')
        if side not in (-1,1) or type(placed) is not int or type(expires) is not int:return
        obs=_valid_quote(item,side,placed,min(expires,now))
        if obs and obs[1]>=active.get('last_quote_ts',-1):
            active['last_quote'],active['last_quote_ts']=obs
    except Exception:return


def record_pending_observation(active, bar_ts, bar_high, bar_low, quote=None, tick=None, *, bar_start=None):
    """Passively accumulate active-lifetime LIMIT excursion on bars strictly within TTL.

    Caller MUST enforce bar_end <= expires_ts so post-expiry bars never contaminate stats.
    Never alters fills, cancellations, TTL, or emits extra API calls.
    """
    if not diagnostics_enabled():return
    try:
        placed=active.get('placed_ts');expires=active.get('expires_ts')
        if type(placed) is not int or type(expires) is not int or type(bar_ts) is not int or type(bar_start) is not int or not placed<=bar_start<bar_ts<=expires or bar_ts-bar_start!=60000:return
        side = int(active['side'])
        entry = float(active['entry'])
        t = _num(tick if tick is not None else active.get('tick'))
        h = _num(bar_high)
        l = _num(bar_low)
        if side not in (-1, 1) or not math.isfinite(entry) or entry <= 0:
            return
        if active.get('v177_repriced_ts') is not None:return
        if h is not None and l is not None and 0<l<=h:
            best = l if side == 1 else h
            prev = _num(active.get('closest_price'))
            if prev is None or (side == 1 and best < prev) or (side == -1 and best > prev):
                active['closest_price'] = best
            if t is not None and t > 0:
                dist_ticks = (side * (best - entry)) / t
                for n in APPROACH_TICKS:
                    k = f'first_within_{n}t_ts'
                    if active.get(k) is None and dist_ticks <= n + 1e-12:
                        active[k] = int(bar_ts)
                if active.get('first_trade_through_time') is None and dist_ticks <= -1.0 + 1e-12:
                    active['first_trade_through_time'] = int(bar_ts)
            if active.get('first_touch_time') is None:
                touched = (l <= entry + 1e-12) if side == 1 else (h >= entry - 1e-12)
                if touched:
                    active['first_touch_time'] = int(bar_ts)
        # Quote observation is separately timestamped; never infer from historical bar.
    except Exception:
        return


def retrospective_post_cancel(record,bars_1m,horizon_min=60):
    """Offline price-path proxy only; missing/gapped/ambiguous is UNKNOWN."""
    try:
        side=record['side'];entry=_num(record['entry']);cancel=record['ts'];tick=_num(record.get('tick'))
        sl=_num(record.get('sl') if record.get('sl') is not None else record.get('stop'));tp=_num(record.get('tp'))
        if side not in (-1,1) or type(cancel) is not int or type(horizon_min) is not int or not 1<=horizon_min<=1440 or any(x is None or x<=0 for x in (entry,tick,sl,tp)) or not (side*(entry-sl)>0 and side*(tp-entry)>0):return {'status':UNKNOWN}
        start=(cancel//60000+1)*60000;cutoff=cancel+horizon_min*60000
        required=list(range(start,cutoff-59999,60000))
        if not required:return {'status':UNKNOWN}
        rows={}
        for b in bars_1m or []:
            if not isinstance(b,dict) or type(b.get('t')) is not int:continue
            ts=b['t']*1000
            if ts not in required:continue
            if ts in rows:return {'status':UNKNOWN}
            v=tuple(_num(b.get(k)) for k in ('o','h','l','c'))
            if any(x is None for x in v) or not 0<v[2]<=min(v[0],v[3])<=max(v[0],v[3])<=v[1]:return {'status':UNKNOWN}
            rows[ts]=v
        if set(rows)!=set(required):return {'status':UNKNOWN,'bars_checked':len(rows)}
        touch=fill=None;outcome='NO_FILL'
        for ts in required:
            _,h,l,_=rows[ts]
            if touch is None and (l<=entry if side==1 else h>=entry):touch=ts
            hit_sl=(l<=sl if side==1 else h>=sl);hit_tp=(h>=tp if side==1 else l<=tp)
            if fill is None and (l<=entry-tick+1e-12 if side==1 else h>=entry+tick-1e-12):
                fill=ts;outcome='OPEN_HORIZON'
                if hit_sl or hit_tp:outcome='AMBIGUOUS';break
            elif fill is not None:
                if hit_sl and hit_tp:outcome='AMBIGUOUS';break
                if hit_sl:outcome='SL_FIRST';break
                if hit_tp:outcome='TP_FIRST';break
        return dict(status='PRICE_PATH_PROXY_NOT_EXECUTION',bars_checked=len(rows),horizon_min=horizon_min,first_post_cancel_touch_ts=touch if touch is not None else UNKNOWN,first_post_cancel_1t_ts=fill if fill is not None else UNKNOWN,post_cancel_outcome=outcome)
    except Exception:return {'status':UNKNOWN}


def _selected_entry_type(active):
    explicit = active.get('selected_entry_type')
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().upper()
    if active.get('v177_two_step_limit'):
        stage=active.get('v177_limit_stage')
        return f'ORIGIN_{stage.upper()}' if isinstance(stage,str) and stage.upper() in ('DISTAL','PROX') else UNKNOWN
    v171 = active.get('v171_entry')
    if isinstance(v171,dict):v171=v171.get('kind')
    if isinstance(v171, str) and v171.strip():
        return v171.strip().upper()
    return UNKNOWN


def _diagnostic_fields(active, now, reason, details=None):
    """Build passive LIMIT lifecycle diagnostics for *_unfilled records.

    All placement-time metrics read immutable placement snapshots only.
    Missing values are explicitly marked 'UNKNOWN' (never 0 or static guesses).
    """
    d = details or {}
    sizing = active.get('sizing') if isinstance(active.get('sizing'), dict) else {}
    t10 = active.get('alfa_target10_observation') if isinstance(active.get('alfa_target10_observation'), dict) else {}
    zone = active.get('v1686_zone') if isinstance(active.get('v1686_zone'), dict) else {}
    side = active.get('side') if active.get('side') in (-1, 1) else None
    entry = _num(active.get('entry'))
    risk = _num(active.get('risk'))
    tick = _num(active.get('tick'))

    placed_ts = active.get('placed_ts')
    expires_ts = active.get('expires_ts')
    if isinstance(placed_ts, (int, float)) and isinstance(expires_ts, (int, float)) and expires_ts >= placed_ts:
        ttl_seconds = int(round((expires_ts - placed_ts) / 1000.0))
    else:ttl_seconds=UNKNOWN
    ttl_min=_num(active.get('limit_ttl_min'))
    nominal_ttl_seconds=int(round(ttl_min*60.0)) if ttl_min is not None and ttl_min>0 else UNKNOWN

    sl = _num(active.get('stop'))
    tp = _num(active.get('tp'))

    # Strictly immutable placement-time snapshot (NEVER substituted with expiry quote).
    quote_at_placement = _num(active.get('quote_at_placement'))
    placed_entry=_num(active.get('limit_diag_placed_entry'))
    init_dist=(side*(quote_at_placement-placed_entry)) if side is not None and quote_at_placement is not None and placed_entry is not None else None
    atr_m1 = _num(active.get('placed_atr_m1'))
    atr_m5 = _num(active.get('placed_atr_m5'))
    init_dist_ticks = round(abs(init_dist) / tick, 2) if (init_dist is not None and tick is not None and tick > 0) else UNKNOWN
    init_dist_atr_m1 = round(abs(init_dist) / atr_m1, 4) if (init_dist is not None and atr_m1 is not None and atr_m1 > 0) else UNKNOWN
    init_dist_atr_m5 = round(abs(init_dist) / atr_m5, 4) if (init_dist is not None and atr_m5 is not None and atr_m5 > 0) else UNKNOWN
    placed_risk=_num(active.get('limit_diag_placed_risk'))
    init_dist_r=round(abs(init_dist)/placed_risk,4) if init_dist is not None and placed_risk is not None and placed_risk>0 else UNKNOWN

    repriced=active.get('v177_repriced_ts') is not None
    closest=None if repriced else _num(active.get('closest_price'))
    min_dist_ticks = _signed_dist_ticks(side, closest, entry, tick) if closest is not None else UNKNOWN
    last_ts=active.get('last_quote_ts')
    last_px=_num(active.get('last_quote')) if type(last_ts) is int and type(placed_ts) is int and type(expires_ts) is int and placed_ts<=last_ts<=min(expires_ts,now) else None
    if repriced and (type(active.get('v177_repriced_ts')) is not int or type(last_ts) is not int or last_ts<active['v177_repriced_ts']):last_px=None
    expiry_px=last_px if last_ts==expires_ts else None
    dist_expiry_ticks = _signed_dist_ticks(side, expiry_px, entry, tick) if expiry_px is not None else UNKNOWN

    risk_usd = _num(sizing.get('portfolio_reserved_risk_usd') if sizing.get('portfolio_reserved_risk_usd') is not None else sizing.get('risk_usd'))
    margin_usd=_num(sizing.get('v168_reserved_margin_usd',sizing.get('v168_margin_usd',sizing.get('margin_usdt',sizing.get('margin_usd')))))
    leverage=_num(sizing.get('v168_leverage',sizing.get('leverage')))

    zone_lo = _num(active.get('zone_lo') if active.get('zone_lo') is not None else zone.get('low'))
    zone_hi = _num(active.get('zone_hi') if active.get('zone_hi') is not None else zone.get('high'))
    prox_e = _num(active.get('prox_e') if active.get('prox_e') is not None else active.get('v177_prox_entry'))
    if prox_e is None and zone_lo is not None and zone_hi is not None and side is not None:
        prox_e = zone_hi if side == 1 else zone_lo
    distal_e = _num(active.get('distal_e') if active.get('distal_e') is not None else active.get('v177_distal_entry'))
    if distal_e is None and zone_lo is not None and zone_hi is not None and side is not None:
        distal_e = zone_lo if side == 1 else zone_hi
    mid_e = _num(active.get('mid_e'))
    if mid_e is None and zone_lo is not None and zone_hi is not None:
        mid_e = round((zone_lo + zone_hi) / 2.0, 10)

    structural_source = active.get('structural_source') or zone.get('kind') or active.get('target_kind') or UNKNOWN
    structural_source_ts = active.get('structural_source_ts') if active.get('structural_source_ts') is not None else (zone.get('known') if zone.get('known') is not None else UNKNOWN)
    signal_ts = active.get('signal_ts') if active.get('signal_ts') is not None else (active.get('signal_known_ts') if active.get('signal_known_ts') is not None else UNKNOWN)
    if type(placed_ts) is not int or type(structural_source_ts) is not int or structural_source_ts>placed_ts:structural_source_ts=UNKNOWN
    if type(placed_ts) is not int or type(signal_ts) is not int or signal_ts>placed_ts:signal_ts=UNKNOWN

    # Actual observed provenance ONLY (no static 'FRESH' assumption).
    data_source = active.get('data_source') or UNKNOWN
    if active.get('data_freshness') is not None:
        data_freshness = str(active['data_freshness'])
    elif active.get('data_gap') is True:
        data_freshness = 'DATA_GAP'
    else:
        data_freshness = UNKNOWN

    raw_events = active.get('eval_events')
    eval_events = list(raw_events[-MAX_EVAL_EVENTS:]) if isinstance(raw_events, list) and raw_events else UNKNOWN

    return {
        'closest_price': closest if closest is not None else UNKNOWN,
        'min_distance_ticks': min_dist_ticks,
        'distance_at_expiry_ticks': dist_expiry_ticks,
        'last_observed_quote_ts':last_ts if last_px is not None else UNKNOWN,
        'last_observed_distance_ticks':_signed_dist_ticks(side,last_px,entry,tick) if last_px is not None else UNKNOWN,
        'first_within_1t_ts': active.get('first_within_1t_ts') if not repriced and active.get('first_within_1t_ts') is not None else UNKNOWN,
        'first_within_3t_ts': active.get('first_within_3t_ts') if not repriced and active.get('first_within_3t_ts') is not None else UNKNOWN,
        'first_within_5t_ts': active.get('first_within_5t_ts') if not repriced and active.get('first_within_5t_ts') is not None else UNKNOWN,
        'first_within_10t_ts': active.get('first_within_10t_ts') if not repriced and active.get('first_within_10t_ts') is not None else UNKNOWN,
        'first_touch_time': active.get('first_touch_time') if not repriced and active.get('first_touch_time') is not None else UNKNOWN,
        'first_trade_through_time': active.get('first_trade_through_time') if not repriced and active.get('first_trade_through_time') is not None else UNKNOWN,
        'cancel_reason': str(reason) if reason else UNKNOWN,
        'setup_type': str(active.get('v167_route') or active.get('setup') or UNKNOWN),
        'timeframe': _parse_timeframe(active),
        'ttl_seconds': ttl_seconds,
        'nominal_ttl_seconds':nominal_ttl_seconds,
        'tp': tp if tp is not None else UNKNOWN,
        'sl': sl if sl is not None else UNKNOWN,
        'risk_usd': round(risk_usd, 4) if risk_usd is not None else UNKNOWN,
        'margin_usd': round(margin_usd, 4) if margin_usd is not None else UNKNOWN,
        'leverage': round(leverage, 4) if leverage is not None else UNKNOWN,
        'initial_distance_ticks': init_dist_ticks,
        'initial_distance_atr_m1': init_dist_atr_m1,
        'initial_distance_atr_m5': init_dist_atr_m5,
        'initial_distance_r': init_dist_r,
        'zone_lo': zone_lo if zone_lo is not None else UNKNOWN,
        'zone_hi': zone_hi if zone_hi is not None else UNKNOWN,
        'prox_e': prox_e if prox_e is not None else UNKNOWN,
        'mid_e': mid_e if mid_e is not None else UNKNOWN,
        'distal_e': distal_e if distal_e is not None else UNKNOWN,
        'selected_entry_type': _selected_entry_type(active),
        'structural_source': str(structural_source),
        'structural_source_ts': structural_source_ts,
        'signal_ts': signal_ts,
        'quote_at_placement': quote_at_placement if quote_at_placement is not None else UNKNOWN,
        'quote_ts_at_placement':active['quote_ts_at_placement'] if quote_at_placement is not None and type(active.get('quote_ts_at_placement')) is int else UNKNOWN,
        'data_source': str(data_source),
        'data_freshness': data_freshness,
        'eval_events': eval_events,
    }


def diagnostic_fields(active,now,reason,details=None):
    try:return _diagnostic_fields(active,now,reason,details)
    except Exception:return {'limit_diagnostics_status':UNKNOWN}


def cancel_record(active,now,reason,**details):
    from atlas_passive_gates import copy_tag
    from alfa_limit_tape_absence import copy_tag as copy_tape_tag
    from atlas_intraday import copy_entry24
    base = {**{k:active[k] for k in ("clean_profile","entry_profile","alfa_rr_plan","alfa_rank_features","sweep_score","delta_ratio","pd_pos","atr_pct","ict_tags","route_name","tp_mode","tp_next_structural_receipt","cat_a_status","v171_quarantine_status") if k in active},**copy_tag(active),**copy_tape_tag(active),**target10_audit.receipt(active,now),**({'atlas_admission_model':active['atlas_admission_model']} if 'atlas_admission_model' in active else {}),**copy_entry24(active),**{k:active.get(k) for k in ('symbol','side','signal_id','signal_event_key','family','model_schema','v167_route','entry','risk','stop','tp','placed_ts','order_type','v168_tp_band','v168_barrier_class','v1684_policy')},'ts':now,'reason':reason,'quality':QUALITY,**details}
    if not diagnostics_enabled():return base
    record_eval_event(active, f'CANCEL:{reason}', now, now)
    diag=diagnostic_fields(active,now,reason,details)
    for k, v in diag.items():
        if base.get(k) is None:
            base[k] = v
    return base
