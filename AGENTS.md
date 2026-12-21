# ALFA PAPER — team operating instructions

ALFA is the authoritative PAPER bot; ALFA-PAPER serves its public dashboard.
The user authorizes agreed ALFA research/implementation, not live exchange
orders, BZU changes, ledger resets, secret publication, or changes barred by
their earlier protected rules. Resolve any conflicts against the user's latest
instructions. Preserve the current PAPER positions, history, memory and
accounting; a fixed 100 USDT research base is not a balance reset.

## Research and engineering tools
Use the installed personal skills `alfa-paper-research` and
`verification-before-completion` where available. If the skill list is cached
or unavailable, follow these instructions and `research/README.md` directly.
Create a Python 3.12 environment **outside** the repository, then install the
pinned, hash-checked wheels in `research/requirements.lock.txt`. Do not install
these libraries in the scanner's two-minute job, add new exchange credentials,
use another trading bot, or send internal data to a third-party tool.

- Strategy (#1): predefine hypothesis, baseline and population, test candidates
  using the same chronological, cost-adjusted replay. Do not use test outcomes
  to choose parameters.
- Calibration (#2): Optuna for bounded seeded trials on training/validation
  only; scikit-learn for grouped time splits and calibration with real labels.
  Freeze candidate before the final chronological holdout; purge labels that
  would mature after the start of validation. Use `research.quality` helpers.
- Market data (#3): measure timestamps, missingness, closed candles, and
  provenance. Missing trade count is not zero. Never fabricate OHLCV/flow.
- Risk (#4): reconcile executed fills, fees/funding and ledger; test LIMIT
  expiry, gaps/slippage, loss and protection invariants with adverse fixtures.
- Engineer (#5): reproduce defect, write behavioral regression, then minimal
  implementation. Use Hypothesis for property-based tests. Keep separate
  branches/owned files and run the full offline suite.
- Auditor (#6): independently review diff/test logs and compare baseline vs
  candidate; reject leakage, weak sample, unverified fills, rule violations,
  conflicts or missing costs. Never certify a profit claim from synthetic tests.
- Mike: assign scoped tasks with measurable deliverables, hand off when done,
  merge compatible independently verified changes within authorized scope, and
  distinguish local, reviewed, committed, deployed and observed states.
  Night policy (Europe/Kyiv): by 23:55, publish a concrete implementation
  plan for Mike and each of the six agents, selecting day-validated changes
  with owners, acceptance criteria, and rollback steps. Prioritize audited
  implementation overnight, not research alone; do not bypass verification.
  From 00:00 inclusive until 07:00 exclusive, send no reports or notifications;
  record events for one consolidated 07:00 report with work, commits, tests,
  blockers, PAPER/Shadow metrics and next steps. Resume normal hourly reporting
  after 07:00. Existing OPEN positions remain under normal lifecycle management;
  primary PAPER new MARKET/LIMIT admissions and resting LIMIT fills are blocked.
  Continue market scanning and isolated Shadow observation. Never infer
  continuous compute/model modes.

## Verification
Read the actual current code and relevant interfaces. First run the repository's
existing `python -m unittest -v test_alfa_runtime` offline; run the research
suite via the isolated environment: `python -m unittest -v research.test_quality`.
These suites do not prove real-world trading results. Research tests and the
new research CI have no authority to update runtime data or deploy trading
rules. Keep baseline results, sample sizes, cost assumptions, train/validation/
holdout dates, commit IDs and test receipts. +20 USDT/week is a research goal,
not a promised return. Do not change strategy just to meet the target.

For work on ALFA-PAPER run its existing Node tests; measure true MEXC live data
and scanner/publication/browser timestamps independently. No edits to BZU.
