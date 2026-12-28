# Detached H1 strategy comparison

Research only. Base `76beff7`. No workflow runs the observer against PAPER.
The CLI consumes one immutable local snapshot per invocation and returns JSON
on stdout. It neither imports the bot nor reads or writes accounts or calls a
data source. Run it as its own process, outside the scanner. Do not chain its
exit status into the PAPER job. Invalid input gives INVALID and exit code 1.
A repeated snapshot yields the same report. Key signal logs by
`(model, symbol, t, side)`. Do not append replayed histories as new trades.

## Switches

Every switch defaults to OFF. Only literal ON enables it. A single
`ALFA_SHADOW_H1=OFF` disables everything before stdin is read.

| Independent switch | Models | Holding cap |
| --- | --- | --- |
| ALFA_SHADOW_H1_FLAG_RELVOL | Flag + RelVol | 48 h |
| ALFA_SHADOW_H1_DAILY_VWAP_PULLBACK | VWAP A and B | 24 and 48 h |
| ALFA_SHADOW_H1_POSITION_EMA_BO72 | EMA50/200 + BO72 | 168 h |

Example in a separate offline research shell with private input outside Git

```sh
export ALFA_SHADOW_H1=ON ALFA_SHADOW_H1_FLAG_RELVOL=ON
export ALFA_SHADOW_H1_DAILY_VWAP_PULLBACK=ON ALFA_SHADOW_H1_POSITION_EMA_BO72=ON
python -m research.h1_replay observe < "$SNAPSHOT"
python -m research.h1_replay replay < "$SNAPSHOT" > "$REPORT"
export ALFA_SHADOW_H1=OFF
```

## Snapshot contract

- `asof` is integer UTC seconds. `bars` maps BTC_USDT and each chosen pair
  to ascending H1 bars. Use scanner `_potential_series["Min60"]` records
  with numeric `t,o,h,l,c,v` (t is open time in seconds), or cached MEXC
  columns `time,open,high,low,close,vol`. The in-memory adapter also accepts
  scanner Bar objects. No proxy for missing volume. Validate timestamps,
  OHLCV and continuity through the last closed hour. Ignore forming bars.
- Observe returns latest closed signals only. BTC and pair histories may
  differ in length. The scanner may have just 40 BTC bars. A partial UTC day
  cannot initialize VWAP. EMA50/200 remain unavailable without 50/200
  observations. Supply earlier cached bars or wait for accumulated history.
- Replay requires the same complete grid for all symbols. Optional UTC
  `start` is the first eligible **entry** hour. Earlier rows warm indicators
  only. By default split all rows. No imputation or downloading.
- `execution[symbol][str(t)]` is required for each non-BTC evaluation hour.
  Provide the exchange timestamp `known_at_ms` of a cached best `bid` and
  `ask` no more than 2000 ms old at open, `qty_step` in base units,
  `slip_rt` (round-trip slippage fraction) and `reserve` (adverse total
  funding fraction covering the selected horizons), all known at entry.
  Define these assumptions before examining results. Use consistent units.
- Each row also needs `settlement`. Use null only for an hour boundary
  verified to have no payment. Otherwise use a record such as
  `{"kind":"settled","t":1797120000,"rate":0.0001,"mark":100}`.
  These numbers illustrate the schema. A current rate, candle proxy, or
  missing field cannot stand in for settlement history. Only settlements on
  H1 boundaries are supported. The source must attest completeness.

## Frozen protocol

Use scanner-style SMA-seeded EMA and mean of 14 true ranges. Signals use
closed bars through i only. The pole spans i-12 to i-5, flag i-5 through
i-1, volume SMA includes i. Donchian excludes i. VWAP resets at midnight
UTC using HLC3 and volume. Skip hours 0–2. A takes BTC close vs its VWAP.
B additionally requires EMA20 vs EMA50. Log the two independently.

Compare each enabled model and two portfolio alternatives (Flag, VWAP A
or B, BO72) at 500 and 90 USDT. Fixed tie order follows that list, then
VWAP distance, then symbol. Two slots, one position per symbol, six hours
after exit per symbol. No reuse of a slot prior to observing its exit.
Entry at the next open, stop distance max(1.5 ATR, 0.5% of entry) or
max(3 ATR, 1.5%) for BO72. Target twice that distance. Charge 0.08% of
opening notional plus the opening relative spread (two half spreads) and
declared slippage. This is a cost model, not a historical order book fill.
Size down to a quantity step with margin plus costs, leverage at most 10,
planned loss at most 7.50 per trade and 15 total. Reject planned net TP
below 10 USDT including the funding reserve. No future rate in selection.

For carried positions settle side × base quantity × mark × signed rate
at the boundary before new entries. Intrabar exits and time stops are
recorded by the end of that bar, before the next settlement. Charge actual
settlements instead of the reserve in P&L. SL wins ambiguous bars. Model
adverse stop gaps at open and favorable target gaps at target. Record
realized risk overruns and TP shortfalls. H1 cannot determine exact
intrabar timing, liquidity, or queue priority.

Train/validation/holdout use chronological 60/20/20 by entry hour with
earlier indicator context, fresh accounts and no parameter search. Censor
unresolved positions at each end without reading later exits. Report the
continuous full period and a separate fresh start for the available part
of 12–28 December 2026 UTC. Check the returned bounds before comparing.
WR and PF use net USDT. R divides each outcome by its initial reserved risk.
MDD in R uses the realized sequence in deterministic execution order.
Mark-to-market MDD uses hourly closes in USDT. Average hold counts H1
bars including the exit bar. Empty statistics and undefined PF are null.

Run `python -m unittest -v research.test_h1_shadow` in the pinned research
environment. Generated fixtures verify mechanics only. The earlier reported
1,999 hours exceed the 1,896 hours in Oct 11 through Dec 28 inclusive.
Resolve warm-up and date bounds from the original timestamps before claiming
replication. No raw candles, private receipts or historical performance
claims are included in this draft.
