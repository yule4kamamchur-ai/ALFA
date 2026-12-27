"""Read-only P1 volatility time, measured in initial stop-distance variances.

Use a complete, single-symbol M1 series as known by asof_ms. Native t is
the UTC opening second. If received_ms is absent, historical replay assumes
the completed bar was available at its close. No trade decision or mutation.
"""
from hashlib import blake2s
from struct import pack
from math import isfinite, log, sqrt

MINUTE = 60_000
# Frozen research hypothesis. No elapsed-time cutoff.
BUDGET = 1.0
STALE_BUDGET = .5
PROGRESS_STEP_R = .05
LOW_MFE_R = .5


def _positive(x):
    return type(x) in (float, int) and isfinite(x) and x > 0


WINDOW = 100  # Native display export. Store fingerprints only, never raw rows.


def _fingerprint(values):
    return blake2s(pack('!4d', *values), digest_size=8).hexdigest()


def clock(position, bars1, asof_ms):
    """Replay the complete known history without retaining any checkpoint."""
    return _clock(position, bars1, asof_ms, False, None)


def advance_clock(position, bars1, asof_ms, previous=None):
    """Advance a single caller-identified position using only closed M1 data.

    Pass the previous output unchanged. Overlaps are checked against the last
    100 fingerprints. A missing checkpoint requires full post-entry coverage.
    """
    return _clock(position, bars1, asof_ms, True, previous)


def _clock(position, bars1, asof_ms, incremental, checkpoint):
    """Return a review flag for persistent lack of progress in market time.

    Both V and gross price MFE start with the first complete post-fill bar.
    The first return starts at that bar's open, subsequent returns at the
    previous close. MFE is relative to entry and omits any partial entry wick.
    """
    out = dict(status='DATA_UNKNOWN', review=False, volatility_clock=None,
               progress_efficiency=None, mfe_r=None, stale_clock=None,
               complete_bars=None, partial_entry_excluded=None)

    def missing(reason):
        return dict(out, reason=reason)

    try:
        start, side, symbol = position['opened_ts'], position['side'], position['symbol']
        entry, stop = position['entry'], position['initial_stop']
        if (position.get('phase', 'OPEN') != 'OPEN' or type(symbol) is not str or not symbol
                or type(start) is not int or type(asof_ms) is not int or not 0 < start <= asof_ms
                or type(side) is not int or side not in (-1, 1)
                or not (_positive(entry) and _positive(stop)) or side*(entry-stop) <= 0):
            return missing('INVALID_POSITION')

        first = ((start + MINUTE-1)//MINUTE)*MINUTE
        end = (asof_ms//MINUTE)*MINUTE
        out.update(partial_entry_excluded=first != start, first_open_ms=first,
                   last_close_ms=end, expected_bars=max(0, (end-first)//MINUTE))
        cursor = first
        fingerprints = []
        v = peak = progress = progress_v = 0.
        if checkpoint is not None:
            if checkpoint.get('reason') == 'BAR_REVISION':
                return missing('BAR_REVISION')
            if checkpoint.get('last_close_ms', 0) > end:
                return missing('CLOCK_REWIND')
            if checkpoint.get('status') == 'OBSERVED':
                cursor = checkpoint['last_close_ms']
                prior = checkpoint['accumulator']
                previous = prior['last_price']
                v, peak = checkpoint['volatility_clock'], checkpoint['mfe_r']
                progress, progress_v = prior['progress'], prior['progress_v']
                fingerprints = list(prior['fingerprints'])
                if (type(cursor) is not int or cursor % MINUTE or cursor <= first
                        or checkpoint['first_open_ms'] != first
                        or checkpoint['complete_bars'] != (cursor-first)//MINUTE
                        or len(fingerprints) != min(WINDOW, checkpoint['complete_bars'])
                        or any(type(x) is not str or len(x) != 16 for x in fingerprints)
                        or not _positive(previous)
                        or not all(type(x) in (int,float) and isfinite(x) and x >= 0
                                   for x in (v, peak, progress, progress_v))
                        or progress > peak or progress_v > v):
                    return missing('INVALID_CHECKPOINT')
        if end <= first:
            return missing('NO_CLOSED_M1')
        series = {}
        for row in bars1:
            if type(row['t']) is not int:
                return missing('INVALID_BAR_TIME')
            t = row['t']*1000
            if t < first or t >= end:
                continue
            received = row.get('received_ms', t+MINUTE)
            if type(received) is not int or received < t+MINUTE:
                return missing('INVALID_RECEIPT_TIME')
            if received > asof_ms:
                continue
            if t % MINUTE or row.get('symbol', symbol) != symbol or t in series:
                return missing('BAR_IDENTITY')
            o, h, l, c = (row[k] for k in ('o', 'h', 'l', 'c'))
            if not (all(_positive(x) for x in (o, h, l, c)) and l <= min(o, c) <= max(o, c) <= h):
                return missing('INVALID_OHLC')
            series[t] = (o, h, l, c)

        if cursor > first:
            for t, row in series.items():
                if t < cursor:
                    offset = (cursor-t)//MINUTE
                    if offset <= len(fingerprints) and _fingerprint(row) != fingerprints[-offset]:
                        return missing('BAR_REVISION')
            series = {t: b for t, b in series.items() if t >= cursor}
        out['complete_bars'] = (cursor-first)//MINUTE + len(series)
        if cursor == first and first not in series:
            return missing('MISSING_START')
        if end > cursor and end-MINUTE not in series:
            return missing('STALE_END')
        if out['complete_bars'] != out['expected_bars']:
            return missing('GAP')

        width = abs(entry-stop)
        denom = log(stop/entry)**2
        if not _positive(denom):
            return missing('INVALID_RISK')
        if cursor == first:
            previous = series[first][0]
        for ts in range(cursor, end, MINUTE):
            _, high, low, close = series[ts]
            v += log(close/previous)**2 / denom
            previous = close
            peak = max(peak, side*((high if side == 1 else low)-entry)/width)
            if peak >= progress+PROGRESS_STEP_R:
                progress, progress_v = peak, v
        stale = v-progress_v
        efficiency = peak/sqrt(v) if v > 0 else None
        if not (isfinite(v) and isfinite(peak) and (efficiency is None or isfinite(efficiency))):
            return missing('NUMERIC_ERROR')
        if incremental:
            fingerprints.extend(_fingerprint(series[t])
                                for t in range(max(cursor, end-WINDOW*MINUTE), end, MINUTE))
            out['accumulator'] = dict(last_price=previous, progress=progress,
                                      progress_v=progress_v, fingerprints=fingerprints[-WINDOW:])
        review = v >= BUDGET and stale >= STALE_BUDGET and peak < LOW_MFE_R
        return dict(out, status='OBSERVED', reason='STALLED' if review else 'NO_REVIEW',
                    volatility_clock=v, stale_clock=stale, mfe_r=peak,
                    progress_efficiency=efficiency, review=review)
    except (TypeError, KeyError, ValueError, AttributeError, ArithmeticError):
        return missing('INVALID_OR_MISSING_INPUT')
