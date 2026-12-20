# ALFA PAPER offline research toolkit

A separately installed, free/open-source set of Python tools for the six ALFA
agents. It is not a signal engine or new trading service; none of these modules
is imported by `alfa_runtime.py`. The current trading workflow, ledger, risk
settings and dashboard are unchanged.

## Reproduce in Python 3.12, Linux x86_64

From ALFA's root in a clean research checkout:

```sh
research_env="$(mktemp -d)/venv"
python3.12 -m venv "$research_env"
"$research_env/bin/python" -m pip install --only-binary=:all: --require-hashes -r research/requirements.lock.txt
"$research_env/bin/python" -m pip check
"$research_env/bin/python" -m unittest -v research.test_quality
```

The wheel lock includes exact versions and wheel hashes for this platform.
For other platforms, resolve and review a separate hash lock in an isolated
environment; do not silently bypass hash verification. Never create a venv
inside ALFA or publish local research fixtures, private state, or secrets.

## Use
- [Optuna](https://github.com/optuna/optuna): finite, seeded offline
  optimization studies using pre-holdout data only.
- [scikit-learn](https://github.com/scikit-learn/scikit-learn): chronological
  validation and calibration; use `quality.reserve_holdout` first, then
  `quality.chronological_folds` on training-only data. Equal decision times
  remain together. Label availability time must be real or conservatively bounded.
- [Hypothesis](https://github.com/HypothesisWorks/hypothesis): property-based
  testing. Use actual ALFA offline logic adapters for subsequent test cases.
- [NumPy](https://github.com/numpy/numpy), [pandas](https://github.com/pandas-dev/pandas):
  offline local tabular and numerical processing.
- `quality.assert_prefix_invariance`: check that future observations cannot
  modify earlier decisions, inspired by the testing method described in the
  [Freqtrade documentation](https://github.com/freqtrade/freqtrade/blob/develop/docs/lookahead-analysis.md).
  Do not install or run Freqtrade as a replacement bot.
- `quality.realized_metrics`: explicit net closed-trade input, empty-sample
  values undefined; drawdown is realized-only and not the current mark-to-market
  result. Keep synthetic, shadow and observed-paper populations separate.

The suite uses entirely generated data, including an optimizer smoke test and
a 40-example reproducible property test. Do not infer performance, investment
returns or fills from these fixtures. Real ALFA strategy adapters and data
eligibility/cost models remain implementation tasks. See root AGENTS.md.
