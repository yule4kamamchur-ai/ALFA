# Passive native fill clock witness (ALFA_ENTRY_CLOCK_V1)

Owner-approved diagnostic only. This PR does not change the PR214/218 decision
path, UNKNOWN behavior, macro/relative/SMT math, TTL (120 s scan / 60 s BTC
ticker), order sizing, fill, stop, target, position, balance or ledger rules.
It is OFF by default; the repository variable
`ALFA_ENTRY_CLOCK_TELEMETRY_ENABLED=true` enables it only in the existing
primary observation path. PR214's entry-context observer must also be ON.
Set the new variable to `false` (or unset it) to stop recording; existing
receipts are retained. No activation or historical backfill is part of this
Draft.

## Clock contract (all timestamps Unix milliseconds)

* `source_ts`: exact validated exchange BTC ticker timestamp, or the actual
  matching closed M15 bar boundary for a slow observation.
* `received_ts`: local wall clock after the existing decoded response returned.
  For candle series, max over the exact selected objects (all required members
  for rank). It is NOT the source's publication time or first network byte.
  Derived, missing, stale-boundary or unwitnessed objects stay UNKNOWN.
* Rank's receive clock is **M15 input received time only**, not a certificate
  that the cross-sectional result was already computed. The native membership
  (including quote/data freshness) is observed at `computed_ts`, when the
  existing rank computation completes. Membership records all available
  12 pair labels/ranks and completeness explicitly.
* `computed_ts`: local clock after the actual native macro, cross-sectional
  rank or existing entry-context SMT computation. The collector never
  recomputes them with later data.
* `fill_ts`: authoritative native opened_ts, not an exchange live order.
  `fill_observed_ts` comes only from a native LIMIT evaluation witness, not
  an inferred MARKET receipt. `receipt_recorded_ts` is the observation write.
* `expected_m15_close_ts` is the nominal boundary; `m15_close_ts` is its
  actually observed matching input boundary or null.
* For a bar-modeled LIMIT fill, the causal comparison uses the bar-open bound
  (fill bar close minus 60 s); for exact quote or MARKET, the ledger event
  time. Unknown event clock yields unknown comparison. Future observations
  are retained as explicitly post-event diagnostics, not attributed to entry.
  `source_age_ms`, `same_m15_as_cutoff`, and `clock_relation` are
  **descriptive**. They do not change the existing TTL or admissibility.

The previous and current observations are recorded separately; pending cache
is one exact immutable order-identity-bound observation; it is excluded from
publication. Fill receipt is immutable and copied to the actual close record
even for a same-bar stop. No extra exchange GET, background job, secrets,
freshness relaxation or external data. Capture is ephemeral and bounded
(20,000 selected bar objects; 8 KiB max per persisted receipt; typical two
observations approx. 4–5 KiB), no raw payloads or candle series persisted.
Malformed/future/incomplete data do not become causal evidence. On observer
failure the trading cycle and old PR214/218 results remain unchanged.

## Checkpoints

On DOGE 02.01.2027, previous snapshot at 11:51:45.206 Kyiv; quote-model fill
11:53:46.254; current scan context 11:53:47.796. Previous snapshot exceeded
120 s, current was after fill. This feature logs the exact source, receipt
and computation clocks separately in future fills; it does not rewrite that
trade. Compare several distinct real LIMIT and MARKET fills only after
separately approved passive activation and live verification.
