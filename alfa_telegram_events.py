"""Read-only Telegram projections from two committed ALFA PAPER public states."""
import hashlib
import json
import math
import re

PROFILE = "V168_PROFIT_5_7"
HF = "HIGH_FREQ_PAPER_V1"
SLOTS = ("oil_slot", "cm_slot", "metal_slot")
EPS = 1e-9


def _dict(x):
    return x if isinstance(x, dict) else {}


def _list(x):
    return x if isinstance(x, list) else []


def _num(x):
    if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        return x
    return None


def _time(x):
    return x if isinstance(x, int) and not isinstance(x, bool) and x > 0 else None


def _number(*xs):
    for x in xs:
        n = _num(x)
        if n is not None:
            return n
    return None


def _fmt(x, digits=None, sign=False):
    x = _num(x)
    if x is None:
        return "—"
    if digits is None:
        return format(x, ".12g")
    return format(x, ("+" if sign else "") + f".{digits}f")


def _label(x):
    return x if isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_:.\-]{1,100}", x) else "—"


def _key(r):
    if r.get("alpha_profile") != PROFILE or r.get("source") == "SHADOW":
        return None
    symbol, trade = r.get("symbol"), r.get("trade_id")
    if (_label(symbol) == "—" or not isinstance(trade, str) or not trade
            or len(trade) > 1000 or type(r.get("side")) is not int or r.get("side") not in (-1, 1)):
        return None
    return symbol, trade


def _opened(r, now):
    t = _time(r.get("opened_ts"))
    return t if t is not None and t <= now and _key(r) else None


def _active(state):
    result, pending = {}, {}
    now = _time(state.get("updated_ts")) or 0
    for name in SLOTS:
        slot = _dict(state.get(name))
        rows = slot.get("active_positions")
        if not isinstance(rows, list):
            rows = [slot.get("active")]
        for row in map(_dict, rows):
            key = _key(row)
            if not key:
                continue
            if row.get("phase") == "OPEN" and _opened(row, now):
                result[(*key, row["opened_ts"])] = row
            elif row.get("phase") in ("PENDING", "PENDING_LIMIT", "LIMIT_PENDING") and _time(row.get("placed_ts")):
                pending[key] = row
    return result, pending


def _closed(state):
    result = {}
    now = _time(state.get("updated_ts")) or 0
    for row in map(_dict, _list(state.get("closed_history"))):
        key = _key(row)
        opened, closed = _opened(row, now), _time(row.get("closed_ts"))
        if (key and opened and closed and opened <= closed <= now
                and row.get("route") in ("MARKET", "LIMIT")
                and _num(row.get("exit")) is not None and isinstance(row.get("reason"), str)):
            result[(*key, opened)] = row
    return result


def _session(state):
    rt = _dict(state.get("alfa_runtime"))
    summary = _dict(state.get("main_summary"))
    financial = _dict(summary.get("financial_session"))
    if (rt.get("project") != "ALFA" or rt.get("mode") != "PAPER"
            or state.get("main_profile") != PROFILE
            or state.get("main_status") != "OK" or _dict(state.get("health")).get("status") not in ("OK", "DEGRADED")
            or not rt.get("instance") or not financial.get("id")
            or not _time(state.get("updated_ts"))):
        return None
    return (rt["instance"], financial["id"])


def _head(r):
    return f'{r["symbol"]} {"LONG" if r["side"] == 1 else "SHORT"}'


def _route(r):
    return _label(r.get("route_name") or r.get("v167_route"))


def _order(r):
    return _label(r.get("order_type") or r.get("route"))


def _macro(r):
    # v178 context is an admission observation, not a historical fill receipt.
    b = _dict(r.get("v178_context")).get("btc_side")
    return {-1: "Ведмежий", 0: "Нейтральний", 1: "Бичачий"}.get(b, "—") if type(b) is int else "—"


def _open_text(r):
    plan = _dict(r.get("alfa_rr_plan"))
    sizing = _dict(r.get("sizing"))
    risk = _number(plan.get("planned_loss"), sizing.get("portfolio_reserved_risk_usd"),
                   r.get("portfolio_reserved_risk_usd"))
    gross_rr = _number(plan.get("planned_gross_rr"), r.get("rr"))
    net_rr = _number(plan.get("planned_net_rr"), sizing.get("v168_net_rr_usd"))
    stop = _number(plan.get("initial_stop"), r.get("initial_stop"))
    target = _number(plan.get("original_tp"), r.get("tp"))
    return (f'Відкрито {_head(r)} · {_order(r)}\n'
            f'Маршрут: {_route(r)}\n'
            f'Вхід {_fmt(r.get("entry"))} · SL {_fmt(stop)} · TP {_fmt(target)}\n'
            f'Ризик {_fmt(risk, 2)} USDT · RR Gross/Net {_fmt(gross_rr, 2)}/{_fmt(net_rr, 2)}\n'
            f'BTC (допуск): {_macro(r)}')


def _progress(state):
    summary = _dict(state.get("main_summary"))
    epoch = _dict(summary.get("evaluation_epoch"))
    start = _time(epoch.get("started_ts"))
    if start is None:
        return "—/30"
    rows = _closed(state)
    epoch_rows = [r for r in rows.values() if r["closed_ts"] > start]
    count = sum(r.get("entry_profile") == HF and r.get("close_origin") == "BOT" for r in epoch_rows)
    total = _num(epoch.get("trades"))
    return f"{count}/30" if total == len(epoch_rows) else f"≥{count}/30"


def _close_text(r, state):
    reason = _label(r.get("reason"))
    if reason in ("STOP", "NORMAL_STOP"):
        reason = "SL"
    elif reason == "TAKE_PROFIT":
        reason = "TP"
    summary = _dict(state.get("main_summary"))
    origin = " · вручну" if r.get("close_origin") == "MANUAL" else ""
    return (f'Закрито {_head(r)} · {reason}{origin}\n'
            f'Вхід {_fmt(r.get("entry"))} → вихід {_fmt(r.get("exit"))}\n'
            f'Чистий P&L {_fmt(r.get("net_usd"), 2, True)} USDT · {_fmt(r.get("net_r"), 2, True)}R\n'
            f'Баланс {_fmt(summary.get("balance_usdt"), 2)} · Equity {_fmt(summary.get("equity_usdt"), 2)} USDT\n'
            f'Вибірка HF BOT: {_progress(state)}')


def _risk_level(r, state):
    if state.get("main_status") != "OK" or _dict(state.get("health")).get("status") != "OK":
        return None
    now = _time(state.get("updated_ts"))
    quote_ts = _time(r.get("v168_checked_quote_ts"))
    checked = _time(r.get("v168_checked_ts"))
    stop_ts = _time(r.get("stop_effective_ts"))
    opened = _time(r.get("opened_ts"))
    if not (now and quote_ts and checked and opened and checked <= now
            and 0 <= now - checked <= 30000 and 0 <= now - quote_ts <= 30000
            and opened <= quote_ts <= checked and (stop_ts is None or stop_ts <= quote_ts)):
        return None
    matches = [i for i in map(_dict, _list(state.get("instruments")))
               if i.get("symbol") == r.get("symbol") and i.get("status") == "IN_TRADE"
               and i.get("quote_ts") == quote_ts]
    if len(matches) != 1 or _num(r.get("v168_checked_quote")) is None:
        return None
    q = _num(r.get("v168_checked_quote"))
    # Executable side quote, with same-symbol scanner timestamp as a witness.
    # Geometry-only; no live impulse is inferred from committed snapshots.
    e, s, initial, side = map(_num, (r.get("entry"), r.get("stop"), r.get("initial_stop"), r.get("side")))
    if None in (q, e, s, initial, side) or min(q, e, s, initial) <= 0 or side not in (1, -1):
        return None
    initial_risk = side * (e - initial)
    if initial_risk <= 0:
        return None
    current_r = side * (q - e) / initial_risk
    loss_distance = side * (e - s)
    gap = side * (q - s)
    gap_pct = 100 * gap / q
    adverse = max(max(0, side * (e - q)) / loss_distance, max(0, -current_r)) if loss_distance > 0 else 0
    if gap <= 0 or gap_pct < .15 - EPS or adverse >= .85 - EPS:
        return (4, current_r, gap_pct, quote_ts)
    return (3 if adverse >= .65 - EPS else 2 if adverse >= .35 - EPS else 1,
            current_r, gap_pct, quote_ts)


def _stop_event(old, new, upper, opened):
    old_stop = _num(old.get("stop"))
    new_stop = _number(new.get("final_stop"), new.get("stop"))
    t = _time(new.get("stop_effective_ts"))
    ot = _time(old.get("stop_effective_ts")) or opened
    if (old_stop is None or new_stop is None or not t or t <= ot or t > upper
            or new["side"] * (new_stop - old_stop) <= EPS):
        return None
    trail = _label(new.get("trail_reason"))
    old_reasons = set(x for x in _list(old.get("be_trigger_reasons")) if isinstance(x, str))
    reasons = set(x for x in _list(new.get("be_trigger_reasons")) if isinstance(x, str))
    be = ((trail == "V171_BE_1R" and "V171_BE_1R" in reasons)
          or ("V171_BE_1R" in reasons - old_reasons)
          or (trail in ("TP1_50_BE", "BE") and not old.get("be_armed")))
    profit = trail in ("V171_PROFIT_LOCK_RUNNER", "V1712_ADAPTIVE_POST_TARGET", "V1713_ADAPTIVE_RETENTION", "V165_CORE_LOCK")
    if profit:
        kind, title = "PROFIT_LOCK", "BE + Profit Lock" if be else "Profit Lock"
    elif trail in ("STRUCTURAL_TRAIL", "TRAILING_STOP", "CONFIRMED_M5_SWING", "ALPHA_DECAY_TIGHTEN"):
        kind, title = "TRAIL", "BE + трейлінг" if be else "Трейлінг"
    elif be:
        kind, title = "BE", "SL перенесено в BE"
    else:
        return None
    text = (f'{_head(new)} · {title}\n'
            f'SL {_fmt(old_stop)} → {_fmt(new_stop)} · поточний R {_fmt(new.get("pnl_r"), 2, True)}')
    return kind, t, _fmt(new_stop), text


def collect_events(previous, current):
    """Pure projection. First snapshot, reset or equal timestamp emits nothing."""
    p, c = _dict(previous), _dict(current)
    session = _session(c)
    if not session or _session(p) != session or p["updated_ts"] >= c["updated_ts"]:
        return []
    start, end = p["updated_ts"], c["updated_ts"]
    old_open, old_pending = _active(p)
    new_open, _ = _active(c)
    old_closed, new_closed = _closed(p), _closed(c)
    events = []

    def emit(key, kind, when, detail, text):
        digest = hashlib.sha256(json.dumps([session, key, kind, detail], ensure_ascii=False,
                                           separators=(",", ":")).encode()).hexdigest()
        events.append({"id": digest, "kind": kind, "when": when, "text": "[ALFA PAPER] " + text})

    # One lifecycle per key; a terminal row takes precedence over active duplicates.
    for key, row in {**new_open, **new_closed}.items():
        closed = key in new_closed
        if key in old_closed:
            continue
        opened = key[-1]
        prev = old_open.get(key)
        pending = old_pending.get(key[:2])
        pending_match = pending and pending.get("placed_ts") == row.get("placed_ts")
        discovered = opened > start or pending_match
        if prev is None and not discovered:
            if not closed or row["closed_ts"] <= start:
                continue
        if prev is None and discovered and _order(row) in ("MARKET", "LIMIT"):
            emit(key, "OPEN", opened, "open", _open_text(row))
        baseline = prev or ({"stop": _number(_dict(row.get("alfa_rr_plan")).get("initial_stop"),
                                             row.get("initial_stop")),
                             "stop_effective_ts": opened} if discovered else None)
        if baseline:
            change = _stop_event(baseline, row, row["closed_ts"] if closed else end, opened)
            if change:
                kind, when, detail, text = change
                emit(key, kind, when, detail, text)
        if closed:
            emit(key, "CLOSE", row["closed_ts"], "close", _close_text(row, c))
        elif prev is not None:
            old_risk, new_risk = _risk_level(prev, p), _risk_level(row, c)
            if old_risk and new_risk and new_risk[0] >= 3 and old_risk[0] < new_risk[0]:
                title = "Критично: біля SL" if new_risk[0] == 4 else "Високий ризик SL"
                emit(key, "HIGH_RISK", new_risk[3], [new_risk[0], new_risk[3]],
                     f'{_head(row)} · {title}\n'
                     f'Поточний R {_fmt(new_risk[1], 2, True)} · до SL {_fmt(new_risk[2], 2)}%')
    order = {"OPEN": 0, "BE": 1, "PROFIT_LOCK": 1, "TRAIL": 1, "HIGH_RISK": 2, "CLOSE": 3}
    return sorted(events, key=lambda e: (e["when"], order[e["kind"]], e["id"]))
