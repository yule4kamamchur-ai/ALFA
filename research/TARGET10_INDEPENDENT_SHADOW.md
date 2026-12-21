# TARGET10 independent private pilot (local-only)
 
Hypothesis: funded sizing with a minimum **net target potential** of 10 USDT
may improve realized net performance versus the existing model. Larger size
also increases losses; no expected-return or win-rate claim is made.
 
Each A/B/C account starts once from 100 USDT, two unprotected risk slots,
no positions and no imported realized history. They receive the same scanner
market/input snapshot but independently generate and consume signals, apply
existing gates and maintain positions, pending LIMITs, closures, funded
collateral, costs and risk. The primary stays unchanged. A uses the existing
sizing, B uses the experimental TARGET10 sizing (65 USDT maximum funded
allocation, 7.5 trade and 15 portfolio risk caps unchanged), C initially
executes baseline sizing while assessing TARGET10 shapes and possible
two-slot reservations on its own account. C does not wait for 30 closures to
collect data. Its descriptive positive-cohort proposals use only prior A
Shadow receipts (never primary or B); 30 compatible MARKET closes across
7 days remain the descriptive evidence minimum. LIMIT fill calibration and
out-of-sample probability calibration are absent. Adaptive actual execution
in C is intentionally disabled until an independently validated release.
 
Both QUALITY and funding/fee/slippage policies reuse current scanner rules.
The 10 USDT threshold is a modeled net TP potential, not a minimum realized
P&L or a maximum upside. SL, TP/runner, BE, existing Side Heat, night policy
and no-partial policy stay intact. The actual A/B portfolio trajectories can
diverge (including later eligible candidates/history); this is a policy
comparison, not a pure same-path size-only experiment. The full candle stream,
depth and true executable size are not retained in this prototype and no
exchange execution is claimed. Private traces retain candidate identities,
route and gate decisions, costs, quote and market coverage; missing is not zero.
 
## Trusted local runner only
 
Do not run this against a public GitHub Actions job. It explicitly rejects
GitHub Actions and a directory inside Git or the public primary state. A
persistent host which already owns the primary state and runs the scanner is
required; **do not launch a second independent primary writer**. Provision
an existing absolute directory owned by that local user, mode 0700, outside
both repository and state. Initialize once (never reset existing files):
 
    python alfa_runtime.py --state-dir /existing/.alfa-state --shadow-dir /private/alfa-shadow --init-shadow
 
Use the same existing primary runner, adding:
 
    python alfa_runtime.py --state-dir /existing/.alfa-state --shadow-dir /private/alfa-shadow
 
A lock is acquired and private checkpoint validated before primary scan.
A single primary commit precedes private evaluation; all three private books
and candidate receipts are committed atomically under owner-only permissions.
A post-primary private failure returns a distinct status without repeating
primary. Monitor that status and timestamp gaps; never treat gaps as executions
or missed opportunities with zero return. Private compressed candidate traces
are stored in target10-shadow.json and never written to public state or logs.
Raw candle replay and executable depth require a separate authorized source.
Checkpoint is bounded at 128 MiB and fails closed when full; long-term archival,
backup, verified recovery and exact missed-cycle reconciliation are required
before a 24/7 rollout. Disable by omitting --shadow-dir; do not delete ledger.
 
## Acceptance and promotion
 
Offline fixtures must establish independent books, quantities/attribution,
transaction rollback, no accidental bootstrap, two cycles and public isolation.
Real private receipt and readback 3/3 must follow on the intended host. Report
net, expectancy, WR, PF, drawdown, exposure, uncertainty, funding coverage,
fill rate and rejected candidates by each account. Freeze hypotheses, do
chronological purged calibration and an untouched holdout with realistic cost
stress and an independent audit. No automatic primary promotion or C sizing
activation. No real market or 24/7 proof exists from these offline tests.
