# Atlas Trade Quality R1 — OFF research rubric

Preregistered before new Stage2 outcome evaluation. Existing native
alfa_alpha_rank.py (funded net RR/TP, relative strength, funding and room)
remains the active ranking; research.quality supplies existing metrics. No
native caller, no new gate, no automatic selection, no state or network I/O.

Call explicitly using externally verified immutable research projections:
`score(candidate, enabled=True)`, `evaluate(pairs, asof_ms=..., enabled=True)`.
Both are OFF by default. Caller must authenticate the exact immutable
source_ref/source_blob/source_locator and point-in-time knowledge of each
receipt. Shape/digest validation here is not authentication of remote data.
Only MEXC_PAPER_NATIVE witness namespace is eligible; Binance Futures OHLCV
or other venues cannot substitute for native tape, depth, fills or costs.

## Frozen 0–100 hypothesis (not calibrated probability or EV)

One candidate uses an externally authenticated 64-hex **scoped event digest**
(`event_namespace=SCOPE_VENUE_SESSION_NATIVE_EVENT_KEY`) and variant digest
(`variant_namespace=CANDIDATE_V2_DEPTH_VARIANT_ID`), not a raw native ID or
a JIT/NATIVE_AB digest. The external verifier must authenticate the scoped
event digest `alfa_candidate_receipts_v2.hashval([scope,venue,session_id,symbol,side,event_id])`
and existing validated V2 variant_id, equal to the corresponding selected
Depth record variant_sha256. The digest alone proves neither source nor
account; no alias (including V2_DEPTH) or reverse mapping from naked hashes.
The prospective structural adapter does not emit final Quality witnesses.
Bind `venue=MEXC_FUTURES`, `account=V168_PROFIT_5_7`, exact session_id,
frozen policy_sha256, and entry_build_sha to the candidate and every witness.
Each receipt also has its own source_build_sha; the native final gate must
come from the exact entry build. A later build can supply a native closure
only if its explicit closure_policy_sha256 is still the frozen entry policy.
External attestation is required for all of these claims: a syntactic digest
alone is not authority. Evaluation accepts one entry cohort (namespace,
venue/account/session/policy/build) at a time; mixed cohorts HOLD without
metrics, never silently pool revisions.

Candidate also binds symbol,
side, order_type and decision_ms. All witnesses must bind this exact identity,
carry valid effective_ms ≤ known_ms ≤ decision_ms, source ref/blob and
canonical evidence_digest(ref, blob, locator). The native final gate witness
must be an explicit FINAL_NATIVE_PASS at the exact decision time; native
FINAL_NATIVE_BLOCK never gets a grade. No hard gate is altered.

Each group is a predeclared cap × minimum of its feature scores, *not*
additive rewards for overlapping features. Reusing one exact source locator
within a group cannot increase its contribution; reuse across groups causes
DEPENDENT_EVIDENCE. Distinct receipts can still be correlated; train-only
group rank correlation and ablation report possible overlap, not proof of
independence. Missing/invalid/future features are UNKNOWN; no neutral fill,
renormalization or grade from partial data.

| Group cap | Predecision metric, orientation, fixed transform to [0,1] |
|---|---|
| STRUCTURE 20 | structure_confirmed true/false; HTF alignment ALIGNED/NEUTRAL/OPPOSED=1/.5/0; confirmed false-break evidence inverse bool (not missing=false). |
| ENTRY_EXEC 20 | adverse entry distance to causal trigger in ATR: clip(1−distance); verified executable liquidity / required full-size qty: clip(ratio); spread+slippage cost bps: clip(1−bps/20). |
| TARGET 15 | prior OOS-calibrated native TP-first P; nearest opposing structural headroom in initial R: clip(room/4). |
| REGIME 15 | verified regime compatible with frozen setup true/false; side-adjusted relative strength in ATR: clip((strength+1)/2); impulse ATR: clip(1−ATR/2.5), no new exhaustion gate. |
| ECONOMICS 20 | actual predecision funded net TP ≥10 USDT: clip(netTP/20), saturate desired +20. |
| HISTORICAL 10 | prior analog net expectancy R lower confidence bound: clip((R+1)/2). |

The two statistical features require externally verified PRIOR_OOS_CALIBRATED
witnesses, ≥50 independent prior events, complete costs, training/label
cutoffs strictly prior to receipt. No score generates a probability from
chart-only or absent data. Candidate grade: A+ ≥90, A 80–<90, B 70–<80,
C 60–<70, D <60. Weights, bounds and grades are research hypotheses, not
optimized or approved trading rules.

## Predeclared evaluation and limitations

Evaluate only NATIVE_PAPER_CLOSED_NET + NATIVE_PAPER_FILL, cost-complete
net outcomes with exact event/variant provenance and terminal receipt known
by evaluation asof_ms. Deduplicate exact event repetitions; conflicting
variants/receipts exclude the entire event, no retrospective "best" selection. Exact event-specific native final-gate and terminal source locators must be disjoint across event identities and roles. Shared market indicator/candle evidence may inform multiple candidates, but correlation is not independence.
Report denominators and omissions. No chart-proxy or absent labels and no
fill probability inferred. Freeze unique event roster at earliest candidate decision BEFORE considering outcome/feature completeness; conflicting events remain in the roster but never scored. Freeze final 20%
of unique roster decision times; prior validation 20% and train 60%, purge any
labels acquired at/after next boundary. Report per-split roster, unknown reasons and purged labels; later unavailable labels cannot shift boundaries. Future terminal receipts cannot erase earlier known closure. Require ≥100 mature train, ≥50
validation, ≥50 test and ≥20 UTC holdout day blocks; otherwise UNKNOWN,
no fitting. No grade threshold optimization or repeated holdout selection.

If sufficient, report training-only Spearman group overlaps (|ρ|≥.7)
and one-group removal sensitivity rescaled to100 as *descriptive*, never
choose weights from these alone. Validation and holdout rank association
to actual native net outcome; optional baseline rank correlation only
when the full matched cohort carries verified higher-is-better native
rank_score (not rank number). Report existing PAPER cohort realized-only
net/WR/PF/expectancy/drawdown on the 100 USDT research base (drawdown ordered by actual closure-time batches; never invent intra-timestamp order), not counterfactual
strategy P&L. Small grade cells n<30 suppress metrics; UTC-day block
bootstrap 1,000 seeded resamples estimates expectancy uncertainty, still
conditional and not a guarantee of independence across days. Additional
50% / 100% roundtrip cost scenarios only with complete cost amount for every
holdout row. Weekly alpha probability, policy net effect and fill-rate remain
UNKNOWN. Synthetic tests prove mechanics only.

Initial actual coverage check: ten distinct already admitted nighttime
native JIT LIMIT events on 28 Dec verified exact immutable source blobs
(ten selected event hashes, ten actual prior pending positions, ten native
predecision net TP observations; seven native-DNA selected records and
three Adaptive without that selected record). Independent native calibrated
TP-first and analog expectancy receipts are unavailable, so full valid
scores = 0/10, not score 0 or evidence of unprofitable strategy. No real
native out-of-sample outcome cohort sufficient for this rubric. Binance
historical chart evidence is separate and does not supply missing native
execution probabilities. No new trading algorithm or threshold proposed
for production.

CI test class is imported by existing research.test_quality rather than
editing the shared Research workflow; direct targeted invocation:
`python -B -m unittest -v research.test_trade_quality_engine`.
