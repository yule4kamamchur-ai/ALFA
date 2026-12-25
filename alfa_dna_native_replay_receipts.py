"""Detached offline native PAPER replay evidence. No scanner invocation or I/O.

Caller must run actual native par.update in a separate process over exact
immutable prior inputs. These helpers never submit, cancel or advance an
order, install a live hook, change env, calculate substitute sizing, or
treat a selected receipt as a confirmed exchange fill.
"""
import hashlib
import json
import math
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
