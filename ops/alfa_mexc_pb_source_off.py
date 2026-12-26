"""Pure PB receipt adapter. No network, scanner caller, or trading side effects.
Requires exact ops.alfa_mexc_pb_depth_off from PR103 (pinned provider schema).
Caller owns unique connection generation, trusted local receipt/apply/decision clocks,
and independently verified native contract metadata. This is not a fill witness.
"""
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from threading import RLock
from ops.alfa_mexc_pb_depth_off import Book, Hold, decode, _d
from mexc_microstructure_v164 import imbalance

PB_DEPTH_LAYOUT = 'MEXC_CONTRACT_PB_PRICE_CONTRACTS_ORDERS_V1'

@dataclass(frozen=True)
class EngineFrameAnchor:
    generation: str
    version: int
    cts_ms: int
    system_ms: int
    receive_ms: int
    apply_ms: int
    frame_sha256: str

@dataclass(frozen=True)
class TopChange:
    side: str
    previous: tuple
    current: tuple
    begin: int
    end: int
    observed_cts_ms: int
    system_ms: int
    receive_ms: int
    apply_ms: int
    frame_sha256: str
    # Merged updates can hide transient top changes. This is the frame's
    # engine-clock upper bound, not a per-level timestamp or a fill.
    timing: str = "CONTIGUOUS_FRAME_BOUND_NOT_PER_LEVEL"
    prior_frame: EngineFrameAnchor | None = None

@dataclass(frozen=True)
class PriceChangeInterval:
    """Only exchange-clock bounds of net top-price change, no quote event.

    The local/exchange clock offset is not proven by a receive timestamp.
    This detached receipt must never be passed as a native fill or quote_ts.
    """
    symbol: str
    generation: str
    side: str
    change: TopChange | None
    lower_engine_cts_ms: int | None
    upper_engine_cts_ms: int | None
    decision_ms: int
    status: str
    exact_bbo_event_ms: None = None
    local_chronology_status: str = "UNKNOWN_NO_VERIFIED_CLOCK_BOUND"
    execution: str = "UNKNOWN"

@dataclass(frozen=True)
class DepthProjection:
    """Detached engine-book arithmetic only; not a native V176 or PR99 input."""
    symbol: str
    generation: str
    version: int
    frame_sha256: str
    cts_ms: int
    receive_ms: int
    decision_ms: int
    bids: tuple
    asks: tuple
    v176_qty_imbalance: float
    v176_count_imbalance: float
    layout: str = PB_DEPTH_LAYOUT
    status: str = "OBSERVED_ENGINE_TOP10_ARITHMETIC_ONLY"
    native_status: str = "HOLD_PB_CLOCK_BOUND_UNKNOWN"
    exact_bbo_event_ms: None = None
    local_chronology_status: str = "UNKNOWN_NO_VERIFIED_CLOCK_BOUND"
    execution: str = "UNKNOWN"

@dataclass(frozen=True)
class BookReceipt:
    symbol: str
    generation: str
    tick: Decimal
    contract_size: Decimal
    volume_step: Decimal
    spec_source: str
    seed_version: int
    version: int
    begin: int
    cts_ms: int
    system_ms: int
    receive_ms: int
    apply_ms: int
    decision_ms: int
    frame_sha256: str
    bids: tuple
    asks: tuple
    bid_change: TopChange | None
    ask_change: TopChange | None
    bid_price_change: TopChange | None
    ask_price_change: TopChange | None
    execution: str = "UNKNOWN"
    bid_levels: tuple = ()
    ask_levels: tuple = ()
    @property
    def age_ms(self):
        return self.decision_ms-self.cts_ms
    def require_current(self, generation, decision_ms):
        # Re-evaluation may only reject an expired receipt, never rewrite it.
        if generation!=self.generation or type(decision_ms) is not int or not self.decision_ms<=decision_ms<=self.cts_ms+2000:
            raise Hold("RECEIPT_NOT_CURRENT")
        return self

class Source:
    """One connection generation; invalidate on close/gap. Reconnect requires
    new Source and seed; no change witness is carried across generations.
    Immutable receipts are snapshots, not authorization to trade later.
    """
    def __init__(self, *, symbol, generation, tick, contract_size, volume_step,
                 spec_source, seed_payload, seed_receive_ms):
        if not all(type(v) is str and 0<len(v)<=200 for v in (symbol,generation,spec_source)):
            raise Hold("NATIVE_SPEC_OR_GENERATION")
        self._lock=RLock()
        self._generation=generation
        self._size=_d(contract_size)
        self._step=_d(volume_step)
        if self._size<=0 or self._step<=0:raise Hold("NATIVE_CONTRACT_UNITS")
        self._spec_source=spec_source
        self._book=Book(symbol,tick,seed_payload,seed_receive_ms)
        self._seed_version=self._book.version
        self._applied=seed_receive_ms
        self._observed=seed_receive_ms
        self._system=None
        self._frame_hash=None
        self._issued=None
        self._change={"bid":None,"ask":None}
        self._price_change={"bid":None,"ask":None}
        self._units(self._book.bids.items())
        self._units(self._book.asks.items())
    def _units(self, rows):
        if any(q%self._step for _,(q,n) in rows):raise Hold("CONTRACT_VOLUME_STEP")
    def invalidate(self):
        with self._lock:
            self._book.dead=True
            self._book.valid=False
            self._issued=None
            self._change={"bid":None,"ask":None}
            self._price_change={"bid":None,"ask":None}
    def _top(self):
        b=self._book
        bp=max(b.bids);ap=min(b.asks)
        return {"bid":(bp,b.bids[bp][0]),"ask":(ap,b.asks[ap][0])}
    def apply_frame(self, frame, *, receive_ms, apply_ms):
        with self._lock:
            b=self._book
            if b.dead:raise Hold("LATCHED")
            try:
                if not all(type(v) is int for v in (receive_ms,apply_ms)) or not receive_ms<=apply_ms<10**13 or apply_ms<max(self._applied,self._observed):
                    raise Hold("LOCAL_APPLY_CLOCK")
                u=decode(frame,b.symbol,b.tick,receive_ms)
                if self._system is not None and u.system_ms<self._system:
                    raise Hold("SYSTEM_CLOCK_REGRESSION")
                self._units(u.bids);self._units(u.asks)
                before=self._top()
                previous=b.last
                # REST seed has no matching-engine CTS. Only a prior actual
                # contiguous PB update can supply the lower exchange-clock bound.
                prior_frame=(EngineFrameAnchor(self._generation,previous.end,previous.engine_ms,
                    previous.system_ms,previous.receive_ms,self._applied,self._frame_hash)
                    if previous is not None else None)
                digest=sha256(frame).hexdigest()
                b.apply(u)
                after=self._top()
                for side in ("bid","ask"):
                    if before[side]!=after[side]:
                        c=TopChange(side,before[side],after[side],u.begin,u.end,
                          u.engine_ms,u.system_ms,u.receive_ms,apply_ms,digest,prior_frame=prior_frame)
                        self._change[side]=c
                        if before[side][0]!=after[side][0]:self._price_change[side]=c
                self._applied=apply_ms
                self._system=u.system_ms
                self._frame_hash=digest
                self._issued=None
            except Exception:
                self.invalidate()
                raise
    def observe(self, *, decision_ms):
        with self._lock:
            if type(decision_ms) is not int or decision_ms<max(self._applied,self._observed):
                raise Hold("LOCAL_DECISION_CLOCK")
            self._observed=decision_ms
            b=self._book
            b.observe(decision_ms)
            u=b.last
            # Never promise depth beyond the REST seed's known outer boundary.
            # Keep exact immutable known levels and native contract units.
            bid_levels=tuple(sorted(((p,q,n) for p,(q,n) in b.bids.items() if p>=b.bid_boundary),reverse=True))
            ask_levels=tuple(sorted((p,q,n) for p,(q,n) in b.asks.items() if p<=b.ask_boundary))
            bids=tuple((p,q) for p,q,_ in bid_levels)
            asks=tuple((p,q) for p,q,_ in ask_levels)
            self._issued=BookReceipt(b.symbol,self._generation,b.tick,self._size,self._step,
              self._spec_source,self._seed_version,b.version,u.begin,u.engine_ms,u.system_ms,
              u.receive_ms,self._applied,decision_ms,self._frame_hash,bids,asks,
              self._change["bid"],self._change["ask"],self._price_change["bid"],self._price_change["ask"],
              bid_levels=bid_levels,ask_levels=ask_levels)
            return self._issued
    def depth_projection(self, receipt, *, decision_ms):
        """Current-source top10 arithmetic, never native quote or age proof.

        The finite REST seed boundary is part of the source contract. If the
        known side has fewer than ten levels, do not infer unseen levels or
        normalize an incomplete side. Count-only deltas alter this receipt
        without fabricating a new top quantity/price change witness.
        """
        with self._lock:
            self.require_current(receipt,decision_ms=decision_ms)
            bids=receipt.bid_levels[:10];asks=receipt.ask_levels[:10]
            if len(bids)!=10 or len(asks)!=10:
                raise Hold("TOP10_SEED_BOUNDARY_UNKNOWN")
            # Native REST's compact aliases are swapped; V176's named qty
            # uses contracts and count uses displayed order counts. This
            # detached result supplies the arithmetic, not the REST tag.
            contracts=imbalance(sum(float(q) for _,q,_ in bids),sum(float(q) for _,q,_ in asks))
            orders=imbalance(sum(float(n) for _,_,n in bids),sum(float(n) for _,_,n in asks))
            if contracts is None or orders is None:raise Hold("TOP10_PROJECTION_UNKNOWN")
            return DepthProjection(receipt.symbol,receipt.generation,receipt.version,
                receipt.frame_sha256,receipt.cts_ms,receipt.receive_ms,decision_ms,
                bids,asks,contracts,orders)

    def price_change_interval(self, receipt, side, *, decision_ms):
        """Return the actual previous/current frame interval, if observed.

        Exact source receipt and current source generation are mandatory.
        A later unchanged/quantity-only frame cannot move the price interval.
        This API does not verify a native active slot, clock offset, strict
        fill threshold, queue, or earlier lifecycle barriers; no admission.
        """
        with self._lock:
            self.require_current(receipt,decision_ms=decision_ms)
            if side not in ("bid","ask"):raise Hold("INTERVAL_SIDE")
            c=self._price_change[side]
            if c is None:
                return PriceChangeInterval(receipt.symbol,receipt.generation,side,None,None,None,
                    decision_ms,"UNKNOWN_NO_PRICE_CHANGE")
            p=c.prior_frame
            if p is None:
                return PriceChangeInterval(receipt.symbol,receipt.generation,side,c,None,c.observed_cts_ms,
                    decision_ms,"UNKNOWN_NO_PREVIOUS_ENGINE_FRAME")
            if p.generation!=receipt.generation or p.version+1!=c.begin or p.cts_ms>c.observed_cts_ms:
                raise Hold("INTERVAL_CONTINUITY")
            if p.cts_ms==c.observed_cts_ms:
                status="UNKNOWN_ENGINE_CLOCK_RESOLUTION"
            elif decision_ms-c.observed_cts_ms>2000:
                status="HISTORICAL_ENGINE_INTERVAL_ONLY"
            else:status="OBSERVED_ENGINE_INTERVAL_ONLY"
            return PriceChangeInterval(receipt.symbol,receipt.generation,side,c,p.cts_ms,c.observed_cts_ms,
                decision_ms,status)
    def require_current(self, receipt, *, decision_ms):
        """Use at consumer's actual decision while source owner is live.
        Reject after newer frame or invalidation; do not reuse old geometry.
        """
        with self._lock:
            if receipt is not self._issued or self._book.dead or not self._book.valid or receipt.version!=self._book.version or receipt.frame_sha256!=self._frame_hash:
                raise Hold("RECEIPT_SUPERSEDED")
            if type(decision_ms) is not int or decision_ms<self._observed:
                raise Hold("LOCAL_DECISION_CLOCK")
            self._observed=decision_ms
            return receipt.require_current(self._generation,decision_ms)
