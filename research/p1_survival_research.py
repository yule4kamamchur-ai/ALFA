"""OFF-only chronological Trade Survival Engine; no orders or exits.

Structural/volatility mechanics use the existing P1 research functions. The
caller owns the immutable entry/series identity and actual observation clock.
Receiving a valid-shaped record does not prove venue provenance. ARCHIVE_CLOSE
is a chart-only availability assumption, never an executable receipt. No
native callers, env flags, calibration, position writes or auto-exit authority.
"""
from math import isfinite

from research.p1_clock import clock, MINUTE
from research.p1_thesis import thesis, M5, M15

ARM_NAMES = ("C", "D", "E", "F", "G")
MAX_OBSERVATIONS = 2000
MAX_ROWS = 20000


def _unknown(reason, mode):
    return dict(scope="RESEARCH_ONLY", status="UNKNOWN", source_mode=mode,
                reason=reason, A="UNCHANGED_NATIVE", B="INFORMATIONAL_ONLY",
                hypothetical_flags={arm: None for arm in ARM_NAMES},
                H="UNKNOWN_NO_CALIBRATED_OOS_EV",
                I="UNKNOWN_NO_MATCHED_ALL_GATE_REPLACEMENT",
                auto_exit=False)


def _off():
    out = _unknown("EXPLICIT_OPT_IN_REQUIRED", None)
    out["status"] = "OFF"
    return out


def _valid_mode(value):
    return type(value) is str and value in ("RECEIPT", "ARCHIVE_CLOSE")


def _scope_reason(p):
    # This is a research eligibility boundary, not a new trading gate. Old
    # historical records without an explicit target-origin marker are allowed.
    records = [p]
    sizing = p.get("sizing")
    if sizing is not None and type(sizing) is not dict:
        return "POSITION_SCOPE_SHAPE"
    if sizing is not None and "primary_leverage_witness" in sizing:
        witness = sizing["primary_leverage_witness"]
        if type(witness) is not dict or type(witness.get("candidate")) is not dict:
            return "POSITION_SCOPE_SHAPE"
        records.append(witness["candidate"])
    for row in records:
        if any(row.get(k) == "ALTERNATIVE_EXT" for k in ("primary_target_origin", "target_origin")):
            return "ALTERNATIVE_EXT_BLOCKED"
        if row.get("v167_route") == "MEMORY_RETEST":
            return "MEMORY_RETEST_BLOCKED"
    return None


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _known(rows, step, start, now, symbol, mode):
    """Filter by opening clock, then receipt, before inspecting values.

    A malformed opening clock cannot be attributed to the future and fails
    closed. Within the resource cap, valid-timestamp future/late-received rows
    cannot change a prefix. A submission exceeding MAX_ROWS returns UNKNOWN
    regardless of how many rows were available at an earlier clock.
    """
    if type(rows) not in (list, tuple) or len(rows) > MAX_ROWS:
        raise ValueError("BAR_LIMIT_OR_TYPE")
    out = {}
    for b in rows:
        if type(b) is not dict or type(b.get("t")) is not int or b["t"] <= 0:
            raise ValueError("BAR_CLOCK")
        t = b["t"] * 1000
        if t < start or t + step > now:
            continue
        receipt = b.get("received_ms")
        if receipt is None and mode == "ARCHIVE_CLOSE" and "received_ms" not in b:
            receipt = t + step
        if type(receipt) is not int or receipt < t + step:
            raise ValueError("BAR_RECEIPT")
        if receipt > now:
            continue
        if t % step or t in out or b.get("symbol", symbol) != symbol:
            raise ValueError("BAR_IDENTITY")
        try:
            o, h, l, c = (b[k] for k in "ohlc")
        except KeyError as error:
            raise ValueError("BAR_OHLC") from error
        if not (all(_positive(x) for x in (o, h, l, c)) and l <= min(o, c) <= max(o, c) <= h):
            raise ValueError("BAR_OHLC")
        out[t] = dict(t=b["t"], o=o, h=h, l=l, c=c,
                      received_ms=receipt, symbol=symbol)
    return out


def _consistent(one, aggregate, step):
    """Require complete same-timeframe sums in price, not volume."""
    for t, b in aggregate.items():
        part = [one.get(u) for u in range(t, t + step, MINUTE)]
        if any(x is None for x in part):
            return False
        if (b["o"] != part[0]["o"] or b["c"] != part[-1]["c"]
                or b["h"] != max(x["h"] for x in part)
                or b["l"] != min(x["l"] for x in part)):
            return False
    return True


def observe(position, bars1, bars5, bars15, asof_ms, *, series_symbol,
            enabled=False, source_mode="RECEIPT"):
    """Observe frozen structural hypotheses at one caller-supplied clock.

    C = native P1 INVALIDATED; D = next distinct M5 (+5 min) stays beyond;
    E = last 3 closed M5 signed closes strictly adverse; F = native volatility
    review in same invalidated episode; G = fixed 10-min grace (+2 M5) with
    no reclaim. D/E/F/G require current signed close >= 1 tick adverse.
    Exact elapsed M5 boundaries are not backdated if an observation is missed.
    H/I are UNKNOWN until separate matched OOS/alternative evidence exists.
    """
    if enabled is not True:
        return _off()
    if not _valid_mode(source_mode):
        return _unknown("SOURCE_MODE", None)
    try:
        p = position
        if type(p) is not dict:
            return _unknown("POSITION_SCOPE_SHAPE", source_mode)
        reason = _scope_reason(p)
        if reason:
            return _unknown(reason, source_mode)
        symbol = p["symbol"]
        opened = p["opened_ts"]
        if (type(asof_ms) is not int or type(opened) is not int
                or not 0 < opened <= asof_ms or p.get("phase") != "OPEN"
                or type(symbol) is not str or not symbol or type(series_symbol) is not str or series_symbol != symbol
                or type(p["side"]) is not int or p["side"] not in (-1, 1)):
            return _unknown("POSITION_OR_CLOCK", source_mode)
        if not all(_positive(p[k]) for k in ("entry", "initial_stop", "tick")):
            return _unknown("POSITION_GEOMETRY", source_mode)
        if p["side"] * (p["entry"] - p["initial_stop"]) <= 0:
            return _unknown("POSITION_GEOMETRY", source_mode)
        start1 = (opened + MINUTE - 1) // MINUTE * MINUTE
        start15 = (opened + M15 - 1) // M15 * M15
        end15 = asof_ms // M15 * M15
        if start15 >= end15:
            result = _unknown("AWAIT_FULL_POST_FILL_M15", source_mode)
            result["status"] = "WAIT"
            result["hypothetical_flags"] = {arm: False for arm in ARM_NAMES}
            return result
        one = _known(bars1, MINUTE, start1, asof_ms, symbol, source_mode)
        five = _known(bars5, M5, start15, asof_ms, symbol, source_mode)
        fifteen = _known(bars15, M15, start15, asof_ms, symbol, source_mode)
        c = clock(p, list(one.values()), asof_ms)
        s = thesis(p, list(five.values()), list(fifteen.values()), asof_ms)
        if c["status"] != "OBSERVED":
            return _unknown("CLOCK_" + c["reason"], source_mode)
        if s["state"] == "DATA_UNKNOWN":
            return _unknown("THESIS_" + s["reason"], source_mode)
        if not (_consistent(one, five, M5) and _consistent(one, fifteen, M15)):
            return _unknown("TIMEFRAME_OHLC_CONFLICT", source_mode)
        ev = s["evidence"]
        end5 = ev["m5_known_ms"]
        failed = ev["failed_reclaim_ms"]
        invalidated = s["state"] == "INVALIDATED"
        beyond = ev["close_ticks"] <= -1 + 1e-8
        armed = invalidated and beyond
        closes = [p["side"] * five[t]["c"] for t in
                  range(end5 - 3*M5, end5, M5) if t in five]
        adverse = len(closes) == 3 and closes[0] > closes[1] > closes[2]
        result = _unknown(None, source_mode)
        result.update(status="OBSERVED", asof_ms=asof_ms,
                      structural_state=s["state"], structural_reason=s["reason"],
                      structural_break_ms=ev["break_ms"], failed_reclaim_ms=failed,
                      clock_review=c["review"], mfe_r=c["mfe_r"],
                      hypothetical_flags={
                          "C": invalidated,
                          "D": armed and end5 == failed + M5,
                          "E": armed and adverse,
                          "F": armed and c["review"],
                          "G": armed and end5 == failed + 2*M5,
                      })
        return result
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
        reason = error.args[0] if isinstance(error, ValueError) and error.args else "INVALID_INPUT"
        return _unknown(reason, source_mode)


def first_observations(position, bars1, bars5, bars15, observation_times, *,
                       series_symbol, enabled=False, source_mode="RECEIPT"):
    """Report first known flags at caller-registered chronological clocks.

    Never imply a missing source interval wasn't eligible: UNKNOWN before a
    flag explicitly marks FIRST_KNOWN_AFTER_UNKNOWN. The time grid must be
    fixed independently of results. No order/price/exit execution is returned.
    """
    if enabled is not True:
        return _off()
    if not _valid_mode(source_mode):
        return _unknown("SOURCE_MODE", None)
    if (type(observation_times) not in (list, tuple)
            or not 1 <= len(observation_times) <= MAX_OBSERVATIONS
            or any(type(t) is not int or t <= 0 for t in observation_times)
            or any(a >= b for a, b in zip(observation_times, observation_times[1:]))):
        return _unknown("OBSERVATION_CLOCKS", source_mode)
    seen_unknown = False
    unknown_count = wait_count = observed_count = 0
    first = {arm: None for arm in ARM_NAMES}
    for t in observation_times:
        row = observe(position, bars1, bars5, bars15, t, series_symbol=series_symbol,
                      enabled=True, source_mode=source_mode)
        if row["status"] == "UNKNOWN":
            seen_unknown = True
            unknown_count += 1
            continue
        if row["status"] == "WAIT":
            wait_count += 1
            continue
        observed_count += 1
        for arm in ARM_NAMES:
            if first[arm] is None and row["hypothetical_flags"][arm] is True:
                first[arm] = dict(observed_at_ms=t,
                                  coverage="FIRST_KNOWN_AFTER_UNKNOWN" if seen_unknown else "FIRST_ON_SUPPLIED_GRID",
                                  structural_break_ms=row["structural_break_ms"],
                                  failed_reclaim_ms=row["failed_reclaim_ms"])
    result = _unknown(None, source_mode)
    result.pop("hypothetical_flags")
    result.update(status="OBSERVED" if observed_count else "UNKNOWN",
                  observed_count=observed_count, unknown_count=unknown_count,
                  wait_count=wait_count, first_known=first,
                  untriggered="UNKNOWN_INCOMPLETE_GRID" if seen_unknown else "NOT_OBSERVED_ON_SUPPLIED_GRID")
    return result
