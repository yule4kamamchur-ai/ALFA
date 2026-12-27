"""Native PAPER-only proof of no qualifying recent deals, not zero activity.

A fresh excluded raw exchange event authenticates the response clock, not
qualifying order flow. No accepted trade, imbalance, or timestamp is invented.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from math import isfinite

from alfa_primary_depth_gate import _hash,variant_id
from mexc_microstructure_v164 import MAX_AGE_MS

VERSION='ALFA_LIMIT_NO_QUALIFYING_RECENT_DEALS_V1'
REASON='NO_QUALIFYING_RECENT_DEALS'
KEY='atlas_limit_tape_audit'
SOURCE='REST_DEALS_JIT_NO_QUALIFYING'
MAX_ROWS=100

def native_empty(tape,received):
    return (type(tape) is dict and type(tape.get('trade_received_ts')) is int
            and tape['trade_received_ts']==received
            and all(k in tape and tape[k] is None for k in
                    ('trade_ts','trade_window_ms','trade_imbalance'))
            and type(tape.get('trade_count')) is int and tape['trade_count']==0)

def resting(c,snap):
    # Strict one-tick genuinely non-marketable LIMIT, no epsilon or conversion.
    try:
        if (c.get('order_type')!='LIMIT' or c.get('alpha_limit_strict') is not True
                or c.get('limit_ttl_min')!=15 or type(c.get('side')) is not int
                or c['side'] not in (-1,1)):
            return False
        values=(c['tick'],c['entry'],snap['best_bid'],snap['best_ask'])
        if not all(type(v) in (int,float) and isfinite(v) and v>0 for v in values):
            return False
        tick,entry,bid,ask=map(lambda v:Decimal(str(v)),values)
        quote=ask if c['side']==1 else bid
        return (bid<ask and all(v%tick==0 for v in (entry,bid,ask))
                and c['side']*(quote-entry)>=tick)
    except (AttributeError,KeyError,TypeError,ValueError,InvalidOperation,OverflowError):
        return False

@dataclass(frozen=True)
class Raw:
    nominal:int
    requested:int
    received:int
    raw_source:int
    rows:int
    aged:int
    m1:int
    variant:str
    symbol:str
    raw_sha256:str

    def valid_at(self,c,wall):
        return (variant_id(c)==self.variant and c.get('symbol')==self.symbol
                and c.get('order_type')=='LIMIT' and type(wall) is int
                and 0<self.raw_source<=self.received<=wall
                and 0<self.nominal<=self.requested<=self.received
                and self.nominal//60000==self.requested//60000==self.received//60000==wall//60000
                and 0<=wall-self.raw_source<=MAX_AGE_MS)

    def public(self,decision,checked,depth_digest):
        return dict(version=VERSION,reason=REASON,source_kind=SOURCE,
            request_ms=self.requested,receive_ts=self.received,
            raw_recent_excluded_source_ts=self.raw_source,
            raw_recent_excluded_age_ms=checked-self.raw_source,
            qualifying_trade_ts=None,trade_count=0,trade_window_ms=None,trade_imbalance=None,
            rows_total=self.rows,filtered_age=self.aged,filtered_m1=self.m1,
            accepted=0,filtered_future=0,filtered_side=0,
            nominal_ms=self.nominal,decision_ms=decision,checked_ms=checked,
            variant_sha256=self.variant,raw_response_sha256=self.raw_sha256,
            depth_snapshot_sha256=depth_digest)

@dataclass(frozen=True)
class Bound:
    raw:Raw
    depth_digest:str

def parse(c,payload,tape,diagnostic,nominal,requested,received):
    # Independently validate every raw row including old/M1 rows ordinarily
    # skipped before the positive price/quantity parser. Require an explicit
    # successful response and a monotonic timestamp sequence (ties allowed).
    try:
        if (type(payload) is not dict or payload.get('success') is not True
                or ('symbol' in payload and payload['symbol']!=c.get('symbol'))
                or ('code' in payload and not (type(payload['code']) is int and payload['code']==0
                      or type(payload['code']) is str and payload['code']=='0'))
                or not all(type(t) is int for t in (nominal,requested,received))
                or not 0<nominal<=requested<=received
                or nominal//60000!=requested//60000 or requested//60000!=received//60000
                or not native_empty(tape,received)):
            return None
        rows=payload.get('data')
        vid=variant_id(c)
        if type(rows) is not list or not 0<len(rows)<=MAX_ROWS or vid is None:return None
        recent=[];times=[];validated=[];aged=0
        for r in rows:
            if type(r) is not dict or ('symbol' in r and r['symbol']!=c.get('symbol')):return None
            ts,side,m=r.get('t'),r.get('T'),r.get('M')
            if (type(ts) is not int or not 0<ts<=received
                    or type(side) is not int or side not in (1,2)
                    or type(m) is not int or m not in (1,2)):
                return None
            vals=(r.get('p'),r.get('v'))
            if not all(type(v) in (int,float,str) and isfinite(float(v)) and float(v)>0 for v in vals):return None
            if not isfinite(float(vals[0])*float(vals[1])) or float(vals[0])*float(vals[1])<=0:return None
            times.append(ts);validated.append([ts,side,m,*vals])
            if received-ts>MAX_AGE_MS:aged+=1
            elif m==1:recent.append(ts)
            else:return None  # a real qualifying trade must use the normal path
        pairs=list(zip(times,times[1:]))
        if not (all(a<=b for a,b in pairs) or all(a>=b for a,b in pairs)):return None
        if not (recent and diagnostic.get('parse_status')=='NO_QUALIFYING_TRADES'
                and diagnostic.get('rows_total')==diagnostic.get('rows_seen')==len(rows)
                and diagnostic.get('accepted')==diagnostic.get('filtered_future')==diagnostic.get('filtered_side')==0
                and diagnostic.get('filtered_age')==aged and diagnostic.get('filtered_m1')==len(recent)
                and aged+len(recent)==len(rows)):
            return None
        digest=_hash([VERSION,c['symbol'],vid,nominal,requested,received,validated])
        raw=Raw(nominal,requested,received,max(recent),len(rows),aged,len(recent),vid,c['symbol'],digest)
        return raw if raw.valid_at(c,received) else None
    except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
        return None

def stamp(active,witness,row):
    # Called only after the last native creation gate. Preserve the exact
    # immutable proof and actual placement clock on the newly admitted LIMIT.
    from copy import deepcopy
    tape=witness.get('trade_refresh')
    note=row.get('trade_refresh') or {}
    if (not isinstance(tape,dict) or tape.get('version')!=VERSION
            or tape.get('reason')!=REASON or active.get('order_type')!='LIMIT'
            or witness.get('status')!='PASS' or note.get('final_status')!='PASS'
            or tape.get('decision_ms')!=active.get('placed_ts')
            or type(note.get('creation_checked_ms')) is not int):
        return False
    active[KEY]=dict(**deepcopy(tape),placed_ts=active['placed_ts'],
        creation_checked_ms=note['creation_checked_ms'],depth_policy_tag=witness.get('depth_policy_tag'),
        depth_source_ts=witness.get('source_ts'),depth_receive_ts=witness.get('receive_ts'),
        creation_depth_age_ms=note.get('creation_depth_age_ms'),
        creation_raw_age_ms=note['creation_checked_ms']-tape['raw_recent_excluded_source_ts'])
    return True

def copy_tag(row):
    from copy import deepcopy
    v=row.get(KEY)
    return {KEY:deepcopy(v)} if isinstance(v,dict) and v.get('version')==VERSION else {}
