# ALFA baseline
Source: BZU public `main` snapshot `ffd51dfa304748f2e77026795e86789ad449aa43`.
The ALFA baseline transfers allowlisted Python source only; no source Git history,
workflow, state, orders, ledgers, archive, test data, secrets, or configuration
values from the owner’s account. Existing source module names remain unchanged
so the strategy imports and execution semantics are traceable. ALFA's only
supported entry point is `python3 alfa_runtime.py`; manual requests and Telegram
are not wired. The baseline pins public MEXC GET prices and a new 100 USDT PAPER
ledger. Current risk, contract sizing, SL, TP, breakeven, and lifecycle rules
are unchanged. The runtime's private state and closure outbox must not be
published to a dashboard or committed to a public repository.
