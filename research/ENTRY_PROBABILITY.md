# Entry Probability Engine (OFF research only)

This module is **not** imported by the scanner or PAPER. It makes no network,
account, order, dashboard, or persistence calls. Use only in Python 3.12 with
the existing hash-locked isolated research environment; never add these
dependencies to trading jobs. It is a model comparison toolkit, not a signal
or recommendation service. No production authorization, admission override,
or profitability claim follows from its results.

## Input contract and scope

The caller must independently verify all source receipts, candidate eligibility,
the frozen event population, and the original decision and barrier geometry.
The module validates shape, local temporal ordering, duplicate/conflicting
identity, and completion flags; a digest string or boolean is **not**
cryptographic authentication. Keep evidence files private and outside Git.

A scope is exactly `population, venue, policy_id, order_type, horizon_min`.
`NATIVE_PAPER` requires `MEXC_FUTURES` and contains only admitted actual
PAPER observations with matching frozen policy and terminal economics.
`VERIFIED_EXECUTABLE_REPLAY` contains separately reviewed hypothetical quote
execution (one tick and 900-second TTL), not real trades. Never pool native,
simulated, venues, order arms, horizons or policies. Bar-only proxy outcomes do
not belong in this engine. Original-barrier first-passage labels must not be
made from changed stops, BE, manual exits, Runner, or incomplete partial bars.
A frozen modeled terminal path needs its own independently reviewed net costs;
actual unrelated lifecycle PnL is not its counterfactual result.

The row schema is shown by the synthetic `fixture()` in
`research/test_entry_probability.py`. It requires the first-known receipt clock,
a frozen candidate ID, event ID, scope, original decision clock, reference and
64-lowercase-hex digest, externally verified eligibility, allowlisted
predecision features and a known time for each feature. Costs as **features**
are the predecision cost assumptions, whereas label net USDT is the
independently reconciled result inclusive of actual/modeled commissions,
funding, spread and slippage exactly once. A pending receipt may have label null.

A completed label supplies verified source reference and digest, exact fill
and known time, frozen TP/SL/TIMEOUT terminal and available time, maximum R
before terminal, exact all-cost net USDT and cost-availability clock.
Ambiguous paths, missing receipts, unresolved outcomes, unverified queues,
costs or execution are not assigned a label. Non-TP reaching the frozen target
is a contradiction. A canceled LIMIT is not necessarily an expiry: only
verified covered, costless expiry at or after TTL is an unfilled zero outcome.
Expiry never enters conditional terminal or MFE labels. Native MARKET fill
probability here is conditional on observed admitted executions, not venue
probability. The 120-second MARKET receipt/fill-bound, numeric envelopes
(|number| <= 1e12, normalized distances >= 1e-12, UTC year <= 9999),
and other validation limits are research evidence contracts, not trading policy.

One frozen candidate per causal event, order arm and horizon; conflicting
candidates or label receipts block complete cohort status. Duplicate identical
labels preserve earliest verified receipt. Future receipts are ignored before
reading payload; missing receipt clock fails closed. Maturity uses the worst
order-delay + horizon + 120-second observation buffer independent of outcome.
Any matured missing/contradictory label blocks fitting rather than scoring
only winners or only successfully completed receipts.

## Pre-registered experiment

Use `common_split_plan()` on an unlabeled manifest of {event_id, decision_ms}
for a matched comparison of arms/horizons; same event at inconsistent decision
clocks fails closed. Freeze and record boundaries before labels. For
single scopes default chronological 60/20/20 by unique decision-time groups.
`research.quality.reserve_holdout` groups simultaneous decisions and purges
training/validation label availability strictly before the next partition.
Worst horizon maturity participates in purge, never just first TP time.

Minimum 300 distinct events and 30 days, train >=150/75 completed fills,
validation >=40/20 fills, test >=40 events, all partitions >=5 UTC days.
Minimum category count 8 on training and 3 on validation. Holdout outcome
class counts are only inspected **after** model selection; sparse holdout
reports aggregate observed Brier/counts, no individual forecast or predicted
net sum. These are minimum engineering floors, not statistical sufficiency.

Fixed budget: empirical categorical frequencies; Jeffreys/Dirichlet 0.5
pseudo-count per class; LogisticRegression C=1/max_iter=300; fixed
HistGradientBoosting max_iter=100/max_leaf_nodes=7/learning_rate=.05/l2=1.
Seed 20261228. One-hot and scaling fitted inside training only. No Optuna,
early test inspection, holdout-selected feature changes or test re-selection.
Validation mean normalized Brier across binary FILL, conditional terminal and
conditional maximum-R bucket chooses one; prespecified empirical and Bayesian
baselines plus single winner evaluated once on holdout. Report class/n,
reliability bins, milestone Brier and 200 day-block bootstrap intervals for
OOS scores where sufficient days exist. Model numeric failures are UNKNOWN.

Terminal and reach probabilities explicitly conditional on verified fill;
unconditional terminal mass plus unfilled = 1, cumulative reach monotone.
Expected gain/loss/net and duration estimated from terminal-specific training
means weighted by probabilities, no second fee deduction. This is an
experimental point model, not an independent financial confidence interval.
No aggregate or individual probability/EV is meaningful without sufficient
matched labels and causal provenance. Even if model OOS scores improve,
production remains prohibited and a later independent evaluation is required.

## Reproduce mechanics

```sh
python -B -m unittest -v research.test_entry_probability
```

The tests are entirely synthetic, including adversarial malformed data,
clock ordering, scope/receipt conflicts, costless expiry, target/MFE
consistency, numeric overflow, grouped maturity, probability mass, cumulative
reach, OOS reliability/day blocks and holdout non-selection. Neither positive
synthetic tests nor exact CI are evidence of an actual forecast.
