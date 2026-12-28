# H1 Flag + RelVol — protected native PAPER proposal (OFF)

**Draft only. Do not merge or enable without a new explicit owner decision.**
Base: `76beff79cc40ff8781220912c7e91a1c6490c7cc` (#180).
Detector-only source: frozen PR #181 `813fe9abc6f936ab19581ebd32029ab106912f48`,
research/h1_shadow.py, FLAG branch. No VWAP or EMA/BO strategy is introduced.

## Frozen detection

Latest closed H1 bar; contiguous source; mean 14 true ranges; positive pole
from i-12 to i-5, at least 2.5 ATR; preceding five bars i-5..i-1
span at most 0.7 pole; same-direction breakout candle closes strictly beyond
flag high/low; volume >= 1.5 times inclusive SMA20; same exact closed H1
BTC close above/below its SMA-seeded EMA50. Zero denominator, missing volume,
missing BTC, wrong clock, gap and fewer than 50 real BTC hours fail closed.
Only actual loaded closed H1 bars; no reconstructed M1/15m substitutes.

The replay used a next-open entry, risk distance max(1.5 ATR, .5% entry),
2R target and a 48h cap. Native code instead uses actual current BBO,
existing <10m native signal-age gate and same-event identity, requires the
quote still beyond the flag edge, rounds entry/stop away on native tick
and sets exact 2x rounded risk, rejects out-of-spec stop width/spread,
uses existing native costs, allocation, admission and position lifecycle.
No new 48h time stop. `H1_FLAG_RELVOL_2R` is labeled as a detector-owned
2R target, not an observed opposing zone. Historical next-open simulation
P&L is **not** an executable native guarantee.

## Scope and rollback

Default `ALFA_FLAG_RELVOL_ENABLED=false` (only literal `true` can permit).
The existing protected ordinary persistent-coexistence + Two-Phase scope
must also be active; no isolated Shadow, local arbitrary run, candidate-only
or manual authority. New nominations stop immediately on OFF; previously
admitted positions retain the original native funding/stop/Profit Lock/
Runner and 24/7 authority markers even OFF. Rollback requires only the
repository variable `ALFA_FLAG_RELVOL_ENABLED=false`; absent/invalid also OFF.
No repository variable is created or changed by this draft.

Only after separate owner approval: merge the reviewed draft, set
`ALFA_FLAG_RELVOL_ENABLED=true` on the existing repository variable used by
the protected PAPER workflow. Do not dispatch any extra market cycle.
Separate actual route `H1_FLAG_RELVOL`, `v171_entry.flag_side`, and
`v178_context.flag_side` retained with LONG/SHORT; legacy lane authority
retains its existing `LEGACY_PAPER` creation/24H marker, not a fabricated
Adaptive marker. Summary `h1_flag_relvol.by_side` contains current nominations,
actual selections and retained active/closed counts; history after archival
is not represented by these retained counters. Flags do not participate in
legacy enrollment or direction-confluence evidence.

Stable priority is applied only to the final native ranked queue, after
native filter survivors; Legacy and Adaptive remain. No route is added to
DNA preferred MARKET or marked a validated challenger: the existing
nonpreferred MARKET proof gate remains binding (a cold route can be
refused even if funded). Genuine native moderate BTC/relative conditions
can pass the unmodified gate; Category A, native trend, cooldown, symbol,
risk and Phase2 authority still required. No automatic secondary target,
EXT, MEMORY_RETEST, new SL/TP/BE management or forced order.

## Market requests

OFF: identical request roster and query parameters. ON proposal: same
existing **single** BTC Min60 request, count 500 instead of 40 (+10 base
fetch padding, at most 510 rows rather than 50); no new GET. Pair H1
already uses count500. The legacy BTC view is sliced to its original
request's timestamp window; the existing boundary refresh preserves the
old successful -40 behavior, including a no-advance refresh and failure.
Native macro, BTC pressure and radar consume this legacy view, while only
the private Flag feature sees longer BTC history. The feature is removed
before public state and excluded from independent Shadow input. All
existing native Phase2 caps, one deals/depth only for eligible finalists,
remain unchanged. Actual MEXC response boundary semantics, transfer sizes
and latency impact of the enlarged request have **not** been live measured.
Before ON, verify the legacy-view equivalence on a real captured source
and the larger payload under the existing API budget. The exact owner
approval of the wider existing response is required; this is not a new
GET but is a payload/window change. A 500-bar SMA-seeded EMA is a finite
causal warm-up, not mathematically identical to every 183-day prefix.

## Verification and evidence

Run `python -m unittest -v test_atlas_flag_relvol` and normal PAPER CI.
Generated fixtures exercise both directions, missing source/no future bars,
identity and target rejection, unchanged native nonpreferred gate, full
funded native positive controls with real Phase2 code and mocked fresh
quotes/tape/depth (no exchange requests), OFF position closure, same GET
roster and legacy BTC macro parity, boundary advance/no-advance/failure.
The ordinary source checks' exact generic pre-cap seam is unchanged;
whole-host hash pins reflect this exact draft.

Historical Binance 183-day research and MEXC parity remain separate
from this Draft. No native historical MEXC execution performance is
verified by these tests; do not activate on a synthetic test result.
