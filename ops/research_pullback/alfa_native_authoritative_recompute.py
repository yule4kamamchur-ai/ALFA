"""OFF-only authoritative native premonetary trial adapter.
No network, writes, placement, fills or live book inputs. The caller must use an
independently verified isolated checkout at the immutable ALFA source build and
an authenticated as-of candidate/book/quote source lookup keyed only by ID/time.
Different builds or missing native state fail closed. An arbitrary callback's
trial vector is never consumed. Keep the legacy research wrapper out of PAPER.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib, json, math, os, sys
from pathlib import Path
from alfa_native_abcd_prospective import IDENTITY, identity, equal, clock, number, NATIVE_V2_POLICY

PINNED_ENGINE_BLOBS=dict([["mexc_portfolio_intelligence.py","794c23b607e71de7200d9047e46a396ed0d8b329"],["alfa_primary_liquidation.py","67d304cb5fe28fb616ba948c9b6c3284461683a0"],["mexc_opportunity.py","07ae9ddc368c7a7e6f53c03816bb4cf80d8999c0"],["mexc_risk_v172.py","6002fd5aa79af682b781d5517568e8ec8d48686f"],["mexc_asset_dna_v171.py","b06c2f5090cf28ca0ac330cb740cfc2e9daf708c"],["mexc_equity_v165.py","7ac18a534cc87bc05792e74669f151016ff115fa"],["mexc_rehabilitation_v180.py","3a17e7bdb47f5e61611e0247c81d21e545e18d81"],["mexc_universe_v1718.py","a2b49c91334044eb828b772209065893de626026"],["alfa_target10_shadow.py","5d2e16988434ea8f2d3bfcb47b2c993012822e93"],["mexc_multi_scanner.py","788fe7734cb8b6d39ea6f5fe7b4ec89957daaf85"],["alfa_paper_entry_guards_cat_a.py","283bf2cbe51cdde5e68b612d8d2732d866d34d39"],["mexc_profit_v168.py","da7680ff41c4c548648d160a7be0d983a897f5a3"]])
ENV_KEYS=("ALFA_PAPER_TARGET10","BZU_SIDE_HEAT","BZU_SIDE_HEAT_STEPS",
          "BZU_V171_ASSET_DNA","BZU_V171_STRICT_RISK","BZU_V180_REHABILITATION")
KNOWN_REFUSALS=frozenset(("ALFA_PRIMARY_LIQUIDATION_RISK","V168_CONTRACT_LEVERAGE",
    "V168_MARGIN","V168_SYMBOL_BUSY","V168_ACTIVE_RISK_BUSY","V168_STOP_TOO_TIGHT",
    "V172_RISK_OVER_15","V168_RISK_OVER_5","V171_NET_TP_LT_8","V168_NET_TP_LT_7",
    "V171_FULL_RISK_UNAVAILABLE","V173_SIDE_HEAT_CAP","BELOW_MIN_RISK_BUDGET",
    "BELOW_MIN_NOTIONAL","BELOW_MIN_CONTRACTS","BELOW_MIN_ALLOCATED_RISK",
    "V180_EXACT_QUANTITY_UNAVAILABLE"))
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def git_blob(path):
    p=path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(p)).encode()+b"\0"+p).hexdigest()

def pinned_engine(engine):
    """File integrity only, not a substitute for independent whole-build provenance."""
    try:
        root=Path(engine.__file__).resolve().parent
        if Path(engine.__file__).resolve()!=root/"mexc_profit_v168.py":return False
        if not all(git_blob(root/p)==h for p,h in PINNED_ENGINE_BLOBS.items()):return False
        for p in PINNED_ENGINE_BLOBS:
            mod=sys.modules.get(Path(p).stem)
            if mod is not None and Path(mod.__file__).resolve()!=root/p:return False
        return Path(engine._size_at_leverage.__code__.co_filename).resolve()==root/"mexc_profit_v168.py"
    except Exception:return False

def _recompute_trials(native,candidate,book,decision_ts):
    """Use the exact native selection function for EVERY leverage. Native
    primary_final=False skips the final TP/RR monetary gates, not the reference,
    native geometry, funding/collateral/slot, tier, or liquidation checks.
    Explicitly require the otherwise optional frozen native origin, native cost
    completeness, primary mode, and MARKET-only scope. Native reinvocation is
    OFF on independent copies, never inside the production scanner/observer.
    """
    try:
        if (candidate["order_type"]!="MARKET" or native.candidate_v2.enabled() or
            not native._primary_budget_enabled() or native._primary_target_origin_reason(candidate,required=True) is not None or
            not native._primary_native_cost_known(candidate) or book["_v168_asof"]!=decision_ts):
            return None
        # _size_at_leverage(primary_final=False) still invokes native liquidation
        # proof because the frozen native-origin field is present.
        maximum=candidate["contract_spec"]["maxLeverage"]
        if not number(maximum) or maximum<1:return None
        limit=min(10,math.floor(maximum))
        trials=[]; safe=[]
        for L in range(1,limit+1):
            c,b=deepcopy(candidate),deepcopy(book)
            c.pop("alpha_execution_reason",None)
            z=native._size_at_leverage(c,b,research=False,primary_final=False,selected_leverage=L)
            if z is None:
                reason=c.get("alpha_execution_reason")
                if reason not in KNOWN_REFUSALS:return None
                trials.append(dict(leverage=L,status="KNOWN_REJECT",contracts=None,reason=reason))
                continue
            if type(z) is not dict or z["primary_leverage_policy"]!=NATIVE_V2_POLICY or type(z["v168_leverage"]) is not int or z["v168_leverage"]!=L or not number(z["contracts"]) or z["contracts"]<=0:
                return None
            proof=z["primary_liquidation_proof"];w=z["primary_leverage_witness"]
            if (proof.get("status")!="CONSERVATIVE_TIER_STRESS_PASS_PAPER" or
                w.get("verified_ts")!=decision_ts or w.get("selected_leverage")!=L or
                not equal(w["quantity"]["contracts"],z["contracts"])):
                return None
            trials.append(dict(leverage=L,status="SAFE_NATIVE",contracts=z["contracts"],reason=None))
            safe.append((z["contracts"],-L,z))
        if not safe:return None
        best=max(safe,key=lambda x:x[:2])[2]
        return trials,best
    except Exception:return None

def _identity_bound(c,n):
    # Same normalized candidate, route and native geometry; quote clocks and
    # decision clock are checked separately. Source's actual native-origin
    # freeze is checked again by the native engine itself.
    fields=dict(symbol="symbol",event_id="signal_event_key",signal_id="signal_id",route="v167_route",schema="model_schema",
                side="side",order_type="order_type",entry="entry",stop="stop",tp="tp")
    return all(c[k]==n.get(fields[k]) for k in IDENTITY) and c["origin"]==n.get("primary_target_origin") and c["quote_ts"]==n.get("quote_ts") and c["signal_known_ts"]==n.get("signal_known_ts")

def _receipt_matches(native,c,source,trials,best):
    n=source["native_candidate"]; q=source["quote"]; b=deepcopy(source["book"]); f=c["funded"]; now=c["decision_ts"]
    cap=native.budget(b,primary=True); used,nom,margin=native.reservations(b,now);slot=native.risk_slots(b,now,cap)
    snap=dict(cash=cap["deposit_usdt"],funded_balance=cap["balance_usdt"],funded_equity=cap["equity_usdt"],
              portfolio_risk_cap=cap["risk_usd"],notional_cap=cap["notional_usd"],reserved_margin=margin,
              reserved_risk=used,reserved_notional=nom,used_slots=slot["unprotected_count"])
    if slot["free_slots"]<=0 or not all(equal(f[k],v) for k,v in snap.items()):return None
    # Require exact selected native quantity and actual original funded receipt;
    # don't substitute a smaller quantity (or a different leverage) to rescue B.
    selected=dict(contracts=best["contracts"],step=best["contract_step"],contract_size=best["contract_size"],
                  qty=best["primary_leverage_witness"]["quantity"]["qty"],leverage=best["v168_leverage"],
                  planned_loss=best["portfolio_reserved_risk_usd"],net_tp=best["v168_net_tp_usd"],
                  reserved_new_margin=best["v168_reserved_margin_usd"],funding_reserve=best["v168_funding_reserve_rate"])
    if not all(equal(f[k],v) for k,v in selected.items()) or type(f["leverage"]) is not int:return None
    costs=dict(entry_fee=n.get("entry_fee_rate",n.get("fee_rate")),exit_fee=n.get("exit_fee_rate",n.get("fee_rate")),
               entry_slip=n.get("entry_slip_rate",n.get("slippage_rate")),exit_slip=n.get("exit_slip_rate",n.get("slippage_rate")),
               spread=n.get("spread_cost_rate"),funding_rate=n.get("funding_rate"),tick=n["tick"])
    spec=n["contract_spec"]
    costs.update(contract_min=spec["minVol"],contract_max=spec["maxVol"],contract_leverage_max=spec["maxLeverage"])
    fund=native.funding_rate_reserve(n)
    costs.update(funding_reserve=fund,loss_cost_per_unit=native.price_cost(n,n["stop"],fund),gain_cost_per_unit=native.price_cost(n,n["tp"],fund))
    if not all(equal(f[k],v) for k,v in costs.items()):return None
    if f["asof"]!=now or f["phase"]!="ACTUAL_FINAL" or f["cost_provenance"]!="NATIVE_STRESSED_COST" or f["funding_provenance"]!="NATIVE_STRESSED_RESERVE":return None
    if n.get("bid")!=q["bid"] or n.get("ask")!=q["ask"] or q["symbol"]!=c["symbol"] or q["exchange_ts"]!=c["quote_ts"]:
        return None
    # Return the unbound raw liquidation proof; native selection produced the
    # bound proof, which must match the same raw verifier and exact selection.
    z=best["primary_leverage_witness"]["quantity"]; L=best["v168_leverage"]
    reason,proof=native.liquidation.verify(n,z,L,now,native.price_cost,fund,primary_leverage_cap=10)
    if reason or proof is None:return None
    if canonical(native._bind_leverage_proof(proof,n,z,L,now))!=canonical(best["primary_liquidation_proof"]):return None
    return dict(candidate_id=c["candidate_id"],decision_ts=now,funded=deepcopy(f),policy=NATIVE_V2_POLICY,
                quote=deepcopy(q),liquidation_metadata=deepcopy(n["liquidation_metadata"]),
                liquidation_mark=deepcopy(n["liquidation_mark"]),liquidation_proof=proof,trials=trials)

def make_native_verifier(authenticated_source, *, build_sha):
    """Return lookup(candidate_id,ts) -> recomputed proof or None.
    Source lookup must independently verify candidate, book, market receipts and
    relevant environment at that exact decision before this function sees them.
    Allowed source schemas are actual native premonetary or OFF fixed-geometry
    reprice; the latter is not a native traded order. A source does not supply
    any trial vector; all premonetary L outcomes are computed from native code.
    """
    try:
        import mexc_profit_v168 as native
        engine_ok=pinned_engine(native)
    except Exception:
        native=None; engine_ok=False
    def verify(candidate_id,decision_ts):
        try:
            if not engine_ok or not callable(authenticated_source):return None
            source=authenticated_source(candidate_id,decision_ts)
            if type(source) is not dict or set(source)!={"build_sha","scope","normalized","native_candidate","book","quote","native_env"}:
                return None
            if source["build_sha"]!=build_sha or source["scope"] not in ("ACTUAL_NATIVE_PREMONETARY","OFF_NATIVE_FIXED_GEOMETRY_REPRICE"):
                return None
            if source["native_env"]!={k:os.getenv(k) for k in ENV_KEYS}:return None
            c=source["normalized"]; n=source["native_candidate"]
            if not identity(c) or c["candidate_id"]!=candidate_id or c["decision_ts"]!=decision_ts or not clock(decision_ts) or not _identity_bound(c,n):return None
            result=_recompute_trials(native,n,source["book"],decision_ts)
            if result is None:return None
            return _receipt_matches(native,c,source,*result)
        except Exception:return None
    return verify


def observe_native_authenticated_pullback(initial,followup,*,verify_source=None,verify_funded=None,authenticated_native_source=None,build_sha=None):
    """Only current-funded production-evidence research entry point. No raw
    caller-supplied trials accepted; absent source or exact engine => UNKNOWN.
    This is still OFF, emits no placement, execution or realized P&L.
    """
    from alfa_native_funded_reprice import observe_native_pullback_current_funded_v2
    if type(build_sha) is not str or len(build_sha)!=40 or any(ch not in "0123456789abcdef" for ch in build_sha) or not callable(authenticated_native_source):
        return observe_native_pullback_current_funded_v2(initial,followup,verify_source=verify_source,verify_funded=verify_funded)
    verifier=make_native_verifier(authenticated_native_source,build_sha=build_sha)
    return observe_native_pullback_current_funded_v2(initial,followup,verify_source=verify_source,verify_funded=verify_funded,verify_native_v2=verifier)
