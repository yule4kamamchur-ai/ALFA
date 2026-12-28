"""Causal, read-only context for newly nominated ALFA PAPER candidates.

No exchange requests, trading gates, portfolio state or order lifecycle. The
caller may use the PD factor only for ranking otherwise eligible candidates;
ATR percentile is only a suggestion for a detector's already-evidenced H1 ATR
buffer. It is not a gate, rank feature or license to widen geometry. If any
native geometry/economic/risk check fails, retain the untouched native plan.
"""
from dataclasses import dataclass
from math import fsum, isclose, isfinite

H1_MS = 3_600_000
PD_BARS = 24
ATR_PERIOD = 14
ATR_REFERENCE = 96
# 15 bars for current 14 true ranges + 96 prior rolling windows.
ATR_REQUIRED = ATR_PERIOD + ATR_REFERENCE + 1
PD_MAX_RANK_DELTA = .05
ATR_LOW_PERCENTILE = 20.0
ATR_HIGH_PERCENTILE = 80.0
CONTEXT_VERSION = 'CLOSED_H1_PD24_ATR14_R96_V1'


def _clock(x):
    return type(x) is int and x > 0


def _positive(x):
    try:
        return type(x) in (int, float) and isfinite(x) and x > 0
    except (ValueError, OverflowError):
        return False


def _tail(rows, count, now_ms):
    """Exact, contiguous closed H1 window ending at the current H1 boundary.

    Ignore older out-of-window and future/unfinished bars before reading OHLC.
    No positional slicing, sorting assumptions, forward fill or arrival guesses.
    Native Bar.ts is millisecond OPEN timestamp. Scanner receives existing
    closed prefix; this rechecks the cutoff and the required expected grid.
    """
    if not isinstance(rows, (list, tuple)) or not _clock(now_ms):
        return None
    end = now_ms // H1_MS * H1_MS
    start = end - count * H1_MS
    if start <= 0:
        return None
    found = {}
    try:
        for bar in rows:
            ts = bar.ts
            if not _clock(ts):
                return None
            if ts < start or ts >= end:
                continue
            if ts % H1_MS or ts in found:
                return None
            o, h, l, c = bar.open, bar.high, bar.low, bar.close
            if not all(map(_positive, (o, h, l, c))) or not l <= min(o, c) <= max(o, c) <= h:
                return None
            found[ts] = (float(o), float(h), float(l), float(c))
        if len(found) != count:
            return None
        return tuple(found[t] for t in range(start, end, H1_MS))
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _atr_percentile(rows):
    if rows is None or len(rows) != ATR_REQUIRED:
        return None
    try:
        tr = [max(b[1] - b[2], abs(b[1] - a[3]), abs(b[2] - a[3])) for a, b in zip(rows, rows[1:])]
        # Simple native ATR14, normalized by closing price (same symbol only).
        # Reference is precisely the preceding 96 rolling observations: current
        # never participates in its own reference or a future window.
        values = [fsum(tr[i-ATR_PERIOD:i]) / ATR_PERIOD / rows[i][3]
                  for i in range(ATR_PERIOD, len(rows))]
        if len(values) != ATR_REFERENCE+1 or not all(isfinite(v) and v >= 0. for v in values):
            return None
        previous, current = values[:-1], values[-1]
        less = equal = 0
        for v in previous:
            if isclose(v, current, rel_tol=1e-12, abs_tol=1e-15):
                equal += 1
            elif v < current:
                less += 1
        return 100.0 * (less + .5 * equal) / ATR_REFERENCE
    except (ArithmeticError, ValueError, TypeError):
        return None


@dataclass(frozen=True)
class _PreparedContext:
    asof_ms: int | None
    range_low: float | None = None
    range_high: float | None = None
    atr_pct: float | None = None


def prepare_context(series, now_ms):
    """Prepare once per symbol/cycle from native (M1,M5,M15,H1,H4) series.

    Callers must keep the prepared object symbol-local; no global cache. It
    remains immutable and can only be reused at the identical asof_ms.
    PD and ATR coverage are independent: a valid 24H range need not have the
    111-bar ATR history, and missing ATR will not alter the PD score.
    """
    if not _clock(now_ms) or not isinstance(series, (list, tuple)) or len(series) != 5:
        return _PreparedContext(now_ms if _clock(now_ms) else None)
    h1 = series[3]
    pd_rows = _tail(h1, PD_BARS, now_ms)
    low = high = None
    if pd_rows is not None:
        low = min(b[2] for b in pd_rows)
        high = max(b[1] for b in pd_rows)
        if not high > low:
            low = high = None
    return _PreparedContext(now_ms, low, high, _atr_percentile(_tail(h1, ATR_REQUIRED, now_ms)))


def atr_buffer_multiplier(atr_pct):
    """Registry suggestion only; caller must retain baseline on any veto.

    Low <=20, high >=80, central strictly between. Missing, boolean, NaN or
    out-of-bounds data stays neutral. No artifact modifies an active position.
    """
    try:
        if type(atr_pct) not in (int, float) or not isfinite(atr_pct) or not 0. <= atr_pct <= 100.:
            return 1.0
    except (ValueError, OverflowError):
        return 1.0
    return .8 if atr_pct <= ATR_LOW_PERCENTILE else 1.2 if atr_pct >= ATR_HIGH_PERCENTILE else 1.0


def context_features(candidate, series, now_ms):
    """Return bounded scalar telemetry; do not mutate candidate or series.

    `pd_pos`: candidate entry in the last 24 fully closed H1 high/low range
    (0=discount edge, 100=premium edge). LONG favors lower, SHORT higher;
    factor in [.95,1.05] applies only to a known in-range entry and side.
    Outside range saturates location, but rank neutral (no extrapolated edge).
    `atr_pct` independent of candidate/side; `atr_buffer_multiplier` never
    contributes to `context_score` or `pd_rank_factor`.
    """
    prepared = series if isinstance(series, _PreparedContext) and series.asof_ms == now_ms and _clock(now_ms) else prepare_context(series, now_ms)
    pos = None
    factor = 1.0
    pd_status = 'UNKNOWN'
    entry = candidate.get('entry') if isinstance(candidate, dict) else None
    side = candidate.get('side') if isinstance(candidate, dict) else None
    low, high = prepared.range_low, prepared.range_high
    if low is not None and high is not None and _positive(entry):
        # Compute endpoint/outside cases directly to avoid overflow/extrapolation.
        if entry < low:
            pos, pd_status = 0.0, 'OUTSIDE_RANGE'
        elif entry > high:
            pos, pd_status = 100.0, 'OUTSIDE_RANGE'
        else:
            pos = min(100., max(0., 100. * ((entry - low) / (high - low))))
            pd_status = 'OBSERVED'
            if type(side) is int and side in (-1, 1):
                factor = min(1.+PD_MAX_RANK_DELTA, max(1.-PD_MAX_RANK_DELTA,
                             1.+PD_MAX_RANK_DELTA*side*(1.-2.*pos/100.)))
    atr = prepared.atr_pct
    observed = pos is not None or atr is not None
    closed_at = now_ms // H1_MS * H1_MS if observed else None
    return dict(pd_pos=pos, atr_pct=atr, pd_rank_factor=factor, context_score=factor,
                atr_buffer_multiplier=atr_buffer_multiplier(atr), pd_status=pd_status,
                atr_status='OBSERVED' if atr is not None else 'UNKNOWN',
                context_source=CONTEXT_VERSION if observed else 'UNKNOWN',
                context_asof_ms=now_ms if observed else None,
                context_h1_close_ms=closed_at,
                pd_window_start_ms=closed_at-PD_BARS*H1_MS if pos is not None else None,
                atr_window_start_ms=closed_at-ATR_REQUIRED*H1_MS if atr is not None else None)
