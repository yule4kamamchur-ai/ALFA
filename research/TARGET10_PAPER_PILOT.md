# TARGET10 PAPER — disabled candidate for review

Base main commit: 6c12da0c85efeba1061f166c6bd1625bcda96675.
Public observed snapshot: 813c20031d6794b96288fa67320ddc574680f142 (21 Dec 18:02 Kyiv).
Owner requested higher planned dollar exposure/TP, not live execution.

## Prior work / defect

- a1683101dbf4ed7de555ace1cae69a36c615d105 introduced two risk slots and reserve collateral for profit-lock rotation.
- bd81be06078590850dab8fb293c00bbab2840cb8 enforced exact 33.33 collateral cap including stressed cost.
- Existing same-side heat multiplies second concurrent same-direction position by .5; its code comment documents a historical 29-close comparison, not independently reproduced here.
- APT SHORT snapshot records 2310 contracts, 82.4439 notional, 16.48878 exchange margin, 1.717812705 planned loss, 2.81420999 modeled net TP, side_heat_n=1, side_heat_mult=.5. Gross price R:R 1.92537, net target/planned loss 1.638.
- Reference gate 100/5 and alt reference TP >=8 are not actual funded TP gates.

## Fixed candidate (do not tune on test outcomes)

ALFA_PAPER_TARGET10=false in the authoritative runtime profile. The new path permits up to 65 USDT collateral (margin plus stressed cost), capped by available funded marked cash, and requires >=10 USDT stressed-model net TP after contract rounding and side heat. The 65 limit is an experimental engineering assumption, not an approved live risk policy. Preserve 7.5 max per-trade loss, 15 portfolio loss, two unprotected slots, max 5x leverage, per-symbol exclusion, V180 exact size, cost/stop/TP and existing lifecycle. Research sizing is unchanged. No current position, pending quantity, balance, or historical ledger is edited. A rejected proposal is not a canceled existing trade.

Observed geometry / cost fixture: actual APT entry .3569, initial SL .3636, TP .3440; contract size .1, step 1 and costs match the public active receipt. minVol/maxVol are fixture assumptions, not historical order-book depth or fully observed contract metadata. Blank 100-USDT account; separate same-side fixture with pre-existing position. No future close is used.

| Model | Contracts | Margin before stressed costs | Planned loss | Planned net TP |
|---|---:|---:|---:|---:|
| Old, same side heat | 2310 | 16.48878 | 1.717813 | 2.814210 |
| Old, clear account | 4621 | 32.984698 | 3.436369 | 5.629638 |
| Target10, clear account | 9013 | 64.334794 | 6.702444 | 10.980292 |
| Target10, same side | rejected | — | — | below target after heat |

The first row exactly reproduces the recorded sizing, not its historical full selection context. The third is a counterfactual, not a fill or realized profit. Rejected cases must count in future opportunity-level evaluation. At 18:02 observed account free collateral was 51.37 USDT; a slot being free does not imply funds for 65 USDT. At most one large position may fit.

## Release gates

Run baseline / candidate offline CI. Independently audit all MARKET/LIMIT and replacement paths, side-heat, contract metadata, reservation and current history preservation. Freeze candidate and obtain chronological paired evidence with identical candidates and pricing/fill assumptions, skip accounting, commissions, funding, adverse spread/slippage, drawdown and occupancy. Evaluate untouched holdout, not the four already closed PAPER positions. No positive profitability result or release is claimed. Keep runtime flag false until independently reviewed evidence supports activation. Rollback after any eventual activation: set flag false for new nominations, do not resize or close an existing position, do not reset ledger.

Independent offline review: 5/5 focused tests, plus 1,000 seeded synthetic
invariant cases (484 accepted / 516 rejected; no tested cap violations). One
open release blocker: the new policy marker remains in active sizing but the
closed-history execution audit allowlist does not yet carry it. Add durable
closed-trade and paired-decision attribution and test it before any activation.
The pilot is deliberately non-activatable via the normal runtime profile.

## 21 December follow-up: attribution and passive observation

The terminal and canceled LIMIT receipts retain the policy marker; baseline
learning excludes marked records, while actual account reporting remains
inclusive. V178 selected TARGET10 sizing does not become a baseline-selected
arm; exit comparisons retain attribution and exclude it from baseline metrics.

A chronological admission-local replay of five actually completed PAPER trades
reproduced all five baseline contract sizes exactly (SOL 13, LTC 188, APT 2310,
ORDI 744, LINK 210). Closed net: baseline +3.84 USDT. TARGET10 rejected the four
winners and sized LINK at 409 contracts (modeled target 27.96, stressed loss
6.19); conditional same-fill/exit scaled net -5.8056 USDT. This is not a full
portfolio backtest: competing admissions and alternate fills are unknown;
historical exchange volume bounds are assumed nonbinding. A wider 371-pair
archive lacks the exact sizing context; no positive profitability evidence.

The authoritative runtime keeps the primary flag false. Passive observation
computes an alternate size on a copy of each actually admitted v168 plan using
the pre-placement portfolio and records the decision without changing the
order, ranking, balance, or SL/TP. Strict same-path settlement is reported
separately with unknown/uncomparable outcomes excluded; no promotion evidence,
no automated policy switch, and no claim of simulated alternate executions.
