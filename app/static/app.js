// Tail X-ray frontend. Every number on the page comes from the API; no results are written here.
const $ = (s) => document.querySelector(s);
const state = { limit: 20, amount: 500, selected: null, tab: "learn", day: null, sizeFrac: 1, cards: [] };
const IST = { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false };
const pct = (v, d = 1) => (v == null ? "n/a" : `${v > 0 ? "+" : ""}${Number(v).toFixed(d)}%`);
const usd = (v) => "$" + Math.round(v).toLocaleString("en-US");
const fmtDate = (iso) => new Date(iso + (iso.length === 10 ? "T00:00:00Z" : "")).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const ist = (t) => new Date(typeof t === "number" ? t * 1000 : t).toLocaleTimeString("en-GB", IST);

async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
}
const debounce = (fn, ms = 200) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

// ------------------------------------------------------------------ header / market
async function loadMarket() {
  try {
    const m = await api("/api/market");
    $("#market").textContent = `Live on Delta · BTC ${usd(m.prices.BTC.spot)} · ETH ${usd(m.prices.ETH.spot)} · ${ist(m.as_of)} IST`;
  } catch (e) { $("#market").textContent = "Delta market data unavailable"; }
}

// ------------------------------------------------------------------ cards
async function loadCards() {
  const q = `limit_pct=${state.limit}&amount=${state.amount}`;
  let r;
  try { r = await api(`/api/strategies?${q}`); } catch (e) { $("#status").innerHTML = `<span class="err">${e.message}</span>`; return; }
  state.cards = r.cards;
  $("#status").innerHTML = r.live
    ? `<b class="live">● Live</b> card numbers from Delta, ${ist(r.as_of)} IST · X-ray library built ${fmtDate(r.built_at.slice(0, 10))}`
    : `<b class="cached">● Cached</b>: Delta unreachable, showing the library snapshot from ${fmtDate((r.as_of || "").slice(0, 10))}`;
  $("#cards").innerHTML = r.cards.map(cardHtml).join("");
  document.querySelectorAll(".card").forEach((el) => {
    el.onclick = (ev) => { if (ev.target.closest("button")) return; select(+el.dataset.id); };
    el.querySelector("button").onclick = () => tryCopy(+el.dataset.id);
  });
  loadValue();
}

function cardHtml(c) {
  const sel = state.selected === c.id ? " sel" : "";
  const x = c.status === "grey"
    ? `<div class="xray grey"><small>X-ray</small><div class="sub">Not enough trades to score yet</div></div>`
    : `<div class="xray ${c.status}"><small>X-ray · worst replayed day</small>
        <div class="big">${pct(c.worst_bad_pct, 0)}</div>
        <div class="sub">${fmtDate(c.worst_date)} · likely ${pct(c.worst_likely_pct)}<br>
        ${c.status === "red" ? `Beyond your ${state.limit}% limit` : `Fits your ${state.limit}% limit`} on
        ${c.days_tested - c.days_over_limit} of ${c.days_tested} crash days</div></div>`;
  return `<article class="card${sel}" data-id="${c.id}">
    <h3>${c.name}</h3>
    <div class="tags">${(c.tags || []).slice(0, 3).map((t) => `<span>${t}</span>`).join("")}<span>${c.leverage}x</span></div>
    <div class="stats"><div><b>${pct(c.card_return_pct, 2)}</b>All-time</div><div><b>${c.card_drawdown_pct.toFixed(2)}%</b>Max DD</div><div><b>${c.traders}</b>Traders</div></div>
    ${x}
    <button>Copy strategy</button></article>`;
}

// ------------------------------------------------------------------ value for Delta
async function loadValue() {
  try {
    const v = await api(`/api/value?limit_pct=${state.limit}&amount=${state.amount}`);
    $("#value").innerHTML = `<p class="eyebrow">Value for Delta · at a ${v.limit_pct}% limit and ${usd(v.amount)} per copy</p>
      <div class="grid">
        <div class="kpi"><b>${usd(v.capital_over_limit_usd)}</b><span>copied capital in strategies whose worst replayed day breaks this limit (${(v.share_over_limit * 100).toFixed(0)}% of scored capital)</span></div>
        <div class="kpi"><b>${v.strategies_paused}</b><span>strategies the guard would pause for this trader, instead of a surprise crash-day loss</span></div>
        <div class="kpi"><b>${v.strategies_kept_by_resize}</b><span>of those still copyable at a smaller size, so the trader stays instead of skipping or quitting</span></div>
        <div class="kpi"><b>$${v.fee_per_day_kept_usd.toFixed(2)}</b><span>Delta fees per day kept from this one trader's resized copies (0.03% of notional, each strategy's current trade rate)</span></div>
      </div>`;
  } catch (e) { $("#value").innerHTML = `<span class="err">${e.message}</span>`; }
}

// ------------------------------------------------------------------ detail
async function select(id) {
  state.selected = id; state.day = null; state.sizeFrac = 1;
  document.querySelectorAll(".card").forEach((el) => el.classList.toggle("sel", +el.dataset.id === id));
  state.detail = await api(`/api/strategies/${id}`);
  $("#detail").classList.remove("hidden");
  $("#dName").textContent = state.detail.meta.name;
  $("#dEyebrow").textContent = `X-ray · ${state.detail.n_trades_learned} real trades learned`;
  showTab(state.tab);
  $("#detail").scrollIntoView({ behavior: "smooth" });
}

function showTab(tab) {
  state.tab = tab;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  ({ learn: tabLearn, check: tabCheck, crash: tabCrash, replay: tabReplay })[tab]();
}

function tabLearn() {
  const d = state.detail, t = d.template;
  const entry = new Date(Date.UTC(2026, 0, 1, 0, t.entry_minute_utc)).toLocaleTimeString("en-GB", IST);
  const fi = Object.entries(d.feature_importance || {}).sort((a, b) => b[1] - a[1]);
  const max = Math.max(...fi.map((f) => f[1]), 0.001);
  const names = { pnl_pct: "Open P&L", loss_x_premium: "Loss × premium", minutes_held: "Minutes held", minutes_to_expiry: "Minutes to expiry", spot_move_pct: "Spot move", dist_nearest_strike_pct: "Distance to strike" };
  $("#tabBody").innerHTML = `<div class="facts">
      <div class="fact"><span>Enters</span><b>${entry} IST</b><span>${t.entry_day_offset < 0 ? "evening before expiry (overnight)" : "same-day options, expire 17:30 IST"}</span></div>
      <div class="fact"><span>Sells a strangle</span><b>${t.put_dist_pct.toFixed(1)}% / +${t.call_dist_pct.toFixed(1)}%</b><span>put and call strikes from spot</span></div>
      <div class="fact"><span>Size per leg today</span><b>${t.size_mult.toFixed(1)}×</b><span>capital (median of last 20 trades)</span></div>
      <div class="fact"><span>Exits early</span><b>${(d.early_exit_share * 100).toFixed(0)}%</b><span>of trades close before expiry</span></div>
    </div>
    <div class="facts">
      <div class="fact"><span>Replay vs real P&L</span><b>${d.correlation}</b><span>correlation over all ${d.n_trades_learned} real trades</span></div>
      <div class="fact"><span>Real ≥ bad case</span><b>${(d.share_real_ge_bad * 100).toFixed(0)}%</b><span>of real trades no worse than X-ray's bad case</span></div>
      <div class="fact"><span>Exit model</span><b>${d.n_exits}</b><span>real exits learned from ${d.n_training_rows.toLocaleString()} trade-minutes</span></div>
      <div class="fact"><span>Crash days replayed</span><b>${d.days_tested}</b><span>${d.days_skipped} skipped (no option prices)</span></div>
    </div>
    <p class="eyebrow">What the exit model looks at (gradient-boosted trees, importance)</p>
    <div class="bars">${fi.map(([k, v]) => `<div><span style="width:140px">${names[k] || k}</span><i style="width:${(260 * v) / max}px"></i>${(v * 100).toFixed(0)}%</div>`).join("")}</div>`;
}

async function tabCheck() {
  $("#tabBody").innerHTML = "Loading…";
  let r;
  try { r = await api(`/api/strategies/${state.selected}/check`); } catch (e) { $("#tabBody").innerHTML = `<span class="err">${e.message}</span>`; return; }
  const c = r.check, o = r.out_of_sample;
  const row = (x, label) => x && x.day ? `<tr><td>${label}</td><td>${fmtDate(x.day)}</td><td class="neg">${pct(x.real_pct, 2)}</td><td>${pct(x.likely_pct)}</td><td>${pct(x.bad_pct)}</td><td><b>${x.gap_bad_pts} pts</b></td></tr>` : "";
  let chart = "";
  if (r.series) {
    const s = r.series;
    chart = lineChart({ times: s.time, rows: [{ values: s.pnl_pct, color: "#c8291f", label: "real legs, replayed P&L %" }],
      hlines: [{ y: c.likely_pct, color: "#b48600", label: `likely ${pct(c.likely_pct)}` }, { y: c.bad_pct, color: "#c8291f", dash: true, label: `bad case ${pct(c.bad_pct)}` }, { y: c.real_pct, color: "#0e1117", label: `real ${pct(c.real_pct, 2)}` }],
      height: 260 });
  }
  $("#tabBody").innerHTML = `<p>The hardest test: hide the strategy's worst real day from the model, replay that day on Delta's own prices, and compare with what really happened.</p>
    <table><tr><th>Test</th><th>Day</th><th>Real result</th><th>X-ray likely</th><th>X-ray bad case</th><th>Gap</th></tr>
    ${row(c, "Worst real trade, day hidden from training")}${row(o, `Out-of-sample: trained only on days before ${o && o.cutoff ? fmtDate(o.cutoff) : "-"}`)}</table>${chart}`;
}

function tabCrash() {
  const days = [...state.detail.days].sort((a, b) => a.bad_pct - b.bad_pct);
  $("#tabBody").innerHTML = `<p>Today's typical position placed on every crash day (BTC/ETH moved 8%+ from the open). Click a day to replay it.</p>
    <table><tr><th>Day</th><th>Move</th><th>Sold</th><th>Likely</th><th>Bad case</th><th>vs your ${state.limit}%</th></tr>
    ${days.map((d) => `<tr class="click" data-date="${d.date}"><td>${fmtDate(d.date)}</td><td>${d.move_pct}%</td><td>${d.put_symbol} / ${d.call_symbol}</td>
      <td>${pct(d.likely_pct)}</td><td class="${d.bad_pct < -state.limit ? "neg" : "pos"}">${pct(d.bad_pct)}</td><td>${d.bad_pct < -state.limit ? "breaks limit" : "fits"}</td></tr>`).join("")}</table>`;
  document.querySelectorAll("tr.click").forEach((tr) => (tr.onclick = () => { state.day = tr.dataset.date; showTab("replay"); }));
}

async function tabReplay() {
  const d = state.detail;
  const opts = d.days.map((x) => `<option value="${x.date}" ${x.date === (state.day || d.worst.date) ? "selected" : ""}>${fmtDate(x.date)} · ${pct(x.bad_pct, 0)}</option>`).join("");
  $("#tabBody").innerHTML = `<div class="replay-ctl">
      <label>Crash day <select id="rDay">${opts}</select></label>
      <label>Copy size <input type="range" id="rSize" min="5" max="100" step="5" value="${Math.round(state.sizeFrac * 100)}"> <b id="rSizeOut">${Math.round(state.sizeFrac * 100)}%</b></label>
      <button class="btn dark" id="rPlay">▶ Play</button>
    </div><div id="rChart">Loading…</div><ol class="story" id="rStory"></ol>`;
  $("#rDay").onchange = (e) => { state.day = e.target.value; drawReplay(); };
  $("#rSize").oninput = (e) => { $("#rSizeOut").textContent = e.target.value + "%"; };
  $("#rSize").onchange = (e) => { state.sizeFrac = e.target.value / 100; drawReplay(); };
  $("#rPlay").onclick = () => drawReplay(true);
  drawReplay();
}

async function drawReplay(animate = false) {
  const date = state.day || state.detail.worst.date;
  let r;
  try { r = await api(`/api/strategies/${state.selected}/replay?date=${date}&limit_pct=${state.limit}&size_frac=${state.sizeFrac}`); }
  catch (e) { $("#rChart").innerHTML = `<span class="err">${e.message}</span>`; return; }
  const s = r.series, day = r.day, toTs = (iso) => Math.round(new Date(iso).getTime() / 1000);
  const render = (n) => {
    const cut = (a) => a.slice(0, n);
    const spot = lineChart({ times: s.time, rows: [{ values: cut(s.spot), color: "#0e1117", label: "spot" }], height: 170,
      hlines: [{ y: r.strikes.put, color: "#c8291f", dash: true, label: `sold put ${r.strikes.put.toLocaleString()}` }, { y: r.strikes.call, color: "#b48600", dash: true, label: `sold call ${r.strikes.call.toLocaleString()}` }] });
    const pnl = lineChart({ times: s.time, rows: [{ values: cut(s.pnl_pct), color: "#c8291f", label: "P&L % of capital" }], height: 230,
      hlines: [{ y: -r.limit_pct, color: "#0e1117", dash: true, label: `your limit -${r.limit_pct}%` }, { y: 0, color: "#ccd", label: "" }],
      marks: [{ t: toTs(day.likely_exit), color: "#b48600", label: `likely exit ${pct(day.likely_pct)}` }, { t: toTs(day.bad_exit), color: "#c8291f", label: `bad case ${pct(day.bad_pct)}` }].concat(r.breach_time ? [{ t: r.breach_time, color: "#0e1117", label: "limit breached" }] : []) });
    $("#rChart").innerHTML = `<p class="legend">${r.strategy} · ${fmtDate(day.date)} (${day.move_pct}% move) · ${ist(day.entry)}–${ist(day.expiry)} IST · copy size ${Math.round(r.size_frac * 100)}%</p>${spot}${pnl}`;
  };
  $("#rStory").innerHTML = r.story.map((x) => `<li>${x}</li>`).join("");
  if (!animate) return render(s.time.length);
  let n = 2; const step = Math.max(1, Math.round(s.time.length / 120));
  const tick = () => { render(n); n += step; if (n <= s.time.length + step) requestAnimationFrame(tick); };
  tick();
}

// ------------------------------------------------------------------ SVG chart
function lineChart({ times, rows, hlines = [], marks = [], height = 220 }) {
  const W = 1100, H = height, L = 56, R = 150, T = 10, B = 22;
  const all = rows.flatMap((r) => r.values).concat(hlines.map((h) => h.y)).filter((v) => v != null && isFinite(v));
  let lo = Math.min(...all), hi = Math.max(...all); if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const t0 = times[0], t1 = times[times.length - 1] || t0 + 60;
  const x = (t) => L + ((t - t0) / (t1 - t0 || 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const fmt = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(1));
  let g = "";
  for (let i = 0; i <= 4; i++) { const v = lo + ((hi - lo) * i) / 4; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#eef0f3"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${fmt(v)}</text>`; }
  for (let i = 0; i <= 4; i++) { const t = t0 + ((t1 - t0) * i) / 4; g += `<text x="${x(t)}" y="${H - 6}" text-anchor="middle">${ist(t)}</text>`; }
  hlines.forEach((h) => { if (h.y < lo || h.y > hi) return; g += `<line x1="${L}" x2="${W - R}" y1="${y(h.y)}" y2="${y(h.y)}" stroke="${h.color}" ${h.dash ? 'stroke-dasharray="5 4"' : ""}/>${h.label ? `<text x="${W - R + 6}" y="${y(h.y) + 4}" style="fill:${h.color}">${h.label}</text>` : ""}`; });
  rows.forEach((r) => { const pts = r.values.map((v, i) => `${x(times[i]).toFixed(1)},${y(v).toFixed(1)}`).join(" "); g += `<polyline fill="none" stroke="${r.color}" stroke-width="2" points="${pts}"/>`; });
  marks.forEach((m, i) => { if (m.t < t0 || m.t > t1) return; g += `<line x1="${x(m.t)}" x2="${x(m.t)}" y1="${T}" y2="${H - B}" stroke="${m.color}" stroke-dasharray="2 3"/><text x="${x(m.t) + 4}" y="${T + 12 + i * 13}" style="fill:${m.color};font-weight:600">${m.label}</text>`; });
  return `<svg class="chart" viewBox="0 0 ${W} ${H}">${g}</svg>`;
}

// ------------------------------------------------------------------ copy + guard
async function tryCopy(id, body = {}) {
  const dlg = $("#guard"), out = $("#guardBody");
  const card = state.cards.find((c) => c.id === id);
  out.innerHTML = "Checking…"; if (!dlg.open) dlg.showModal();
  let r;
  try { r = await api("/api/copy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ strategy_id: id, amount: state.amount, limit_pct: state.limit, ...body }) }); }
  catch (e) { out.innerHTML = `<p class="err">${e.message}</p><div class="actions"><button class="btn ghost" onclick="guard.close()">Close</button></div>`; return; }
  const d = r.decision;
  const orders = r.orders && r.orders.length ? `<div class="orders"><b>Sent to ${r.orders[0].venue}:</b>${r.orders.map((o) => `<div>#${o.order_id} · SELL ${o.size} × ${o.symbol} @ ${o.limit_price} (post-only, ${o.state}) · notional ${usd(o.notional_usd)}</div>`).join("")}<div class="muted">Demo orders are cancelled after 60 s.</div></div>` : "";
  const err = r.error ? `<p class="err">${r.error}</p>` : "";
  if (d.action === "pause" && !body.fraction && !body.go_anyway) {
    out.innerHTML = `<h3>Copy paused: ${card.name}</h3><ul class="reasons">${d.reasons.map((x) => `<li>${x}</li>`).join("")}</ul>
      <div class="actions">
        ${d.suggested_fraction > 0 ? `<button class="btn" id="gResize">Copy at ${Math.round(d.suggested_fraction * 100)}% (${usd(d.suggested_amount)})</button>` : ""}
        <button class="btn ghost" id="gReplay">Watch the replay</button>
        <button class="btn red" id="gAnyway">Go anyway</button>
        <button class="btn ghost" onclick="guard.close()">Cancel</button></div>
      <p class="muted">You decide, never the AI. X-ray never closes your trades.</p>`;
    if ($("#gResize")) $("#gResize").onclick = () => tryCopy(id, { fraction: d.suggested_fraction });
    $("#gAnyway").onclick = () => tryCopy(id, { go_anyway: true });
    $("#gReplay").onclick = () => { dlg.close(); state.tab = "replay"; select(id); };
  } else {
    out.innerHTML = `<h3>${d.action === "allow" ? "Fits your limit" : "Your decision"}: ${card.name}</h3><ul class="reasons">${d.reasons.map((x) => `<li>${x}</li>`).join("")}</ul>${orders}${err}
      <div class="actions"><button class="btn ghost" onclick="guard.close()">Close</button></div>`;
  }
  loadActions();
}

async function loadActions() {
  const a = await api("/api/actions").catch(() => []);
  if (!a.length) return;
  $("#actions").innerHTML = a.map((x) => `<li><b>${ist(x.at)} IST · ${x.strategy}</b>: detected ${x.detected}; decision: ${x.decision}; why: ${x.why}; action: <b>${x.action}</b></li>`).join("");
}

// ------------------------------------------------------------------ wiring
const refresh = debounce(() => { loadCards(); if (state.selected && ["crash", "replay"].includes(state.tab)) showTab(state.tab); }, 150);
$("#limit").oninput = (e) => { state.limit = +e.target.value; $("#limitOut").textContent = state.limit + "%"; refresh(); };
$("#amount").onchange = (e) => { const v = +e.target.value; if (v > 0) { state.amount = v; refresh(); } else e.target.value = state.amount; };
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));
loadMarket(); loadCards(); loadActions();
setInterval(loadMarket, 30000);
