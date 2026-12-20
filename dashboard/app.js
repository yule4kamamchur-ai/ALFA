"use strict";
const $ = (id) => document.getElementById(id);
const time = new Intl.DateTimeFormat("uk-UA", {
  timeZone: "Europe/Kyiv", dateStyle: "short", timeStyle: "short",
});
const nums = new Intl.NumberFormat("uk-UA", {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const ints = new Intl.NumberFormat("uk-UA");
const number = (v) => typeof v === "number" && Number.isFinite(v);
const qty = (v) => number(v) ? ints.format(v) : "—";
const money = (v) => number(v) ? (v > 0 ? "+" : "") + nums.format(v) : "—";
const moment = (v) => typeof v === "string" && Number.isFinite(Date.parse(v))
  ? time.format(new Date(v)) : "—";
const cap = (v, vmax = 80) => typeof v === "string" ? v.slice(0, vmax) : "";
const tone = (v) => number(v) && v !== 0 ? (v > 0 ? "positive" : "negative") : "";
let previous = null;
let reading = false;
function el(tag, value, style) {
  const node = document.createElement(tag);
  if (value !== null && value !== undefined) node.textContent = value;
  if (style) node.className = style;
  return node;
}
function put(id, value, cls = "") {
  const e = $(id); e.textContent = value; e.className = cls; return e;
}
function block(text, secondary = "", cls = "") {
  const node = el("div", null, cls);
  node.append(el("strong", text));
  if (secondary) node.append(el("small", secondary));
  return node;
}
function empty(node, label) { node.replaceChildren(el("p", label, "empty")); }
function buildTrade(row, closed) {
  const trade = el("article", null, "trade");
  const direction = row.side === "LONG" || row.side === "SHORT" ? row.side : "—";
  const status = row.phase === "OPEN" ? "Позиція відкрита" : "Заявка очікує виконання";
  const reason = row.close_origin === "MANUAL" ? "Ручне закриття" :
    row.close_origin === "BOT" ? "Автоматичне закриття" : "Тип закриття не вказано";
  const describe = closed ? reason : status;
  trade.append(
    block(cap(row.symbol) || "—", direction),
    block(cap(row.setup) || "Сетап не вказано",
      closed ? (cap(row.reason) || "") : (cap(row.order_type) || ""), "setup"),
    block(describe, moment(closed ? row.closed_at : (row.opened_at || row.placed_at))),
    el("span", closed && number(row.net_usdt) ? money(row.net_usdt) + " USDT" : "—",
      "result " + tone(closed ? row.net_usdt : null))
  );
  return trade;
}
function trades(node, list, closed, placeholder) {
  if (!Array.isArray(list) || list.length === 0) { empty(node, placeholder); return; }
  node.replaceChildren(...list.slice(0, 30).map((r) => buildTrade(r, closed)));
}
function filtered() {
  if (!previous) return;
  const actual = Array.isArray(previous.closed) ? previous.closed : [];
  const mode = $("origin").value;
  trades($("recent"), actual.filter((r) => mode === "ALL" || r.close_origin === mode), true,
    mode === "ALL" ? "У цьому зрізі закритих угод немає." : "Немає закриттів цього типу в доступній історії.");
}
function researchMetric(title, v, foot) {
  const node = el("article", null, "metric");
  node.append(el("p", title), el("strong", qty(v)));
  if (foot) node.append(el("small", foot));
  return node;
}
function research(value) {
  const total = $("research-totals");
  const details = $("research-details");
  if (!value) {
    empty(total, "У зрізі немає зведення A/B/C.");
    details.hidden = true;
    return;
  }
  const f = value.fills || {};
  total.replaceChildren(
    researchMetric("Активні порівняння", value.active),
    researchMetric("Завершені", value.completed),
    researchMetric("Виключені з порівняння", value.excluded),
    researchMetric("Виконані входи C", f.C, "A: " + qty(f.A) + " · B: " + qty(f.B))
  );
  const list = Array.isArray(value.routes) ? value.routes : [];
  details.hidden = !list.length;
  $("research-routes").replaceChildren(...list.slice(0, 65).map((r) => {
    const node = el("article", null, "trade");
    node.append(block(cap(r.setup) || "—"), block(qty(r.active), "Активні"),
      block(qty(r.completed), "Завершені"),
      block([r.fills_a, r.fills_b, r.fills_c].map(qty).join(" / "), "Виконано A / B / C"));
    return node;
  }));
}
function quarantine(list) {
  const node = $("quarantine");
  const status = {
    ACTIVE: "Активний", SHADOW_QUARANTINE: "Карантин Shadow",
    PROBATION_STRICT: "На випробуванні", PROBATION_REHABILITATED: "Вийшов з карантину",
  };
  const abc = {COLLECTING: "Збір даних", EVIDENCE_READY: "Готовий до PAPER-випробування"};
  if (!Array.isArray(list) || !list.length) {
    empty(node, "Стан карантину в цьому зрізі недоступний.");
    return;
  }
  const watch = list.filter((r) => r.setup === "RETEST_12" || r.setup === "LIQUIDITY_SWEEP" ||
    r.legacy_status === "SHADOW_QUARANTINE" || r.legacy_status?.startsWith("PROBATION") ||
    r.abc_status === "EVIDENCE_READY");
  if (!watch.length) {
    empty(node, "У цьому зрізі немає сетапів у карантині чи на випробуванні.");
    return;
  }
  node.replaceChildren(...watch.map((r) => {
    const row = el("article", null, "trade");
    row.append(block(cap(r.setup)),
      block(status[r.legacy_status] || "—", "Старі правила"),
      block(qty(r.legacy_shadow_count), "Відповідних Shadow-угод"),
      block(abc[r.abc_status] || "—", "Закрито B/C у PAPER: " + qty(r.abc_primary_closed)));
    return row;
  }));
}
function display(d) {
  const p = d.performance || {};
  put("balance", number(p.balance_usdt) ? nums.format(p.balance_usdt) : "—");
  put("equity", number(p.equity_usdt) ? nums.format(p.equity_usdt) : "—");
  put("pnl", money(p.realised_usdt), tone(p.realised_usdt));
  put("wr", number(p.win_rate_pct) ? nums.format(p.win_rate_pct) + "%" : "—");
  put("trades", number(p.trades) ? "Закрито: " + qty(p.trades) : "Підсумок недоступний");
  put("week-label", p.weekly_full === true ? "ОСТАННІ 7 ДІБ" :
    number(p.weekly_closed_usdt) ? "ВІД ПОЧАТКУ · ЩЕ НЕ 7 ДІБ" : "ТИЖНЕВИЙ РЕЗУЛЬТАТ");
  put("week", number(p.weekly_closed_usdt) ? money(p.weekly_closed_usdt) + " USDT" : "Немає тижневого підсумку",
    tone(p.weekly_closed_usdt));
  put("night", d.night_pause === true ? "Нічна пауза активна на момент зрізу" :
    d.night_pause === false ? "Нічна пауза не активна на момент зрізу" : "Статус нічної паузи невідомий");
  trades($("entries"), d.entries, false, "У цьому зрізі заявок і відкритих позицій немає.");
  filtered();
  research(d.research);
  quarantine(d.quarantine);
  const age = Date.now() - Date.parse(d.state_at);
  put("asof", "Зріз: " + moment(d.state_at) + " за Києвом");
  const stale = age > 20 * 60 * 1000 || age < -60 * 1000;
  const check = d.scan_health === "OK";
  put("health", stale ? "Зріз потребує оновлення" :
    check ? "PAPER · зріз отримано" : "PAPER · стан сканера потребує перевірки", stale || !check ? "degraded" : "positive");
  const notice = $("notice");
  notice.hidden = !stale;
  if (stale) notice.textContent = "Показано останні доступні дані. Поточні заявки або результат могли змінитися.";
  $("data").hidden = false;
}
async function refresh() {
  if (reading) return;
  reading = true;
  $("refresh").disabled = true;
  try {
    // In a static publication the runtime job is the only writer of this one file.
    const response = await fetch("./public_state.json", {cache: "no-store", credentials: "same-origin"});
    if (!response.ok) throw new Error("snapshot-unavailable");
    const d = await response.json();
    if (d?.project !== "ALFA" || d.schema_version !== 1 || d.mode !== "PAPER" ||
      typeof d.state_at !== "string" || !Number.isFinite(Date.parse(d.state_at))) throw new Error("snapshot-invalid");
    previous = d;
    display(d);
  } catch {
    put("health", "Оновлення недоступне", "degraded");
    $("notice").hidden = false;
    $("notice").textContent = previous ? "Показано попередній отриманий зріз. Перевірте час даних." :
      "Немає перевіреного зрізу ALFA PAPER. Сторінка не показує дані BZU і не підставляє нулі.";
  } finally {
    reading = false;
    $("refresh").disabled = false;
  }
}
$("origin").addEventListener("change", filtered);
$("refresh").addEventListener("click", refresh);
void refresh();
window.setInterval(() => { if (!document.hidden) void refresh(); }, 60_000);
