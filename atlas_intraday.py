"""Intraday sweep/reclaim pilot. Only the protected primary PAPER scan can nominate."""
from contextvars import ContextVar
from datetime import datetime, timedelta
import os
from math import isfinite
from os import getenv
from zoneinfo import ZoneInfo
from atlas_cooldown import cooling

from mexc_direction import contiguous, scale, signal_event_key
from mexc_geometry import directional_round
from mexc_opportunity import rates, cost_r
from atlas_intraday_diagnostics import (VERSION as DIAGNOSTIC_VERSION, capture as _capture_diagnostics,
    observe as _observe, observe_candidate as _observe_candidate, compact_stop as _observe_compact_stop)

MODEL = 'ATLAS_INTRADAY_RECLAIM_1'
LEGACY_PAPER = 'LEGACY_PAPER'
ADMISSION_MODEL = 'atlas_admission_model'
# Owner acknowledgement 26 Dec 2026 18:57:22 Kyiv, one today's session only.
COEXIST_START_MS = 1798304242000
COEXIST_END_MS = 1798321500000

# Historical one-night Adaptive-only exception. Not renewed by coexistence.
KYIV = ZoneInfo('Europe/Kyiv')
NIGHT_START = int(datetime(2026,12,26,23,45,tzinfo=KYIV).timestamp()*1000)
NIGHT_END = int(datetime(2026,12,27,7,tzinfo=KYIV).timestamp()*1000)
# Owner acknowledgement 27 Dec 2026 09:18:59 Kyiv: renewed daytime session only.
COEXIST_DAY_START_MS = NIGHT_END
COEXIST_DAY_END_MS = int(datetime(2026,12,27,23,45,tzinfo=KYIV).timestamp()*1000)
# Owner acknowledgement 27 Dec 2026 12:41:05 Kyiv: persistent coexistence
# identity, not a renewal of overnight or out-of-session entry permission.
COEXIST_PERSISTENT_START_MS = int(datetime(2026,12,27,12,41,5,tzinfo=KYIV).timestamp()*1000)


def night_window(ts):
    return type(ts) is int and NIGHT_START <= ts < NIGHT_END


def coexistence_end(now):
    # Retain the prior session for immutable historical model attribution.
    if type(now) is not int:
        return None
    if COEXIST_START_MS <= now < COEXIST_END_MS:
        return COEXIST_END_MS
    if COEXIST_DAY_START_MS <= now < COEXIST_DAY_END_MS:
        return COEXIST_DAY_END_MS
    return None


def coexistence_window(now):
    return coexistence_end(now) is not None


def persistent_admission_end(now):
    # The model selection remains permanent. The entry window does not:
    # retain the original 07:00–23:45 Kyiv daytime admission cutoff.
    if type(now) is not int or now<COEXIST_PERSISTENT_START_MS:return None
    try:local=datetime.fromtimestamp(now/1000,KYIV)
    except (ValueError,OverflowError,OSError):return None
    close=local.replace(hour=23,minute=45,second=0,microsecond=0)
    if local.hour<7 or local>=close:return None
    return int(close.timestamp()*1000)


ENTRY24_START_MS = int(datetime(2026,12,27,13,20,50,tzinfo=KYIV).timestamp()*1000)
ENTRY24_MARKER = 'atlas_24h_entry_v1'

def entry_24h(now=None):
    scope=_SCOPE.get()
    if not scope or scope.get('entry_24h') is not True:return False
    nominal=scope.get('nominal_ms')
    return (type(nominal) is int and nominal>=ENTRY24_START_MS
            and (now is None or type(now) is int and nominal<=now<nominal+MINUTE))

def entry24_record(row):
    t=row.get('placed_ts');model=row.get(ADMISSION_MODEL)
    return (type(t) is int and t>=ENTRY24_START_MS and model in (MODEL,LEGACY_PAPER)
            and row.get(ENTRY24_MARKER)=={'placed_ts':t,'model':model})

def copy_entry24(row):
    return {ENTRY24_MARKER:dict(row[ENTRY24_MARKER])} if entry24_record(row) else {}

def stamp_entry24(row,nominal,wall):
    if entry_24h(nominal) and entry_24h(wall):
        t=row.get('placed_ts');model=row.get(ADMISSION_MODEL)
        if (type(t) is int and nominal<=t<=wall and model in (MODEL,LEGACY_PAPER)):
            row[ENTRY24_MARKER]={'placed_ts':t,'model':model}

def historical_legacy_window(placed,row=None):
    # Attribution uses the immutable actual native model tag together with
    # its legal placement clock, not today's switch or scope. Keep both
    # previous authorized windows (and their gaps) byte-for-byte.
    return (coexistence_window(placed) or persistent_admission_end(placed) is not None
            or isinstance(row,dict) and row.get('placed_ts')==placed and entry24_record(row))


def scoped_coexistence_end(ts):
    scope=_SCOPE.get()
    if not scope or scope.get('coexistence') is not True:return None
    if scope.get('entry_24h') is True:
        # Cycle-scoped authority token, never a position deadline.
        return scope['nominal_ms']+240*MINUTE if entry_24h(ts) else None
    if scope.get('persistent_coexistence') is True:
        return persistent_admission_end(ts)
    return coexistence_end(ts)


def coexistence_mode(now):
    # Pool/model classification is deliberately independent of the live
    # admission clock (idle at night remains Adaptive + Legacy).
    scope=_SCOPE.get()
    if not scope or scope.get('coexistence') is not True or scope.get('nominal_ms')!=now:return False
    if scope.get('persistent_coexistence') is True:
        return type(now) is int and now>=COEXIST_PERSISTENT_START_MS
    return coexistence_window(now)

def looks_adaptive(c):
    ctx = c.get('v178_context') or {}
    ident = c.get('signal_id') or c.get('trade_id')
    return (marked(c) or (isinstance(ctx,dict) and ctx.get('intraday_filter') == MODEL)
            or (isinstance(ident,str) and ident.startswith(f"{c.get('symbol')}:{c.get('side')}:{MODEL}:"))
            or c.get(ADMISSION_MODEL) == MODEL)

def legacy_allowed(c):
    from mexc_profit_v168 import ALL_ROUTES
    route=c.get('v167_route')
    import alfa_ict_paper as ict
    if route in ict.ROUTES:
        return (not looks_adaptive(c) and ict.registered(c)
                and c.get('primary_target_origin')=='NATIVE_DETECTOR')
    return (not looks_adaptive(c) and isinstance(route,str) and route in ALL_ROUTES
            and route != 'MEMORY_RETEST' and c.get('primary_target_origin') != 'ALTERNATIVE_EXT')

def final_coexistence_model(c, nominal, decision, wall):
    # Actual create boundary. Scope authority comes only from run(), not a
    # candidate marker, and never from a replay or isolated Shadow.
    if c.get('_clean_v2_adaptive_baseline') is True:return None
    scope = _SCOPE.get()
    end = scoped_coexistence_end(nominal)
    if (not coexistence_mode(nominal)
            or end is None or not all(scoped_coexistence_end(v)==end for v in (decision,wall))
            or not nominal <= decision <= wall
            or (scope.get('persistent_coexistence') is True and scope.get('coexistence_admission') is not True)):
        return None
    ctx=c.get('v178_context') or {}
    if not isinstance(ctx,dict):
        return None
    if looks_adaptive(c):
        if (verified(c,nominal) and ctx.get('intraday_filter')==MODEL
                and end-wall > 30*MINUTE):
            return MODEL
        return None
    from alfa_alt_trend_pilot import MARKER, VERSION
    import atlas_passive_gates as passive
    marker=ctx.get(MARKER)
    if (legacy_allowed(c) and isinstance(marker,dict) and marker.get('version')==VERSION
            and marker.get('status')=='PASSED_ADMISSION_FILTER' and marker.get('decision_ts')==nominal
            and isinstance(ctx.get('alt_trend_v1'),dict)
            and (passive.trend_authorized(c,nominal) if passive.enabled(passive.TREND,nominal)
                else ctx['alt_trend_v1'].get('joint_retest')=='PASS')):
        return LEGACY_PAPER
    return None

def legacy_deals_authorized(c, nominal, wall):
    # A new network capability exists only in this exact owner-authorized
    # ordinary coexistence scope, after the native legacy filter annotated
    # the finalist. Adaptive and isolated Shadow never inherit it.
    scope=_SCOPE.get()
    return bool(scope and scope.get('jit_deals_refresh') is True
                and (scope.get('persistent_coexistence') is True
                     and scope.get('coexistence_admission') is True
                     or coexistence_end(nominal)==COEXIST_END_MS==coexistence_end(wall))
                and final_coexistence_model(c,nominal,nominal,wall)==LEGACY_PAPER)

def phase_two_authorized(c, nominal, wall):
    """Explicit protected native phase2 authority; never extends Legacy."""
    if c.get('_clean_v2_adaptive_baseline') is True:return False
    scope=_SCOPE.get()
    if not (scope and scope.get("two_phase") is True and scope.get("nominal_ms")==nominal
            and type(wall) is int and type(nominal) is int and nominal<=wall
            and nominal//MINUTE==wall//MINUTE):
        return False
    if scope.get("coexistence") is True:
        return final_coexistence_model(c,nominal,nominal,wall) is not None
    return (verified(c,nominal) and session_end(wall)-wall>30*MINUTE
            and (c.get("v178_context") or {}).get("intraday_filter")==MODEL
            and (not night_window(nominal) or scope.get("overnight") is True and night_window(wall)))


def coexistence_active():
    scope=_SCOPE.get()
    return scope is not None and scope.get('coexistence') is True
_SCOPE = ContextVar('primary_intraday', default=None)
MINUTE = 60000




def session_end(start):
    local = datetime.fromtimestamp(start / 1000, ZoneInfo('Europe/Kyiv'))
    close = local.replace(hour=23, minute=45, second=0, microsecond=0)
    # Lifecycle also recomputes this from the opening timestamp after restart.
    # Keep the original session deadline for every pre-window position.
    if night_window(start) and local >= close:
        close += timedelta(days=1)
    return int(close.timestamp()*1000)


def deadline(start,active=None):
    if isinstance(active,dict) and entry24_record(active):return start+240*MINUTE
    return min(start + 240*MINUTE,session_end(start))


def run(update, ordinary, sc, book, state, *args, passive_diagnostics=False, **kwargs):
    import mexc_profit_v168 as engine
    enabled = (ordinary is True and getenv('ALFA_ATLAS_NATIVE_ALLOWED') == 'true'
               and getenv('GITHUB_REPOSITORY') == 'yule4kamamchur-ai/ALFA'
               and getenv('GITHUB_REF') == 'refs/heads/main'
               and getenv('GITHUB_REF_PROTECTED') == 'true'
               and getenv('GITHUB_RUN_ATTEMPT') == '1'
               and (state.get('health') or {}).get('source') == 'GITHUB_ACTIONS'
               and engine._primary_budget_enabled() and engine.cat_a.guards_enabled()
               and engine.dna.enabled() and engine.alt_trend_pilot.enabled())
    # Any non-native primary run on deployed main may manage existing positions
    # but cannot fall back to opening a legacy order.
    if (not enabled and getenv('GITHUB_REPOSITORY')=='yule4kamamchur-ai/ALFA'
            and getenv('GITHUB_REF')=='refs/heads/main'
            and getenv('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and (state.get('health') or {}).get('source')=='GITHUB_ACTIONS'
            and engine._primary_budget_enabled()):
        kwargs['allow_new']=False
    now = state.get('updated_ts')
    # A historical/future scan clock cannot activate current coexistence.
    import time
    wall=time.time_ns()//1000000 if enabled else None
    same_clock=(enabled and type(now) is int and type(wall) is int and 0<=wall-now<MINUTE)
    switch=getenv('ALFA_ATLAS_PERSISTENT_COEXISTENCE_ENABLED')
    post_start=type(now) is int and now>=COEXIST_PERSISTENT_START_MS
    switch_requested=post_start and switch is not None
    persistent = bool(same_clock and post_start and switch=='true'
                      and getenv('GITHUB_REPOSITORY_ID')=='1503999681'
                      and getenv('GITHUB_ACTIONS')=='true'
                      and getenv('GITHUB_EVENT_NAME')=='workflow_dispatch')
    historic = bool(same_clock and coexistence_window(now) and coexistence_end(now)==coexistence_end(wall))
    # Explicit rollback immediately disables all new Legacy authority, even
    # during the formerly authorized Dec27 session. Absent switch preserves
    # historical bounded behavior for old fixtures and non-expanding replay.
    coexist = persistent if switch_requested else historic
    all_day=bool(persistent and now>=ENTRY24_START_MS and getenv('ALFA_ATLAS_24H_ENTRY_ENABLED')=='true')
    admission_end=now+240*MINUTE if all_day else persistent_admission_end(now) if persistent else coexistence_end(now)
    admission_open=(coexist and admission_end is not None and
                    (all_day or (persistent_admission_end(wall) if persistent else coexistence_end(wall))==admission_end))
    if persistent and not admission_open:kwargs['allow_new']=False
    coexistence_admission=(admission_open and kwargs.get('allow_new') is True
                           and not kwargs.get('manual_requests')
                           and (all_day or not persistent or not engine.is_quiet_hours(now)))
    # Prior Dec26 targeted-deals grant stays frozen for historical fixture
    # behavior. Today's guarded persistent Legacy mode owns the current
    # capability, no date-reset of that authorization, no Adaptive/Shadow GET.
    historical_deals=historic and COEXIST_START_MS<=now<COEXIST_END_MS
    deals=(kwargs.pop('jit_deals_refresh',False) is True and coexistence_admission
           and (persistent or historical_deals))
    if deals:kwargs['jit_deals_refresh']=True
    phase2=kwargs.pop('two_phase',False) is True and enabled and kwargs.get('allow_new') is True and not kwargs.get('manual_requests')
    fallback=kwargs.pop('depth_fallback',False) is True and phase2
    if phase2:kwargs['two_phase']=True
    if fallback:kwargs['depth_fallback']=True
    if enabled and kwargs.get('allow_new') is True and not kwargs.get('manual_requests'):
        from alfa_public_market_session import MarketSession
        from atlas_requote import Capture
        if type(kwargs.get('jit_depth_fetcher')) is MarketSession:
            kwargs['jit_depth_fetcher']=Capture(kwargs['jit_depth_fetcher'])
    from atlas_roster import ranked
    overnight = (enabled and night_window(now) and night_window(wall)
                 and 0 <= wall-now < MINUTE and kwargs.get('allow_new') is True
                 and not kwargs.get('manual_requests')
                 and getenv('GITHUB_REPOSITORY_ID') == '1503999681'
                 and getenv('GITHUB_ACTIONS') == 'true'
                 and getenv('GITHUB_EVENT_NAME') == 'workflow_dispatch')
    if enabled and night_window(now) and not overnight:
        kwargs['allow_new'] = False
    scope = {'overnight':overnight, 'book':book, 'radar':ranked(state), 'issued':{}, 'counts':{'MARKET':0,'LIMIT':0,'errors':0},
             'coexistence':coexist,'exclusive':not coexist,'nominal_ms':now,
             'jit_deals_refresh':deals,'two_phase':phase2}
    if persistent:
        scope.update(persistent_coexistence=True,coexistence_admission=coexistence_admission)
        if all_day:scope['entry_24h']=True
    passive_authorized=(enabled and type(now) is int and type(wall) is int
                        and 0 <= wall-now < MINUTE and kwargs.get('allow_new') is True
                        and (all_day or overnight or not engine.is_quiet_hours(now))
                        and not kwargs.get('manual_requests')
                        and getenv('GITHUB_REPOSITORY_ID')=='1503999681'
                        and getenv('GITHUB_ACTIONS')=='true'
                        and getenv('GITHUB_EVENT_NAME')=='workflow_dispatch')
    if passive_authorized:
        scope.update(passive_probation=getenv('ALFA_ATLAS_PASSIVE_PROBATION_ENABLED')=='true',
                     passive_legacy_trend=getenv('ALFA_ATLAS_PASSIVE_LEGACY_TREND_ENABLED')=='true',
                     sparse_limit_tape=phase2 and getenv('ALFA_ATLAS_LIMIT_SPARSE_TAPE_ENABLED')=='true')
    quiet_key = 'BZU_QUIET_HOURS_ENABLED'
    previous_quiet = getenv(quiet_key)
    token = _SCOPE.set(scope if enabled else None)
    try:
        if enabled:
            now = state['updated_ts']
            end = session_end(now)
            request = close_135(book,now)
            if request and not kwargs.get('manual_requests'):
                kwargs.update(manual_requests=(request,),allow_new=False)
                scope.update(passive_probation=False,passive_legacy_trend=False,sparse_limit_tape=False)
                if persistent:scope.update(coexistence_admission=False,jit_deals_refresh=False,two_phase=False)
            if end-now <= 30*MINUTE and not coexist:
                kwargs['allow_new'] = False
                scope.update(passive_probation=False,passive_legacy_trend=False,sparse_limit_tape=False)
            previous = {(a.get('symbol'),a.get('placed_ts')) for a in engine.positions(book)}
        # Explicit permission belongs only to the already guarded native adaptive scope.
        with _capture_diagnostics(enabled and passive_diagnostics is True) as observer:
            # The serialized engine reads this switch for both admission and
            # pending LIMIT expiry. Restore before Shadow, even on failure.
            try:
                if overnight:
                    os.environ[quiet_key] = 'false'
                result = update(sc,book,state,*args,**kwargs)
            finally:
                if overnight:
                    if previous_quiet is None:
                        os.environ.pop(quiet_key,None)
                    else:
                        os.environ[quiet_key] = previous_quiet
        if enabled:
            for a in engine.positions(book):
                if ((a.get('symbol'),a.get('placed_ts')) not in previous
                        and (a.get('placed_ts') or 0) >= now and marked(a)
                        and (a.get('v178_context') or {}).get('intraday_filter')==MODEL
                        and looks_adaptive(a)):
                    a['atlas_session_end_ms'] = (None if entry24_record(a) else end)
            result['intraday_pilot'] = {'model':MODEL,'enabled':True,'exclusive':not coexist,
                                        'session_end_ms':None if all_day else end,**scope['counts']}
            if overnight:
                result['intraday_pilot']['overnight_until_ms'] = NIGHT_END
            if switch_requested:
                result['intraday_pilot']['persistent_coexistence_enabled']=persistent
            if coexist:
                result['intraday_pilot'].update(coexistence_end_ms=None if persistent else coexistence_end(now),
                                                coexistence_model=LEGACY_PAPER)
                if persistent:
                    result['intraday_pilot'].update(coexistence_mode='PERSISTENT',
                        coexistence_started_ms=COEXIST_PERSISTENT_START_MS,
                        coexistence_admission_end_ms=None if all_day else admission_end,
                        coexistence_admission_open=scope.get('coexistence_admission') is True)
                    if all_day:result['intraday_pilot']['entry_policy']='24H'
            if passive_diagnostics is True:
                # Reporting failures cannot affect trade decisions or abort the cycle.
                receipt = dict(version=DIAGNOSTIC_VERSION,status='INCOMPLETE')
                try:
                    if observer is not None:
                        receipt = observer.public_report()
                        if coexist and isinstance(receipt,dict) and receipt.get('status')=='OBSERVED':
                            receipt = {**receipt,'scope':'NATIVE_ADAPTIVE_COEXISTENCE_ONLY'}
                except Exception:
                    pass
                result['intraday_pilot']['diagnostics'] = receipt
        return result
    finally:
        _SCOPE.reset(token)


def _side_edge(b, side):
    return b.low if side == 1 else b.high


def detect(base, series, now, consumed, spec, *, clean_primary=None):
    """Closed M1 stop run through a prior M5 extreme followed by a micro structure break."""
    if clean_primary is None:
        # Nomination and protected requote both run this exact detector.
        from alfa_clean_profile import economics_v2
        clean_primary=_SCOPE.get() is not None and economics_v2()
    clean=clean_primary is True
    m = [b for b in series[0] if b.ts + MINUTE <= now][-30:]
    f = [b for b in series[1] if b.ts + 5*MINUTE <= now][-72:]
    def reject(reason, **kwargs):
        _observe('DETECTION',reason,base,now,**kwargs)
        return []
    if not contiguous(m,MINUTE,15):
        return reject('M1_GAP_OR_SHORT')
    if not contiguous(f,5*MINUTE,30):
        return reject('M5_GAP_OR_SHORT')
    known = m[-1].ts + MINUTE
    if (not entry_24h(now) and datetime.fromtimestamp(now/1000,KYIV).hour < 7
            and not (night_window(now) and (_SCOPE.get() or {}).get('overnight') is True)):
        return reject('QUIET_HOURS')
    if not known <= base['quote_ts'] <= now:
        return reject('QUOTE_CLOCK_INVALID')
    if now-known >= MINUTE:
        return reject('M1_STALE')
    if not 0 <= now-f[-1].ts-5*MINUTE < 5*MINUTE:
        return reject('M5_STALE')
    if not entry_24h(now) and deadline(now)-now < 30*MINUTE:
        return reject('SESSION_END')
    ask,bid,tick = map(float,(base['ask'],base['bid'],base['tick']))
    if not (0 < bid <= ask and tick > 0 and all(map(isfinite,(ask,bid,tick)))):
        return reject('QUOTE_INVALID')
    a = scale(f)
    if a <= 0:
        return reject('ATR_UNAVAILABLE')
    bar = m[-1]
    side = 1 if bar.close > bar.open else -1
    quote = ask if side==1 else bid
    edge = lambda b: _side_edge(b,side)
    far = lambda b: _side_edge(b,-side)
    sweep = min(m[-6:-1], key=lambda b:side*edge(b))
    prior = [b for b in f if b.ts+5*MINUTE <= sweep.ts][-6:]
    if len(prior)!=6:
        return reject('PRIOR_M5_UNAVAILABLE')
    def reject_candidate(reason, **kwargs):
        return reject(reason,side=side,sweep_ts=sweep.ts,**kwargs)
    level = min(map(edge,prior),key=lambda x:side*x)
    anchor = edge(sweep)
    shift = max(map(far,m[-3:-1]),key=lambda x:side*x)
    distance = side*(quote-level)
    if side*(level-anchor) < .999*tick:
        return reject('NO_SWEEP')
    if side*(edge(bar)-anchor) <= 0:
        return reject_candidate('NO_RETEST')
    if side*(bar.close-shift) < .499*tick:
        return reject_candidate('NO_MICRO_BREAK')
    if side*(bar.close-level) <= 0:
        return reject_candidate('NO_RECLAIM')
    if distance <= 0 or distance > 1.6*a:
        return reject_candidate('RECLAIM_DISTANCE')
    if abs(quote-bar.close) > .55*a:
        return reject_candidate('CHASE')
    if side*(bar.close-bar.open) < .15*scale(m[:-1]):
        return reject_candidate('BODY_TOO_SMALL')
    # Tight reclaim: trade the actual spread. Extended reclaim: rest at the swept edge.
    limit = distance > max(.48*a,2*tick)
    order = 'LIMIT' if limit else 'MARKET'
    e = directional_round(level if limit else quote,tick,-side if limit else side)
    if limit:
        recent = f[-30:]
        reach = sorted(max(side*(recent[i].open-edge(b)) for b in recent[i:i+3])
                       for i in range(28))[20]
        if side*((bid if side==1 else ask)-e) < tick*.999:
            return reject_candidate('LIMIT_NOT_PASSIVE',order=order)
        if side*(quote-e)+tick > reach:
            return reject_candidate('LIMIT_UNREACHABLE',order=order)
    # Structural invalidation plus noise buffer. A compact pivot can replace the H1 anchor.
    _observe_compact_stop(base,now,side,sweep.ts,order,e,anchor,a,tick,spec)
    width = max(side*(e-anchor)+max(.3*a,2*tick),1.6*a,
                max(.008,float(spec['min_stop_pct']))*e)
    stop = directional_round(e-side*width,tick,-side)
    risk = side*(e-stop)
    if stop<=0 or risk>e*min(.016,float(spec['max_stop_pct'])):
        return reject_candidate('STOP_OUTSIDE_SPEC',order=order)
    if ask-bid>.15*risk:
        return reject_candidate('SPREAD_TOO_WIDE',order=order)
    # Use observed, confirmed opposing swings only. No projection or dollar-based extension.
    levels = []
    for i in range(2,len(f)-2):
        price = far(f[i])
        if clean:
            if side*(price-e)<=0:continue
        elif not 2 <= side*(price-e)/risk <= 3.5:
            continue
        if not contiguous(f[i-2:],5*MINUTE,len(f)-i+2):
            continue
        if all(side*(price-far(b)) > 0 for j,b in enumerate(f[i-2:]) if j!=2):
            levels.append(price)
    if not levels:
        return reject_candidate('NO_CONFIRMED_TARGET',order=order)
    tp = directional_round(min(levels,key=lambda p: side*p),tick,-side)
    rr = side*(tp-e)/risk
    if (clean and not 1.70 <= rr <= 3.5) or (not clean and rr<2):
        return reject_candidate('TARGET_RR',order=order)
    if side*(tp-quote)<=tick:
        return reject_candidate('TARGET_NOT_AHEAD',order=order)
    event = signal_event_key(base['symbol'],side,sweep.ts+MINUTE)
    ident = f"{base['symbol']}:{side}:{MODEL}:{sweep.ts}"
    if ident in consumed or event in consumed:
        return reject('CONSUMED',side=side,sweep_ts=sweep.ts,order=order)
    fees = rates(base['symbol'],order)
    title = 'Інтрадей · повернення за рівень M5'
    c = dict(base,**fees)
    c.update(side=side,entry=e,stop=stop,risk=risk,tp=tp,rr=rr,tick=tick,order_type=order,
             fee_rate=(fees['entry_fee_rate']+fees['exit_fee_rate'])/2,
             slippage_rate=(fees['entry_slip_rate']+fees['exit_slip_rate'])/2,
             spread_cost_rate=.0004+(ask-bid)/(2*e),status='READY',side_ua='LONG' if side==1 else 'SHORT',
             status_ua=title,reason_ua=title,research_variant=None,setup='SMC_SWEEP_MSS',
             setup_ua=title,family='LIQUIDITY_SWEEP',regime='TRANSITION',signal_id=ident,
             signal_event_key=event,signal_known_ts=known,trigger_tf='M1',trigger_ts=bar.ts,
             score=82,valid=True,rejection_codes=[],structural_stop=anchor,reference=quote,
             retest_level=level,alpha_limit_strict=True,limit_ttl_min=15,maker_pullback=limit,
             trail_atr_m5=a,risk_multiplier=1.,tp1_enabled=False,partial_pct=0.,
             target_kind='V1684_CONFIRMED_ZONE',v171_entry=dict(kind=MODEL,level=level,
             known=known,sweep_ts=sweep.ts,anchor=anchor))
    c['net_rr']=c['net_rr_estimate']=rr-cost_r(c,tp,partial=False)
    _observe('DETECTION','DETECTED',base,now,side=side,sweep_ts=sweep.ts,order=order)
    return [c]


def identity(c):
    return tuple(c.get(k) for k in ('symbol','signal_id','signal_event_key','order_type',
                  'side','entry','stop','risk','tp','quote_ts','bid','ask','target_kind'))


def nominate(base,series,now,consumed,spec):
    scope = _SCOPE.get()
    if scope is None:
        return []
    try:
        book = scope['book']
        # Owner-authorized protected persistent PAPER only. Use the same
        # native funded slot accounting as admission (including pending
        # reservations and only confirmed fresh positive-stop protection).
        # Detection itself never reserves or resizes capital.
        if scope.get('persistent_coexistence') is True:
            if scope.get('coexistence_admission') is not True or not coexistence_mode(now):
                _observe('NOMINATION','SESSION_ADMISSION_CLOSED',base,now)
                return []
            import mexc_profit_v168 as engine
            active=engine.positions(book)
            if any(a.get('symbol')==base.get('symbol') for a in active):
                _observe('NOMINATION','SYMBOL_BUSY',base,now)
                return []
            slots=engine.risk_slots(book,now)
            if slots.get('free_slots',0)<=0:
                _observe('NOMINATION','RISK_SLOTS_UNAVAILABLE',base,now)
                return []
        else:
            for slot in book.get('_v167_slots',()):
                if book.get(slot+'_active'):
                    _observe('NOMINATION','ACTIVE_POSITION',base,now)
                    return []
        from alfa_clean_profile import economics_v2
        baseline=[]
        if economics_v2():
            # Preserve the old detector's separately issued observation
            # identity. It is never an authority for native admission/JIT.
            baseline=[dict(c,_clean_v2_adaptive_baseline=True) for c in detect(base,series,now,consumed,spec,clean_primary=False) if not cooling(book,c,now)]
            for c in baseline:
                scope.setdefault('baseline_issued',{})[c['signal_id']]=(now,identity(c))
            detected=[dict(c,_clean_v2_adaptive_primary=True) for c in detect(base,series,now,consumed,spec,clean_primary=True)]
        else:
            detected = detect(base,series,now,consumed,spec)
        rows = [c for c in detected if not cooling(book,c,now)]
        if not detected:
            _observe('NOMINATION','NO_DETECTOR_CANDIDATE',base,now)
        elif not rows:
            c=detected[0]
            _observe_candidate('NOMINATION','COOLDOWN',base,now,c)
        for c in rows:
            scope.setdefault('sources',{})[c['signal_id']] = (base,series,consumed,spec)
            scope['issued'][c['signal_id']] = (now,identity(c))
            scope['counts'][c['order_type']] += 1
            _observe_candidate('NOMINATION','NOMINATED',base,now,c)
        return baseline+rows
    except (KeyError,TypeError,ValueError,OverflowError,ArithmeticError,IndexError):
        scope['counts']['errors'] += 1
        _observe('NOMINATION','DETECTOR_ERROR',base,now)
        return []


def marked(c):
    return isinstance(c.get('v171_entry'),dict) and c['v171_entry'].get('kind') == MODEL


def verified(c,now):
    scope = _SCOPE.get()
    return (scope is not None and c.get('status')=='READY' and not c.get('rejection_codes')
            and c.get('v167_route')=='SMC_SWEEP_MSS' and marked(c)
            and scope.get('baseline_issued' if c.get('_clean_v2_adaptive_baseline') is True else 'issued',{}).get(c.get('signal_id')) == (now,identity(c)))


def reversal(c,verdict,now):
    # A counter-H1 sweep is the thesis. Require a turn on M15 for immediate
    # execution, and reject adverse residual momentum on either order type.
    side = c['side']
    if not verified(c,now):
        reason = 'UNVERIFIED'
    elif verdict.get('status')!='OBSERVED':
        reason = 'CONTEXT_INVALID'
    else:
        h1 = verdict.get('h1_side')
        sign = ('SAME_SIDE' if h1==side else 'OPPOSITE' if h1==-side else 'NEUTRAL' if h1==0
                else 'INVALID') if type(h1) is int else 'INVALID'
        _observe_candidate('H1_CONTEXT',sign,c,now,c)
        if h1!=-side:
            reason = 'H1_BLOCKED'
        elif verdict.get('relative_conflict') is not False:
            reason = 'RELATIVE_CONFLICT'
        elif c['order_type']!='LIMIT' and verdict.get('m15_side') not in (0,side):
            reason = 'M15_BLOCKED'
        else:
            reason = 'PASS'
    _observe_candidate('REVERSAL',reason,c,now,c)
    return reason == 'PASS'


def close_135(book,now):
    """Exact owner command #135. Never apply to another position or stale quote."""
    from mexc_manual_v17165 import TTL, same_trade
    req = dict(issue=135,symbol='SUI_USDT',opened_ts=1798290180000,
               trade_id='SUI_USDT:-1:R24_FRESH_BASE_CONTINUATION:H1:1798290000000:DNA:0.5701',
               requested_ts=1798293680000,actor='yule4kamamchur-ai')
    a = book.get('v168_sui_usdt_active') or {}
    if (0 <= now-req['requested_ts'] <= TTL and '135' not in book.get('v17165_manual_results',{})
            and a.get('phase')=='OPEN' and a.get('side')==-1 and same_trade(a,req)):
        return req
