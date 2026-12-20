#!/usr/bin/env python3
"""Export an allowlisted, read-only ALFA PAPER dashboard snapshot."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile


def mapping(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def number(value, *, low=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # Keep malformed/unbounded values out of the renderer.
    if abs(value) > 1e14 or not math.isfinite(value):
        return None
    if low is not None and value < low:
        return None
    return round(value, 8)


def count(value):
    return value if type(value) is int and 0 <= value <= 10**9 else None


def stamp(value):
    if type(value) is not int or not 1577836800000 <= value < 4102444800000:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


def token(value, pattern=r"[A-Z][A-Z0-9_]{0,63}"):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def side(value):
    if type(value) is int and value in (-1, 1):
        return "LONG" if value == 1 else "SHORT"
    return value if value in ("LONG", "SHORT") else None


def flag(value):
    return value if type(value) is bool else None


def position(row, *, closed=False):
    symbol = token(row.get("symbol"), r"[A-Z0-9]{2,18}_USDT")
    direction = side(row.get("side"))
    if not symbol or not direction:
        return None
    opened = stamp(row.get("opened_ts"))
    placed = stamp(row.get("placed_ts"))
    out = {
        "symbol": symbol,
        "side": direction,
        "setup": token(row.get("v167_route")),
        "order_type": row.get("order_type") if row.get("order_type") in ("MARKET", "LIMIT") else None,
        "placed_at": placed,
        "opened_at": opened,
    }
    if closed:
        ended = stamp(row.get("closed_ts"))
        if ended is None:
            return None
        out.update(
            closed_at=ended,
            close_origin=row.get("close_origin") if row.get("close_origin") in ("MANUAL", "BOT") else None,
            reason=token(row.get("reason")),
            net_usdt=number(row.get("net_usd")),
        )
    elif opened:
        out["phase"] = "OPEN"
    elif row.get("phase") == "PENDING_LIMIT" and placed:
        out["phase"] = "PENDING_LIMIT"
    else:
        return None
    return out


def open_entries(state):
    out = []
    seen = set()
    for name in ("oil_slot", "cm_slot", "metal_slot"):
        slot = mapping(state.get(name))
        candidates = rows(slot.get("active_positions")) + [slot.get("active")]
        for candidate in candidates:
            p = position(mapping(candidate))
            if p is None:
                continue
            key = (p["symbol"], p["side"], p["phase"], p["placed_at"], p["opened_at"])
            if key not in seen:
                out.append(p)
                seen.add(key)
    return out[:30]


def abc_totals(research):
    if not isinstance(research.get("routes"), dict):
        return None
    route_data = research["routes"]
    totals = {"active": 0, "completed": 0, "excluded": 0, "fills": {}}
    names = {"active": "active", "completed": "complete", "excluded": "censored"}
    for key, field in names.items():
        vals = [count(mapping(row).get(field)) for row in route_data.values()]
        totals[key] = sum(vals) if all(v is not None for v in vals) else None
    for label in "ABC":
        vals = [
            count(mapping(mapping(row).get(label)).get("fills"))
            for row in route_data.values()
        ]
        totals["fills"][label] = sum(vals) if all(v is not None for v in vals) else None
    totals["routes"] = []
    for route, value in sorted(route_data.items()):
        if not token(route):
            continue
        row = mapping(value)
        totals["routes"].append({
            "setup": route,
            "active": count(row.get("active")),
            "completed": count(row.get("complete")),
            "fills_a": count(mapping(row.get("A")).get("fills")),
            "fills_b": count(mapping(row.get("B")).get("fills")),
            "fills_c": count(mapping(row.get("C")).get("fills")),
        })
    return totals


def snapshot(state):
    source = mapping(state.get("alfa_runtime"))
    if source.get("project") != "ALFA" or source.get("mode") != "PAPER":
        raise ValueError("Input not marked as an ALFA PAPER runtime snapshot")
    updated = stamp(state.get("updated_ts"))
    summary = mapping(state.get("main_summary"))
    if updated is None or summary.get("asof_ts") != state.get("updated_ts"):
        raise ValueError("Scanner and PAPER timestamps do not match")
    if summary.get("mode") != "PAPER_SEPARATE_ACCOUNT" or state.get("main_status") != "OK":
        raise ValueError("A valid ALFA PAPER account snapshot is required")
    health = mapping(state.get("health")).get("status")
    trades = [
        p for item in rows(state.get("closed_history"))
        if (p := position(mapping(item), closed=True)) is not None
    ]
    trades.sort(key=lambda p: p["closed_at"], reverse=True)
    perf = {
        "balance_usdt": number(summary.get("balance_usdt"), low=0),
        "equity_usdt": number(summary.get("equity_usdt"), low=0),
        "realised_usdt": number(summary.get("realised_usdt")),
        "trades": count(summary.get("trades")),
        "wins": count(summary.get("wins")),
        "win_rate_pct": number(summary.get("wr_pct"), low=0),
        "profit_factor": number(summary.get("pf"), low=0),
        "weekly_closed_usdt": number(summary.get("weekly_closed_usdt")),
        "weekly_full": flag(summary.get("weekly_full")),
    }
    if perf["win_rate_pct"] is not None and perf["win_rate_pct"] > 100:
        perf["win_rate_pct"] = None
    if not perf["trades"]:
        perf["win_rate_pct"] = None
        perf["profit_factor"] = None
    quarantine = []
    for item in rows(mapping(state.get("quarantine_monitor")).get("routes")):
        item = mapping(item)
        route = token(item.get("route"))
        if not route:
            continue
        q = item.get("health")
        rehab = mapping(item.get("v180_rehabilitation"))
        phase = rehab.get("state")
        quarantine.append({
            "setup": route,
            "legacy_status": q if q in ("ACTIVE", "SHADOW_QUARANTINE", "PROBATION_STRICT", "PROBATION_REHABILITATED") else None,
            "legacy_shadow_count": count(item.get("shadow_after_n")),
            "abc_status": phase if phase in ("COLLECTING", "EVIDENCE_READY") else None,
            "abc_primary_closed": count(rehab.get("primary_closed")),
        })
    return {
        "schema_version": 1,
        "project": "ALFA",
        "mode": "PAPER",
        "exchange": "MEXC" if state.get("exchange") == "MEXC" else None,
        "state_at": updated,
        "scan_health": health if health in ("OK", "DEGRADED", "ERROR") else None,
        "performance": perf,
        "entries": open_entries(state),
        "closed": trades[:30],
        "research": abc_totals(mapping(summary.get("v179_setup_optimizer"))),
        "night_pause": flag(summary.get("quiet_hours_active")),
        "quarantine": quarantine[:65],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    if args.state.resolve() == args.output.resolve():
        ap.error("Input and output must be different")
    try:
        if args.state.stat().st_size > 24_000_000:
            raise ValueError("Unexpected oversized raw state")
        with args.state.open(encoding="utf-8") as infile:
            raw = json.load(infile)
        safe = snapshot(mapping(raw))
    except (OSError, ValueError, OverflowError) as err:
        # Do not echo arbitrary raw values, records, or filesystem paths.
        if isinstance(err, (OSError, json.JSONDecodeError)):
            ap.exit(1, "ALFA dashboard export: unable to read valid input JSON\n")
        ap.exit(1, "ALFA dashboard export: " + str(err) + "\n")
    # Atomic replacement; a failed scanner snapshot cannot replace a good output.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".public-state-", dir=args.output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as outfile:
            json.dump(safe, outfile, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            outfile.write("\n")
        os.replace(temp, args.output)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    main()
