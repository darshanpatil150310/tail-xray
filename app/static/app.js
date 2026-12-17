// Tail X-ray frontend. Every number shown comes from the API (live Delta data + the replay library).
const $ = (s) => document.querySelector(s);
const S = { limit: 20, amount: 500, cards: [], traces: {}, sel: null, detail: null, day: null, size: 1, log: [] };
const COLORS = { bone: "#0a0a0a", dim: "#5f5f5f", breach: "#e10600", fits: "#0a7d45", caliper: "#0a0a0a", grid: "#e4e4e0", bg: "#ffffff" };
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
// Tell the 3D hero (hero3d.js) what to draw. It listens for these events; the page works without it.
// The last value of each event is kept on window.__xray so a module that loads late can catch up.
const emit = (name, detail) => { (window.__xray = window.__xray || {})[name] = detail; document.dispatchEvent(new CustomEvent(name, { detail })); };
window.xraySelect = (id) => { step(2); select(id); };

// Count a number up from 0 the first time it appears (skipped for reduced motion).
function countUp(el, to, fmt, ms = 900) {
  if (reduced || !Number.isFinite(to)) { el.textContent = fmt(to); return; }
  const t0 = performance.now();
  const tick = (t) => { const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 3); el.textContent = fmt(to * e); if (k < 1) requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}
// Fade sections in as they scroll into view.
const revealer = "IntersectionObserver" in window ? new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); revealer.unobserve(e.target); } }), { threshold: 0.12 }) : null;
const reveal = (el) => (revealer ? revealer.observe(el) : el.classList.add("in"));
document.querySelectorAll(".reveal").forEach(reveal);
// Paint the filled part of each slider track.
const fillRange = (el) => el.style.setProperty("--fill", `${((el.value - el.min) / (el.max - el.min)) * 100}%`);
document.querySelectorAll("input[type=range]").forEach((r) => { fillRange(r); r.addEventListener("input", () => fillRange(r)); });
const step = (n) => document.querySelectorAll("#journey li").forEach((li) => li.classList.toggle("on", +li.dataset.step <= n));
const istTime = (t) => new Date(typeof t === "number" ? t * 1000 : t).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit" });
const day = (iso) => new Date(iso.slice(0, 10) + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const pc = (v, d = 1) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
const usd = (v) => "$" + Math.round(v).toLocaleString("en-US");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

async function api(path, opts) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  const detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join("; ") : body.detail;
  if (!r.ok) throw new Error(detail || `Request failed (${r.status})`);
  return body;
}

// ---------------------------------------------------------------- market + status
async function loadMarket() {
  try {
    const m = await api("/api/market");
    $("#market").textContent = `BTC ${usd(m.prices.BTC.spot)}   ETH ${usd(m.prices.ETH.spot)}   live on Delta, ${istTime(m.as_of)} IST`;
  } catch { $("#market").textContent = "Delta prices unavailable right now"; }
}

// ---------------------------------------------------------------- plates (hero)
let platesSeq = 0;
async function loadPlates() {
  const seq = ++platesSeq; let r;
  try { r = await api(`/api/strategies?limit_pct=${S.limit}&amount=${S.amount}`); }
  catch (e) { if (seq === platesSeq) $("#plates").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (seq !== platesSeq) return; // the limit or amount changed while this loaded
  S.cards = r.cards;
  $("#status").innerHTML = r.live
    ? `<span class="live">Live</span> card numbers from Delta at ${istTime(r.as_of)} IST. Replay library built ${day(r.built_at)}.`
    : `<span class="stale">Delta is unreachable</span>, so card numbers are from the library snapshot of ${day(r.as_of || r.built_at)}.`;
  await Promise.all(r.cards.filter((c) => c.worst_date && !S.traces[c.id]).map(async (c) => {
    try { S.traces[c.id] = (await api(`/api/strategies/${c.id}/replay?date=${c.worst_date}&limit_pct=${S.limit}`)).series; } catch {}
  }));
  if (seq !== platesSeq) return;
  heroStats(r.cards);
  drawPlates();
  if (!S.sel && r.cards.length) select(r.cards.reduce((a, b) => ((b.worst_bad_pct ?? 0) < (a.worst_bad_pct ?? 0) ? b : a)).id, false);
  loadValue();
}

// Three live numbers under the headline, all from Delta's Marketplace data.
let heroDone = false;
function heroStats(cards) {
  const capital = cards.reduce((a, c) => a + (c.allocated_usd || 0), 0), traders = cards.reduce((a, c) => a + (c.traders || 0), 0);
  const breaking = cards.filter((c) => c.status === "red").length;
  const el = $("#heroStats");
  if (!heroDone) {
    el.innerHTML = `<div><dt>Copied into these strategies</dt><dd id="hsCap"></dd></div><div><dt>Traders copying</dt><dd id="hsTr"></dd></div><div><dt>Break your limit</dt><dd id="hsBr"></dd></div>`;
    countUp($("#hsCap"), capital, usd); countUp($("#hsTr"), traders, (v) => Math.round(v).toLocaleString("en-US"));
    heroDone = true;
  } else { $("#hsCap").textContent = usd(capital); $("#hsTr").textContent = traders.toLocaleString("en-US"); }
  $("#hsBr").innerHTML = `<span style="color:${breaking ? COLORS.breach : COLORS.fits}">${breaking} of ${cards.length}</span>`;
}

let platesDrawn = false;
function drawPlates() {
  const first = !platesDrawn; platesDrawn = true;
  $("#plates").innerHTML = S.cards.map((c) => {
    const cls = { red: "breach", green: "fits", grey: "unscored" }[c.status];
    const verdict = c.status === "grey" ? "Too few trades to score yet."
      : c.status === "red" ? `Breaks your <b>${S.limit}%</b> limit on <b>${c.days_over_limit} of ${c.days_tested}</b> replayed crash days. Worst on ${day(c.worst_date)}.`
      : `Stays inside your <b>${S.limit}%</b> limit on all <b>${c.days_tested}</b> replayed crash days. Worst on ${day(c.worst_date)}.`;
    return `<button class="plate ${cls}${first ? " enter" : ""}" data-id="${c.id}" aria-pressed="${S.sel === c.id}">
      <h2>${esc(c.name)}</h2>
      <dl class="card"><div><dt>Card return</dt><dd>${pc(c.card_return_pct, 1)}</dd></div><div><dt>Card drawdown</dt><dd>${c.card_drawdown_pct.toFixed(1)}%</dd></div><div><dt>Leverage</dt><dd>${c.leverage}x</dd></div></dl>
      ${trace(S.traces[c.id], c.status)}
      <div class="xl">Worst replayed crash day</div>
      <div class="worst" data-v="${c.status === "grey" ? "" : c.worst_bad_pct}">${c.status === "grey" ? "Not scored" : pc(c.worst_bad_pct, 0)}</div>
      <p class="verdict">${verdict}</p></button>`;
  }).join("");
  document.querySelectorAll(".plate").forEach((el, i) => {
    el.onclick = () => { step(2); select(+el.dataset.id); };
    if (first) {
      el.style.transitionDelay = `${i * 70}ms`; reveal(el);
      setTimeout(() => (el.style.transitionDelay = ""), 900 + i * 70);
      const w = el.querySelector(".worst"); if (w.dataset.v) countUp(w, +w.dataset.v, (v) => pc(v, 0), 1100);
    }
  });
  emit("xray:plates", { cards: S.cards, traces: S.traces, limit: S.limit, sel: S.sel });
}


function trace(series, status) {
  if (!series || !series.pnl_pct || series.pnl_pct.length < 2) return `<svg viewBox="0 0 220 70" aria-hidden="true"></svg>`;
  const v = series.pnl_pct, lo = Math.min(-S.limit * 1.15, ...v), hi = Math.max(2, ...v);
  const x = (i) => (i / (v.length - 1)) * 220, y = (p) => 4 + (1 - (p - lo) / (hi - lo)) * 62;
  const pts = v.map((p, i) => `${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ");
  const color = status === "red" ? COLORS.breach : COLORS.fits;
  return `<svg viewBox="0 0 220 70" aria-hidden="true">
    <line x1="0" x2="220" y1="${y(0)}" y2="${y(0)}" stroke="${COLORS.grid}"/>
    <line x1="0" x2="220" y1="${y(-S.limit)}" y2="${y(-S.limit)}" stroke="${COLORS.caliper}" stroke-dasharray="4 3"/>
    <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="6" opacity=".22"/>
    <polyline points="${pts}" fill="none" stroke="${COLORS.bone}" stroke-width="1.6"/></svg>`;
}

// ---------------------------------------------------------------- viewer
async function select(id, scroll = true) {
  S.sel = id; S.day = null; S.size = 1; $("#vSize").value = 100; fillRange($("#vSize")); $("#vSizeOut").textContent = "100%";
  emit("xray:select", { id });
  document.querySelectorAll(".plate").forEach((el) => el.setAttribute("aria-pressed", +el.dataset.id === id));
  let detail;
  try { detail = await api(`/api/strategies/${id}`); }
  catch (e) { if (S.sel === id) { $("#viewer").classList.remove("hidden"); $("#vChart").innerHTML = `<p class="err">${esc(e.message)}</p>`; } return; }
  if (S.sel !== id) return; // another plate was clicked while this one loaded
  S.detail = detail;
  $("#viewer").classList.remove("hidden");
  $("#vName").textContent = S.detail.meta.name;
  $("#vDay").innerHTML = [...S.detail.days].sort((a, b) => a.bad_pct - b.bad_pct)
    .map((d) => `<option value="${d.date}">${day(d.date)} (${pc(d.bad_pct, 0)})</option>`).join("");
  learn(); check(); days();
  await replay();
  if (scroll) $("#viewer").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

function learn() {
  const d = S.detail, t = d.template;
  const entry = istTime(Date.UTC(2026, 0, 1, 0, t.entry_minute_utc) / 1000);
  const names = { pnl_pct: "open P&L", loss_x_premium: "loss vs premium", minutes_held: "minutes held", minutes_to_expiry: "time to expiry", spot_move_pct: "spot move", dist_nearest_strike_pct: "distance to strike" };
  const fi = Object.entries(d.feature_importance || {}).sort((a, b) => b[1] - a[1]); const max = Math.max(...fi.map((f) => f[1]), 1e-6);
  $("#vLearn").innerHTML = `<dl class="facts">
      <div><dt>Opens at</dt><dd>${entry} IST</dd></div>
      <div><dt>Sells strikes at</dt><dd>${t.put_dist_pct.toFixed(1)}% / +${t.call_dist_pct.toFixed(1)}%</dd></div>
      <div><dt>Size per leg today</dt><dd>${t.size_mult.toFixed(1)}× capital</dd></div>
      <div><dt>Closes before expiry</dt><dd>${Math.round(d.early_exit_share * 100)}% of trades</dd></div>
    </dl>
    <div class="why"><p>Learned from ${d.n_trades_learned} real trades (${d.n_training_rows.toLocaleString()} trade-minutes, ${d.n_exits} exits). What its exit model weighs most:</p>
    ${fi.slice(0, 4).map(([k, v]) => `<div class="fi"><span>${names[k] || k}</span><i style="width:${Math.max(4, Math.round((100 * v) / max))}%"></i></div>`).join("")}</div>`;
}

async function check() {
  $("#vCheck").innerHTML = "Loading…";
  const sid = S.sel;
  try {
    const r = await api(`/api/strategies/${sid}/check`);
    if (sid !== S.sel) return;
    const c = r.check, o = r.out_of_sample, d = S.detail;
    $("#vCheck").innerHTML = `<div class="check">
      <p>Replayed on its own trades, X-ray tracks the real P&L with a correlation of <span class="num">${d.correlation}</span>. The real result was no worse than X-ray's bad case in <span class="num">${Math.round(d.share_real_ge_bad * 100)}%</span> of them.</p>
      <p>Its worst real trade, <span class="num">${pc(c.real_pct, 2)}</span> on ${day(c.day)}, with that day hidden from the model: likely <span class="num">${pc(c.likely_pct)}</span>, bad case <span class="num">${pc(c.bad_pct)}</span>, a <span class="num">${c.gap_bad_pts}</span> point gap.</p>
      ${!o || !o.day ? "" : o.day === c.day
        ? `<p>That trade came after ${day(o.cutoff)}, when the decks were written, so it is also a true out-of-sample test: the model never saw anything from that week.</p>`
        : `<p>Trained only on days before ${day(o.cutoff)}, then tested on ${day(o.day)}: real <span class="num">${pc(o.real_pct, 2)}</span>, bad case <span class="num">${pc(o.bad_pct)}</span>, gap <span class="num">${o.gap_bad_pts}</span> points.</p>`}</div>`;
  } catch (e) { if (sid === S.sel) $("#vCheck").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

function days() {
  const list = [...S.detail.days].sort((a, b) => a.bad_pct - b.bad_pct);
  $("#vDays").innerHTML = list.map((d) => `<button data-date="${d.date}" aria-current="${d.date === (S.day || S.detail.worst.date)}">
    <span>${day(d.date)} <span class="m">${d.crash_date === d.date ? `${d.move_pct}% move` : `after the ${day(d.crash_date).slice(0, -5)} crash`}</span></span>
    <span class="m">likely ${pc(d.likely_pct, 0)}</span><span class="b ${d.bad_pct < -S.limit ? "over" : "in"}">${pc(d.bad_pct, 0)}</span></button>`).join("");
  document.querySelectorAll("#vDays button").forEach((b) => (b.onclick = () => { S.day = b.dataset.date; $("#vDay").value = S.day; replay(); days(); }));
}

let replaySeq = 0;
async function replay(animate = false) {
  const date = S.day || S.detail.worst.date; $("#vDay").value = date;
  const seq = ++replaySeq; let r;
  try { r = await api(`/api/strategies/${S.sel}/replay?date=${date}&limit_pct=${S.limit}&size_frac=${S.size}`); }
  catch (e) { if (seq === replaySeq) $("#vChart").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (seq !== replaySeq) return; // a newer strategy/day/limit was chosen while this one loaded
  const d = r.day, s = r.series, ts = (iso) => Math.round(new Date(iso).getTime() / 1000);
  $("#vStory").innerHTML = r.story.map((x) => `<li>${esc(x)}</li>`).join("");
  $("#vFoot").textContent = `${day(d.date)}: ${S.detail.meta.underlying} moved ${d.move_pct}% from the open. Position opened ${istTime(d.entry)} IST, options expire ${istTime(d.expiry)} IST. Copy size ${Math.round(r.size_frac * 100)}%. Prices: Delta 1-minute marks.`;
  const marks = [{ t: ts(d.likely_exit), c: COLORS.fits, l: `usual exit ${pc(d.likely_pct)}` }, { t: ts(d.bad_exit), c: COLORS.breach, l: `bad case ${pc(d.bad_pct)}` }];
  if (r.breach_time) marks.push({ t: r.breach_time, c: COLORS.bone, l: `your limit breaks, ${istTime(r.breach_time)}` });
  if (animate) step(3);
  const draw = (n) => {
    // Draw at the chart's real pixel width so labels stay readable on a phone as well as a monitor.
    const W = Math.max(300, Math.min(1000, Math.round($("#vChart").clientWidth || 1000))), small = W < 640;
    const k = (txt) => (small ? txt.replace(/^put sold /, "put ").replace(/^call sold /, "call ").replace(/^your limit /, "limit ") : txt);
    $("#vChart").innerHTML =
      chart(s.time, s.spot.slice(0, n), small ? 150 : 170, [{ y: r.strikes.put, c: COLORS.breach, l: k(`put sold ${r.strikes.put.toLocaleString()}`) }, { y: r.strikes.call, c: COLORS.caliper, l: k(`call sold ${r.strikes.call.toLocaleString()}`) }], [], "spot", W) +
      chart(s.time, s.pnl_pct.slice(0, n), small ? 230 : 250, [{ y: -r.limit_pct, c: COLORS.breach, l: k(`your limit −${r.limit_pct}%`) }, { y: 0, c: COLORS.grid, l: "" }], marks, "P&L % of copy", W);
  };
  lastDraw = () => draw(s.time.length);
  if (!animate || matchMedia("(prefers-reduced-motion: reduce)").matches) return draw(s.time.length);
  let n = 2; const inc = Math.max(1, Math.round(s.time.length / 140));
  const tick = () => { if (seq !== replaySeq) return; draw(Math.min(n, s.time.length)); if (n < s.time.length) { n += inc; requestAnimationFrame(tick); } };
  tick();
}
let lastDraw = null;

function chart(times, vals, H, hl, marks, label, W = 1000) {
  const small = W < 640, L = small ? 44 : 62, R = small ? 86 : 150, T = 12, B = 22, full = times.length;
  const all = vals.concat(hl.map((h) => h.y)).filter(Number.isFinite);
  let lo = Math.min(...all), hi = Math.max(...all); const pad = (hi - lo || 1) * 0.08; lo -= pad; hi += pad;
  const x = (i) => L + (i / (full - 1 || 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const t0 = times[0], t1 = times[full - 1], xt = (t) => L + ((t - t0) / (t1 - t0 || 1)) * (W - L - R);
  const f = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(0));
  let g = `<text x="${L}" y="${T + 2}" style="fill:${COLORS.dim}">${label}</text>`;
  for (let i = 0; i <= 3; i++) { const v = lo + ((hi - lo) * i) / 3; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="${COLORS.grid}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end">${f(v)}</text>`; }
  const nt = small ? 2 : 4;
  for (let i = 0; i <= nt; i++) { const t = t0 + ((t1 - t0) * i) / nt; g += `<text x="${xt(t)}" y="${H - 5}" text-anchor="middle">${istTime(t)}</text>`; }
  // Right-gutter labels are pushed apart when their lines are close (e.g. put and call strikes near each other).
  let lastY = -Infinity;
  hl.filter((h) => h.y >= lo && h.y <= hi).map((h) => ({ ...h, py: y(h.y) })).sort((a, b) => a.py - b.py).forEach((h) => {
    const ty = Math.max(h.py + 4, lastY + 14); if (h.l) lastY = ty;
    g += `<line x1="${L}" x2="${W - R}" y1="${h.py}" y2="${h.py}" stroke="${h.c}" stroke-dasharray="6 4"/>${h.l ? `<text x="${W - R + 8}" y="${ty}" style="fill:${h.c}">${h.l}</text>` : ""}`;
  });
  const pts = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  g += `<polyline points="${pts}" fill="none" stroke="${COLORS.bone}" stroke-width="2"/>`;
  // Mark labels sit right of their line, or left of it when they would run off the chart.
  marks.forEach((m, i) => {
    if (m.t < t0 || m.t > t1) return;
    const mx = xt(m.t), tw = m.l.length * 6.6;
    let tx = mx + 5 + tw > W - R ? mx - 5 - tw : mx + 5; // right of the line, else left of it
    tx = Math.max(2, Math.min(tx, W - R - tw)); // never off the chart
    g += `<line x1="${mx}" x2="${mx}" y1="${T + 8}" y2="${H - B}" stroke="${m.c}" stroke-dasharray="2 3"/><text x="${tx}" y="${T + 22 + i * 15}" style="fill:${m.c};font-weight:600;paint-order:stroke;stroke:${COLORS.bg};stroke-width:4px">${m.l}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${label} chart">${g}</svg>`;
}

// ---------------------------------------------------------------- value for Delta
let valueSeq = 0;
async function loadValue() {
  const seq = ++valueSeq;
  try {
    const v = await api(`/api/value?limit_pct=${S.limit}&amount=${S.amount}`);
    if (seq !== valueSeq) return;
    $("#value").innerHTML = `<h3>What this means for Delta, at a ${v.limit_pct}% limit and ${usd(v.amount)}</h3>
      <div class="nums">
        <div><strong>${usd(v.capital_over_limit_usd)}</strong><span>copied capital (${Math.round(v.share_over_limit * 100)}%) in strategies whose worst replayed day breaks this limit. Today those traders find out on the crash day.</span></div>
        <div><strong>${v.strategies_paused} of ${v.rows.length}</strong><span>strategies the guard would pause for this trader.</span></div>
        <div><strong>${v.strategies_kept_by_resize} of ${v.strategies_paused}</strong><span>stay copyable at a smaller size, so the trader keeps trading instead of leaving after a loss.</span></div>
        <div><strong>$${v.fee_per_day_kept_usd.toFixed(2)}</strong><span>a day in fees Delta still earns from this one trader at the resized sizes, against $0 if they leave.</span></div>
      </div>
      <p class="fine">Fees: 0.03% of notional per fill, open and close, both legs, at each strategy's trade rate over the last 30 days. Capital: Delta's live AUM per strategy.</p>`;
  } catch (e) { $("#value").innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}

// ---------------------------------------------------------------- copy + guard
let copyBusy = false;
async function copy(id, extra = {}) {
  if (copyBusy || id == null) return; // one decision at a time, so a double tap can't send orders twice
  const dlg = $("#guard"), out = $("#guardBody"), card = S.cards.find((c) => c.id === id) || { name: (S.detail && S.detail.meta.name) || "This strategy" };
  out.innerHTML = `<p>Checking ${esc(card.name)} against your ${S.limit}% limit…</p>`;
  if (!dlg.open) dlg.showModal();
  let r; copyBusy = true;
  try { r = await api("/api/copy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ strategy_id: id, amount: S.amount, limit_pct: S.limit, ...extra }) }); }
  catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p><div class="choices"><button class="quiet" data-close>Close</button></div>`; bindClose(); return; }
  finally { copyBusy = false; }
  const d = r.decision;
  if (r.action) { S.log.unshift(r.action); renderLog(); }
  step(d.action === "pause" && !extra.fraction && !extra.go_anyway ? 4 : 5);
  if (d.action === "pause" && !extra.fraction && !extra.go_anyway) {
    out.innerHTML = `<h3 id="gTitle">${esc(card.name)}</h3><span class="decision pause">Copy paused, no order sent</span>
      ${five(r.action, d)}
      <div class="choices">
        ${d.suggested_fraction > 0 ? `<button class="primary" id="gResize">Copy ${usd(d.suggested_amount)} instead</button>` : ""}
        <button class="quiet" id="gWatch">Watch the replay</button>
        <button class="quiet" data-close>Don't copy</button>
        <button class="risky" id="gAnyway">Copy the full ${usd(d.amount)} anyway</button>
      </div><p class="note">You decide. X-ray never closes your positions.</p>`;
    if ($("#gResize")) $("#gResize").onclick = () => copy(id, { fraction: d.suggested_fraction });
    $("#gAnyway").onclick = () => copy(id, { go_anyway: true });
    $("#gWatch").onclick = () => { dlg.close(); select(id); };
  } else {
    const orders = r.orders && r.orders.length
      ? `<div class="orders"><b>Sent to Delta testnet</b>${r.orders.map((o) => `<div>Order ${o.order_id}: sell ${o.size} × ${o.symbol} at ${o.limit_price}, post-only, ${o.state}. Notional ${usd(o.notional_usd)}.</div>`).join("")}<div class="sub">Demo orders are cancelled after 60 seconds.</div></div>` : "";
    out.innerHTML = `<h3 id="gTitle">${esc(card.name)}</h3>
      <span class="decision ${r.error ? "pause" : d.action === "allow" ? "allow" : "done"}">${r.error ? "Order not placed" : extra.go_anyway ? "Copied at full size" : extra.fraction ? `Copied at ${Math.round(r.fraction * 100)}%` : "Fits your limit, copied"}</span>
      ${five(r.action, d)}${orders}${r.error ? `<p class="err">${esc(r.error)}</p>` : ""}
      <div class="choices"><button class="quiet" data-close>Close</button></div>`;
  }
  bindClose(); loadActions();
}
function bindClose() { document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => $("#guard").close())); }

// The five things the guidelines ask the page to show, for one decision.
function five(a, d) {
  if (!a) return `<ul>${d.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  return `<dl class="five">
    <dt>You did</dt><dd>${esc(a.trader)}</dd>
    <dt>X-ray detected</dt><dd>${esc(a.detected)}</dd>
    <dt>Decision</dt><dd><b>${esc(a.decision)}</b></dd>
    <dt>Why</dt><dd><ul>${d.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></dd>
    <dt>Action</dt><dd><b>${esc(a.action)}</b></dd></dl>`;
}

// The record merges this browser's own decisions with the server's log, because a serverless host can answer
// the next request from a fresh instance that never saw the copy.
function renderLog() {
  const seen = new Set(), rows = S.log.filter((x) => { const k = `${x.at}|${x.strategy}|${x.action}`; if (seen.has(k)) return false; seen.add(k); return true; })
    .sort((a, b) => (a.at < b.at ? 1 : -1)).slice(0, 30);
  S.log = rows;
  if (!rows.length) return;
  $("#actions").innerHTML = rows.map((x) => `<tr class="${x.action === "blocked" ? "blocked" : /placed/.test(x.action) ? "placed" : ""}">
    <td class="t" data-l="Time">${istTime(x.at)}</td><td data-l="Strategy">${esc(x.strategy)}</td><td data-l="Trader did">${esc(x.trader || "-")}</td><td data-l="Detected">${esc(x.detected)}</td>
    <td data-l="Decision">${esc(x.decision)}</td><td data-l="Why">${esc(x.why)}</td><td class="a" data-l="Action">${esc(x.action)}</td></tr>`).join("");
}

async function loadActions() {
  const a = await api("/api/actions").catch(() => []);
  S.log = S.log.concat(a); renderLog();
}

async function loadAlerts() {
  try {
    const a = await api("/api/alerts");
    $("#alertsChip").className = "chip" + (a.telegram ? " on" : "");
    $("#alertsChip").innerHTML = a.personal ? "Telegram alerts: <b>on</b>. Your decisions are sent to your own Telegram."
      : a.telegram ? "Telegram alerts: <b>on</b>. Every decision is also sent to the trader's Telegram."
      : "Telegram alerts: <b>off</b>. Log in and connect Telegram to get them.";
  } catch {}
}

// ---------------------------------------------------------------- account + Telegram link
const A = { user: null, bot: null, poll: null };
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

async function loadAccount() {
  try { const r = await api("/api/account"); A.user = r.user; A.bot = r.bot; } catch { A.user = null; }
  $("#acctBtn").textContent = A.user ? A.user.email : "Log in";
  loadAlerts();
}

function acctOpen() { const d = $("#acct"); if (!d.open) d.showModal(); A.user ? acctHome() : acctForm("login"); }
function acctClose() { clearInterval(A.poll); A.poll = null; $("#acct").close(); }

function acctForm(mode, msg = "") {
  const signup = mode === "signup";
  $("#acctBody").innerHTML = `<h3 id="acctTitle">${signup ? "Create your account" : "Log in"}</h3>
    <div class="tabs" role="tablist"><button role="tab" aria-selected="${!signup}" data-mode="login">Log in</button><button role="tab" aria-selected="${signup}" data-mode="signup">Sign up</button></div>
    <form id="acctForm">
      <label>Email<input type="email" name="email" autocomplete="email" required></label>
      <label>Password<input type="password" name="password" minlength="8" autocomplete="${signup ? "new-password" : "current-password"}" required></label>
      ${msg ? `<p class="err">${esc(msg)}</p>` : ""}
      <div class="choices"><button class="primary" type="submit">${signup ? "Create account" : "Log in"}</button><button class="quiet" type="button" data-x>Cancel</button></div>
    </form>
    <p class="note">${signup ? "At least 8 characters. After signing up you can connect Telegram to get your guard alerts." : "New here? Choose Sign up."}</p>`;
  document.querySelectorAll("#acctBody [data-mode]").forEach((b) => (b.onclick = () => acctForm(b.dataset.mode)));
  $("#acctBody [data-x]").onclick = acctClose;
  $("#acctForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), btn = e.target.querySelector("[type=submit]");
    if (btn.disabled) return;
    btn.disabled = true; btn.textContent = signup ? "Creating…" : "Logging in…";
    try {
      const r = await post(`/api/account/${signup ? "signup" : "login"}`, { email: f.get("email"), password: f.get("password") });
      A.user = r.user; await loadAccount(); acctHome();
    } catch (err) { acctForm(mode, err.message); }
  };
}

function acctHome(msg = "") {
  const u = A.user;
  $("#acctBody").innerHTML = `<h3 id="acctTitle">Your account</h3>
    <div class="row"><span>Email</span><b>${esc(u.email)}</b></div>
    <div class="row"><span>Telegram alerts</span>${u.telegram ? `<span class="ok">Connected${u.telegram_name ? ` (@${esc(u.telegram_name)})` : ""}</span>` : "<span>Not connected</span>"}</div>
    ${msg ? `<p class="note">${msg}</p>` : ""}
    <div class="choices">
      ${u.telegram ? `<button class="quiet" id="tgOff">Disconnect Telegram</button>` : A.bot ? `<button class="primary" id="tgOn">Connect Telegram</button>` : ""}
      <button class="quiet" id="acctOut">Log out</button><button class="quiet" data-x>Close</button>
    </div>
    <p class="note">${u.telegram ? "Every guard decision you make while logged in is sent to your Telegram." : A.bot ? `Connect once: Telegram opens @${esc(A.bot)}, you press Start, and your alerts are linked to this account.` : "Telegram is not set up on this server."}</p>`;
  $("#acctBody [data-x]").onclick = acctClose;
  $("#acctOut").onclick = async () => { try { await post("/api/account/logout"); } catch {} A.user = null; await loadAccount(); acctClose(); };
  if ($("#tgOff")) $("#tgOff").onclick = async () => {
    try { A.user = (await post("/api/account/telegram/disconnect")).user; loadAccount(); acctHome(); }
    catch (e) { await loadAccount(); A.user ? acctHome(`<span class="err">${esc(e.message)}</span>`) : acctForm("login", "Your session ended. Log in again."); }
  };
  if ($("#tgOn")) $("#tgOn").onclick = tgConnect;
}

async function tgConnect() {
  // Open the tab inside the tap itself: phones (iOS Safari especially) block a window opened after a network wait.
  let link, w = null;
  try { w = window.open("", "_blank"); } catch {}
  try { link = await post("/api/account/telegram/start"); } catch (e) { if (w) w.close(); return acctHome(`<span class="err">${esc(e.message)}</span>`); }
  if (w) { try { w.opener = null; w.location.href = link.url; } catch { w.close(); } }
  acctHome(`Open <a href="${esc(link.url)}" target="_blank" rel="noopener">@${esc(link.bot)}</a> in Telegram and press <b>Start</b>.<br>
    If nothing happens, send the bot this code as a message: <b style="font-size:20px;letter-spacing:.08em">${esc(link.code)}</b><br>Waiting for it…`);
  let tries = 0;
  clearInterval(A.poll);
  A.poll = setInterval(async () => {
    tries++;
    try {
      const r = await post("/api/account/telegram/check");
      if (r.user && r.user.telegram) { clearInterval(A.poll); A.user = r.user; loadAccount(); acctHome('<span class="ok">Telegram connected.</span> You will get a confirmation message there.'); return; }
    } catch {}
    if (tries >= 60) { clearInterval(A.poll); acctHome(`Not linked yet. <a href="${esc(link.url)}" target="_blank" rel="noopener">Open the link again</a>, press Start, then choose Connect Telegram once more.`); }
  }, 3000);
}

// ---------------------------------------------------------------- wiring
$("#acctBtn").onclick = acctOpen;
$("#acct").addEventListener("close", () => { clearInterval(A.poll); A.poll = null; });
const refresh = debounce(() => { loadPlates(); if (S.sel && S.detail && S.detail.meta.id === S.sel) { days(); replay(); } }, 180);
$("#limit").oninput = (e) => { step(1); S.limit = +e.target.value; $("#limitOut").textContent = S.limit + "%"; $("#planeLimit").textContent = S.limit + "%"; emit("xray:limit", { limit: S.limit }); refresh(); };
$("#plates").innerHTML = Array.from({ length: 5 }, () => `<div class="skeleton" aria-hidden="true"></div>`).join("");
$("#amount").onchange = (e) => { const v = +e.target.value; if (v >= 1 && v <= 1e7) { S.amount = v; refresh(); } else e.target.value = S.amount; };
$("#vDay").onchange = (e) => { S.day = e.target.value; replay(); days(); };
$("#vSize").oninput = (e) => ($("#vSizeOut").textContent = e.target.value + "%");
$("#vSize").onchange = (e) => { S.size = e.target.value / 100; replay(); };
$("#vPlay").onclick = () => replay(true);
$("#vCopy").onclick = () => copy(S.sel);
// Redraw the replay charts at the new width when a phone rotates or a window is resized.
let lastW = window.innerWidth;
window.addEventListener("resize", debounce(() => { if (window.innerWidth !== lastW) { lastW = window.innerWidth; if (lastDraw) lastDraw(); } }, 150));
loadMarket(); loadPlates(); loadActions(); loadAccount(); setInterval(loadMarket, 30000); setInterval(loadActions, 30000);
