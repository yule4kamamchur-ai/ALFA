"""Detached native PB source/state binding, no runtime caller or I/O.
Exact Source implementation d870cca7; scheduler/owner provides trusted clocks
and verifies runtime/lease unchanged. Watch cannot promote frame-bound CTS to
the existing native exact BBO event receipt.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json,re
from ops.alfa_mexc_pb_depth_off import Hold,_d
from ops.alfa_mexc_pb_source_off import Source

def digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()

@dataclass(frozen=True)
class NativeBinding:
    runtime_sha: str
    lease_generation: int
    active_sha256: str
    sizing_sha256: str
    trade_id: str
    signal_id: str
    signal_event_key: str
    symbol: str
    phase: str
    action_side: str
    planned_contracts: Decimal
    displayed_top: tuple
    top_has_planned_contracts: bool
    price_change: object
    quote_change: object
    # This is deliberately NOT an OBSERVED native BBO event clock.
    bbo_event_clock_status: str = "UNKNOWN_FRAME_BOUND_ONLY"
    execution: str = "UNKNOWN"
    watch_status: str = "HOLD_NATIVE_BBO_EVENT_CLOCK"
    jit_status: str = "SOURCE_ONLY_REBUILD_NATIVE_GEOMETRY"

def _epoch(value):
    return type(value) is int and 10**12<=value<10**13

def _bind(active,receipt,runtime_sha,lease_generation):
    if type(runtime_sha) is not str or not re.fullmatch("[0-9a-f]{40}",runtime_sha) or type(lease_generation) is not int or lease_generation<=0:
        raise Hold("NATIVE_OWNER_ID")
    if type(active) is not dict or active.get("alpha_profile")!="V168_PROFIT_5_7" or active.get("symbol")!=receipt.symbol or active.get("v178_pair") or active.get("data_gap"):
        raise Hold("NATIVE_ACTIVE")
    ids=tuple(active.get(k) for k in ("trade_id","signal_id","signal_event_key"))
    if not all(type(x) is str and x for x in ids):raise Hold("NATIVE_IDENTITY")
    phase=active.get("phase");side=active.get("side")
    if phase not in ("OPEN","PENDING_LIMIT") or type(side) is not int or side not in (-1,1):raise Hold("NATIVE_ACTIVE")
    placed=active.get("placed_ts");cursor=active.get("processed_until_ts")
    if not all(_epoch(v) for v in (placed,cursor,receipt.decision_ms)) or not placed<=cursor<=receipt.decision_ms:raise Hold("NATIVE_CURSOR")
    effective=active.get("stop_effective_ts")
    if effective is not None and (not _epoch(effective) or not placed<=effective<=cursor):
        raise Hold("NATIVE_STOP_CHRONOLOGY")
    if phase=="PENDING_LIMIT":
        expiry=active.get("expires_ts")
        if active.get("order_type")!="LIMIT" or active.get("alpha_limit_strict") is not True or active.get("opened_ts") is not None or not _epoch(expiry) or not 0<expiry-placed<=900000 or receipt.decision_ms>=expiry:
            raise Hold("NATIVE_PENDING_OR_TTL")
    else:
        opened=active.get("opened_ts")
        if not _epoch(opened) or not placed<=opened<=cursor<=receipt.decision_ms:
            raise Hold("NATIVE_OPEN_CHRONOLOGY")
        if effective is not None and effective<opened:raise Hold("NATIVE_STOP_CHRONOLOGY")
    if _d(active.get("tick"))!=receipt.tick:raise Hold("NATIVE_TICK")
    for name in ("entry","stop","tp"):
        if _d(active.get(name))<=0 or _d(active[name])%receipt.tick:raise Hold("NATIVE_GEOMETRY_TICK")
    z=active.get("sizing")
    if type(z) is not dict or not z.get("primary_leverage_witness_sha256"):raise Hold("NATIVE_SIZING")
    w=z.get("primary_leverage_witness")
    if type(w) is not dict or type(w.get("quantity")) is not dict:raise Hold("NATIVE_SIZING")
    q=w["quantity"]
    contracts=_d(q.get("contracts"));cs=_d(q.get("contract_size"));step=_d(q.get("contract_step"))
    if contracts<=0 or step<=0 or cs<=0 or contracts%step or cs!=receipt.contract_size or step!=receipt.volume_step or _d(q.get("qty"))!=contracts*cs:
        raise Hold("NATIVE_CONTRACT_UNITS")
    if any(_d(z.get(k))!=_d(q.get(k)) for k in ("contracts","contract_size","contract_step")):raise Hold("NATIVE_SIZING_CONSISTENCY")
    # Entry consumes opposite book side; open-position exit consumes reverse.
    buy=(side==1) if phase=="PENDING_LIMIT" else (side==-1)
    top=receipt.asks[0] if buy else receipt.bids[0]
    change=receipt.ask_change if buy else receipt.bid_change
    price_change=receipt.ask_price_change if buy else receipt.bid_price_change
    return NativeBinding(runtime_sha,lease_generation,digest(active),digest(z),*ids,receipt.symbol,phase,
      "ASK" if buy else "BID",contracts,top,top[1]>=contracts,price_change,change)

@contextmanager
def bind_active(source,receipt,*,active,runtime_sha,lease_generation,clock_ms,verify_fenced_owner,verify_native_witness):
    """Keep source locked across detached native preparation and the caller's
    final CAS. Neither callback alone grants authority. Only the existing
    native lease+CAS owner may call. Must invoke check() at actual decision
    and immediately before CAS. No native row is manufactured here.
    """
    if type(source) is not Source:raise Hold("NATIVE_SOURCE_TYPE")
    with source._lock:
        source.require_current(receipt,decision_ms=clock_ms())
        bound=_bind(active,receipt,runtime_sha,lease_generation)
        def check():
            # Verify actual persisted owner+runtime first; then current source
            # against actual local time, before the protected operation.
            if digest(active)!=bound.active_sha256 or verify_fenced_owner(runtime_sha,lease_generation,bound.active_sha256) is not True:
                raise Hold("NATIVE_OWNER_OR_STATE_CHANGED")
            if verify_native_witness(active,active["sizing"]) is not True:
                raise Hold("NATIVE_LEVERAGE_WITNESS")
            now=clock_ms()
            if not _epoch(now):raise Hold("NATIVE_DECISION_CLOCK")
            if bound.phase=="PENDING_LIMIT" and now>=active["expires_ts"]:
                raise Hold("NATIVE_PENDING_OR_TTL")
            source.require_current(receipt,decision_ms=now)
            return bound
        check()
        yield bound,check

