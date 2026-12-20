# BTC/alt alignment and execution study — 2026-12-20

## Scope and reproducibility
Snapshot: public ALFA runtime commit
`d0bb9aa226791dcd3ae5818674bab631f6c2ad1a`, twin-arm retained book.
Run locally against that exact authorized memory JSON, never upload it:
```sh
python -m research.relative_execution_study memory.json --split 2026-12-20T12:00:00Z
```
The study predefines three observational rules: skip ranked counter-direction,
skip adverse/deteriorating one-hour residual (existing Mike hypothesis), and
skip only ranked opposition with persistent adverse residual over 30m/1h/4h.
The rank label is separate from the original absolute classification. Residual
uses the existing lagged BTC beta producer and a completed M15 timestamp;
unknown/stale context never supplies a veto. Current trading decisions do not
consume these rules.

## Evidence on the immutable retained snapshot
- 229 independent registered episodes, 32 strict OBSERVED_M1 closed baseline
  labels; 197 baseline outcomes excluded (pending, expiry with partial-window
  evidence, or other unsupported quality). Selected-account episodes excluded.
- Closed baseline: -10.73 modeled R; rank-counter 11, -4.03 R (mean -0.367);
  rank-aligned 16, -5.69 R (mean -0.355); mixed 5, -1.01 R.
- Rank-only skip: -6.70 R retained; residual deterioration: -9.66 R;
  persistent ranked opposition: -9.17 R. Each skips opportunities rather than
  simulating replacements, so lower total loss is not evidence of a better
  strategy. All remain negative. R is risk-normalized modeled return, not USDT.
- UTC 12:00 retrospective boundary: 5 eligible development and 7 later closed
  labels; 48 episodes purged across all sources. Not an untouched future holdout.
- Strict MARKET A / reclaim LIMIT B matches: 29, B had zero observed closes;
  MARKET A / route-confirmed LIMIT C: 27, C had zero observed closes. Modeled
  expires are not actual exchange fills. No LIMIT advantage established.
- All setup-level populations are from one UTC day, max seven strict labels
  per route; no removal decision is supported. Report includes per-route
  net R, WR, PF, sequence drawdown and extra cost sensitivities.
- New early-exit hypothesis requires four fully closed post-entry M15s,
  low peak (<0.25R), fresh executable quote, processed cursor and persistent
  counter-strength; protected positions excluded. Live counter only. No
  historical checkpoint path or full early-exit costs in terminal pair labels.
- Optuna: finite four thresholds 0.5/0.75/1/1.5, seed 42, 3 purged time folds,
  minimum 60 mature training and 30 holdout filled labels, at least five UTC
  days with last two days reserved, retention at least 60% per validation fold,
  no tuning on holdout. Actual snapshot: 32 filled labels on one day; zero
  trials, blocked. Synthetic tests verify the choice cannot depend on holdout
  labels. The tool is opt-in and never changes trading parameters.

The live `relative_research` aggregate reports prepared/admitted and open
alignment plus the early-exit checkpoint count. Data available at a new scan
are not retroactively treated as entry conditions. A successful test or
presence of a candidate is not a promotion. For a prospective promotion,
collect multiple independent weeks, matched execution and costs, robustness
to spread/funding, constrained account replay and independent audit.
