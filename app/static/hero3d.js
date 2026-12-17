// Tail X-ray 3D hero. Each ribbon is a live strategy's worst replayed crash day (real API data from app.js);
// the grey glass plane is the trader's daily loss limit. Anything below the plane turns red. Swiss palette: ink, red, green.
// Loads Three.js from a CDN; if that or WebGL fails, the page simply works without this view.
import * as THREE from "three";

const fig = document.getElementById("hero3d"), host = document.getElementById("hero3dCanvas"), tip = document.getElementById("hero3dTip");
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const C = { cyan: new THREE.Color("#0a0a0a"), red: new THREE.Color("#e10600"), green: new THREE.Color("#0a7d45"), amber: new THREE.Color("#0a0a0a"), dim: new THREE.Color("#d8d8d4") };
const X0 = -6, X1 = 6, YS = 3.6, LANE = 1.3, Y_TOP = 1.1; // world units: P&L −100% sits YS below the zero line

function start() {
  let renderer;
  try { renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" }); }
  catch { fig.classList.add("no3d"); return; }
  if (!renderer.getContext()) { fig.classList.add("no3d"); return; }
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  host.appendChild(renderer.domElement);
  host.style.touchAction = "pan-y"; // vertical swipes still scroll the page on phones

  const scene = new THREE.Scene();
  scene.fog = new THREE.Fog(0xffffff, 13, 26);
  const camera = new THREE.PerspectiveCamera(36, 1, 0.1, 100);
  const world = new THREE.Group(); scene.add(world);
  world.position.y = Y_TOP;

  // Floor grid and the zero line give the eye a sense of depth and scale.
  const grid = new THREE.GridHelper(16, 32, 0xd8d8d4, 0xececea); grid.position.y = -YS - 0.25; world.add(grid);
  const zero = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(X1 - X0 + 0.6, 7).rotateX(-Math.PI / 2)),
    new THREE.LineBasicMaterial({ color: 0x9a9a96, transparent: true, opacity: 0.7 }));
  world.add(zero);

  // The limit plane: amber glass with a bright rim.
  const plane = new THREE.Group(); world.add(plane);
  const pGeo = new THREE.PlaneGeometry(X1 - X0 + 0.6, 7).rotateX(-Math.PI / 2);
  plane.add(new THREE.Mesh(pGeo, new THREE.MeshBasicMaterial({ color: C.amber, transparent: true, opacity: 0.05, side: THREE.DoubleSide, depthWrite: false })));
  plane.add(new THREE.LineSegments(new THREE.EdgesGeometry(pGeo), new THREE.LineBasicMaterial({ color: C.amber, transparent: true, opacity: 0.85 })));

  // The X-ray beam: a soft vertical sheet that sweeps across the timeline.
  const bc = document.createElement("canvas"); bc.width = 64; bc.height = 4;
  const g = bc.getContext("2d"), grd = g.createLinearGradient(0, 0, 64, 0);
  grd.addColorStop(0, "rgba(90,216,255,0)"); grd.addColorStop(0.5, "rgba(90,216,255,1)"); grd.addColorStop(1, "rgba(90,216,255,0)");
  g.fillStyle = grd; g.fillRect(0, 0, 64, 4);
  const beam = new THREE.Mesh(new THREE.PlaneGeometry(0.9, YS + 2.2).rotateY(Math.PI / 2),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(bc), transparent: true, opacity: 0.22, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide }));
  beam.scale.z = 7.4; beam.position.y = -YS / 2 + 0.5; beam.visible = false; world.add(beam); // Swiss: no beam

  // Floating dust for depth.
  const dust = new THREE.BufferGeometry(), dp = new Float32Array(260 * 3);
  for (let i = 0; i < dp.length; i += 3) { dp[i] = (Math.random() - 0.5) * 18; dp[i + 1] = (Math.random() - 0.7) * 7; dp[i + 2] = (Math.random() - 0.5) * 12; }
  dust.setAttribute("position", new THREE.BufferAttribute(dp, 3));
  const dustPts = new THREE.Points(dust, new THREE.PointsMaterial({ color: 0x5ad8ff, size: 0.035, transparent: true, opacity: 0.45, depthWrite: false }));
  dustPts.visible = false; scene.add(dustPts);

  // ---------- ribbons ----------
  let ribbons = []; // { id, card, core, glow, wall, dot, label, worst: Vector3 }
  let limitY = -20 / 100 * YS, limitTarget = limitY, sel = null, hover = null, buildT = 0;

  const toY = (p) => (Math.max(-100, p) / 100) * YS;
  function colorize(geo, base) {
    const pos = geo.attributes.position, col = geo.attributes.color;
    for (let i = 0; i < pos.count; i++) {
      const y = pos.getY(i), below = y < limitY - 0.002;
      const c = below ? C.red : base;
      col.setXYZ(i, c.r, c.g, c.b);
    }
    col.needsUpdate = true;
  }
  const withColor = (geo) => { geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array(geo.attributes.position.count * 3), 3)); return geo; };

  function clear() {
    ribbons.forEach((r) => { [r.core, r.glow, r.wall, r.dot].forEach((m) => { world.remove(m); m.geometry.dispose(); m.material.dispose(); }); r.label.remove(); });
    ribbons = [];
  }

  function build({ cards, traces }) {
    clear();
    const list = cards.filter((c) => traces[c.id] && traces[c.id].pnl_pct && traces[c.id].pnl_pct.length > 2);
    list.forEach((card, k) => {
      const v = traces[card.id].pnl_pct, n = v.length, step = Math.max(1, Math.floor(n / 110));
      const z = (k - (list.length - 1) / 2) * LANE;
      const pts = []; let worst = null;
      for (let i = 0; i < n; i += step) {
        const p = new THREE.Vector3(X0 + ((X1 - X0) * i) / (n - 1), toY(v[i]), z);
        pts.push(p); if (!worst || p.y < worst.y) worst = p;
      }
      const last = new THREE.Vector3(X1, toY(v[n - 1]), z); pts.push(last); if (last.y < worst.y) worst = last;
      const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal");
      const base = card.status === "red" ? C.cyan : C.green;
      const core = new THREE.Mesh(withColor(new THREE.TubeGeometry(curve, 240, 0.035, 8, false)), new THREE.MeshBasicMaterial({ vertexColors: true }));
      const glow = new THREE.Mesh(withColor(new THREE.TubeGeometry(curve, 240, 0.14, 8, false)),
        new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.1, depthWrite: false }));
      // A translucent wall from the ribbon up to the zero line makes each day read as a solid shape.
      const sp = curve.getSpacedPoints(240), wp = new Float32Array(sp.length * 6), idx = [];
      sp.forEach((p, i) => { wp.set([p.x, p.y, p.z, p.x, 0, p.z], i * 6); if (i) { const a = (i - 1) * 2; idx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); } });
      const wg = new THREE.BufferGeometry(); wg.setAttribute("position", new THREE.BufferAttribute(wp, 3)); wg.setIndex(idx); withColor(wg);
      const wall = new THREE.Mesh(wg, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.05, side: THREE.DoubleSide, depthWrite: false }));
      const dot = new THREE.Mesh(new THREE.SphereGeometry(0.11, 16, 12), new THREE.MeshBasicMaterial({ color: card.status === "red" ? C.red : C.green }));
      dot.position.copy(worst);
      [core, glow, wall].forEach((m) => { colorize(m.geometry, base); m.userData.base = base; m.userData.id = card.id; world.add(m); });
      dot.userData.id = card.id; world.add(dot);
      const label = document.createElement("div");
      label.className = `lbl ${card.status === "red" ? "red" : "green"}`;
      label.innerHTML = `${shortName(card.name)}<b>${fmt(card.worst_bad_pct)}</b>`;
      fig.appendChild(label);
      ribbons.push({ id: card.id, card, core, glow, wall, dot, label, worst });
    });
    buildT = reduced ? 1 : 0;
    highlight();
  }

  const shortName = (s) => s.replace("Intraday ", "").replace("Consistent ", "").replace(" Premium Pro", " Premium");
  const fmt = (v) => (v == null ? "–" : `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(0)}%`);

  function recolorAll() { ribbons.forEach((r) => [r.core, r.glow, r.wall].forEach((m) => colorize(m.geometry, m.userData.base))); }
  function highlight() {
    ribbons.forEach((r) => {
      const on = r.id === hover || r.id === sel, quiet = (hover || sel) && !on;
      r.glow.material.opacity = on ? 0.22 : quiet ? 0.03 : 0.1;
      r.wall.material.opacity = on ? 0.12 : quiet ? 0.02 : 0.05;
      r.core.material.opacity = quiet ? 0.25 : 1; r.core.material.transparent = !!quiet;
      r.label.classList.toggle("sel", r.id === sel);
      r.label.style.opacity = quiet ? 0.45 : 1;
    });
  }

  // ---------- app events ----------
  const on = (name, fn) => { document.addEventListener(name, (e) => fn(e.detail)); const last = window.__xray && window.__xray[name]; if (last) fn(last); };
  on("xray:plates", (d) => { limitTarget = -(d.limit / 100) * YS; if (d.sel != null) sel = d.sel; build(d); });
  on("xray:limit", (d) => { limitTarget = -(d.limit / 100) * YS; });
  on("xray:select", (d) => { sel = d.id; highlight(); });

  // ---------- interaction: drag to rotate, hover for details, click to open ----------
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  let yaw = 0, pitch = 0, tYaw = -0.35, tPitch = 0.08, drag = null, moved = 0, lastMove = 0;
  host.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY }; moved = 0; });
  addEventListener("pointerup", (e) => {
    if (drag && moved < 6 && e.target === renderer.domElement) {
      const id = pick(e); if (id != null && window.xraySelect) window.xraySelect(id);
    }
    drag = null;
  });
  host.addEventListener("pointermove", (e) => {
    lastMove = performance.now();
    if (drag) {
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y; moved += Math.abs(dx) + Math.abs(dy);
      tYaw += dx * 0.006; tPitch = Math.max(-0.25, Math.min(0.55, tPitch + dy * 0.004)); drag = { x: e.clientX, y: e.clientY };
      return;
    }
    const id = pick(e);
    if (id !== hover) { hover = id; highlight(); host.style.cursor = id != null ? "pointer" : ""; }
    if (id != null) {
      const r = ribbons.find((x) => x.id === id).card, box = fig.getBoundingClientRect();
      tip.hidden = false;
      tip.innerHTML = `<b>${r.name}</b><br>Worst replayed day <b style="color:${r.status === "red" ? "#e10600" : "#0a7d45"}">${fmt(r.worst_bad_pct)}</b><br>Breaks your limit on ${r.days_over_limit} of ${r.days_tested} days<br><span style="color:#5f5f5f">Click to open the replay</span>`;
      tip.style.left = `${Math.min(e.clientX - box.left + 14, box.width - 250)}px`; tip.style.top = `${e.clientY - box.top + 14}px`;
    } else tip.hidden = true;
  });
  host.addEventListener("pointerleave", () => { hover = null; tip.hidden = true; highlight(); });
  function pick(e) {
    const b = renderer.domElement.getBoundingClientRect();
    ndc.set(((e.clientX - b.left) / b.width) * 2 - 1, -((e.clientY - b.top) / b.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const hit = ray.intersectObjects(ribbons.flatMap((r) => [r.glow, r.dot]), false)[0];
    return hit ? hit.object.userData.id : null;
  }

  // ---------- size, visibility, loop ----------
  let w = 0, h = 0;
  function resize() {
    w = host.clientWidth; h = host.clientHeight; if (!w || !h) return;
    renderer.setSize(w, h, false); camera.aspect = w / h;
    // Pull the camera back until the whole timeline (plus the lanes in front) fits the box's width and height.
    camera.fov = 34;
    const vf = (camera.fov * Math.PI) / 180, hf = 2 * Math.atan(Math.tan(vf / 2) * camera.aspect);
    const dW = (X1 - X0 + 0.6) / 2 / Math.tan(hf / 2), dH = (YS + 2.6) / 2 / Math.tan(vf / 2);
    const d = Math.max(dW, dH) + 1.6;
    camera.position.set(0, d * 0.24, d);
    scene.fog.near = d - 2; scene.fog.far = d + 14; // fade only the far lanes, never the whole scene
    camera.lookAt(0, -0.95, 0); camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(host); resize();
  let visible = true;
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) loop(); }, { threshold: 0.01 }).observe(fig);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) loop(); });

  const v3 = new THREE.Vector3(); let running = false, t0 = performance.now(), prev = t0;
  function loop() { if (!running) { running = true; prev = performance.now(); requestAnimationFrame(frame); } }
  function frame(now) {
    if (!visible || document.hidden) { running = false; return; }
    const dt = Math.min(0.05, (now - prev) / 1000); prev = now; const t = (now - t0) / 1000;
    // the limit plane glides to the slider value; ribbons recolour as it passes them
    if (Math.abs(limitTarget - limitY) > 0.001) { limitY += (limitTarget - limitY) * Math.min(1, dt * 8); recolorAll(); }
    plane.position.y = limitY;
    // idle sway when nobody is dragging
    if (!drag && !reduced && now - lastMove > 2500) tYaw += Math.sin(t * 0.25) * dt * 0.06;
    yaw += (tYaw - yaw) * Math.min(1, dt * 6); pitch += (tPitch - pitch) * Math.min(1, dt * 6);
    world.rotation.y = yaw; world.rotation.x = pitch; dustPts.rotation.y = yaw * 0.6;
    if (!reduced) { beam.position.x = X0 - 1 + (((t * 0.22) % 1) * (X1 - X0 + 2)); dustPts.position.y = Math.sin(t * 0.3) * 0.15; }
    else beam.visible = false;
    // ribbons draw themselves in on first load
    if (buildT < 1) {
      buildT = Math.min(1, buildT + dt / 1.6); const e = 1 - Math.pow(1 - buildT, 3);
      ribbons.forEach((r, i) => { const k = Math.max(0, Math.min(1, e * 1.35 - i * 0.07));
        [r.core, r.glow, r.wall].forEach((m) => m.geometry.setDrawRange(0, Math.floor(m.geometry.index.count * k / 6) * 6)); r.dot.scale.setScalar(k > 0.98 ? 1 : 0.001); });
    }
    ribbons.forEach((r) => { r.dot.scale.multiplyScalar(1); if (r.id === sel || r.id === hover) r.dot.scale.setScalar(1 + Math.sin(t * 5) * 0.18); });
    renderer.render(scene, camera);
    // HTML labels follow each ribbon's worst point, kept inside the box. On narrow screens only one label shows
    // (the hovered/selected strategy, else the worst one) so they never pile up.
    const narrow = w < 560, focus = hover ?? sel ?? (ribbons.length ? ribbons.reduce((a, b) => (b.worst.y < a.worst.y ? b : a)).id : null);
    ribbons.forEach((r) => {
      v3.copy(r.worst); v3.y += 0.25; r.dot.parent.localToWorld(v3); v3.project(camera);
      const half = (r.label.offsetWidth || 120) / 2 + 6;
      const x = Math.max(half, Math.min(w - half, (v3.x * 0.5 + 0.5) * w)), y = (-v3.y * 0.5 + 0.5) * h;
      const show = v3.z < 1 && buildT > 0.6 && (!narrow || r.id === focus);
      r.label.style.transform = `translate(${x}px,${y}px) translate(-50%,-120%)`; r.label.style.display = show ? "" : "none";
    });
    requestAnimationFrame(frame);
  }
  loop();
}

try { start(); } catch (err) { console.warn("3D hero disabled:", err); fig.classList.add("no3d"); }
