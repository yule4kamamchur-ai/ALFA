# Guarded one-shot ALFA PAPER V3 seed 500 (OFF until owner dispatch)

Owner-authorized new **PAPER** financial presentation phase, never real funds,
exchange orders, manual close, position cancel, bootstrap, or history reset.
The initial authorization was conditional on the naturally closed AVAX LONG
already observed at runtime `0d07721cfd5b9043c6072a035bfd4b029eb50c51`:
native close 09:03 Kyiv, STOP / BOT, net −6.74 USDT (−1.1227 R), immutable
event `85c1b0201f077b2bd17e7f591cf1086706537d3309f64109e882f6993213a9ec`.
The code pins its full native row identity and immutable outbox checkpoint.
No future closure, loss, or price is manufactured.

The new workflow input `reset_session_v3_parent` defaults empty (OFF). Only
the existing protected main PAPER workflow can use it, with explicit owner
identity, run attempt 1, persist=true, bootstrap=false, no competing mode,
verified exact restored runtime commit SHA. The immutable parent must still
be V2 and completely flat: no OPEN, PENDING_LIMIT, or hidden exposure,
zero reserved risk/notional/margin, two free risk slots, reconciled balance
and equity. The scanner fails before market access if preflight fails; it
never closes or cancels a live position to get flat. If the runtime head has
advanced, the old input is stale and refuses; a freshly verified flat parent
requires a new explicit invocation. No retry or parallel scheduler.

Reuse the native guarded session path, with **no new primary admissions in
the one cutover cycle** and the same retained 12-pair market roster. V3
starts at 500 USDT balance/equity, zero new-session P&L/trade/order counts,
zero margin and risk, zero drawdown. All-time ledger rows, learning state,
cold history, V1 archive and old immutable closure files are retained;
V2 archive records old financial session/capital, summary, exact parent,
visible closure identifiers and complete immutable event SHA256 manifest.
Prior writes are not removed. Separate native scan and Git export guards
validate the transition, source and owner scope before existing atomic
snapshot publication and normal fast-forward Git push.

No sizing-rule migration: global/bootstrap seed 100, research/reference
balance 100, reference risk/scale, absolute per-trade risk 7.50 USDT,
portfolio risk 15.00 USDT, maximum leverage ×10, native existing per-trade
margin ceiling 100 USDT, two unprotected slots, SideHeat and every existing
admission/exit/Depth/TTL/cooldown guard remain unchanged. The larger actual
per-book cash pool permits more independent funded collateral, not a larger
risk budget. No change to PR156/159/160/161/162/165/168 or trading policies.
All existing native modes resume unchanged at the next ordinary cycle.
PR90 compact diagnostic accepts the exact same V3 session, never joins
terminals across a session boundary. Research scopes remain OFF/HOLD.

Before activation: independent auditor and full CI on exact commit, confirm
current runtime still flat and archive+registry fully verified. No activation
from a draft or unprotected branch. Empty input is the quick rollback of the
*request*, not a rollback of financial history. After successful cutover,
repeating the request fails before scanner; do not switch code backwards to
an incompatible 100-only guard or rewrite the runtime to undo the ledger.
Normal cycles keep V3 and continue all prior immutable history. New changes
to capital would require separate owner authorization and a new guarded
session, not a flag toggle.

Tests use generated native fixture market data only. The fixture verifies
the native 12-pair cutover, an identical frozen-clock twin for unchanged
nonprimary books, exact old history and immutable outbox bytes, independent
Git export/restore, V3 ordinary continuation, stale/foreign/repeated/input
scope rejection, flat and reserve denial, forged close and archive rejection,
and same-session PR90 behavior. Passing mechanics do not establish trading
profitability.
