# Prospective receipt link (research only)

This adapter is not a source verifier, execution engine, capture path, replay
label generator, or probability model. It is called only explicitly for an
already authorized private source stage. No native caller, network request,
publication or storage is introduced. It returns `eligibility_for_probability=False`
and `probability_label=None` even on a structurally consistent link.

## Evidence and boundaries

The adapter reuses ALFA candidate receipts V2, market receipt provenance and
the existing research nominal-origin extractor. Identity namespaces are
explicit: scope/venue/session/native event, and the candidate V2 Depth variant
ID. Do not equate other receipt namespaces by digest alone. Native scope is
not interchangeable with external chart-proxy research.

| Field | What a successful structural link can establish | Still missing |
|---|---|---|
| Candidate / target | Frozen native identity, geometry, event and variant hashes, nominal signal clock; actual target assembly when recorded | Detector recognition and input evidence authority |
| Entry origin | Nominal frozen origin when present | Confirmed decision-known entry anchor receipt; target evidence cannot substitute |
| Natural target | Compatible source fields, typed unique input record content identifiers, causal clocks and zone direction/level | Independent source authentication |
| Planned economics | Final planned cost/size fields, explicitly separate from preview | Actual matched accounting, booked funding, execution costs |
| Final Depth | Selected gate source/receive/check, JIT t1 and creation only if exact linked receipts agree | Executable quote/size, matching-engine timestamp and fill |
| PR150 fallback | Exact structurally compatible recheck and ticker clock/digest fields | Independent verification of mark or BBO authority |
| Execution | Recorded native placement metadata | Actual fill or covered expiry, fixed-barrier path including partial bars, exact terminal time and complete cost proof |
| Calibration | Explicit missing fields/state | First-known mature label and independent source verification; native probability remains unknown |

A public selected gate is gate-only, not a verified admission or execution.
An empty or contradictory fallback receipt is unknown. Never infer final BBO
from earlier ticker, actual order creation from a nominal wall clock, or a
trade outcome from the selected gate. Missingness is not a zero.

## Source authority

A source verifier must authenticate the repository, immutable build/run,
session, candidate and market receipts, stage digest and applicable policy
before providing any receipt as a probability engine witness. The adapter's
content-addressed cross-checks are not cryptographic authentication. Historical
roster-specific source validation may require independent compatibility review
before applying it to current populations. Do not replace such checks with an
unverified boolean or modify a signed stage. The adapter does not change them.

Future label collection must independently join matching execution evidence,
conservative fixed-barrier path, horizon maturity and all booked costs; canceled
orders, partial-bar ambiguities, chart touches and dynamic exits must not be
silently reconstructed as native binary labels. Separate any chart-only
simulation by venue, scope and policy.

Run the synthetic tests with:
```sh
python -m unittest -v research.test_prospective_receipt_link
```

OFF rollback is simply not calling the research adapter. No feature flag or
production integration is provided.
