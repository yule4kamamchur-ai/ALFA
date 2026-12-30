# HF MARKET/LIMIT + NEXT_STRUCTURAL_RR audit (research only)

Frozen ALFA main `b21469280e87d771608753b3581450ed3e55ee00`; public immutable state window 29 Dec 08:43 → 30 Dec 09:13 Kyiv, 733/733 commits read, final publication `86b5bc7486fec24c897dd4d3ee392f7c330e419b`. All actual trades here are PAPER simulator ledger records, not exchange executions. No trading logic, flags, assets, runtime, risk, SL/TP/BE/Profit Lock, TTL, state or history changed.

## Actual cohort (first post-PR207 HF placements through cutoff)

| Native group | Placed | Executed | Closed | Net USDT | WR | PF | EV USDT | realized MDD USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| MARKET | 3 | 3 | 2 | +10.96 | 100% | UNKNOWN (no loss) | +5.48 | 0 |
| LIMIT | 6 | 4 | 3 | -1.16 | 33.3% | 0.904 | -0.387 | 7.16 |
| Total | 9 | 7 | 5 | +9.80 | 60% | 1.813 | +1.96 | 7.16 |

Two opened positions are censored, not closed results. Two LIMITs unfilled: one exact `LIMIT_PRICE_MOVED_AWAY`, one disappearing after placement with native terminal status UNKNOWN. Thus verified expiry count 0 but actual expiry rate in [0,1/6]; do not count the unknown as an expiry. Separate draft PR212 corrects passive retained-HF terminal telemetry (no native expiry change), cannot backfill unknown terminal history.

All four actual LIMIT fills have exact native PLACED→FILL evidence with a side-specific one-tick-through quote (one) or pre-completed M1 bar (three). This is a simulator witness, not real exchange liquidity proof. Median LIMIT placement→fill 448.191s vs MARKET 0; signal_known_ts→fill 503.623s vs 227.166s. Signal-known timestamp is not necessarily the moment a human recognizes a setup. Admission quote distance median 0.494% vs MARKET 0%; recognition-time quote not independently available. All rates are conditional on accepted native orders, not raw signals. Planned round-trip fee 4bp both; slippage 1bp LIMIT / 2bp MARKET; median planned spread 4.99 / 5.27bp. These are native planned witness rates, not independent actual venue execution costs; realized closed ledger cost_R median 0.0619 / 0.072, funding separately recorded as rate/mark proxy. Median native peak_R 0.8043 / 1.88695; strict interior chart MAE lower bound including exact observed ledger exit 1.000 / 0.7143. M1 coverage in closed trade interior windows 1676/1677, one conflicting duplicate conservatively missing; no forward fill.

## Matched comparison and structural targets

* Verified flag transition: 12:43 PR206 code already deployed, target flag false; 12:46 true. 13:39 PR207 code present, three quality exceptions false; 13:41 all true. Pre-PR206 120 scans / 640 allowed observations / 0 clean terminal outcomes; PR206-only 28 / 146 / 132, no orders; PR207 585 / 2599 / 2498 terminal outcomes and all nine orders. Market context and different gates confound attribution.
* Post-PR207 unique raw allowed event-route counts MARKET 880 / LIMIT 324; 12 same generated event-route/side observed for both order types across different scans, but **zero simultaneous both-order generated event routes** and zero exact comparable geometry pairs. 817 exact base-context joins and 995 best-potential joins are only observations, base-context 7234 omitted; no assumption that these are exhaustive or executable. No counterfactual lost profitable/avoided loss count can be claimed. Optional first-passage model has no paired output and is not equivalent to native BE/PL/Runner/funding/missed-target/cancel.
* Nevertheless, a strictly matched *price-geometry* exclusion is available: all six accepted LIMIT witnesses, substituted immediate MARKET at the same captured side-specific quote and unchanged frozen structural SL/TP, have gross RR 1.097–1.469, **all below 1.70 before costs**. This does not create a MARKET candidate; it rules out direct substitution for those six frozen geometries. A distinct earlier native geometry might work, but no paired proof.
* All nine exact native structural ladder receipts (symbol, signal/event, placement and causal source times checked) choose ordinal 4–11, not TP1/TP2/TP3. All nine first targets are below gross RR 1.70; old nearest-only route would fail economics for these same frozen geometries. Chosen source: five swings, four opposing zones; five H4, one H1, one M15, two M5.
* Closed cohort: native peak crossed first three distinct surviving structural levels in 3/5; chosen TP reached in 2/5 (both NEAR, runner receipts), elapsed 340 / 147.2 min from native opened time. Two STOP and one BE_STOP; two PROFIT_LOCK_STOP. No native filled TP1/2/3 trade or alternative economic outcome. Median MFE/planned gross TP 73.64%; median planned Net RR 1.48557 versus median realized net_R 0.0894. Chosen target reach is not the same as liquidation or limit fill proof. Open two are censored.
* 8/9 planned reservations ≤7.50, 1 documented exception ≤8.25; no hard cap violation shown. The exception's quantity-increase interpretation is separately under owner review; not declared compliant.

**Verdict:** HOLD / INSUFFICIENT DATA for MARKET/LIMIT preference or structural-target strategy change. Funnel access improved and the small actual cohort is positive, but an uplift in mathematical expectation is not causally established. Do not bypass risk, economic gates or lifecycle. The only evidence-ready separate change is the passive telemetry correction PR212 after owner approval.

## Reproduce

Fetch authorized public immutable snapshots by exact SHA to a private audit directory (no exchange calls), expected filenames `<sha>.json`. Run from repo root:

```sh
python -m unittest -v research.test_p1_execution_target_audit
python research/hf_execution_target_audit.py --manifest research/hf_execution_target_manifest_20261230.json --dir /path/to/private-immutable-states
python research/hf_execution_target_audit.py --mode substitution --manifest research/hf_limit_market_substitution_manifest_20261230.json --dir /path/to/private-immutable-states
python research/hf_execution_target_audit.py --mode fill-witness --manifest research/hf_limit_strict_fill_manifest_20261230.json --dir /path/to/private-immutable-states
```

Instead of `--dir`, explicit `--public-github` reads the named immutable GitHub state blobs only. No query to MEXC or trading action. The full replay was run twice; second replay corrected terminal-bar exclusion and exact admission witness checks, then all nine actual ladder identities and four first-OPEN fill witnesses were revalidated under final strict helpers. Raw source snapshots are not copied into this branch. `hf_execution_target_results_20261230.json` contains sanitized aggregates, key evidence SHAs and limitations, not raw per-trade records.
