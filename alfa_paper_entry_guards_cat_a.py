"""ALFA Category A — Integrated safe PAPER entry-quality guards (V2).

Scope:
  - Entry quality, net RR reconciliation & cost provenance ONLY.
  - Wired directly into mexc_profit_v168.admit_ranked() and admit_market_replacement()
    so both MARKET and LIMIT entries are gated before any order/position is created.
  - Does NOT modify SL/TP/BE, Profit Lock, Runner, partial closes, approved risks,
    slot-release rules, quiet hours (00:00-07:00 Europe/Kyiv), Shadow books, or HELIUM.
  - Relative OPPOSED guard is kept as a separate opt-in toggle (default OFF).

Pure Python 3.11+ standard library. Zero look-ahead.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

VERSION = "ALFA_CAT_A_ENTRY_GUARDS_V2"
APPROVED_MIN_NET_RR = 1.93
COST_COMPONENT_KEYS = (
    "entry_fee_rate",
    "exit_fee_rate",
    "entry_slip_rate",
    "exit_slip_rate",
    "spread_cost_rate",
    "funding_rate",
)


@dataclass(frozen=True)
class CatAGuardConfig:
    enable_freshness_and_geometry: bool = True
    enable_net_rr_reconciliation: bool = True
    enable_htf_neutral_guard: bool = True
    enable_break_only_transition_guard: bool = True
    enable_exhausted_impulse_guard: bool = True
    # Separate opt-in switch: weaker historical contribution than the 3 core guards
    enable_relative_opposed_guard: bool = False
    min_net_rr: float | None = APPROVED_MIN_NET_RR
    max_local_move_atr: float = 2.50
    max_quote_age_ms: int = 120_000
    fallback_rt_cost_frac: float = 0.0013
    strict_no_cost_fallback: bool = False


def guards_enabled() -> bool:
    return os.getenv("ALFA_PAPER_CAT_A_GUARDS", "").strip().lower() == "true"


def config_from_env() -> CatAGuardConfig:
    rel_raw = os.getenv("ALFA_CAT_A_RELATIVE_OPPOSED", "false").strip().lower()
    rel_on = rel_raw in ("1", "true", "yes", "on")
    rr_raw = os.getenv("ALFA_CAT_A_MIN_NET_RR", "").strip()
    try:
        min_rr = float(rr_raw) if rr_raw else APPROVED_MIN_NET_RR
        if not math.isfinite(min_rr) or min_rr <= 0:
            min_rr = APPROVED_MIN_NET_RR
    except ValueError:
        min_rr = APPROVED_MIN_NET_RR
    return CatAGuardConfig(
        enable_relative_opposed_guard=rel_on,
        min_net_rr=min_rr,
    )


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _resolve_order_type(candidate: Mapping[str, Any]) -> str:
    raw = (
        candidate.get("order_type")
        or candidate.get("entry_type")
        or candidate.get("execution_type")
        or candidate.get("phase")
        or ""
    )
    txt = str(raw).upper()
    if "LIMIT" in txt:
        return "LIMIT"
    if "MARKET" in txt:
        return "MARKET"
    return "UNKNOWN"


def compute_net_rr(
    candidate: Mapping[str, Any],
    *,
    fallback_rt_cost_frac: float = 0.0013,
    strict_no_fallback: bool = False,
) -> dict[str, Any]:
    """Compute true net RR vs displayed gross RR with strict cost provenance.

    Rules:
      - Missing/non-finite/negative cost components are NEVER silently treated as 0.0.
      - ``OBSERVED_SOURCE_COST`` is emitted ONLY when ALL 6 components are explicitly
        observed (or ``round_trip_cost_bps`` is provided with ``cost_complete=True``).
      - Incomplete cost data is tagged ``ESTIMATE_UNCONFIRMED`` (when conservative
        fallback is applied) or ``UNKNOWN`` (when ``strict_no_fallback=True``).
    """
    entry = _num(candidate.get("entry"))
    stop = _num(candidate.get("initial_stop") if candidate.get("initial_stop") is not None else candidate.get("stop"))
    tp = _num(candidate.get("tp"))
    side = candidate.get("side")
    if side not in (-1, 1) or entry is None or stop is None or tp is None or entry <= 0:
        return {"valid": False, "reason": "INVALID_GEOMETRY"}

    sl_dist = side * (entry - stop)
    tp_dist = side * (tp - entry)
    if sl_dist <= 0 or tp_dist <= 0:
        return {"valid": False, "reason": "INVALID_GEOMETRY"}

    sl_frac = sl_dist / entry
    tp_frac = tp_dist / entry
    gross_rr = tp_frac / sl_frac

    cost_components: dict[str, float | str] = {}
    missing_components: list[str] = []
    cost_complete = False
    cost_frac: float | None = None
    cost_source = "UNKNOWN"

    cm = candidate.get("cost_model")
    if isinstance(cm, Mapping):
        obs_sum = 0.0
        for key in COST_COMPONENT_KEYS:
            val = _num(cm.get(key))
            if val is None or (key != "funding_rate" and val < 0):
                cost_components[key] = "UNKNOWN"
                missing_components.append(key)
            else:
                v = abs(val) if key == "funding_rate" else val
                cost_components[key] = round(v, 8)
                obs_sum += v
        if not missing_components:
            cost_frac = obs_sum
            modeled = candidate.get("cost_source") == "NATIVE_PLAN_ESTIMATE"
            cost_complete = not modeled
            cost_source = "NATIVE_PLAN_ESTIMATE" if modeled else "OBSERVED_SOURCE_COST"
        else:
            # Conservative: NEVER assume missing components are 0.0 to inflate net RR.
            if strict_no_fallback:
                cost_frac = None
                cost_source = "UNKNOWN"
            else:
                per_missing = fallback_rt_cost_frac / len(COST_COMPONENT_KEYS)
                cost_frac = obs_sum + max(len(missing_components) * per_missing, fallback_rt_cost_frac if obs_sum == 0.0 else 0.0)
                cost_source = "ESTIMATE_UNCONFIRMED"
    else:
        obs_bps = _num(candidate.get("round_trip_cost_bps"))
        explicit_complete = bool(candidate.get("cost_complete")) and str(candidate.get("cost_source") or "") == "OBSERVED_SOURCE_COST"
        if obs_bps is not None and obs_bps >= 0 and explicit_complete:
            cost_frac = obs_bps / 10_000.0
            cost_complete = True
            cost_source = "OBSERVED_SOURCE_COST"
            for key in COST_COMPONENT_KEYS:
                cost_components[key] = "BUNDLED_COMPLETE"
        elif obs_bps is not None and obs_bps >= 0:
            missing_components = list(COST_COMPONENT_KEYS)
            for key in COST_COMPONENT_KEYS:
                cost_components[key] = "UNKNOWN"
            if strict_no_fallback:
                cost_frac = None
                cost_source = "UNKNOWN"
            else:
                # Use the worse (higher) of reported bps and conservative fallback
                cost_frac = max(obs_bps / 10_000.0, fallback_rt_cost_frac)
                cost_source = "ESTIMATE_UNCONFIRMED"
        else:
            missing_components = list(COST_COMPONENT_KEYS)
            for key in COST_COMPONENT_KEYS:
                cost_components[key] = "UNKNOWN"
            if strict_no_fallback:
                cost_frac = None
                cost_source = "UNKNOWN"
            else:
                cost_frac = fallback_rt_cost_frac
                cost_source = "ESTIMATE_UNCONFIRMED"

    net_rr_from_geom: float | None = None
    if cost_frac is not None:
        denom = sl_frac + cost_frac
        if denom > 0:
            net_rr_from_geom = (tp_frac - cost_frac) / denom

    planned_net_tp = _num(candidate.get("planned_net_tp_usd") if candidate.get("planned_net_tp_usd") is not None else candidate.get("net_tp_usd"))
    planned_loss = _num(candidate.get("planned_loss_usd"))
    net_rr_usd: float | None = None
    if planned_net_tp is not None and planned_loss is not None and planned_loss > 0:
        net_rr_usd = planned_net_tp / planned_loss

    # Anti-inflation: if both geometry-based net_rr and USD-based net_rr are available,
    # never allow an artificially inflated value to override the stricter (lower) figure.
    if net_rr_usd is not None and net_rr_from_geom is not None:
        effective_net_rr = min(net_rr_usd, net_rr_from_geom)
    elif net_rr_usd is not None:
        effective_net_rr = net_rr_usd
    else:
        effective_net_rr = net_rr_from_geom

    return {
        "valid": True,
        "gross_rr": round(gross_rr, 4),
        "net_rr_raw": effective_net_rr,
        "net_rr": round(effective_net_rr, 4) if effective_net_rr is not None else None,
        "net_rr_geom": round(net_rr_from_geom, 4) if net_rr_from_geom is not None else None,
        "net_rr_usd": round(net_rr_usd, 4) if net_rr_usd is not None else None,
        "rr_gap": round(gross_rr - effective_net_rr, 4) if effective_net_rr is not None else None,
        "cost_frac": round(cost_frac, 6) if cost_frac is not None else None,
        "cost_source": cost_source,
        "cost_complete": cost_complete,
        "missing_cost_components": missing_components,
        "cost_components": cost_components,
    }


def evaluate_entry_cat_a(
    candidate: Mapping[str, Any],
    *,
    now_ts: int | None = None,
    cfg: CatAGuardConfig | None = None,
) -> dict[str, Any]:
    """Evaluate a single MARKET or LIMIT entry candidate against Category A guards.

    Returns dict with ``allowed`` (bool), ``primary_reason`` (str | None),
    ``triggered_guards`` (list[str]), ``rr_audit`` (dict), ``order_type`` (str),
    and ``volume_status`` (str). Does NOT alter SL, TP, BE, risk, or exit logic.
    """
    c = cfg or CatAGuardConfig()
    ctx = candidate.get("context") or candidate.get("v178_context") or {}
    alt = ctx.get("alt_trend_v1") or {}
    triggered: list[str] = []
    order_type = _resolve_order_type(candidate)

    # Volume data honesty tag (never fabricate volume confirmation or Footprint)
    trade_cnt = _num(candidate.get("trade_count") if candidate.get("trade_count") is not None else ctx.get("trade_count"))
    exec_size = _num(candidate.get("executable_size") if candidate.get("executable_size") is not None else ctx.get("executable_size"))
    if trade_cnt is not None and trade_cnt > 0 and exec_size is not None and exec_size > 0:
        vol_status = "OBSERVED_VOLUME_AND_SIZE"
    elif trade_cnt is not None and trade_cnt > 0:
        vol_status = "OBSERVED_TRADE_COUNT_NO_EXEC_SIZE"
    else:
        vol_status = "VOLUME_DATA_UNAVAILABLE"

    # 1. Data freshness & geometry
    rr_audit = compute_net_rr(
        candidate,
        fallback_rt_cost_frac=c.fallback_rt_cost_frac,
        strict_no_fallback=c.strict_no_cost_fallback,
    )
    if c.enable_freshness_and_geometry:
        if not rr_audit.get("valid"):
            triggered.append("CAT_A_INVALID_GEOMETRY")
        quote_ts = candidate.get("quote_ts") if candidate.get("quote_ts") is not None else candidate.get("v168_checked_quote_ts")
        if now_ts is not None and isinstance(quote_ts, (int, float)) and not isinstance(quote_ts, bool):
            if int(now_ts) - int(quote_ts) > c.max_quote_age_ms:
                triggered.append("CAT_A_STALE_QUOTE")

    # 2. Net RR reconciliation (aligned with approved min_net_rr = 1.93)
    if c.enable_net_rr_reconciliation and rr_audit.get("valid"):
        net_rr = _num(rr_audit.get("net_rr_raw"))
        if net_rr is None:
            triggered.append("CAT_A_NET_RR_UNKNOWN")
        elif c.min_net_rr is not None and net_rr < c.min_net_rr:
            triggered.append("CAT_A_LOW_NET_RR")

    # 3. HTF neutral/uncertain guard (e.g. LTC SHORT h1_side=0 & m15_side=0)
    h1_side = alt.get("h1_side")
    m15_side = alt.get("m15_side")
    if c.enable_htf_neutral_guard:
        if h1_side == 0 and m15_side == 0:
            triggered.append("CAT_A_HTF_NEUTRAL_BOTH_ZERO")

    # 4. BREAK_ONLY in TRANSITION/FLAT guard (e.g. LTC SHORT)
    htf_state = str(ctx.get("htf_state") or "").upper()
    confirmation = str(alt.get("confirmation") or "").upper()
    if c.enable_break_only_transition_guard:
        if htf_state in ("TRANSITION", "FLAT") and confirmation == "BREAK_ONLY":
            triggered.append("CAT_A_BREAK_ONLY_IN_TRANSITION")

    # 5. Exhausted impulse guard
    move_atr = _num(ctx.get("local_move_atr"))
    if move_atr is not None and move_atr < 0:
        move_atr = None
    if c.enable_exhausted_impulse_guard and move_atr is not None:
        if move_atr >= c.max_local_move_atr:
            triggered.append("CAT_A_EXHAUSTED_IMPULSE")

    # 6. Separate opt-in toggle: Relative OPPOSED + unconfirmed in TRANSITION/FLAT
    relative = str(ctx.get("relative") or "").upper()
    if c.enable_relative_opposed_guard:
        if htf_state in ("TRANSITION", "FLAT") and relative == "OPPOSED" and confirmation in ("", "NONE"):
            triggered.append("CAT_A_RELATIVE_OPPOSED_UNCONFIRMED")

    return {
        "version": VERSION,
        "allowed": len(triggered) == 0,
        "primary_reason": triggered[0] if triggered else None,
        "triggered_guards": triggered,
        "order_type": order_type,
        "min_net_rr": c.min_net_rr,
        "relative_opposed_enabled": c.enable_relative_opposed_guard,
        "rr_audit": rr_audit,
        "volume_status": vol_status,
        "atr_status": "KNOWN" if move_atr is not None else "UNKNOWN",
        "local_move_atr": move_atr,
        "exit_logic_modified": False,
        "risk_rules_modified": False,
    }


def evaluate_ablation(
    episodes: Sequence[Mapping[str, Any]],
    *,
    cfg: CatAGuardConfig | None = None,
) -> dict[str, Any]:
    """Measure each Category A guard standalone, core combined (no rel_opposed), and full combined."""
    c = cfg or CatAGuardConfig()

    def _stats(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        vals = [_num(r.get("net_r")) for r in rows]
        vals = [v for v in vals if v is not None]
        n = len(vals)
        if not n:
            return {"n": 0, "net_r": 0.0, "wr_pct": None, "pf": None}
        wins = [v for v in vals if v > 0]
        losses = [v for v in vals if v <= 0]
        gw, gl = sum(wins), abs(sum(losses))
        return {
            "n": n,
            "net_r": round(sum(vals), 4),
            "wr_pct": round(100.0 * len(wins) / n, 2),
            "pf": round(gw / gl, 4) if gl > 0 else (None if gw == 0 else float("inf")),
        }

    baseline = _stats(episodes)
    all_off = CatAGuardConfig(
        enable_freshness_and_geometry=False,
        enable_net_rr_reconciliation=False,
        enable_htf_neutral_guard=False,
        enable_break_only_transition_guard=False,
        enable_exhausted_impulse_guard=False,
        enable_relative_opposed_guard=False,
        min_net_rr=c.min_net_rr,
        max_local_move_atr=c.max_local_move_atr,
        max_quote_age_ms=c.max_quote_age_ms,
        fallback_rt_cost_frac=c.fallback_rt_cost_frac,
        strict_no_cost_fallback=c.strict_no_cost_fallback,
    )

    guard_fields = (
        "enable_freshness_and_geometry",
        "enable_net_rr_reconciliation",
        "enable_htf_neutral_guard",
        "enable_break_only_transition_guard",
        "enable_exhausted_impulse_guard",
        "enable_relative_opposed_guard",
    )
    per_guard: dict[str, Any] = {}
    for gf in guard_fields:
        single_cfg = CatAGuardConfig(**{**all_off.__dict__, gf: True})
        kept = [ep for ep in episodes if evaluate_entry_cat_a(ep, cfg=single_cfg)["allowed"]]
        blocked = [ep for ep in episodes if not evaluate_entry_cat_a(ep, cfg=single_cfg)["allowed"]]
        ks = _stats(kept)
        bs = _stats(blocked)
        per_guard[gf] = {
            "kept": ks,
            "blocked": bs,
            "delta_net_r": round(ks["net_r"] - baseline["net_r"], 4),
        }

    core_cfg = CatAGuardConfig(**{**c.__dict__, "enable_relative_opposed_guard": False})
    full_cfg = CatAGuardConfig(**{**c.__dict__, "enable_relative_opposed_guard": True})
    core_kept = [ep for ep in episodes if evaluate_entry_cat_a(ep, cfg=core_cfg)["allowed"]]
    full_kept = [ep for ep in episodes if evaluate_entry_cat_a(ep, cfg=full_cfg)["allowed"]]
    return {
        "version": VERSION,
        "min_net_rr": c.min_net_rr,
        "baseline": baseline,
        "per_guard": per_guard,
        "combined_core_without_relative_opposed": _stats(core_kept),
        "combined_with_relative_opposed": _stats(full_kept),
    }
