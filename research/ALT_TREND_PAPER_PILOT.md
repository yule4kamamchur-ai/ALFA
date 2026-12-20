# ALFA owner-authorized PAPER entry pilot

The owner instructed the team to activate the joint V1 entry mask in PAPER
without waiting for a forward Shadow sample. This is a deliberately
experimental exception to the evidence gate, not statistical promotion.
Research V1 constants and original comparison are unchanged; see
ALT_TREND_REVERSAL_STUDY.md. WR 68.75% and +0.2032 R are from only
16 retained of 32 closed modeled labels on one UTC day, no confirmed
full reversal in sample, and -0.5968 R after extra 0.05R cost per fill.
No claim of actual profit or an independent holdout.

Only new primary PAPER admissions are filtered. After existing availability,
signal freshness/flow and BTC gates, allow a candidate only if its frozen
joint_retest verdict agrees with the same scan's current trend frame and
is PASS. SKIP -> ALFA_ALT_TREND_COUNTER_UNCONFIRMED; missing/unknown/stale
or mismatched context -> ALFA_ALT_TREND_CONTEXT_UNAVAILABLE. Applies uniformly
to ordinary MARKET/LIMIT, challenger, and MARKET replacement paths. Previous
OPEN and resting LIMIT reservations retain their existing lifecycle and may
close/fill as before. No changes to size, risk, targets, stops, BE, capital,
history, or BZU. No live orders. Rejected ideas remain in Shadow; there is
no automatic introduction of new strategies or reallocation of risk.

The policy is enabled explicitly by ALFA's PAPER entry profile and defaults
off outside that profile. All checked/passed/blocked counts are variants,
not trades. Actual PAPER closures are attributed through an additive marker
on admission context, and the summary separates that retained history from
historical Shadow metrics. Actual entry still requires all other existing
gates and available slots. No forced entry or guarantee of fills; no automatic
return to the old policy. Rollback, if needed: set only
ALFA_ALT_TREND_PAPER_PILOT to false in alfa_runtime.PROFILE via reviewed code
commit, without rolling back runtime ledger.

Other tested masks are not activated: rank-only -6.70R, residual deterioration
-9.66R, persistent ranked opposition -9.17R, own BOS/retest -0.87R. The joint
mask already combines own trend and residual conflict. B/C passive alternatives
had zero strict matched alternative closes, and the early-exit study lacks
complete evidence; protected exit logic remains unchanged. Do not stack these
masks or activate additional strategies merely because the total number of
losing trades declines. Existing independent Shadow/paired studies continue.
