/* Living background: a drifting network of "cells" with signal pulses travelling
   along the links, cursor interaction, and (signed-in pages) a slow ECG sweep.
   Canvas 2D, no dependencies. Pauses when the tab is hidden, honours the
   Animations toggle (data-motion) and the device reduced-motion setting. */
(() => {
  const root = document.documentElement;
  const sysReduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const motionOn = () => (root.dataset.motion ? root.dataset.motion === "on" : !sysReduced);

  const host = document.querySelector(".bg") || document.getElementById("art");
  if (!host) return;
  const isLogin = host.id === "art";

  const cv = document.createElement("canvas");
  cv.className = "fx";
  cv.setAttribute("aria-hidden", "true");
  host.insertBefore(cv, host.firstChild);
  const ctx = cv.getContext("2d");
  if (!ctx) return;

  const cfg = isLogin
    ? { density: 11000, max: 80, link: 150, ecg: false, alpha: 1 }
    : { density: 15000, max: 90, link: 160, ecg: true, alpha: 1 };

  let W = 0, H = 0, dpr = 1, nodes = [], pulses = [], palette, last = 0, raf = 0, running = false;
  const mouse = { x: -9999, y: -9999, on: false };
  const rnd = (a, b) => a + Math.random() * (b - a);

  function readPalette() {
    const day = !isLogin && root.dataset.theme === "day"; /* login art panel is always dark */
    palette = day
      ? { a: [190, 100, 0], b: [34, 96, 201], line: 0.55, node: 0.85, glow: 0.8, ecg: 0.7 }
      : { a: [245, 166, 35], b: [96, 145, 255], line: 0.5, node: 0.95, glow: 1, ecg: 0.75 };
  }
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

  function resize() {
    const r = host.getBoundingClientRect();
    W = Math.max(1, Math.round(r.width)); H = Math.max(1, Math.round(r.height));
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    cv.width = W * dpr; cv.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const want = Math.max(22, Math.min(cfg.max, Math.round((W * H) / cfg.density)));
    while (nodes.length < want) nodes.push(spawn());
    nodes.length = want;
    if (!running) draw(0);
  }

  function spawn() {
    const ang = Math.random() * Math.PI * 2, sp = rnd(7, 20);
    return {
      x: Math.random() * W, y: Math.random() * H,
      vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp,
      r: rnd(1.6, 3.2), hue: Math.random() < 0.22 ? "b" : "a", flash: 0,
      ph: Math.random() * 6.28,
    };
  }

  /* ---- ECG waveform (one PQRST beat, 0..1 across a beat) ---- */
  function beat(t) {
    const g = (c, w, h) => h * Math.exp(-Math.pow((t - c) / w, 2));
    return g(0.18, 0.045, 0.14) + g(0.40, 0.012, -0.12) + g(0.43, 0.014, 1) + g(0.46, 0.012, -0.30) + g(0.68, 0.06, 0.22);
  }
  const BEAT_W = 260;
  let ecgX = -200;

  function step(dt) {
    for (const n of nodes) {
      n.x += n.vx * dt; n.y += n.vy * dt;
      if (n.x < -20) n.x = W + 20; else if (n.x > W + 20) n.x = -20;
      if (n.y < -20) n.y = H + 20; else if (n.y > H + 20) n.y = -20;
      if (mouse.on) {
        const dx = n.x - mouse.x, dy = n.y - mouse.y, d2 = dx * dx + dy * dy;
        if (d2 < 150 * 150 && d2 > 1) { const d = Math.sqrt(d2), f = (1 - d / 150) * 55 * dt; n.x += (dx / d) * f; n.y += (dy / d) * f; }
      }
      n.flash = Math.max(0, n.flash - dt * 1.6);
    }
    /* pulses */
    if (pulses.length < 14 && Math.random() < dt * 2.2) {
      const a = nodes[(Math.random() * nodes.length) | 0];
      let best = null, bd = cfg.link * cfg.link;
      for (const b of nodes) {
        if (b === a) continue;
        const dx = a.x - b.x, dy = a.y - b.y, d = dx * dx + dy * dy;
        if (d < bd && Math.random() < 0.35) { bd = d; best = b; }
      }
      if (best) pulses.push({ a, b: best, t: 0, sp: rnd(0.5, 0.9) });
    }
    for (let i = pulses.length - 1; i >= 0; i--) {
      const p = pulses[i]; p.t += dt * p.sp;
      if (p.t >= 1) { p.b.flash = 1; pulses.splice(i, 1); }
    }
    ecgX += 190 * dt;
    if (ecgX > W + 460) ecgX = -200;
  }

  function draw(t) {
    ctx.clearRect(0, 0, W, H);
    const L = cfg.link, L2 = L * L, P = palette;
    ctx.lineWidth = 1;
    /* links */
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j], dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy;
        if (d2 > L2) continue;
        const k = 1 - Math.sqrt(d2) / L;
        ctx.strokeStyle = rgba(P.a, k * P.line);
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
      if (mouse.on) {
        const dx = a.x - mouse.x, dy = a.y - mouse.y, d2 = dx * dx + dy * dy;
        if (d2 < 200 * 200) {
          ctx.strokeStyle = rgba(P.a, (1 - Math.sqrt(d2) / 200) * 0.7);
          ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(mouse.x, mouse.y); ctx.stroke();
        }
      }
    }
    /* nodes (gentle breathing + flash when a pulse lands) */
    for (const n of nodes) {
      const c = n.hue === "b" ? P.b : P.a, br = 1 + Math.sin(t / 900 + n.ph) * 0.18;
      const r = n.r * br * (1 + n.flash * 1.2);
      if (n.flash > 0.02) {
        const g = ctx.createRadialGradient(n.x, n.y, 0, n.x, n.y, 22);
        g.addColorStop(0, rgba(c, 0.55 * n.flash * P.glow)); g.addColorStop(1, rgba(c, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(n.x, n.y, 22, 0, 6.283); ctx.fill();
      }
      ctx.fillStyle = rgba(c, P.node);
      ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, 6.283); ctx.fill();
    }
    /* pulses */
    for (const p of pulses) {
      const x = p.a.x + (p.b.x - p.a.x) * p.t, y = p.a.y + (p.b.y - p.a.y) * p.t;
      const g = ctx.createRadialGradient(x, y, 0, x, y, 12);
      g.addColorStop(0, rgba(P.a, 0.95 * P.glow)); g.addColorStop(1, rgba(P.a, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 12, 0, 6.283); ctx.fill();
      ctx.fillStyle = rgba([255, 244, 214], 0.95); ctx.beginPath(); ctx.arc(x, y, 1.8, 0, 6.283); ctx.fill();
    }
    /* ECG sweep */
    if (cfg.ecg) {
      const base = H * 0.9, amp = Math.min(70, H * 0.09), tail = 440;
      const y = (x) => base - beat((((x % BEAT_W) + BEAT_W) % BEAT_W) / BEAT_W) * amp;
      ctx.lineWidth = 2; ctx.lineJoin = "round"; ctx.lineCap = "round";
      const x0 = Math.max(0, ecgX - tail);
      let px = x0, py = y(x0);
      for (let x = x0 + 3; x <= Math.min(W, ecgX); x += 3) {
        const k = 1 - (ecgX - x) / tail, yy = y(x);
        ctx.strokeStyle = rgba(P.a, k * k * P.ecg);
        ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(x, yy); ctx.stroke();
        px = x; py = yy;
      }
      if (ecgX > 0 && ecgX < W) {
        const hy = y(ecgX), g = ctx.createRadialGradient(ecgX, hy, 0, ecgX, hy, 16);
        g.addColorStop(0, rgba(P.a, 0.85 * P.glow)); g.addColorStop(1, rgba(P.a, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(ecgX, hy, 16, 0, 6.283); ctx.fill();
      }
    }
  }

  function frame(now) {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.05, (now - (last || now)) / 1000);
    last = now;
    step(dt); draw(now);
  }
  function start() { if (running || document.hidden || !motionOn()) return; running = true; last = 0; raf = requestAnimationFrame(frame); }
  function stop() { running = false; cancelAnimationFrame(raf); }
  function sync() { if (motionOn()) start(); else { stop(); draw(0); } }

  readPalette();
  resize();
  /* warm up so the first frame is already populated, and a calm static frame still looks designed */
  for (let i = 0; i < 40; i++) step(0.05);
  ecgX = W * 0.62;
  draw(0);
  sync();

  new ResizeObserver(resize).observe(host);
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : sync()));
  new MutationObserver(() => { readPalette(); sync(); if (!running) draw(0); })
    .observe(root, { attributes: true, attributeFilter: ["data-theme", "data-motion"] });
  addEventListener("pointermove", (e) => {
    const r = cv.getBoundingClientRect();
    mouse.x = e.clientX - r.left; mouse.y = e.clientY - r.top;
    mouse.on = mouse.x >= 0 && mouse.y >= 0 && mouse.x <= r.width && mouse.y <= r.height;
  }, { passive: true });
  document.addEventListener("pointerleave", () => { mouse.on = false; });
})();
