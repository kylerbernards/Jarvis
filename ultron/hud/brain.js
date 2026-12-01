/* "Show me my brain": Kyler's Obsidian notes as a living graph that takes over the screen.
   Approved mockup: https://claude.ai/artifact/HW4qDAMoYsKMcdh7wPRKue (Kyler 2026-12-01).
   Voice: "show me my brain", "show me MATH 241", "read me chain rule", "zoom in/out", "go back",
   "show me everything", "stop", "close it". Mouse/touch: drag to move, wheel/pinch to zoom, tap a dot.
   app.html calls window.__brain.handle(question) before its own answers and gives us window.__hud. */
(() => {
  "use strict";
  const D3 = "https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const OPEN = /\b(show|open|pull up|bring up|display|let me see|take me to|go to)\b[^.?!]*\b(brain|neural map|mind ?map|knowledge graph|notes? (graph|map|web)|graph of my notes|obsidian graph)\b/i;
  const CLOSE = /\b(close( it| that| this| the brain| my brain)?|exit|hide (it|this|that|the brain|my brain)|leave|that'?s (all|enough)|i'?m (done|good)|go home|back to (normal|home|the interface))\b/i;
  const BACK = /^(ok(ay)?,? )?(go )?back\b|\bprevious( one)?\b|\bgo back\b/i;
  const ZIN = /\bzoom(ed)? in\b|\b(closer|bigger)\b/i, ZOUT = /\bzoom(ed)? out\b|\b(further|farther|smaller)\b/i;
  const ALL = /\b(everything|whole (thing|brain)|all (of )?(it|them|my notes)|overview|full view|reset( the view)?)\b/i;
  const WEEK = /\b(this week|my week|the week( ahead)?|week ahead|timeline|next (few )?days|coming days)\b/i;
  const DAYQ = /\b(today|tomorrow|(?:on )?(sunday|monday|tuesday|wednesday|thursday|friday|saturday))\b/i;
  const STOP = /^(ok(ay)?,? )?(stop|stop (reading|talking)|quiet|enough|skip( it)?)\b/i;
  const PICK = /^(?:.*?\b)?(?:show me|go to|focus on|open|read(?: me)?|pull up|bring up|what'?s in|what is in|what does|tell me about|zoom (?:in )?(?:on|to)|take me to|find|look at)\s+(?:my |the |a )?(.+?)(?:\s+(?:notes?|folder|class|say|says))?[.?!]*$/i;

  let G = null, open = false, sim = null, focus = null, hover = null, history = [], els = null, lastFrame = 0, raf = 0, opened = 0;
  const cam = { x: 0, y: 0, k: 1 }, goal = { x: 0, y: 0, k: 1 };
  let W = 0, H = 0, dpr = 1, closing = false;

  // ---------------------------------------------------------------- look
  const css = `
  #brain { position: fixed; inset: 0; z-index: 6; opacity: 0; transition: opacity .7s cubic-bezier(.2,.7,.2,1); pointer-events: none; }
  #brain.on { opacity: 1; pointer-events: auto; }
  #brain canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; cursor: grab; touch-action: none; }
  #brain canvas:active { cursor: grabbing; }
  #brain canvas { transition: opacity .5s cubic-bezier(.2,.7,.2,1); }
  #brain.wk canvas { opacity: 0; pointer-events: none; }
  #brain .bt { position: absolute; top: calc(52px + env(safe-area-inset-top, 0px)); left: max(16px, env(safe-area-inset-left, 0px));
    font: 500 11px/1.6 "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .18em; text-transform: uppercase; color: #8d7f84; pointer-events: none; }
  #brain .bt i { font-style: normal; color: #ff3030; }
  #brain .bn { position: absolute; right: max(16px, env(safe-area-inset-right, 0px)); top: calc(230px + env(safe-area-inset-top, 0px));
    width: min(380px, calc(100vw - 32px)); max-height: calc(100vh - 290px); overflow: auto; box-sizing: border-box;
    background: rgba(14, 4, 6, .95); border: 1px solid rgba(255, 48, 48, .4); padding: 18px 20px;
    clip-path: polygon(14px 0, 100% 0, 100% calc(100% - 14px), calc(100% - 14px) 100%, 0 100%, 0 14px);
    transform: translateX(28px); opacity: 0; pointer-events: none;
    transition: opacity .45s cubic-bezier(.2,.7,.2,1), transform .45s cubic-bezier(.2,.7,.2,1); will-change: transform, opacity; scrollbar-width: thin; }
  #brain .bn.on { transform: none; opacity: 1; pointer-events: auto; }
  #brain .bn .p { font: 500 10px "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .16em; text-transform: uppercase; color: #8d7f84; }
  #brain .bn h2 { margin: 6px 0 12px; font: 600 22px "Chakra Petch", "Segoe UI", sans-serif; letter-spacing: .04em; color: #f3e9e9; text-wrap: balance; }
  #brain .bn .sp { display: flex; align-items: center; gap: 8px; font: 500 10px "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .16em; color: #ff3030; text-transform: uppercase; margin-bottom: 10px; min-height: 12px; }
  #brain .bn .sp i { width: 8px; height: 8px; border-radius: 50%; background: #ff3030; box-shadow: 0 0 10px #ff3030; animation: brainPulse 1s infinite; }
  #brain .bn .sp.idle i { animation: none; opacity: .35; box-shadow: none; }
  @keyframes brainPulse { 50% { opacity: .3; } }
  #brain .bn .tx p, #brain .bn .tx li { font: 400 14px/1.6 "Chakra Petch", "Segoe UI", sans-serif; color: rgba(243,233,233,.72); margin: 0 0 8px; }
  #brain .bn .tx ul { padding-left: 18px; margin: 0 0 8px; }
  #brain .bn .w { transition: color .18s, text-shadow .18s; }
  #brain .bn .w.done { color: #f3e9e9; }
  #brain .bn .w.now { color: #fff; text-shadow: 0 0 10px #ff3030; }
  #brain .bn .lk { margin-top: 12px; display: flex; flex-wrap: wrap; gap: 6px; }
  #brain .bn .lk b { font: 500 11px "JetBrains Mono", ui-monospace, Consolas, monospace; color: #ff7a5c; border: 1px solid rgba(255,122,92,.35); padding: 3px 7px; cursor: pointer; }
  #brain .empty { position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%); text-align: center; color: #8d7f84;
    font: 500 13px/1.7 "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .08em; max-width: calc(100vw - 32px); }
  .ui .stack, .ui .big, .ui .cap, .ui .chips, .np-dock { transition: opacity .5s cubic-bezier(.2,.7,.2,1); }
  .ui.brainmode .stack, .ui.brainmode .big, .ui.brainmode .cap, .ui.brainmode .chips, .ui.brainmode ~ .np-dock { opacity: 0 !important; pointer-events: none !important; }
  #brain .tl { position: absolute; left: 0; right: 0; top: 130px; bottom: 56px; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); padding: 0 40px; gap: 0;
    opacity: 0; transform: translateY(14px); pointer-events: none; transition: opacity .5s cubic-bezier(.2,.7,.2,1), transform .5s cubic-bezier(.2,.7,.2,1); will-change: transform, opacity; }
  #brain .tl.on { opacity: 1; transform: none; pointer-events: auto; }
  #brain .tl .c { border-left: 1px solid rgba(255,48,48,.12); padding: 0 10px; overflow: auto; scrollbar-width: none; transition: opacity .4s, background .4s; }
  #brain .tl .c:last-child { border-right: 1px solid rgba(255,48,48,.12); }
  #brain .tl .c.today { background: linear-gradient(rgba(255,48,48,.06), transparent 70%); }
  #brain .tl.pick .c { opacity: .3; } #brain .tl.pick .c.pk { opacity: 1; background: rgba(255,48,48,.07); }
  #brain .tl .d { font: 500 11px "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .18em; color: #8d7f84; text-transform: uppercase; }
  #brain .tl .d b { display: block; font: 600 26px "Chakra Petch", "Segoe UI", sans-serif; letter-spacing: .02em; color: #f3e9e9; margin-top: 2px; }
  #brain .tl .today .d b { color: #ff4a4a; }
  #brain .tl .wx { margin: 8px 0 16px; font: 12px "JetBrains Mono", ui-monospace, Consolas, monospace; color: #ffd9a0; min-height: 16px; }
  #brain .tl .it { position: relative; margin: 0 0 14px; padding-left: 20px; font: 400 13px/1.3 "Chakra Petch", "Segoe UI", sans-serif; color: rgba(243,233,233,.75); }
  #brain .tl .it:before { content: ""; position: absolute; left: 2px; top: 4px; width: 9px; height: 9px; border-radius: 50%; background: var(--c); box-shadow: 0 0 10px #ff3030; }
  #brain .tl .it.hot { color: #fff; } #brain .tl .it.hot:before { background: #fff; width: 13px; height: 13px; left: 0; top: 2px; }
  #brain .tl .it i { display: block; font: normal 11px "JetBrains Mono", ui-monospace, Consolas, monospace; color: #8d7f84; letter-spacing: .06em; }
  #brain .tl .none { font: 11px "JetBrains Mono", ui-monospace, Consolas, monospace; color: #5d5156; }
  #brain .th { position: absolute; left: 0; right: 0; bottom: 22px; text-align: center; font: 500 11px "JetBrains Mono", ui-monospace, Consolas, monospace; letter-spacing: .22em; color: #8d7f84; opacity: 0; transition: opacity .5s; pointer-events: none; text-transform: uppercase; }
  #brain .th.on { opacity: 1; }
  @media (max-width: 900px) { #brain .tl { grid-template-columns: repeat(7, 150px); overflow-x: auto; padding: 0 16px; } }
  @media (max-width: 640px) { #brain .bn { top: auto; bottom: calc(16px + env(safe-area-inset-bottom, 0px)); max-height: 42vh; } }
  @media (prefers-reduced-motion: reduce) { #brain, #brain .bn { transition: none; } #brain .bn .sp i { animation: none; } }`;

  function build() {
    if (els) return els;
    const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
    const root = document.createElement("div"); root.id = "brain"; root.setAttribute("aria-label", "Your notes as a map");
    root.innerHTML = `<canvas></canvas><div class="bt">Neural map<br><span class="ct"></span><br><i class="md">Overview</i></div><aside class="bn" aria-live="polite"></aside><section class="tl" aria-label="This week"></section><div class="th">"Show me this week" · "Show me Thursday" · "What's due tomorrow" · "Back to the map"</div>`;
    document.body.appendChild(root);
    els = { root, canvas: root.querySelector("canvas"), ctx: root.querySelector("canvas").getContext("2d"),
      count: root.querySelector(".ct"), mode: root.querySelector(".md"), panel: root.querySelector(".bn"), tl: root.querySelector(".tl"), th: root.querySelector(".th") };
    wirePointer();
    addEventListener("resize", size);
    addEventListener("keydown", (e) => { if (open && e.key === "Escape") close(true); });
    return els;
  }
  function size() { if (!els) return; dpr = Math.min(2, devicePixelRatio || 1); W = innerWidth; H = innerHeight;
    els.canvas.width = Math.round(W * dpr); els.canvas.height = Math.round(H * dpr); els.ctx.setTransform(dpr, 0, 0, dpr, 0, 0); }

  function loadD3() {
    if (window.d3 && window.d3.forceSimulation) return Promise.resolve();
    return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = D3; s.onload = ok; s.onerror = bad; document.head.appendChild(s); });
  }

  // ---------------------------------------------------------------- data
  const isHub = (n) => n.kind === "folder" || n.hub;
  // each source gets its own warm tint, so notes, school, calendar, people and music read apart at a glance
  const TINT = { memory: "#ff9a7a", grade: "#ffc890", event: "#ff8fae", contact: "#ffa3c4", report: "#ffd27a", music: "#ff8a70", chat: "#ffb3b3", file: "#e8a598", pcfolder: "#ff7f66", lesson: "#ffc4a8", weather: "#ffd9a0", news: "#e0b8b0" };
  const rad = (n) => (isHub(n) ? 6 : 3) + Math.sqrt(n.deg || 1) * 2.4;
  async function loadGraph() {
    const g = await window.__hud.api("/hud/api/brain");
    const byId = new Map(); g.nodes.forEach(n => { n.deg = 0; n.a = 0; n.s = 0; byId.set(n.id, n); });
    g.links = g.links.filter(l => byId.has(l.source) && byId.has(l.target));
    g.links.forEach(l => { byId.get(l.source).deg++; byId.get(l.target).deg++; });
    g.byId = byId;
    return g;
  }
  function neighbors(n) { const s = new Set([n]); if (!G) return s;
    G.links.forEach(l => { if (l.source === n) s.add(l.target); if (l.target === n) s.add(l.source); }); return s; }

  // ---------------------------------------------------------------- drawing (eased every frame, the same speed at 60, 120 or 144 Hz)
  const ease = (rate, dt) => reduce ? 1 : 1 - Math.pow(1 - rate, dt / 16.67);
  function frame(now) {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(64, now - (lastFrame || now)); lastFrame = now;
    const e = ease(0.085, dt), ea = ease(0.12, dt);
    cam.x += (goal.x - cam.x) * e; cam.y += (goal.y - cam.y) * e; cam.k *= Math.pow(goal.k / cam.k, ease(0.07, dt));   // zoom eases in log space, so big zoom-outs glide instead of snapping
    const ctx = els.ctx; ctx.clearRect(0, 0, W, H);
    if (!G) return;
    const lit = focus ? neighbors(focus) : (hover ? neighbors(hover) : null);
    const grow = reduce ? 1 : Math.min(1, (now - opened) / 900), g2 = 1 - Math.pow(1 - grow, 3);   // nodes bloom out on open
    for (const n of G.nodes) { n.a += ((lit && !lit.has(n) ? 0.16 : 1) - n.a) * ea; n.s += ((n === focus ? 1.5 : n === hover ? 1.2 : 1) - n.s) * ea; }
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.scale(cam.k, cam.k); ctx.translate(-cam.x, -cam.y);
    const sk = 1 / Math.sqrt(cam.k), t = now / 1000;
    for (const l of G.links) {
      const a = Math.min(l.source.a, l.target.a), on = lit && lit.has(l.source) && lit.has(l.target);
      ctx.globalAlpha = g2 * (on ? 0.8 : 0.24 * a + 0.04);
      ctx.strokeStyle = on ? "#ff463c" : "#ff3030"; ctx.lineWidth = (on ? 1.4 : 0.8) * sk;
      ctx.beginPath(); ctx.moveTo(l.source.x * g2, l.source.y * g2); ctx.lineTo(l.target.x * g2, l.target.y * g2); ctx.stroke();
      if (on && !reduce) { const p = (t * 0.6 + (l.index % 5) / 5) % 1;
        ctx.globalAlpha = g2; ctx.fillStyle = "#ffb3a0"; ctx.beginPath();
        ctx.arc((l.source.x + (l.target.x - l.source.x) * p) * g2, (l.source.y + (l.target.y - l.source.y) * p) * g2, 1.6 * sk, 0, 6.283); ctx.fill(); }
    }
    ctx.globalAlpha = 1;
    for (const n of G.nodes) {
      const hub = isHub(n), r = rad(n) * n.s * g2, a = n.a * g2;
      ctx.globalAlpha = a; ctx.shadowColor = "#ff3030"; ctx.shadowBlur = n === focus ? 28 : hub ? 16 : 8;
      ctx.fillStyle = n === focus ? "#ffffff" : hub ? "#ff4a4a" : n.kind === "assignment" ? (n.missing ? "#ffd0a0" : "#ffb070") : (TINT[n.kind] || "#ff6b5a");
      ctx.beginPath(); ctx.arc(n.x * g2, n.y * g2, r, 0, 6.283); ctx.fill(); ctx.shadowBlur = 0;
      n.r = r;
    }
    ctx.restore(); ctx.globalAlpha = 1;
    drawLabels(lit, g2, ea);
  }

  // Labels are drawn on screen, most important first; one that would overlap a label already placed
  // (or run off the screen) fades out instead of piling on top. Each label eases in and out, so nothing pops.
  function drawLabels(lit, g2, ea) {
    const ctx = els.ctx, zs = Math.sqrt(cam.k), placed = [];
    const rank = (n) => (n === focus ? 4 : 0) + (lit && lit.has(n) ? 2 : 0) + (isHub(n) ? 1 : 0) + n.deg / 1000;
    ctx.textAlign = "center";
    for (const n of [...G.nodes].sort((a, b) => rank(b) - rank(a))) {
      const hub = isHub(n), size = (hub ? 13 : 11) * zs, a = n.a * g2;
      const sx = (n.x * g2 - cam.x) * cam.k + W / 2, sy = (n.y * g2 - cam.y) * cam.k + H / 2 + (n.r || 0) * cam.k + 13 * zs;
      let want = a > 0.4 && (hub || cam.k > 0.95 || (lit && lit.has(n)) || G.nodes.length < 40);
      ctx.font = `${hub ? 600 : 500} ${size}px "Chakra Petch", "Segoe UI", sans-serif`;
      let box = null;
      if (want) {
        const w = ctx.measureText(n.label).width, x0 = Math.max(8, Math.min(W - 8 - w, sx - w / 2));
        box = { x0, x1: x0 + w, y0: sy - size, y1: sy + 3 };
        if (box.y0 < 0 || box.y1 > H || placed.some(b => box.x0 < b.x1 + 4 && box.x1 > b.x0 - 4 && box.y0 < b.y1 && box.y1 > b.y0)) want = false;
      }
      n.la = (n.la || 0) + ((want ? 1 : 0) - (n.la || 0)) * ea;
      if (want) placed.push(box);
      if (n.la < 0.02) continue;
      const w = box ? box.x1 - box.x0 : ctx.measureText(n.label).width, x = box ? box.x0 + w / 2 : Math.max(8 + w / 2, Math.min(W - 8 - w / 2, sx));
      ctx.globalAlpha = n.la * a;
      ctx.fillStyle = n === focus ? "#ffffff" : hub ? "#f3e9e9" : "rgba(243,233,233,.78)";
      ctx.fillText(n.label, x, sy);
    }
    ctx.globalAlpha = 1;
  }

  // ---------------------------------------------------------------- camera
  function overview() {
    focus = null; if (!G || !G.nodes.length) return;
    // fit the main body of the map; with many nodes, a few far strays don't shrink everything else
    const xs = G.nodes.map(n => n.x).sort((a, b) => a - b), ys = G.nodes.map(n => n.y).sort((a, b) => a - b);
    const cut = G.nodes.length > 30 ? Math.floor(G.nodes.length * 0.03) : 0, last = G.nodes.length - 1 - cut;
    const x0 = xs[cut], x1 = xs[last], y0 = ys[cut], y1 = ys[last];
    goal.x = (x0 + x1) / 2; goal.y = (y0 + y1) / 2;
    goal.k = Math.max(0.25, Math.min((W - 120) / (x1 - x0 + 140), (H - 220) / (y1 - y0 + 120), 2.2));
    els.mode.textContent = "Overview";
  }
  function focusOn(n, withPanel) {
    if (focus && focus !== n) history.push(focus);
    focus = n; goal.k = Math.max(goal.k, n.kind === "folder" ? 1.6 : 2.1);
    const side = withPanel && W > 640 ? (Math.min(380, W - 32) / 2 + 12) / goal.k : 0;   // keep the dot clear of the reading panel
    goal.x = n.x + side; goal.y = n.y; els.mode.textContent = n.label;
  }

  // ---------------------------------------------------------------- the reading panel
  const esc = (s) => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const plain = (s) => String(s).replace(/\[\[([^\]|]+)\|?([^\]]*)\]\]/g, (_, a, b) => b || a.split("/").pop())
    .replace(/[*_`>#]+/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/\s+/g, " ").trim();
  let spoken = null;   // { text, words: [{el, end}] }
  function hidePanel() { els.panel.classList.remove("on"); spoken = null; }
  function showPanel(n, paras, linked) {
    // every word is its own span with its position in the spoken text, so it lights up as Ultron says it
    let text = "", words = [], html = "";
    paras.forEach(p => { const isLi = p.li; let h = "";
      for (const m of p.t.matchAll(/\S+|\s+/g)) { if (/\S/.test(m[0])) { text += m[0]; words.push(text.length); h += `<span class="w">${esc(m[0])}</span>`; } else { text += " "; h += " "; } }
      text += " "; html += isLi ? `<ul><li>${h}</li></ul>` : `<p>${h}</p>`; });
    const path = n.kind === "memory" ? "Ultron's memory" : n.kind === "course" ? "Canvas" : n.kind === "event" ? "Calendar" : (n.kind === "assignment" || n.kind === "grade") ? "Canvas / " + (n.folder || "") : n.kind === "folder" ? (n.folder ? n.folder + " / " : "") + "Folder" : (n.folder || "Notes");
    els.panel.innerHTML = `<div class="p">${esc(path.replace(/\//g, " / "))}</div><h2>${esc(n.label)}</h2><div class="sp idle"><i></i><span>Ready</span></div><div class="tx">${html}</div>`
      + (linked.length ? `<div class="lk">${linked.map(x => `<b data-id="${esc(x.id)}">${esc(x.label)}</b>`).join("")}</div>` : "");
    els.panel.querySelectorAll(".lk b").forEach(b => b.addEventListener("click", () => { const m = G.byId.get(b.dataset.id); if (m) select(m, false); }));
    els.panel.scrollTop = 0; els.panel.classList.add("on");
    const spans = [...els.panel.querySelectorAll(".w")];
    spoken = { text: text.trim(), words: spans.map((el, i) => ({ el, end: words[i] })) };
    return spoken;
  }
  function onWord(sp, i) {
    if (spoken !== sp) return; let cur = null;
    for (const w of sp.words) { if (w.end <= i) w.el.className = "w done"; else { if (!cur) cur = w; w.el.className = "w"; } }
    if (cur && i < sp.text.length) { cur.el.className = "w now"; const r = cur.el.getBoundingClientRect(), pr = els.panel.getBoundingClientRect();
      if (r.bottom > pr.bottom - 20 || r.top < pr.top) els.panel.scrollTo({ top: els.panel.scrollTop + r.top - pr.top - 60, behavior: reduce ? "auto" : "smooth" }); }
  }
  function speakingBadge(on, label) { const b = els.panel.querySelector(".sp"); if (!b) return; b.classList.toggle("idle", !on); b.lastChild.textContent = label; }

  // Canvas work linked to a class: missing first, then soonest due
  const workOf = (list) => list.filter(k => k.kind === "assignment").sort((a, b) => (b.missing - a.missing) || String(a.due || "9").localeCompare(String(b.due || "9")));
  const workParas = (work) => [{ t: `On Canvas: ${work.length} thing${work.length === 1 ? "" : "s"} to do.` },
    ...work.slice(0, 6).map(k => ({ t: `${k.label}. ${k.text || ""}`.trim(), li: true }))];
  // calendar events linked to a class or folder, soonest first (the calendar hub itself lists them plainly)
  const eventsOf = (n, list) => n.id === "cal:" ? [] : list.filter(k => k.kind === "event").sort((a, b) => String(a.start).localeCompare(String(b.start)));
  const eventParas = (ev) => [{ t: `On your calendar: ${ev.length} event${ev.length === 1 ? "" : "s"}.` },
    ...ev.slice(0, 6).map(k => ({ t: `${k.label}. ${String(k.text || "").split(". ")[0]}.`, li: true }))];
  async function notePanel(n) {
    if (n.kind === "folder") {
      const kids = [...neighbors(n)].filter(x => x !== n);
      const notes = kids.filter(k => k.kind === "note"), subs = kids.filter(k => k.kind === "folder" || k.kind === "course");
      const paras = n.extra ? [{ t: n.extra }] : [];
      // things that carry their own text (weather days, headlines, lessons, contacts, songs...) are read out one by one
      const items = kids.filter(k => k.text && !["note", "folder", "course", "assignment", "event"].includes(k.kind));
      if (items.length && !notes.length) {
        const order = [...items].sort((a, b) => String(a.id).localeCompare(String(b.id), undefined, { numeric: true }));
        paras.push({ t: `${n.label} has ${items.length} item${items.length === 1 ? "" : "s"}.` });
        order.slice(0, 6).forEach(k => paras.push({ t: `${k.label}. ${k.text}`, li: true }));
        if (items.length > 6) paras.push({ t: `And ${items.length - 6} more.` });
      } else {
      paras.push({ t: `${n.label} has ${notes.length} note${notes.length === 1 ? "" : "s"}${subs.length ? ` and ${subs.length} folder${subs.length === 1 ? "" : "s"}` : ""}.` });
      if (notes.length) paras.push({ t: notes.slice(0, 12).map(k => k.label).join(", ") + (notes.length > 12 ? `, and ${notes.length - 12} more.` : ".") }); }
      const work = workOf(kids); if (work.length) paras.push(...workParas(work));
      const ev = eventsOf(n, kids); if (ev.length) paras.push(...eventParas(ev));
      return showPanel(n, paras, [...subs, ...work, ...ev, ...notes, ...kids.filter(k => k.text && !["note", "folder", "course", "assignment", "event"].includes(k.kind))].slice(0, 16));
    }
    let r; if (n.kind !== "note") r = { text: n.text || n.label };
    else { try { r = await window.__hud.api("/hud/api/brain/note?path=" + encodeURIComponent(n.id)); } catch { r = { text: "" }; } }
    const lines = String(r.text || "").replace(/\r/g, "").split("\n").map(s => s.trim()).filter(s => s && !/^---$/.test(s));
    const paras = []; let budget = 900;
    for (const line of lines) { const li = /^[-*+]\s+|^\d+[.)]\s+/.test(line), t = plain(line.replace(/^[-*+]\s+|^\d+[.)]\s+/, ""));
      if (!t || /^#/.test(line) && t.toLowerCase() === n.label.toLowerCase()) continue;
      if (budget - t.length < 0 && paras.length) { paras.push({ t: "There's more in the note." }); break; }
      paras.push({ t, li }); budget -= t.length; }
    if (!paras.length) paras.push({ t: n.kind === "note" ? "This note is empty." : n.label });
    if (n.extra) paras.unshift({ t: n.extra });
    const linked = [...neighbors(n)].filter(x => x !== n), work = workOf(linked);
    if (work.length && n.kind !== "assignment") paras.push(...workParas(work));
    const ev = n.kind === "event" ? [] : eventsOf(n, linked); if (ev.length) paras.push(...eventParas(ev));
    return showPanel(n, paras, linked);
  }

  // ---------------------------------------------------------------- this week (timeline)
  const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
  const tlOn = () => els && els.tl.classList.contains("on");
  const clock = (d) => d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  function weekData() {
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const cols = Array.from({ length: 7 }, (_, i) => { const d = new Date(today); d.setDate(d.getDate() + i); return { d, items: [], wx: "" }; });
    const at = (iso) => { const t = new Date(iso); if (isNaN(t)) return null; const c = cols.find(c => sameDay(c.d, t)); return c ? { c, t } : null; };
    G.nodes.forEach(n => {
      if (n.kind === "event" && n.start) { const r = at(n.start); if (r) r.c.items.push({ n, when: r.t, sub: /T\d\d:\d\d/.test(n.start) ? clock(r.t) : "all day", color: TINT.event }); }
      else if (n.kind === "assignment" && !n.missing && n.due) { const r = at(n.due); if (r) r.c.items.push({ n, when: r.t, sub: "due " + clock(r.t) + (n.folder ? " · " + n.folder : ""), color: "#ffb070", big: false }); }
      else if (n.kind === "weather" && n.day) { const nm = n.day.toLowerCase().replace(/ night$/, "");
        const c = /^(today|tonight|this afternoon|overnight)$/.test(nm) ? cols[0] : cols.find((c, i) => DAYS[c.d.getDay()] === nm && i > 0 || DAYS[c.d.getDay()] === nm && i === 0);
        if (c && !c.wx) c.wx = [n.temp, n.sky].filter(Boolean).join(" "); }
    });
    cols.forEach(c => c.items.sort((a, b) => a.when - b.when));
    cols.forEach(c => { const test = c.items.find(i => /midterm|final|exam/i.test(i.n.label)); if (test) test.hot = true; });
    return cols;
  }
  function showWeek(pick) {
    const cols = weekData(), total = cols.reduce((a, c) => a + c.items.length, 0), rain = cols.filter(c => /rain|shower/i.test(c.wx)).length;
    els.tl.innerHTML = cols.map((c, i) => `<div class="c${i === 0 ? " today" : ""}${pick === i ? " pk" : ""}"><div class="d">${i === 0 ? "Today" : c.d.toLocaleDateString("en-US", { weekday: "short" })}<b>${c.d.toLocaleDateString("en-US", { month: "short", day: "numeric" })}</b></div>
      <div class="wx">${esc(c.wx)}</div>${c.items.length ? c.items.map(it => `<div class="it${it.hot ? " hot" : ""}" style="--c:${it.color}">${esc(it.n.label)}<i>${esc(it.sub)}</i></div>`).join("") : '<div class="none">nothing yet</div>'}</div>`).join("");
    els.tl.classList.toggle("pick", pick != null);
    hidePanel(); els.mode.textContent = "This week";
    els.count.textContent = `${total} thing${total === 1 ? "" : "s"} · ${rain} day${rain === 1 ? "" : "s"} with rain`;
    els.root.classList.add("wk");
    requestAnimationFrame(() => { els.tl.classList.add("on"); els.th.classList.add("on"); });
    return { cols, total };
  }
  function hideWeek() { if (!els || !tlOn()) return false; els.tl.classList.remove("on"); els.th.classList.remove("on"); els.root.classList.remove("wk"); els.mode.textContent = "Overview";
    els.count.textContent = `${G.nodes.length} nodes · ${G.links.length} links`; return true; }
  async function weekTalk(q) {
    const m = q.match(DAYQ); let pick = null;
    if (m) { const w = (m[2] || m[1]).toLowerCase(), t = new Date().getDay();
      pick = w === "today" ? 0 : w === "tomorrow" ? 1 : (DAYS.indexOf(w) - t + 7) % 7; }
    const { cols, total } = showWeek(pick);
    if (pick == null) return say(total ? `You have ${total} thing${total === 1 ? "" : "s"} this week.` + (() => { const big = cols.flatMap(c => c.items).find(i => i.hot); return big ? ` The big one is ${big.n.label}, ${big.when.toLocaleDateString("en-US", { weekday: "long" })}.` : ""; })() : "Nothing is scheduled this week yet.");
    const c = cols[pick], name = pick === 0 ? "today" : pick === 1 ? "tomorrow" : c.d.toLocaleDateString("en-US", { weekday: "long" });
    const due = /\bdue\b/i.test(q), list = c.items.filter(i => !due || i.n.kind === "assignment");
    const parts = list.slice(0, 6).map(i => `${i.n.label}, ${i.sub.replace(/^due /, "due at ")}`);
    return say(list.length ? `${due ? "Due" : "On"} ${name}: ${parts.join(". ")}.` + (c.wx ? ` Weather: ${c.wx}.` : "") : `${due ? "Nothing is due" : "Nothing is scheduled"} ${name}.`);
  }

  // ---------------------------------------------------------------- actions
  // ?demo=brain (screen-recorder test): plays a fixed sequence without sound
  const DEMO = new URLSearchParams(location.search).get("demo") === "brain";
  function quietSpeak(text, onIdx, run) {
    return new Promise((done) => { const ws = [...text.matchAll(/\S+/g)]; let k = 0;
      const step = () => { if (run !== window.__hud.run || k >= ws.length) { onIdx(text.length); return done(); }
        const m = ws[k++]; onIdx(m.index + m[0].length); window.__hud.wordPulse?.(0.6 + Math.min(m[0].length, 9) * 0.07); setTimeout(step, 190); };
      step(); });
  }
  async function say(text, sp) {
    const hud = window.__hud, run = hud.newRun();
    if (sp) speakingBadge(true, "Ultron is reading");
    await (DEMO ? quietSpeak : hud.speak)(text, (i) => { if (sp) onWord(sp, i); }, run);
    if (sp && spoken === sp) speakingBadge(false, run === hud.run ? "Done reading" : "Stopped");
    if (run === hud.run) hud.done();
  }
  async function select(n, read) {
    hideWeek();
    focusOn(n, true); const sp = await notePanel(n);
    if (read) await say(sp.text, sp);
  }
  function match(name) {
    if (!G) return null; const q = name.toLowerCase().replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim(); if (!q) return null;
    const squash = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "");
    const qs = squash(q), words = q.split(" ").filter(w => w.length > 1);
    let best = null, bs = 0;
    for (const n of G.nodes) { const l = n.label.toLowerCase(), ls = squash(n.label); let s = 0;
      if (ls === qs) s = 100; else if (ls.startsWith(qs) || qs.startsWith(ls) && ls.length > 2) s = 60; else if (ls.includes(qs)) s = 45;
      else { const lw = l.split(/[^a-z0-9]+/); s = words.filter(w => lw.includes(w)).length * 12 + words.filter(w => ls.includes(w)).length * 4; }
      if (n.kind === "folder" || n.hub) s += 1;
      if (String(n.id).startsWith("mem:")) s -= 2;   // "show me school" means the School folder, not the memory topic
      if (s > bs) { bs = s; best = n; } }
    return bs >= 12 ? best : null;
  }

  async function openBrain(question, quiet) {
    build(); size();
    const hud = window.__hud; hud.newRun(); hud.setState("Thinking");
    try { await loadD3(); G = await loadGraph(); }
    catch { G = null; const t = "I couldn't load your notes just now."; await say(t); return; }
    focus = null; hover = null; history = []; closing = false;
    els.count.textContent = `${G.nodes.length} nodes · ${G.links.length} links`.replace(/^1 nodes/, "1 node");
    els.root.querySelector(".empty")?.remove();
    if (sim) sim.stop();
    sim = d3.forceSimulation(G.nodes)
      .force("link", d3.forceLink(G.links).id(d => d.id).distance(l => 40 + 6 * Math.min(6, Math.max(l.source.deg || 1, l.target.deg || 1))).strength(0.5))
      .force("charge", d3.forceManyBody().strength(G.nodes.length > 300 ? -110 : -240))
      .force("x", d3.forceX(0).strength(d => d.deg ? 0.035 : 0.2)).force("y", d3.forceY(0).strength(d => (d.deg ? 0.035 : 0.2) * Math.max(1, W / Math.max(1, H)) * 1.6))   // loose notes stay near the rest, so "everything" fills the screen
        // spread wide, like the screen
      .force("center", d3.forceCenter(0, 0)).force("collide", d3.forceCollide(d => rad(d) + 12).strength(0.9))
      .alphaDecay(0.03).stop();
    // settle off-screen, so it opens calm, not wobbling; a slice per frame keeps the core's motion from stalling
    for (let left = Math.min(300, 120 + G.nodes.length); left > 0; left -= 25) { sim.tick(Math.min(25, left)); await new Promise(r => requestAnimationFrame(r)); }
    hud.clearPanels(); hud.closeBig(); hidePanel();
    open = true; window.__brainOpen = true;
    document.querySelector(".ui")?.classList.add("brainmode");
    overview(); cam.x = goal.x; cam.y = goal.y; cam.k = goal.k * 0.7;   // glide in from a little further out
    opened = performance.now(); lastFrame = 0;
    if (!raf) raf = requestAnimationFrame(frame);
    requestAnimationFrame(() => els.root.classList.add("on"));
    if (!G.nodes.length) { const e = document.createElement("div"); e.className = "empty";
      e.textContent = "No notes yet. Ask me to save one, or write one in Obsidian."; els.root.appendChild(e); }
    if (quiet) return;
    const target = (question.match(PICK) || [])[1], n = target && !OPEN.test(target) ? match(target) : null;
    if (n) { await wait(450); return select(n, true); }
    const folders = G.nodes.filter(x => x.kind === "folder" && !x.folder).map(x => x.label);
    const notes = G.nodes.filter(x => x.kind === "note").length;
    await say(notes ? `Here's your brain. ${notes} note${notes === 1 ? "" : "s"} and ${G.links.length} connection${G.links.length === 1 ? "" : "s"}${folders.length ? `, across ${folders.slice(0, 4).join(", ")}` : ""}.` : "Your brain is empty so far. Ask me to save a note and it'll start growing.");
  }
  function close(silent) {
    if (!open || closing) return; closing = true;
    window.__hud.newRun(); window.__hud.done(); hidePanel(); hideWeek();
    els.root.classList.remove("on"); window.__brainOpen = false;     // the core glides home while the map fades
    document.querySelector(".ui")?.classList.remove("brainmode");
    setTimeout(() => { if (closing) { open = false; closing = false; cancelAnimationFrame(raf); raf = 0; if (sim) sim.stop(); } }, reduce ? 0 : 720);
    if (!silent) say("Closed.");
  }
  const wait = (ms) => new Promise(r => setTimeout(r, ms));

  // the one entry point app.html calls before answering anything
  async function handle(q) {
    q = String(q || "").trim(); if (!q) return false;
    if (!open || closing) { if (OPEN.test(q)) { await openBrain(q); return true; }
      if (WEEK.test(q) && /\b(show|pull up|bring up|open|what)\b/i.test(q)) { await openBrain("show me my brain", true); await weekTalk(q); return true; } return false; }
    if (WEEK.test(q) || (/\bdue\b|\bwhat'?s (on|happening)\b|\bschedule\b/i.test(q) && DAYQ.test(q))) { await weekTalk(q); return true; }
    if (tlOn() && DAYQ.test(q) && /\b(show|go to|how about|and)\b/i.test(q)) { await weekTalk(q); return true; }
    if (CLOSE.test(q) && !/\bnote\b/i.test(q)) { hideWeek(); close(false); return true; }
    if (tlOn() && (BACK.test(q) || ALL.test(q) || /\b(the map|my brain)\b/i.test(q))) { hideWeek(); overview(); await say("Back to the map."); return true; }
    if (STOP.test(q)) { window.__hud.newRun(); window.__hud.done(); if (spoken) speakingBadge(false, "Stopped"); return true; }
    if (OPEN.test(q) || ALL.test(q)) { const had = els.panel.classList.contains("on"); hidePanel();
      if (had && !reduce) await wait(260);   // let the panel fade first, so its text never sits over the map as it spreads out
      overview(); await say("Everything."); return true; }
    if (BACK.test(q)) { const prev = history.pop(); if (prev) { focus = null; focusOn(prev, true); history.pop(); await notePanel(prev); } else { hidePanel(); overview(); } window.__hud.newRun(); window.__hud.done(); return true; }
    if (ZIN.test(q) && !/\bon\b|\bto\b/i.test(q)) { goal.k = Math.min(5, goal.k * 1.6); return true; }
    if (ZOUT.test(q)) { goal.k = Math.max(0.2, goal.k / 1.6); return true; }
    const target = (q.match(PICK) || [])[1], n = target ? match(target) : null;
    if (n) { await select(n, n.kind === "note" || /\bread\b/i.test(q) || true); return true; }
    // "show me / read me X" with no X in the brain: say so and leave the view as it is
    if (target && /\b(show me|go to|focus on|open|read|pull up|bring up|zoom|take me to|look at)\b/i.test(q)) {
      await say(`I couldn't find ${target.replace(/[.?!]+$/, "")} in your brain.`); return true; }
    // anything else ("quiz me on this", "summarize it"): Ultron's brain answers, knowing what's on screen
    const ctx = focus ? `(Kyler is looking at "${focus.id}" in the brain view of their Obsidian notes.) ` : "(Kyler is looking at the brain view of their Obsidian notes.) ";
    const hud = window.__hud; hud.setState("Thinking"); let text;
    try { text = await hud.fallback(ctx + q); } catch { text = "Sorry, I couldn't reach my brain just now."; }
    await say(text); return true;
  }

  // ---------------------------------------------------------------- mouse and touch
  function wirePointer() {
    const c = els.canvas, pts = new Map(); let drag = null, pinch = null;
    const toWorld = (px, py) => ({ x: (px - W / 2) / cam.k + cam.x, y: (py - H / 2) / cam.k + cam.y });
    const hit = (px, py) => { if (!G) return null; const p = toWorld(px, py); let best = null, bd = 1e9;
      for (const n of G.nodes) { const d = Math.hypot(n.x - p.x, n.y - p.y); if (d < rad(n) + 8 / cam.k && d < bd) { bd = d; best = n; } } return best; };
    c.addEventListener("pointerdown", (e) => { e.stopPropagation(); pts.set(e.pointerId, { x: e.clientX, y: e.clientY }); c.setPointerCapture(e.pointerId);
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: goal.k }; drag = null; }
      else drag = { x: e.clientX, y: e.clientY, gx: goal.x, gy: goal.y, moved: false }; });
    c.addEventListener("pointermove", (e) => {
      if (pts.has(e.pointerId)) pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && pts.size === 2) { const [a, b] = [...pts.values()]; goal.k = Math.max(0.2, Math.min(5, pinch.k * Math.hypot(a.x - b.x, a.y - b.y) / pinch.d)); return; }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.hypot(dx, dy) > 4) drag.moved = true;
        if (drag.moved) { goal.x = drag.gx - dx / cam.k; goal.y = drag.gy - dy / cam.k; } }
      else { hover = hit(e.clientX, e.clientY); c.style.cursor = hover ? "pointer" : "grab"; } });
    const up = (e) => { e.stopPropagation(); pts.delete(e.pointerId); if (pts.size < 2) pinch = null;
      if (drag && !drag.moved) { const n = hit(e.clientX, e.clientY); if (n) select(n, false); else if (focus) { focus = null; hidePanel(); els.mode.textContent = "Overview"; } }
      drag = null; };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    c.addEventListener("wheel", (e) => { e.preventDefault(); goal.k = Math.max(0.2, Math.min(5, goal.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15))); }, { passive: false });
    els.panel.addEventListener("pointerdown", (e) => e.stopPropagation());
    els.panel.addEventListener("pointerup", (e) => e.stopPropagation());
  }

  if (DEMO) {   // wait for the interface, then: open, MATH 241, chain rule, everything, close (about 30 s)
    const frames = []; window.__brainFrames = frames;
    const ready = () => window.__hud && document.getElementById("ui") && !document.getElementById("ui").hidden;
    const go = async () => { if (!ready()) return setTimeout(go, 300); await wait(2500);
      // time only the brain's own frames, not the page's start-up (which can stall once while 3D warms up)
      (function tick(t) { frames.push(t); if (frames.length < 4000 && !frames.done) requestAnimationFrame(tick); })(performance.now());
      // uses whatever is really in the vault: the busiest hub, then one of its notes
      const steps = [["show me my brain", 4500], [() => { const h = G && [...G.nodes].filter(n => isHub(n) && !/^(pc:|mem:|canvas:$|cal:$|mail:$|sp:$|tg:$|grok:$)/.test(n.id)).sort((a, b) => b.deg - a.deg)[0]; return h ? "show me " + h.label : "zoom in"; }, 7000],
        [() => { const h = focus, k = h && [...neighbors(h)].find(x => x !== h && x.kind === "note"); return k ? "read me " + k.label : "zoom out"; }, 9000],
        ["show me everything", 3500], ["close it", 2500]];
      for (const [q, ms] of steps) { handle(typeof q === "function" ? q() : q); await wait(ms); }
      frames.done = true;
      const d = frames.slice(1).map((t, i) => t - frames[i]).sort((a, b) => a - b);
      const pct = (q) => +(d[Math.min(d.length - 1, Math.floor(d.length * q))] || 0).toFixed(1);
      const perf = { frames: d.length, median_ms: pct(0.5), p95_ms: pct(0.95), max_ms: pct(1), janky: d.filter(x => x > 50).length,
                     screen: `${innerWidth}x${innerHeight}@${devicePixelRatio}`, agent: navigator.userAgent };
      console.log("[brain demo]", JSON.stringify(perf));
      // demo only: show the timings on screen for 6 s so the screen recording carries them too
      const tag = document.createElement("div"); tag.id = "brain-perf";
      tag.textContent = `BRAIN DEMO  frames ${perf.frames}  median ${perf.median_ms} ms  p95 ${perf.p95_ms} ms  max ${perf.max_ms} ms  over 50 ms: ${perf.janky}`;
      tag.style.cssText = "position:fixed;left:16px;bottom:16px;z-index:99;font:12px monospace;color:#fff;background:#000c;padding:6px 10px";
      document.body.appendChild(tag); setTimeout(() => tag.remove(), 6000);
      try { await window.__hud.api("/hud/api/brain/perf", { method: "POST", body: JSON.stringify(perf) }); } catch {} };   // so a cloud thread can read the PC's timings
    addEventListener("load", go);
  }

  window.__brain = { handle, open: (q) => openBrain(q || "show me my brain"), close: () => close(true), get isOpen() { return open; },
    _match: (s) => match(s)?.label || null };   // _match is used by tests
})();
