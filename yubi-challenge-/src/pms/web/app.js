"use strict";
const main = document.getElementById("main");
const side = document.getElementById("side");
const who = document.getElementById("who");
const logout = document.getElementById("logout");
let timer = null;
const stopTimer = () => { clearInterval(timer); timer = null; };

// All text goes through text nodes, so data can never be interpreted as markup.
const SVG_TAGS = ["svg", "path", "text", "line", "circle", "title", "rect"];
function el(tag, attrs, ...kids) {
  const node = SVG_TAGS.includes(tag)
    ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  node.append(...kids.flat(2).filter(x => x !== null && x !== undefined && x !== false)
    .map(x => x instanceof Node ? x : String(x)));
  return node;
}
const rs = p => (p < 0 ? "-₹" : "₹") + (Math.abs(p) / 100).toLocaleString("en-IN",
  {maximumFractionDigits: 0});
const price = p => "₹" + (p / 100).toFixed(2);
const pct = x => x === null || x === undefined ? "n/a" : (x * 100).toFixed(1) + "%";
const tone = x => x < 0 ? "bad" : "good";
const signed = x => el("span", {class: tone(x)}, (x > 0 ? "▲ " : x < 0 ? "▼ " : "") + pct(x));
const money = x => el("span", {class: tone(x)}, rs(x));
const pill = (text, kind) => el("span", {class: "pill " + (kind || text)}, text);
const card = (...kids) => el("div", {class: "card"}, ...kids);
const titled = (title, ...kids) => card(el("h3", {}, title), ...kids);
const note = text => el("p", {class: "note"}, text);
const grid = (...kids) => el("div", {class: "grid"}, ...kids);
const stat = (label, value, sub) => el("div", {class: "stat"}, el("small", {}, label),
  el("b", {}, value), sub ? el("small", {}, sub) : null);
const stats = (...kids) => el("div", {class: "stats"}, ...kids);
const table = (heads, rows) => rows.length
  ? el("table", {}, el("tr", {}, heads.map(h => el("th", {}, h))), rows)
  : note("Nothing to show.");
const row = (cells, attrs) => el("tr", attrs, cells.map(c => el("td", {}, c)));
const clean = s => s.replaceAll("_", " ");

async function api(path, body) {
  const res = await fetch(path, body === undefined ? {} :
    {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error), {status: res.status});
  return data;
}
const get = (path, params) => api(path + "?" + new URLSearchParams(params));

// ---- charts ------------------------------------------------------------
const PALETTE = ["var(--accent)", "var(--accent2)", "var(--pink)", "var(--warn)",
                 "var(--good)", "var(--bad)", "var(--mute)"];
const legend = items => el("div", {class: "legend"}, items.map(([name, color]) => {
  const dot = el("span", {class: "dot"});
  dot.style.background = color;
  return el("span", {class: "key"}, dot, name);
}));

function chart(series, opts = {}) {
  const {markers = [], first = 0, fmt = rs, area = true} = opts;
  const W = opts.width || 1000, H = opts.height || 280, L = 92;
  const all = series.flatMap(s => s.values).filter(v => v !== null);
  if (!all.length) return note("Not enough history for this chart.");
  const lo = Math.min(...all), hi = Math.max(...all);
  const n = Math.max(...series.map(s => (s.start || 0) + s.values.length));
  const x = i => L + i / Math.max(n - 1, 1) * (W - L - 10);
  const y = v => 10 + (1 - (v - lo) / (hi - lo || 1)) * (H - 40);
  const svg = el("svg", {viewBox: `0 0 ${W} ${H}`, role: "img"});
  for (let k = 0; k <= 4; k++) {
    const v = lo + (hi - lo) * k / 4;
    svg.append(el("line", {x1: L, x2: W, y1: y(v), y2: y(v), stroke: "var(--line)"}),
               el("text", {x: 0, y: y(v) + 4}, fmt(v)));
  }
  series.forEach((s, index) => {
    const start = s.start || 0, color = s.color || PALETTE[index];
    let d = "", pen = "M", first_i = null, last_i = null;
    s.values.forEach((v, i) => {
      if (v === null) { pen = "M"; return; }
      d += `${pen}${x(start + i)},${y(v)}`;
      pen = "L";
      first_i = first_i ?? i;
      last_i = i;
    });
    if (area && index === 0 && first_i !== null) {
      svg.append(el("path", {d: `${d}L${x(start + last_i)},${H - 30}L${x(start + first_i)},${H - 30}Z`,
                             fill: color, opacity: 0.12}));
    }
    svg.append(el("path", {d, fill: "none", stroke: color, "stroke-width": 2.2,
                           "stroke-dasharray": s.dash || ""}));
  });
  for (const m of markers) {
    svg.append(el("circle", {cx: x(m.day), cy: y(m.value), r: 4, fill: m.color},
                  el("title", {}, m.label)));
  }
  const cursor = el("line", {y1: 10, y2: H - 30, x1: -9, x2: -9, stroke: "var(--mute)"});
  svg.append(cursor, el("text", {x: L, y: H - 6}, "day " + first),
             el("text", {x: W - 60, y: H - 6}, "day " + (first + n - 1)));
  const readout = el("div", {class: "readout"});
  svg.addEventListener("pointermove", e => {
    const box = svg.getBoundingClientRect();
    const i = Math.round(((e.clientX - box.left) / box.width * W - L) / (W - L - 10) * (n - 1));
    if (i < 0 || i >= n) return;
    cursor.setAttribute("x1", x(i));
    cursor.setAttribute("x2", x(i));
    readout.textContent = `Day ${first + i}: ` + series.map(s => {
      const v = s.values[i - (s.start || 0)];
      return v === undefined || v === null ? "" : `${s.name ? s.name + " " : ""}${fmt(v)}`;
    }).filter(Boolean).join("   ");
  });
  return el("div", {}, readout, svg,
            series.length > 1 ? legend(series.map((s, i) => [s.name, s.color || PALETTE[i]])) : null);
}

function columns(values, labels, fmt = pct, W = 1000) {
  const H = 200, L = 70;
  const top = Math.max(0, ...values), bottom = Math.min(0, ...values);
  const y = v => 10 + (top - v) / (top - bottom || 1) * (H - 30);
  const step = (W - L) / Math.max(values.length, 1);
  const svg = el("svg", {viewBox: `0 0 ${W} ${H}`, role: "img"},
    el("line", {x1: L, x2: W, y1: y(0), y2: y(0), stroke: "var(--mute)"}),
    [top, 0, bottom].map(v => el("text", {x: 0, y: y(v) + 4}, fmt(v))));
  values.forEach((v, i) => svg.append(el("rect", {
    x: L + i * step + 2, y: Math.min(y(v), y(0)), width: Math.max(step - 4, 1),
    height: Math.max(Math.abs(y(v) - y(0)), 1), rx: 2,
    fill: v < 0 ? "var(--bad)" : "var(--good)"}, el("title", {}, `${labels[i]}: ${fmt(v)}`))));
  return svg;
}

function donut(data) {
  const entries = Object.entries(data).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const total = entries.reduce((a, [, v]) => a + v, 0) || 1;
  const svg = el("svg", {viewBox: "0 0 100 100", role: "img"});
  let turn = -0.25;
  entries.forEach(([name, v], i) => {
    const share = Math.min(v / total, 0.9999), a = turn * 2 * Math.PI;
    const b = (turn + share) * 2 * Math.PI;
    const at = (angle, r) => `${50 + r * Math.cos(angle)},${50 + r * Math.sin(angle)}`;
    const big = share > 0.5 ? 1 : 0;
    svg.append(el("path", {fill: PALETTE[i % PALETTE.length],
      d: `M${at(a, 48)}A48,48 0 ${big} 1 ${at(b, 48)}L${at(b, 28)}A28,28 0 ${big} 0 ${at(a, 28)}Z`},
      el("title", {}, `${name}: ${pct(v / total)}`)));
    turn += share;
  });
  const keys = entries.map(([name, v], i) => {
    const dot = el("span", {class: "dot"});
    dot.style.background = PALETTE[i % PALETTE.length];
    return el("div", {class: "key"}, dot, `${clean(name)} ${pct(v / total)}`);
  });
  return el("div", {class: "donut"}, svg, el("div", {}, keys));
}

function spark(values) {
  const lo = Math.min(...values), hi = Math.max(...values), n = values.length;
  const d = values.map((v, i) =>
    `${i ? "L" : "M"}${i / Math.max(n - 1, 1) * 160},${38 - (v - lo) / (hi - lo || 1) * 36}`).join("");
  const color = values[n - 1] >= values[0] ? "var(--good)" : "var(--bad)";
  return el("svg", {viewBox: "0 0 160 40"},
    el("path", {d, fill: "none", stroke: color, "stroke-width": 1.6}));
}

// ---- shared pieces ------------------------------------------------------
function why(d) {
  let text;
  if (d.kind === "REMEDIATE") {
    text = "The account was outside its mandate (" + d.breaches.join(", ") +
      "), so the system sold to bring it back.";
  } else {
    text = `${d.side === "BUY" ? "The holding was below" : "The holding was above"} ` +
      `its target weight of ${pct(d.target)}.`;
    if (d.risk_scale < 1) text += ` Risk budget was cut to ${pct(d.risk_scale)} after a drawdown.`;
  }
  if (d.llm_view) text += ` Gemini view ${d.llm_view}: ${d.llm_reason}`;
  if (d.blocked) text += ` The compliance gate limited the order: ${clean(d.blocked)} rule.`;
  return text;
}

const STANCE = {agrees: "ok", disagrees: "alert", neutral: "warn"};
const bubble = (agent, text, stance) => el("div", {class: "bubble"},
  el("b", {}, agent + " agent"), " ", stance ? pill(stance, STANCE[stance]) : null,
  el("div", {}, text));

// Rebuilt from the values each agent actually recorded; nothing here is free-form chat.
function discussion(d) {
  const lines = [];
  if (d.kind === "REMEDIATE") {
    lines.push(bubble("Compliance", `At the start of day ${d.day} the account broke: ` +
      d.breaches.map(clean).join(", ") + "."),
      bubble("Remediation", `I propose selling ${d.asked} ${d.id} to get back inside the mandate.`));
  } else {
    lines.push(bubble("Research", `${d.id} momentum score is ${d.signal}.`),
      bubble("News", d.news ? `Sentiment ${d.news}. ${(d.headlines || []).join(" ")}`
                            : "Nothing recent that changes my view."),
      bubble("Risk", d.risk_scale < 1
        ? `After the drawdown, use only ${pct(d.risk_scale)} of the risk budget.`
        : "Full risk budget is available."),
      bubble("Portfolio", `Target weight for ${d.id} is ${pct(d.target)} (risk rating ${d.rating}).`),
      bubble("Trader", `So I ${d.side === "BUY" ? "buy" : "sell"} ${d.asked} units.`));
    if (d.llm_view) lines.push(bubble("Gemini", `View ${d.llm_view}. ${d.llm_reason}`));
  }
  lines.push(bubble("Compliance", d.filled === d.asked ? `Approved all ${d.filled} units.`
    : d.filled ? `Only ${d.filled} of ${d.asked} units: ${clean(d.blocked)} rule.`
               : `Refused: ${clean(d.blocked)} rule.`),
    bubble("Auditor", d.filled ? "This fill is replayed and re-checked independently."
                               : "Nothing was traded, so there is nothing to audit."));
  return el("details", {}, el("summary", {}, "Agent discussion"), lines);
}

function decisionCard(d, extra) {
  const chips = [["Asked", d.asked], ["Filled", d.filled]];
  if (d.kind === "REBALANCE") {
    chips.push(["Signal", d.signal], ["News", d.news], ["Risk rating", d.rating],
               ["Target", pct(d.target)]);
  }
  if (extra) chips.push(...extra);
  return el("div", {class: `decision ${d.kind === "REMEDIATE" ? "REMEDIATE" : d.side}`},
    el("div", {class: "head"}, pill(d.side), `${d.id}`, el("small", {}, "day " + d.day),
       d.kind === "REMEDIATE" ? pill("forced by compliance", "REMEDIATE") : null,
       d.filled === 0 ? pill("refused", "alert") : d.filled < d.asked ? pill("cut", "warn") : null),
    el("div", {}, why(d)),
    el("div", {class: "chips"}, chips.map(([k, v]) => el("span", {class: "chip"}, `${k}: ${v}`))),
    discussion(d));
}

function pager(items, size, render) {
  const box = el("div");
  let shown = 0;
  const more = el("button", {onclick: () => add()}, "Show more");
  function add() {
    box.append(...items.slice(shown, shown + size).map(render));
    shown += size;
    more.hidden = shown >= items.length;
  }
  add();
  return el("div", {}, items.length ? box : note("Nothing to show."), more);
}

function download(name, rows) {
  const csv = rows.map(r => r.map(v => `"${String(v).replaceAll('"', '""')}"`).join(",")).join("\n");
  const link = el("a", {href: URL.createObjectURL(new Blob([csv], {type: "text/csv"})),
                        download: name});
  link.click();
  URL.revokeObjectURL(link.href);
}

const tradeCsv = (c, trades) => download(`${c.client}-trades.csv`, [
  ["day", "side", "instrument", "units", "price", "value", "fee", "realised", "type", "reason"],
  ...trades.map(t => [t.day, t.side, t.id, t.qty, t.price / 100, t.value / 100, t.fee / 100,
                      t.realised / 100, t.kind, why(t.why)])]);

const tradeTable = trades => table(
  ["Day", "Side", "Instrument", "Units", "Price", "Value", "Fee", "Realised P&L",
   "Units after", "Cash after", "Type"],
  trades.map(t => row([t.day, pill(t.side), t.id, t.qty, price(t.price), rs(t.value),
    price(t.fee), t.side === "SELL" ? money(t.realised) : "", t.units_after, rs(t.cash_after),
    t.kind === "REMEDIATE" ? pill("REMEDIATE") : "rebalance"])));

function headline(c) {
  const r = c.report;
  return stats(
    stat("Net capital invested", rs(r.capital), "no deposits or withdrawals"),
    stat("Current value", rs(r.nav), "cash " + rs(c.cash)),
    stat("Net profit", money(r.profit), `realised ${rs(r.realised)}, open ${rs(r.unrealised)}`),
    stat("TWRR (total)", signed(r.twrr.at(-1)), `over ${r.twrr.length} trading days`),
    stat("XIRR (per year)", r.xirr.length ? signed(r.xirr.at(-1)) : "n/a", "252 days = 1 year"),
    stat("Fees paid", rs(r.fees), "already inside profit"),
    stat("Trades", r.trades.length, `${r.breaches.length} breach days`),
    stat("Worst drawdown", pct(Math.min(...c.drawdown)), "from peak value"));
}

function performanceCharts(c) {
  const r = c.report;
  return [
    titled("Account value against capital invested", chart([
      {name: "Value", values: c.nav_history},
      {name: "Capital", values: c.nav_history.map(() => r.capital), dash: "6 5"}])),
    grid(titled("Net profit", chart([{values: r.profit_series, color: "var(--good)"}], {width: 520})),
         titled("TWRR, cumulative", chart([{values: r.twrr, color: "var(--accent2)"}], {fmt: pct, width: 520}))),
    grid(titled("XIRR, annualised to date",
           chart([{values: r.xirr, color: "var(--pink)"}], {fmt: pct, first: r.xirr_start, width: 520}),
           note("Starts after 63 days. With no deposits or withdrawals, XIRR is the same " +
                "return as TWRR expressed per year.")),
         titled("Drawdown from peak",
           chart([{values: c.drawdown, color: "var(--bad)"}], {fmt: pct, width: 520}))),
    titled("Return by 21-day period",
      columns(r.monthly, r.monthly.map((_, i) => "Period " + (i + 1)))),
    titled("Profit by instrument (realised plus open)", (() => {
      const sorted = Object.entries(r.by_instrument).sort((a, b) => b[1] - a[1]);
      return columns(sorted.map(e => e[1]), sorted.map(e => e[0]), rs);
    })(), note("Hover a bar to see the instrument.")),
    titled("Accrued coupon income (estimate)",
      chart([{values: r.income, color: "var(--warn)"}]),
      note(`Estimate only, assuming ${pct(r.coupon_rates.GOVT)} a year on government and ` +
           `${pct(r.coupon_rates.CORP_DEBT)} on corporate debt. The simulation does not pay ` +
           "coupons, so this is NOT in cash, value or profit."))];
}

function complianceView(c) {
  const r = c.report, limited = c.decisions.filter(d => d.blocked);
  const over = c.limits.filter(l => l.used > l.limit);
  return [
    stats(stat("Breach days (market driven)", r.breaches.length),
          stat("Left open after trading", new Set(c.unresolved.map(u => u.day)).size),
          stat("Forced sales", r.trades.filter(t => t.kind === "REMEDIATE").length),
          stat("Limits over right now", over.length)),
    titled("Limit usage today", table(["Limit", "Used", "Maximum", "Headroom", "Status"],
      c.limits.map(l => {
        const f = l.kind === "risk" ? v => (v * 100).toFixed(2) : pct;
        const share = l.limit ? l.used / l.limit : 0;
        return row([clean(l.name), f(l.used), f(l.limit), f(l.limit - l.used),
          share > 1 ? pill("breached", "alert") : share > 0.9 ? pill("close", "warn")
                                                              : pill("ok")]);
      }))),
    titled("Trade rules and how to reduce breach impact",
      table(["Rule", "What it says", "How to lower the risk (suggestion)"],
        Object.values(r.rules).map(v => el("tr", {}, el("td", {}, v.name),
          el("td", {class: "wrap"}, v.rule), el("td", {class: "wrap"}, v.reduce))))),
    titled(`Breach by breach (${r.breaches.length})`,
      pager([...r.breaches].reverse(), 15, b => el("div", {class: "decision REMEDIATE"},
        el("div", {class: "head"}, "Day " + b.day,
          b.still_open.length ? pill("still open after trading", "alert") : pill("fixed same day", "ok")),
        el("div", {}, "Breached: " + b.keys.map(clean).join(", ")),
        el("div", {}, b.sales.length
          ? "Action: " + b.sales.map(s => `sold ${s.qty} ${s.id} (${rs(s.value)}, ` +
              `profit ${rs(s.realised)})`).join("; ")
          : "Action: no sale was possible that day (halted, liquidity or already within rules)."),
        b.still_open.length ? el("div", {class: "bad"}, "Still open: " + b.still_open.join(", ")) : null,
        b.rules.map(k => r.rules[k] ? el("div", {}, el("small", {},
          `${r.rules[k].name}: ${r.rules[k].reduce}`)) : null)))),
    titled(`Orders the gate cut or refused (${limited.length})`,
      pager([...limited].reverse(), 10, d => decisionCard(d)))];
}

// ---- market -------------------------------------------------------------
function marketView(instruments, client) {
  const days = instruments[0].prices.length;
  const held = new Map((client?.holdings || []).map(h => [h.id, h.qty]));
  let day = days - 1, span = 252, kind = "ALL", chosen = null;
  const tiles = el("div", {class: "tiles"}), detail = el("div"), head = el("div");
  const slider = el("input", {type: "range", min: 1, max: days - 1, value: day,
    oninput: () => { day = +slider.value; draw(); }});
  const play = el("button", {class: "primary", onclick: () => {
    if (timer) { stopTimer(); play.textContent = "▶ Play replay"; return; }
    if (day >= days - 1) day = 1;
    play.textContent = "❚❚ Pause";
    timer = setInterval(() => {
      day = Math.min(day + 1, days - 1);
      slider.value = day;
      draw();
      if (day >= days - 1) { stopTimer(); play.textContent = "▶ Play replay"; }
    }, 300);
  }}, "▶ Play replay");
  const range = el("select", {onchange: () => { span = +range.value; draw(); open(chosen); }},
    el("option", {value: 252}, "52 weeks"), el("option", {value: 504}, "2 years"));
  const filter = el("select", {onchange: () => { kind = filter.value; draw(); }},
    ["ALL", "EQUITY", "CORP_DEBT", "GOVT", ...(client ? ["MY HOLDINGS"] : [])]
      .map(k => el("option", {}, k)));
  function draw() {
    const mine = instruments.reduce((a, i) => a + (held.get(i.id) || 0) * i.prices[day], 0);
    head.replaceChildren(el("p", {class: "readout"}, `Replay day ${day} of ${days - 1}` +
      (client ? `   ·   today's holdings at that day's prices: ${rs(mine)}` : "")));
    tiles.replaceChildren(...instruments.filter(i => kind === "ALL" || i.asset_class === kind ||
        (kind === "MY HOLDINGS" && held.has(i.id))).map(i => {
      const path = i.prices.slice(Math.max(0, day + 1 - span), day + 1);
      const move = i.prices[day] / i.prices[day - 1] - 1;
      return el("button", {class: "tile" + (held.has(i.id) ? " held" : ""), onclick: () => open(i)},
        el("b", {}, i.id), " ", el("small", {}, `${i.sector}`),
        el("div", {}, price(i.prices[day]) + "  ", signed(move)), spark(path),
        el("small", {}, "period "), signed(i.prices[day] / path[0] - 1));
    }));
  }
  async function open(i) {
    if (!i) return;
    chosen = i;
    const from = Math.max(0, i.prices.length - span);
    const trades = (client?.report.trades || []).filter(t => t.id === i.id && t.day >= from);
    const {bands} = await get("/api/outlook", {instrument: i.id}).catch(() => ({bands: null}));
    const history = i.prices.slice(from);
    detail.replaceChildren(titled(`${i.id} · ${clean(i.asset_class)} · ${i.sector} · ${i.issuer}`,
      stats(stat("Last", price(i.prices.at(-1))), stat("52-week high", price(i.high)),
            stat("52-week low", price(i.low)), stat("Risk rating", i.rating + " of 5"),
            stat("Status", i.tradable ? "trading" : "halted")),
      chart([{values: history}], {first: from, fmt: price, markers: trades.map(t => ({
        day: t.day - from, value: i.prices[t.day],
        color: t.side === "BUY" ? "var(--good)" : "var(--bad)",
        label: `day ${t.day}: ${t.side} ${t.qty}`}))}),
      bands ? [el("h4", {}, "Scenario range for the next 63 days (not a prediction)"),
        chart([{name: "median", values: bands.p50}, {name: "5th percentile", values: bands.p5,
                dash: "4 4", color: "var(--bad)"}, {name: "95th percentile", values: bands.p95,
                dash: "4 4", color: "var(--good)"}], {fmt: price, area: false, height: 220})] : null,
      el("h4", {}, "Latest simulated news"),
      table(["Day", "Headline"], [...i.news].reverse().map(s => row([s.day, s.headline])))));
    detail.scrollIntoView({behavior: "smooth"});
  }
  draw();
  return [card(el("div", {class: "bar"}, play, slider, range, filter),
    note("A replay of SIMULATED days. These are not live market prices." +
         (client ? " Outlined tiles are held by this account. Click a tile for detail." :
                   " Click a tile for detail.")), head, tiles), detail];
}

// ---- client views -------------------------------------------------------
let isAdmin = false;
const views = {
  Live: c => liveView(c.client, isAdmin),
  "Ask Gemini": c => {
    const log = el("div");
    const input = el("input", {placeholder: "Ask about this account", maxlength: 500, size: 60});
    const button = el("button", {class: "primary"}, "Ask");
    async function ask(question) {
      if (!question.trim() || button.disabled) return;
      button.disabled = true;
      const waiting = note("Gemini is thinking...");
      log.prepend(waiting);
      let reply;
      try {
        reply = (await api("/api/ask", {id: c.client, question})).answer;
      } catch (err) { reply = err.message; }
      waiting.remove();
      button.disabled = false;
      log.prepend(el("div", {}, el("p", {}, el("b", {}, "You: " + question)),
                     bubble("Gemini", reply)));
    }
    return [titled("Ask Gemini about this account",
      note("Your SIMULATED account data is sent to Google's Gemini API. Answers can be wrong: " +
           "check them against the Trades and Compliance tabs."),
      el("div", {class: "bar"}, ["Why was my last trade made?", "Which rule am I closest to?",
          "What breaches happened and how were they fixed?"]
        .map(q => el("button", {onclick: () => ask(q)}, q))),
      el("form", {onsubmit: e => { e.preventDefault(); ask(input.value); input.value = ""; }},
        input, button), log)];
  },
  Summary(c) {
    return [headline(c),
      titled("Account value", chart([{values: c.nav_history}], {
        markers: c.report.trades.filter(t => t.kind === "REMEDIATE").map(t => ({
          day: t.day, value: c.nav_history[t.day], color: "var(--warn)",
          label: `day ${t.day}: forced sale of ${t.id}`}))}),
        note("Orange dots mark forced sales.")),
      grid(titled("Asset allocation", donut(c.allocation)),
           titled("Sector allocation", donut(c.sector_mix))),
      titled("Latest decisions", c.decisions.slice(-5).reverse().map(d => decisionCard(d)))];
  },
  Performance: c => [headline(c), ...performanceCharts(c)],
  Holdings(c) {
    const r = c.report, prices = new Map(market.map(i => [i.id, i.prices.slice(-252)]));
    return [titled("Holdings", table(["Instrument", "Class", "Sector", "Units", "Price", "Cost",
        "Value", "Open P&L", "Weight", "21 days", "52 weeks", "Rating"],
      c.holdings.map(h => row([h.id + (h.tradable ? "" : " (halted)"), clean(h.asset_class),
        h.sector, h.qty, price(h.price), rs(r.positions[h.id].cost), rs(h.value),
        money(r.positions[h.id].unrealised), pct(h.weight), signed(h.change_21d),
        spark(prices.get(h.id)), h.rating])))),
      note("This system manages equities, corporate bonds and government securities. It does " +
           "not model futures, options, mutual funds or physical assets.")];
  },
  "Market replay": c => marketView(market, c),
  Trades(c) {
    const trades = [...c.report.trades].reverse();
    return [card(el("div", {class: "bar"},
        el("button", {class: "primary", onclick: () => tradeCsv(c, c.report.trades)},
           "Download all trades (CSV)")),
      pager(chunks(trades, 40), 1, group => tradeTable(group)))];
  },
  Decisions(c) {
    const box = el("div");
    const pick = el("select", {onchange: () => draw()},
      ["All decisions", "Buys", "Sells", "Forced by compliance", "Cut or refused"]
        .map(x => el("option", {}, x)));
    const search = el("input", {placeholder: "instrument, e.g. EQ05", oninput: () => draw()});
    function draw() {
      const tests = {"Buys": d => d.side === "BUY", "Sells": d => d.side === "SELL",
        "Forced by compliance": d => d.kind === "REMEDIATE", "Cut or refused": d => d.blocked};
      const found = c.decisions.filter(tests[pick.value] || (() => true))
        .filter(d => d.id.includes(search.value.trim().toUpperCase())).reverse();
      box.replaceChildren(note(found.length + " decisions"), pager(found, 20, d => decisionCard(d)));
    }
    draw();
    return [el("div", {class: "bar"}, pick, search), box];
  },
  Compliance: complianceView,
  "Trade desk"(c) { return tradeDesk(c); },
  Rules(c) {
    const box = el("div", {}, note("Loading..."));
    get("/api/sandbox", {id: c.client}).then(s => {
      const m = s.mandate, caps = Object.entries(m.class_caps)
        .map(([k, v]) => `${clean(k)} ${pct(v)}`).join(", ");
      const lines = [
        ["Suitability", `Rating ${m.max_rating} or safer. Banned sectors: ` +
          `${m.restricted_sectors.join(", ") || "none"}. Banned issuers: ` +
          `${m.restricted_issuers.join(", ") || "none"}.`, "unsuitable"],
        ["Asset class caps", caps, "class"], ["Sector cap", pct(m.sector_cap) +
          " per non-government sector", "sector"],
        ["Issuer cap", pct(m.issuer_cap) + " per non-government issuer", "issuer"],
        ["Average risk", "Value-weighted rating at most " + m.max_avg_risk, "risk"],
        ["Minimum cash", pct(m.min_cash), "cash"]];
      const r = c.report.rules;
      box.replaceChildren(
        titled(`Rules for ${c.client} (${m.profile})`, table(
          ["Rule", "This account's limit", "Why it exists", "How to stay clear"],
          lines.map(([name, limit, key]) => el("tr", {}, el("td", {}, name),
            el("td", {class: "wrap"}, limit), el("td", {class: "wrap"}, r[key].rule),
            el("td", {class: "wrap"}, r[key].reduce))))),
        titled("Trading rules for everyone", el("ul", {},
          ["No short selling and no overdraft.", "Quantities in whole lots.",
           "At most 10% of an instrument's average daily volume per day, shared by all accounts.",
           `Traded value in any 21 days at most ${pct(m.turnover)} of account value.`,
           "Halted instruments cannot be traded.", "A 10 basis point fee on every trade."]
            .map(t => el("li", {}, t)))),
        titled("How a breach is avoided and repaired", el("ol", {},
          ["Targets aim at 90% of each cap, leaving room for price moves.",
           "Before any trade the gate re-computes every limit as if it had happened.",
           "A buy that would break a rule is cut down or refused.",
           "Every day each account is checked; price moves or downgrades can break a limit.",
           "The remediation agent then sells: unsuitable holdings first, then the riskiest.",
           "If a sale is impossible (halt or liquidity), it stays logged until it can be made.",
           "The auditor replays every fill with separate code."].map(t => el("li", {}, t)))));
    }).catch(err => box.replaceChildren(el("p", {class: "bad"}, err.message)));
    return [box];
  },
  Outlook(c) {
    const f = c.forecast, n = c.next, out = [];
    if (f) {
      const history = c.nav_history.slice(-126), start = history.length - 1;
      out.push(titled(`How the value could move over the next ${f.horizon} trading days`,
        chart([{name: "history", values: history},
               {name: "95th", values: f.p95, start, dash: "4 4", color: "var(--good)"},
               {name: "median", values: f.p50, start, color: "var(--mute)"},
               {name: "5th", values: f.p5, start, dash: "4 4", color: "var(--bad)"}],
              {first: c.nav_history.length - history.length, area: false}),
        stats(stat("Poor case (5th)", rs(f.p5.at(-1))), stat("Middle", rs(f.p50.at(-1))),
              stat("Good case (95th)", rs(f.p95.at(-1))),
              stat("Range held in past", `${f.backtest_hits} of ${f.backtest_trials}`)),
        note("Resampled from past returns of today's mix. Not a prediction or advice.")));
    }
    out.push(titled("Likely next trades (assumes prices do not move)",
      table(["Side", "Instrument", "Units", "Value", "Type", "Target"],
        n.orders.map(o => row([pill(o.side), o.id, o.qty, rs(o.value), o.kind, pct(o.target)])))),
      titled("Preset shocks on today's holdings",
        table(["Scenario", "Value change", "Limits breached", "Sales proposed", "Sale value"],
          c.scenarios.map(s => row([s.name, signed(s.change), s.breaches, s.sells,
                                    rs(s.sell_value)])))));
    return out;
  },
  Simulator(c) {
    const out = el("div");
    const targets = ["ALL", "EQUITY", "CORP_DEBT", "GOVT", ...c.sectors,
                     ...c.holdings.map(h => h.id)];
    const target = el("select", {}, targets.map(t => el("option", {}, t)));
    const change = el("input", {type: "number", value: -15, min: -90, max: 100});
    const down = el("input", {type: "number", value: 1, min: 0, max: 4});
    const orders = list => table(["Side", "Instrument", "Units", "Value", "Type"],
      list.map(o => row([pill(o.side), o.id, o.qty, rs(o.value), o.kind])));
    const run = async e => {
      e.preventDefault();
      try {
        const r = await get("/api/event", {id: c.client, target: target.value,
                                           price: change.value, downgrade: down.value});
        out.replaceChildren(el("h4", {}, "Invented headlines"),
          el("ul", {}, r.headlines.map(h => el("li", {}, h))),
          stats(stat("Value before", rs(r.impact.nav_before)),
                stat("Value after", rs(r.impact.nav_after),
                     signed(r.impact.nav_after / r.impact.nav_before - 1)),
                stat("Limits breached", r.impact.breaches.length,
                     r.impact.breaches.join(", ") || "none")),
          grid(titled("Decisions without the event", orders(r.before)),
               titled("Decisions with the event", orders(r.after))));
      } catch (err) { out.replaceChildren(el("p", {class: "bad"}, err.message)); }
    };
    return [titled("Invent an event and compare the decisions",
      note("Hypothetical. Nothing here changes the account."),
      el("form", {onsubmit: run}, "Target", target, "Price change %", change,
         "Rating notches down", down, el("button", {class: "primary"}, "Simulate")), out)];
  },
  News(c) {
    const out = [titled("Simulated news on instruments this account has traded",
      note("Invented stories about invented companies."),
      pager(chunks([...c.news].reverse(), 25), 1, group => table(
        ["Day", "Instrument", "Mood", "Headline"], group.map(s => row([s.day, s.id,
          pill(s.sentiment < 0 ? "negative" : "positive", s.sentiment < 0 ? "alert" : "ok"),
          s.headline])))))];
    const box = titled("Real sector headlines", note(c.live_news
      ? "Live web headlines about the sector, NOT these simulated companies. No effect on trades."
      : "Off. Restart with --news to enable (needs internet)."));
    for (const s of c.live_news ? c.sectors : []) {
      const list = el("ul");
      box.append(el("button", {onclick: async () => {
        try {
          const r = await get("/api/news", {id: c.client, sector: s});
          list.replaceChildren(...r.items.map(i => el("li", {}, el("a",
            {href: i.link, target: "_blank", rel: "noopener noreferrer"}, i.title))));
        } catch (err) { list.replaceChildren(el("li", {}, err.message)); }
      }}, "Load " + s), list);
    }
    return [...out, box];
  },
  "Full report"(c) {
    const r = c.report;
    return [card(el("div", {class: "bar"},
        el("button", {class: "primary", onclick: () => window.print()}, "Print or save as PDF"),
        el("button", {onclick: () => tradeCsv(c, r.trades)}, "Trades CSV")),
        el("h2", {}, `Portfolio report: ${c.client} (${c.profile})`),
        note(`Simulated data. ${c.nav_history.length} trading days.`)),
      headline(c), ...performanceCharts(c),
      grid(titled("Asset allocation", donut(c.allocation)),
           titled("Sector allocation", donut(c.sector_mix))),
      titled("Compliance summary", table(["Day", "Breached", "Forced sales", "Still open"],
        r.breaches.map(b => row([b.day, b.keys.join(", "),
          b.sales.map(s => `${s.id} x${s.qty}`).join(", "), b.still_open.join(", ") || "none"])))),
      titled(`Every trade (${r.trades.length})`, tradeTable(r.trades))];
  },
};
const chunks = (items, size) => Array.from({length: Math.ceil(items.length / size)},
  (_, i) => items.slice(i * size, (i + 1) * size));
let market = [];

// ---- paper trading ------------------------------------------------------
function tradeDesk(c) {
  const status = el("div"), result = el("div"), message = el("div");
  const pick = el("select", {}, market.map(i => el("option", {value: i.id},
    `${i.id} · ${i.sector} · ${price(i.prices.at(-1))} · rating ${i.rating}`)));
  const sideBox = el("select", {}, el("option", {}, "BUY"), el("option", {}, "SELL"));
  const qty = el("input", {type: "number", min: 1, step: 1, value: 10});
  const order = () => ({id: c.client, instrument: pick.value, side: sideBox.value,
                        qty: Number(qty.value)});
  const fail = err => result.replaceChildren(el("p", {class: "bad"}, err.message));

  async function refresh() {
    const s = await get("/api/sandbox", {id: c.client});
    status.replaceChildren(stats(
      stat("Paper cash", rs(s.cash)), stat("Paper value", rs(s.nav)),
      stat("Change from your trades", money(s.nav - s.original_nav), "fees only, until prices move"),
      stat("Open breaches", s.breaches.length, s.breaches.join(", ") || "none"),
      stat("Auditor re-check", s.audit_violations.length ? "FAILED" : "clean")),
      titled("Your paper trades", table(["Side", "Instrument", "Units", "Price", "Fee"],
        [...s.fills].reverse().map(f => row([pill(f.side), f.instrument_id, f.qty,
          price(f.price), price(f.fee)])))));
  }

  let last = null;  // the preview the user is confirming

  async function preview() {
    message.replaceChildren();
    try {
      const o = order(), p = await get("/api/preview", o);
      last = p;
      const compare = (name, a, b) => row([name, a, b]);
      result.replaceChildren(
        card(el("h3", {}, `${o.side} ${o.qty} ${o.instrument}: `,
               pill(p.allowed ? "allowed" : "refused", p.allowed ? "ok" : "alert")),
          el("p", {}, p.message),
          el("p", {}, `Most you can ${o.side.toLowerCase()} right now: ${p.max_qty} units ` +
            `(lot size ${p.lot}).`),
          p.max_qty && p.max_qty !== o.qty ? el("button", {onclick: () => {
            qty.value = p.max_qty; preview(); }}, `Use ${p.max_qty}`) : null,
          p.allowed ? el("button", {class: "primary", onclick: place},
            `Confirm ${o.side} for ${rs(p.value)} + fee ${price(p.fee)}`) : null),
        grid(titled("Immediate result", table(["", "Before", "After"], [
            compare("Cash", rs(p.before.cash), rs(p.after.cash)),
            compare("Units held", p.before.units, p.after.units),
            compare("Weight", pct(p.before.weight), pct(p.after.weight)),
            compare("Account value", rs(p.before.nav), rs(p.after.nav)),
            compare("Average risk", p.before.risk.toFixed(2), p.after.risk.toFixed(2)),
            compare("Breaches", p.before.breaches.join(", ") || "none",
                    p.after.breaches.join(", ") || "none")]),
            p.allowed ? null : note("Refused, so nothing would change.")),
          titled("Every rule checked", table(["Rule", "Result", "Numbers"],
            p.checks.map(k => row([k.name, pill(k.ok ? "pass" : "fail", k.ok ? "ok" : "alert"),
                                   k.detail]))))),
        titled("What the agents say", note("Generated from each agent's current numbers. " +
          "Only Compliance can stop your order."),
          p.opinions.map(a => bubble(a.agent, a.text, a.stance))),
        grid(titled("If you invest: this position in 63 trading days",
            p.outlook ? stats(stat("Worth now", rs(p.position_now)),
              stat("Poor case (5th)", rs(p.outlook.p5)), stat("Middle", rs(p.outlook.p50)),
              stat("Good case (95th)", rs(p.outlook.p95))) : note("Not enough history."),
            note("Resampled from past price moves. Not a prediction or advice.")),
          titled("What if something happens straight after", table(
            ["Event for this instrument", "Account change", "Breaches it would cause"],
            p.shocks.map(s => row([s.name, money(s.change), s.breaches.join(", ") || "none"]))))));
    } catch (err) { fail(err); }
  }

  async function place() {
    try {
      const r = await api("/api/order", order());
      const p = last;
      await refresh();
      result.replaceChildren();
      message.replaceChildren(card(el("b", {class: r.filled ? "good" : "bad"}, r.message),
        r.filled && p ? el("p", {}, `Cash ${rs(p.before.cash)} → ${rs(p.after.cash)}. ` +
          `Units ${p.before.units} → ${p.after.units}. Weight ${pct(p.before.weight)} → ` +
          `${pct(p.after.weight)}. Average risk ${p.before.risk.toFixed(2)} → ` +
          `${p.after.risk.toFixed(2)}.`) : null));
    } catch (err) { fail(err); }
  }

  const form = el("form", {onsubmit: e => { e.preventDefault(); preview(); }},
    "Instrument", pick, sideBox, "Units", qty,
    el("button", {class: "primary"}, "Preview"),
    el("button", {type: "button", onclick: async () => {
      try {
        await api("/api/reset", {id: c.client});
        await refresh();
        result.replaceChildren();
        message.replaceChildren(card("Paper trades cleared."));
      } catch (err) { fail(err); }
    }}, "Reset my paper trades"));
  refresh().catch(fail);
  return [titled("Paper trade desk",
    note("Practice trading at the last simulated price, after the two-year run. No real money. " +
         "It does not change the other tabs."), form), status, message, result];
}

// ---- live simulated market ----------------------------------------------
function liveView(client, admin) {
  const top = el("div"), line = el("div"), tape = el("div"), mine = el("div"),
        tiles = el("div", {class: "tiles"}), newsBox = el("div"), problem = el("div");
  let seen = -1, busy = false, met = null;
  const committee = el("div"), status = el("div");
  const control = (action, interval) => api("/api/live", {action, interval})
    .then(() => { seen = -1; return update(); })
    .catch(err => problem.replaceChildren(el("p", {class: "bad"}, err.message)));

  async function update() {
    if (busy) return;
    busy = true;
    try {
      const s = await get("/api/live", client ? {id: client} : {});
      if (!s.available) {
        top.replaceChildren(note("Live mode needs the built-in market generator."));
        return;
      }
      problem.replaceChildren();
      const g = s.llm;
      status.replaceChildren(note(!g
        ? "Gemini agents are off. Set GEMINI_API_KEY and restart to turn them on."
        : `Gemini agents: ${g.thinking ? "discussing now..." : "waiting"} · meeting ` +
          `${g.meetings} of ${g.limit} · every ${g.every} sessions. ${g.error}`));
      if (g?.minutes && g.minutes.day !== met) {
        met = g.minutes.day;
        const say = (agent, list) => list.map(v =>
          bubble(agent, `${v.id}: view ${v.view.toFixed(1)}. ${v.reason}`));
        committee.replaceChildren(titled(`Gemini committee, session ${met}`,
          el("h4", {}, "1. Analyst proposes"), say("Gemini analyst", g.minutes.analyst),
          el("h4", {}, "2. Risk critic challenges"),
          g.minutes.critic.length ? say("Gemini critic", g.minutes.critic) : note("No objections."),
          el("h4", {}, "3. Applied (the more cautious view wins)"),
          table(["Instrument", "View", "Reason"], g.minutes.final.map(v =>
            row([v.id, v.view.toFixed(1), v.reason]))),
          note("Views rank instruments and can block buying. Compliance still checks every order.")));
      }
      if (!g?.minutes && met !== null) { met = null; committee.replaceChildren(); }
      top.replaceChildren(
        el("p", {class: "readout"}, pill(s.running ? "● LIVE" : "PAUSED", s.running ? "ok" : "warn"),
          `  Simulated session ${s.day} · new prices every ${s.interval}s · ` +
          `next rebalance in ${s.next_rebalance} session(s)`),
        stats(stat(client ? "Account value" : "All accounts", rs(s.nav),
                   signed(s.nav / s.start_nav - 1)),
              stat("Gain since live began", money(s.nav - s.start_nav), `${s.tick} sessions`),
              stat("Live trades", s.trades, `${s.forced} forced by compliance`),
              stat("Limits over right now", s.breaches.length,
                   s.breaches.slice(0, 3).map(b => `${client ? "" : b.client + " "}${b.key}`)
                     .join(", ") || "none"),
              stat("Auditor violations", s.violations,
                   s.audited_through ? `checked to session ${s.audited_through} of live`
                                     : "first check after 10 sessions")));
      line.replaceChildren(titled(client ? "Value, last 200 sessions"
                                         : "Total value, last 200 sessions",
        chart([{values: s.series}], {first: s.day - s.series.length + 1, height: 220})));
      tiles.replaceChildren(...s.instruments.map(i => el("div",
        {class: "tile" + (s.account?.holdings.some(h => h.id === i.id) ? " held" : "")},
        el("b", {}, i.id), " ", el("small", {}, i.tradable ? i.sector : "HALTED"),
        el("div", {}, price(i.price) + "  ", signed(i.change)), spark(i.spark),
        el("small", {}, "since live began "), signed(i.since))));
      if (s.account) {
        mine.replaceChildren(titled(`Holdings now · cash ${rs(s.account.cash)}`,
          table(["Instrument", "Units", "Value", "Last move"], s.account.holdings.map(h =>
            row([h.id, h.units, rs(h.value), signed(h.change)])))));
      }
      newsBox.replaceChildren(titled("Simulated news wire", table(["Session", "Headline"],
        s.news.map(n => row([n.day, n.headline])))));
      if (s.decision_count !== seen) {  // redraw only on new trades, so open panels stay open
        seen = s.decision_count;
        tape.replaceChildren(titled("Order tape: filled, cut and refused, newest first",
          s.decisions.length ? s.decisions.map(d =>
              decisionCard(d, client ? null : [["Client", d.client]]))
            : note("Waiting for the first trade. Rebalances happen every 5 sessions.")));
      }
    } catch (err) {
      problem.replaceChildren(el("p", {class: "bad"}, err.message));
      if (err.status === 401) stopTimer();
    } finally { busy = false; }
  }

  const speed = el("select", {onchange: () => control("speed", Number(speed.value))},
    [3, 5, 10].map(n => el("option", {value: n}, `every ${n} seconds`)));
  speed.value = "5";
  const buttons = admin ? el("div", {class: "bar"},
    el("button", {class: "primary", onclick: () => control("resume")}, "▶ Resume"),
    el("button", {onclick: () => control("pause")}, "❚❚ Pause"),
    el("button", {onclick: () => control("reset")}, "Restart live"),
    el("button", {onclick: () => control("meet")}, "Ask Gemini agents now"), speed) : null;
  stopTimer();
  update();
  timer = setInterval(() => document.contains(top) ? update() : stopTimer(), 1500);
  return [card(note("A continuing SIMULATION, not real market data. The same agents and " +
    "compliance gate trade as new prices arrive. Your two-year results are not changed."),
    buttons, top, status, problem), line, committee, tape, mine, titled("Prices", tiles), newsBox];
}

// ---- navigation ---------------------------------------------------------
function menu(items, active) {
  side.replaceChildren(...items.map(([name, action]) =>
    el("button", {"data-tab": name, class: name === active ? "on" : "", onclick: action}, name)));
}

async function showClient(id, admin) {
  stopTimer();
  main.replaceChildren(card("Loading..."));
  isAdmin = admin;
  const c = await get("/api/client", {id});
  const body = el("div");
  function open(name) {
    stopTimer();
    menu([...(admin ? [["← All clients", showAdmin]] : []),
          ...Object.keys(views).map(n => [n, () => open(n)])], name);
    body.replaceChildren(...views[name](c).flat());
    window.scrollTo(0, 0);
  }
  main.replaceChildren(el("h2", {}, `${c.client} · ${c.profile}`), body);
  open("Summary");
}

function showLive() {
  stopTimer();
  adminMenu("Live market");
  main.replaceChildren(el("h2", {}, "Live market, all accounts"), ...liveView(null, true));
}

const adminMenu = active => menu([["Clients", showAdmin], ["Live market", showLive],
                                  ["Market replay", showMarket],
                                  ["System & logs", showSystem]], active);

async function showAdmin() {
  stopTimer();
  adminMenu("Clients");
  const data = await api("/api/overview");
  const sum = key => data.clients.reduce((a, c) => a + c[key], 0);
  const profit = sum("nav") - sum("capital");
  const byProfile = {};
  for (const c of data.clients) byProfile[c.profile] = (byProfile[c.profile] || 0) + c.nav;
  main.replaceChildren(el("h2", {}, "All clients"),
    stats(stat("Accounts", data.clients.length), stat("Net capital", rs(sum("capital"))),
          stat("Current value", rs(sum("nav"))), stat("Net profit", money(profit),
          pct(profit / sum("capital"))), stat("Trade violations (audit)", data.violations)),
    grid(titled("Value by risk profile", donut(byProfile)),
         titled("Return by client", columns(data.clients.map(c => c.ret),
                                            data.clients.map(c => c.client), pct, 520))),
    card(table(["Client", "Profile", "Capital", "Value", "Net profit", "Return", "Trend",
                "Open breaches"],
      data.clients.map(c => row([c.client, c.profile, rs(c.capital), rs(c.nav),
        money(c.nav - c.capital), signed(c.ret), spark(c.history),
        c.breaches ? pill(c.breaches, "alert") : pill("0", "ok")],
        {class: "pick", tabindex: 0, onclick: () => showClient(c.client, true),
         onkeydown: e => e.key === "Enter" && showClient(c.client, true)})))));
}

function showMarket() {
  stopTimer();
  adminMenu("Market replay");
  main.replaceChildren(el("h2", {}, `All ${market.length} simulated instruments`),
                       ...marketView(market));
}

async function showSystem() {
  stopTimer();
  adminMenu("System & logs");
  main.replaceChildren(card("Loading..."));
  const s = await api("/api/system");
  main.replaceChildren(el("h2", {}, "System, compliance and logs"),
    stats(stat("Trade violations (audit)", s.violations),
          stat("Fills / proposals", `${s.fills} / ${s.proposals}`),
          stat("Market-driven breach days", s.breach_days),
          stat("Left after trading", s.unresolved_days), stat("Open now", s.open_now)),
    titled("Average account value by profile (start = 1.00)",
      chart(Object.keys(s.index).map(n => ({name: n, values: s.index[n]})),
            {fmt: v => v.toFixed(2), area: false})),
    grid(titled("Forecast accuracy check", el("p", {},
           `The 90% range contained the outcome in ${s.coverage.hits} of ${s.coverage.trials} ` +
           "account-periods. These overlap heavily, so they are not independent.")),
         titled("Gemini strategy agent", el("p", {}, s.llm
           ? `${s.llm.model}: ${s.llm.api_calls} API calls, ${s.llm.cache_hits} from cache, ` +
             `${s.llm.fallbacks} fell back to rules. ${s.llm.last_error}`
           : "Off. Start with --llm to enable.")),
         titled("Gate interventions", table(["Rule", "Orders cut or refused"],
           Object.entries(s.gate).map(([k, v]) => row([clean(k), v])))),
         titled("Cache and queue", el("p", {}, `${s.cache.cached} cached, ${s.cache.queued} ` +
           `queued, ${s.cache.hits} hits, ${s.cache.misses} misses`))),
    titled("Activity log (latest 100)", table(["Time", "User", "Action", "Detail"],
      s.activity.map(a => row([a.ts, a.user, a.action, a.detail])))));
}

function showLogin() {
  stopTimer();
  who.textContent = "";
  logout.hidden = true;
  side.replaceChildren();
  const user = el("input", {placeholder: "admin or C001", autocomplete: "username"});
  const pass = el("input", {type: "password", placeholder: "password",
                            autocomplete: "current-password"});
  const problem = el("p", {class: "bad"});
  const submit = async e => {
    e.preventDefault();
    try {
      await api("/api/login", {user: user.value.trim(), password: pass.value});
      await start();
    } catch (err) { problem.textContent = err.message; }
  };
  main.replaceChildren(titled("Log in",
    el("form", {onsubmit: submit}, user, pass, el("button", {class: "primary"}, "Log in")),
    problem, el("small", {}, "Passwords are in out/credentials.txt.")));
}

async function start() {
  try {
    const me = await api("/api/me");
    who.textContent = me.user;
    logout.hidden = false;
    market = (await api("/api/market")).instruments;
    if (me.admin) await showAdmin(); else await showClient(me.user, false);
  } catch (err) {
    if (err.status === 401) showLogin(); else main.replaceChildren(card(err.message));
  }
}
logout.addEventListener("click", async () => { await api("/api/logout", {}); showLogin(); });
start();
