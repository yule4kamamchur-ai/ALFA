# ATLAS exit-protection audit (research only) — 30 Dec 2026
Base ALFA `b21469280e87d771608753b3581450ed3e55ee00`. Frozen native source `86b5bc7486fec24c897dd4d3ee392f7c330e419b`, 30 Dec 09:13:49 Kyiv. No runtime, portfolio, flags, live orders, entry or exit policy changed. This study does not authorize activation.

## Native observations, not counterfactual trades
All eight ledger closures in the current 500-USDT evaluation epoch were inspected. HF evaluation comprises five BOT closures admitted since PR207. Two MANUAL closures and one older pre-HF stop are separate. Source manifest of 29 immutable ordinary state snapshots is in `atlas_day_native_exit.mjs` (10 Dec28 samples, 19 Dec29–30 samples); all requested complete M1 interior intervals present, zero conflicting bars. Exact ledger `peak_r` and net outcomes retained. Interior M1 MFE/MAE bounds exclude the partial opening bar and exit bar: extrema may have occurred outside these bounds. Native peak-net capture is net realized / runner's stored modeled peak net; not executable liquidation proof. Postexit first passage uses a fixed 240-minute horizon, first fully closed M1 bars, original stop first on same-bar tie; no postcutoff bars.

| Native actual HF case | Entry route | Close | Peak gross R | MAE interior lower bound R | Net R / USDT | Gross MFE capture | Postexit observed |
|---|---|---|---:|---:|---|---:|---|
| ETH SHORT 1548.68 | MARKET FVG | BE_STOP 03:43 | 1.4139 | .7286 | +.0894 / +.52 | 12.38% | 240/240; original SL 1566.44 first at 07:16 Kyiv, no TP |
| NEAR LONG 2.245 | LIMIT FVG | PL 02:55 | 2.9048 | .1429 | +2.0279 / +10.90 | 72.13% | Already reached original TP; postexit max2.619R, lower than prior peak; 4h close −.0952R gross |
| NEAR LONG 2.253 | MARKET OB | PL 08:25 | 2.3600 | .7000 | +1.6434 / +10.44 | 72.03% | Already reached original TP; 48m only, max extra .06R above exit; last 1.4R gross, 4h censored |
| NEAR LONG 2.318 | LIMIT FVG | STOP 05:20 | .8043 | .9348 | −1.0553 / −4.90 | n/a | 233m observed, SL first, no TP |
| LINK LONG 7.502 | LIMIT OB | STOP 20:01 | .4605 | .9868 | −1.1771 / −7.16 | n/a | 239 complete bars cover 240m horizon excluding partial exit minute; SL first |

HF closed total +9.80 USDT, n5 (WR 60%, PF 21.86/12.06=1.813); one BE protected against later initial stop chart scenario, not proof of exact counterfactual fill. BE trigger threshold observed +1R, all five native adaptive PL activation receipts 1.5R. Both PL exits were after initial structural TP; native retention target=70%, stored peak modeled net14.6113/13.9871, actual net10.90/10.44 (capture 74.60%,74.64%). Peak giveback ≈3.71/3.55 USDT modeled, not proven realizable. First PL case reverted below entry at 4h close; second remains censored. No basis for a premature exit claim.

All native five HF cases TRANSITION, ATR percentiles ETH72.9167, NEAR FVG65.625/86.4583, NEAR OB100, LINK87.5. Admission-time BTC receipts (exact source identity observed previously): ETH WITH; both NEAR FVG and LINK AGAINST; NEAR OB NEUTRAL. Tiny cells, no comparison by ATR or BTC possible.
Earlier non-HF NEAR SHORT STOP (−6) interior peak .5R / MAE lower .8077R, first postexit SL; APT MANUAL −2.93, peak .4821/MAE .625R; ORDI MANUAL +1.16, peak .5135/MAE .0270R; both manual cases TIMEOUT first passage 240m, no initial TP/SL. Excluded from protective-exit efficacy.

## Historical fixed-cohort proxy, not native route backtest
Run `python research/atlas_day_exit_proxy.py JUN_AUG.zip SEP_NOV.zip FUNDING.zip` in isolated research Python. Data SHA256:
- Jun–Aug: `07601991f3ae61f876bb8940ee0cd55692f11c5dd0e753e03aa3ac8de66dbd05`
- Sep–Nov: `96422f4d31f7e0b0a89ec606e8a564333ec8f6c3f618a3e3b31c7859af62fa07`
- Funding: `7d6955aebb9d28ec66bf1d3aa05980c8f5bfe54e53940e2128c853f9500bde8c`

183 days 13 Binance UM series (incl BTC), all 78 partitions each TF manifest SHA matched; M1=3,425,760, M15=228,384, H1=57,096; 72 funding partitions 7,136 settlements, one missing settlement excluded via full-window availability. Exact prior two-flow event generator from `9debdfb99ae9f9f95e4cc4a2319e220d1c789bab`, no signal tuning or entry geometry changes. Candidate identity dedup by t,symbol,side. 12h fixed outcome horizon / chronological Jun–Aug train, Sep–Oct validation, Nov reused pseudo-OOS (previously seen by project; not untouched external holdout), 12h purge. Same candidates for all exit arms at each cost sensitivity. Different cost level may change admissible cohort, so compare only within each cost. Entry economics original min gross RR1.70/cost<=.12R, netTP>=10, netRR<=5, risk 4.5 target/7.5 cap. No verified MEXC BBO, trade flow, order lifecycle, exact tick or liquidation fill in historical Binance; not equivalent to 9 native routes.
Proxy fallback thresholds BE1.0R/PL1.5R, lock +0.4R net; fixed 60% modeled peak-net posttarget retention. Native adaptive H1 trigger (1–1.5R), SuperTrend bands, exact M5 structure and dynamic runner 50–70% are **not** reproduced. No claims of native equivalence. Old stop checked first; adverse open gaps modeled, only later candle triggers can update stop, no retrospective intrabar fill. No favorable funding credit at ambiguous entry/exit boundary, funding settles with actual historical rate × preceding close. Roundtrip cost 12bps base/16bps stress; lock includes additional 4bps execution stress + 6bps reserve. Continuous prices (tick unavailable). Three alternatives frozen before first outputs: BE1.25, PL1.75, both. Same-baseline-admitted matched results and chronological 2-slot portfolio proxy (risk<=15, symbol exclusive, 1h cooldown and nominal capacity, margin NOT fully verified) separately in output.
## Matched geometry outcomes (USD, realized MDD only)

| Costs | Arm | n | Net USDT | Δ vs protected base | WR | PF | EV R | MDD USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
|12bp|Fixed SL/TP (reference)|422|−538.34|n/a|—|.6352|—|543.45|
|12bp|Protected fallback base|422|−445.81|0|43.13%|.6556|−.20052|446.02|
|12bp|BE1.25|422|−485.13|−39.32|38.63%|.6496|−.22132|485.34|
|12bp|PL1.75|422|−401.49|+44.32|43.13%|.6899|−.18153|401.70|
|12bp|BE1.25+PL1.75|422|−440.81|+5.00|38.63%|.6816|−.20232|441.02|
|16bp|Fixed SL/TP (reference)|232|−330.04|n/a|33.19%|.5803|−.27401|339.80|
|16bp|Protected fallback base|232|−249.35|0|43.53%|.6396|−.20138|249.46|
|16bp|BE1.25|232|−235.80|+13.55|40.52%|.6739|−.19419|235.91|
|16bp|PL1.75|232|−258.12|−8.78|43.53%|.6269|−.20909|260.97|
|16bp|BE1.25+PL1.75|232|−244.57|+4.78|40.52%|.6618|−.20190|247.42|

At 12bp current proxy protection vs fixed SL/TP: +92.54 USDT; 43 modeled loss→nonloss, 73 profitable comparator reduced; 16bp +80.69, 24 loss→nonloss, 31 profitable comparator reduced. These are modeled path comparisons not actual avoided losses. 12bp PL1.75 train +18.08, validation +26.24, November n42 Δ0; November net −108.09 PF.2844 identical to baseline. 16bp PL1.75 train +3.28, validation −12.05, November n23 Δ0. 2,000 seeded weekly block resamples, sorted identity and week keys: PL1.75 vs baseline EV difference 95% interval 12bp [−.04238,+.28978] USDT (27 weeks); 16bp [−.10114,+.01976] USDT (26 weeks), both include zero. BE alternative costs sign flips too. No stable positive effect and all PF<1.
No optimization or promotion. **NO-GO for changing BE/PL; retain current PAPER policy.** Actual evidence one BE and two runner closes supports caution, not statistical proof. Native data gaps prevent parity with historical proxy. For future evaluation collect exact 20–30 native closes and longer causal closure follow-through.

## Verification
Historical script exact full archive run exit0; 924 prefix checks via `--self-test`; six direct path fixtures (long/short SL-first, adverse open gap and next-bar BE), every partition checksum and chronology validated. Native `node research/atlas_day_native_exit.mjs --self-test` 3/3 (same-bar conservative, boundary, conflict, future guard). Results from connector-loaded public immutable source snapshots, no raw state or private archives added. Native data loading can use exact manifest offline. Full detailed stratification by model route, side, BTC *proxy*, causal regime proxy, train-only ATR tertiles and calendar month produced by historical script; exploratory subgroup only, no threshold decisions.
