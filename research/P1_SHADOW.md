# P1 PAPER advisory and offline position replay

The guarded two-phase PAPER cycle attaches p1_advisory after native decisions
and ledger validation. Only the read-only dashboard uses it. No order, alert
delivery, account change, extra market request or auto exit. A rollback removes
the _display_p1 call. The client rejects absent, stale and mismatched records.

A closed M15 breach by a tick plus a later failed M5 retest means a recommended
exit. Hold that assessment until a closed M5 reclaims the original level.
Weakness and volatility stalls can only prompt attention. Check the most recent
two M15 periods, subsequent M5, corresponding closed M1 and any interval since
the preceding checkpoint. A gap or conflict suppresses the assessment.
For an existing position beyond the 100-minute display history, show structure
alone with a missing clock label. Never backfill or estimate a partial clock.
Public checkpoints use only fields derived from the existing public snapshot.
Keep original trade identity, break times and rolling volatility statistics
across cycles. No offline shortlist, outcome or order book goes to the UI.

## Offline commands

Baseline: ALFA 4ad02599f23eb3aa4773a3f555b538e91d494042. Independent of P0.
Run in a separate checkout using Python 3.12. No additional packages required.
The command reads copies and prints private JSON. It cannot publish, schedule,
place orders, release collateral, or write back. Do not commit inputs or output.

```sh
python -B -m unittest discover -v -s research -p 'test_p1*.py'
python -B -m research.p1_shadow /private/snapshots.json
python -B -m research.p1_shadow /private/snapshots.json --evidence /private/outcomes.json
```

## Replaying snapshots

Supply a multi_scanner_state object or a chronological JSON list of them. Use
original updated_ts (ms), instruments, optionally revision. Retain entry fields,
sizing, chart_candles_1m, candles_5m and candles_15m. Native candle t is an open
time in seconds. Optional received_ms records availability. Use only closed
candles in the observed prefix. Overlapping identical M1 bars are counted once.
Missing/conflicting history cannot be filled with later estimates. Decisions
are made only at supplied observation times, never at interpolated timestamps.
Use all cycles for a full study. Sparse archives can miss intermediate states.
Each position is keyed by symbol, signal_id and actual opened_ts. First seen
entry evidence must be frozen at inception. Changed anchors disable evaluation.

- Thesis uses the distal zone edge, reclaimed level, explicit origin, or known
  H1 anchor as applicable. During offline replay inspect all complete post-entry M15
  bars and subsequent M5 bars. A close one tick through on M15 is a warning.
  A later failed retest on M5 can confirm a break. A recovery clears the break.
  Missing data or no reliable entry anchor yields DATA_UNKNOWN.
- Volatility time V accumulates squared M1 log returns divided by squared
  initial log stop distance. Omit the partial entry minute. Monitor gross price
  MFE and MFE/sqrt(V), undefined at zero V. Initial research values: V >= 1,
  V since the last 0.05R progress >= 0.5 and peak < 0.5R. These are uncalibrated.
- Preregister the first structural invalidation or first stalled observation
  with a weakening or at-risk thesis per trade. A stall alone does not qualify.
  The original path continues for observation even after the first review.
  Preserve baseline TP, SL, BE, lock, runner and Adaptive's existing deadline.
  No P1 time exit. Keep Legacy and Adaptive cohorts separate in evaluation.

## Exit regret and replacement attribution

Optional evidence is a JSON list, one record per reviewed episode. The fixture
case() in test_p1_opportunity.py documents amounts and fields. For the CLI add
symbol and signal_id of the original trade to each evidence record, along with
opened_ts, decision_ms, early, baseline and optional candidate and replacement.
A later snapshot supplies the observation cutoff for settled labels. Outcomes
are joined after decisions. All timestamps use milliseconds and cash uses USDT.

Use only audited native Shadow records under the same market feed, latencies
and frozen rules. An export alone lacks execution and alternative admission
proof. Flags for native review, earliest executable VWAP, complete funding,
expiry and depth are upstream attestations. These checks do not recreate the
order book or independently authenticate the ledger. Do not infer a fill from
a candle or fabricate replacement evidence. Respect all structural, SideHeat,
cooldown, slot, liquidation, depth, spread and financial rules in both paths.

A holds to the original automated close. B closes the full quantity at the first
verified executable Shadow quote within two seconds after the review. Earlier
hard exits take priority. Both use actual executable VWAP including slippage,
entry and exit fees and signed funding debit. Net difference B minus A divided
by original reserved risk gives exit advantage. Its positive part measures
savings relative to holding. Its negative magnitude measures foregone profit.

For capacity attribution choose at decision time the highest native ranked
alternative blocked solely by slot or margin. No hindsight selection. Recheck
it after B closes, strictly before A closes. Require native sizing fields and
full fill confirmation. A failed recheck or verified 15-minute expiry contributes
zero replacement PnL. An expired order still occupies margin. Missing or pending
outcomes never score zero. No candidate yields EXIT_ONLY if both exits settle.

The comparison isolates one potential substitution per position. Other inventory
is held fixed. After each arm settles, keep its cash idle through the common end.
Compare complete PnL and reserved margin-hours, including replacement wait time.
The original interval starts at fill. Any original pre-fill waiting is common
and excluded. Deduplicate and conservatively drop overlapping capital episodes.
This is single-substitution attribution, not a multi-trade portfolio forecast.
No automatic promotion. Pre-register chronological cohorts, reserve untouched
later data, purge outcomes not known by each split, stress costs, and resample
by time blocks. Report coverage, foregone gains, avoided losses and changes in
net USDT and margin efficiency. An isolated trajectory cannot establish alpha.


## Audited shortlist

For ranked attribution supply evidence.shortlist as in test_p1_attribution.py.
The upstream reviewer attests completeness and native ranking at decision time.
Only candidates blocked solely by margin or slot and eligible after release
can be selected. Recheck identity, timing, funding and all native limits.
Separate summary.exit_only from summary.ranked_switch. A legacy candidate
without the complete decision shortlist never contributes to ranked totals.
These outcomes are retrospective and cannot cause an exit.
