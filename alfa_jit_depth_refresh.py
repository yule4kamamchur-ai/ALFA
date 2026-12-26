"""Bounded native PAPER JIT depth refresh, explicit cycle capability only.

This is NOT a replacement for the ordinary frozen source gate. A later
observation must produce a separately typed receipt and later placement
clock. Native targets only: historical ALT proofs and resting-order
replacement cannot safely be rebound to the later decision by this GET.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
import time

import alfa_primary_depth_gate as ordinary
import mexc_microstructure_v164 as micro
import mexc_signal_gate_v176 as gate
from mexc_geometry import directional_round
from mexc_direction import trigger_age_limit

VERSION = "ALFA_PRIMARY_FINAL_DEPTH_JIT_V1"
SOURCE = "REST_SYSTEM_JIT"
MAX_REFRESHES = 2
TIMEOUT_SECONDS = 2.
URL = "https://api.mexc.com/api/v1/contract/depth/"


def _clock():
    return time.time_ns() // 1_000_000


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _fresh_quote(c, snap, now):
    """A depth-only refresh cannot authenticate a different ticker/mark."""
    try:
        bid, ask = snap["best_bid"], snap["best_ask"]
        mark = c["liquidation_mark"]
        if (not all(_number(v) for v in (bid, ask, c["entry"], c["tick"], c["risk"]))
                or not bid < ask or bid != c["bid"] or ask != c["ask"]
                or bid != mark["bid"] or ask != mark["ask"]
                or type(c["quote_ts"]) is not int or not 0 <= now-c["quote_ts"] <= 60000
                or type(mark["exchange_ts"]) is not int or type(mark["received_ts"]) is not int
                or not 0 < mark["exchange_ts"] <= mark["received_ts"] <= now
                or now-mark["exchange_ts"] > 60000):
            return False
        if c["order_type"] == "MARKET":
            px = ask if c["side"] == 1 else bid
            return directional_round(px, c["tick"], c["side"]) == c["entry"]
        px = ask if c["side"] == 1 else bid
        distance = c["side"] * (px-c["entry"])
        # Same native frozen quote and a genuinely resting LIMIT; not a
        # converted/touched order. Native sizing verifies remaining geometry.
        return distance >= c["tick"] * (1-1e-9)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


@dataclass(frozen=True)
class Result:
    snapshot: dict | None
    nominal_ms: int
    decision_ms: int
    variant: str
    row: dict
    sizing: dict | None
    verdict: dict | None

    @property
    def ready(self):
        return self.snapshot is not None and self.sizing is not None and self.verdict is not None


def refreshed_pass(c):
    proof=c.get("primary_depth_admission") or {}
    return (proof.get("version")==VERSION and proof.get("source_kind")==SOURCE
            and proof.get("status")=="PASS" and proof.get("variant_sha256")==ordinary.variant_id(c))


class Cycle:
    def __init__(self, fetcher, nominal_ms, *, clock=_clock):
        self.fetcher = fetcher
        self.nominal = nominal_ms
        self.clock = clock
        self._preview = {}
        self._attempted = set()
        self._rows = []
        self._rate_limited = False

    def preview_pass(self, c):
        vid = ordinary.variant_id(c)
        if vid:
            # The exact in-memory nominee, not a passed sibling or a supplied
            # candidate flag. No field is added to the candidate or ledger.
            self._preview[id(c)] = (c, vid)

    def confirmed(self, c):
        ref = self._preview.get(id(c))
        return bool(ref and ref[0] is c and ref[1] == ordinary.variant_id(c))

    def try_refresh(self, c, book, old, nominal, *, size_for_time):
        """Call only after native candidate filters and second funded sizing.

        Nothing here writes the book. Valid refresh attempts never retry and
        a failed attempt cannot subsequently be reused by a sibling.
        """
        if nominal != self.nominal or not self.confirmed(c):
            return None
        allowed=getattr(self.fetcher,"can_request",None)
        if callable(allowed) and not allowed():
            return None
        if c.get("primary_target_origin") not in ("NATIVE_DETECTOR", "NATIVE_BASE"):
            return None
        if self._rate_limited or len(self._attempted) >= MAX_REFRESHES or c.get("symbol") in self._attempted:
            return None
        before_clock = self.clock()
        known=c.get("signal_known_ts")
        if (type(before_clock) is not int or before_clock//60000!=nominal//60000
                or not nominal<=before_clock or type(known) is not int
                or not 0<=before_clock-known<trigger_age_limit(c.get("trigger_tf"))
                or c.get("quote_valid") is not True):
            return None
        before = ordinary.check(c, old, nominal, before_clock)
        # UNKNOWN is not proof of a formerly valid native observation.
        if before["status"] != "STALE":
            return None
        # Do not start a GET for a candidate already lacking a fresh native
        # quote/mark or a fresh, complete retained trade observation.
        vid = ordinary.variant_id(c)
        symbol = c.get("symbol")
        if type(symbol) is not str or re.fullmatch(r"[A-Z0-9]{1,24}_USDT",symbol) is None:
            return None
        if not _fresh_quote(c, {"best_bid": c.get("bid"), "best_ask": c.get("ask")}, before_clock):
            return None
        if not self._valid_trade(old, before_clock):
            return None
        # The unchanged gate also protects signal age & existing spread/flow.
        if not gate.check(c,old,book,before_clock)["ok"]:
            return None
        if callable(allowed) and not allowed():
            return None
        self._attempted.add(symbol)
        row = dict(variant_sha256=vid, symbol=symbol, status="ERROR", reason="JIT_ERROR",
                   before=self._timing(before["source_ts"], before["receive_ts"], before_clock),
                   after=None)
        self._rows.append(row)
        def failed(reason, decision, status="ERROR", snap=None):
            row["reason"], row["status"] = reason, status
            if snap is not None:
                row["after"] = self._timing(snap["depth_ts"], snap["depth_received_ts"], decision)
            return Result(None, nominal, decision, vid, row, None, None)
        try:
            payload = self.fetcher(URL + symbol + "?limit=10", timeout=TIMEOUT_SECONDS)
            rcv = self.clock()
            if type(payload) is not dict or payload.get("success") is False or type(payload.get("data")) is not dict:
                return failed("JIT_INVALID_RESPONSE", rcv)
            d = payload["data"]
            ts = d.get("timestamp")
            if type(ts) is not int or not 0 < ts <= rcv or rcv < before_clock or ts < before["source_ts"]:
                return failed("JIT_INVALID_SOURCE_CLOCK", rcv)
            for side in ("asks", "bids"):
                # Actual REST contracts/order counts; reject malformed, duplicate,
                # partial or boolean levels rather than silently parsing a prefix.
                levels = d.get(side)
                if (type(levels) is not list or len(levels) != 10
                        or any(type(r) is not list or len(r) != 3 or not all(_number(x) for x in r)
                               for r in levels)
                        or len({r[0] for r in levels}) != len(levels)):
                    return failed("JIT_INCOMPLETE_DEPTH", rcv)
            if rcv-ts > ordinary.MAX_AGE_MS:
                snap = dict(depth_ts=ts, depth_received_ts=rcv)
                return failed(ordinary.STALE, rcv, "STALE", snap)
            snap = micro.parse_depth(payload, rcv)
            snap.update({k: old.get(k) for k in ("trade_received_ts", "trade_ts", "trade_count",
                        "trade_window_ms", "trade_imbalance")})
            snap["symbol"] = symbol
            decision = self.clock()
            if decision < rcv or decision <= nominal or decision//60000 != nominal//60000:
                return failed("JIT_DECISION_PREFIX_CHANGED", decision, snap=snap)
            if decision-ts > ordinary.MAX_AGE_MS:
                return failed(ordinary.STALE, decision, "STALE", snap)
            if not _fresh_quote(c, snap, decision):
                return failed("JIT_BBO_OR_MARK_CHANGED", decision, snap=snap)
            if not self._valid_trade(snap, decision):
                return failed("JIT_TRADE_FLOW_STALE", decision, snap=snap)
            verdict = gate.check(c, snap, book, decision)
            if not verdict["ok"]:
                return failed(verdict.get("reason") or "JIT_FLOW_BLOCKED", decision, snap=snap)
            sizing = size_for_time(c, decision)
            if sizing is None:
                return failed("JIT_FINAL_RECHECK_FAILED", decision, snap=snap)
            row.update(status="READY", reason=None, after=self._timing(ts, rcv, decision))
            return Result(snap, nominal, decision, vid, row, sizing, verdict)
        except Exception as exc:
            # A shared transport exposes HTTP 429 as status/code or its own
            # typed RateLimited. Do not issue the second bounded refresh.
            if (getattr(exc, "code", None) == 429 or getattr(exc, "status", None) == 429
                    or type(exc).__name__ == "RateLimited"):
                self._rate_limited = True
            return failed("JIT_ERROR_" + type(exc).__name__, before_clock)

    @staticmethod
    def _valid_trade(snap, now):
        try:
            a, b = snap["trade_ts"], snap["trade_received_ts"]
            v = snap["trade_imbalance"]
            return bool(type(a) is int and type(b) is int and 0 < a <= b <= now
                        and now-a <= micro.MAX_AGE_MS and type(snap["trade_count"]) is int
                        and snap["trade_count"] > 0 and type(v) in (int, float)
                        and math.isfinite(v) and -1 <= v <= 1)
        except (KeyError, TypeError, ValueError):
            return False

    @staticmethod
    def _timing(ts, rcv, actual):
        if all(type(x) is int for x in (ts, rcv, actual)) and 0 < ts <= rcv <= actual:
            return dict(source_to_receive_ms=rcv-ts, receive_to_target_ms=actual-rcv,
                        total_age_ms=actual-ts)
        return None

    def final_check(self, c, result, old, actual):
        """Actual scanner creation-boundary proof; do not relax t0's check."""
        if not result.ready:
            w = ordinary.check(c, old, result.nominal_ms, actual)
            if w["status"] == "PASS":  # wall clock rollback must never rescue
                w.update(status="UNKNOWN", reason=ordinary.UNKNOWN)
            return w
        snap = result.snapshot
        ts, rcv = snap["depth_ts"], snap["depth_received_ts"]
        proof = dict(version=VERSION, source_kind=SOURCE, variant_sha256=result.variant,
                     status="UNKNOWN", reason=ordinary.UNKNOWN, source_ts=ts,
                     receive_ts=rcv, checked_ms=actual, age_ms=None, snapshot_sha256=None,
                     nominal_ms=result.nominal_ms, jit_decision_ms=result.decision_ms)
        result.row["after"] = self._timing(ts, rcv, actual)
        if (ordinary.variant_id(c) == result.variant and type(actual) is int
                and 0 < ts <= rcv <= result.decision_ms <= actual
                and result.nominal_ms <= rcv and actual//60000 == result.decision_ms//60000
                and snap.get("depth_layout") == micro.REST_DEPTH_LAYOUT
                and _fresh_quote(c, snap, actual) and self._valid_trade(snap, actual)
                and c.get("sizing") is result.sizing):
            proof.update(age_ms=actual-ts, snapshot_sha256=ordinary._hash(
                [c["symbol"], ts, rcv, snap["best_bid"], snap["best_ask"], micro.REST_DEPTH_LAYOUT,
                 snap["depth_count_imbalance"], snap["depth_qty_imbalance"]]))
            proof.update(status="PASS", reason=None) if proof["age_ms"] <= ordinary.MAX_AGE_MS else proof.update(status="STALE", reason=ordinary.STALE)
        result.row.update(status=proof["status"], reason=proof["reason"])
        return proof

    def report(self):
        return dict(jit_source_kind=SOURCE,jit_attempts=len(self._rows),
                    jit_fresh_pass=sum(r["status"] == "PASS" for r in self._rows),
                    jit_still_stale=sum(r["status"] == "STALE" for r in self._rows),
                    jit_error=sum(r["status"] not in ("PASS", "STALE") for r in self._rows),
                    jit_records=[dict(r) for r in self._rows])
