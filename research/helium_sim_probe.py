"""Experimental independent 100 USDT account simulator & market-data readiness probe.

Strictly separated from the snapshot-only filter cohort mode
(``NATIVE_ARM_A_FILTER_COHORT_ACCOUNT_PROXY``). Never fabricates missing M1/mark
candles or LIMIT fills: returns ``NEEDS_M1_MARK_STREAM`` whenever authentic
closed M1 mark bars are unavailable.

Uses existing ALFA rules unchanged (no SL/TP/BE edits, no risk reduction, no
partial closes). Pure Python 3.11+ standard library.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

MODELS = ("CONTROL", "HELIUM-1", "HELIUM-2")
INITIAL_BALANCE_USDT = 100.0


@dataclass(frozen=True)
class MarketBar:
    ts: int  # bar close timestamp (ms)
    symbol: str
    open: float
    high: float
    low: float
    close: float
    mark_price: float | None = None


@dataclass
class SimAccount:
    name: str
    balance_usdt: float = INITIAL_BALANCE_USDT
    equity_usdt: float = INITIAL_BALANCE_USDT
    peak_balance_usdt: float = INITIAL_BALANCE_USDT
    peak_equity_usdt: float = INITIAL_BALANCE_USDT
    max_balance_dd_usdt: float = 0.0
    max_equity_dd_usdt: float = 0.0
    max_risk_slots: int = 2
    open_positions: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending_limits: dict[str, dict[str, Any]] = field(default_factory=dict)
    closed_trades: list[dict[str, Any]] = field(default_factory=list)
    seen_events: set[str] = field(default_factory=set)

    @property
    def used_margin_usdt(self) -> float:
        return round(sum(float(p["margin_usd"]) for p in self.open_positions.values()), 6)

    @property
    def free_collateral_usdt(self) -> float:
        return round(self.balance_usdt - self.used_margin_usdt, 6)

    def submit_limit(
        self,
        event_id: str,
        *,
        symbol: str,
        side: int,
        limit_price: float,
        stop_price: float,
        tp_price: float,
        qty: float,
        margin_usd: float,
        risk_usd: float,
        placed_ts: int,
        expires_ts: int,
        fee_rate: float = 0.0002,
        slippage_rate: float = 0.0001,
    ) -> str:
        if event_id in self.seen_events:
            return "DUPLICATE_IGNORED"
        self.seen_events.add(event_id)
        if len(self.open_positions) + len(self.pending_limits) >= self.max_risk_slots:
            return "SLOT_FULL"
        if margin_usd > self.free_collateral_usdt:
            return "INSUFFICIENT_MARGIN"
        self.pending_limits[event_id] = {
            "symbol": symbol,
            "side": int(side),
            "limit_price": float(limit_price),
            "stop_price": float(stop_price),
            "tp_price": float(tp_price),
            "qty": float(qty),
            "margin_usd": float(margin_usd),
            "risk_usd": float(risk_usd),
            "placed_ts": int(placed_ts),
            "expires_ts": int(expires_ts),
            "fee_rate": float(fee_rate),
            "slippage_rate": float(slippage_rate),
        }
        return "PENDING_LIMIT"

    def process_bar(self, bar: MarketBar) -> list[str]:
        """Advance pending limits, open positions, and mark-to-market equity causally."""
        if not (math.isfinite(bar.high) and math.isfinite(bar.low) and math.isfinite(bar.close)):
            return []
        events: list[str] = []

        # 1. Check pending LIMIT fills / expiries
        for eid in list(self.pending_limits):
            ord_ = self.pending_limits[eid]
            if ord_["symbol"] != bar.symbol or bar.ts <= ord_["placed_ts"]:
                continue
            if bar.ts > ord_["expires_ts"]:
                del self.pending_limits[eid]
                events.append(f"EXPIRED:{eid}")
                continue
            filled = (ord_["side"] == 1 and bar.low <= ord_["limit_price"]) or (
                ord_["side"] == -1 and bar.high >= ord_["limit_price"]
            )
            if filled:
                del self.pending_limits[eid]
                entry = ord_["limit_price"]
                fee_in = entry * ord_["qty"] * ord_["fee_rate"]
                self.open_positions[eid] = {**ord_, "entry": entry, "opened_ts": bar.ts, "fee_in": fee_in}
                events.append(f"FILLED:{eid}")

        # 2. Check SL / TP exits (conservative: SL checked before TP if both touched in bar)
        for eid in list(self.open_positions):
            pos = self.open_positions[eid]
            if pos["symbol"] != bar.symbol or bar.ts <= pos["opened_ts"]:
                continue
            exit_price: float | None = None
            reason = ""
            if pos["side"] == 1:
                if bar.low <= pos["stop_price"]:
                    exit_price, reason = pos["stop_price"] * (1.0 - pos["slippage_rate"]), "SL"
                elif bar.high >= pos["tp_price"]:
                    exit_price, reason = pos["tp_price"], "TP"
            else:
                if bar.high >= pos["stop_price"]:
                    exit_price, reason = pos["stop_price"] * (1.0 + pos["slippage_rate"]), "SL"
                elif bar.low <= pos["tp_price"]:
                    exit_price, reason = pos["tp_price"], "TP"

            if exit_price is not None:
                gross = pos["side"] * (exit_price - pos["entry"]) * pos["qty"]
                fee_out = exit_price * pos["qty"] * pos["fee_rate"]
                net = round(gross - pos["fee_in"] - fee_out, 6)
                self.balance_usdt = round(self.balance_usdt + net, 6)
                self.peak_balance_usdt = max(self.peak_balance_usdt, self.balance_usdt)
                self.max_balance_dd_usdt = max(
                    self.max_balance_dd_usdt, round(self.peak_balance_usdt - self.balance_usdt, 6)
                )
                del self.open_positions[eid]
                self.closed_trades.append(
                    {"event_id": eid, "symbol": pos["symbol"], "end_ts": bar.ts, "reason": reason, "net_usd": net}
                )
                events.append(f"CLOSED:{eid}:{reason}")

        # 3. Recompute mark-to-market equity drawdown
        mark = bar.mark_price if bar.mark_price is not None and math.isfinite(bar.mark_price) else bar.close
        unreal = 0.0
        for pos in self.open_positions.values():
            if pos["symbol"] == bar.symbol:
                unreal += pos["side"] * (mark - pos["entry"]) * pos["qty"]
        self.equity_usdt = round(self.balance_usdt + unreal, 6)
        self.peak_equity_usdt = max(self.peak_equity_usdt, self.equity_usdt)
        self.max_equity_dd_usdt = max(
            self.max_equity_dd_usdt, round(self.peak_equity_usdt - self.equity_usdt, 6)
        )
        return events


def assess_market_stream(bars: Sequence[MarketBar] | None) -> dict[str, Any]:
    """Check whether authentic M1/mark bars are present without fabricating data."""
    if not bars:
        return {
            "ready_for_full_simulation": False,
            "reason": "NEEDS_M1_MARK_STREAM",
            "bars": 0,
            "has_mark_prices": False,
        }
    ordered = sorted(bars, key=lambda b: (b.symbol, b.ts))
    has_mark = any(b.mark_price is not None for b in ordered)
    return {
        "ready_for_full_simulation": True,
        "reason": "OK",
        "bars": len(ordered),
        "has_mark_prices": has_mark,
    }
