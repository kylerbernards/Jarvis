/* "Show me my trades": an interactive profit-over-time chart from Ultron's saved Grok bot reports. Read-only.
   Approved mockup: https://claude.ai/artifact/8Je1LC5HmUeFBrpRhcVnLX (Kyler 2026-12-01).
   One smooth line per market the bot reports on (new markets appear on their own, each with its own colour and name),
   a volatility strip under it (market range in points, 15-pt limit marked), tap a name to show/hide a line,
   hover or tap a dot for details. Mouse: scroll to zoom, drag to pan. Touch: drag, pinch, tap, double-tap to reset.
   app.html calls window.__trades.handle(question) before its other answers. */
(() => {
  "use strict";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const OPEN = /\b(show|open|pull up|bring up|display|let me see|take me to|go to|launch|load|fire up|give me|view|look at|see|put up|check)\b[^.?!]*\b(trades?|trading|profits?|p&l|pnl|bots?|positions?)\b|\b(chart|graph)\b[^.?!]*\b(trades?|trading|profits?|bots?)\b|\bhow(?:'?s| is| are)?\b[^.?!]*\b(trades?|trading|bots?)\b[^.?!]*\b(doing|going|looking|performing)\b|^\W*(?:(?:ok(?:ay)?|hey|please|ultron|jarvis|now|and)\W+)*(?:my |the )?(?:trades?|trading|profits?|trade chart|profit chart)\b[^.?!]{0,25}[.?!]*$/i;
  const CLOSE = /\b(close( it| that| this| the (chart|trades))?|exit|hide (it|this|that|the (chart|trades))|leave|that'?s (all|enough)|i'?m (done|good)|go home|back to (normal|home|the interface))\b/i;
  const GALAXY = /\b(brain|galax\w*|universe|black hole|star ?map)\b/i;
  const H = 3600e3, LIM = 15;
  let R = null, c, x, tip, W = 0, Hh = 0, dpr = 1, open = false, closing = false, MK = [], on = new Set(), showTotal = false, balance = null;
  let view = { a: 0, b: 1 }, tgt = { a: 0, b: 1 }, hover = null, anim = 0, starsRaf = 0, S = [];
  const pad = { l: 62, r: 20, t: 14, b: 34 }, SH = 78;

  const css = `
  #trades { position: fixed; inset: 0; z-index: 6; opacity: 0; transition: opacity .7s cubic-bezier(.2,.7,.2,1); pointer-events: none;
    color: #f3e9e9; font: 14px "Chakra Petch", "Segoe UI", system-ui, sans-serif; background: #030305; }
  #trades.on { opacity: 1; pointer-events: auto; }
  #trades .stars { position: absolute; inset: 0; width: 100%; height: 100%; }
  #trades .panel { position: absolute; inset: 16px; display: flex; flex-direction: column; background: rgba(6,14,24,.74); border: 1px solid rgba(127,214,255,.28);
    border-radius: 14px; backdrop-filter: blur(8px); box-shadow: 0 0 40px rgba(127,214,255,.08); padding: 14px 16px; }
  #trades header { display: flex; flex-wrap: wrap; gap: 8px 20px; align-items: baseline; justify-content: space-between; padding-right: 40px; }
  #trades h1 { margin: 0; font-size: 13px; letter-spacing: .28em; color: #7fd6ff; font-weight: 600; }
  #trades .stats { display: flex; gap: 18px; flex-wrap: wrap; }
  #trades .stat small { display: block; color: #8d7f84; font-size: 10px; letter-spacing: .14em; text-transform: uppercase; }
  #trades .stat b { font: 600 18px "JetBrains Mono", ui-monospace, Consolas, monospace; }
  #trades .neg { color: #ff5a5f; } #trades .pos { color: #35d49a; } #trades .warn { color: #ffd24a; }
  #trades .bar { display: flex; gap: 6px; margin: 10px 0 6px; flex-wrap: wrap; }
  #trades button { background: transparent; color: #8d7f84; border: 1px solid rgba(255,255,255,.12); border-radius: 8px; padding: 5px 11px; font: inherit; font-size: 12px; cursor: pointer; transition: .2s; }
  #trades button:hover { color: #f3e9e9; border-color: #7fd6ff; }
  #trades button.on { color: #7fd6ff; border-color: #7fd6ff; box-shadow: 0 0 10px rgba(127,214,255,.25); }
  #trades .x { position: absolute; top: 10px; right: 12px; font-size: 20px; line-height: 1; padding: 4px 10px; }
  #trades .leg { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
  #trades .chip { display: flex; align-items: center; gap: 7px; padding: 6px 11px; border-radius: 999px; color: #f3e9e9; min-height: 34px; }
  #trades .chip i { width: 11px; height: 11px; border-radius: 50%; background: var(--c); box-shadow: 0 0 8px var(--c); }
  #trades .chip.on { border-color: var(--c); box-shadow: 0 0 10px color-mix(in srgb, var(--c) 40%, transparent); }
  #trades .chip:not(.on) { opacity: .4; } #trades .chip:not(.on) i { box-shadow: none; }
  #trades .chip small { color: #8d7f84; font-size: 10px; } #trades .chip b { font: 600 12px "JetBrains Mono", monospace; }
  #trades .wrap { position: relative; flex: 1; min-height: 0; }
  #trades canvas.c { width: 100%; height: 100%; display: block; cursor: crosshair; touch-action: none; user-select: none; }
  #trades .tip { position: absolute; pointer-events: none; background: rgba(4,10,18,.92); border: 1px solid #7fd6ff; border-radius: 10px; padding: 9px 12px; font-size: 12px; line-height: 1.5; opacity: 0; transition: opacity .15s; min-width: 180px; box-shadow: 0 0 18px rgba(127,214,255,.25); }
  #trades .tip .m { color: #8d7f84; }
  #trades .empty { position: absolute; inset: 0; display: none; align-items: center; justify-content: center; color: #8d7f84; text-align: center; padding: 20px; }
  #trades footer { color: #8d7f84; font-size: 11px; margin-top: 6px; }
  .ui.trademode .stack, .ui.trademode .big, .ui.trademode .cap, .ui.trademode .chips, .ui.trademode ~ .np-dock { opacity: 0 !important; pointer-events: none !important; }`;

  function build() {
    if (R) return;
    const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
    R = document.createElement("div"); R.id = "trades";
    R.innerHTML = `<canvas class="stars"></canvas><div class="panel"><button class="x" type="button" aria-label="Close">&times;</button>
      <header><h1>TRADING · PROFIT OVER TIME</h1><div class="stats"><div class="stat"><small>P&amp;L shown</small><b data-s="1">–</b></div><div class="stat"><small>Balance</small><b data-s="2">–</b></div>
      <div class="stat"><small>Trades</small><b data-s="3">–</b></div><div class="stat"><small>Volatility</small><b data-s="6">–</b></div><div class="stat"><small>Win rate</small><b data-s="4">–</b></div></div></header>
      <div class="bar"><button data-r="fit" class="on">Fit trades</button><button data-r="day">Whole day</button><button data-r="hour">Last hour</button></div>
      <div class="leg"></div><div class="wrap"><canvas class="c"></canvas><div class="tip"></div><div class="empty">No trades saved yet. When your bot's reports arrive, they show up here.</div></div>
      <footer>Tap a name to show or hide its line. Drag to pan, pinch or scroll to zoom, tap a dot for details, double-tap to reset. Volatility = how far the price swung (high minus low, in points) around each trade; above the 15-pt line the bot treats the market as wild. Read-only.</footer></div>`;
    document.body.appendChild(R);
    c = R.querySelector("canvas.c"); x = c.getContext("2d"); tip = R.querySelector(".tip");
    R.querySelector(".x").addEventListener("click", () => close(true));
    R.querySelector(".bar").addEventListener("click", (e) => { const b = e.target.closest("button[data-r]"); if (!b) return;
      R.querySelectorAll("[data-r]").forEach(z => z.classList.toggle("on", z === b)); const r = b.dataset.r, T = allT(); if (!T.length) return;
      if (r === "fit") fit(); else if (r === "day") { const d = new Date(T[0].t); d.setHours(6, 30, 0, 0); setT(d.getTime(), d.getTime() + 9.5 * H); }
      else { const e2 = T[T.length - 1].t; setT(e2 - H * .8, e2 + H * .2); } });
    wirePointer(); addEventListener("resize", () => { if (open) resize(); });
  }

  // ---------------------------------------------------------------- data
  const vis = () => MK.filter(m => on.has(m.id)), allT = () => vis().flatMap(m => m.trades).sort((a, b) => a.t - b.t);
  const money = (v) => (v < 0 ? "-$" : "+$") + Math.abs(v).toFixed(2);
  const fmt = (t) => new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  function prep(d) {
    MK = (d.markets || []).filter(m => m.trades.length); balance = d.balance;
    MK.forEach(m => { let cum = 0; m.trades.forEach(t => { t.m = m; cum += t.pl; t.cum = cum; t.valid = 1; }); });
    on = new Set(MK.map(m => m.id));
  }
  function total() { let cu = 0; return allT().map(t => (cu += t.pl, { t: t.t, v: cu })); }

  // ---------------------------------------------------------------- drawing
  const X = (t) => pad.l + (t - view.a) / (view.b - view.a) * (W - pad.l - pad.r), inv = (px) => view.a + (px - pad.l) / (W - pad.l - pad.r) * (view.b - view.a);
  function fit() { const T = allT(); if (!T.length) return; const a = T[0].t, b = T[T.length - 1].t, sp = Math.max(b - a, 20 * 60e3); setT(a - sp * .18, b + sp * .18); }
  function setT(a, b) { tgt = { a, b }; if (reduce) { view = { ...tgt }; draw(); return; } if (!anim) anim = requestAnimationFrame(step); }
  function step() { view.a += (tgt.a - view.a) * .16; view.b += (tgt.b - view.b) * .16; draw();
    anim = (Math.abs(tgt.a - view.a) + Math.abs(tgt.b - view.b) > 500) ? requestAnimationFrame(step) : 0; if (!anim) { view = { ...tgt }; draw(); } }
  function resize() { dpr = devicePixelRatio || 1; const r = c.getBoundingClientRect(); W = r.width; Hh = r.height; c.width = W * dpr; c.height = Hh * dpr; x.setTransform(dpr, 0, 0, dpr, 0, 0); draw(); }
  function curve(pp, mv) { const n = pp.length; if (mv) x.moveTo(pp[0][0], pp[0][1]); if (n < 2) return; const d = [], m = [];
    for (let i = 0; i < n - 1; i++) d[i] = (pp[i + 1][1] - pp[i][1]) / ((pp[i + 1][0] - pp[i][0]) || 1e-6);
    m[0] = d[0]; m[n - 1] = d[n - 2]; for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2;
    for (let i = 0; i < n - 1; i++) { if (d[i] === 0) { m[i] = m[i + 1] = 0; } else { const a = m[i] / d[i], b = m[i + 1] / d[i], s = a * a + b * b; if (s > 9) { const t = 3 / Math.sqrt(s); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i]; } } }
    for (let i = 0; i < n - 1; i++) { const dx = (pp[i + 1][0] - pp[i][0]) / 3; x.bezierCurveTo(pp[i][0] + dx, pp[i][1] + m[i] * dx, pp[i + 1][0] - dx, pp[i + 1][1] - m[i + 1] * dx, pp[i + 1][0], pp[i + 1][1]); } }
  const niceStep = (r) => { const p = 10 ** Math.floor(Math.log10(r)), n = r / p; return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * p; };
  const timeStep = (sp) => { const o = [60e3, 2 * 60e3, 5 * 60e3, 10 * 60e3, 15 * 60e3, 30 * 60e3, H, 2 * H, 4 * H]; return o.find(s => sp / s <= Math.max(3, W / 95)) || o[o.length - 1]; };
  function geo() { const V = vis(), tot = showTotal ? total() : []; let lo = 0, hi = 0;
    V.forEach(m => m.trades.forEach(t => { if (t.t >= view.a - H && t.t <= view.b + H) { lo = Math.min(lo, t.cum); hi = Math.max(hi, t.cum); } }));
    tot.forEach(p => { lo = Math.min(lo, p.v); hi = Math.max(hi, p.v); }); const m = Math.max((hi - lo) * .2, 8); return { V, tot, lo: lo - m, hi: hi + m }; }
  const MR = 28.6;
  function pos(t) { const { lo, hi } = geo(), sb = Hh - pad.b; return { px: X(t.t), py: pad.t + (hi - t.cum) / (hi - lo) * (Hh - pad.t - pad.b - SH - 16), vy: t.rng == null ? 1e9 : sb - t.rng / MR * (SH - 16) }; }
  function draw() {
    if (!x || !W) return; x.clearRect(0, 0, W, Hh); if (!MK.length) return;
    const { V, tot, lo, hi } = geo(), Y = (v) => pad.t + (hi - v) / (hi - lo) * (Hh - pad.t - pad.b - SH - 16), sb = Hh - pad.b, st = sb - SH, yS = (r) => sb - r / MR * (SH - 16);
    x.font = "11px 'JetBrains Mono', monospace"; x.fillStyle = "#8d7f84"; x.strokeStyle = "rgba(255,255,255,.06)"; x.lineWidth = 1;
    const vs = niceStep((hi - lo) / 5); for (let v = Math.ceil(lo / vs) * vs; v <= hi; v += vs) { const y = Y(v); x.beginPath(); x.moveTo(pad.l, y); x.lineTo(W - pad.r, y); x.stroke(); x.textAlign = "right"; x.fillText((v < 0 ? "-$" : "$") + Math.abs(v).toFixed(v % 1 ? 2 : 0), pad.l - 8, y + 4); }
    const ts = timeStep(view.b - view.a); x.textAlign = "center"; for (let t = Math.ceil(view.a / ts) * ts; t <= view.b; t += ts) { const px = X(t); x.beginPath(); x.moveTo(px, pad.t); x.lineTo(px, sb); x.stroke(); x.fillText(fmt(t), px, Hh - pad.b + 18); }
    x.strokeStyle = "rgba(127,214,255,.45)"; x.setLineDash([5, 5]); x.beginPath(); x.moveTo(pad.l, Y(0)); x.lineTo(W - pad.r, Y(0)); x.stroke(); x.setLineDash([]);
    x.save(); x.beginPath(); x.rect(pad.l, 0, W - pad.l - pad.r, Hh); x.clip();
    const single = V.length === 1, small = V.some(m => m.trades.length > 25);
    V.forEach(m => { const T = m.trades, S2 = [[X(T[0].t - 5 * 60e3), Y(0)]]; T.forEach(t => S2.push([X(t.t), Y(t.cum)])); S2.push([Math.max(X(view.b), S2[S2.length - 1][0]), Y(T[T.length - 1].cum)]);
      if (single) { const g = x.createLinearGradient(0, Y(0), 0, Y(T[T.length - 1].cum >= 0 ? hi : lo)); g.addColorStop(0, m.color + "55"); g.addColorStop(1, m.color + "00");
        x.beginPath(); x.moveTo(S2[0][0], Y(0)); x.lineTo(S2[0][0], S2[0][1]); curve(S2, false); x.lineTo(S2[S2.length - 1][0], Y(0)); x.closePath(); x.fillStyle = g; x.fill(); }
      x.shadowColor = m.color; x.shadowBlur = 12; x.strokeStyle = m.color; x.lineWidth = 2.3; x.lineJoin = "round"; x.beginPath(); curve(S2, true); x.stroke(); x.shadowBlur = 0; });
    if (showTotal && tot.length) { const S2 = [[X(tot[0].t - 5 * 60e3), Y(0)]]; tot.forEach(p => S2.push([X(p.t), Y(p.v)])); S2.push([Math.max(X(view.b), S2[S2.length - 1][0]), Y(tot[tot.length - 1].v)]);
      x.strokeStyle = "#fff"; x.lineWidth = 1.6; x.setLineDash([7, 5]); x.beginPath(); curve(S2, true); x.stroke(); x.setLineDash([]); }
    V.forEach(m => m.trades.forEach(tr => { const px = X(tr.t), py = Y(tr.cum), h = hover === tr; x.fillStyle = m.color; x.shadowColor = m.color; x.shadowBlur = h ? 22 : 8; x.beginPath(); x.arc(px, py, (small ? 2.5 : 4.5) + (h ? 3 : 0), 0, 7); x.fill(); x.shadowBlur = 0;
      if (!small && single) { x.fillStyle = "#f3e9e9"; x.textAlign = "center"; x.fillText(tr.side + (tr.pl ? " " + money(tr.pl) : ""), px, py - 14); } }));
    x.fillStyle = "rgba(255,255,255,.03)"; x.fillRect(pad.l, st, W - pad.l - pad.r, SH);
    V.forEach(m => { const rt = m.trades.filter(t => t.rng != null), P = rt.map(t => [X(t.t), yS(t.rng)]);
      if (P.length > 1) { const vv = [[P[0][0] - 20, P[0][1]], ...P, [P[P.length - 1][0] + 20, P[P.length - 1][1]]];
        if (single) { const gv = x.createLinearGradient(0, st, 0, sb); gv.addColorStop(0, m.color + "59"); gv.addColorStop(1, m.color + "0a"); x.beginPath(); x.moveTo(vv[0][0], sb); x.lineTo(vv[0][0], vv[0][1]); curve(vv, false); x.lineTo(vv[vv.length - 1][0], sb); x.closePath(); x.fillStyle = gv; x.fill(); }
        x.strokeStyle = m.color; x.lineWidth = 1.7; x.globalAlpha = .9; x.beginPath(); curve(vv, true); x.stroke(); x.globalAlpha = 1; }
      rt.forEach(tr => { const px = X(tr.t), py = yS(tr.rng), h = hover === tr; x.fillStyle = m.color; x.beginPath(); x.arc(px, py, (small ? 2 : 3.4) + (h ? 2 : 0), 0, 7); x.fill();
        if (tr.rng >= LIM) { x.strokeStyle = "#ffd24a"; x.lineWidth = 1.2; x.beginPath(); x.arc(px, py, small ? 4 : 6.5, 0, 7); x.stroke(); }
        if (!small && single) { x.fillStyle = "#f3e9e9"; x.textAlign = "center"; x.fillText(tr.rng.toFixed(2), px, py - 10); } }); });
    x.strokeStyle = "#ffd24a"; x.lineWidth = 1.2; x.setLineDash([6, 4]); x.beginPath(); x.moveTo(pad.l, yS(LIM)); x.lineTo(W - pad.r, yS(LIM)); x.stroke(); x.setLineDash([]);
    x.restore(); x.fillStyle = "#ffd24a"; x.textAlign = "right"; x.fillText(LIM + " pts", pad.l - 8, yS(LIM) + 4); x.fillStyle = "#8d7f84"; x.textAlign = "left"; x.fillText(W > 560 ? "MARKET VOLATILITY · price range (pts)" : "VOLATILITY (pts)", pad.l + 6, st + 13);
    if (W > 560) { x.fillStyle = "#ffd24a"; x.textAlign = "right"; x.fillText("above line = wild market", W - pad.r - 6, st + 13); } x.fillStyle = "#8d7f84"; x.fillText("0", pad.l - 8, sb + 4);
  }
  function legend() { const L = R.querySelector(".leg"); L.innerHTML = "";
    MK.forEach(m => { const b = document.createElement("button"); b.className = "chip" + (on.has(m.id) ? " on" : ""); b.style.setProperty("--c", m.color);
      const p = m.trades.reduce((s, t) => s + t.pl, 0); b.innerHTML = `<i></i>${m.name} <b class="${p < 0 ? "neg" : "pos"}">${money(p)}</b>`;
      b.onclick = () => { on.has(m.id) ? on.delete(m.id) : on.add(m.id); if (!on.size) on.add(m.id); legend(); stats(); fit(); }; L.appendChild(b); });
    if (MK.length < 2) return; const t = document.createElement("button"); t.className = "chip" + (showTotal ? " on" : ""); t.style.setProperty("--c", "#fff"); t.innerHTML = "<i></i>Combined total";
    t.onclick = () => { showTotal = !showTotal; legend(); draw(); }; L.appendChild(t); }
  function stats() { const T = allT(); let cum = 0, w = 0, cl = 0; T.forEach(t => { cum += t.pl; if (t.pl) { cl++; if (t.pl > 0) w++; } });
    const set = (i, t, k) => { const e = R.querySelector(`[data-s="${i}"]`); e.textContent = t; e.className = k || ""; };
    set(1, money(cum), cum < 0 ? "neg" : "pos"); set(2, balance == null ? "–" : "$" + balance.toFixed(2)); set(3, T.length);
    const lr = vis().map(m => [...m.trades].reverse().find(t => t.rng != null)).filter(Boolean).map(t => t.rng);
    if (lr.length) { const mx = Math.max(...lr); set(6, mx.toFixed(1) + " pts " + (mx >= LIM ? "HIGH" : "CALM"), mx >= LIM ? "warn" : "pos"); } else set(6, "–");
    set(4, cl ? Math.round(w / cl * 100) + "%" : "–"); }

  // ---------------------------------------------------------------- mouse and touch
  function showTip(mx, my, touch) { let best = null, bd = touch ? 44 : 30;
    vis().forEach(m => m.trades.forEach(tr => { const q = pos(tr), d = Math.min(Math.hypot(q.px - mx, q.py - my), Math.hypot(q.px - mx, q.vy - my)); if (d < bd) { bd = d; best = tr; } }));
    hover = best; draw();
    if (!best) { tip.style.opacity = 0; return; }
    const m = best.m, cl = best.pl < 0 ? "neg" : best.pl > 0 ? "pos" : "", rg = best.rng == null ? "" : `<br>Market range: <b class="${best.rng >= LIM ? "warn" : "pos"}">${best.rng.toFixed(2)} pts ${best.rng >= LIM ? "(wild)" : "(calm)"}</b>`;
    tip.innerHTML = `<b style="color:${m.color}">${m.name} · ${best.side}</b><br><span class=m>${fmt(best.t)}${best.price != null ? " @ " + best.price.toFixed(2) : ""}</span><br>Result: <b class="${cl}">${best.pl ? money(best.pl) + (best.pts != null ? " (" + best.pts + " pts)" : "") : "open"}</b><br><span class=m>${m.name} running P&amp;L: ${money(best.cum)}</span>${rg}<br><span class=m>${m.bot}</span>`;
    tip.style.left = Math.max(4, Math.min(mx + 16, W - 200)) + "px"; tip.style.top = Math.max(my - 120, 4) + "px"; tip.style.opacity = 1; }
  function wirePointer() { const ptrs = new Map(); let pinch = 0, moved = 0, touchy = false, lastTap = 0;
    c.addEventListener("pointerdown", (e) => { e.stopPropagation(); c.setPointerCapture(e.pointerId); touchy = e.pointerType !== "mouse"; const r = c.getBoundingClientRect(); ptrs.set(e.pointerId, { x: e.clientX - r.left, y: e.clientY - r.top }); moved = 0;
      if (ptrs.size === 2) { const v = [...ptrs.values()]; pinch = Math.abs(v[0].x - v[1].x); } });
    c.addEventListener("pointermove", (e) => { const r = c.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, p = ptrs.get(e.pointerId);
      if (!p) { if (e.pointerType === "mouse") showTip(mx, my, false); return; }
      if (ptrs.size === 2) { p.x = mx; p.y = my; const v = [...ptrs.values()], d = Math.abs(v[0].x - v[1].x), mid = (v[0].x + v[1].x) / 2;
        if (pinch > 20 && d > 20) { const f = pinch / d, at = inv(mid); view = { a: at - (at - view.a) * f, b: at + (view.b - at) * f }; tgt = { ...view }; draw(); } pinch = d; moved = 9; return; }
      const dx = p.x - mx; moved += Math.abs(dx) + Math.abs(p.y - my);
      if (moved > 6) { const dt = dx / (W - pad.l - pad.r) * (view.b - view.a); view = { a: view.a + dt, b: view.b + dt }; tgt = { ...view }; tip.style.opacity = 0; draw(); } p.x = mx; p.y = my; });
    const up = (e) => { const r = c.getBoundingClientRect(); ptrs.delete(e.pointerId);
      if (e.type === "pointerup" && moved <= 6 && touchy) { if (e.timeStamp - lastTap < 300) fit(); else showTip(e.clientX - r.left, e.clientY - r.top, true); lastTap = e.timeStamp; } pinch = 0; };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    c.addEventListener("mouseleave", () => { if (!touchy) { hover = null; tip.style.opacity = 0; draw(); } });
    c.addEventListener("wheel", (e) => { e.preventDefault(); const mx = e.clientX - c.getBoundingClientRect().left, f = e.deltaY > 0 ? 1.25 : .8, at = inv(mx); setT(at - (at - tgt.a) * f, at + (tgt.b - at) * f); }, { passive: false });
    c.addEventListener("dblclick", fit);
    R.addEventListener("pointerdown", (e) => e.stopPropagation()); R.addEventListener("pointerup", (e) => e.stopPropagation()); }

  // ---------------------------------------------------------------- stars (same drifting dust as the galaxy)
  function stars() { const s = R.querySelector("canvas.stars"), sx = s.getContext("2d"); s.width = innerWidth; s.height = innerHeight;
    S = Array.from({ length: 140 }, () => ({ x: Math.random() * s.width, y: Math.random() * s.height, r: Math.random() * 1.2 + .2, p: Math.random() * 6 }));
    const f = (t) => { if (!open) { starsRaf = 0; return; } sx.clearRect(0, 0, s.width, s.height);
      S.forEach(a => { sx.globalAlpha = .35 + .35 * Math.sin(t / 1800 + a.p); sx.fillStyle = "#cfe8ff"; sx.beginPath(); sx.arc(a.x, a.y, a.r, 0, 7); sx.fill(); }); starsRaf = requestAnimationFrame(f); };
    if (!starsRaf) starsRaf = requestAnimationFrame(f); }

  // ---------------------------------------------------------------- open / close / voice
  async function say(text) { const hud = window.__hud, run = hud.newRun(); await hud.speak(text, () => {}, run); if (run === hud.run) hud.done(); }
  async function openTrades(quiet) {
    if (open && !closing) return; build();
    if (window.__brain && window.__brain.isOpen) { window.__brain.close(); await new Promise(r => setTimeout(r, 760)); }
    let d; try { d = await window.__hud.api("/hud/api/trades"); } catch { d = { markets: [] }; }
    prep(d); open = true; closing = false; window.__brainOpen = true; document.querySelector(".ui")?.classList.add("trademode");
    R.classList.add("on"); R.querySelector(".empty").style.display = MK.length ? "none" : "flex";
    stars(); resize(); legend(); stats(); const T = allT(); if (T.length) { view = { a: T[0].t - 5 * 60e3, b: T[T.length - 1].t + 5 * 60e3 }; fit(); }
    if (quiet) return;
    if (!MK.length) { await say("You don't have any trades saved yet. When your bot's reports arrive, they'll show up here."); return; }
    const n = T.length, tot = T.reduce((s, t) => s + t.pl, 0), mk = MK.map(m => m.name).join(" and ");
    await say(`Here are your trades. ${n} trade${n === 1 ? "" : "s"} on ${mk}, ${tot < 0 ? "down" : "up"} ${Math.abs(tot).toFixed(2)} dollars in total.`);
  }
  function close(silent) { if (!open || closing) return; closing = true; if (window.__hud) { window.__hud.newRun(); window.__hud.done(); }
    R.classList.remove("on"); window.__brainOpen = false; document.querySelector(".ui")?.classList.remove("trademode");
    setTimeout(() => { if (closing) { open = false; closing = false; } }, reduce ? 0 : 720); if (!silent) say("Closed."); }
  async function handle(q) { q = String(q || "").trim(); if (!q) return false;
    if (open && !closing) { if (GALAXY.test(q) && /\b(show|open|pull up|bring up|take me|go to)\b/i.test(q)) { close(true); await new Promise(r => setTimeout(r, 720)); return false; }
      if (CLOSE.test(q)) { close(false); return true; } return false; }
    if (OPEN.test(q) && !/\b(brain|galaxy|notes?|mail|email|calendar|weather|homework|playlist|music|spotify)\b/i.test(q)) { await openTrades(false); return true; }
    return false; }
  window.__trades = { handle, open: () => openTrades(false), close: () => close(true), get isOpen() { return open; }, _open: OPEN, _close: CLOSE };
})();
