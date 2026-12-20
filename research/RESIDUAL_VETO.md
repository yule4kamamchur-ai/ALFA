# ALFA shadow research: adverse-and-deteriorating residual

This fixed, offline admission challenger examines only the existing ALFA paired
research book. It has no scanner hooks, no order functions, no network and no
writes. At the original placement, simulated skip iff both side*z60 <= -0.75
and side*turn <= 0. Both values come from the last fully closed M15 residual
context: the ALFA producer estimates BTC beta using returns from before its
evaluation window. A missing, stale, invalid, or future observation retains
baseline A. No lookahead through signal or outcome timestamps, optimization,
size, exit, or leverage changes.

From the ALFA repository root:

    python3 -m unittest -v research.test_residual_veto
    python3 research/residual_veto.py --split 2026-12-20T06:30:00Z memory.json

The input is the ALFA runtime branch's state/multi_scanner_memory.json, or the
same file from an authorized ALFA snapshot. A reproducible example from an ALFA
checkout containing fetched runtime history, without writing a snapshot:

    git show 3e00a4d60c8c04b4ed1816b93b70e507cec8b6a3:state/multi_scanner_memory.json | python3 research/residual_veto.py --split 2026-12-20T06:30:00Z -

Freeze the split and rule before comparing outcomes. A placement at the split
belongs to holdout. Pre-split episodes not resolved strictly before the split
are purged, not scored as development. Read the limited window and registration
counter; for longer tests use a complete immutable identity-deduplicated
history, not repeated snapshots summed together. Independent observations are
not main account trades and are tabulated separately. Pending/incomplete
observations contribute neither zero nor loss. A confirmed unfilled baseline
LIMIT expiry is zero return per opportunity; price paths are not invented.

Closed labels are only v178 baseline A with OBSERVED_M1 and non-null finite
net R. These are the producer's research labels after modeled fees, slippage,
spread, and historical settled funding (minute-close mark proxy), not broker
receipts. The summary row does not prove partial-fill/partial-exit accounting.
Reconcile future filled rows against the primary paper ledger before drawing
portfolio conclusions. Censoring, right-truncation, overlapping reservations,
replacement candidates after vetoes and account compounding are not simulated.
A future promotion decision requires an independent forward window, enough
resolved fills across distinct weeks and regimes, inclusion of loss-making
skips and cost stress, then full protected portfolio replay. An unfilled or
zero-difference sample is not evidence of profitability.
