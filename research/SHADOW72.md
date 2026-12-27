# Detached Atlas Shadow72 (PR167 / PR168 / PR163)

Research only; base **4ad02599f23eb3aa4773a3f555b538e91d494042**. No
PAPER import, scanner hook, workflow trigger, runtime/state publisher, market
requests, exchange credentials, order/stop changes or automatic promotion.
The new files are detached and the only workflow edit expands synthetic
research CI. Do not merge the native enrollment/protect or lifecycle changes
from PR163. The pure pivot formula is copied into `structural_shadow163.py`.

## External coordinator and source custody

The coordinator owns a single read-only hourly schedule, one separate
private local checkpoint and no production changes. Its manifest must be
constructed from the authorized GitHub connector: pin exact alfa-runtime
head, check ancestry from the saved cursor and obtain first-parent refs,
immutable **state/multi_scanner_state.json** blob SHA and exact workflow run
metadata. Only ordinary successful workflow_dispatch native runs on the
approved main are allowed; native health/source/build identity is independently
verified by the CLI. A failed or unexpected lineage/batch is HOLD, not a
silent skip. On activation verify the first subsequent cycle is clean,
429=0 and APT event/SL/TP untouched against the prior checkpoint. Report both configured wall start and first clean source timestamp; any initial unclean cycles are counted separately and not scored, never moved outside the 72h window.

Record actual UTC wall activation time (milliseconds), never backdate.
The config file is private and durable outside Git, with this exact shape:
```json
{
  "schema":"ATLAS_DETACHED_SHADOW72_V1",
  "base_sha":"4ad02599f23eb3aa4773a3f555b538e91d494042",
  "epoch_id":"shadow72-20261227-example",
  "enabled":false,
  "flags":{"pr167":true,"pr168":true,"pr163":true},
  "start_ms":1798405000000,
  "deadline_ms":1798664200000,
  "anchor_ref":"0000000000000000000000000000000000000000"
}
```
Replace sample clocks and anchor with real activation wall and latest
validated ordinary runtime ref. Set enabled=true only after exact CI and
independent GO. OFF: change one field `enabled=false` or disable an individual
flag. Run the collector once to latch OFF (no source fetch or recording); reversal of any persisted OFF is rejected for this epoch. Do not change epoch/start/deadline/anchor for an existing checkpoint.

Manifest example (all values below are examples, not receipts):
```json
{
 "records":[
  {"ref":"1111111111111111111111111111111111111111",
   "parent_ref":"0000000000000000000000000000000000000000",
   "blob":"2222222222222222222222222222222222222222",
   "run":{"query_build":"4ad02599f23eb3aa4773a3f555b538e91d494042",
          "query_event":"workflow_dispatch","workflow_id":461041859,
          "name":"ALFA PAPER market cycle","status":"completed","conclusion":"success","id":123}}
 ]
}
```

Process strictly increasing first-parent descendants in batches <=90.
The connector must attest ancestry and successful run data; the CLI validates
the exact original Git blob bytes fetched from the fixed raw.githubusercontent.com
path, without authentication or redirects. One bounded GET per snapshot,
no retries. No MEXC or other provider GET. Full native data stays in memory
and a bounded local private checkpoint. Do not upload raw input, checkpoint,
per-position data or receipts to a public repository, Actions, dashboard or
other service. Only the aggregate stdout is reportable. For a preexisting
position an optional separate `context` list uses chronological verified
pre-start snapshots on approved ancestor builds, each with exact `verified_ancestor_of` equal to the activation anchor (the coordinator verifies ancestry first). Context is accepted once, with unique refs and run IDs; it initializes entry/M1
context only and is never counted as prospective observation. Context missing
means UNKNOWN; no synthetic history.

Example:
```sh
python3 -B -m research.shadow72 \
  --config /private/shadow72/config.json \
  --manifest /private/shadow72/manifest.json \
  --checkpoint /private/shadow72/checkpoint.json
```
The same exact-command synthetic fixture can use
`--local-snapshot-directory /private/fixtures` with immutable SHA.json names,
no requests. Checkpoint parent must be mode0700 outside the research checkout; atomic mode0600 checkpoint and nonblocking local file lock prevent concurrent writers.
A source/ref/time/epoch failure exits2 without checkpoint mutation. After real
wall deadline the collector does no further record writes, even if a batch
started before expiry. Use existing checkpoint for final report; no post-end
labels, record coverage/censoring and stop the coordinator schedule.

## Evidence interpretation

- PR167: exact original first-slot witness under recovered Python number
  types supports isolated 4x/8x sizing trial and stressed cushion. No changes
  to actual leverage. No matched second native witness means SideHeat-only
  lost trade count UNKNOWN; generic funded-unavailable counts are variants,
  not proof margin alone. Historical first passage windows overlap across
  variants; counts by retained unique geometry and paired historical anchors
  are distinct from prospective fills. BASE-only; EXT/MEMORY remain excluded.
  Forward labels only from timestamped confirmed fills and causal prefix.
  Continuous 2-second BBO, native-passing execution pair, reviewed VWAP and
  markout receipt are not in ordinary snapshots: paired n=0, UNKNOWN, never
  infer them from chart/ticker.
- PR168: Thesis native enums, volatility clock, first post-start review,
  incomplete/changed prefix held. No independently reviewed executable
  exit or replacement and funding receipts means opportunity/exit-regret
  paired results UNKNOWN. The original position is read-only.
- PR163: count one observed threshold per position, not retroactive; a
  prior peak without exact trigger timestamp is only an observation, not a
  paired fixed-vs-structural execution. Pure pivot probe after native BE
  and all required fields; otherwise UNKNOWN/ineligible. No stop or event
  mutation. Exact paired costs, fill ordering, margin-hours, MFE capture,
  Net R, PF, Saved Loss/Missed Profit remain UNKNOWN absent proof.

No conclusions about profitability or strategy promotion from a small or
censored sample. Do not equate a historical model label or chart touch with
a confirmed PAPER trade.
