"""Primary PAPER final Depth age: same native REST observation, no I/O.

REST data.timestamp is source-system time, not an authenticated matching-engine
BBO event. This is the owner-required 2-second age gate, not a new depth/liquidity
model. No snapshot substitution or new provider request.
"""
import hashlib
import json
import math

from mexc_microstructure_v164 import REST_DEPTH_LAYOUT,PB_DEPTH_LAYOUT
MAX_AGE_MS=2000
VERSION='ALFA_PRIMARY_FINAL_DEPTH_2000_V1'
UNKNOWN='ALFA_PRIMARY_DEPTH_UNKNOWN'
STALE='ALFA_PRIMARY_DEPTH_STALE_2000'
SOURCE='REST_SYSTEM'
FIELDS=('symbol','signal_event_key','signal_id','v167_route','model_schema','side','order_type','entry','stop','tp')
MAX_RECORDS=64


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _num(x):
    return type(x) in (int,float) and math.isfinite(x) and x>0


def variant_id(c):
    if not isinstance(c,dict):return None
    if not all(type(c.get(k)) is str and c[k] for k in FIELDS[:5]):return None
    if type(c.get('side')) is not int or c['side'] not in (-1,1) or c.get('order_type') not in ('MARKET','LIMIT'):return None
    if not all(_num(c.get(k)) for k in ('entry','stop','tp')):return None
    return _hash([c[k] for k in FIELDS])


def check(candidate,snapshot,nominal_ms,actual_ms):
    """Fail closed on unknown source/time/identity; exact 2000 inclusive."""
    vid=variant_id(candidate)
    out=dict(version=VERSION,variant_sha256=vid,source_kind=SOURCE,status='UNKNOWN',
             reason=UNKNOWN,source_ts=None,receive_ts=None,checked_ms=None,age_ms=None,
             snapshot_sha256=None,nominal_ms=nominal_ms if type(nominal_ms) is int else None)
    if vid is None or type(snapshot) is not dict:return out
    if type(nominal_ms) is not int or type(actual_ms) is not int or not 0<nominal_ms<=actual_ms:return out
    out['checked_ms']=actual_ms
    if snapshot.get('depth_layout')==PB_DEPTH_LAYOUT:
        from alfa_jit_pb_bridge import final_gate
        return final_gate(candidate,snapshot,nominal_ms,actual_ms,out)
    ts=snapshot.get('depth_ts');rcv=snapshot.get('depth_received_ts')
    bid=snapshot.get('best_bid');ask=snapshot.get('best_ask')
    if (type(ts) is not int or type(rcv) is not int or not 0<ts<=rcv<=nominal_ms<=actual_ms
        or snapshot.get('depth_layout')!=REST_DEPTH_LAYOUT or not _num(bid) or not _num(ask) or not bid<ask
        or ('symbol' in snapshot and snapshot['symbol']!=candidate['symbol'])):return out
    age=actual_ms-ts
    out.update(source_ts=ts,receive_ts=rcv,age_ms=age,
               snapshot_sha256=_hash([candidate['symbol'],ts,rcv,bid,ask,REST_DEPTH_LAYOUT]))
    if age>MAX_AGE_MS:
        out.update(status='STALE',reason=STALE)
    else:out.update(status='PASS',reason=None)
    return out


def report(eligible,selected):
    """Bounded actual final-attempt receipts; selected proofs take priority."""
    chosen={id(c) for c in selected}
    rows=[];counts={'PASS':0,'STALE':0,'UNKNOWN':0};unknown_identity=0
    # Actual attempt ordinal assigned by native ranked admission; selected
    # proofs take priority under the bounded public record cap.
    for c in eligible:
        r=c.get('primary_depth_admission')
        if type(r) is dict:
            row=dict(r,selected=id(c) in chosen)
            status=r.get('status')
            if status not in counts:continue
            counts[status]+=1;rows.append(row)
            if row.get('variant_sha256') is None:unknown_identity+=1
    rows.sort(key=lambda r:r.get('attempt_ordinal') if type(r.get('attempt_ordinal')) is int else 10**9)
    prioritized=[r for r in rows if r['selected']]+[r for r in rows if not r['selected']]
    missing_selected=sum(not isinstance(c.get('primary_depth_admission'),dict) or c['primary_depth_admission'].get('status')!='PASS' for c in selected)
    kinds={r.get('source_kind',SOURCE) for r in rows}
    source_kind=SOURCE if not any(k!=SOURCE for k in kinds) else next(iter(kinds)) if len(kinds)==1 else 'MIXED_SOURCE'
    return dict(version=VERSION,threshold_ms=MAX_AGE_MS,source_kind=source_kind,
                status='OBSERVED' if len(rows)<=MAX_RECORDS and not unknown_identity and not missing_selected else 'INCOMPLETE',
                attempts=len(rows),counts=counts,unknown_identity=unknown_identity,selected_without_pass=missing_selected,
                omitted=max(0,len(rows)-MAX_RECORDS),records=prioritized[:MAX_RECORDS])
