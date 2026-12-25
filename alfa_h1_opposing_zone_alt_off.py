"""Detached H1 opposing-zone ALT_BASE evidence experiment. Always OFF.

This module has no native caller, environment flag, order intent, sizing or
admission. The caller must supply the exact original saved candidate, target
representative receipt and source bars. Digest/clock/geometry checks are not
a substitute for authenticating the enclosing saved artifact. The result is
a conditional historical price path only, never a live horizon receipt.
"""
from types import SimpleNamespace

import alfa_primary_alt_horizon as h
import alfa_market_receipt_provenance as market
import alfa_target_origin_diagnostics as origins
import mexc_smc_v1686 as smc

VERSION='ALFA_H1_OPPOSING_ZONE_ALT_BASE_OFF_V1'
ZONE_FIELDS=('kind','side','low','high','known','step','touches','atr')
FORMATION_FIELDS=tuple(k for k in ZONE_FIELDS if k!='touches')
KINDS=('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS')
MAX_INPUT_BARS=180

def _unknown(reason):
    return dict(status='UNKNOWN',reason=reason)

def _clock(x):
    return market._clock(x)

def _ordered(a,b):
    return market._ordered(_clock(a),_clock(b))

def _hashed(obj,key):
    return type(obj) is dict and obj.get(key)==market.sha({k:v for k,v in obj.items() if k!=key})

def _bars_native(rows,now,step):
    """Exact native closed OHLCV prefix; no filling, aggregation or coercion."""
    if step not in (h.M15,h.H1):return None
    bars=[]
    for v in rows:
        v=(list(v) if isinstance(v,(list,tuple)) else
           [v.ts,v.open,v.high,v.low,v.close,v.volume])
        if len(v)!=6 or not h._time(v[0]) or v[0]%step:return None
        if v[0]+step>now:continue
        if not all(h._num(n) for n in v[1:]) or not 0<v[3]<=min(v[1],v[4])<=max(v[1],v[4])<=v[2] or v[5]<0:return None
        bars.append(SimpleNamespace(ts=v[0],open=v[1],high=v[2],low=v[3],close=v[4],volume=v[5]))
    bars=bars[-MAX_INPUT_BARS:]
    if len(bars)<17 or not all(b.ts-a.ts==step for a,b in zip(bars,bars[1:])):return None
    return bars

def _bars_h1(rows,now):
    return _bars_native(rows,now,h.H1)

def _native_zones_for_step(bars,now,tick,step):
    # Exact original native producer, only the explicitly selected source TF.
    # symbol=None never registers a private source observer.
    if step==h.H1:return smc.structure_map(([],[],[],bars,[]),now,tick,symbol=None)
    if step==h.M15:return smc.structure_map(([],[],bars,[],[]),now,tick,symbol=None)
    return []

def _native_zones(bars,now,tick):
    return _native_zones_for_step(bars,now,tick,h.H1)

def _paths(m,hr,side,entry,sl,tp):
    """Exact existing fixed 240m price-path criterion, detached from source type.
    Same disjoint windows/ATR and ER checks/direction/STOP-before-TP as the
    ordinary swing verifier. No parameter fit, fill, probability or PnL.
    """
    a,ah=h._atr(m),h._atr(hr)
    if not all(h._num(x) and x>0 for x in (a,ah)) or len(m)<h.N+16:return None
    current=m[-1][4]-m[-9][4];er=h._er(m)
    target_units=side*(tp-entry)/a;stop_units=side*(entry-sl)/a;paths=[]
    for i in range(len(m)-h.N-1,14,-h.N):
        pre=m[i-14:i+1];future=m[i+1:i+h.N+1];v=h._atr(pre)
        if not v or not .4<=v/a<=2.5 or abs(er-h._er(pre))>.25:continue
        trend=m[i][4]-m[i-8][4]
        if abs(current)>.5*a and current*trend<0:continue
        ref=m[i][4];outcome='TIMEOUT';event=future[-1][0]+h.M15
        for b in future:
            fav=side*((b[2] if side==1 else b[3])-ref)/v
            adv=-side*((b[3] if side==1 else b[2])-ref)/v
            if adv>=stop_units:outcome='STOP';event=b[0]+h.M15;break
            if fav>=target_units:outcome='TP';event=b[0]+h.M15;break
        paths.append([pre[-1][0]+h.M15,future[-1][0]+h.M15,event,outcome])
    return dict(paths=paths,atr_m15=a,atr_h1=ah,target_atr_m15=target_units,
                target_atr_h1=side*(tp-entry)/ah,stop_atr_m15=stop_units,horizon_min=240)

def _source_zone(c,receipt,bar_receipts,bars,cutoff,now):
    """Exact original representative, not a nearest-zone search.
    Expected source is the existing optional private source receipt format
    supplied from an already saved, externally authenticated artifact.
    Reject missing/ambiguous receipt or bar hashes instead of reconstructing.
    """
    if not _hashed(receipt,'source_receipt_sha256') or receipt.get('status')!='OBSERVED_SOURCE_FIELDS_ONLY':
        return None,'ORIGINAL_TARGET_RECEIPT_UNKNOWN'
    snap=origins.snapshot(c);variant=snap[5]
    if (variant is None or snap[1]!='MATCH' or receipt.get('variant_id')!=market.sha(list(variant)) or
        receipt.get('event_id')!=c['signal_event_key'] or receipt.get('signal_id')!=c['signal_id'] or
        receipt.get('origin')!=c['primary_target_origin'] or receipt.get('target_kind')!=c['target_kind'] or
        receipt.get('frozen')!=c['primary_target_frozen'] or receipt.get('native_rounded_tp')!=c['tp']):
        return None,'ORIGINAL_TARGET_IDENTITY_MISMATCH'
    source=receipt.get('target_source')
    if not _hashed(source,'source_id') or source.get('source_kind')!='OPPOSING_ZONE' or source.get('step')!=h.H1 or source.get('symbol')!=c['symbol']:
        return None,'ORIGINAL_H1_ZONE_SOURCE_UNKNOWN'
    zone=source.get('zone');side=c['side']
    if (type(zone) is not dict or set(zone)!=set(ZONE_FIELDS) or zone['kind'] not in KINDS or
        type(zone['side']) is not int or zone['side']!=-side or source.get('side')!=zone['side'] or
        zone['step']!=h.H1 or not h._time(zone['known']) or source.get('confirmed_ms')!=zone['known'] or zone['known']>=cutoff or
        not all(h._num(zone[k]) and zone[k]>0 for k in ('low','high','atr')) or zone['low']>=zone['high'] or
        type(zone['touches']) is not int or zone['touches']<0):
        return None,'H1_ZONE_FORMATION_OR_GEOMETRY_UNKNOWN'
    level=zone['low'] if side==1 else zone['high']
    distance=side*(level-c['entry'])
    if source.get('native_level')!=level or distance<=c['tick'] or h._round(c['entry']+side*distance,c['tick'],side)!=c['tp']:
        return None,'H1_PROXIMAL_TARGET_NOT_EXACT'
    raw=receipt.get('raw_signal');assembly=receipt.get('target_assembly')
    decode=source.get('input_decode_receipt_clock');known=source.get('input_known_clock');observed=source.get('observed_clock')
    if (type(raw) is not dict or raw.get('event_id')!=c['signal_event_key'] or raw.get('signal_known_ts')!=c['signal_known_ts'] or
        not _ordered(decode,known) or not _ordered(known,observed) or not _ordered(observed,assembly) or
        not _ordered(raw.get('actual_raw_observed'),assembly) or _clock(known)[0]>c[h.READY] or
        zone['known']>_clock(known)[0] or _clock(raw.get('actual_raw_observed'))[0]<c['signal_known_ts']):
        return None,'ORIGINAL_SOURCE_CLOCK_UNKNOWN'
    # Native zone.add captures all bars from i-15 through decision prefix.
    # Enforce exact ordered ID coverage and source OHLCV hashes for that slice.
    indices=[i for i,b in enumerate(bars) if b.ts+h.H1==zone['known']]
    if len(indices)!=1 or indices[0]<16:return None,'H1_FORMATION_BARS_UNKNOWN'
    expected=bars[max(0,indices[0]-15):]
    ids=source.get('input_receipt_ids')
    records=bar_receipts.get('records') if type(bar_receipts) is dict else None
    if (type(ids) is not list or not ids or any(type(rid) is not str for rid in ids) or
        len(ids)!=len(expected) or len(set(ids))!=len(ids) or type(records) is not dict):
        return None,'H1_RECEIPT_COVERAGE_UNKNOWN'
    for rid,b in zip(ids,expected):
        row=records.get(rid)
        if (type(row) is not dict or row.get('symbol')!=c['symbol'] or row.get('tf')!='Min60' or
            row.get('open_ms')!=b.ts or row.get('bar_sha256')!=market.sha(market.bar_tuple(b)) or
            not _ordered(row.get('known'),known)):
            return None,'H1_RECEIPT_BAR_MISMATCH'
    # Decision validity includes every closed H1 bar native producer considered.
    # Prefix replay must independently find same formation before the signal.
    # Touch count may increase after signal; original decision zone must match exactly.
    at_decision=_native_zones(bars,now,c['tick'])
    if sum(z==zone for z in at_decision)!=1:return None,'H1_NATIVE_DECISION_ZONE_UNKNOWN'
    prior=[b for b in bars if b.ts+h.H1<cutoff]
    at_signal=_native_zones(prior,cutoff,c['tick'])
    formation={k:zone[k] for k in FORMATION_FIELDS}
    if sum({k:z[k] for k in FORMATION_FIELDS}==formation for z in at_signal)!=1:
        return None,'H1_NATIVE_PRE_SIGNAL_ZONE_UNKNOWN'
    return zone,None

def compare_off(c,closed_m15,closed_h1,now,*,target_receipt=None,bar_receipts=None):
    """Paired structural evidence only; no native admission/financial result.
    A: actual existing swing verifier for unchanged frozen target.
    B: explicit OFF-only original opposing H1 zone proof on same frames.
    Both use strictly pre-signal M15/H1 historical windows; no fallback source.
    """
    result=dict(version=VERSION,mode='OFF_ONLY',baseline=_unknown('NOT_EVALUATED'),
                alternative=_unknown('NOT_EVALUATED'),financial_status='NOT_EVALUATED',
                execution_status='NOT_EVALUATED',activation_allowed=False)
    try:
        if h.active() or market.current() is not None:
            result['alternative']=_unknown('ACTIVE_NATIVE_OR_PRIVATE_SCOPE_FORBIDDEN')
            return result
        frozen=[c.get(k) for k in h.FIELDS]
        if (c.get('primary_target_origin')!='ALTERNATIVE_BASE' or c.get('v168_tp_band')!='BASE' or
            c.get('target_kind')!='V1684_CONFIRMED_ZONE' or c.get('primary_target_frozen')!=frozen or
            not all(x is not None and type(x) is not bool for x in frozen) or origins.snapshot(c)[5] is None):
            result['alternative']=_unknown('FROZEN_BASE_IDENTITY_UNKNOWN')
            return result
        signal,ready=c.get('signal_known_ts'),c.get(h.READY)
        if not all(h._time(x) for x in (now,signal,ready)) or not (ready<now and signal<=now):
            result['alternative']=_unknown('TARGET_CLOCK_UNKNOWN')
            return result
        side=c['side'];entry,sl,tp,tick=[c[k] for k in ('entry','stop','tp','tick')]
        if type(side) is not int or side not in (-1,1) or not all(h._num(v) and v>0 for v in (entry,sl,tp,tick)):
            result['alternative']=_unknown('TARGET_GEOMETRY_UNKNOWN')
            return result
        risk=side*(entry-sl);gain=side*(tp-entry)
        if risk<=0 or gain<=0 or not 2.-1e-8<=gain/risk<=2.5+1e-8:
            result['alternative']=_unknown('PROTECTED_GROSS_OR_BASE_BAND')
            return result
        result['frozen_sha256']=market.sha(frozen)
        cutoff=min(signal,now)
        # Materialize once; all returned data held in detached scope only.
        m15_rows=list(closed_m15)
        hr=_bars_h1(closed_h1,now)
        m=h._frame(m15_rows,h.M15,cutoff)
        if hr is None or not m:
            result['alternative']=_unknown('ORIGINAL_CLOSED_FRAME_UNKNOWN')
            return result
        hf=h._frame(hr,h.H1,cutoff)
        if not hf:
            result['alternative']=_unknown('ORIGINAL_CLOSED_FRAME_UNKNOWN')
            return result
        if h.SOURCE not in c:
            result['baseline']=_unknown('NOT_ATTEMPTED_SOURCE_MISSING')
        else:
            why=[]
            a=h.verify_alt_horizon(c,m15_rows,hr,now,_diagnostic=why.append)
            result['baseline']=(dict(status='EXISTING_SWING_CONDITIONAL_PRICE_PATH',paths=a['paths'])
                                if a is not None else _unknown(why[-1] if why else 'SWING_PROOF_UNKNOWN'))
        zone,why=_source_zone(c,target_receipt,bar_receipts,hr,cutoff,now)
        if zone is None:
            result['alternative']=_unknown(why)
            return result
        x=_paths(m,hf,side,entry,sl,tp)
        if x is None:
            result['alternative']=_unknown('ATR_HISTORY_UNKNOWN')
            return result
        paths=x['paths']
        if not any(p[3]=='TP' for p in paths):
            result['alternative']={**_unknown('NO_TP_FIRST' if paths else 'NO_COMPATIBLE_WINDOWS'),**x}
            return result
        result['alternative']=dict(status='CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY',
            source_kind='OPPOSING_ZONE_H1',zone_formation_confirmed_ms=zone['known'],
            source_receipt_sha256=target_receipt['source_receipt_sha256'],**x)
        return result
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError,ArithmeticError):
        result['alternative']=_unknown('SOURCE_OR_FRAME_VALIDATION_ERROR')
        return result
