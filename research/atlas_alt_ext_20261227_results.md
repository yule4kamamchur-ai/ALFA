# ALT target retrospective: frozen aggregate results

**UNKNOWN — no production GO. ALTERNATIVE_EXT remains blocked.**

237/237 immutable public snapshots; no missing inputs. See methodology and exact input manifest. These are selected displayed options, not a paired or representative sample.

Raw displayed origins: {'ALTERNATIVE_BASE': 87, 'ALTERNATIVE_EXT': 61}. Earliest exact geometry dedup: {'ALTERNATIVE_BASE': 72, 'ALTERNATIVE_EXT': 54}. Gross RR ≥2: {'ALTERNATIVE_BASE': 59, 'ALTERNATIVE_EXT': 54}. Invalid gross 13. Exclusions: {'ALTERNATIVE_BASE|blocked_memory_retest': 6, 'ALTERNATIVE_EXT|blocked_memory_retest': 3}.
Native exact eligible-pool observations: {'ALTERNATIVE_BASE': 5, 'NATIVE_BASE': 589}; unique: {'ALTERNATIVE_BASE': 5, 'NATIVE_BASE': 571}.

| Symbol | snapshots | distinct closed M1 | conflicts | valid ALT geometry variants |
|---|---:|---:|---:|---:|
| APT_USDT | 237 | 4805 | 0 | 4 |
| AVAX_USDT | 35 | 765 | 0 | 0 |
| BNB_USDT | 35 | 764 | 1 | 0 |
| DOGE_USDT | 35 | 765 | 0 | 0 |
| ETH_USDT | 35 | 765 | 0 | 0 |
| LINK_USDT | 237 | 4805 | 0 | 26 |
| LTC_USDT | 237 | 4805 | 0 | 12 |
| NEAR_USDT | 237 | 4805 | 0 | 13 |
| ORDI_USDT | 237 | 4805 | 0 | 18 |
| SOL_USDT | 237 | 4805 | 0 | 32 |
| SUI_USDT | 237 | 4805 | 0 | 8 |
| XRP_USDT | 35 | 765 | 0 | 0 |

All counts refer to chart models. WR/PF/Net R/MDD only on known terminal model rows; no actual execution or funding settlement. Risk-cap upper bound assumes fractional quantity and is not executable sizing. Timeout is model mark at last observed closed M1.

## all_geometry

| Origin | Order | TP floor USDT | hours | N | fill | fill unknown | terminal | TP | SL | TIME | no fill | unknown outcome | WR % | PF | model net R | model MDD R | reserve-stress R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ALTERNATIVE_BASE | MARKET | — | 4 | 20 | 20 | 0 | 19 | 1 | 2 | 16 | 0 | 1 | 52.632 | 1.623 | 2.904 | 2.154 | 1.086 |
| ALTERNATIVE_BASE | MARKET | — | 6 | 20 | 20 | 0 | 18 | 1 | 3 | 14 | 0 | 2 | 61.111 | 1.402 | 2.136 | 2.154 | 0.387 |
| ALTERNATIVE_BASE | MARKET | — | 8 | 20 | 20 | 0 | 19 | 2 | 6 | 11 | 0 | 1 | 63.158 | 1.555 | 3.772 | 3.229 | 1.950 |
| ALTERNATIVE_BASE | MARKET | — | 12 | 20 | 20 | 0 | 19 | 4 | 7 | 8 | 0 | 1 | 57.895 | 1.868 | 7.014 | 3.229 | 5.191 |
| ALTERNATIVE_BASE | LIMIT | — | 4 | 39 | 4 | 1 | 4 | 0 | 0 | 4 | 34 | 1 | 75.000 | 3.507 | 0.850 | 0.339 | 0.551 |
| ALTERNATIVE_BASE | LIMIT | — | 6 | 39 | 4 | 1 | 4 | 0 | 0 | 4 | 34 | 1 | 75.000 | 2.197 | 0.804 | 0.672 | 0.505 |
| ALTERNATIVE_BASE | LIMIT | — | 8 | 39 | 4 | 1 | 4 | 0 | 1 | 3 | 34 | 1 | 75.000 | 1.925 | 0.998 | 1.079 | 0.699 |
| ALTERNATIVE_BASE | LIMIT | — | 12 | 39 | 4 | 1 | 4 | 0 | 1 | 3 | 34 | 1 | 50.000 | 0.558 | -0.513 | 1.162 | -0.812 |
| ALTERNATIVE_EXT | MARKET | — | 4 | 27 | 27 | 0 | 27 | 0 | 6 | 21 | 0 | 0 | 40.741 | 0.297 | -5.725 | 6.882 | -7.530 |
| ALTERNATIVE_EXT | MARKET | — | 6 | 27 | 27 | 0 | 27 | 0 | 8 | 19 | 0 | 0 | 44.444 | 0.421 | -6.024 | 8.443 | -7.830 |
| ALTERNATIVE_EXT | MARKET | — | 8 | 27 | 27 | 0 | 27 | 0 | 8 | 19 | 0 | 0 | 48.148 | 0.233 | -8.678 | 9.511 | -10.483 |
| ALTERNATIVE_EXT | MARKET | — | 12 | 27 | 27 | 0 | 27 | 0 | 9 | 18 | 0 | 0 | 25.926 | 0.176 | -11.563 | 11.563 | -13.368 |
| ALTERNATIVE_EXT | LIMIT | — | 4 | 27 | 6 | 1 | 6 | 0 | 1 | 5 | 20 | 1 | 83.333 | 2.018 | 1.053 | 1.034 | 0.665 |
| ALTERNATIVE_EXT | LIMIT | — | 6 | 27 | 6 | 1 | 6 | 0 | 1 | 5 | 20 | 1 | 66.667 | 1.486 | 0.513 | 1.034 | 0.126 |
| ALTERNATIVE_EXT | LIMIT | — | 8 | 27 | 6 | 1 | 6 | 0 | 1 | 5 | 20 | 1 | 33.333 | 0.495 | -0.959 | 1.311 | -1.346 |
| ALTERNATIVE_EXT | LIMIT | — | 12 | 27 | 6 | 1 | 6 | 0 | 1 | 5 | 20 | 1 | 50.000 | 1.027 | 0.044 | 1.630 | -0.343 |

## risk_cap_upper_bound

| Origin | Order | TP floor USDT | hours | N | fill | fill unknown | terminal | TP | SL | TIME | no fill | unknown outcome | WR % | PF | model net R | model MDD R | reserve-stress R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ALTERNATIVE_BASE | MARKET | 10 | 4 | 20 | 20 | 0 | 19 | 1 | 2 | 16 | 0 | 1 | 52.632 | 1.623 | 2.904 | 2.154 | 1.086 |
| ALTERNATIVE_BASE | MARKET | 10 | 6 | 20 | 20 | 0 | 18 | 1 | 3 | 14 | 0 | 2 | 61.111 | 1.402 | 2.136 | 2.154 | 0.387 |
| ALTERNATIVE_BASE | MARKET | 10 | 8 | 20 | 20 | 0 | 19 | 2 | 6 | 11 | 0 | 1 | 63.158 | 1.555 | 3.772 | 3.229 | 1.950 |
| ALTERNATIVE_BASE | MARKET | 10 | 12 | 20 | 20 | 0 | 19 | 4 | 7 | 8 | 0 | 1 | 57.895 | 1.868 | 7.014 | 3.229 | 5.191 |
| ALTERNATIVE_BASE | MARKET | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 10 | 4 | 39 | 4 | 1 | 4 | 0 | 0 | 4 | 34 | 1 | 75.000 | 3.507 | 0.850 | 0.339 | 0.551 |
| ALTERNATIVE_BASE | LIMIT | 10 | 6 | 39 | 4 | 1 | 4 | 0 | 0 | 4 | 34 | 1 | 75.000 | 2.197 | 0.804 | 0.672 | 0.505 |
| ALTERNATIVE_BASE | LIMIT | 10 | 8 | 39 | 4 | 1 | 4 | 0 | 1 | 3 | 34 | 1 | 75.000 | 1.925 | 0.998 | 1.079 | 0.699 |
| ALTERNATIVE_BASE | LIMIT | 10 | 12 | 39 | 4 | 1 | 4 | 0 | 1 | 3 | 34 | 1 | 50.000 | 0.558 | -0.513 | 1.162 | -0.812 |
| ALTERNATIVE_BASE | LIMIT | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 4 | 24 | 24 | 0 | 24 | 0 | 6 | 18 | 0 | 0 | 41.667 | 0.293 | -5.080 | 5.923 | -6.535 |
| ALTERNATIVE_EXT | MARKET | 10 | 6 | 24 | 24 | 0 | 24 | 0 | 6 | 18 | 0 | 0 | 45.833 | 0.492 | -4.203 | 6.307 | -5.658 |
| ALTERNATIVE_EXT | MARKET | 10 | 8 | 24 | 24 | 0 | 24 | 0 | 6 | 18 | 0 | 0 | 54.167 | 0.307 | -5.953 | 6.785 | -7.407 |
| ALTERNATIVE_EXT | MARKET | 10 | 12 | 24 | 24 | 0 | 24 | 0 | 6 | 18 | 0 | 0 | 29.167 | 0.228 | -8.362 | 8.362 | -9.817 |
| ALTERNATIVE_EXT | MARKET | 20 | 4 | 23 | 23 | 0 | 23 | 0 | 6 | 17 | 0 | 0 | 43.478 | 0.298 | -4.956 | 5.799 | -6.375 |
| ALTERNATIVE_EXT | MARKET | 20 | 6 | 23 | 23 | 0 | 23 | 0 | 6 | 17 | 0 | 0 | 47.826 | 0.498 | -4.100 | 6.205 | -5.519 |
| ALTERNATIVE_EXT | MARKET | 20 | 8 | 23 | 23 | 0 | 23 | 0 | 6 | 17 | 0 | 0 | 52.174 | 0.297 | -6.035 | 6.867 | -7.453 |
| ALTERNATIVE_EXT | MARKET | 20 | 12 | 23 | 23 | 0 | 23 | 0 | 6 | 17 | 0 | 0 | 30.435 | 0.234 | -8.108 | 8.108 | -9.527 |
| ALTERNATIVE_EXT | LIMIT | 10 | 4 | 25 | 6 | 1 | 6 | 0 | 1 | 5 | 18 | 1 | 83.333 | 2.018 | 1.053 | 1.034 | 0.665 |
| ALTERNATIVE_EXT | LIMIT | 10 | 6 | 25 | 6 | 1 | 6 | 0 | 1 | 5 | 18 | 1 | 66.667 | 1.486 | 0.513 | 1.034 | 0.126 |
| ALTERNATIVE_EXT | LIMIT | 10 | 8 | 25 | 6 | 1 | 6 | 0 | 1 | 5 | 18 | 1 | 33.333 | 0.495 | -0.959 | 1.311 | -1.346 |
| ALTERNATIVE_EXT | LIMIT | 10 | 12 | 25 | 6 | 1 | 6 | 0 | 1 | 5 | 18 | 1 | 50.000 | 1.027 | 0.044 | 1.630 | -0.343 |
| ALTERNATIVE_EXT | LIMIT | 20 | 4 | 22 | 5 | 0 | 5 | 0 | 0 | 5 | 17 | 0 | 100.000 | UNKNOWN | 2.087 | 0.000 | 1.777 |
| ALTERNATIVE_EXT | LIMIT | 20 | 6 | 22 | 5 | 0 | 5 | 0 | 0 | 5 | 17 | 0 | 80.000 | 70.692 | 1.547 | 0.022 | 1.237 |
| ALTERNATIVE_EXT | LIMIT | 20 | 8 | 22 | 5 | 0 | 5 | 0 | 0 | 5 | 17 | 0 | 40.000 | 1.087 | 0.075 | 0.586 | -0.234 |
| ALTERNATIVE_EXT | LIMIT | 20 | 12 | 22 | 5 | 0 | 5 | 0 | 0 | 5 | 17 | 0 | 60.000 | 2.811 | 1.078 | 0.596 | 0.769 |

## displayed_preliminary_tp

| Origin | Order | TP floor USDT | hours | N | fill | fill unknown | terminal | TP | SL | TIME | no fill | unknown outcome | WR % | PF | model net R | model MDD R | reserve-stress R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ALTERNATIVE_BASE | MARKET | 10 | 4 | 4 | 4 | 0 | 3 | 0 | 0 | 3 | 0 | 1 | 66.667 | 3.253 | 1.052 | 0.467 | 0.826 |
| ALTERNATIVE_BASE | MARKET | 10 | 6 | 4 | 4 | 0 | 3 | 0 | 1 | 2 | 0 | 1 | 33.333 | 0.465 | -0.746 | 1.097 | -0.972 |
| ALTERNATIVE_BASE | MARKET | 10 | 8 | 4 | 4 | 0 | 3 | 0 | 1 | 2 | 0 | 1 | 33.333 | 0.689 | -0.439 | 1.097 | -0.666 |
| ALTERNATIVE_BASE | MARKET | 10 | 12 | 4 | 4 | 0 | 3 | 0 | 1 | 2 | 0 | 1 | 33.333 | 1.316 | 0.523 | 1.097 | 0.297 |
| ALTERNATIVE_BASE | MARKET | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 10 | 4 | 13 | 2 | 0 | 2 | 0 | 0 | 2 | 11 | 0 | 50.000 | 1.503 | 0.170 | 0.339 | 0.035 |
| ALTERNATIVE_BASE | LIMIT | 10 | 6 | 13 | 2 | 0 | 2 | 0 | 0 | 2 | 11 | 0 | 50.000 | 0.485 | -0.346 | 0.672 | -0.481 |
| ALTERNATIVE_BASE | LIMIT | 10 | 8 | 13 | 2 | 0 | 2 | 0 | 1 | 1 | 11 | 0 | 50.000 | 0.366 | -0.685 | 1.079 | -0.820 |
| ALTERNATIVE_BASE | LIMIT | 10 | 12 | 13 | 2 | 0 | 2 | 0 | 1 | 1 | 11 | 0 | 50.000 | 0.547 | -0.489 | 1.079 | -0.624 |
| ALTERNATIVE_BASE | LIMIT | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

## entry_source_liquidation_preview

| Origin | Order | TP floor USDT | hours | N | fill | fill unknown | terminal | TP | SL | TIME | no fill | unknown outcome | WR % | PF | model net R | model MDD R | reserve-stress R |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| ALTERNATIVE_BASE | MARKET | 10 | 4 | 3 | 3 | 0 | 2 | 0 | 0 | 2 | 0 | 1 | 50.000 | 1.462 | 0.216 | 0.467 | 0.069 |
| ALTERNATIVE_BASE | MARKET | 10 | 6 | 3 | 3 | 0 | 2 | 0 | 0 | 2 | 0 | 1 | 50.000 | 2.182 | 0.351 | 0.297 | 0.204 |
| ALTERNATIVE_BASE | MARKET | 10 | 8 | 3 | 3 | 0 | 2 | 0 | 0 | 2 | 0 | 1 | 50.000 | 3.082 | 0.657 | 0.316 | 0.510 |
| ALTERNATIVE_BASE | MARKET | 10 | 12 | 3 | 3 | 0 | 2 | 0 | 0 | 2 | 0 | 1 | 50.000 | 3.887 | 1.620 | 0.561 | 1.472 |
| ALTERNATIVE_BASE | MARKET | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | MARKET | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 10 | 4 | 10 | 1 | 0 | 1 | 0 | 0 | 1 | 9 | 0 | 100.000 | UNKNOWN | 0.509 | 0.000 | 0.453 |
| ALTERNATIVE_BASE | LIMIT | 10 | 6 | 10 | 1 | 0 | 1 | 0 | 0 | 1 | 9 | 0 | 100.000 | UNKNOWN | 0.326 | 0.000 | 0.269 |
| ALTERNATIVE_BASE | LIMIT | 10 | 8 | 10 | 1 | 0 | 1 | 0 | 0 | 1 | 9 | 0 | 100.000 | UNKNOWN | 0.395 | 0.000 | 0.338 |
| ALTERNATIVE_BASE | LIMIT | 10 | 12 | 10 | 1 | 0 | 1 | 0 | 0 | 1 | 9 | 0 | 100.000 | UNKNOWN | 0.590 | 0.000 | 0.533 |
| ALTERNATIVE_BASE | LIMIT | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_BASE | LIMIT | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 10 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | MARKET | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 10 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
| ALTERNATIVE_EXT | LIMIT | 20 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |

Actual PAPER P&L/WR/PF/MDD, exact funding settlement, executable size/portfolio admission and target-source-proven EXT outcomes are UNKNOWN.

## Exact eligible-pool receipts (separate population)

Five distinct archived ALTERNATIVE_BASE native receipts, all LIMIT and all
`UNVERIFIED_FINAL_OR_PREVIEW` with final gate `NOT_EVALUATED`. Their reported
preview net TP is 11.670–13.733 USDT on modeled reserve risk 7.491–7.497 USDT;
outcomes ALFA_ALT_TREND_COUNTER_UNCONFIRMED (1) and ADMISSION_UNAVAILABLE (4).
No ALTERNATIVE_EXT native receipt and no verified final ALT admission is
observed. These receipts are not merged into the display cohort or counted as
actual positions. Full independent replay agrees with the archived report hash.
