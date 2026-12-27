# ALFA Atlas: alternate-target retrospective (research only)

**No production activation. ALTERNATIVE_EXT and MEMORY_RETEST stay blocked.**
The implementation adds a standalone offline script and tests only, no native scanner
caller, workflow, secret, state, or policy changes. Code base:
`c6bc47e33f8a76bc7e83ee96883a50154b00570a`.

## Reproducible sample and limitations

- The fixed input manifest `atlas_alt_ext_20261227_manifest.json` was selected
  from immutable public `alfa-runtime` commit metadata before inspecting outcomes:
  first commit at/after each 20-minute UTC grid beginning December 24, 2026
  00:00 UTC through frozen anchor `46ec973a835afb31201fda628d9f380eef5b5e48`;
  the final anchor is outcome-only.
- Retrieve `state/multi_scanner_state.json` at each manifest row's exact
  commit SHA from the public ALFA repository into a local directory as
  `<sha>.json`. The script checks the expected Git blob SHA-1 for every input,
  refuses a mismatched blob, and explicitly records missing snapshots.
- The dashboard exposes only the selected `v168_best_potential` for an asset,
  not every variant. Selection is nonrandom (native ranking/money/eligibility
  favors certain display options). The analysis is **not a paired full-population
  BASE versus EXT A/B**, and a count of repeated candidates is not a count of
  independent signals. Only `primary_target_origin` labels exactly equal to
  ALTERNATIVE_BASE/ALTERNATIVE_EXT are used; never infer target origin from
  `v168_tp_band`. Exclude MEMORY_RETEST. The public option has no exact
  event ID: conservatively collapse identical symbol/origin/order/side/route/
  entry/SL/TP to its earliest archived observation, without using a separate
  instrument active-position signal identifier.
- Geometry screen is gross RR >=2, no SL/TP stretching. The separate
  `risk_cap_upper_bound` cohort screens ideal fractional sizing by
  7.50 USDT times the modeled net-TP / stressed stop-loss ratio <=5,
  using t0 costs and adverse funding reserve. This is an optimistic upper
  bound ignoring contract, leverage, margin, portfolio and other admission
  restrictions: passing it is not proof of feasibility or clean funded TP.
  The displayed
  preliminary TP cohort uses the archived `net_tp_usd` and `planned_loss_usd`
  with TP>=10 or >=20, risk<=7.50, estimated ratio<=5. The native scanner may
  display reference economics for an option blocked from actual sizing. Thus
  this is not proof of clean final admissibility. A separate
  `entry_source_liquidation_preview` cohort additionally requires a recorded
  entry anchor known by t0, exact liquidation preview geometry/quantity/clock,
  and reconciliation of native stress-model TP/planned risk within one cent.
  Even this does not establish target source causality, complete native
  leverage witness, portfolio slot/margin admission, or actual execution.
- Use decision-time executable side quote (native rounded ask/bid), exact
  tick geometry, strictly passive LIMIT placement, complete nonconflicting M1
  after the decision and 900-second TTL with one-tick penetration. Missing
  or ambiguous partial-bar facts censor; same-bar fill/target without
  stop is unknown, stop precedes target conservatively, gap stops can use a
  worse opening price. Horizon 4/6/8/12 hours measured from market decision or
  conservative confirmed LIMIT fill-bar close. Timeout mark uses the last
  fully observed close at/before the horizon, not an asserted real execution.
- Cost estimate uses configured native rates (entry maker/taker 0.02%, exit
  taker 0.02%, entry MARKET and exit slippage 0.01%, 0.04% extra spread plus half
  recorded quote spread scaled by entry). Separately subtract native adverse
  planning extra slippage reserve (0.04%) and funding reserve
  (max(0.06%, 18*adverse known decision funding rate)); no actual funding
  settlement or executable order-book fill history is inferred. All monetary
  outcomes are retrospective static-bracket models; actual PAPER WR/PF/P&L/MDD
  are UNKNOWN. WR/PF/Net R/MDD are only known completed model outcomes, with
  model drawdown calculated from cumulative realized R with simultaneous closes
  grouped. No independent-capital portfolio return is claimed.
- Twelve-symbol test matrix is not evidence of twelve-symbol empirical
  ALT signal coverage. New symbols, missing chart coverage and right-censoring
  remain explicit. No historical or prospective findings authorize EXT
  activation without separate research, native full-gate evidence and owner approval.

## Run offline

```sh
python -m unittest -v test_alfa_alternative_ext_retro_audit
python alfa_alternative_ext_retro_audit.py \
  --manifest research/atlas_alt_ext_20261227_manifest.json \
  --snapshots /path/to/verified/public/state/snapshots > alt_ext_report.json
```

No dependencies, exchange requests or data writes are performed by the audit
module; reads only local snapshots and prints JSON. Keep raw historical states
outside source control. All outcome data are used only as labels after each
frozen observation; the module does not re-fit signal rules to results.
