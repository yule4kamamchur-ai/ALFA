"""ALFA TARGET10 Adaptive Planner — final experimental planning, calibration & Shadow adapter.

Design invariants:
  - Strictly pure Python 3.11+ standard library; zero paid services.
  - NEVER modifies main, primary PAPER, SL/TP/BE, approved risk rules, partial closes,
    existing Shadow A/B/C books, or HELIUM V3 packages.
  - NEVER mechanically increases leverage to force +10 USDT net TP.
  - NEVER moves SL or TP artificially to satisfy target metrics.
  - Keeps historical, synthetic, and live prospective results strictly separated.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

VERSION = "TARGET10_ADAPTIVE_FINAL_V1"
INITIAL_BALANCE_USDT = 100.0
MIN_TARGET10_NET_TP_USDT = 10.0
MIN_TARGET10_NET_RR = 1.93
DEFAULT_MAINT_MARGIN_RATE = 0.005  # conservative 0.5% futures MMR estimate


@dataclass(frozen=True)
class ModelConfig:
    name: str
    min_net_tp_usd: float
    min_net_rr: float
    max_margin_usd: float
    max_leverage: float
    max_notional_usd: float
    max_planned_risk_usd: float
    max_slots: int
    quality_gate: bool = False
    require_positive_ev: bool = False
    research_only: bool = False
    impulse_min_atr: float = 0.5
    impulse_max_atr: float = 2.0
    min_local_er: float = 0.45
    max_stop_atr: float = 6.5
    reject_opposed_relative: bool = True
    reject_break_only_neutral_htf: bool = True


MODEL_CONFIGS: dict[str, ModelConfig] = {
    "A_CONTROL": ModelConfig(
        name="A_CONTROL",
        min_net_tp_usd=0.0,
        min_net_rr=0.0,
        max_margin_usd=65.0,
        max_leverage=5.0,
        max_notional_usd=325.0,
        max_planned_risk_usd=7.5,
        max_slots=2,
        quality_gate=False,
        require_positive_ev=False,
        research_only=False,
    ),
    "B_TARGET10_ADAPTIVE": ModelConfig(
        name="B_TARGET10_ADAPTIVE",
        min_net_tp_usd=10.0,
        min_net_rr=1.93,
        max_margin_usd=65.0,
        max_leverage=5.0,
        max_notional_usd=325.0,
        max_planned_risk_usd=7.5,
        max_slots=2,
        quality_gate=False,
        require_positive_ev=False,
        research_only=False,
    ),
    "C_TARGET10_ADAPTIVE_SELECT": ModelConfig(
        name="C_TARGET10_ADAPTIVE_SELECT",
        min_net_tp_usd=10.0,
        min_net_rr=1.93,
        max_margin_usd=65.0,
        max_leverage=5.0,
        max_notional_usd=325.0,
        max_planned_risk_usd=7.5,
        max_slots=2,
        quality_gate=True,
        require_positive_ev=True,
        research_only=False,
    ),
    "D_SELECT_X10": ModelConfig(
        name="D_SELECT_X10",
        min_net_tp_usd=20.0,
        min_net_rr=1.93,
        max_margin_usd=50.0,
        max_leverage=10.0,
        max_notional_usd=500.0,
        max_planned_risk_usd=10.0,
        max_slots=1,
        quality_gate=True,
        require_positive_ev=True,
        research_only=True,
    ),
}


def _finite_pos(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    return f


def _finite_num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def extract_cost_rates(
    signal: Mapping[str, Any],
    *,
    extra_cost_per_side: float = 0.0,
) -> dict[str, float]:
    """Extract conservative round-trip cost components (never drops missing fees to 0 silently)."""
    fee_in = _finite_num(signal.get("entry_fee_rate"))
    fee_out = _finite_num(signal.get("exit_fee_rate"))
    base_fee = _finite_num(signal.get("fee_rate"))
    if fee_in is None:
        fee_in = base_fee if base_fee is not None else 0.0002
    if fee_out is None:
        fee_out = base_fee if base_fee is not None else 0.0002

    slip_in = _finite_num(signal.get("entry_slip_rate"))
    slip_out = _finite_num(signal.get("exit_slip_rate"))
    base_slip = _finite_num(signal.get("slippage_rate"))
    if slip_in is None:
        slip_in = base_slip if base_slip is not None else 0.0001
    if slip_out is None:
        slip_out = base_slip if base_slip is not None else 0.0001

    spread = max(0.0, _finite_num(signal.get("spread_cost_rate")) or 0.0005)
    funding = abs(_finite_num(signal.get("funding_rate")) or 0.0)
    funding_reserve = max(funding, 0.0002)

    round_trip_rate = (
        fee_in
        + fee_out
        + slip_in
        + slip_out
        + spread
        + funding_reserve
        + 2.0 * max(0.0, float(extra_cost_per_side))
    )
    return {
        "entry_fee_rate": fee_in,
        "exit_fee_rate": fee_out,
        "entry_slip_rate": slip_in,
        "exit_slip_rate": slip_out,
        "spread_cost_rate": spread,
        "funding_reserve_rate": funding_reserve,
        "extra_cost_per_side": max(0.0, float(extra_cost_per_side)),
        "round_trip_rate": round_trip_rate,
    }


def liquidation_distance_pct(side: int, entry: float, leverage: float, mmr: float = DEFAULT_MAINT_MARGIN_RATE) -> float:
    """Isolated-margin approximate liquidation distance (% from entry)."""
    if side not in (-1, 1) or entry <= 0 or leverage <= 0:
        return 0.0
    # Isolated approx: loss absorbs (1/lev - mmr) of notional.
    dist = max(0.0, (1.0 / leverage) - mmr)
    return dist * 100.0


def evaluate_entry_quality(signal: Mapping[str, Any], cfg: ModelConfig) -> tuple[bool, list[str]]:
    """Strict non-mutating entry-quality gate targeting weak setups like LTC 22.12 and SUI 22.12."""
    if not cfg.quality_gate:
        return True, []
    reasons: list[str] = []
    ctx = signal.get("context") or signal.get("v178_context") or {}
    if not isinstance(ctx, Mapping):
        ctx = {}

    side = signal.get("side")
    move_atr = _finite_num(ctx.get("local_move_atr"))
    if move_atr is None or move_atr <= 0:
        reasons.append("UNKNOWN_ATR")
    elif not (cfg.impulse_min_atr <= move_atr < cfg.impulse_max_atr):
        reasons.append("EXHAUSTED_OR_FLAT_IMPULSE_ATR")

    local_er = _finite_num(ctx.get("local_er"))
    if local_er is not None and local_er < cfg.min_local_er:
        reasons.append("LOW_LOCAL_ER")

    rel = str(ctx.get("relative") or "").upper()
    if cfg.reject_opposed_relative and rel == "OPPOSED":
        reasons.append("OPPOSED_RELATIVE")

    feat = signal.get("v1685_features") or {}
    stop_atr = _finite_num(feat.get("stop_atr")) if isinstance(feat, Mapping) else None
    if stop_atr is not None and stop_atr > cfg.max_stop_atr:
        reasons.append("WIDE_STOP_ATR")

    # Reject neutral HTF + BREAK_ONLY unconfirmed pullback entries (exact LTC SHORT signature)
    if cfg.reject_break_only_neutral_htf:
        alt = ctx.get("alt_trend_v1") or {}
        if isinstance(alt, Mapping):
            conf = str(alt.get("confirmation") or "").upper()
            h1_s = alt.get("h1_side")
            m15_s = alt.get("m15_side")
            if conf == "BREAK_ONLY" and h1_s == 0 and m15_s == 0:
                reasons.append("UNCONFIRMED_BREAK_ONLY_NEUTRAL_HTF")
        local_side = ctx.get("local_side")
        htf = str(ctx.get("htf_state") or "").upper()
        if side in (-1, 1) and local_side == -side and htf == "TRANSITION":
            reasons.append("COUNTER_LOCAL_IN_TRANSITION")

    return len(reasons) == 0, reasons


def _sigmoid(x: float) -> float:
    if x >= 30.0:
        return 1.0 - 1e-13
    if x <= -30.0:
        return 1e-13
    return 1.0 / (1.0 + math.exp(-x))


def extract_features(signal: Mapping[str, Any]) -> list[float]:
    """Fixed, causal feature vector available strictly BEFORE entry placement."""
    ctx = signal.get("context") or signal.get("v178_context") or {}
    if not isinstance(ctx, Mapping):
        ctx = {}
    side = 1.0 if signal.get("side") == 1 else -1.0
    local_side = _finite_num(ctx.get("local_side")) or 0.0
    local_er = _finite_num(ctx.get("local_er"))
    local_er = local_er if local_er is not None else 0.5
    move_atr = _finite_num(ctx.get("local_move_atr"))
    in_band = 1.0 if (move_atr is not None and 0.5 <= move_atr < 2.0) else 0.0
    is_short = 1.0 if side == -1.0 else 0.0
    aligned = 1.0 if local_side == side else (-1.0 if local_side == -side else 0.0)
    rel = str(ctx.get("relative") or "").upper()
    rel_opposed = 1.0 if rel == "OPPOSED" else 0.0
    btc_p = _finite_num(ctx.get("btc_pressure")) or 0.0
    return [1.0, is_short, in_band, local_er, aligned, rel_opposed, btc_p]


@dataclass
class CalibratedTPModel:
    """Pure-stdlib L2-regularized logistic regression for P(TP hit / net win before SL)."""

    weights: list[float] = field(default_factory=lambda: [0.0] * 7)
    trained_n: int = 0

    def predict_proba(self, signal: Mapping[str, Any]) -> float:
        feats = extract_features(signal)
        z = sum(w * x for w, x in zip(self.weights, feats))
        return max(0.02, min(0.98, _sigmoid(z)))

    def fit(self, samples: Sequence[tuple[Mapping[str, Any], int]], *, lr: float = 0.08, l2: float = 0.5, epochs: int = 350) -> None:
        if not samples:
            return
        n = len(samples)
        X = [extract_features(s) for s, _ in samples]
        y = [1 if int(lbl) > 0 else 0 for _, lbl in samples]
        d = len(X[0])
        w = [0.0] * d
        for _ in range(epochs):
            grad = [0.0] * d
            for xi, yi in zip(X, y):
                p = _sigmoid(sum(wj * xj for wj, xj in zip(w, xi)))
                err = p - yi
                for j in range(d):
                    grad[j] += err * xi[j]
            for j in range(d):
                reg = 0.0 if j == 0 else (l2 * w[j])
                w[j] -= lr * (grad[j] + reg) / n
        self.weights = w
        self.trained_n = n

    def evaluate(self, samples: Sequence[tuple[Mapping[str, Any], int]]) -> dict[str, Any]:
        if not samples:
            return {"n": 0, "brier": None, "log_loss": None, "mean_pred": None, "actual_rate": None}
        sq_err = 0.0
        ll = 0.0
        preds = []
        actuals = []
        for s, lbl in samples:
            yi = 1.0 if int(lbl) > 0 else 0.0
            pi = self.predict_proba(s)
            sq_err += (pi - yi) ** 2
            ll += -(yi * math.log(pi) + (1.0 - yi) * math.log(1.0 - pi))
            preds.append(pi)
            actuals.append(yi)
        n = len(samples)
        return {
            "n": n,
            "brier": round(sq_err / n, 4),
            "log_loss": round(ll / n, 4),
            "mean_pred": round(sum(preds) / n, 4),
            "actual_rate": round(sum(actuals) / n, 4),
        }


def recommend_order_type(signal: Mapping[str, Any]) -> str:
    """Suggest execution order type based on impulse extension (never changes SL/TP)."""
    ctx = signal.get("context") or signal.get("v178_context") or {}
    move_atr = _finite_num(ctx.get("local_move_atr")) if isinstance(ctx, Mapping) else None
    orig = str(signal.get("order_type") or signal.get("original_order_type") or "MARKET").upper()
    if move_atr is not None and 0.5 <= move_atr < 1.2:
        return "DYNAMIC_LIMIT" if orig == "LIMIT" else "MARKET"
    if move_atr is not None and 1.2 <= move_atr < 2.0:
        return "DYNAMIC_LIMIT"
    return orig if orig in ("MARKET", "LIMIT", "DYNAMIC_LIMIT") else "MARKET"


def evaluate_trade_plan(
    signal: Mapping[str, Any],
    cfg: ModelConfig,
    *,
    available_balance_usdt: float = INITIAL_BALANCE_USDT,
    open_slots: int = 0,
    tp_model: CalibratedTPModel | None = None,
    extra_cost_per_side: float = 0.0,
) -> dict[str, Any]:
    """Compute a complete, non-mutating trade plan & accept/reject decision for one signal."""
    entry = _finite_pos(signal.get("entry"))
    stop = _finite_pos(signal.get("initial_stop") or signal.get("stop"))
    tp = _finite_pos(signal.get("tp"))
    side = signal.get("side")

    base_out: dict[str, Any] = {
        "version": VERSION,
        "model": cfg.name,
        "research_only": cfg.research_only,
        "symbol": signal.get("symbol"),
        "side": side,
        "recommended_order_type": recommend_order_type(signal),
        "accepted": False,
        "reasons": [],
    }
    if open_slots >= cfg.max_slots:
        base_out["reasons"].append("SLOTS_FULL")
        return base_out
    if side not in (-1, 1) or entry is None or stop is None or tp is None:
        base_out["reasons"].append("INVALID_GEOMETRY")
        return base_out

    sl_dist = side * (entry - stop)
    tp_dist = side * (tp - entry)
    if sl_dist <= 0 or tp_dist <= 0:
        base_out["reasons"].append("INVALID_GEOMETRY")
        return base_out

    costs = extract_cost_rates(signal, extra_cost_per_side=extra_cost_per_side)
    rt_rate = costs["round_trip_rate"]
    sl_frac = sl_dist / entry
    tp_frac = tp_dist / entry
    gross_rr = tp_frac / sl_frac

    # Risk-bounded notional WITHOUT mechanically increasing leverage to chase +10 USDT.
    eff_max_margin = min(cfg.max_margin_usd, max(0.0, available_balance_usdt))
    notional_by_risk = cfg.max_planned_risk_usd / (sl_frac + rt_rate)
    notional_by_cap = min(cfg.max_notional_usd, eff_max_margin * cfg.max_leverage)
    notional = min(notional_by_risk, notional_by_cap)

    if notional <= 0 or eff_max_margin <= 0:
        base_out["reasons"].append("INSUFFICIENT_MARGIN")
        return base_out

    # Use minimum leverage required up to cfg.max_leverage (never increase mechanically beyond cap).
    leverage = min(cfg.max_leverage, max(1.0, notional / eff_max_margin))
    margin_usd = notional / leverage
    cost_usd = notional * rt_rate
    planned_loss_usd = notional * sl_frac + cost_usd
    net_tp_usd = notional * tp_frac - cost_usd
    net_rr = (net_tp_usd / planned_loss_usd) if planned_loss_usd > 0 else 0.0

    liq_dist_pct = liquidation_distance_pct(side, entry, leverage)
    sl_dist_pct = sl_frac * 100.0
    liq_safe = liq_dist_pct > 2.0 * sl_dist_pct

    p_win = tp_model.predict_proba(signal) if tp_model is not None else None
    ev_usd = None
    if p_win is not None:
        ev_usd = p_win * net_tp_usd - (1.0 - p_win) * planned_loss_usd

    reasons: list[str] = []
    if margin_usd > cfg.max_margin_usd + 1e-6:
        reasons.append("MARGIN_EXCEEDED")
    if leverage > cfg.max_leverage + 1e-6:
        reasons.append("LEVERAGE_EXCEEDED")
    if planned_loss_usd > cfg.max_planned_risk_usd + 1e-4:
        reasons.append("RISK_EXCEEDED")
    if not liq_safe:
        reasons.append("LIQUIDATION_TOO_CLOSE")
    if net_tp_usd < cfg.min_net_tp_usd - 1e-6:
        reasons.append("NET_TP_BELOW_TARGET")
    if net_rr < cfg.min_net_rr - 1e-6:
        reasons.append("NET_RR_BELOW_MIN")

    q_ok, q_reasons = evaluate_entry_quality(signal, cfg)
    if not q_ok:
        reasons.extend(q_reasons)

    if cfg.require_positive_ev and ev_usd is not None and ev_usd <= 0:
        reasons.append("NEGATIVE_EXPECTED_VALUE")

    base_out.update(
        {
            "accepted": len(reasons) == 0,
            "reasons": reasons,
            "entry": entry,
            "stop": stop,
            "tp": tp,
            "margin_usd": round(margin_usd, 4),
            "leverage": round(leverage, 4),
            "notional_usdt": round(notional, 4),
            "planned_loss_usd": round(planned_loss_usd, 4),
            "net_tp_usd": round(net_tp_usd, 4),
            "cost_usd": round(cost_usd, 4),
            "gross_rr": round(gross_rr, 4),
            "net_rr": round(net_rr, 4),
            "sl_dist_pct": round(sl_dist_pct, 4),
            "liq_dist_pct": round(liq_dist_pct, 4),
            "liq_safe": liq_safe,
            "p_tp_before_sl": round(p_win, 4) if p_win is not None else None,
            "expected_net_usd": round(ev_usd, 4) if ev_usd is not None else None,
            "costs": costs,
        }
    )
    return base_out


def simulate_model_on_episodes(
    episodes: Sequence[Mapping[str, Any]],
    cfg: ModelConfig,
    *,
    tp_model: CalibratedTPModel | None = None,
    extra_cost_per_side: float = 0.0,
    data_kind: str = "HISTORICAL_STRICT_OBSERVED_M1",
) -> dict[str, Any]:
    """Chronological, isolated 100 USDT replay on resolved episodes (no future leakage)."""
    ordered = sorted(episodes, key=lambda e: (e.get("end_ts") or 0, e.get("placed_ts") or 0, str(e.get("identity") or "")))
    balance = INITIAL_BALANCE_USDT
    peak = INITIAL_BALANCE_USDT
    max_dd = 0.0
    trades: list[dict[str, Any]] = []
    rejections: Counter[str] = Counter()
    tp10_potential = 0
    tp_hits = 0

    for ep in ordered:
        plan = evaluate_trade_plan(
            ep,
            cfg,
            available_balance_usdt=balance,
            open_slots=0,
            tp_model=tp_model,
            extra_cost_per_side=extra_cost_per_side,
        )
        if not plan["accepted"]:
            for r in plan["reasons"]:
                rejections[r] += 1
            continue
        if plan["net_tp_usd"] >= 10.0:
            tp10_potential += 1

        realized_r = _finite_num(ep.get("net_r"))
        if realized_r is None:
            rejections["MISSING_NET_R"] += 1
            continue
        # Adjust realized PnL conservatively for any extra cost stress per side.
        sl_frac = (plan["sl_dist_pct"] / 100.0) if plan["sl_dist_pct"] > 0 else 1e-6
        stress_r_drag = (2.0 * max(0.0, extra_cost_per_side)) / sl_frac
        stressed_r = realized_r - stress_r_drag
        pnl = stressed_r * plan["planned_loss_usd"]

        balance = round(balance + pnl, 4)
        peak = max(peak, balance)
        max_dd = max(max_dd, round(peak - balance, 4))
        reason = str(ep.get("reason") or "")
        if reason == "TAKE_PROFIT" or realized_r >= plan["net_rr"] * 0.95:
            tp_hits += 1
        trades.append(
            {
                "identity": ep.get("identity"),
                "symbol": ep.get("symbol"),
                "side": ep.get("side"),
                "net_usd": round(pnl, 4),
                "net_r": round(stressed_r, 4),
                "planned_net_tp_usd": plan["net_tp_usd"],
                "net_rr": plan["net_rr"],
                "liq_safe": plan["liq_safe"],
            }
        )

    n = len(trades)
    wins = [t["net_usd"] for t in trades if t["net_usd"] > 0]
    losses = [t["net_usd"] for t in trades if t["net_usd"] <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    pf = round(gross_win / gross_loss, 4) if gross_loss > 0 else (None if gross_win == 0 else float("inf"))
    total_pnl = round(balance - INITIAL_BALANCE_USDT, 4)
    return {
        "model": cfg.name,
        "research_only": cfg.research_only,
        "data_kind": data_kind,
        "initial_balance_usdt": INITIAL_BALANCE_USDT,
        "final_balance_usdt": balance,
        "trades": n,
        "rejected": sum(1 for _ in ordered) - n,
        "rejection_reasons": dict(rejections),
        "net_pnl_usdt": total_pnl,
        "wr_pct": round(100.0 * len(wins) / n, 2) if n else None,
        "pf": pf,
        "avg_win_usd": round(gross_win / len(wins), 4) if wins else None,
        "avg_loss_usd": round(-gross_loss / len(losses), 4) if losses else None,
        "avg_net_rr": round(sum(t["net_rr"] for t in trades) / n, 4) if n else None,
        "max_dd_usdt": round(max_dd, 4),
        "expectancy_usd": round(total_pnl / n, 4) if n else None,
        "tp10_potential_pct": round(100.0 * tp10_potential / n, 2) if n else None,
        "tp_hit_pct": round(100.0 * tp_hits / n, 2) if n else None,
    }


def evaluate_for_shadow_ledger(
    signal: Mapping[str, Any],
    *,
    balances: Mapping[str, float] | None = None,
    tp_model: CalibratedTPModel | None = None,
) -> dict[str, dict[str, Any]]:
    """Read-only adapter emitting parallel A/B/C/D plans without touching existing Shadow books."""
    bal = balances or {}
    return {
        name: evaluate_trade_plan(
            signal,
            cfg,
            available_balance_usdt=float(bal.get(name, INITIAL_BALANCE_USDT)),
            open_slots=0,
            tp_model=tp_model,
        )
        for name, cfg in MODEL_CONFIGS.items()
    }
