"""Detached offline native PAPER replay evidence. No scanner invocation or I/O.

Caller must run actual native par.update in a separate process over exact
immutable prior inputs. These helpers never submit, cancel or advance an
order, install a live hook, change env, calculate substitute sizing, or
treat a selected receipt as a confirmed exchange fill.
"""
import hashlib
import json
import math
import time
from copy import deepcopy
import mexc_profit_v168 as p
import mexc_signal_gate_v176 as gate

VERSION='ALFA_DNA_NATIVE_REPLAY_RECEIPTS_V1'
UNKNOWN='UNKNOWN'
_ID=('symbol','side','signal_event_key','signal_id','trade_id','model_schema','v167_route',
     'order_type','entry','initial_stop','tp','placed_ts')
_QUALITY=frozenset(('OBSERVED_M1','PARTIAL_ENTRY_BAR','AMBIGUOUS_LIMIT_FILL','AMBIGUOUS_OHLC',
                    'QUOTE_EXIT_UNOBSERVED_INTRABAR'))
_CANCELED_QUALITY=_QUALITY|{'ADMIN_CANCEL'}


def _num(x):
    return type(x) in (int,float) and math.isfinite(x)


def _digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _id(a):
    return {k:a.get(k) for k in _ID}


def _known_id(a):
    return (all(type(a.get(k)) is str and a[k] for k in ('symbol','signal_event_key','signal_id','trade_id','model_schema','v167_route','order_type'))
            and a['order_type'] in ('MARKET','LIMIT') and type(a.get('side')) is int and a['side'] in (-1,1)
            and all(_num(a.get(k)) and a[k]>0 for k in ('entry','initial_stop','tp'))
            and type(a.get('placed_ts')) is int and a['placed_ts']>0)


def native_limit_expiry(candidate,now):
    """Exact native TTL and quiet-hours operations on a detached pending shell.

    Requires a generated native LIMIT, not a project-wide default. Later
    native activation/expiry differences must be checked at actual placement.
    """
    if type(now) is not int or now<=0 or type(candidate) is not dict or candidate.get('order_type')!='LIMIT':
        return None
    if not _num(candidate.get('limit_ttl_min')) or candidate['limit_ttl_min']<=0:return None
    c=gate.apply_ttl(deepcopy(candidate))
    ttl=c.get('limit_ttl_min')
    if not _num(ttl) or ttl<=0:return None
    expires=now+int(ttl)*60000
    activation=(c.get('v167_expected') or {}).get('v180_activation') or {}
    if 'expires_ts' in activation:
        if type(activation['expires_ts']) is not int:return None
        expires=min(expires,activation['expires_ts'])
    shell={'phase':'PENDING_LIMIT','opened_ts':None,'placed_ts':now,'expires_ts':expires}
    p.cap_night_limit(shell)
    end=shell['expires_ts']
    return end if type(end) is int and end>now else None


def native_reachability_displaced(original_displaced,c,series,zones,now,receipt):
    """Explicit B-only offline caller, never a process-wide environment switch.

    Native pre-cap LIMIT variants provide the actual TTL policy and are not
    treated as final economic contenders. The actual selected expiry must
    equal this prediction before a B screen can be counted.
    """
    receipt.clear()
    receipt.update(version=VERSION,status='NOT_EVALUATED',expected_expiry_ms=None,
                   native_gate_receipt=False)
    baseline,why=original_displaced(c,series,zones,now)
    if not baseline:return baseline,why
    if not all(type(c.get(k)) is str and c[k] for k in ('symbol','signal_event_key','signal_id','v167_route')) or type(c.get('side')) is not int or c['side'] not in (-1,1):
        receipt['status']='UNKNOWN_NATIVE_EVENT_IDENTITY';return baseline,why
    if not p._primary_budget_enabled():
        receipt['status']='NOT_PRIMARY';return baseline,why
    ends={native_limit_expiry(v,now) for v in baseline}
    if None in ends or len(ends)!=1:
        receipt['status']='UNKNOWN_NATIVE_TTL';return baseline,why
    expiry=next(iter(ends))
    screen={'ttl_seconds':(expiry-now)//1000}
    alternatives,reason=original_displaced(c,series,zones,now,reachability_research=screen)
    receipt.update(screen)
    receipt['expected_expiry_ms']=expiry
    receipt['event_identity']={k:c[k] for k in ('symbol','side','signal_event_key','signal_id','v167_route')}
    # Actual downstream TP is rebuilt by native potential_targets. Bind the
    # natural entry and stop only; never bind the provisional placeholder TP.
    receipt['natural_levels']=[{k:v.get(k) for k in ('symbol','side','signal_event_key','signal_id','v167_route','order_type','entry','stop')} for v in alternatives]
    # Explicitly refuse a silently divergent native TTL among alternative
    # natural levels (the final actual placement is verified separately).
    if any(native_limit_expiry(v,now)!=expiry for v in alternatives):
        receipt['status']='UNKNOWN_ALTERNATIVE_TTL';return baseline,why
    return alternatives,reason


def placement_ttl_status(screen,admission):
    if (type(screen) is not dict or type(admission) is not dict
            or screen.get('status')!='CONDITIONAL_HISTORICAL_SCREEN'
            or admission.get('status')!='NATIVE_PLACEMENT_OBSERVED'
            or admission.get('identity',{}).get('order_type')!='LIMIT'
            or type(screen.get('expected_expiry_ms')) is not int):
        return UNKNOWN
    ident=admission['identity'];event=screen.get('event_identity') or {}
    if not all(ident.get(k)==event.get(k) for k in ('symbol','side','signal_event_key','v167_route')):return UNKNOWN
    levels=screen.get('natural_levels') or []
    exact=[v for v in levels if all(v.get(k)==ident.get(k) for k in ('symbol','side','signal_event_key','signal_id','v167_route','order_type','entry'))
           and v.get('stop')==ident.get('initial_stop')]
    if len(exact)!=1:return UNKNOWN
    return 'MATCH' if screen['expected_expiry_ms']==admission.get('expires_ts') else 'MISMATCH'


def _portfolio(book,now):
    """Use exact native risk/exposure verification, not detached fake funds."""
    cap=p.budget(book)
    risk,notional,margin=p.reservations(book,now)
    slots=p.risk_slots(book,now,cap)
    values=(risk,notional,margin,cap.get('risk_usd'),cap.get('deposit_usdt'),cap.get('notional_usd'),slots.get('unprotected_count'))
    ok=(all(_num(v) and v>=0 for v in values)
        and risk<=cap['risk_usd']+1e-6 and notional<=cap['notional_usd']+1e-6
        and margin<=cap['deposit_usdt']+1e-6 and slots['unprotected_count']<=p.MAX_UNPROTECTED)
    if not ok:return None
    return dict(reserved_risk_usdt=risk,reserved_notional_usdt=notional,reserved_margin_usdt=margin,
                risk_cap_usdt=cap['risk_usd'],funded_capital_usdt=cap['deposit_usdt'],notional_cap_usdt=cap['notional_usd'],
                free_slots=slots['free_slots'],unprotected_count=slots['unprotected_count'])


def capture_native_placements(prior_book,after_book,nominal_ms):
    """Read only actual new placements from an exact native update result.

    A placement shows that the executed native pipeline selected the row;
    it is NOT a list of individually observed gate outcomes, nor a fill.
    Caller supplies the independently verified frozen-input/native-path receipt.
    """
    out=dict(version=VERSION,status=UNKNOWN,placements=[],unknown_count=0,portfolio=None)
    if type(prior_book) is not dict or type(after_book) is not dict or type(nominal_ms) is not int or not p._primary_budget_enabled():return out
    try:
        old={(a.get('trade_id'),a.get('placed_ts')) for a in p.positions(prior_book)}
        portfolio=_portfolio(after_book,nominal_ms)
        out['portfolio']=portfolio
        seen=set()
        for a in p.positions(after_book):
            if a.get('placed_ts')!=nominal_ms:continue
            ident=_id(a)
            row=dict(version=VERSION,status=UNKNOWN,identity=ident,reason='NATIVE_PLACEMENT_WITNESS_UNKNOWN')
            z=a.get('sizing')
            key=(a.get('trade_id'),a.get('placed_ts'))
            if (portfolio is not None and _known_id(ident) and key not in old and key not in seen
                and a.get('alpha_profile')==p.PROFILE and a.get('phase') in ('PENDING_LIMIT','OPEN')
                and ((ident['order_type']=='LIMIT' and a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None
                      and type(a.get('expires_ts')) is int and a['expires_ts']>nominal_ms)
                     or (ident['order_type']=='MARKET' and a.get('phase')=='OPEN' and a.get('opened_ts')==nominal_ms))
                and type(z) is dict and p._valid_primary_leverage_record(a,z)):
                fields=('portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd',
                        'v168_reserved_margin_usd','v168_leverage','position_usdt','risk_usd','contracts','contract_size','contract_step')
                if all(_num(z.get(k)) and z[k]>0 for k in fields):
                    r=z['portfolio_reserved_risk_usd'];tp=z['v168_net_tp_usd']
                    w=z['primary_leverage_witness'];c=w['candidate']
                    source_ok=(c['symbol']==ident['symbol'] and c['side']==ident['side']
                               and c['signal_event_key']==ident['signal_event_key'] and c['signal_id']==ident['signal_id']
                               and c['entry']==ident['entry'] and c['stop']==ident['initial_stop'] and c['tp']==ident['tp']
                               and c['order_type']==ident['order_type']
                               and w.get('max_net_rr')==p.PRIMARY_MAX_NET_RR and w.get('min_gross_rr')==p.PRIMARY_MIN_GROSS_RR
                               and w.get('funded_economics_policy')==p.PRIMARY_FUNDED_ECONOMICS_POLICY)
                    if (source_ok and r<=p.TRADE_RISK+1e-8 and tp>=p.PRIMARY_MIN_NET_TP
                            and not p._primary_final_gross_reason(ident['entry'],ident['initial_stop'],ident['tp'],ident['side'])
                            and not p._primary_final_rr_reason(r,tp)
                            and z['v168_net_rr_usd']==tp/r
                            and 1<=z['v168_leverage']<=p.PRIMARY_MAX_LEVERAGE):
                        row.update(status='NATIVE_PLACEMENT_OBSERVED',reason=None,
                                   identity_sha256=_digest(ident),witness_sha256=z['primary_leverage_witness_sha256'],
                                   economics={k:z[k] for k in fields},expires_ts=a.get('expires_ts'),
                                   phase=a['phase'],opened_ts=a.get('opened_ts'),
                                   individually_observed_gates=False,execution_confirmed=False)
            if row['status']==UNKNOWN:out['unknown_count']+=1
            out['placements'].append(row)
            seen.add(key)
        if out['unknown_count']==0 and portfolio is not None:out['status']='OBSERVED_NATIVE_PLACEMENTS'
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ArithmeticError):
        return dict(version=VERSION,status=UNKNOWN,placements=[],unknown_count=None,portfolio=None)
    return out


def _match(row,ident,closed=False):
    if type(row) is not dict:return False
    same=('symbol','side','signal_event_key','placed_ts','entry','model_schema','v167_route')
    if not all(row.get(k)==ident[k] for k in same):return False
    if closed:
        return row.get('trade_id')==ident['trade_id'] and row.get('route')==ident['order_type']
    return row.get('signal_id')==ident['signal_id'] and row.get('order_type')==ident['order_type']


def terminal_receipt(admission,book,asof):
    """Exact native ledger outcome; never reconstruct an absent trade.

    Native net is the simulator's ledger result incl. its settled funding
    proxy and native cost method. Ambiguous native paths are marked, not
    promoted to confirmed exchange execution. Unfilled terminal is separate
    from a realised trade. Missing/archived rows remain UNKNOWN.
    """
    unknown=dict(version=VERSION,status=UNKNOWN,terminal=False,cost_complete=False,
                 net_usdt=None,opportunity_net_usdt=None,exchange_execution_confirmed=False)
    try:
        if (type(admission) is not dict or admission.get('status')!='NATIVE_PLACEMENT_OBSERVED'
                or type(book) is not dict or type(asof) is not int):return unknown
        ident=admission['identity'];eco=admission['economics']
        if not _known_id(ident) or _digest(ident)!=admission.get('identity_sha256') or asof<ident['placed_ts']:return unknown
        candidates=[h for h in p.rows(book,'_history') if _match(h,ident,closed=True)]
        unfilled=[h for h in p.rows(book,'_unfilled') if _match(h,ident)]
        active=[a for a in p.positions(book) if _match(a,ident) and a.get('trade_id')==ident['trade_id']]
        if len(candidates)+len(unfilled)+len(active)!=1:return unknown
        if active:
            return {**unknown,'status':'PENDING_NATIVE_LIFECYCLE'}
        if unfilled:
            h=unfilled[0];ts=h.get('ts');reason=h.get('reason');quality=h.get('quality')
            if (ident['order_type']!='LIMIT' or type(ts) is not int or not ident['placed_ts']<ts<=asof
                or type(reason) is not str or not reason.startswith('LIMIT_') or 'MANUAL' in reason
                or quality not in _CANCELED_QUALITY or h.get('stop',ident['initial_stop'])!=ident['initial_stop']
                or h.get('tp',ident['tp'])!=ident['tp']):return unknown
            return {**unknown,'status':'NATIVE_LIMIT_UNFILLED','terminal':True,'cost_complete':True,
                    'opportunity_net_usdt':0.,'reason':reason,'quality':quality,'terminal_ts':ts,
                    'strict_observed_m1':quality=='OBSERVED_M1'}
        h=candidates[0];opened=h.get('opened_ts');closed=h.get('closed_ts')
        if (type(opened) is not int or type(closed) is not int or not ident['placed_ts']<=opened<=closed<=asof
            or h.get('initial_stop')!=ident['initial_stop'] or h.get('tp')!=ident['tp']
            or h.get('cost_status')!=p.GOOD_FUND or h.get('quality') not in _QUALITY
            or type(h.get('reason')) is not str or not h['reason']
            or h.get('close_origin')!='BOT' or h.get('tp1_hit') is not False
            or any(h.get(k)!=eco.get(k) for k in ('contracts','contract_size','contract_step','risk_usd'))
            or any(not _num(h.get(k)) for k in ('gross_r','cost_r_estimate','funding_r','net_r','net_usd','risk_usd'))
            or h['risk_usd']<=0 or h['cost_r_estimate']<0
            or h['net_usd']!=round(h['net_r']*h['risk_usd'],2)):
            return unknown
        return {**unknown,'status':'NATIVE_MODEL_CLOSED','terminal':True,'cost_complete':True,
                'net_usdt':h['net_usd'],'opportunity_net_usdt':h['net_usd'],'net_r':h['net_r'],
                'gross_r':h['gross_r'],'cost_r':h['cost_r_estimate'],'funding_r':h['funding_r'],
                'cost_status':h['cost_status'],'reason':h.get('reason'),'quality':h['quality'],
                'terminal_ts':closed,'strict_observed_m1':h['quality']=='OBSERVED_M1'}
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ArithmeticError):
        return unknown


# ---------------------------------------------------------------- bounded B continuation
DELTA_VERSION='ALFA_DNA_NATIVE_MODEL_BOOK_DELTA_V1'
# Prototype only. No runtime caller selects this contract; no existing epoch
# can use it implicitly. A future independently authorized prospect may.
PROJECTED_DELTA_VERSION='ALFA_DNA_NATIVE_MODEL_DECISION_STATE_DELTA_V2'
PROJECTED_CACHE_CONTRACT='NATIVE_V168_REGENERATED_LAST_SUMMARY_PLACEHOLDER_V1'
PROJECTED_HASH_SCOPE='ORDERED_NATIVE_DECISION_STATE_WITH_SAME_POSITION_SUMMARY_PLACEHOLDER'
PROJECTED_READY='READY_EXACT_DECISION_STATE_DELTA'
DELTA_MAX_OPS=256
DELTA_MAX_BYTES=65536
DELTA_MAX_VALUE_BYTES=16384
DELTA_MAX_DEPTH=24
_DELTA_FORBIDDEN=frozenset(('authorization','api_key','api_secret','private_key','password','access_token','secret','token','pem',
    'candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4','_potential_series','raw_bars',
    'raw_market','prepared_input','market_receipts','execution_payload','closed_m1','closed_m5','closed_m15','closed_h1','closed_h4',
    'closed_bars','_v164_inputs','_v164_flow','orderbook','order_book','trade_tape','raw_trades','raw_depth','raw_orderbook'))
_DELTA_SAFE_REASONS=frozenset(('DELTA_FORBIDDEN_PATH','DELTA_RAW_SOURCE_SHAPE','DELTA_VALUE_CAP','DELTA_VALUE_DEPTH','DELTA_VALUE_SHAPE',
    'DELTA_OP_CAP','DELTA_BYTE_CAP','DELTA_PATH','DELTA_PATH_DEPTH','DELTA_RESTORE_MISMATCH','DELTA_SCOPE_UNKNOWN','BOOK_SHAPE',
    'DELTA_CACHE_CONTRACT_UNKNOWN','DELTA_CACHE_PROOF_UNKNOWN'))
_DELTA_RAW_ALIASES=frozenset(('closedbars','closedcandles','closedohlc','closedohlcv','marketdata','rawdata','rawsource',
    'preparedinput','executionpayload','marketreceipts','sourceframe','inputframe','rawframe','v164inputs','v164flow',
    'orderbook','orderbookdepth','orderbookbids','orderbookasks','depthlevels','depthbids','depthasks','bids','asks',
    'tradetape','tradeprints','rawtrades','rawdepth','raworderbook','tradedata','rawbars','rawmarket','ohlc','ohlcv',
    'bars','candles','klines','kline','series','frames','potentialseries','candledataseries'))
_DELTA_SECRET_ALIASES=frozenset(('apikey','apisecret','privatekey','password','accesstoken','authorization','secret','token','pem',
    'clientsecret','refreshtoken','sessiontoken','bearertoken','authheader','secretkey','privatepem'))


def _json_bytes(v):
    return json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def _ordered_hash(v):
    return hashlib.sha256(_json_bytes(v)).hexdigest()


def _normalized_book(v):
    # Follow the native runtime's JSON boundary (tuples become lists).
    if type(v) is not dict:raise ValueError('BOOK_SHAPE')
    result=json.loads(_json_bytes(v))
    if type(result) is not dict:raise ValueError('BOOK_SHAPE')
    return result


def _sha40(v):
    return type(v) is str and len(v)==40 and all(x in '0123456789abcdef' for x in v)


def _normalized_key(k):
    return ''.join(c for c in k.lower() if c.isascii() and c.isalnum()) if type(k) is str else ''


def _check_key(k):
    normalized=_normalized_key(k)
    # Native ALT proof stores nested complete closed_m15/closed_h1 bars.
    # Alias normalization is punctuation-insensitive, not a raw-key-only deny.
    closed_frame=(normalized.startswith('closed') and normalized[6:] in
                  ('m1','m3','m5','m15','m30','h1','h4','d1','1m','3m','5m','15m','30m','1h','4h','1d','60m','240m'))
    if (type(k) is not str or not k or len(k)>220 or k.lower() in _DELTA_FORBIDDEN
        or normalized in _DELTA_SECRET_ALIASES or normalized in _DELTA_RAW_ALIASES
        or normalized.startswith(('candles','rawbars','rawtrades','rawdepth','raworderbook','orderbook','tradetape'))
        or closed_frame):
        raise ValueError('DELTA_FORBIDDEN_PATH')


_DELTA_MODEL_ROOTS=frozenset(('_v167_slots','_v168_asof','admissions','archived','archived_last_closed_ts',
    'cat_a_counts','cat_a_cycle','cat_a_rejections','consumed_signals','cycles','last_run_ts','last_summary',
    'mdd','peak','started_ts','v168_probe_history','v168_probe_seen','v168_probe_unfilled','v168_probes',
    'v168_quota_cancelled_total','v1712_restore_cancelled','v1718_archived_asset_stats','v178_pairs',
    'v176_gate','v175_pressure','v172_capital','v179_contexts','v180_rehabilitation'))


def _check_root(k):
    slots=tuple(p.slot(sym) for sym in (*p.universe.ACTIVE_SYMBOLS,*p.universe.RETIRED_SYMBOLS))
    if (k not in _DELTA_MODEL_ROOTS and k not in (p.paper_session.KEY,p.CAPITAL_KEY)
        and not any(k==slot+suffix for slot in slots for suffix in ('_active','_history','_unfilled','_daily','_prior_daily'))):
        raise ValueError('DELTA_SCOPE_UNKNOWN')


_MARKET_COUNT_PATH=('last_summary','decision_audit','market_limit_funnel','by_raw_and_target_order','MARKET')
_MARKET_GROUP_PATH=_MARKET_COUNT_PATH[:-1]
_NATIVE_RECEIPT_ROWS_PATH=('last_summary','decision_audit','native_dna_ab_receipts','records')
_NATIVE_RECEIPT_ROW_FIELDS=frozenset(('event_sha256','variant_sha256','signal_sha256','frozen_sha256','signal_known_ts',
    'symbol','side','route','model_schema','order_type','entry','stop','tp','tick','origin','native_nominal_ttl_min',
    'session_id','asof_ts','source_build_sha','decision_state_sha256','prepared_input_sha256','baseline','alternative','observation_sha256'))
_NATIVE_RECEIPT_BASE_FIELDS=frozenset(('stage','outcome','pool','available','signal_gate_pass','btc_pressure_pass','post_pilot_weak_pass',
    'final_gate_status','sizing_status','sizing','costs','execution'))
_NATIVE_RECEIPT_SIZING_FIELDS=frozenset(('contracts','contract_size','contract_step','v168_reserved_margin_usd','v168_margin_usd',
    'portfolio_reserved_risk_usd','v168_net_rr_usd','v168_net_tp_usd','v168_leverage','v168_planned_loss_cost_usd',
    'v168_planned_tp_cost_usd','v168_funding_reserve_rate','primary_leverage_witness_sha256'))
_NATIVE_RECEIPT_COST_FIELDS=frozenset(('entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','funding_rate','spread_cost_rate'))
_NATIVE_RECEIPT_EXEC_FIELDS=frozenset(('status','placed_ts','expires_ts','actual_ttl_ms','trade_sha256','order_join_sha256','terminal_status'))

def _native_receipt_row(v):
    # Exact public producer alfa_native_dna_ab_receipts.NativeABReceipts.record,
    # no raw event ID or source frame; do not generalize to arbitrary records.
    import re
    def text(q):return type(q) is str and re.fullmatch(r'[A-Za-z0-9_.:/+\-]{1,220}',q) is not None
    def sha(q,n):return type(q) is str and re.fullmatch(r'[a-f0-9]{'+str(n)+'}',q) is not None
    def positive(q):return _num(q) and q>0
    if type(v) is not dict or set(v)!=_NATIVE_RECEIPT_ROW_FIELDS:return False
    if not all(sha(v[k],64) for k in ('event_sha256','variant_sha256','signal_sha256','frozen_sha256','observation_sha256')):return False
    if (type(v['symbol']) is not str or not re.fullmatch(r'[A-Z0-9]{1,24}_USDT',v['symbol'])
        or type(v['side']) is not int or v['side'] not in (-1,1)
        or not all(positive(v[k]) for k in ('entry','stop','tp','tick'))
        or v['side']*(v['entry']-v['stop'])<=0 or v['side']*(v['tp']-v['entry'])<=0
        or type(v['signal_known_ts']) is not int or type(v['asof_ts']) is not int
        or not 0<v['signal_known_ts']<=v['asof_ts']
        or not all(text(v[k]) for k in ('route','model_schema','session_id'))
        or v['order_type']!='LIMIT' or v['origin'] not in ('NATIVE_BASE','ALTERNATIVE_BASE')
        or (v['native_nominal_ttl_min'] is not None and not positive(v['native_nominal_ttl_min']))
        or (v['source_build_sha'] is not None and not sha(v['source_build_sha'],40))
        or v['decision_state_sha256'] is not None or v['prepared_input_sha256'] is not None):return False
    z=v['baseline'];a=v['alternative']
    if (type(z) is not dict or set(z)!=_NATIVE_RECEIPT_BASE_FIELDS
        or z['stage'] not in ('NATIVE_SELECTED','FINAL_REJECTED','FINAL_NOT_SELECTED','POST_PRESSURE_FILTER',
            'BTC_PRESSURE_FILTER','SIGNAL_GATE_FILTER','ADMISSION_UNAVAILABLE')
        or not text(z['outcome'])
        or not all(type(z[k]) is bool for k in ('pool','available','signal_gate_pass','btc_pressure_pass','post_pilot_weak_pass'))
        or z['pool'] is not True
        or z['final_gate_status'] not in ('SELECTED_NOT_EXECUTION','REJECTED','NOT_EVALUATED')
        or z['sizing_status'] not in ('NATIVE_SELECTED_SIZING','UNVERIFIED_FINAL_OR_PREVIEW')
        or type(z['sizing']) is not dict or set(z['sizing'])!=_NATIVE_RECEIPT_SIZING_FIELDS
        or not all(z['sizing'][k] is None or _num(z['sizing'][k]) for k in _NATIVE_RECEIPT_SIZING_FIELDS-{'primary_leverage_witness_sha256'})
        or (z['sizing']['primary_leverage_witness_sha256'] is not None and not sha(z['sizing']['primary_leverage_witness_sha256'],64))
        or type(z['costs']) is not dict or set(z['costs'])!=_NATIVE_RECEIPT_COST_FIELDS
        or not all(q is None or _num(q) for q in z['costs'].values())
        or type(z['execution']) is not dict or set(z['execution']) not in ({'status'},_NATIVE_RECEIPT_EXEC_FIELDS)
        or a!={'status':'NOT_EVALUATED','reason':'EXACT_DETACHED_NATIVE_REPLAY_NOT_AVAILABLE'}):return False
    e=z['execution']
    if set(e)=={'status'}:
        if e['status'] not in ('UNKNOWN','NOT_EVALUATED') or z['sizing_status']!='UNVERIFIED_FINAL_OR_PREVIEW':return False
    elif (e['status']!='NATIVE_LIMIT_PLACED' or e['terminal_status']!='PENDING' or z['stage']!='NATIVE_SELECTED'
          or z['sizing_status']!='NATIVE_SELECTED_SIZING' or z['final_gate_status']!='SELECTED_NOT_EXECUTION'
          or not all(type(e[k]) is int for k in ('placed_ts','expires_ts','actual_ttl_ms'))
          or not (e['placed_ts']==v['asof_ts']<e['expires_ts'] and e['actual_ttl_ms']==e['expires_ts']-e['placed_ts'])
          or not sha(e['order_join_sha256'],64) or (e['trade_sha256'] is not None and not sha(e['trade_sha256'],64))):return False
    return v['observation_sha256']==hashlib.sha256(json.dumps({k:q for k,q in v.items() if k!='observation_sha256'},
        sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _is_receipt_row_path(path):
    return len(path)==len(_NATIVE_RECEIPT_ROWS_PATH)+1 and tuple(path[:-1])==_NATIVE_RECEIPT_ROWS_PATH and type(path[-1]) is int and 0<=path[-1]<24

def _is_market_group_path(path):
    return len(path)==len(_MARKET_COUNT_PATH) and tuple(path[:-1])==_MARKET_GROUP_PATH and path[-1] in ('MARKET','LIMIT','UNKNOWN')

def _op_class(path):
    if not path:return 'NATIVE_ROOT_ORDER'
    if tuple(path[:len(_MARKET_GROUP_PATH)])==_MARKET_GROUP_PATH:return 'DISPLAY_MARKET_COUNTERS'
    if tuple(path[:len(_NATIVE_RECEIPT_ROWS_PATH)])==_NATIVE_RECEIPT_ROWS_PATH:return 'DISPLAY_NATIVE_RECEIPTS'
    if path[0]=='last_summary':return 'DISPLAY_OTHER'
    if path[0] in ('v168_probes','v168_probe_seen','v168_probe_history','v168_probe_unfilled'):return 'NATIVE_PROBES'
    if path[0]=='v178_pairs':return 'NATIVE_PAIRS'
    if type(path[0]) is str and path[0].endswith('_active'):return 'NATIVE_ACTIVE'
    if type(path[0]) is str and path[0].endswith(('_history','_unfilled','_daily','_prior_daily')):return 'NATIVE_LEDGER'
    return 'NATIVE_OTHER'

_OP_CLASSES=frozenset(('NATIVE_ROOT_ORDER','DISPLAY_MARKET_COUNTERS','DISPLAY_NATIVE_RECEIPTS','DISPLAY_OTHER','NATIVE_PROBES',
    'NATIVE_PAIRS','NATIVE_ACTIVE','NATIVE_LEDGER','NATIVE_OTHER'))

def _delta_work_class(path):
    # Strict finite allowlisted classes, no raw/dynamic keys.
    return _op_class(path)

def _compact_proven_row(path,x,y):
    if _is_market_group_path(path):return _market_count_bucket(x) and _market_count_bucket(y)
    if _is_receipt_row_path(path):return _native_receipt_row(x) and _native_receipt_row(y)
    return False

def _count_leaf_changes(x,y,limit=4):
    # Probe only small whitelisted public display subtree. No global diff.
    if _same(x,y):return 0
    if type(x) is dict and type(y) is dict:
        n=len(set(x)^set(y))+int(list(x)!=list(y))
        for k in x.keys()&y.keys():
            n+=_count_leaf_changes(x[k],y[k],limit)
            if n>=limit:return n
        return n
    return 1

_MARKET_COUNT_SCALARS=frozenset(('raw_observations','raw_known_unique_events','raw_unknown_event_observations',
    'target_observations','target_known_unique_events','target_unknown_event_observations',
    'target_known_unique_variants','target_unknown_variant_observations'))
_MARKET_COUNT_MAPS=frozenset(('raw_outcomes','dna_variant_observations','dna_market_absence_reasons',
    'target_from_raw_order','funded_preview','stages','outcomes','final_rejection_reasons','native_selected_receipts'))
_PREVIEW_JOINT_KEY='funded_preview_pass_joint'
def _market_preview_joint(group):
    # Only the producer's fixed aggregate schema, never arbitrary identifiers
    # or nested records. It is optional for older exact runtime snapshots.
    from alfa_market_diagnostics import PREVIEW_JOINT_VERSION, PREVIEW_JOINT_REASONS, PREVIEW_JOINT_STAGES
    j=group.get(_PREVIEW_JOINT_KEY)
    if type(j) is not dict or set(j)!={'version','status','observations','expected_funded_preview_pass','unknown_reason_observations','by_stage_and_reason'}:
        return False
    if j['version']!=PREVIEW_JOINT_VERSION or j['status'] not in ('OBSERVED','UNKNOWN_REASON_PRESENT','INCOMPLETE'):
        return False
    if not all(type(j[k]) is int and j[k]>=0 for k in ('observations','expected_funded_preview_pass','unknown_reason_observations')):
        return False
    by=j['by_stage_and_reason']
    if type(by) is not dict or not set(by)<=set(PREVIEW_JOINT_STAGES):
        return False
    total=unknown=0
    reasons={}
    for stage,counts in by.items():
        if (type(counts) is not dict or not counts or not set(counts)<=PREVIEW_JOINT_REASONS|{'UNKNOWN_REASON'}
            or not all(type(n) is int and n>0 for n in counts.values())):
            return False
        n=sum(counts.values())
        if n>group['stages'].get(stage,0):return False
        total+=n;unknown+=counts.get('UNKNOWN_REASON',0)
        for reason,count in counts.items():
            if reason!='UNKNOWN_REASON':reasons[reason]=reasons.get(reason,0)+count
    # Exact native outcome marginals precede this joint count. Legacy marginal
    # overflow is bounded by __OTHER__, never used to infer a known label.
    missing=0
    for reason,count in reasons.items():
        if reason in group['outcomes']:
            if count>group['outcomes'][reason]:return False
        else:missing+=count
    if missing>group['outcomes'].get('__OTHER__',0):return False
    expected=group['funded_preview'].get('FUNDED_PREVIEW_PASS',0)
    if (total!=j['observations'] or expected!=j['expected_funded_preview_pass'] or unknown!=j['unknown_reason_observations']
        or not 0<=total<=expected<=group['target_observations']):
        return False
    if j['status']=='INCOMPLETE':return True
    return total==expected and j['status']==('UNKNOWN_REASON_PRESENT' if unknown else 'OBSERVED')

def _market_count_bucket(v):
    import re
    fields=_MARKET_COUNT_SCALARS|_MARKET_COUNT_MAPS
    return (type(v) is dict and set(v) in (fields,fields|{_PREVIEW_JOINT_KEY})
        and all(type(v[k]) is int and v[k]>=0 for k in _MARKET_COUNT_SCALARS)
        and all(type(v[k]) is dict and len(v[k])<=64 and all(type(n) is int and n>=0
            and type(s) is str and re.fullmatch(r'[A-Z0-9_]{1,128}',s)
            for s,n in v[k].items()) for k in _MARKET_COUNT_MAPS)
        and (_PREVIEW_JOINT_KEY not in v or _market_preview_joint(v)))

class _PrivacyShape(ValueError):
    def __init__(self,kind,path):
        super().__init__('DELTA_RAW_SOURCE_SHAPE')
        # Only fixed reviewed path classes and full structural digest; no values,
        # arbitrary keys, or user-derived identifiers in the receipt.
        root=path[0] if path and path[0] in _DELTA_MODEL_ROOTS else 'OTHER_REVIEWED_SLOT'
        prefix=tuple(path[:len(_MARKET_COUNT_PATH)])
        self.receipt=dict(kind=kind,path_class='DISPLAY_MARKET_COUNTER' if prefix==_MARKET_COUNT_PATH else root,
            structure_sha256=_ordered_hash(list(path)))

def _validate_market_summary(book):
    node=book
    for key in _MARKET_GROUP_PATH:
        if type(node) is not dict or key not in node:return
        node=node[key]
    if type(node) is not dict:return
    # Retain legacy strict MARKET check. Validate optional new joint in every
    # producer order group, including LIMIT and UNKNOWN which were not raw
    # container exceptions before.
    for order in ('MARKET','LIMIT','UNKNOWN'):
        if order not in node:continue
        group=node[order]
        if order=='MARKET' or (type(group) is dict and _PREVIEW_JOINT_KEY in group):
            if not _market_count_bucket(group):
                raise _PrivacyShape('DISPLAY_MARKET_COUNTER_SCHEMA',_MARKET_GROUP_PATH+(order,))

def _check_path(path):
    if type(path) is not list or not path or len(path)>DELTA_MAX_DEPTH:
        raise ValueError('DELTA_PATH')
    if type(path[0]) is not str:raise ValueError('DELTA_PATH')
    _check_key(path[0]);_check_root(path[0])
    for i,k in enumerate(path):
        if type(k) is int:
            if k<0:raise ValueError('DELTA_PATH')
        else:
            _check_key(k)
            if _normalized_key(k)==_normalized_key(_PREVIEW_JOINT_KEY) and (k!=_PREVIEW_JOINT_KEY or not _is_market_group_path(path[:i])):
                raise _PrivacyShape('DISPLAY_MARKET_COUNTER_SCHEMA',path[:i+1])
            if i<len(path)-1 and _normalized_key(k) in ('trades','deals','depth','book','tape','volumelevels','pricelevels','market'):
                if tuple(path[:i+1])!=_MARKET_COUNT_PATH:raise _PrivacyShape('RAW_CONTAINER_PATH',path[:i+1])


class _ValueCap(ValueError):
    def __init__(self,encoded_bytes):
        super().__init__('DELTA_VALUE_CAP')
        self.encoded_bytes=encoded_bytes


def _check_value(value,path=()):
    encoded_bytes=len(_json_bytes(value))
    if encoded_bytes>DELTA_MAX_VALUE_BYTES:
        raise _ValueCap(encoded_bytes)
    def walk(v,depth,where):
        if depth>DELTA_MAX_DEPTH:raise ValueError('DELTA_VALUE_DEPTH')
        if where and _normalized_key(where[-1]) in ('trades','deals','depth','book','tape','volumelevels','pricelevels','market') and type(v) in (dict,list):
            if tuple(where)!=_MARKET_COUNT_PATH or not _market_count_bucket(v):
                raise _PrivacyShape('RAW_CONTAINER_VALUE',where)
        if type(v) is dict:
            names={_normalized_key(k) for k in v}
            # Defense in depth against raw OHLC rows hidden under an alias.
            if {'o','h','l','c'}<=names or {'open','high','low','close'}<=names:
                raise _PrivacyShape('RAW_OHLC_DICT',where)
            if ({'price','quantity'}<=names or {'price','qty'}<=names) and names&{'timestamp','ts','side','bid','ask'}:
                raise _PrivacyShape('RAW_TRADE_DICT',where)
            for k,x in v.items():
                _check_key(k)
                if _normalized_key(k)==_normalized_key(_PREVIEW_JOINT_KEY) and (k!=_PREVIEW_JOINT_KEY or not _is_market_group_path(where)):
                    raise _PrivacyShape('DISPLAY_MARKET_COUNTER_SCHEMA',tuple(where)+(k,))
                if _normalized_key(k) in ('trades','deals','depth','book','tape','volumelevels','pricelevels','market') and type(x) in (dict,list):
                    if tuple(where)+(k,)!=_MARKET_COUNT_PATH or not _market_count_bucket(x):
                        raise _PrivacyShape('RAW_CONTAINER_VALUE',tuple(where)+(k,))
                walk(x,depth+1,tuple(where)+(k,))
        elif type(v) is list:
            # Candle tuple with epoch timestamp and four numeric prices.
            if len(v)>=5 and _num(v[0]) and 1e9<=v[0]<=1e14 and all(_num(x) for x in v[1:5]):
                raise _PrivacyShape('RAW_TIMESTAMP_PRICE_TUPLE',where)
            for i,x in enumerate(v):walk(x,depth+1,tuple(where)+(i,))
        elif v is not None and type(v) not in (str,bool,int,float):
            raise ValueError('DELTA_VALUE_SHAPE')
    walk(value,0,tuple(path))


def _same(a,b):
    # JSON exact, incl. integer vs float and signed zero.
    if type(a) is not type(b):return False
    if type(a) is float:return _json_bytes(a)==_json_bytes(b)
    if type(a) in (dict,list):return a==b and _json_bytes(a)==_json_bytes(b)
    return a==b


def _project_regenerated_display(book,nominal_asof):
    """Prototype projection of one exact regenerated cache value, not its key.

    Input is the full actual native successful after-book. Keep every native
    position, ledger/evidence/archive field, root key order and numeric type.
    Cache full digest is immutable proof only, not a promised reconstruction.
    No raw summary or rows are serialized in the model delta.
    """
    model=_normalized_book(book)
    summary=model.get('last_summary')
    # Successful native p.update always writes a complete dictionary. An
    # absent or already projected cache is NOT a new native after-summary.
    if (type(summary) is not dict or 'last_summary' not in model
        or summary.get('mode')!='PAPER_SEPARATE_ACCOUNT' or summary.get('strategy_version')!='V1712_TWO_RISK_SLOTS'
        or type(summary.get('asof_ts')) is not int or summary['asof_ts']!=nominal_asof):
        raise ValueError('DELTA_CACHE_PROOF_UNKNOWN')
    cache=dict(field='last_summary',position=list(model).index('last_summary'),summary_sha256=_ordered_hash(summary))
    model['last_summary']=None
    return model,cache

def _valid_cache_proof(proof):
    return (type(proof) is dict and set(proof)=={'field','position','summary_sha256'}
        and proof['field']=='last_summary' and type(proof['position']) is int and proof['position']>=0
        and type(proof['summary_sha256']) is str and len(proof['summary_sha256'])==64
        and all(x in '0123456789abcdef' for x in proof['summary_sha256']))

def make_model_book_delta(baseline_after,model_after,build_sha,anchor_runtime_sha,*,source_frame_sha256,nominal_asof,operation_measure=None,cache_contract=None,value_measure=None):
    """Bounded deterministic continuation; never a standalone order model.

    Call after both actual native detached updates on the same sealed source.
    Store the result only outside the primary book. No frame/book dump,
    truncated operation list, root replacement, or assumed next-state hash.
    """
    # Explicit detached caller only. Do not alter ordinary delta or persist a
    # receipt automatically; a missing failed source cannot be reconstructed.
    if value_measure is not None:
        if type(value_measure) is not dict or value_measure:raise ValueError('DELTA_VALUE_MEASUREMENT_SCOPE')
        value_measure['status']='NOT_EVALUATED'
    projected=cache_contract==PROJECTED_CACHE_CONTRACT
    unknown=dict(version=PROJECTED_DELTA_VERSION if projected else DELTA_VERSION,status=UNKNOWN,reason='DELTA_SOURCE_IDENTITY_UNKNOWN')
    if cache_contract is not None and not projected:return {**unknown,'reason':'DELTA_CACHE_CONTRACT_UNKNOWN'}
    if not (_sha40(build_sha) and _sha40(anchor_runtime_sha) and type(source_frame_sha256) is str and len(source_frame_sha256)==64
            and all(c in '0123456789abcdef' for c in source_frame_sha256) and type(nominal_asof) is int and nominal_asof>0):return unknown
    try:
        if projected:
            a,ac=_project_regenerated_display(baseline_after,nominal_asof)
            b,bc=_project_regenerated_display(model_after,nominal_asof)
        else:
            a=_normalized_book(baseline_after);b=_normalized_book(model_after)
        _validate_market_summary(a);_validate_market_summary(b)
        ops=[]
        op_classes={}
        compacted=0
        cap_class=None
        count_deadline=None
        count_nodes=0
        count_complete=False
        def count_budget():
            nonlocal count_nodes
            if cap_class is not None:
                count_nodes+=1
                if count_nodes>4096 or sum(op_classes.values())>4096 or time.perf_counter_ns()>count_deadline:
                    raise ValueError('DELTA_OP_CAP')
        def op_diagnostic():
            return dict(observed_operations=sum(op_classes.values()),histogram=dict(sorted(op_classes.items())),
                cap_class=cap_class,compacted_display_rows=compacted,prefix_only=not count_complete)
        def emit(op,path,**fields):
            nonlocal cap_class,count_deadline
            cls=_op_class(path);op_classes[cls]=op_classes.get(cls,0)+1
            if cap_class is not None:
                count_budget();return  # count only; retain/export no extra values
            if op!='dict_order' or path:_check_path(path)
            if projected and path and path[0]=='last_summary':raise ValueError('DELTA_CACHE_PROOF_UNKNOWN')
            if len(ops)>=DELTA_MAX_OPS:
                cap_class=cls;count_deadline=time.perf_counter_ns()+100_000_000
                return

            for k,v in fields.items():
                try:_check_value(v,path if k=='value' else ())
                except _ValueCap as exc:
                    if (type(value_measure) is dict and cls in _OP_CLASSES
                        and (op,k) in {('set','value'),('splice','values'),('dict_order','keys')}):
                        value_measure.update(status='OBSERVED_SANITIZED_VALUE_CAP',operation=op,field=k,
                            path_class=cls,value_type={str:'STRING',list:'LIST',dict:'OBJECT',bool:'BOOLEAN',int:'INTEGER',float:'NUMBER',type(None):'NULL'}.get(type(v),'UNKNOWN'),
                            encoded_bytes=exc.encoded_bytes,limit_bytes=DELTA_MAX_VALUE_BYTES)
                    raise
            if op=='dict_order':
                for k in fields['keys']:
                    _check_key(k)
                    if not path:_check_root(k)
            ops.append(dict(op=op,path=list(path),**fields))
        def diff(x,y,path):
            nonlocal compacted
            count_budget()
            if _same(x,y):return
            if len(path)>DELTA_MAX_DEPTH:raise ValueError('DELTA_PATH_DEPTH')
            # Exact native display rows, never raw input or native decision
            # state. Keeping whole reviewed row preserves order and proof,
            # avoids repeated path overhead for many changed scalar fields.
            if (_compact_proven_row(path,x,y) and _count_leaf_changes(x,y)>=4
                and len(_json_bytes(y))<=DELTA_MAX_VALUE_BYTES):
                emit('set',path,value=y);compacted+=1;return
            if type(x) is dict and type(y) is dict:
                for k in x:
                    if k not in y:emit('delete',path+[k])
                for k in y:
                    if k not in x:emit('set',path+[k],value=y[k])
                    else:diff(x[k],y[k],path+[k])
                projected=[k for k in x if k in y]+[k for k in y if k not in x]
                if projected!=list(y):emit('dict_order',path,keys=list(y))
            elif type(x) is list and type(y) is list:
                if len(x)==len(y):
                    for i,(u,v) in enumerate(zip(x,y)):diff(u,v,path+[i])
                else:
                    left=0;limit=min(len(x),len(y))
                    while left<limit and _same(x[left],y[left]):left+=1
                    right=0
                    while right<limit-left and _same(x[len(x)-1-right],y[len(y)-1-right]):right+=1
                    emit('splice',path,index=left,remove=len(x)-left-right,
                         values=y[left:len(y)-right if right else len(y)])
            else:
                emit('set',path,value=y)
        diff(a,b,[])
        count_complete=True
        if cap_class is not None:raise ValueError('DELTA_OP_CAP')
        if type(operation_measure) is dict:operation_measure.update(op_diagnostic())
        body=dict(version=PROJECTED_DELTA_VERSION if projected else DELTA_VERSION,status=PROJECTED_READY if projected else 'READY_EXACT_MODEL_DELTA',
                  build_sha=build_sha,anchor_runtime_sha=anchor_runtime_sha,source_frame_sha256=source_frame_sha256,nominal_asof=nominal_asof,
                  baseline_book_sha256=_ordered_hash(a),model_book_sha256=_ordered_hash(b),
                  op_count=len(ops),ops=ops)
        if projected:body.update(cache_contract=PROJECTED_CACHE_CONTRACT,hash_scope=PROJECTED_HASH_SCOPE,
            baseline_cache=ac,model_cache=bc)
        result={**body,'delta_sha256':_ordered_hash(body)}
        if len(_json_bytes(result))>DELTA_MAX_BYTES:raise ValueError('DELTA_BYTE_CAP')
        # Never publish a delta which cannot reproduce the complete exact B.
        check=restore_model_book_delta(baseline_after if projected else a,result,build_sha,anchor_runtime_sha,
            source_frame_sha256=source_frame_sha256,nominal_asof=nominal_asof,cache_contract=cache_contract)
        if check is None or _ordered_hash(check)!=body['model_book_sha256']:
            raise ValueError('DELTA_RESTORE_MISMATCH')
        return result
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ArithmeticError) as exc:
        # Never serialize path, offending key, raw values or exception repr.
        reason=str(exc) if str(exc) in _DELTA_SAFE_REASONS else 'DELTA_SOURCE_OR_CAP_UNKNOWN'
        return {**unknown,'reason':reason,**({'privacy_diagnostic':exc.receipt} if isinstance(exc,_PrivacyShape) else {}),
            **({'operation_diagnostic':op_diagnostic()} if reason=='DELTA_OP_CAP' else {})}


def restore_model_book_delta(baseline_prior,record,build_sha,anchor_runtime_sha,*,source_frame_sha256,nominal_asof,cache_contract=None):
    """Return an owned exact V1 B book or explicit V2 decision-state only.
    V2 is not a reconstructed full display cache. No fallback to baseline.
    """
    try:
        keys={'version','status','build_sha','anchor_runtime_sha','source_frame_sha256','nominal_asof','baseline_book_sha256','model_book_sha256','op_count','ops','delta_sha256'}
        projected=cache_contract==PROJECTED_CACHE_CONTRACT
        if cache_contract is not None and not projected:return None
        if projected:keys|={'cache_contract','hash_scope','baseline_cache','model_cache'}
        if (type(record) is not dict or set(record)!=keys or record['version']!=(PROJECTED_DELTA_VERSION if projected else DELTA_VERSION)
            or record['status']!=(PROJECTED_READY if projected else 'READY_EXACT_MODEL_DELTA') or not _sha40(build_sha) or not _sha40(anchor_runtime_sha)
            or record['build_sha']!=build_sha or record['anchor_runtime_sha']!=anchor_runtime_sha
            or type(source_frame_sha256) is not str or len(source_frame_sha256)!=64 or not all(c in '0123456789abcdef' for c in source_frame_sha256)
            or type(nominal_asof) is not int or nominal_asof<=0 or record['source_frame_sha256']!=source_frame_sha256 or record['nominal_asof']!=nominal_asof
            or len(_json_bytes(record))>DELTA_MAX_BYTES or type(record['ops']) is not list
            or type(record['op_count']) is not int or record['op_count']!=len(record['ops']) or record['op_count']>DELTA_MAX_OPS):
            return None
        body={k:v for k,v in record.items() if k!='delta_sha256'}
        if _ordered_hash(body)!=record['delta_sha256']:return None
        if projected:
            if (record.get('cache_contract')!=PROJECTED_CACHE_CONTRACT or record.get('hash_scope')!=PROJECTED_HASH_SCOPE
                or not _valid_cache_proof(record.get('baseline_cache')) or not _valid_cache_proof(record.get('model_cache'))):return None
            model,actual_cache=_project_regenerated_display(baseline_prior,nominal_asof)
            if actual_cache!=record['baseline_cache']:return None
        else:model=_normalized_book(baseline_prior)
        _validate_market_summary(model)
        if _ordered_hash(model)!=record['baseline_book_sha256']:return None
        def child(parent,key):
            if type(parent) is dict and type(key) is str and key in parent:return parent[key]
            if type(parent) is list and type(key) is int and 0<=key<len(parent):return parent[key]
            raise ValueError('DELTA_PATH_UNKNOWN')
        for op in record['ops']:
            if type(op) is not dict:raise ValueError('DELTA_OP')
            path=op.get('path');kind=op.get('op')
            if kind!='dict_order' or path!=[]:_check_path(path)
            if projected and path and path[0]=='last_summary':raise ValueError('DELTA_CACHE_PROOF_UNKNOWN')
            if kind=='set' and _is_market_group_path(path) and not _market_count_bucket(op.get('value')):raise ValueError('DELTA_DISPLAY_COMPACT_SCHEMA')
            if kind=='set' and _is_receipt_row_path(path) and not _native_receipt_row(op.get('value')):raise ValueError('DELTA_DISPLAY_COMPACT_SCHEMA')
            if kind=='dict_order':
                if set(op)!={'op','path','keys'} or type(op['keys']) is not list:raise ValueError('DELTA_DICT_ORDER')
                node=model
                for k in path:node=child(node,k)
                keys=op['keys'];_check_value(keys)
                for k in keys:
                    _check_key(k)
                    if not path:_check_root(k)
                if type(node) is not dict or any(type(k) is not str for k in keys) or len(keys)!=len(node) or set(keys)!=set(node):raise ValueError('DELTA_DICT_ORDER')
                if len(set(keys))!=len(keys):raise ValueError('DELTA_DICT_ORDER')
                # Order-only operation; no root value replacement or new keys.
                ordered={k:node[k] for k in keys};node.clear();node.update(ordered)
            elif kind=='splice':
                if set(op)!={'op','path','index','remove','values'}:raise ValueError('DELTA_OP')
                node=model
                for k in path:node=child(node,k)
                i,n,v=op['index'],op['remove'],op['values']
                if (type(node) is not list or type(i) is not int or type(n) is not int or i<0 or n<0
                    or i>len(node) or i+n>len(node) or type(v) is not list):raise ValueError('DELTA_SPLICE')
                _check_value(v);node[i:i+n]=deepcopy(v)
            elif kind=='set':
                if set(op)!={'op','path','value'}:raise ValueError('DELTA_OP')
                node=model
                for k in path[:-1]:node=child(node,k)
                key=path[-1];v=op['value'];_check_value(v,path)
                if type(node) is dict and type(key) is str:node[key]=deepcopy(v)
                elif type(node) is list and type(key) is int and key<len(node):node[key]=deepcopy(v)
                else:raise ValueError('DELTA_SET')
            elif kind=='delete':
                if set(op)!={'op','path'}:raise ValueError('DELTA_OP')
                node=model
                for k in path[:-1]:node=child(node,k)
                key=path[-1]
                if type(node) is not dict or type(key) is not str or key not in node:raise ValueError('DELTA_DELETE')
                del node[key]
            else:raise ValueError('DELTA_OP')
        _validate_market_summary(model)
        if projected and ('last_summary' not in model or model['last_summary'] is not None
                or list(model).index('last_summary')!=record['model_cache']['position']):return None
        return model if _ordered_hash(model)==record['model_book_sha256'] else None
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ArithmeticError):
        return None


def recover_admission(placement_meta,prior_book):
    """Recover exact original native admission from a still-active prior row.

    Public journal stores only the original identity/witness digest and funded
    scalars. No invented identity from a terminal history row, no new sizing,
    no new mark lookup. Runner's current mutable stop/TP never replaces the
    frozen original admission geometry.
    """
    try:
        if (type(placement_meta) is not dict or type(prior_book) is not dict
                or placement_meta.get('status') not in ('DETACHED_MODEL_PLACEMENT','EXACT_ACTUAL_PAPER_PLACEMENT')
                or type(placement_meta.get('economics')) is not dict
                or placement_meta.get('phase') not in ('PENDING_LIMIT','OPEN')):
            return None
        matches=[]
        for a in p.positions(prior_book):
            z=a.get('sizing')
            if (type(z) is not dict or z.get('primary_leverage_witness_sha256')!=placement_meta.get('witness_sha256')
                or not p._valid_primary_leverage_record(a,z)):continue
            w=z['primary_leverage_witness'];c=w['candidate']
            ident=_id(a);ident['tp']=c['tp']
            if not _known_id(ident) or _digest(ident)!=placement_meta.get('identity_sha256'):continue
            eco=placement_meta['economics']
            fields=('portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd',
                    'v168_reserved_margin_usd','v168_leverage','position_usdt','risk_usd','contracts','contract_size','contract_step')
            if set(eco)!=set(fields) or any(not _num(eco[k]) or eco[k]!=z.get(k) for k in fields):continue
            if w.get('verified_ts')!=ident['placed_ts'] or w.get('funded_economics_policy')!=p.PRIMARY_FUNDED_ECONOMICS_POLICY:continue
            if ident['order_type']=='LIMIT':
                expiry=placement_meta.get('expires_ts');actual=a.get('expires_ts')
                if (type(expiry) is not int or type(actual) is not int or
                    not ident['placed_ts']<actual<=expiry or placement_meta['phase']!='PENDING_LIMIT'):continue
            elif placement_meta['phase']!='OPEN':continue
            if a.get('phase') not in ('PENDING_LIMIT','OPEN'):continue
            matches.append(dict(version=VERSION,status='NATIVE_PLACEMENT_OBSERVED',reason=None,
                identity=ident,identity_sha256=placement_meta['identity_sha256'],witness_sha256=placement_meta['witness_sha256'],
                economics=deepcopy(eco),expires_ts=placement_meta.get('expires_ts'),phase=placement_meta['phase'],
                opened_ts=ident['placed_ts'] if ident['order_type']=='MARKET' else None,
                individually_observed_gates=False,execution_confirmed=False,
                current_model_tp=a.get('tp'),current_model_stop=a.get('stop')))
        return matches[0] if len(matches)==1 else None
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError,ArithmeticError):
        return None
