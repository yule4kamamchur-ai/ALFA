"""Multi-outcome realized-PnL forecasting model for ALFA TARGET10 Adaptive V2.

Fixes V1 methodological flaw: NEVER trains on ``net_r > 0`` and labels it as
``P(TP before SL)``, and NEVER uses full planned TP as average win payoff.

Separately estimates:
  - p_positive_close       (realized net_r > 0)
  - p_full_tp              (reason == 'TAKE_PROFIT' or net_r >= 0.95 * net_rr)
  - p_profit_lock_stop     (reason == 'PROFIT_LOCK_STOP')
  - p_loss_close           (realized net_r <= 0)
  - expected_realized_r    (shrunk ridge regression on ACTUAL realized net_r)
  - expected_realized_pnl  (expected_realized_r * planned_loss_usd)

Pure Python 3.11+ standard library. Zero side effects.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

MIN_TRAIN_SAMPLES = 20


def _sigmoid(x: float) -> float:
    if x >= 30.0:
        return 1.0 - 1e-13
    if x <= -30.0:
        return 1e-13
    return 1.0 / (1.0 + math.exp(-x))


def _finite_num(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (OverflowError, ValueError):
        return None
    return f if math.isfinite(f) else None


def classify_outcome(ep: Mapping[str, Any]) -> str:
    """Classify a closed episode strictly into one mutually exclusive outcome class."""
    r = _finite_num(ep.get("net_r"))
    if r is None:
        return "UNKNOWN"
    reason = str(ep.get("reason") or "").upper()
    entry = _finite_num(ep.get("entry"))
    stop = _finite_num(ep.get("initial_stop") or ep.get("stop"))
    tp = _finite_num(ep.get("tp"))
    side = ep.get("side")
    gross_rr = None
    if entry and stop and tp and side in (-1, 1):
        d = side * (entry - stop)
        t = side * (tp - entry)
        if d > 0 and t > 0:
            gross_rr = t / d
    if r <= 0:
        return "LOSS_CLOSE"
    if reason == "TAKE_PROFIT" or (gross_rr is not None and r >= 0.95 * gross_rr):
        return "FULL_TP"
    if reason == "PROFIT_LOCK_STOP":
        return "PROFIT_LOCK_STOP"
    return "OTHER_POSITIVE"


def extract_v2_features(signal: Mapping[str, Any]) -> list[float]:
    """Causal pre-entry feature vector (only information known at placed_ts)."""
    ctx = signal.get("context") or signal.get("v178_context") or {}
    if not isinstance(ctx, Mapping):
        ctx = {}
    side = 1.0 if signal.get("side") == 1 else -1.0
    is_short = 1.0 if side == -1.0 else 0.0
    move_atr = _finite_num(ctx.get("local_move_atr"))
    in_band = 1.0 if (move_atr is not None and 0.5 <= move_atr < 2.0) else 0.0
    early_imp = 1.0 if (move_atr is not None and 0.5 <= move_atr < 1.3) else 0.0
    local_er = _finite_num(ctx.get("local_er"))
    local_er = local_er if local_er is not None else 0.5
    local_side = _finite_num(ctx.get("local_side")) or 0.0
    aligned = 1.0 if local_side == side else (-1.0 if local_side == -side else 0.0)
    rel = str(ctx.get("relative") or "").upper()
    rel_opp = 1.0 if rel == "OPPOSED" else 0.0
    btc_p = _finite_num(ctx.get("btc_pressure")) or 0.0
    return [1.0, is_short, in_band, early_imp, local_er, aligned, rel_opp, btc_p]


def _fit_logistic(X: list[list[float]], y: list[float], *, lr: float = 0.08, l2: float = 1.2, epochs: int = 350) -> list[float]:
    n = len(X)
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
    return w


def _fit_ridge(X: list[list[float]], y: list[float], *, lr: float = 0.05, l2: float = 2.0, epochs: int = 400) -> list[float]:
    n = len(X)
    d = len(X[0])
    w = [0.0] * d
    for _ in range(epochs):
        grad = [0.0] * d
        for xi, yi in zip(X, y):
            pred = sum(wj * xj for wj, xj in zip(w, xi))
            err = pred - yi
            for j in range(d):
                grad[j] += err * xi[j]
        for j in range(d):
            reg = 0.0 if j == 0 else (l2 * w[j])
            w[j] -= lr * (grad[j] + reg) / n
    return w


def _brier_and_logloss(probs: list[float], ys: list[float]) -> tuple[float | None, float | None]:
    if not probs:
        return None, None
    n = len(probs)
    sq = sum((p - y) ** 2 for p, y in zip(probs, ys))
    ll = -sum(y * math.log(max(1e-6, min(1 - 1e-6, p))) + (1 - y) * math.log(max(1e-6, min(1 - 1e-6, 1 - p))) for p, y in zip(probs, ys))
    return round(sq / n, 4), round(ll / n, 4)


@dataclass
class MultiOutcomeModel:
    """Separates positive close, full TP, Profit Lock Stop, loss close, and realized R."""

    w_pos: list[float] = field(default_factory=list)
    w_tp: list[float] = field(default_factory=list)
    w_lock: list[float] = field(default_factory=list)
    w_r: list[float] = field(default_factory=list)
    base_pos: float = 0.0
    base_tp: float = 0.0
    base_lock: float = 0.0
    base_r: float = 0.0
    avg_win_r: float = 0.0
    avg_loss_r: float = 0.0
    trained_n: int = 0

    @property
    def ready(self) -> bool:
        return self.trained_n >= MIN_TRAIN_SAMPLES and bool(self.w_pos)

    def fit(self, episodes: Sequence[Mapping[str, Any]]) -> None:
        valid = [ep for ep in episodes if _finite_num(ep.get("net_r")) is not None]
        if len(valid) < MIN_TRAIN_SAMPLES:
            self.trained_n = len(valid)
            return
        X = [extract_v2_features(ep) for ep in valid]
        cls = [classify_outcome(ep) for ep in valid]
        rs = [float(ep["net_r"]) for ep in valid]

        y_pos = [1.0 if r > 0 else 0.0 for r in rs]
        y_tp = [1.0 if c == "FULL_TP" else 0.0 for c in cls]
        y_lock = [1.0 if c == "PROFIT_LOCK_STOP" else 0.0 for c in cls]

        self.base_pos = sum(y_pos) / len(valid)
        self.base_tp = sum(y_tp) / len(valid)
        self.base_lock = sum(y_lock) / len(valid)
        self.base_r = sum(rs) / len(valid)
        wins = [r for r in rs if r > 0]
        losses = [r for r in rs if r <= 0]
        self.avg_win_r = sum(wins) / len(wins) if wins else 0.0
        self.avg_loss_r = sum(losses) / len(losses) if losses else 0.0

        self.w_pos = _fit_logistic(X, y_pos)
        self.w_tp = _fit_logistic(X, y_tp)
        self.w_lock = _fit_logistic(X, y_lock)
        self.w_r = _fit_ridge(X, rs)
        self.trained_n = len(valid)

    def predict(self, signal: Mapping[str, Any], *, planned_loss_usd: float | None = None) -> dict[str, Any]:
        """Return multi-outcome probabilities and expected ACTUAL realized R/PnL."""
        if not self.ready:
            return {
                "ev_status": "EV_UNKNOWN",
                "p_positive_close": None,
                "p_full_tp": None,
                "p_profit_lock_stop": None,
                "p_loss_close": None,
                "expected_realized_r": None,
                "expected_realized_pnl_usd": None,
            }
        xi = extract_v2_features(signal)
        p_pos = max(0.01, min(0.99, _sigmoid(sum(w * x for w, x in zip(self.w_pos, xi)))))
        p_tp = max(0.001, min(0.98, _sigmoid(sum(w * x for w, x in zip(self.w_tp, xi)))))
        p_lock = max(0.001, min(0.98, _sigmoid(sum(w * x for w, x in zip(self.w_lock, xi)))))
        # Bound positive sub-outcomes consistently so p_tp + p_lock <= p_pos
        if p_tp + p_lock > p_pos and (p_tp + p_lock) > 0:
            scale = p_pos / (p_tp + p_lock)
            p_tp *= scale
            p_lock *= scale
        p_loss = max(0.0, 1.0 - p_pos)

        # Blend ridge realized-R estimate with probability-weighted empirical payoff (NO full-TP inflation!)
        r_ridge = sum(w * x for w, x in zip(self.w_r, xi))
        r_prob = p_pos * self.avg_win_r + p_loss * self.avg_loss_r
        exp_r = 0.5 * r_ridge + 0.5 * r_prob
        exp_pnl = (exp_r * planned_loss_usd) if (planned_loss_usd is not None and planned_loss_usd > 0) else None
        return {
            "ev_status": "ESTIMATED",
            "p_positive_close": round(p_pos, 4),
            "p_full_tp": round(p_tp, 4),
            "p_profit_lock_stop": round(p_lock, 4),
            "p_loss_close": round(p_loss, 4),
            "expected_realized_r": round(exp_r, 4),
            "expected_realized_pnl_usd": round(exp_pnl, 4) if exp_pnl is not None else None,
        }

    def evaluate_vs_baseline(self, episodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Compare multi-outcome model against constant empirical base-rate baseline."""
        valid = [ep for ep in episodes if _finite_num(ep.get("net_r")) is not None]
        if not valid or not self.ready:
            return {"n": len(valid), "status": "INSUFFICIENT_DATA"}
        y_pos = [1.0 if float(ep["net_r"]) > 0 else 0.0 for ep in valid]
        y_tp = [1.0 if classify_outcome(ep) == "FULL_TP" else 0.0 for ep in valid]
        y_lock = [1.0 if classify_outcome(ep) == "PROFIT_LOCK_STOP" else 0.0 for ep in valid]
        rs = [float(ep["net_r"]) for ep in valid]

        preds = [self.predict(ep) for ep in valid]
        m_pos_b, m_pos_ll = _brier_and_logloss([p["p_positive_close"] for p in preds], y_pos)
        b_pos_b, b_pos_ll = _brier_and_logloss([self.base_pos] * len(valid), y_pos)

        m_tp_b, m_tp_ll = _brier_and_logloss([p["p_full_tp"] for p in preds], y_tp)
        b_tp_b, b_tp_ll = _brier_and_logloss([self.base_tp] * len(valid), y_tp)

        m_lk_b, m_lk_ll = _brier_and_logloss([p["p_profit_lock_stop"] for p in preds], y_lock)
        b_lk_b, b_lk_ll = _brier_and_logloss([self.base_lock] * len(valid), y_lock)

        mae_r_model = sum(abs(p["expected_realized_r"] - r) for p, r in zip(preds, rs)) / len(valid)
        mae_r_base = sum(abs(self.base_r - r) for r in rs) / len(valid)

        return {
            "n": len(valid),
            "positive_close": {"model_brier": m_pos_b, "baseline_brier": b_pos_b, "model_logloss": m_pos_ll, "baseline_logloss": b_pos_ll},
            "full_tp": {"model_brier": m_tp_b, "baseline_brier": b_tp_b, "model_logloss": m_tp_ll, "baseline_logloss": b_tp_ll},
            "profit_lock_stop": {"model_brier": m_lk_b, "baseline_brier": b_lk_b, "model_logloss": m_lk_ll, "baseline_logloss": b_lk_ll},
            "realized_r_mae": {"model": round(mae_r_model, 4), "baseline": round(mae_r_base, 4)},
            "actual_rates": {"pos": round(sum(y_pos)/len(valid), 4), "full_tp": round(sum(y_tp)/len(valid), 4), "profit_lock_stop": round(sum(y_lock)/len(valid), 4)},
        }
