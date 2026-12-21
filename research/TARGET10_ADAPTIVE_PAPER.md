# TARGET10 Adaptive — prospective baseline observation, not active sizing

Base: f2d11e340da73d5b50fe67e33f79f39d645130d7. Primary TARGET10 remains OFF.
Goal: compare cost-adjusted quality/size/portfolio alternatives without altering
ALFA PAPER admissions, actual orders, stop/target, protection, ledger, or slots.

## Evidence audit (21 December 2026)

Immutable public snapshot commits: 813c20031d6794b96288fa67320ddc574680f142
(18:02 Kyiv), 047980b20068fec6a8eb631c4a7290d31311803c (19:02),
a8e0e04d16328f338aad16a52527e0afb242b40b (21:31). Reconciled 371 resolved
V178 model pairs, 302 distinct signal episodes, 48 still active. Arm A:
251 expiries, 120 closed; 78 strict observed-M1 closes, 42 uncertain.
38/78 were net wins; sum -12.077R. Only 4/78 have confirmed target reaches,
74 have unknown negative reach (exit bar may not update peak). 14/78 modeled
baseline-size net at least 10 USDT; **zero confirmed funded TARGET10 labels**.
First publication cutoff split: 347 train resolved/78 strict closed; 5
validation resolved/0 closed; 13 holdout resolved/0 closed; 2/4 late labels
purged. Not a backtest or qualified validation set. No model fitted, no tuning.

## Candidate hypothesis, frozen before prospective outcomes

The experiment observes the FINAL current-policy eligible pool, after all
existing gates, without altering it. No replacement or quiet-hours bypass.

- Setup quality: existing structural ranking is a tie order, not probability.
- Conditional net expectancy: exact symbol, side, route, model schema, alpha
  profile, lifecycle, regime and similar RR (max .25R or 15% relative). Only
  baseline PAPER MARKET labels with strict M1, settled funding proxy, no
  manual or partial close; event deduplication; true availability before the
  decision. No V171 placeholder forecasts, no mixed policy/Shadow rows.
  Minimum 30 compatible labels across 7 UTC dates, trailing 21 days. Report
  descriptive mean net R and 10bps extra round-trip stress (5bps each side);
  only a positive stressed mean qualifies to propose a size. Not a confidence
  interval, not out-of-sample calibrated. TP reach bounds distinguish confirmed
  target reach from unknown runner exit-bar touch. LIMIT fill probability not
  identified; LIMIT is collected but no EV/rank proposed.
- Collateral: compare unchanged current baseline size with min contract-rounded
  quantity yielding stressed net TP >=10 (not smaller than baseline in same
  book) and max funded TARGET10 size, capped at 65 collateral inclusive of cost;
  no max dollar TP. Preserve all actual sizing, 7.5 planned loss/trade, 15 total,
  5x maximum, actual funded cash/marked cap, no relaxation of Side Heat.
- Correlation: 32 consecutive closed, fresh, aligned M15 log returns; signed
  by position directions. Missing/corrupt/flat => unknown, no second-position
  proposal with unidentified pair relationship. Positive correlation subtracts
  .25 * rho * min(stressed loss budgets) from composite score ONLY; no
  anticorrelation margin/risk credit. Protected positions remain included.
- Enumerate single and ordered two-slot reservations, min/max size, distinct
  symbols, first pick then recompute every gate and quantity for second. Limit
  12 positive-evidence candidates in existing quality order; report truncation.
  Maximize stressed conditional EV minus concentration penalty; tie lower
  collateral, then existing order. This heuristic is not a P&L forecast.
- All constants fixed research assumptions, not optimized parameters.

## Persistence, scope, and rollback

At an actually placed baseline position only, record exact geometry/contracts,
known admission time, policy/flag hash, existing portfolio risk/collateral/free
slots, contract data and model costs. Terminal records preserve that receipt,
known observation time and current policy hash; mismatch, noncomparable
geometry, unknown data or late labels are not learning evidence. Prior history
without this receipt is not treated as equivalent. **Bump COHORT_POLICY when
the actual entry/exit/cost rules change**, do not silently mix cohorts.
No new public rejected-candidate records. The public raw state/memory includes
actual baseline admission metadata and matched hypothetical sizing, not just
aggregates; unselected alternative picks are transient. The public summary
reports only aggregate planning counts and exact matched-prefix same-path
outcomes, not selection identities or independent alternative execution.
First matching admission may have different quantity; do not attribute later
matching candidates when earlier alternate reservation size/identity differed.

Current gates prevent any promotion. Do not infer a TP probability from
confirmed reach lower bound, or realize hypothetical profit; no portfolio
backtest or independent alternative position simulation here. Collect paring
candidate/decision/terminal evidence privately when available, reconcile fill
and depth, then use purged chronological train/validation/untouched holdout with
cost stress, realized and mark-to-market drawdown, exposure, uncertainty and
independent audit. No automatic promotion. Disable by setting
ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE=false in runtime profile, preserving all
current positions/history and TARGET10 V1 observer.
