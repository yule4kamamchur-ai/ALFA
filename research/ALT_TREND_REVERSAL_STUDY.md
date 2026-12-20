# Own-alt trend / BTC-residual / reversal research — 2026-12-20

> Historical research report. The owner subsequently authorized the isolated
> PAPER pilot described in [ALT_TREND_PAPER_PILOT.md](ALT_TREND_PAPER_PILOT.md).
> The original evidence and thresholds are preserved below.

## Frozen V1 hypothesis and implementation

The existing admission remains the baseline. V1 is an observation-only
challenger (no automatic adoption). Use only 15-minute candle starts with
completed intervals, exact contiguous coverage and valid OHLC. Duplicate
conflicts, missing/stale inputs and absent residuals are unknown, not zero.

Measure own trend independently from BTC: before the three confirmation bars,
compare the highs, lows and closes of two preceding two-hour aggregates
(hour-aligned), and two preceding four-M15 aggregates. Own conflict if either
structure opposes the signal. Three alternative masks:
1. **own_bos** — in own conflict, require a closed break of the prior eight-M15
   extreme by 0.10 prior average true range (ATR), body >= 0.25 ATR.
2. **own_retest** — also require the following candle to retest within 0.25 ATR,
   and a distinct final completed confirmation close beyond the retest extreme.
3. **joint_retest** — require that full pattern if either own structure or
   relative strength opposes the signal. Relative opposition means directional
   beta-adjusted z60 and z240 <= -0.75; repair means directional z30 >= 0
   and directional residual turn > 0. No rank-only veto; mirror LONG/SHORT.

These constants and masks were defined before viewing the replay outcomes.
No Optuna trials or post-result parameter search. Compare identical quality
closed A labels, not replacements, market fills, or portfolio simulations.
Log frozen placement verdict under existing v178_context.alt_trend_v1 on
prospective candidates and the retained independent paired sample, aggregate
prepared/admitted/symbol observations and strict prospective outcome metrics.
Old records are not edited or retro-labelled. The new keys do not feed
admission, existing optimizer context keys, or lifecycle decisions.

## Immutable inputs and reproduction

- Paired memory retained subset from runtime commit
  d0bb9aa226791dcd3ae5818674bab631f6c2ad1a (19:36 Kyiv).
  Local SHA256 db5e0680ac68b48e6b1ecd4c2f06aefe3bed53c811ede5b7e52b04f3526bcf1d.
- Public ALFA M15 candles from runtime commits
  aa708ba3bd7787c5352877beaedc31a8742349b0 (12:58 Kyiv) and
  cb061a09bda6cd7e6e551013b2aaedfa926e6c78 (19:58 Kyiv).
  Latest source also provides 5 separately reported actual PAPER closures.
  The derived local archive SHA256 is
  17384227c6f4ce190b08d2f1da21a4ba6e52bb202096937f4a266a721aaf3e28.
- Historic OHLC is truncated at each actual placement timestamp. Zero
  conflicting overlapping OHLC bars across these two archives. Retrospective
  bar availability is not proof of exact receipt time at decision. The stored
  residual is checked against the exact last completed M15 timestamp.
- Local command (inputs remain outside tracked repo):
  python -m research.alt_trend_study MEMORY_JSON ARCHIVE_JSON --split 2026-12-20T12:00:00Z
  Output SHA256 cd0a29cb15a64dd08d5196ecb44bc9faa820910d36041d32f7611b796906dddc.

## Retrospective results, not a future holdout

229 independent registered episodes; 32 strict closed A labels, 197 excluded.
All 32 have matching complete reconstructed trend and frozen residual context.
Only one UTC day. R is initial-risk-normalized modeled net P&L.

| Policy | Kept | WR kept | PF kept | Net R | Outcome sequence DD R |
|---|---:|---:|---:|---:|---:|
| Baseline | 32 | 46.88% | 0.409 | -10.7300 | 16.0745 |
| Own BOS | 17 | 64.71% | 0.864 | -0.8656 | 5.3356 |
| Own retest | 17 | 64.71% | 0.864 | -0.8656 | 5.3356 |
| Joint retest | 16 | 68.75% | 1.038 | +0.2032 | 4.2668 |

Own-counter: 15 labels, -9.8644 R, WR 26.67%; own-not-counter: 17,
-0.8656 R, WR 64.71%. Relative-counter: 4, -2.6308 R; rest: 28, -8.0992 R.
No completed break-retest-confirmation in this 32-label sample;
BOS and retest masks happen to be identical. Thus the reversal confirmation
itself is not empirically validated. Extra 0.05R per retained closed trade
turns joint outcome to -0.5968R; extra 0.10R gives -1.3968R. All retained
numbers exclude skipped trades, while opportunity expectancy includes zero
for skips. DD here is sequence-of-realized-model-outcomes only (maturity order),
not equity drawdown. One day and overlapping episodes rule out reliable day-block
uncertainty estimation. No evidence of a sustainable edge.

At 12:00 UTC boundary, 5 mature labels in development, 7 later; 48 episodes
purged across sources. Joint net R -1.0869 and -1.0506 respectively; both
negative. This is a retrospective split, not a final independent holdout.

Actual PAPER closures (only a post-hoc mask check, not revised account P&L):
LTC SHORT, APT LONG, LINK SHORT flagged skip under joint rule; APT SHORT
and LTC LONG retained. The three skipped losses total -11.75 USDT; the
retained two sum to -1.87 USDT; no replacement entries, timing or costs
replayed. No conclusion that the bot would actually have saved this amount.

## Next evidence gate

Use independently collected new paired outcomes and cost stress. Require at
least 60 mature training and 30 independently held-out strict filled labels,
at least five UTC days, purged chronological splits and >=60% retained
opportunities in validation (unless a separately pre-registered scoped
experiment says otherwise); final no-tuning holdout. Current joint retention
50%, current data insufficient, no independent holdout, no promotion.
A valid prospective study must document confirmed reversal examples,
repeated days, risk/slot-constrained replay and independently reviewed costs.
No rule change, no risk change, no live trade. Protect existing positions.

Rollback code only: revert this update (no ledger/memory rollback); frozen
research context keys can remain historical evidence.
