# MEXC snapshot observer (disconnected research fixture)

A disabled, memory-only adapter for two previously obtained public MEXC Futures REST responses: depth (limit 10) and recent trades (limit 100). Does not run the scanner, make requests, persist data, or change trading signals. No credentials, workflows for capture, dashboard or production configuration are added.

Supply separate per-response receipt timestamps and URLs, not source identities inferred from the observed price. Exchange time and receipt time remain separate. Levels are [price, displayed contracts, order count or null]. REST trade side T=1/2 is independent of open/close flag O=1/2/3 (3 is other); M=1/2 flags self-trade. Missing optional fields are null. Unsupported O or T renders the window UNKNOWN, not zero. [Official MEXC schema](https://www.mexc.com/api-docs/futures/market-endpoints/get-recent-trades).

Only 20 levels plus 100 trades per symbol; encoded observation capped at 32 KiB. No cross-window deduplication without a native trade ID. Snapshots do not establish depth-delta continuity or a full tape. Never interpret these as a full Footprint, proof of price fills, or a 2-second live chart. No real market data or private material is included in this directory.

Offline checks, from this directory:

    python -B -m unittest -v test_alfa_market_observer
    python -B verify_native_parity.py ../../mexc_microstructure_v164.py

The parity check accepts only the pinned native source (SHA-256 9dea68e698c06d05f35aea5b4d01221b2c8ea5805bfb5d3400c1c18b6f3429e2). On synthetic replies the native aggregates before/after observation must match, with exactly two mocked fetches in each arm. CI is not deployment. No activation or merge is proposed here.
