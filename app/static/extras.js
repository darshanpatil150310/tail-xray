// Tail X-ray, the story layer: the scanned hero card, flash cards, stress test, live watch, money calculator,
// mind map, status strip and judge mode. Uses app.js's globals ($, S, api, post, pc, usd, day, esc, COLORS, ...).
// Every number here also comes from the API; nothing is typed in.

// ---------------------------------------------------------------- scroll: progress bar + chapters opening up
const chapters = [...document.querySelectorAll(".chapter")];
const opener = "IntersectionObserver" in window ? new IntersectionObserver((es) => es.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add("open"); opener.unobserve(e.target); }
}), { threshold: 0.08 }) : null;
chapters.forEach((c) => (opener ? opener.observe(c) : c.classList.add("open")));
// each block inside a chapter plays its reveal only once it is really on screen (phones scroll one block at a time)
const seer = "IntersectionObserver" in window ? new IntersectionObserver((es) => es.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add("seen"); seer.unobserve(e.target); }
}), { rootMargin: "0px 0px -15% 0px", threshold: 0 }) : null;
chapters.forEach((c) => [...c.children].forEach((k) => (seer ? seer.observe(k) : k.classList.add("seen"))));

// hero pin: the hero holds still while the scroll sweeps the X-ray fully left to right, then the page moves on
const PIN = { start: 0, len: 1 };
function layoutPin() {
  const hero = $("#hero"), pin = $("#heroPin"), space = $("#pinSpace"); if (!hero || !pin) return;
  const bar = document.querySelector(".bar"), bs = getComputedStyle(bar).position;
  const barH = bs === "sticky" || bs === "fixed" ? bar.offsetHeight : 0;
  // stick so the whole card is visible: under the bar if the hero fits, else with its bottom on the screen's bottom
  const top = Math.min(barH, innerHeight - hero.offsetHeight);
  hero.style.top = top + "px";
  const len = Math.round(innerHeight * (innerWidth < 760 ? 1.15 : 1.3));
  space.style.height = len + "px";
  PIN.start = Math.max(0, pin.getBoundingClientRect().top + scrollY - top);
  PIN.len = len * 0.8; // the last fifth holds the finished X-ray on screen before it scrolls away
  scanTo();
}
addEventListener("resize", debounce(layoutPin, 150));
addEventListener("load", layoutPin);
// the hero grows as live numbers arrive; keep the pin measured against its real height
if ("ResizeObserver" in window) new ResizeObserver(() => layoutPin()).observe($("#hero"));

let ticking = false;
function onScroll() {
  if (ticking) return; ticking = true;
  requestAnimationFrame(() => {
    ticking = false;
    const h = document.documentElement, max = h.scrollHeight - innerHeight;
    $("#progress").style.transform = `scaleX(${max > 0 ? scrollY / max : 0})`;
    scanTo();
  });
}
addEventListener("scroll", onScroll, { passive: true });

// ---------------------------------------------------------------- hero: a real Delta card, X-rayed on scroll
// The card on the left is what Delta's Marketplace shows (live return, drawdown, copiers). The beam reveals what
// is under it: the same strategy's worst replayed crash day, against your limit.
let scanSid = null;
function scanCard() {
  const cards = S.cards.filter((c) => c.status !== "grey");
  if (!cards.length) return;
  // the strongest contrast: the best-looking card return against the worst X-ray
  const gap = (c) => (c.card_return_pct || 0) - (c.worst_bad_pct || 0);
  const c = cards.reduce((a, b) => (gap(b) > gap(a) ? b : a));
  scanSid = c.id;
  const tr = S.traces[c.id];
  // a smooth "looks fine" line: the card's own return, drawn as Delta's cards do (rising)
  const calm = Array.from({ length: 40 }, (_, i) => 30 - i * 0.55 + Math.sin(i * 0.9) * 1.6);
  const calmPts = calm.map((v, i) => `${(i / 39) * 300},${v + 20}`).join(" ");
  $("#scanCard").innerHTML = `<div class="dcard">
      <div class="dc-top"><span class="dc-logo">Δ</span><div><b>${esc(c.name)}</b><small>Algo Marketplace · ${c.leverage}x</small></div><span class="dc-tag">Options</span></div>
      <div class="dc-ret"><small>All-time return</small><strong class="${c.card_return_pct >= 0 ? "" : "neg"}">${pc(c.card_return_pct, 2)}</strong></div>
      <svg viewBox="0 0 300 70" class="dc-line" aria-hidden="true"><polyline points="${calmPts}" fill="none" stroke="${c.card_return_pct >= 0 ? "#0a7d45" : "#e10600"}" stroke-width="2.5"/></svg>
      <dl class="dc-stats"><div><dt>Max drawdown</dt><dd>${c.card_drawdown_pct.toFixed(2)}%</dd></div><div><dt>Copiers</dt><dd>${(c.traders || 0).toLocaleString()}</dd></div><div><dt>Allocated</dt><dd>${usd(c.allocated_usd || 0)}</dd></div></dl>
      <div class="dc-btn">Copy strategy</div></div>`;
  let xr = "";
  if (tr && tr.pnl_pct) {
    const v = tr.pnl_pct, lo = Math.min(-S.limit * 1.2, ...v), hi = Math.max(3, ...v);
    const y = (p) => 18 + (1 - (p - lo) / (hi - lo)) * 150, pts = v.map((p, i) => `${(i / (v.length - 1)) * 300},${y(p).toFixed(1)}`).join(" ");
    xr = `<svg viewBox="0 0 300 190" aria-hidden="true">
      <line x1="0" x2="300" y1="${y(-S.limit)}" y2="${y(-S.limit)}" class="xr-lim"/><text x="296" y="${y(-S.limit) - 5}" text-anchor="end" class="xr-limt">your limit −${S.limit}%</text>
      <polyline points="${pts}" class="xr-glow"/><polyline points="${pts}" class="xr-line"/></svg>`;
  }
  $("#scanXray").innerHTML = `<div class="xr-in"><small>X-RAY · ${day(c.worst_date)}</small><strong>${pc(c.worst_bad_pct, 1)}</strong><span>worst real crash day, today's position</span>${xr}
    <em class="${c.status === "red" ? "red" : "green"}">${c.status === "red" ? `Breaks your ${S.limit}% limit` : `Fits your ${S.limit}% limit`}</em></div>`;
  layoutPin();
}
function scanTo(force) {
  const fig = $("#scan"); if (!fig) return;
  // 0 when the hero pins (the plain Delta card), 1 (fully X-rayed) before the pin lets go
  let k = Math.min(1, Math.max(0, (scrollY - PIN.start) / PIN.len));
  if (autoSweep != null) k = Math.max(k, autoSweep);
  fig.style.setProperty("--scan", (k * 100).toFixed(1) + "%");
  fig.classList.toggle("done", k > 0.97);
  $("#scanHint").textContent = k > 0.97 ? "X-rayed. Delta's card never showed this. Tap to replay it" : "Scroll to X-ray this card";
  void force;
}
let autoSweep = null;
function sweepOnce() {
  if (reduced) { autoSweep = 0.55; scanTo(); return; }
  const t0 = performance.now();
  const go = (t) => { const p = Math.min(1, (t - t0) / 1600); autoSweep = 0.55 * Math.sin(p * Math.PI) ; scanTo(); if (p < 1) requestAnimationFrame(go); else { autoSweep = null; scanTo(); } };
  setTimeout(() => requestAnimationFrame(go), 500);
}
$("#scan").addEventListener("click", () => { if (scanSid != null) { step(2); select(scanSid); } });

// ---------------------------------------------------------------- flash cards
let fIdx = 0;
const deck = [...document.querySelectorAll("#journey li")];
function flashTo(i) {
  fIdx = (i + deck.length) % deck.length;
  deck.forEach((li, j) => { li.dataset.pos = j - fIdx; li.classList.toggle("cur", j === fIdx); li.setAttribute("aria-hidden", j !== fIdx); });
  $("#fPos").textContent = `${fIdx + 1} / ${deck.length}`;
}
deck.forEach((li, j) => (li.onclick = () => flashTo(j === fIdx ? j + 1 : j)));
$("#fPrev").onclick = () => flashTo(fIdx - 1);
$("#fNext").onclick = () => flashTo(fIdx + 1);
$("#flash").addEventListener("keydown", (e) => { if (e.key === "ArrowRight") flashTo(fIdx + 1); if (e.key === "ArrowLeft") flashTo(fIdx - 1); });
let tx0 = null;
$("#flash").addEventListener("touchstart", (e) => (tx0 = e.touches[0].clientX), { passive: true });
$("#flash").addEventListener("touchend", (e) => { if (tx0 == null) return; const dx = e.changedTouches[0].clientX - tx0; if (Math.abs(dx) > 40) flashTo(fIdx + (dx < 0 ? 1 : -1)); tx0 = null; });
flashTo(0);
// the original step() lights cards as the trader moves through the journey; follow it
const _step = step;
step = (n) => { _step(n); flashTo(n - 1); };

function flashLive() {
  const red = S.cards.filter((c) => c.status === "red"), w = S.cards.filter((c) => c.worst_bad_pct != null).reduce((a, b) => (!a || b.worst_bad_pct < a.worst_bad_pct ? b : a), null);
  const pr = S.cards.find((c) => c.proof && c.confidence && c.confidence.level === "high") || S.cards.find((c) => c.proof);
  const set = (k, html) => document.querySelectorAll(`[data-live=${k}]`).forEach((el) => (el.innerHTML = html));
  set("limit", `${S.limit}%`);
  if (w) set("worst", pc(w.worst_bad_pct, 0));
  if (pr) set("proof", `<span>${pc(pr.proof.said_pct, 0)}</span><small> vs </small><span>${pc(pr.proof.real_pct, 0)}</span>`);
  set("guard", `${red.length}<small> of ${S.cards.length} paused</small>`);
}

// ---------------------------------------------------------------- 03 stress: worse than history
const ST = { seq: 0 };
function stressInit() {
  if ($("#sStrat").options.length || !S.cards.length) return;
  $("#sStrat").innerHTML = S.cards.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("") + `<option value="mine">My strategy (section 05)</option>`;
  const red = S.cards.find((c) => c.status === "red"); if (red) $("#sStrat").value = red.id;
  runStress();
}
async function runStress() {
  const seq = ++ST.seq, move = +$("#sMove").value, v = $("#sStrat").value;
  $("#sMoveOut").textContent = move + "%";
  let body;
  if (v === "mine") { try { body = { spec: readSpec() }; } catch { return; } } else body = { strategy_id: +v };
  $("#sOut").classList.add("busy");
  let r;
  try { r = await post("/api/stress", { ...body, move_pct: move, amount: S.amount, limit_pct: S.limit }); }
  catch (e) { if (seq === ST.seq) { $("#sOut").classList.remove("busy"); $("#sOut").innerHTML = `<p class="err">${esc(e.message)}</p>`; } return; }
  if (seq !== ST.seq) return;
  $("#sOut").classList.remove("busy");
  const biggest = r.biggest_real_move_pct, beyond = biggest && move > biggest;
  const at = biggest ? Math.min(100, ((biggest - 1) / 39) * 100) : 0;
  $("#sRuler").innerHTML = biggest ? `<i style="left:${at}%"></i><span style="left:${Math.min(80, Math.max(20, at))}%">biggest real ${r.underlying} day · ${biggest}%</span>` : "";
  const bar = (p) => Math.min(100, Math.abs(Math.min(0, p)));
  $("#sOut").innerHTML = `<div class="st-big ${r.breaks_limit ? "red" : "green"}">${pc(r.worst_pct, 0)}</div>
    <p class="st-cap">${r.underlying} ${r.side === "down" ? "falls" : "jumps"} ${move}% before expiry${beyond ? ", <b>bigger than any real day</b>" : ""}. Nothing closed on the way.</p>
    <div class="st-bars">
      <div><span>${r.underlying} −${move}%</span><i class="${-r.down_pct > S.limit ? "red" : ""}" style="width:${bar(r.down_pct)}%"></i><b>${pc(r.down_pct, 0)}</b></div>
      <div><span>${r.underlying} +${move}%</span><i class="${-r.up_pct > S.limit ? "red" : ""}" style="width:${bar(r.up_pct)}%"></i><b>${pc(r.up_pct, 0)}</b></div>
      <div class="lim" style="--lim:${Math.min(100, S.limit)}%"><span>Your limit</span><i></i><b>−${S.limit}%</b></div>
    </div>
    <p class="fine">Today's real position on Delta: ${r.legs.map((l) => `${l.side} ${l.size} × ${esc(l.symbol)}`).join(", ")}. Settles at intrinsic value.</p>`;
}
$("#sMove").addEventListener("input", debounce(runStress, 200));
$("#sMove").addEventListener("input", () => ($("#sMoveOut").textContent = $("#sMove").value + "%"));
$("#sStrat").onchange = runStress;

// ---------------------------------------------------------------- 04 live watch
async function runWatch() {
  let w;
  try { w = await api(`/api/watch?limit_pct=${S.limit}&amount=${S.amount}`); } catch (e) { w = { status: "unavailable", why: e.message }; }
  const label = { ok: "Inside your limit", exposed: `Safe now · an ${w.crash_move_pct || 8}% move would break your limit`, near: "Near your limit · new copies paused", over: "Over your limit · new copies paused", flat: "No open positions", unavailable: "Can't reach positions" }[w.status] || w.status;
  if (w.status === "unavailable" || w.status === "flat") {
    $("#wBody").innerHTML = `<div class="w-head ${w.status}"><span class="light"></span><b>${label}</b></div><p class="fine">${esc(w.why)}</p>`;
    return;
  }
  const gauge = (p) => Math.min(100, (Math.abs(Math.min(0, p)) / S.limit) * 100);
  $("#wBody").innerHTML = `<div class="w-head ${w.status}"><span class="light"></span><b>${label}</b><small>checked ${istTime(w.as_of)} IST · every minute</small></div>
    <div class="w-grid">
      <div class="w-num"><small>Open P&L now</small><strong class="${w.pnl_pct < 0 ? "red" : "green"}">${pc(w.pnl_pct)}</strong><span>${w.pnl_usd >= 0 ? "+" : "−"}$${Math.abs(w.pnl_usd).toFixed(2)} on ${usd(w.capital)}</span></div>
      <div class="w-num"><small>If ${w.positions[0].underlying} moves ${w.crash_move_pct}% ${w.crash_side}</small><strong class="${-w.crash_pct >= S.limit ? "red" : ""}">${pc(w.crash_pct)}</strong>
        <div class="gauge"><i style="width:${gauge(w.crash_pct)}%"></i><b style="left:100%">limit</b></div></div>
      <table class="w-legs"><tbody>${w.positions.map((p) => `<tr><td>${p.size < 0 ? "Short" : "Long"} ${Math.abs(p.size)}</td><td><b>${esc(p.symbol)}</b></td><td>entry ${p.entry}</td><td>mark ${p.mark.toFixed(1)}</td><td class="${p.pnl_usd < 0 ? "red" : "green"}">${p.pnl_usd >= 0 ? "+" : "−"}$${Math.abs(p.pnl_usd).toFixed(2)}</td></tr>`).join("")}</tbody></table>
    </div>
    <p class="fine">Read live from Delta testnet with our API key. ${w.pause_new_copies ? "New copies wait and one Telegram alert was sent. " : ""}The watch never closes positions.</p>`;
}

// ---------------------------------------------------------------- 06 calculator sliders
$("#cTraders").addEventListener("input", (e) => { C.traders = +e.target.value; $("#cTradersOut").textContent = C.traders.toLocaleString("en-US"); calcLater(); });
$("#cQuit").addEventListener("input", (e) => { C.quit = +e.target.value; $("#cQuitOut").textContent = C.quit + "%"; calcLater(); });
const calcLater = debounce(() => loadValue(), 150);

// ---------------------------------------------------------------- 07 mind map
const NODES = [
  { id: "delta", x: 90, y: 60, t: "Delta data", s: "live market data", go: "#plates-h" },
  { id: "learn", x: 300, y: 60, t: "AI learns", s: "from real trades", go: "#viewer" },
  { id: "crash", x: 510, y: 60, t: "Crash replay", s: "120 real crash days", go: "#plates-h" },
  { id: "stress", x: 510, y: 190, t: "Worse than history", s: "any crash size", go: "#stress" },
  { id: "guard", x: 300, y: 190, t: "Guard", s: "block · resize · hedge", go: "#plates-h" },
  { id: "order", x: 90, y: 190, t: "Delta order API", s: "testnet orders", go: "#log" },
  { id: "watch", x: 90, y: 310, t: "Live watch", s: "open positions", go: "#watch" },
  { id: "alert", x: 300, y: 310, t: "Telegram alert", s: "you decide", go: "#log" },
  { id: "value", x: 510, y: 310, t: "Delta keeps traders", s: "volume · retention", go: "#value-h" },
];
const EDGES = [["delta", "learn"], ["learn", "crash"], ["crash", "guard"], ["stress", "guard"], ["guard", "order"], ["order", "watch"], ["watch", "alert"], ["alert", "value"], ["guard", "value"]];
function mindmap() {
  const n = Object.fromEntries(NODES.map((x) => [x.id, x]));
  const e = EDGES.map(([a, b], i) => { const A = n[a], B = n[b]; return `<path d="M${A.x},${A.y} C${(A.x + B.x) / 2},${A.y} ${(A.x + B.x) / 2},${B.y} ${B.x},${B.y}" style="--d:${i * 0.12}s"/>`; }).join("");
  const nodes = NODES.map((x, i) => `<g class="node ${x.id}" tabindex="0" role="link" data-go="${x.go}" style="--d:${0.2 + i * 0.08}s" transform="translate(${x.x},${x.y})">
    <rect x="-86" y="-30" width="172" height="60"/><text y="-4" class="t">${x.t}</text><text y="15" class="s">${x.s}</text></g>`).join("");
  $("#mindmap").innerHTML = `<svg viewBox="0 0 600 370" role="img" aria-label="How Tail X-ray works"><g class="edges">${e}</g>${nodes}</svg>`;
  document.querySelectorAll("#mindmap .node").forEach((g) => {
    const go = () => { const t = $(g.dataset.go); if (t && !t.classList.contains("hidden")) t.scrollIntoView({ behavior: reduced ? "auto" : "smooth" }); else $("#plates-h").scrollIntoView({ behavior: "smooth" }); };
    g.onclick = go; g.onkeydown = (ev) => { if (ev.key === "Enter") go(); };
  });
}

// ---------------------------------------------------------------- status strip
async function strip() {
  let s;
  try { s = await api("/api/status"); } catch { $("#strip").innerHTML = `<span class="dot bad"></span>Server unreachable`; return; }
  const ord = s.orders.mode === "off" ? `<span class="dot bad"></span>Orders off`
    : s.orders.needs_relay ? `<span class="dot warn"></span>Orders need the relay · guard decisions still live`
    : s.orders.ok === false ? `<span class="dot bad"></span>Order relay down`
    : `<span class="dot ok"></span>Orders ready${s.orders.mode === "relay" ? " via fixed-IP relay" : ""}`;
  $("#strip").innerHTML = `<span>${s.delta.ok ? `<span class="dot ok"></span>Delta live · ${s.delta.ms} ms` : `<span class="dot bad"></span>Delta unreachable`}</span>
    <span>${ord}</span>${s.orders.last ? `<span>Last order ${istTime(s.orders.last.at)} · ${s.orders.last.ok ? "placed" : "refused"}</span>` : ""}
    <span><span class="dot ${s.telegram ? "ok" : ""}"></span>Telegram ${s.telegram ? "on" : "off"}</span><span>Saved in ${s.storage === "postgres" ? "Postgres" : "SQLite"}</span>`;
  $("#fitsLive").textContent = `Right now: Delta ${s.delta.ok ? "answering" : "down"}, orders ${s.orders.mode}, storage ${s.storage}.`;
}

// ---------------------------------------------------------------- judge mode
async function judge() {
  const b = $("#judgeBtn"); b.disabled = true; b.textContent = "Opening…";
  try {
    await post("/api/judge");
    await loadAccount();
    b.textContent = "Judge mode ✓";
    $("#cards").scrollIntoView({ behavior: reduced ? "auto" : "smooth" });
  } catch (e) { b.textContent = "Judge mode"; alert(e.message); }
  finally { b.disabled = false; }
}
$("#judgeBtn").onclick = judge;
if (/[?&]judge\b/.test(location.search)) judge();

// ---------------------------------------------------------------- keep everything in step with app.js
const _drawPlates = drawPlates;
drawPlates = function () { _drawPlates(); scanCard(); flashLive(); stressInit(); };
// limit/amount changes also re-run the stress test and the watch
$("#limit").addEventListener("change", () => { runStress(); runWatch(); });
$("#amount").addEventListener("change", () => { runStress(); runWatch(); });
$("#limit").addEventListener("input", debounce(() => { flashLive(); scanCard(); }, 120));

mindmap(); strip(); runWatch(); sweepOnce();
setInterval(runWatch, 60000); setInterval(strip, 30000);
