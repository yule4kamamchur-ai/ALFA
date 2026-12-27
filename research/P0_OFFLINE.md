# ALFA P0 offline replay

Frozen primary baseline 4ad02599f23eb3aa4773a3f555b538e91d494042. Run from an
isolated checkout using Python 3.12. No scheduling, account writes, network
calls, active Shadow integration or automatic promotion. Keep input and stdout
private and outside Git. The CLI only reads local inputs and prints JSON.

```sh
python -B -m unittest -v research.test_p0_capital research.test_p0_passage research.test_p0_router
python -B -m research.p0_offline /private/copy/multi_scanner_state.json
python -B -m research.p0_offline /private/copy/multi_scanner_state.json --evidence /private/copy/evidence.json
```

Use the original JSON number types. A round trip through JavaScript can
invalidate the native witness digest. Freeze the snapshot revision, observation
time, evidence source, costs and cohort before reviewing outcomes.

## Capital

Use exactly one first-slot OPEN or pending native receipt with an empty book at
admission. Replay its verified quantity and costs, entry-time mark, venue tiers
and native stressed liquidation calculation for each integer leverage 1–10.
A positive cushion is measured in USDT over maintenance plus liquidation fee at
the stressed stop. This does not bound actual losses through gaps.

Without a second receipt, reserving half the funded cash is a research proxy.
With evidence.second (one independently sized scanner instrument at the same
clock and budget), minimize peak leverage, then sum, then first leverage. A
same-side second runner faces SideHeat after sizing. Record the floor conflict
without waiving it. A capacity result cannot authorize any trade. Compare funded
pairs and joint cushion on matched candidates before evaluating any PnL.

## First passage

Group BASE variants by their native event. Keep rejected rows for diagnostics,
including gross_floor_met=false. Use the historical prefix of exported M15 bars
strictly before signal time. Truncated history can differ from the full scanner.
Replicate the 240-minute ATR/ER/direction match with separate 60/720 windows.
Use history.paired for same-anchor comparisons. A missing window has no
probability estimate. Within a bar, the native historical replica takes STOP
first. Do not add overlapping variants or count historical paths as trades.

For retrospective labels call research.p0_passage.forward(record, fill_ms,
m1, asof_ms) only for externally verified fills, with frozen fill geometry,
signal_known_ts, asof_ts and available same-symbol [open_ms,O,H,L,C] rows.
Unresolved intraminute ordering, gaps and partial entry bars remain unknown.
No label enters the historical decision. Compare first-hit frequencies only on
matched, mature event groups, separately from actual lifecycle results.

## Execution evidence

Optional JSON object with keys second, quotes, samples. Quotes for already OPEN
positions are independent of samples. Each BBO has symbol, ts (source ms),
received (first local receipt ms), bid and ask. Markout is side times midpoint
change from entry in basis points. At each of 30, 60, 180 and 300 seconds use
only BBO known by that instant within 2000 ms. Missing observations stay null.

Each sample contains event, quotes, asof_ms and complete_through_ms (a verified
continuous quote coverage watermark starting at decision time). The fixture
example() in research/test_p0_router.py gives all fields and units. Use one
preselected pair per event with the same frozen stop, target, direction and
decision clock. Supply only individually reviewed native-passing alternatives
including cooldown, symbol, portfolio, liquidation, cost and structure checks.
native_pass_id is the depth variant ID of that approved arm. It joins identity,
not the full upstream proof. Never fabricate IDs or infer approval from price.
A normal scanner export alone does not contain these two reviewed alternatives.

Depth levels are [price, base units], after converting contracts by contract size.
Arm qty is also base units. Monetary amounts use USDT, rates are fractions.
Use observed venue fees, adverse funding reserve, exit_slip including spread,
extra_cost for additional stress. MARKET entry embeds depth VWAP, with no second
entry slippage charge. arrival_bps is signed cost relative to arrival mid.
Require native standard depth or a matching fresh BBO recovery receipt, capped
at 3000/3500 ms. Conservative recovery requires unchanged BBO.
LIMIT is passive at placement. Require one tick through on the executable
side before 900 s and continuous coverage with no gap over two seconds until
fill or expiry. These are modeled quote fills without exchange queue evidence.

For each route and direction, the challenger uses only earlier mature pairs.
Score = average signed 300s markout less entry fee over paired opportunities.
A covered expiry contributes zero. Exclude missing, conflicting and incomplete
pairs. Require 300 pairs and 75 fills per arm before choosing the positive
leader, otherwise report insufficient data or abstain. This is a short-horizon
execution diagnostic. It cannot estimate realized Net R or PF. Before any future
decision, reserve an untouched chronological holdout, purge overlapping label
intervals, resample by time block, and reconcile the entire native lifecycle with
fees, slippage and funding under adverse costs. No automatic policy change.
