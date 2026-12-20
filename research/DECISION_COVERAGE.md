# ALFA PAPER decision coverage
The main PAPER update now reports aggregate decision coverage in
`main_summary.decision_audit`. Counts include detector route outcomes,
raw candidate dispositions before deduplication/revalidation, target variants
before display truncation, admission availability, signal/BTC gates and the
actual selection stage. A target variant is not a trade; a selected resting
LIMIT is not a fill. Missing data is distinct from zero. The current public
market flow does not measure absolute executable quantity. Closed M1 counts
indicate presence, not complete uninterrupted history.

This is passive instrumentation, not a filter or an automatic calibration.
No extra network requests, no alteration of capital, slots, sizing, stops,
targets, costs or history. The local in-process capture is opt-in:

```python
from alfa_decision_audit import capture_private
with capture_private() as trace:
    # Invoke the trusted local ALFA PAPER fixture/replay here.
    pass
```

The trace includes decision IDs, geometry, market timestamps, bid/ask and
spread, flow observations and closed-bar coverage, not broker receipts or
complete raw candle archives. It is not written to public runtime files,
logs, Pages, artifacts or Git. The default production workflow only publishes
counts. Persistent detailed traces require a separately authorized private
destination and a verified writer/recovery policy. No storage/credentials
are configured by this change.

The pending-policy fix preserves fills proven in chronological order before
administrative cancellations. A valid V180 B/C receipt remains separate from
legacy training evidence; its reservation can be cancelled only after
advancement and the existing safe-pending proof. Invalid/missing evidence
is never turned into a synthetic fill. Existing hard risk, expiry, execution
and stop rules are unchanged.

The detached residual-veto and LIMIT-placement diagnostics are included
for reproducibility only. They do not run in the trading pipeline and their
tests do not authorize strategy promotion.
