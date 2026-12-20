# ALFA v4 · detached placement-only replay

This is a local diagnostic, off by default. It has no network, Git, scanner,
market, storage, notification, or order integration. It reads no local path.
When explicitly enabled it reads a bounded JSON envelope from stdin and writes
only a diagnostic result to stdout. It is not evidence for promotion, P&L,
executability, or fill rate.

```sh
python3 -m research.alfa_limit_replay_v4
python3 -m research.alfa_limit_replay_v4 --synthetic-demo
python3 -m unittest -v research.test_alfa_limit_replay_v4
```

## One independently reviewed historical PAPER research placement

```sh
python3 -m research.alfa_limit_replay_v4 --reviewed-placement \
  --expected-byte-sha256 0c05ee81f2e4459820a0058ac4426971d408f3916a5fa29620da3688ca0c9bf2 \
  < research/fixtures/alfa_limit_reviewed_placement.json
```

The curated SUI research example records placement/cursor at 08:21:07.662 UTC,
expiry at 08:21:39.619, the next possible M1 close at 08:22:00, and an unknown
executable quote path. It was a paired PAPER research order, not a primary
portfolio admission or an exchange order.

The input digest only binds the supplied bytes. The program separately requires
the fixed canonical projection digest from the reviewed same-commit
[public state](https://github.com/yule4kamamchur-ai/ALFA/blob/0968ba1334c6a5236429eaf1aff1803cfc301faa/state/multi_scanner_state.json)
and [public paired-book snapshot](https://github.com/yule4kamamchur-ai/ALFA/blob/0968ba1334c6a5236429eaf1aff1803cfc301faa/state/multi_scanner_memory.json).
The small fixture contains only the historical observation fields required to
replay that receipt, not the raw files. The program does not retrieve either
source. Modifying the receipt and recomputing the caller digest will not verify
it against the separate pin.

Terminal states are **unsupported** even if the private module is called from
Python. There is no pending-scan or terminal code path, including confirmed
fill, no fill, expiry, missed target and costs. The private clock helper is
not an authentication API; matching bytes alone does not verify a source. A closed bar before expiry is eligibility only, not
execution. The reviewed sample and synthetic output keep
`verified_empirical_terminal_cases` at zero. `--inspect-public-envelope` is an
optional structural inspection only; declared public input, flags and local
digest matches never authenticate a second receipt, and missing/unverified
coverage stays unknown. Do not pass private scanner memory to the CLI.
