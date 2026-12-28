# Profit Lock / Runner research-only alternatives (PR163)
Base 44e5c701ccd771151e233661fb3551161794ab28. No imports of trading lifecycle,
no native changes, no automatic exit, no runtime scheduling, no market API,
no publication of raw histories. Default CLI OFF reads no file:
```sh
python -B -m research.profit_lock_research
python -B -m research.profit_lock_research --research --input /private/immutable_history_projection.json
python -B -m unittest -v research.test_profit_lock_research
```
Research input: each row has trade {id,symbol,side,opened_ts,entry,initial_stop,
tp,runner:true,tp1_enabled:false,tick?,modeled_costs{entry_fee_rate,
entry_slip_rate,exit_fee_rate,exit_slip_rate,spread_cost_rate,
funding_reserve_rate,known_funding_debit_r}}, bars (closed M1 with t in UTC
seconds, o,h,l,c and optional received_ms), tick_witness {symbol,tick,
trend_tick_valid:true,observed_ms,source_ref,source_blob}, asof_ms.
Source refs/blob SHA are externally verified against immutable GitHub state;
the module requires the explicit witness shape, symbol, observation timestamp,
valid tick and exact stop/target grid. It never infers tick from decimal places,
fallback .001, price or spread. A newer observed tick cannot authorize an
earlier proposal. A different, nonpositive, bool, nonfinite or unknown tick
causes UNKNOWN/no proposals. No write/rounding of any real position.

## Predeclared chart models (not optimized)
All arms start with the frozen original SL, common 24h horizon after actual
fill, full closed M1 path only, no partial exits and no new filters. Omit
the partial entry minute explicitly **only if the entire observed minute cannot touch the initial SL, original TP or +1R arm threshold**; otherwise ordering is UNKNOWN and there is no continued modeled path. Reject missing/conflicting post-fill
bars; resample full M5/M15 from M1, causal closed prefix only. Any stop
update activates after its bar; old stop/gap takes precedence and no favorable
exit-bar wick is credited. Runner TP is not an automatic exit under these
hypothetical arms, and same-bar target/stop order is UNKNOWN. Models assume
historical closed bars known at their close if no receipt time; this is a proxy,
not proof of native quote arrival. Execution, fee settlement and funding for
alternative exits unavailable, so Net R / PF / MDD remain UNKNOWN.

Fixed baseline is a research version of the native DNA modeled cost floor:
BE at +1R, fixed lock +0.4 price-R beyond explicit modeled costs at +1.5R,
round favorable on a verified grid, use current close and one-tick room,
never loosen. Native adaptive trigger and SuperTrend/retention are **not**
reconstructed from unavailable records; compare actual native ledger separately.
Rates/funding reserve must be explicitly supplied, no default. Entry-time
known accrued funding may be zero only if supported; frozen reserve is model
cost, not settled future funding. No exact native behavior claim.

- FIXED: BE/fixed floor only.
- STRUCTURAL_ATR: BE then confirmed post-fill 2+2 M5/M15 pivot with max(tick,
  0.25 ATR14) buffer, strict unbreached subsequent bars; no fixed +0.4 lock.
- STRUCTURAL_AFTER_FIXED: fixed floor must actually be installable or already installed, then same structural ATR, tighter only. The other post-fixed arms share this guard; threshold alone is insufficient.
- M15_TRAILING: fixed then last 3 complete M15 extremes, 0.25 ATR14.
- DYNAMIC_ATR: fixed then closed M5 ATR14 behind mark, signed efficiency
  >=.6 =>2 ATR, <=.3=>1 ATR, else1.5 ATR (proxy regimes).
- TREND_STRENGTH: fixed then M5 extrema last8/3/5 respectively by same ER,
  0.25 ATR14 buffer.
- MOMENTUM_WEAKENING: fixed then tighten at 3 consecutive opposite closed M5
  moves, last3 M5 extrema +0.25 ATR buffer; never auto-close.
- AFTER_NATIVE_TP: fixed until original native TP reached by a closed bar,
  then candidate lock of .6 gross peak-R plus modeled cost floor and
  confirmed structural pivot; no retroactive exit from TP bar.
- CAUSAL_SWING_MINMAX: fixed then confirmed post-fill M5/M15 pivot, one tick
  buffer rather than ATR. Every adjustment monotonic, cost-floor and quote-room
  check; missing required data means no change.

Report n/coverage, chart proxy terminal/censored and gross-R only.
MFE capture = positive gross exit / pre-exit favorable peak; giveback =
peak minus gross exit. Earlier than fixed and subsequent original TP touch
within common path are descriptive premature-exit/Runner-miss proxies,
not missed actual profit. Return to loss after +1R is gross proxy. Actual
settled paper ledger remains separate. Deduplicate exact trade identity and exclude conflicting or missing identities. Report a separate matched complete-horizon terminal cohort and deltas versus fixed; unmatched per-arm totals are coverage only. Compare only a matched complete
cohort; uncertainty does not justify changing production. No automatic promotion.
