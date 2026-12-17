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
let step = (n) => document.querySelectorAll("#journey li").forEach((li) => li.classList.toggle("on", +li.dataset.step <= n));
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
    const verdict = c.status === "grey" ? "Too few trades to score."
      : c.status === "red" ? `<b>${c.days_over_limit} of ${c.days_tested}</b> crash days break ${S.limit}%`
      : `Inside ${S.limit}% on all <b>${c.days_tested}</b> days`;
    const conf = c.confidence || { level: "low", reasons: [] };
    return `<button class="plate ${cls}${first ? " enter" : ""}" data-id="${c.id}" aria-pressed="${S.sel === c.id}">
      <div class="plate-top"><h2>${esc(c.name)}</h2><span class="conf ${conf.level}" title="${esc(conf.reasons.join(" · "))}">${conf.level} confidence</span></div>
      <dl class="card"><div><dt>Delta card</dt><dd>${pc(c.card_return_pct, 1)}</dd></div><div><dt>Drawdown</dt><dd>${c.card_drawdown_pct.toFixed(1)}%</dd></div><div><dt>Lev</dt><dd>${c.leverage}x</dd></div></dl>
      ${trace(S.traces[c.id], c.status)}
      <div class="xl">X-ray · worst crash day</div>
      <div class="worst" data-v="${c.status === "grey" ? "" : c.worst_bad_pct}">${c.status === "grey" ? "Not scored" : pc(c.worst_bad_pct, 0)}</div>
      <p class="verdict">${verdict}</p>
      ${c.proof ? `<p class="proofline">Said ${pc(c.proof.said_pct, 0)} · real ${pc(c.proof.real_pct, 0)} <span>${day(c.proof.date).slice(0, -5)}</span></p>` : ""}</button>`;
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
      <div><dt>Opens</dt><dd>${entry}</dd></div>
      <div><dt>Strikes</dt><dd>${t.put_dist_pct.toFixed(1)}/+${t.call_dist_pct.toFixed(1)}%</dd></div>
      <div><dt>Size per leg today</dt><dd>${t.size_mult.toFixed(1)}× capital</dd></div>
      <div><dt>Exits early</dt><dd>${Math.round(d.early_exit_share * 100)}%</dd></div>
    </dl>
    <div class="why"><p>Learned from ${d.n_trades_learned} real trades (${d.n_training_rows.toLocaleString()} trade-minutes). What drives its exits:</p>
    ${fi.slice(0, 4).map(([k, v]) => `<div class="fi"><span>${names[k] || k}</span><i style="width:${Math.max(4, Math.round((100 * v) / max))}%"></i></div>`).join("")}</div>`;
}

async function check() {
  $("#vCheck").innerHTML = "Loading…";
  const sid = S.sel;
  try {
    const r = await api(`/api/strategies/${sid}/check`);
    if (sid !== S.sel) return;
    const c = r.check, o = r.out_of_sample, d = S.detail;
    const conf = (S.cards.find((x) => x.id === sid) || {}).confidence || { level: "low", reasons: [] };
    const vs = (label, said, real) => `<div class="vs"><span class="l">${label}</span><span><small>X-ray said</small><b>${pc(said)}</b></span><span><small>Real</small><b>${pc(real)}</b></span><span><small>Gap</small><b>${Math.abs(real - said).toFixed(1)} pts</b></span></div>`;
    $("#vCheck").innerHTML = `<div class="check">
      ${vs(`Worst real trade · ${day(c.day)} · day hidden from the AI`, c.bad_pct, c.real_pct)}
      ${o && o.day && o.day !== c.day ? vs(`Unseen · trained before ${day(o.cutoff)}, tested ${day(o.day)}`, o.bad_pct, o.real_pct) : ""}
      <p class="confline"><span class="conf ${conf.level}">${conf.level} confidence</span> ${conf.reasons.map(esc).join(" · ")}. Tracks real P&L at <b>${d.correlation}</b>.</p></div>`;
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
  // The explainer's story as a timeline: one short card per moment, the time pulled out as a stamp.
  $("#vStory").innerHTML = `<h3>What happened</h3><ol class="tline">${r.story.map((x) => {
    const m = x.match(/^(?:At|By) (\d\d:\d\d) IST,? (.*)$/), t = m ? m[1] : "", txt = m ? m[2] : x;
    const bad = /limit|bad case|×/.test(x);
    return `<li class="${bad ? "bad" : ""}"><time>${t || "·"}</time><span>${esc(txt.charAt(0).toUpperCase() + txt.slice(1))}</span></li>`;
  }).join("")}</ol>`;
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
  const f = (v) => (Math.abs(v) >= 10000 && small ? (v / 1000).toFixed(1) + "k" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(0));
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
const C = { traders: 1000, quit: 30, seeded: false }; // the money calculator's two sliders
async function loadValue() {
  const seq = ++valueSeq;
  try {
    const v = await api(`/api/value?limit_pct=${S.limit}&amount=${S.amount}&traders=${C.traders}&quit_pct=${C.quit}`);
    if (seq !== valueSeq) return;
    const c = v.calculator;
    $("#cTradersOut").textContent = C.traders.toLocaleString("en-US");
    $("#value").innerHTML = `<div class="nums">
        <div><strong>${usd(v.capital_over_limit_usd)}</strong><span>live copied capital whose worst crash day breaks a ${v.limit_pct}% limit</span></div>
        <div><strong>${c.at_risk_traders.toLocaleString("en-US")}</strong><span>of ${c.traders.toLocaleString("en-US")} traders would meet a loss past their limit</span></div>
        <div class="good"><strong>${c.kept_traders.toLocaleString("en-US")}</strong><span>traders Delta keeps instead of losing</span></div>
        <div class="good"><strong>${usd(c.fees_saved_per_year_usd)}</strong><span>fees a year from the traders kept</span></div>
      </div>
      <div class="nums2"><span>Volume these traders bring <b>${usd(c.volume_per_month_usd)}</b>/month</span><span>Fees <b>${usd(c.fees_per_month_usd)}</b>/month</span><span>Real copiers on Delta today <b>${(v.live_traders || 0).toLocaleString("en-US")}</b></span></div>
      <p class="fine">Fee = 0.03% of notional per fill, from each strategy's real trades per day and size. Traders spread like Delta's live subscribers.</p>`;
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
  if (r.watch_block) {
    out.innerHTML = `<h3 id="gTitle">${esc(card.name)}</h3><span class="decision pause">Paused by the live watch</span>${five(r.action, { reasons: [r.watch_block] })}
      <div class="choices"><button class="quiet" data-close>OK</button><button class="risky" id="gAnyway">Copy anyway</button></div>`;
    $("#gAnyway").onclick = () => copy(id, { go_anyway: true });
  } else if (d.action === "pause" && !extra.fraction && !extra.go_anyway && !extra.hedge) {
    out.innerHTML = `<h3 id="gTitle">${esc(card.name)}</h3><span class="decision pause">Copy paused · nothing sent</span>
      ${five(r.action, d)}
      <div class="hedge" id="gHedge"></div>
      <div class="choices">
        ${d.suggested_fraction > 0 ? `<button class="primary" id="gResize">Resize · copy ${usd(d.suggested_amount)}</button>` : ""}
        <button class="primary alt" id="gHedgeBtn">Hedge it</button>
        <button class="quiet" data-close>Don't copy</button>
        <button class="risky" id="gAnyway">Full ${usd(d.amount)} anyway</button>
      </div><p class="note">You decide. X-ray never closes your positions.</p>`;
    if ($("#gResize")) $("#gResize").onclick = () => copy(id, { fraction: d.suggested_fraction });
    $("#gAnyway").onclick = () => copy(id, { go_anyway: true });
    $("#gHedgeBtn").onclick = () => hedgePreview({ strategy_id: id }, () => copy(id, { hedge: true }));
  } else {
    out.innerHTML = `<h3 id="gTitle">${esc(card.name)}</h3>
      <span class="decision ${r.error ? "pause" : d.action === "allow" ? "allow" : "done"}">${r.error ? "Order not placed" : extra.hedge ? `Hedged · ${Math.round(r.fraction * 100)}% size` : extra.go_anyway ? "Copied at full size" : extra.fraction ? `Copied at ${Math.round(r.fraction * 100)}%` : "Fits your limit · copied"}</span>
      ${five(r.action, d, r.hedge)}${ordersHtml(r.orders)}${r.error ? `<p class="err">${esc(r.error)}</p>` : ""}
      <div class="choices"><button class="quiet" data-close>Close</button></div>`;
  }
  bindClose(); loadActions();
}

const ordersHtml = (orders) => orders && orders.length
  ? `<div class="orders"><b>Sent to Delta testnet</b>${orders.map((o) => `<div><span class="side ${o.side}">${o.side}</span> ${o.size} × ${esc(o.symbol)} @ ${o.limit_price} · <span class="m">#${o.order_id} ${o.state}</span></div>`).join("")}<div class="sub">Post-only demo orders, cancelled after 60 s.</div></div>` : "";

// The hedge, before it is placed: the worst day replayed again with wings, and today's wings with their cost.
async function hedgePreview(body, place) {
  const box = $("#gHedge"), btn = $("#gHedgeBtn");
  if (!box) return;
  btn.disabled = true; btn.textContent = "Replaying with wings…";
  box.innerHTML = `<div class="hedge-load"><span class="spin"></span>Replaying the worst day with protective options on Delta's real prices…</div>`;
  let h;
  try { h = await post("/api/hedge", { ...body, limit_pct: S.limit, amount: S.amount }); }
  catch (e) { box.innerHTML = `<p class="err">${esc(e.message)}</p>`; btn.textContent = "Hedge it"; btn.disabled = false; return; }
  if (!h.available) { box.innerHTML = `<p class="note">${esc(h.why)}</p>`; btn.remove(); return; }
  const bar = (v) => `<i style="width:${Math.min(100, Math.abs(v))}%"></i>`;
  box.innerHTML = `<div class="hedge-card">
    <div class="hc-row"><span>Without hedge</span><span class="hbar red">${bar(h.unhedged_pct)}</span><b class="red">${pc(h.unhedged_pct)}</b></div>
    <div class="hc-row"><span>With hedge</span><span class="hbar green">${bar(h.hedged_pct)}</span><b class="green">${pc(h.hedged_pct)}</b></div>
    <div class="hc-row lim"><span>Your limit</span><span class="hbar">${bar(-S.limit)}</span><b>−${S.limit}%</b></div>
    <p>${h.today ? `Buy ${h.today.wings.map((w) => `${w.size} × <b>${esc(w.symbol)}</b>`).join(" + ")} · cost ${usd(h.today.cost_usd)} today.` : ""}
    ${h.fits ? "Fits your limit at full size." : `Hedged, <b>${Math.round(h.fraction * 100)}%</b> of your size fits (without hedge: ${Math.round(h.fraction_without_hedge * 100)}%).`}</p></div>`;
  btn.disabled = false; btn.textContent = h.fraction > 0 ? `Place hedged · ${usd(S.amount * h.fraction)}` : "No hedged size fits";
  btn.disabled = !(h.fraction > 0);
  btn.onclick = place;
}
function bindClose() { document.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => $("#guard").close())); }

// The five things the guidelines ask the page to show, for one decision.
// Shown as five small cards in a row: what the trader did, what X-ray saw, the decision, why, the action.
function five(a, d, h) {
  if (!a) return `<ul>${d.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
  const why = h && h.why ? [h.why] : d.reasons;
  return `<ol class="five">
    <li><span>You did</span><p>${esc(a.trader)}</p></li>
    <li><span>X-ray saw</span><p>${esc(a.detected)}</p></li>
    <li class="dec"><span>Decision</span><p>${esc(a.decision)}</p></li>
    <li class="whyc"><span>Why</span><p>${why.map(esc).join("<br>")}</p></li>
    <li class="act ${a.action === "blocked" ? "blocked" : /placed/.test(a.action) ? "placed" : ""}"><span>Action</span><p>${esc(a.action)}</p></li></ol>`;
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

let lastUid;
async function loadAccount() {
  try { const r = await api("/api/account"); A.user = r.user; A.bot = r.bot; } catch { A.user = null; }
  $("#acctBtn").textContent = A.user ? A.user.email : "Log in / Sign up";
  loadAlerts();
  const uid = A.user ? A.user.id : null;
  if (uid !== lastUid) { // logged in or out: show that person's own data
    lastUid = uid; S.log = [];
    $("#actions").innerHTML = `<tr><td colspan="7" class="empty">${A.user ? "Your decisions appear here, saved to your account." : "Nothing yet. Pick a red strategy and press Copy: the guard's decision appears here."}</td></tr>`;
    loadActions(); loadSaved(); loadPrefs();
  }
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

// ---------------------------------------------------------------- X-ray your own strategy
// The trader's own position, replayed day by day on Delta's 1-minute option marks. One crash day per request,
// four at a time, so each answer arrives as soon as Delta's prices for that day are in.
const PRESETS = {
  strangle: [["sell", "put", -3], ["sell", "call", 3]], straddle: [["sell", "put", 0], ["sell", "call", 0]],
  condor: [["sell", "put", -2], ["buy", "put", -5], ["sell", "call", 2], ["buy", "call", 5]],
  sput: [["sell", "put", -3]], scall: [["sell", "call", 3]], lstrangle: [["buy", "put", -3], ["buy", "call", 3]],
};
const M = { results: [], next: 0, total: null, busy: false, run: 0, sel: null, savedId: null, key: "", saved: [] };
const BATCH = 6, PARALLEL = 4;

function setLegs(legs) {
  $("#mLegs").innerHTML = legs.map(([side, kind, dist]) => `<div class="leg">
    <select data-k="side" aria-label="Sell or buy"><option value="sell"${side === "sell" ? " selected" : ""}>Sell</option><option value="buy"${side === "buy" ? " selected" : ""}>Buy</option></select>
    <select data-k="kind" aria-label="Put or call"><option value="put"${kind === "put" ? " selected" : ""}>Put</option><option value="call"${kind === "call" ? " selected" : ""}>Call</option></select>
    <input data-k="dist" type="number" step="0.5" min="-40" max="40" value="${dist}" aria-label="Strike distance from spot, %" inputmode="decimal">
    <button type="button" class="x" aria-label="Remove this leg">×</button></div>`).join("");
  document.querySelectorAll("#mLegs .x").forEach((b, i) => (b.onclick = () => {
    const l = readLegs(); if (l.length <= 1) return; l.splice(i, 1); setLegs(l); $("#mPreset").value = "custom";
  }));
  $("#mAddLeg").hidden = legs.length >= 4;
}
const readLegs = () => [...document.querySelectorAll("#mLegs .leg")].map((r) => [r.querySelector("[data-k=side]").value, r.querySelector("[data-k=kind]").value, r.querySelector("[data-k=dist]").value]);
function readSpec() {
  return { name: $("#mName").value.trim() || "My strategy", underlying: $("#mUnd").value, leverage: +$("#mLev").value,
    entry_ist: $("#mEntry").value, stop_loss_pct: +$("#mSL").value || 0, take_profit_pct: +$("#mTP").value || 0,
    legs: readLegs().map(([side, kind, d]) => ({ side, kind, dist_pct: +d })) };
}
function writeSpec(s) {
  $("#mName").value = s.name; $("#mUnd").value = s.underlying; $("#mLev").value = s.leverage; $("#mEntry").value = s.entry_ist;
  $("#mSL").value = s.stop_loss_pct; $("#mTP").value = s.take_profit_pct; $("#mPreset").value = "custom";
  setLegs(s.legs.map((l) => [l.side, l.kind, l.dist_pct]));
}
const legText = (s) => s.legs.map((l) => `${l.side} ${l.kind} ${l.dist_pct > 0 ? "+" : ""}${l.dist_pct}%`).join(", ");

async function runMine(more = false) {
  const spec = readSpec(), key = JSON.stringify(spec);
  $("#mErr").hidden = true;
  if (M.busy) return;
  if (!more || key !== M.key) { M.results = []; M.next = 0; M.total = null; M.sel = null; M.key = key; M.run++; mineToday(spec); }
  const run = M.run, start = M.next, end = M.total == null ? start + BATCH : Math.min(M.total, start + BATCH);
  if (start >= end) return;
  M.busy = true; $("#mRun").disabled = true; $("#mRun").textContent = "Replaying…";
  const pending = []; for (let i = start; i < end; i++) pending.push(i);
  M.pending = pending.length; renderMine();
  const worker = async () => {
    while (pending.length && run === M.run) {
      const off = pending.shift();
      try {
        const r = await post("/api/mine/run", { spec, offset: off, count: 1 });
        if (run !== M.run) return;
        M.total = r.total_days; (r.results || []).forEach((x) => M.results.push({ ...x, off }));
      } catch (e) {
        if (run !== M.run) return;
        if (/must|Use|Each|Entry|17:30|Underlying/.test(e.message)) { pending.length = 0; $("#mErr").textContent = e.message; $("#mErr").hidden = false; }
        else M.results.push({ off, date: null, error: e.message });
      }
      M.pending = Math.max(0, M.pending - 1); renderMine();
    }
  };
  await Promise.all(Array.from({ length: PARALLEL }, worker));
  if (run !== M.run) return;
  M.next = end; M.busy = false; M.pending = 0; $("#mRun").disabled = false; $("#mRun").textContent = "Replay on crash days";
  renderMine();
}

async function mineToday(spec) {
  $("#mToday").innerHTML = `<h3>Today on Delta</h3><p class="sub">Loading the live option chain…</p>`;
  try {
    const t = await post("/api/mine/today", { spec, amount: S.amount });
    $("#mToday").innerHTML = `<h3>Today on Delta, for ${usd(S.amount)}</h3>
      <div class="tl">${t.legs.map((l) => `<span>${l.side === "sell" ? "Sell" : "Buy"} ${l.size} × <b>${esc(l.symbol)}</b> at ${l.mark_price.toFixed(1)}</span>`).join("")}</div>
      <p class="sub">${spec.underlying} ${usd(t.spot)} live. Expires ${istTime(t.expiry)} IST (in ${Math.floor(t.minutes_to_expiry / 60)} h ${t.minutes_to_expiry % 60} min). Net premium ${t.net_premium_usd >= 0 ? "received" : "paid"}: $${Math.abs(t.net_premium_usd).toFixed(2)}.</p>`;
  } catch (e) { $("#mToday").innerHTML = `<h3>Today on Delta</h3><p class="err">${esc(e.message)}</p>`; }
}

const mineOk = () => M.results.filter((r) => r.exit_pct != null);
function mineWorst() { const ok = mineOk(); return ok.length ? ok.reduce((a, b) => (b.exit_pct < a.exit_pct ? b : a)) : null; }

function renderMine() {
  const ok = mineOk(), w = mineWorst(), over = ok.filter((r) => r.exit_pct <= -S.limit).length;
  const rows = M.results.slice().sort((a, b) => a.off - b.off);
  if (!M.results.length && !M.pending) {
    $("#mSummary").innerHTML = `<p class="mine-empty">Set up your position on the left and press <b>Replay on crash days</b>. The biggest crash days are tested first.</p>`;
    $("#mChart").innerHTML = ""; $("#mDays").innerHTML = ""; return;
  }
  const loss = w ? -w.exit_pct : 0, frac = w && loss > S.limit ? Math.max(0, Math.min(1, S.limit / loss)) : 1;
  $("#mSummary").innerHTML = `<dl class="msum">
      <div><dt>Worst day, your exits</dt><dd class="${w ? (loss > S.limit ? "red" : "green") : ""}">${w ? pc(w.exit_pct) : "…"}</dd></div>
      <div><dt>Days over your ${S.limit}% limit</dt><dd class="${over ? "red" : ok.length ? "green" : ""}">${ok.length ? `${over} of ${ok.length}` : "…"}</dd></div>
      <div><dt>Crash days tested</dt><dd>${ok.length}${M.total ? `<small style="font-size:14px;color:var(--ink-2)"> / ${M.total}</small>` : ""}</dd></div></dl>
    ${w && !M.busy ? `<div class="mverdict">${loss > S.limit
      ? `<span class="decision pause">Breaks your limit</span><span>On ${day(w.date)} it ends at ${pc(w.exit_pct)}. At ${Math.round(frac * 100)}% of the size (${usd(S.amount * frac)}) that day stops at your ${S.limit}%.</span>`
      : `<span class="decision allow">Fits your limit</span><span>No tested day ends beyond ${S.limit}%.</span>`}
      <div class="choices"><button class="primary" id="mGuard">Place it through the guard</button></div></div>` : ""}`;
  if ($("#mGuard")) $("#mGuard").onclick = () => mineCopy();
  const sel = M.results.find((r) => r.date && r.date === M.sel && r.series) || w;
  if (sel && sel.series) drawMine(sel); else $("#mChart").innerHTML = "";
  const pend = Array.from({ length: M.pending || 0 }, () => `<tr class="pending"><td data-l="Crash day">Loading from Delta…</td><td></td><td class="n" data-l="Your exit"></td><td></td><td></td></tr>`).join("");
  $("#mDays").innerHTML = `<table class="mdays"><thead><tr><th>Crash day</th><th>Move</th><th>Your exit</th><th>How it ended</th><th>Deepest</th></tr></thead><tbody>
    ${rows.map((r) => r.error ? `<tr><td data-l="Crash day">${r.date ? day(r.date) : "–"}</td><td class="m" colspan="4" data-l="Result">${esc(r.error)}</td></tr>`
      : `<tr data-date="${r.date}" aria-current="${sel && r.date === sel.date}"><td data-l="Crash day">${day(r.date)}</td><td class="m" data-l="Move">${r.move_pct}%</td>
        <td class="n ${r.exit_pct <= -S.limit ? "over" : "in"}" data-l="Your exit">${pc(r.exit_pct)}</td>
        <td data-l="How it ended">${esc(r.exit_reason)}, ${istTime(r.exit_time)} IST</td><td class="m" data-l="Deepest">${pc(r.deepest_pct)}</td></tr>`).join("")}${pend}</tbody></table>
    ${M.total != null && M.next < M.total && !M.busy ? `<button class="ghostbtn mmore" id="mMore">Test ${Math.min(BATCH, M.total - M.next)} more crash days</button>` : ""}`;
  document.querySelectorAll("#mDays tr[data-date]").forEach((tr) => (tr.onclick = () => { M.sel = tr.dataset.date; renderMine(); }));
  if ($("#mMore")) $("#mMore").onclick = () => runMine(true);
}

function drawMine(r) {
  const W = Math.max(300, Math.min(1000, Math.round($("#mChart").clientWidth || 800))), small = W < 640, s = r.series;
  const hl = [{ y: -S.limit, c: COLORS.breach, l: small ? `limit −${S.limit}%` : `your limit −${S.limit}%` }, { y: 0, c: COLORS.grid, l: "" }];
  const spec = JSON.parse(M.key || "{}");
  if (spec.stop_loss_pct) hl.push({ y: -spec.stop_loss_pct, c: COLORS.dim, l: `stop −${spec.stop_loss_pct}%` });
  const strikes = r.legs.map((l) => ({ y: l.strike, c: l.side === "sell" ? COLORS.breach : COLORS.fits, l: small ? `${l.kind} ${l.strike >= 10000 ? (l.strike / 1000).toFixed(1) + "k" : l.strike}` : `${l.side} ${l.kind} ${l.strike.toLocaleString()}` }));
  $("#mChart").innerHTML = `<p class="film-foot" style="margin:12px 0 4px"><b>${day(r.date)}</b>: ${esc(spec.underlying || "")} moved ${r.move_pct}% from the open. Opened ${istTime(r.entry)} IST at ${usd(r.spot0)}, options expire ${istTime(r.expiry)} IST. Held to expiry it would have ended at ${pc(r.hold_to_expiry_pct)}.</p>
    <div class="film">${chart(s.time, s.spot, small ? 140 : 160, strikes, [], "spot", W)}${chart(s.time, s.pnl_pct, small ? 210 : 230, hl, [{ t: r.exit_time, c: r.exit_pct <= -S.limit ? COLORS.breach : COLORS.fits, l: `${r.exit_reason} ${pc(r.exit_pct)}` }], "P&L % of capital", W)}</div>`;
}

let mineBusy = false;
async function mineCopy(extra = {}) {
  if (mineBusy) return;
  const dlg = $("#guard"), out = $("#guardBody"), spec = JSON.parse(M.key), name = `${spec.name} (yours)`;
  out.innerHTML = `<p>Checking ${esc(name)} against your ${S.limit}% limit…</p>`;
  if (!dlg.open) dlg.showModal();
  let r; mineBusy = true;
  try { r = await post("/api/mine/copy", { spec, amount: S.amount, limit_pct: S.limit, results: mineOk().map((x) => ({ date: x.date, exit_pct: x.exit_pct, proof: x.proof })), ...extra }); }
  catch (e) { out.innerHTML = `<p class="err">${esc(e.message)}</p><div class="choices"><button class="quiet" data-close>Close</button></div>`; bindClose(); return; }
  finally { mineBusy = false; }
  const d = r.decision;
  if (r.action) { S.log.unshift(r.action); renderLog(); }
  if (r.watch_block) {
    out.innerHTML = `<h3 id="gTitle">${esc(name)}</h3><span class="decision pause">Paused by the live watch</span>${five(r.action, { reasons: [r.watch_block] })}
      <div class="choices"><button class="quiet" data-close>OK</button><button class="risky" id="gAnyway">Place anyway</button></div>`;
    $("#gAnyway").onclick = () => mineCopy({ go_anyway: true });
  } else if (d.action === "pause" && !extra.fraction && !extra.go_anyway && !extra.hedge) {
    out.innerHTML = `<h3 id="gTitle">${esc(name)}</h3><span class="decision pause">Order paused · nothing sent</span>${five(r.action, d)}
      <div class="hedge" id="gHedge"></div>
      <div class="choices">${d.fraction > 0 ? `<button class="primary" id="gResize">Resize · place ${usd(d.suggested_amount)}</button>` : ""}
        <button class="primary alt" id="gHedgeBtn">Hedge it</button>
        <button class="quiet" data-close>Don't place it</button><button class="risky" id="gAnyway">Full ${usd(d.amount)} anyway</button></div>
      <p class="note">You decide. X-ray never closes your positions.</p>`;
    if ($("#gResize")) $("#gResize").onclick = () => mineCopy({ fraction: d.fraction });
    $("#gAnyway").onclick = () => mineCopy({ go_anyway: true });
    $("#gHedgeBtn").onclick = () => hedgePreview({ spec, worst_date: d.worst_date }, () => mineCopy({ hedge: true }));
  } else {
    out.innerHTML = `<h3 id="gTitle">${esc(name)}</h3><span class="decision ${r.error ? "pause" : d.action === "allow" ? "allow" : "done"}">${r.error ? "Order not placed" : extra.hedge ? `Hedged · ${Math.round(r.fraction * 100)}% size` : extra.go_anyway ? "Placed at full size" : extra.fraction ? `Placed at ${Math.round(r.fraction * 100)}%` : "Fits your limit · placed"}</span>
      ${five(r.action, d, r.hedge)}${ordersHtml(r.orders)}${r.error ? `<p class="err">${esc(r.error)}</p>` : ""}<div class="choices"><button class="quiet" data-close>Close</button></div>`;
  }
  bindClose(); loadActions();
}

// Saved strategies live in the trader's account (Postgres on the hosted app).
async function loadSaved() {
  if (!A.user) {
    $("#mSaved").innerHTML = `<div class="cta-row"><span><b>Keep your work.</b> A free account saves your strategies, your limit and amount, and your decision history.</span>
      <button class="primary btn" type="button" id="mSign">Sign up free</button><button class="link" type="button" id="mLogin">Log in</button></div>`;
    $("#mSign").onclick = () => { $("#acct").showModal(); acctForm("signup"); };
    $("#mLogin").onclick = () => { $("#acct").showModal(); acctForm("login"); };
    return;
  }
  try { M.saved = (await api("/api/mine")).strategies; } catch (e) { $("#mSaved").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  $("#mSaved").innerHTML = `<h3>Your saved strategies</h3>${M.saved.length ? `<ul>${M.saved.map((x) => `<li>
      <span><b>${esc(x.name)}</b> <span class="m">${esc(x.spec.underlying)} · ${esc(legText(x.spec))} · ${x.spec.leverage}x · opens ${esc(x.spec.entry_ist)} IST${x.spec.stop_loss_pct ? ` · stop ${x.spec.stop_loss_pct}%` : ""}</span>
      ${x.summary && x.summary.worst_exit_pct != null ? `<br><span class="m">Last X-ray: worst <span class="${x.summary.worst_exit_pct <= -(x.summary.limit_pct || 20) ? "bad" : "ok"}">${pc(x.summary.worst_exit_pct)}</span> on ${day(x.summary.worst_date)}, ${x.summary.days} days tested</span>` : ""}</span>
      <button class="link" data-load="${x.id}">Open</button><button class="link" data-del="${x.id}">Delete</button></li>`).join("")}</ul>`
    : `<p class="mine-empty">Nothing saved yet. Build a strategy above and press <b>Save to my account</b>.</p>`}`;
  document.querySelectorAll("[data-load]").forEach((b) => (b.onclick = () => {
    const x = M.saved.find((s) => s.id === +b.dataset.load); if (!x) return;
    writeSpec(x.spec); M.savedId = x.id; $("#mine").scrollIntoView({ behavior: "smooth" }); runMine();
  }));
  document.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this saved strategy?")) return;
    try { await api(`/api/mine/${b.dataset.del}`, { method: "DELETE" }); if (M.savedId === +b.dataset.del) M.savedId = null; } catch {}
    loadSaved();
  }));
}

async function saveMine() {
  if (!A.user) { $("#acct").showModal(); acctForm("signup", ""); $("#acctBody .note").textContent = "Create a free account to save this strategy."; return; }
  const spec = readSpec(), w = mineWorst(), same = JSON.stringify(spec) === M.key;
  const summary = same && w ? { days: mineOk().length, worst_exit_pct: w.exit_pct, worst_date: w.date, breaches: mineOk().filter((r) => r.exit_pct <= -S.limit).length, limit_pct: S.limit } : null;
  const btn = $("#mSave"); btn.disabled = true; btn.textContent = "Saving…";
  try {
    const existing = M.saved.find((s) => s.id === M.savedId && s.name === spec.name);
    const r = await post("/api/mine", { spec, summary, id: existing ? existing.id : null });
    M.savedId = r.strategy.id; btn.textContent = "Saved ✓"; loadSaved();
  } catch (e) { $("#mErr").textContent = e.message; $("#mErr").hidden = false; btn.textContent = "Save to my account"; }
  finally { btn.disabled = false; setTimeout(() => (btn.textContent = "Save to my account"), 1800); }
}

// The trader's own limit and amount follow their account.
const savePrefs = debounce(() => { if (A.user) post("/api/prefs", { limit_pct: S.limit, amount: S.amount }).catch(() => {}); }, 800);
async function loadPrefs() {
  if (!A.user) return;
  try {
    const p = (await api("/api/prefs")).prefs; if (!p) return;
    S.limit = p.limit_pct; S.amount = p.amount;
    $("#limit").value = S.limit; fillRange($("#limit")); $("#limitOut").textContent = S.limit + "%"; $("#planeLimit").textContent = S.limit + "%";
    $("#amount").value = S.amount; emit("xray:limit", { limit: S.limit }); refresh();
  } catch {}
}

$("#mPreset").onchange = (e) => { if (PRESETS[e.target.value]) setLegs(PRESETS[e.target.value]); };
$("#mLegs").addEventListener("input", () => ($("#mPreset").value = "custom"));
$("#mAddLeg").onclick = () => { const l = readLegs(); if (l.length < 4) { l.push(["buy", "put", -5]); setLegs(l); $("#mPreset").value = "custom"; } };
$("#mineForm").onsubmit = (e) => { e.preventDefault(); runMine(); };
$("#mSave").onclick = saveMine;
setLegs(PRESETS.strangle); renderMine();

// ---------------------------------------------------------------- wiring
$("#acctBtn").onclick = acctOpen;
$("#acct").addEventListener("close", () => { clearInterval(A.poll); A.poll = null; });
const refresh = debounce(() => { loadPlates(); if (S.sel && S.detail && S.detail.meta.id === S.sel) { days(); replay(); } renderMine(); }, 180);
$("#limit").oninput = (e) => { step(1); S.limit = +e.target.value; $("#limitOut").textContent = S.limit + "%"; $("#planeLimit").textContent = S.limit + "%"; emit("xray:limit", { limit: S.limit }); refresh(); savePrefs(); };
$("#plates").innerHTML = Array.from({ length: 5 }, () => `<div class="skeleton" aria-hidden="true"></div>`).join("");
$("#amount").onchange = (e) => { const v = +e.target.value; if (v >= 1 && v <= 1e7) { S.amount = v; refresh(); savePrefs(); if (M.key) mineToday(JSON.parse(M.key)); } else e.target.value = S.amount; };
$("#vDay").onchange = (e) => { S.day = e.target.value; replay(); days(); };
$("#vSize").oninput = (e) => ($("#vSizeOut").textContent = e.target.value + "%");
$("#vSize").onchange = (e) => { S.size = e.target.value / 100; replay(); };
$("#vPlay").onclick = () => replay(true);
$("#vCopy").onclick = () => copy(S.sel);
// Redraw the replay charts at the new width when a phone rotates or a window is resized.
let lastW = window.innerWidth;
window.addEventListener("resize", debounce(() => { if (window.innerWidth !== lastW) { lastW = window.innerWidth; if (lastDraw) lastDraw(); if (M.results.length) renderMine(); } }, 150));
loadMarket(); loadPlates(); loadAccount(); setInterval(loadMarket, 30000); setInterval(loadActions, 30000);
