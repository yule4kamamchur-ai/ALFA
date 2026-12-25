"""0012 native active-lifecycle preparation, deliberately not a runtime entrypoint.

No network, loop, persistence, admission, new order, dispatch or scheduler.
A single fenced owner must restore and validate a detached primary transaction
and its source observations before invoking this reducer. The production
runtime must publish an explicit supervision transition (never a fake scan).
Until a verified controller lease and native BBO-event producer exist, this
module has no callsite and cannot run in PAPER.
"""
from __future__ import annotations

import math
import os
import re
from hashlib import sha256
import json

PROFILE = "V168_PROFIT_5_7"
FEATURE = "ALFA_PENDING_LIMIT_WATCH_ENABLED"
MAX_AGE_MS = 60_000  # same native quote chronology; not the Depth threshold.
M1 = 60_000


def enabled():
    return os.getenv(FEATURE, "false").lower() == "true"


def _int(value):
    return type(value) is int


def _finite_positive(value):
    return type(value) in (int, float) and 0 < value < math.inf


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def active_snapshot(book):
    """Stable primary slot identity including the native chronology cursor.

    Snapshot is an input to the caller's ownership/compare-and-swap check.
    It does not itself grant, obtain or renew authority.
    """
    if type(book) is not dict or not isinstance(book.get("_v167_slots"), list):
        raise ValueError("WATCH_INVALID_PRIMARY_BOOK")
    out = {}
    seen = set()
    for slot in book["_v167_slots"]:
        if not isinstance(slot, str) or slot in seen:
            raise ValueError("WATCH_INVALID_SLOT")
        seen.add(slot)
        a = book.get(slot + "_active")
        if a is None:
            continue
        if type(a) is not dict or a.get("alpha_profile") != PROFILE or a.get("v178_pair"):
            raise ValueError("WATCH_UNOWNED_ACTIVE")
        sym, side, phase = a.get("symbol"), a.get("side"), a.get("phase")
        if (not isinstance(sym, str) or not re.fullmatch(r"[A-Z0-9]+_USDT", sym)
            or slot != "v168_" + sym.lower() or type(side) is not int or side not in (-1, 1)
            or phase not in ("PENDING_LIMIT", "OPEN")
            or (phase == "PENDING_LIMIT" and (a.get("order_type") != "LIMIT" or a.get("alpha_limit_strict") is not True or a.get("opened_ts") is not None))
            or (phase == "OPEN" and not _int(a.get("opened_ts")))):
            raise ValueError("WATCH_INVALID_ACTIVE")
        ids = tuple(a.get(k) for k in ("trade_id", "signal_id", "signal_event_key"))
        if not all(isinstance(k,str) and k for k in ids):
            raise ValueError("WATCH_UNKNOWN_IDENTITY")
        placed, cursor = a.get("placed_ts"), a.get("processed_until_ts")
        if not _int(placed) or not _int(cursor) or placed > cursor:
            raise ValueError("WATCH_UNKNOWN_CURSOR")
        if phase == "PENDING_LIMIT" and (not _int(a.get("expires_ts")) or a["expires_ts"] <= placed):
            raise ValueError("WATCH_UNKNOWN_EXPIRY")
        out[slot] = {"symbol":sym, "ids":ids, "side":side, "phase":phase,
                     "placed_ts":placed, "cursor":cursor, "expires_ts":a.get("expires_ts"),
                     "stop_effective_ts":a.get("stop_effective_ts"), "opened_ts":a.get("opened_ts")}
    return out


def _validate_row(active, row, receipt, now):
    """Require a bound actual BBO event, never a ticker last-trade/receive-time proxy.

    Source authority itself is the caller's responsibility; the current native
    ticker provenance sets BBO-event clock UNKNOWN and therefore fails here.
    """
    if type(row) is not dict or type(receipt) is not dict:
        return False
    sym, qt = active["symbol"], row.get("quote_ts")
    if (row.get("symbol") != sym or receipt.get("symbol") != sym
        or receipt.get("bbo_event_clock_status") != "OBSERVED"
        or row.get("quote_valid") is not True or row.get("trend_tick_valid") is not True
        or not _int(qt) or receipt.get("bbo_event_timestamp_ms") != qt
        or not active["placed_ts"] < qt <= now or qt <= max(active["cursor"],active["stop_effective_ts"] or 0)
        or now - qt > MAX_AGE_MS):
        return False
    if not all(_finite_positive(row.get(k)) for k in ("bid","ask","price","tick")) or row["bid"] > row["ask"]:
        return False
    if receipt.get("quote_sha256") != _hash([sym,float(row["bid"]),float(row["ask"]),float(row["price"])]):
        return False
    clocks = [receipt.get(k) for k in ("receive","parsed","applied")]
    if any(type(c) not in (tuple,list) or len(c) != 2 or not all(_int(v) and v > 0 for v in c) for c in clocks):
        return False
    if not qt <= clocks[0][0] <= clocks[1][0] <= clocks[2][0] <= now or not clocks[0][1] <= clocks[1][1] <= clocks[2][1]:
        return False
    # Require independently obtained complete M1 coverage through the last
    # completed bar, including the partial placement/cursor minute. Native
    # lifecycle, not this watcher, interprets bars and their barriers.
    bars = row.get("candles_1m")
    if type(bars) is not list or not isinstance(row.get("cluster"),str):
        return False
    timestamps = set()
    for b in bars:
        if type(b) is not dict or not _int(b.get("t")):
            return False
        t = b["t"] * 1000
        if t % M1 or t + M1 > now or t in timestamps:
            return False
        if (not all(_finite_positive(b.get(k)) for k in ("o","h","l","c"))
            or not 0 < b["l"] <= min(b["o"],b["c"]) <= max(b["o"],b["c"]) <= b["h"]):
            return False
        timestamps.add(t)
    cursor=max(active["cursor"], active["stop_effective_ts"] or 0)
    if cursor > now or not timestamps.issuperset(range(cursor//M1*M1,now//M1*M1,M1)):
        return False
    return True


def advance_detached_batch(sc, book, *, expected_snapshot, rows, receipts, now, verify_fenced_owner, enabled_flag=None):
    """Prepare native lifecycle changes only inside the caller's detached stage.

    verify_fenced_owner must validate the actual external lease, expected
    runtime SHA, generation and source receipt binding. No durable lease or
    public-write implementation is provided by this helper; merely calling it
    cannot commit or acknowledge a trade.
    """
    if not (enabled() if enabled_flag is None else enabled_flag is True):
        return {"status":"DISABLED","advanced":0}
    if not _int(now) or now <= int(book.get("last_run_ts") or 0):
        return {"status":"HOLD_CLOCK","advanced":0}
    current=active_snapshot(book)
    if not current:
        return {"status":"NO_ACTIVE","advanced":0}
    if current != expected_snapshot or not verify_fenced_owner(expected_snapshot,rows,receipts,now):
        return {"status":"HOLD_AUTHORITY","advanced":0}
    if set(rows) != {a["symbol"] for a in current.values()} or set(receipts) != set(rows):
        return {"status":"HOLD_COVERAGE","advanced":0}
    for slot,a in current.items():
        r=rows[a["symbol"]]
        if (not _validate_row(a,r,receipts[a["symbol"]],now)
            or r["tick"] != book[slot+"_active"].get("tick")
            or book[slot+"_active"].get("data_gap")):
            return {"status":"HOLD_SOURCE","advanced":0}
    import mexc_profit_v168 as native
    for slot in current:
        active=book[slot+"_active"]
        if not native._valid_primary_leverage_record(active,active.get("sizing") or {}):
            return {"status":"HOLD_NATIVE_WITNESS","advanced":0}
    # Deliberately reuse exactly the normal PAPER cap, night and advance
    # ordering; no direct OPEN/CANCELLED mutation or quote-only fill rule.
    native.cap_existing_primary_lifecycle(book,now)
    native.advance_existing_primary_lifecycle(sc,book,{sym:(row,) for sym,row in rows.items()},now,{})
    recorded=active_snapshot(book)
    # Identity can survive native pending->OPEN or disappear through native
    # cancellation/close only. This detached stage must be discarded on error.
    if any(slot not in current or after["ids"] != current[slot]["ids"] for slot,after in recorded.items()):
        raise ValueError("WATCH_UNEXPECTED_NEW_ORDER")
    return {"status":"PREPARED_NATIVE_TRANSITION","advanced":len(current)}
