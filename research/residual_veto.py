"""Offline select-or-skip comparison of ALFA v178 arm A. Never places an order.

Usage: python3 research/residual_veto.py --split 2026-12-20T06:30:00Z memory.json
Use '-' to read the same JSON from stdin. No network, state saves or tuning.
The frozen rule skips only an adverse and deteriorating BTC-adjusted residual.
Result: net R per historical research opportunity, not strategy/account USDT.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
import sys

STEP = 15 * 60 * 1000


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def stamp(x):
    return type(x) is int and x > 0


def decision(r):
    residual = (r.get("context") or {}).get("residual") or {}
    side, placed, asof = r.get("side"), r.get("placed_ts"), residual.get("asof")
    z, turn = residual.get("z60"), residual.get("turn")
    if (type(side) is not int or side not in (-1, 1)
            or not stamp(placed) or not stamp(asof) or asof % STEP
            or not 0 <= placed - asof < STEP or not all(map(number, (z, turn)))):
        return "keep_unknown"
    return "skip" if side * z <= -.75 and side * turn <= 0 else "keep"


def label(arm):
    status = arm.get("status")
    if status is None:
        return "pending", None
    if status == "expired" and arm.get("net_r") == 0 and arm.get("opened_ts") is None:
        if str(arm.get("reason", "")).startswith("LIMIT_"):
            return "expired", 0.
    if (status == "closed" and arm.get("quality") == "OBSERVED_M1"
            and stamp(arm.get("opened_ts")) and number(arm.get("net_r"))):
        return "filled", arm["net_r"]
    return "censored_or_unsupported", None


def report(memory, split):
    pairs = memory["parallel_v164"]["books"]["V168_PROFIT_5_7"]["v178_pairs"]
    asof = memory["last_run_ts"]
    if not stamp(asof) or not stamp(split) or split >= asof:
        raise ValueError("Need a UTC split earlier than the snapshot")
    rows = [(r["identity"], r) for r in pairs["results"]] + list(pairs["active"].items())
    if len({k for k, _ in rows}) != len(rows):
        raise ValueError("Duplicate opportunity; do not combine overlapping snapshots")
    out = defaultdict(lambda: {"counts": Counter(), "baseline_net_r": 0., "candidate_net_r": 0.})
    for _, r in rows:
        placed, arm = r["placed_ts"], r["arms"]["A"]
        if not stamp(placed) or placed > asof:
            raise ValueError("Invalid opportunity timestamp")
        lbl, pnl = label(arm)
        end = arm.get("end_ts")
        if pnl is not None and (not stamp(end) or not placed <= end <= asof):
            raise ValueError("Invalid outcome timestamp")
        if lbl == "filled" and not placed <= arm["opened_ts"] <= end:
            raise ValueError("Invalid fill timestamp")
        period = ("holdout" if placed >= split else
                  "development" if stamp(end) and end < split else "purged")
        group = out[period + "/" + str(r.get("source", "UNKNOWN"))]
        counts = group["counts"]
        counts[lbl] += 1
        rule = decision(r)
        counts["rule_" + rule] += 1
        if pnl is None:
            continue
        counts["labeled"] += 1
        counts["skipped_labeled"] += int(rule == "skip")
        counts["retained_fills"] += int(rule != "skip" and lbl == "filled")
        group["baseline_net_r"] += pnl
        group["candidate_net_r"] += 0. if rule == "skip" else pnl
    for g in out.values():
        g["delta_r"] = g["candidate_net_r"] - g["baseline_net_r"]
        n = g["counts"]["labeled"]
        g["delta_r_per_labeled_opportunity"] = g["delta_r"] / n if n else None
    return {"snapshot_ms": asof, "split_ms": split, "rows": len(rows),
            "registered_counter": pairs.get("counts", {}).get("registered"),
            "kind": "retained research window; no portfolio replay", "groups": out}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("memory")
    p.add_argument("--split", required=True, help="Offset-aware ISO date/time")
    args = p.parse_args()
    dt = datetime.fromisoformat(args.split.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        p.error("--split requires a timezone")
    if args.memory == "-":
        data = json.load(sys.stdin)
    else:
        with open(args.memory, encoding="utf-8") as f:
            data = json.load(f)
    print(json.dumps(report(data, int(dt.timestamp() * 1000)), indent=2,
                     sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
