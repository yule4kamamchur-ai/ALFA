# HF funded collateral allowance (default OFF)

Scope: ordinary owner-authorized clean HIGH_FREQ PAPER only, registered original
native candidate. Rollback ALFA_HF_FUNDED_COLLATERAL_ENABLED=false. Adaptive
and legacy/Shadow/TARGET10 retain their respective existing rules. Never
changes actual cash, equity, margin already reserved, state, or open orders.

The old inherited standalone 100 USDT per-position margin ceiling can
prevent a valid risk-limited quantity even with 500 USDT funded. New policy
ALFA_HF_FUNDED_COLLATERAL_V1 uses actual native free collateral
`max(0, min(cash,equity)-reserved_margin)` as order margin ceiling; portfolio
notional, 10x max leverage, native liquidation verification, two unprotected
slots, symbol busy, side heat, reference 100 quantity and scale cap x3 all
remain. Target per trade risk4.50, ordinary cap7.50, exception up to8.25 only
existing documented cheapest contract-step/cost proof, aggregate15;
NetTP>=10, grossRR>=1.70 cost<=0.12R if gross<2, NetRR<=5 unchanged.
No quantity growth for exception alone or price geometry fitting.

Historical old funded leverage witnesses lacking `funded_margin_policy`
always replay with legacy ceiling100. New versioned witness binds the exact
original ad.available to allocation, candidate HF geometry, and existing
native sizing digest. Historical replay independent of feature flag; old
positions, pending expiration, history untouched. No new requests.

Synthetic illustration (not observed trading): E100/SL99.4/TP101.2,
LIMIT gross2, 0.1 underlying contract size, one-tick spread proxy, qty10,
gross loss6, stressed cost1.9455, all-in7.9455, netTP10.0362. 10x reserve
101.9455 exceeds old100. New room492.23 can fund same qty if native liquidation
proof and exact existing exception conditions pass; no actual market/paper
profit claimed. Hosted integration tests must prove exact native sizing
rather than this proxy.

New module's independent tests use fake scope fixtures solely to exercise pure
authorization and receipt policy; no I/O, no live state. Full native regression
and hosted CI require the separate guarded integration before activation.
