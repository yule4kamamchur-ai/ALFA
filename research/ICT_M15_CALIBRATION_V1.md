# Frozen M15 ICT hypothesis comparison (research only)

This is an offline research fixture. It is not imported by the scanner, does
not create native admissions, is not an activation proposal, and has no
production ENV flag. It uses a locally provided, owner-authorized archive;
do not commit its contents, emitted candidate rows, or report outputs.

## Fixed protocol

- Native baseline source: `b21469280e87d771608753b3581450ed3e55ee00`.
  Pinned blob hashes prevent accidental use of changed native policy. Two
  frozen arms (baseline vs one explicit variant for each of the four routes).
- 12 existing crypto pairs, BTC excluded as a traded instrument. November
  16–December 1, 2026 UTC. Archive data are Binance chart proxies, not a
  reconstructed MEXC feed or native fills.
- Causal 5-minute cuts using strictly closed M1/M5/M15/H1/H4 data. Warmup
  preceding the scored interval. Train 16–25 Nov; validation 25–28 Nov; final
  chronological audit 28 Nov–1 Dec. Last 19 hours of each split are purged
  (maximum 60m order TTL plus 18h outcome horizon). No retuning on holdout,
  which is frozen for this run, not globally unobserved across other studies.
- Breaker: first close break after third pivot center may be recognized only
  when that 2+2 pivot is actually known; no timestamp backdating. Mitigation:
  same recognition plus double-pivot tolerance .40 ATR (baseline .25 ATR).
  First retest must still be untouched since the actual close break. No
  alteration of native pre-pattern range witness.
- Rejection: .50 minimum wick share and 1.5 wick/body ratio (baseline
  .60 and 2.0). False Flag: 1.25 median-range impulse and .85 maximum
  consolidation/impulse ratio (baseline 1.5 and .70). Sweep, reclaim, first
  closed break, original invalidation and first retest rules remain.
- Same native isolated geometry builder for both arms, including original
  M15 anchor, .6–3.0% stop, first natural target, unchanged target source
  proof, Premium/Discount, 0.4% micro-target limit, 1.0% resting-distance
  limit, and nearer native barrier. Bid/ask are explicit closed-M1 price
  proxies on the historical reference tick grid, not historical BBO.
- Same stressed cost preview (maker/taker .02%, slippage .01%, native spread
  reserve, extra .04%, adverse funding reserve), risk 4.50–7.50 USDT,
  Net TP≥10 USDT, Gross RR≥1.70 with cost≤.12R below 2, Net RR≤5, leverage
  ≤10, two risk slots, 500 USDT model capital. No rounding exception in this
  conservative proxy. Real funding settlement rates are charged on a prior
  M1 mark-price proxy, without adding the hypothetical entry reserve again
  to realized model results.
- Strict chart LIMIT one-tick-through fill within 60 minutes. Never give
  credit to a TP in the unknown intraminute order of the fill candle.
  SL-first when both touched; 18h timeout closing quote proxy. A fill candle
  opening beyond invalidation is UNKNOWN; uncertain modeled order never releases
  capacity as zero P&L. Portfolio
  model applies same-symbol occupancy, 2 slots, 15 USDT risk cap and 1h
  cooldown after filled-trade terminal. No MEXC BBO, depth, JIT, native
  funding mark, liquidation receipt or proof of real execution.
- Count proposal events separately from geometry, economic feasibility,
  chart fills, outcomes, and per-route portfolio model. Deduplicate events
  before economic placement. No cross-route live admission claim.
- Any production recommendation would require minimum 30 training, 15
  validation and 15 final-test modeled fills, positive expectancy and PF>1.3
  validation and final test, independent audit and owner approval.
  Undefined WR/PF/EV/MDD must remain null on zero fills.

## Reproduce

From this exact draft branch using isolated research environment with PyArrow:

```sh
python research/ict_m15_frozen_calibration.py --market-archive /path/owner-market.zip --funding-archive /path/owner-funding.zip
python -m unittest -v research.test_p1_ict_frozen_calibration
```

The CLI verifies the two known input archive digests before opening them,
records explicit diagnostics and performs frozen prefix-invariance checks.
This is not a directive to turn on any production model. Do not publish the
private emitted result rows.
