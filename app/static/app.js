(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const root = document.documentElement;

  /* ---- theme (night default, remembers choice, follows system on first visit) ---- */
  const saved = localStorage.getItem("theme");
  const sys = matchMedia("(prefers-color-scheme: light)").matches ? "day" : "night";
  root.dataset.theme = saved || sys;
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-theme-toggle]");
    if (!b) return;
    const next = root.dataset.theme === "day" ? "night" : "day";
    root.dataset.theme = next;
    localStorage.setItem("theme", next);
  });

  /* ---- animations toggle (overrides the device setting, remembered per browser) ---- */
  const sysReduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const motionOn = () => (root.dataset.motion ? root.dataset.motion === "on" : !sysReduced);
  const paintMotion = () => { const l = $("#motion-label"); if (l) l.textContent = "Animations: " + (motionOn() ? "on" : "off") + (!root.dataset.motion && sysReduced ? " (device setting)" : ""); };
  paintMotion();
  document.addEventListener("click", (e) => {
    if (!e.target.closest("[data-motion-toggle]")) return;
    const next = motionOn() ? "off" : "on";
    root.dataset.motion = next; localStorage.setItem("motion", next); paintMotion();
    if (next === "on") location.reload();
  });

  /* ---- user menu ---- */
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-menu]");
    $$(".menu.open").forEach((m) => { if (!t || m !== t.nextElementSibling) m.classList.remove("open"); });
    if (t) t.nextElementSibling.classList.toggle("open");
  });

  /* ---- toasts (server flashes arrive as JSON) ---- */
  const tbox = document.createElement("div");
  tbox.className = "toasts"; tbox.setAttribute("role", "status"); document.body.append(tbox);
  function toast(msg, kind = "ok", ms = 5000) {
    const el = document.createElement("div");
    el.className = "toast " + kind;
    const m = msg.match(/^(.*?)temporary password: (\S+)(.*)$/s);
    if (m) {
      el.append(document.createTextNode(m[1] + "Temporary password (shown once):"));
      const c = document.createElement("code"); c.textContent = m[2]; el.append(c);
      el.append(document.createTextNode("They must change it at first sign-in."));
      ms = 60000;
    } else el.textContent = msg;
    tbox.append(el);
    setTimeout(() => el.remove(), ms);
    el.addEventListener("click", () => el.remove());
  }
  window.toast = toast;
  const fl = $("#flashes");
  if (fl) JSON.parse(fl.textContent).forEach(([k, m]) => toast(m, k));

  /* ---- command palette ---- */
  const pal = $("#palette");
  if (pal) {
    const inp = $("input", pal), list = $("ul", pal);
    let items = [], sel = 0, timer;
    const open = () => { pal.classList.add("open"); inp.value = ""; inp.focus(); load(""); };
    const close = () => pal.classList.remove("open");
    const render = () => {
      list.innerHTML = "";
      items.forEach((it, i) => {
        const li = document.createElement("li"); if (i === sel) li.className = "sel";
        li.innerHTML = `<a href="${it.url}"><span class="avatar" style="width:28px;height:28px;font-size:11px">${it.icon}</span><span><b></b><br><small class="muted"></small></span><span class="k"></span></a>`;
        $("b", li).textContent = it.title; $("small", li).textContent = it.sub || ""; $(".k", li).textContent = it.kind;
        list.append(li);
      });
      if (!items.length) list.innerHTML = '<li style="padding:18px;color:var(--muted)">No match. Try a name, MRN or phone number.</li>';
    };
    const load = async (q) => {
      const r = await fetch("/api/search?q=" + encodeURIComponent(q));
      items = await r.json(); sel = 0; render();
    };
    inp.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => load(inp.value), 120); });
    inp.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { sel = Math.min(sel + 1, items.length - 1); render(); e.preventDefault(); }
      if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); render(); e.preventDefault(); }
      if (e.key === "Enter" && items[sel]) location.href = items[sel].url;
      if (e.key === "Escape") close();
    });
    pal.addEventListener("click", (e) => { if (e.target === pal) close(); });
    document.addEventListener("click", (e) => { if (e.target.closest("[data-open-palette]")) open(); });
    document.addEventListener("keydown", (e) => {
      const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
      else if (e.key === "/" && !typing) { e.preventDefault(); open(); }
    });
  }

  /* ---- tabs ---- */
  $$("[role=tablist]").forEach((tl) => {
    const tabs = $$("[role=tab]", tl);
    const show = (id) => {
      tabs.forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === id));
      $$("[role=tabpanel]").forEach((p) => (p.hidden = p.id !== "tab-" + id));
      history.replaceState(null, "", "#" + id);
    };
    tabs.forEach((t) => t.addEventListener("click", () => show(t.dataset.tab)));
    const h = location.hash.slice(1);
    show(tabs.some((t) => t.dataset.tab === h) ? h : tabs[0].dataset.tab);
  });

  /* ---- sortable + filterable tables ---- */
  $$("table[data-table]").forEach((tb) => {
    const body = $("tbody", tb);
    $$("th[data-sort]", tb).forEach((th, idx) => {
      th.addEventListener("click", () => {
        const col = th.cellIndex, dir = th.dataset.dir === "asc" ? -1 : 1;
        th.dataset.dir = dir === 1 ? "asc" : "desc";
        const rows = $$("tr", body).sort((a, b) => {
          const x = a.cells[col].dataset.v ?? a.cells[col].textContent.trim();
          const y = b.cells[col].dataset.v ?? b.cells[col].textContent.trim();
          return x.localeCompare(y, undefined, { numeric: true }) * dir;
        });
        rows.forEach((r) => body.append(r));
      });
    });
  });
  const flt = $("[data-filter]");
  if (flt) flt.addEventListener("input", () => {
    const q = flt.value.toLowerCase();
    $$(flt.dataset.filter + " tbody tr").forEach((r) => (r.hidden = !r.textContent.toLowerCase().includes(q)));
  });

  /* ---- drag & drop upload ---- */
  $$(".drop").forEach((d) => {
    const input = $("input[type=file]", d), form = d.closest("form");
    const label = $(".dn", d);
    const set = (f) => { if (f) { label.textContent = f.name + " - ready to upload"; } };
    input.addEventListener("change", () => set(input.files[0]));
    ["dragenter", "dragover"].forEach((ev) => d.addEventListener(ev, (e) => { e.preventDefault(); d.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => d.addEventListener(ev, (e) => { e.preventDefault(); d.classList.remove("over"); }));
    d.addEventListener("drop", (e) => {
      if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; set(input.files[0]); }
    });
  });

  /* ---- vitals charts (drawn from embedded JSON) ---- */
  const vd = $("#vitals-data");
  if (vd) {
    const data = JSON.parse(vd.textContent);
    const defs = [
      { k: "temp", name: "Temperature", unit: "°C", lo: 36.0, hi: 37.8 },
      { k: "pulse", name: "Pulse", unit: "bpm", lo: 50, hi: 100 },
      { k: "bp_sys", name: "BP systolic", unit: "mmHg", lo: 90, hi: 140 },
      { k: "bp_dia", name: "BP diastolic", unit: "mmHg", lo: 60, hi: 90 },
      { k: "resp", name: "Respiratory rate", unit: "/min", lo: 12, hi: 20 },
      { k: "spo2", name: "SpO2", unit: "%", lo: 94, hi: 100 },
    ];
    const host = $("#charts");
    defs.forEach((d) => {
      const pts = data.filter((r) => r[d.k] !== "" && r[d.k] != null).map((r) => ({ t: r.t, v: +r[d.k] }));
      if (!pts.length) return;
      const W = 320, H = 120, P = 6;
      const vals = pts.map((p) => p.v).concat([d.lo, d.hi]);
      const mn = Math.min(...vals), mx = Math.max(...vals), span = mx - mn || 1;
      const y = (v) => H - 16 - ((v - mn) / span) * (H - 30);
      const x = (i) => (pts.length === 1 ? W / 2 : P + (i / (pts.length - 1)) * (W - 2 * P));
      const last = pts[pts.length - 1];
      const bad = (v) => v < d.lo || v > d.hi;
      const el = document.createElement("div");
      el.className = "panel chart";
      el.innerHTML = `<div class="chd"><span>${d.name}</span><span class="muted">normal ${d.lo}-${d.hi} ${d.unit}</span></div>
        <div class="row" style="align-items:baseline"><b style="${bad(last.v) ? "color:var(--crit)" : ""}">${last.v}</b><span class="muted">${d.unit} · latest</span></div>
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${d.name} trend">
          <rect class="band" x="0" y="${y(d.hi)}" width="${W}" height="${Math.max(2, y(d.lo) - y(d.hi))}"/>
          <polyline class="ln" pathLength="1" points="${pts.map((p, i) => x(i) + "," + y(p.v)).join(" ")}"/>
          ${pts.map((p, i) => `<circle class="pt ${bad(p.v) ? "bad" : ""}" cx="${x(i)}" cy="${y(p.v)}" r="4"><title>${p.t.replace("T", " ")}: ${p.v} ${d.unit}</title></circle>`).join("")}
          <text x="0" y="${H - 2}">${pts[0].t.slice(5, 16).replace("T", " ")}</text>
          <text x="${W}" y="${H - 2}" text-anchor="end">${last.t.slice(5, 16).replace("T", " ")}</text></svg>`;
      host.append(el);
    });
    if (!host.children.length) host.innerHTML = '<div class="empty"><b>No vitals recorded yet</b>Start a Vital Signs chart entry to see trends here.</div>';
  }

  /* ---- form fill: progress, outline, validation, vitals flags, local backup ---- */
  const form = $("#fillform");
  if (form) {
    const key = "draft:" + form.dataset.key;
    const fields = $$(".field", form);
    const getVal = (f) => {
      const els = $$("input,select,textarea", f);
      if (!els.length) return "";
      const t = els[0].type;
      if (t === "checkbox" || t === "radio") return els.some((e) => e.checked) ? "1" : "";
      return els[0].value.trim();
    };
    const update = () => {
      const req = fields.filter((f) => f.dataset.req === "1");
      const done = req.filter((f) => getVal(f)).length;
      $("#prog").style.width = (req.length ? (done / req.length) * 100 : 100) + "%";
      $("#progtxt").textContent = req.length ? `${done} of ${req.length} required fields` : "No required fields";
      $$(".outline a").forEach((a) => {
        const sec = $("#" + a.dataset.sec);
        const r = $$(".field[data-req='1']", sec);
        a.classList.toggle("done", r.length > 0 && r.every((f) => getVal(f)));
      });
      $$(".field[data-range]", form).forEach((f) => {
        const v = parseFloat($("input", f).value), [cl, wl, wh, ch] = JSON.parse(f.dataset.range);
        f.classList.remove("warnv", "crit");
        const fl = $(".flag", f);
        if (isNaN(v)) return;
        if ((cl != null && v < cl) || (ch != null && v > ch)) { f.classList.add("crit"); fl.textContent = "Critical value - escalate now"; }
        else if ((wl != null && v < wl) || (wh != null && v > wh)) { f.classList.add("warnv"); fl.textContent = "Outside normal range"; }
      });
    };
    const persist = () => {
      const o = {};
      new FormData(form).forEach((v, k) => { if (k !== "csrf" && k !== "action") (o[k] = o[k] || []).push(v); });
      localStorage.setItem(key, JSON.stringify(o));
      $("#saved").textContent = "Backed up on this device " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    };
    form.addEventListener("input", () => { update(); persist(); });
    form.addEventListener("change", () => { update(); persist(); });
    const old = localStorage.getItem(key);
    if (old && form.dataset.new === "1") {
      const o = JSON.parse(old);
      if (Object.keys(o).length && confirm("Restore the unsaved entries from your last visit on this device?")) {
        Object.entries(o).forEach(([k, vals]) => {
          $$(`[name="${k}"]`, form).forEach((el) => {
            if (el.type === "checkbox" || el.type === "radio") el.checked = vals.includes(el.value) || (el.type === "checkbox" && el.value === "on" && vals.includes("on"));
            else el.value = vals[0];
          });
        });
      } else localStorage.removeItem(key);
    }
    form.addEventListener("submit", (e) => {
      const act = e.submitter && e.submitter.value;
      if (act === "finalize") {
        const miss = fields.filter((f) => f.dataset.req === "1" && !getVal(f));
        fields.forEach((f) => f.classList.remove("bad"));
        if (miss.length) {
          e.preventDefault();
          miss.forEach((f) => f.classList.add("bad"));
          miss[0].scrollIntoView({ behavior: "smooth", block: "center" });
          toast(`${miss.length} required field${miss.length > 1 ? "s" : ""} still empty: ${miss.map((f) => f.dataset.label).join(", ")}`, "error", 8000);
          return;
        }
      }
      localStorage.removeItem(key);
    });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); $("button[value=draft]", form).click(); }
    });
    update();
  }

  /* ---- motion helpers (skipped for reduced-motion users) ---- */
  const pref = localStorage.getItem("motion");
  const calm = pref === "off" || (pref !== "on" && matchMedia("(prefers-reduced-motion: reduce)").matches);
  if (!calm) {
    $$("[data-count]").forEach((el) => {
      const end = +el.dataset.count; if (!end) return;
      const t0 = performance.now() + 250, dur = 800;
      el.textContent = "0";
      const tick = (t) => {
        const k = Math.min(Math.max((t - t0) / dur, 0), 1), e = 1 - Math.pow(1 - k, 3);
        el.textContent = Math.round(end * e);
        if (k < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    const art = $("#art");
    if (art) {
      const a = $(".orb.a", art), b = $(".orb.b", art);
      art.addEventListener("pointermove", (e) => {
        const r = art.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
        a.style.translate = `${x * 60}px ${y * 40}px`; b.style.translate = `${x * -50}px ${y * -36}px`;
      });
    }
  }

  /* ---- ambient sound (opt-in; browsers need a click to start audio) ---- */
  const au = document.getElementById("ambient");
  if (au) {
    au.volume = 0.5;
    const paint = () => $$("#sound-label").forEach((l) => (l.textContent = au.paused ? (l.closest(".art") ? "Play ambient sound" : "Ambient sound: off") : (l.closest(".art") ? "Pause ambient sound" : "Ambient sound: on")));
    const play = () => au.play().then(paint).catch(() => {});
    const t0 = +localStorage.getItem("soundAt") || 0;
    if (localStorage.getItem("sound") === "on") {
      if (t0) au.currentTime = t0;
      play();
      const once = () => { if (au.paused && localStorage.getItem("sound") === "on") play(); };
      addEventListener("pointerdown", once, { once: true });
    }
    setInterval(() => { if (!au.paused) localStorage.setItem("soundAt", au.currentTime); }, 1500);
    document.addEventListener("click", (e) => {
      if (!e.target.closest("[data-sound-toggle]")) return;
      if (au.paused) { localStorage.setItem("sound", "on"); play(); } else { au.pause(); localStorage.setItem("sound", "off"); }
      paint();
    });
    au.addEventListener("play", paint); au.addEventListener("pause", paint); paint();
  }
})();
