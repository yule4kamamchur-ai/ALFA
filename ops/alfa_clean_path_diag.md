# ALFA clean-path diagnostics V1

Read only, in-memory during a protected ordinary clean PAPER scan. No market
requests, candidate inputs, economics, selection, order or state lifecycle changes.
The workflow enables the owner-approved observer; set repository variable
`ALFA_CLEAN_PATH_DIAGNOSTICS_ENABLED=false` for instant rollback on the next
ordinary scan. Without an explicit true environment value, the observer has no
report. Clean profile V2 must already be authorized; isolated/private research,
candidate-only, manual/drain/reset, and non-clean contexts do not collect.

The public runtime report is `main_summary.clean_path_diagnostics`. The raw
denominator is the existing candidate audit's raw observation count (symbol and
route identified by the existing scanner), not unique events or trades. Every
raw observation contributes to the aggregate; at most 128 detailed records are
retained. `observed = recorded + omitted`; `classified` and
`generation_reasons` must reconcile to `observed` when status is OBSERVED.
`native_raw_count` must match observed. Incomplete observations are explicit.
Records are emitted for duplicate raw candidates as well. `raw_admitted` counts
distinct known raw IDs with an admitted target; `raw_admitted_omitted` is the
subset omitted from detail, and `admitted_target_raw_identity_unknown` counts
admissions with no raw ID. No raw signal IDs, event strings, quote/position
prices, quantities, wallet data or private payloads are serialized; the optional
SHA-256 event/signal hashes are for matching existing candidate observations.
`identity_status=EVENT_UNKNOWN` is not a unique event receipt.

## One mutually exclusive generation outcome per raw observation

Precedence, first applicable:

1. `DUPLICATE_RAW` / `ALFA_CLEAN_PROFILE_ROUTE_BLOCKED` /
   `CLEAN_CANONICAL_ROUTE_PROOF_MISSING`: exact duplicate or existing permission
   predicate; canonical proof includes symbol, setup, route, research and BOS
   retest identity, not just the name in the allowlist.
2. `ADAPTIVE_BASELINE_OBSERVATION_ONLY` / `CLEAN_PREPARE_FAILED` /
   `NOT_EVALUATED`: existing preparation path did not return a clean candidate.
   `checks.prepare` records the actual rejected preparation predicate, or UNKNOWN
   if it was not exposed. Combined predicate names stay combined.
3. `CLEAN_BRANCH_NOT_REACHED_BASELINE_GATE`: original early return occurred
   before the separate clean entry generation; `pre_clean_reason` is the native
   returned legacy reason. It is not an independently evaluated clean reason.
4. `CLEAN_TARGETS_GENERATED`: at least one clean target survived exact generation
   and deduplication. Not an economic pass, grant of admission or entry.
5. `CLEAN_DNA_NOT_APPLICABLE` / `NO_CLEAN_ENTRIES`: clean DNA branch was not
   applicable, or no entry remained after actual LIMIT/MARKET generator calls and
   the existing BOS MARKET-only suppression. See `limit_reason` and `market_reason`
   for actual return codes, generated counts and `bos_limit_suppressed` if present.
6. `ALL_CLEAN_ENTRIES_RETRY_BLOCKED`: compare actual counts before/after the one
   pre-existing `recover_ok` filter. No second execution of the predicate.
7. `NO_CLEAN_TARGETS`: no target returned from the existing clean target enumeration.
   `checks.target` distinguishes no reachable observed target, nearest target
   found but no R band, or Adaptive identity restriction. `nearest_targets`
   stores at most four actual nearest tagged targets' gross RR, order type, target
   kind and band, before the RR band filter. Missing values remain unknown.
8. `ALL_CLEAN_TARGETS_DUPLICATE`: generated targets existed but all matched an
   existing exact event/variant/geometry dedup key.
9. `UNKNOWN`: no more precise reason was observed.

Counts inside `checks.limit`, `checks.market`, `checks.target` are actual
predicate/anchor observations and may overlap per raw signal, NOT independent
signals. H1 first-guard stop observations distinguish absent anchors, original
invalidation+buffer, source distal or retest invalidation, 1.2% floor, 3% ceiling,
original stop, quote and spread. These counters explain the native branches that
ran; e.g. a stop checked after the invalidation guard is not a hypothetical
closer-stop opportunity. Floor/ceiling counts are observed evaluated anchors only.

`baseline_targets` and `clean_targets` are pre-sizing generation counts;
`clean_ref_targets` counts actual clean-reference sizing branch evaluations
and `clean_marker_scope_lost_targets` counts marked targets that did not pass
the existing clean scope at sizing. `target_outcomes.clean/baseline` uses already
published existing audited final admission status and exact preview rejection
reason. UNKNOWN does not imply a financial or trading refusal. Horizon status
is copied from the existing audit's captured observations only; it is not
recomputed. Target outcome breakdown covers retained raw records only and
explicitly reports the target-observation omissions separately.


### Exact passive rejected geometry (additive V1 telemetry)

For each already rejected `H1_STOP_BELOW_MIN_1_2_PCT` guard, the raw receipt
now includes `h1_below_min_stop_pct` (up to 64 stage-tagged attempts), using
exactly `100 * directional_distance / entry` from that native predicate.
`h1_below_min_stop_pct_omitted` counts attempts beyond the cap; the ordinary
reason counters remain complete. No alternative anchor is tested.

For `nearest_targets` rows with no R band, `tp_price` is the actual nearest
selected/rounded target. The ephemeral context-scoped source sidecar identifies
the first native sorted raw representative. `representative` provides its
source type, timeframe, native level, confirmation clock and (for swings) pivot
center/crossed predicate or (for opposing zones) bounds, kind and touch count.
For zones `native_crossed` is null because touch count is not crossing proof.
Exact equal-distance sources are stored separately as
`same_price_other_sources` (up to four), with omissions explicit. Adjacent
levels are never attributed to the representative; `merged_group` is clearly
labeled aggregate metadata (strongest timeframe, merged level count and OR of
native untouched status). A detector-native target without an exact source
witness, or unavailable provenance, reports `source_status=UNKNOWN` and null
representative rather than matching by nearby/equal price. Source tracking is
bounded (1024 level/group/target records per existing target evaluation); the
receipt reports omissions and all context references are reset between calls.

No new requests, alternate decisions, changes in candidate fields, or trade
mutations. The existing diagnostics flag and authorized ordinary CLEAN scope
govern the sidecar. No historical reconstruction or release of raw candidate
bodies, private signal IDs, credentials or tape data.
