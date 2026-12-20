"""Offline, read-only ALFA research primitives; never import live scanner state."""
from __future__ import annotations
from collections.abc import Callable, Sequence
from math import isfinite
import numpy as np
from sklearn.model_selection import TimeSeriesSplit


def _timestamps(decision_ms: Sequence[int], label_available_ms: Sequence[int]):
    """Strictly ordered decision times; equal timestamp rows are one group."""
    if len(decision_ms) != len(label_available_ms) or not len(decision_ms):
        raise ValueError("non-empty aligned decisions and labels required")
    if any(type(t) is not int or t < 0 for t in (*decision_ms, *label_available_ms)):
        raise ValueError("timestamps must be nonnegative integer milliseconds")
    if any(a > b for a, b in zip(decision_ms, decision_ms[1:])):
        raise ValueError("decision timestamps must be sorted")
    if any(a > b for a, b in zip(decision_ms, label_available_ms)):
        raise ValueError("label cannot be available before decision")
    return np.asarray(decision_ms, dtype=np.int64), np.asarray(label_available_ms, dtype=np.int64)


def reserve_holdout(decision_ms: Sequence[int], label_available_ms: Sequence[int],
                    *, holdout_groups: int):
    """Reserve complete final timestamp groups; purge immature training labels."""
    d, end = _timestamps(decision_ms, label_available_ms)
    unique = np.unique(d)
    if type(holdout_groups) is not int or not 0 < holdout_groups < len(unique):
        raise ValueError("invalid number of final timestamp groups")
    start = unique[-holdout_groups]
    train = np.flatnonzero((d < start) & (end < start))
    held = np.flatnonzero(d >= start)
    if not train.size:
        raise ValueError("no mature training labels before holdout")
    return train, held


def chronological_folds(decision_ms: Sequence[int], label_available_ms: Sequence[int],
                        *, n_splits: int = 3, gap_groups: int = 0):
    """Split unique decision times and purge overlapping/unknown training labels.

    Use only the pre-holdout population for tuning. Caller must supply label
    availability, not simply the entry time, and must keep real holdout sealed.
    """
    d, end = _timestamps(decision_ms, label_available_ms)
    if type(n_splits) is not int or n_splits < 2 or type(gap_groups) is not int or gap_groups < 0:
        raise ValueError("invalid split dimensions")
    unique = np.unique(d)
    for tr, va in TimeSeriesSplit(n_splits=n_splits, gap=gap_groups).split(unique):
        start = unique[va[0]]
        train = np.flatnonzero(np.isin(d, unique[tr]) & (end < start))
        valid = np.flatnonzero(np.isin(d, unique[va]))
        if not train.size or not valid.size:
            raise ValueError("insufficient mature examples for chronological fold")
        yield train, valid


def assert_prefix_invariance(decide: Callable, rows: Sequence, cutoffs: Sequence[int]):
    """Reject changes to earlier decisions after appending future information.

    decide must return one comparable decision per input row, not outcomes.
    Use pure offline deterministic adapters; never pass a production writer.
    """
    full = list(decide(rows))
    if len(full) != len(rows):
        raise ValueError("decision length mismatch")
    for n in cutoffs:
        if type(n) is not int or not 0 < n < len(rows):
            raise ValueError("invalid prefix length")
        if list(decide(rows[:n])) != full[:n]:
            raise AssertionError(f"future-data dependency at prefix {n}")


def realized_metrics(net_pnl: Sequence[float], *, research_base: float = 100.0):
    """Metrics for explicitly supplied, chronologically ordered closed net P&Ls.

    Drawdown is realized-only, not mark-to-market. Missing data is not zero.
    The function does not assume that inputs are actual rather than simulated.
    """
    if not isfinite(research_base) or research_base <= 0:
        raise ValueError("positive finite research base required")
    values = [float(x) for x in net_pnl]
    if not all(isfinite(x) for x in values):
        raise ValueError("net P&Ls must be finite")
    gains = sum(x for x in values if x > 0)
    losses = -sum(x for x in values if x < 0)
    equity = peak = research_base
    drawdown = 0.0
    for x in values:
        equity += x
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    n = len(values)
    return dict(trades=n, net_usdt=sum(values),
                expectancy_usdt=sum(values)/n if n else None,
                win_rate=sum(x > 0 for x in values)/n if n else None,
                profit_factor=gains/losses if losses else None,
                realized_max_drawdown_usdt=drawdown)
