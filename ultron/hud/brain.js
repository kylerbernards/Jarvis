/* "Show me my brain": Kyler's Obsidian notes as a living graph that takes over the screen.
   Approved mockup: https://claude.ai/artifact/HW4qDAMoYsKMcdh7wPRKue (Kyler 2026-12-01).
   Voice: "show me my brain", "show me MATH 241", "read me chain rule", "zoom in/out", "go back",
   "show me everything", "stop", "close it". Mouse/touch: drag to move, wheel/pinch to zoom, tap a dot.
   app.html calls window.__brain.handle(question) before its own answers and gives us window.__hud. */
(() => {
  "use strict";
  const D3 = "https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js";
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const OPEN = /\b(show|open|pull up|bring up|display|let me see|take me to|go to|launch|load|fire up|boot up|give me|view|look at|access|enter|jump to|switch to|take me|put up)\b[^.?!]*\b(brain|(?:galaxy|galaxies|galaxie)|universe|cosmos|constellations?|star ?map|stars|space view|black hole|neural map|mind ?map|knowledge graph|notes? (graph|map|web)|graph of my notes|obsidian graph)\b|^\W*(?:(?:ok(?:ay)?|hey|please|ultron|jarvis|now|and)\W+)*(?:my |the )?(?:(?:galaxy|galaxies|galaxie)|brain view|star ?map|constellations?)\b[^.?!]{0,25}[.?!]*$/i;
  const CLOSE = /\b(close( it| that| this| the brain| my brain)?|exit|hide (it|this|that|the brain|my brain)|leave|that'?s (all|enough)|i'?m (done|good)|go home|back to (normal|home|the interface))\b/i;
  const BACK = /^(ok(ay)?,? )?(go )?back\b|\bprevious( one)?\b|\bgo back\b/i;
  const ZIN = /\bzoom(ed)? in\b|\b(closer|bigger)\b/i, ZOUT = /\bzoom(ed)? out\b|\b(further|farther|smaller)\b/i;
  const ALL = /\b(everything|whole (thing|brain|galaxy)|all (of )?(it|them|my notes)|overview|full view|reset( the view)?|re-?center)\b/i;
  const WEEK = /\b(this week|my week|the week( ahead)?|week ahead|timeline|next (few )?days|coming days)\b/i;
  const DAYQ = /\b(today|tomorrow|(?:on )?(sunday|monday|tuesday|wednesday|thursday|friday|saturday))\b/i;
  const STOP = /^(ok(ay)?,? )?(stop|stop (reading|talking)|quiet|enough|skip( it)?)\b/i;
  const PICK = /^(?:.*?\b)?(?:show me|go to|focus on|open|read(?: me)?|pull up|bring up|what'?s in|what is in|what does|tell me about|zoom (?:in )?(?:on|to)|take me to|find|look at)\s+(?:my |the |a )?(.+?)(?:\s+(?:notes?|folder|class|say|says))?[.?!]*$/i;

  let G = null, open = false, sim = null, focus = null, hover = null, history = [], els = null, lastFrame = 0, raf = 0, opened = 0;
  let W = 0, H = 0, dpr = 1, closing = false;

  // ---------------------------------------------------------------- look
  const css = `
  #brain { position: fixed; inset: 0; z-index: 6; opacity: 0; transition: opacity .7s cubic-bezier(.2,.7,.2,1); pointer-events: none; }
  #brain.on { opacity: 1; pointer-events: auto; }
  #brain canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; cursor: grab; touch-action: none; }
  #brain canvas:active { cursor: grabbing; }
  #brain canvas.gl { pointer-events: none; cursor: default; }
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
    root.innerHTML = `<canvas class="gl"></canvas><canvas class="main"></canvas><div class="bt">Galaxy<br><span class="ct"></span><br><i class="md">Overview</i></div><aside class="bn" aria-live="polite"></aside><section class="tl" aria-label="This week"></section><div class="th">"Show me this week" · "Show me Thursday" · "What's due tomorrow" · "Back to the map"</div>`;
    document.body.appendChild(root);
    els = { root, gl: root.querySelector("canvas.gl"), canvas: root.querySelector("canvas.main"), ctx: root.querySelector("canvas.main").getContext("2d"),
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

  // ---------------------------------------------------------------- the galaxy (3D, drawn every frame)
  // Light is bent around the black hole by a WebGL ray-tracer (see FS); the stars, links and labels are drawn on top.
  const ease = (rate, dt) => reduce ? 1 : 1 - Math.pow(1 - rate, dt / 16.67);
  const V = { yaw: 0.6, pitch: 0.2, zoom: 1.15, fx: 0, fy: 0, fz: 0 }, T = { yaw: 0.6, pitch: 0.2, zoom: 1.15, fx: 0, fy: 0, fz: 0 };
  let fOff = null, mom = 0, momP = 0, spin = 0.0016, Qs = 1, ema = 16.7, slowFor = 0, cool = 0, rmax = 300, DUST = [], GLOW = [], SS = [], nextSS = 0, sprites = {};
  const wrapNear = (v, ref) => ref + 6.2832 * Math.round((v - ref) / 6.2832);
  const hashf = (s) => { let h = 2166136261; for (const c of String(s)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return ((h >>> 0) % 10000) / 10000; };
  let rs = 11; const rnd = () => (rs = (rs * 16807) % 2147483647) / 2147483647;
  const BHR = 20;   // black hole radius, in world units
  function proj(x, y, z) {
    x -= V.fx; y -= V.fy; z -= V.fz;
    const cy = Math.cos(V.yaw), sy = Math.sin(V.yaw), cp = Math.cos(V.pitch), sp = Math.sin(V.pitch);
    const x1 = x * cy - z * sy, z1 = x * sy + z * cy, y1 = y * cp - z1 * sp, z2 = y * sp + z1 * cp;
    const f = 900 / (900 + z2 * 0.9 + 380 / V.zoom), k = V.zoom * f * Math.min(W, H) / 820;
    return { X: W / 2 + x1 * k * 1.25, Y: H / 2 + y1 * k * 1.25, d: z2, k };
  }
  // turn the settled 2D map into a galaxy: nodes keep their neighbours but sit in a disc around the hole
  function layout() {
    rmax = 200;
    const rs2 = G.nodes.map(n => Math.hypot(n.x, n.y)).sort((a, b) => a - b), r97 = rs2[Math.floor(rs2.length * 0.97)] || 1, sc = Math.min(1.1, 380 / Math.max(1, r97));   // keep the galaxy a sensible size however spread the map is
    for (const n of G.nodes) { const r = Math.hypot(n.x, n.y) * sc, a = Math.atan2(n.y, n.x), rr = 140 + r * 1.2;
      n.X = Math.cos(a) * rr; n.Z = Math.sin(a) * rr; n.Y = (hashf(n.id) - 0.5) * (30 + r * 0.06); rmax = Math.max(rmax, rr); }
    tradingSystem();
    rs = 11; DUST = []; GLOW = [];
    const cols = ["#ffffff", "#cfe0ff", "#a9c4ff", "#ffe2c4", "#ffc79a", "#ff9f80"], arms = 4, ext = rmax * 1.25;
    for (let i = 0; i < 1800; i++) { const r = 60 + Math.pow(rnd(), 0.75) * ext, a = (i % arms) * Math.PI * 2 / arms + r * 0.0105 + (rnd() - 0.5) * (0.5 + r * 0.0016);
      DUST.push({ x: Math.cos(a) * r, z: Math.sin(a) * r, y: (rnd() - 0.5) * (24 + r * 0.07), b: 0.2 + rnd() * 0.7, s: rnd() < 0.06 ? 2.2 : 1.2, c: cols[Math.floor(Math.pow(rnd(), 1.4) * cols.length)] }); }
    for (let i = 0; i < 60; i++) { const r = 70 + rnd() * ext, a = (i % arms) * Math.PI * 2 / arms + r * 0.0105 + (rnd() - 0.5) * 0.35;
      GLOW.push({ x: Math.cos(a) * r, y: (rnd() - 0.5) * 20, z: Math.sin(a) * r, r: 30 + rnd() * 45, c: i % 3 ? "blue" : "warm" }); }
  }
  // The Trading solar system (approved mockup): "Trading" is the sun, each bot orbits it as a planet, each trade orbits its bot as a moon.
  // Positions are worked out every frame (orbitTick); this only sets the sun's place and each body's orbit.
  function tradingSystem() {
    const sun = G.byId.get("trading:"); if (!sun) return;
    const a = -0.95, rr = Math.max(150, rmax * 0.55);
    sun.X = Math.cos(a) * rr; sun.Z = Math.sin(a) * rr; sun.Y = 8; sun.sun = true; sun.orb = null;
    const bots = G.links.filter(l => l.source === sun).map(l => l.target);
    bots.forEach((b, i) => {
      b.orb = { parent: sun, r: 46 + i * 34, ph: hashf(b.id) * 6.283, sp: 0.22 / (1 + i * 0.5), tilt: 0.18 }; b.planet = true;
      G.links.filter(l => l.source === b).map(l => l.target).forEach((m, j) => {
        m.orb = { parent: b, r: 13 + (j % 6) * 3.2 + Math.floor(j / 6) * 2, ph: hashf(m.id) * 6.283, sp: 0.9 / (1 + (j % 5) * 0.25), tilt: 0.5 }; m.moon = true; });
    });
    orbitTick(0);
  }
  function orbitTick(now) {
    const t = reduce ? 0 : now / 1000;
    const place = (n) => { if (!n.orb) return; const o = n.orb; place(o.parent);
      const a = o.ph + t * o.sp; n.X = o.parent.X + Math.cos(a) * o.r; n.Z = o.parent.Z + Math.sin(a) * o.r; n.Y = o.parent.Y + Math.sin(a) * o.r * o.tilt; };
    for (const n of G.nodes) if (n.orb) place(n);
  }
  // the orbit rings, drawn as thin loops round their parent
  function drawOrbits(ctx, g2) {
    ctx.lineWidth = 0.8;
    for (const n of G.nodes) { if (!n.orb) continue; const o = n.orb, pr = o.parent; let first = true;
      ctx.globalAlpha = g2 * (n.planet ? 0.34 : 0.2); ctx.strokeStyle = n.planet ? "#8fb4ff" : "#9fb0c8"; ctx.beginPath();
      for (let i = 0; i <= 48; i++) { const a = i / 48 * 6.283, q = proj((pr.X + Math.cos(a) * o.r) * g2, (pr.Y + Math.sin(a) * o.r * o.tilt) * g2, (pr.Z + Math.sin(a) * o.r) * g2);
        if (first) { ctx.moveTo(q.X, q.Y); first = false; } else ctx.lineTo(q.X, q.Y); }
      ctx.stroke(); }
    ctx.globalAlpha = 1;
  }
  function sprite(color) {
    if (sprites[color]) return sprites[color];
    const c = document.createElement("canvas"); c.width = c.height = 64; const x = c.getContext("2d"), g = x.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, color); g.addColorStop(0.3, color + "88"); g.addColorStop(1, color + "00"); x.fillStyle = g; x.fillRect(0, 0, 64, 64);
    return (sprites[color] = c);
  }
  // ---- the black hole: every pixel's ray is traced around a Schwarzschild hole (the Interstellar look)
  const VS = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";
  const FS = `precision highp float;uniform vec2 res,ctr;uniform float time,focal;uniform vec3 cp,cr,cu,cf;
float hash(vec3 p){p=fract(p*.3183099+.1);p*=17.;return fract(p.x*p.y*p.z*(p.x+p.y+p.z));}
float noise(vec3 x){vec3 i=floor(x),f=fract(x);f=f*f*(3.-2.*f);return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z);}
float fbm(vec3 p){float a=.5,s=0.;for(int i=0;i<7;i++){s+=a*noise(p);p*=2.03;a*=.5;}return s;}
vec3 stars(vec3 d){vec3 col=vec3(0.);
 for(int l=0;l<4;l++){float sc=90.+float(l)*110.;vec3 q=d*sc;vec3 id=floor(q);float h=hash(id+float(l)*13.7);
  if(h>.91){vec3 c=fract(q)-.5;float r=length(c);float m=smoothstep(.2,.0,r)*(h-.91)*18.;vec3 tint=mix(vec3(.65,.78,1.),vec3(1.,.8,.6),hash(id+7.));col+=tint*m*(1.1-float(l)*.25);}}
 float band=exp(-pow(d.y*3.+.2*sin(d.x*3.),2.));col+=vec3(.6,.42,.34)*band*(.03+.14*fbm(d*5.))+vec3(.2,.26,.5)*band*.04*fbm(d*13.);
 return col;}
void main(){vec2 p=gl_FragCoord.xy-ctr;vec3 rd=normalize(cf*focal+cr*p.x+cu*p.y);vec3 pos=cp,vel=rd;
 vec3 hh=cross(pos,vel);float h2=dot(hh,hh);vec3 col=vec3(0.);float trans=1.;bool hit=false;float minr=99.;
 for(int i=0;i<230;i++){float r=length(pos);minr=min(minr,r);float dt=clamp(.09*(r-.85),.025,1.6);
  vec3 acc=-1.5*h2*pos/pow(r,5.);vel=normalize(vel+acc*dt);vec3 np=pos+vel*dt;
  if(pos.y*np.y<0.){float t=pos.y/(pos.y-np.y);vec3 ip=mix(pos,np,t);float rr=length(ip.xz);
   if(rr>2.9&&rr<15.){float ang=atan(ip.z,ip.x);float om=1.9*pow(rr,-1.5);vec2 dir=vec2(cos(ang-time*om),sin(ang-time*om));
    float a2=ang-time*om-2.4*log(rr);vec2 dp=vec2(cos(a2),sin(a2));
    float n=0.;float ww[5];ww[0]=.3;ww[1]=.26;ww[2]=.22;ww[3]=.14;ww[4]=.08;float ff[5];ff[0]=1.;ff[1]=2.3;ff[2]=5.;ff[3]=12.;ff[4]=30.;
    for(int k=0;k<5;k++){n+=ww[k]*fbm(vec3(dp*rr*ff[k]*.42+float(k)*3.1,rr*ff[k]*.95));}
    float rings=.92+.08*noise(vec3(rr*40.,2.,5.));float spiral=.95+.45*sin(ang*2.-time*om*2.-2.4*log(rr)*2.+rr*.6)+.2*sin(ang*3.+rr*1.1-time*om*3.);
    float dens=clamp((n-.3)*3.4*rings*spiral+.1,0.,1.);float hot=pow(noise(vec3(rr*5.,dp*7.)),6.)*6.;
    float tmp=pow(3./rr,.7);vec3 v=vec3(-ip.z,0.,ip.x)/rr*min(.6,sqrt(.5/(rr-.8)));
    float g=sqrt(1.-dot(v,v))/(1.+dot(v,vel));g*=sqrt(max(.08,1.-1./rr));
    float T=tmp*g;float I=pow(max(g,.05),3.2)*(.55+1.4*tmp+hot)*dens;
    vec3 c=mix(vec3(.9,.18,.03),vec3(1.,.72,.38),clamp((T-.35)*1.4,0.,1.));c=mix(c,vec3(1.,.95,.85),clamp((T-.7)*1.6,0.,1.));
    float al=clamp(dens*1.0,0.,1.)*smoothstep(2.9,3.15,rr)*smoothstep(15.,11.,rr);col+=trans*c*I*al*4.2;trans*=1.-al*.7;}}
  if(length(np)<1.){hit=true;break;}pos=np;if(trans<.02)break;if(r>70.&&dot(pos,vel)>0.)break;}
 if(!hit&&trans>.02)col+=trans*stars(normalize(vel));
 col+=vec3(1.,.62,.36)*.22*exp(-pow((minr-1.55)*2.6,2.))*(hit?0.:1.);
 col+=vec3(1.,.9,.75)*.5*exp(-pow((minr-1.5)*14.,2.))*(hit?0.:1.);
 col=1.-exp(-col*1.1);col=pow(col,vec3(.9));gl_FragColor=vec4(col,1.);}`;
  let GLC = null, glp = null; const glU = {};
  function initGL() {
    if (glp || GLC === false) return;
    GLC = els.gl.getContext("webgl", { antialias: false, alpha: false }) || false; if (!GLC) return;
    const sh = (t, src) => { const o = GLC.createShader(t); GLC.shaderSource(o, src); GLC.compileShader(o); return o; };
    glp = GLC.createProgram(); GLC.attachShader(glp, sh(GLC.VERTEX_SHADER, VS)); GLC.attachShader(glp, sh(GLC.FRAGMENT_SHADER, FS)); GLC.linkProgram(glp);
    if (!GLC.getProgramParameter(glp, GLC.LINK_STATUS)) { glp = null; GLC = false; return; }   // no WebGL shader support: the 2D galaxy still works
    GLC.useProgram(glp); const b = GLC.createBuffer(); GLC.bindBuffer(GLC.ARRAY_BUFFER, b);
    GLC.bufferData(GLC.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), GLC.STATIC_DRAW);
    const a = GLC.getAttribLocation(glp, "a"); GLC.enableVertexAttribArray(a); GLC.vertexAttribPointer(a, 2, GLC.FLOAT, false, 0, 0);
    for (const n of ["res", "ctr", "time", "focal", "cp", "cr", "cu", "cf"]) glU[n] = GLC.getUniformLocation(glp, n);
    Qs = Math.min(2, devicePixelRatio || 1);
  }
  function renderBH(c0, R, now) {
    if (!glp) return;
    const q = Qs, w = Math.round(W * q), h = Math.round(H * q);
    if (els.gl.width !== w || els.gl.height !== h) { els.gl.width = w; els.gl.height = h; GLC.viewport(0, 0, w, h); }
    const cy = Math.cos(V.yaw), sy = Math.sin(V.yaw), cp = Math.cos(V.pitch), sp = Math.sin(V.pitch);
    const f = [sy * cp, sp, cy * cp], r = [cy, 0, -sy], u = [sy * sp, -cp, cy * sp], D = 40, spx = R / 2.6 * q;
    GLC.uniform2f(glU.res, w, h); GLC.uniform2f(glU.ctr, c0.X * q, (H - c0.Y) * q); GLC.uniform1f(glU.time, now * 0.0009); GLC.uniform1f(glU.focal, D * spx);
    GLC.uniform3f(glU.cp, -f[0] * D, -f[1] * D, -f[2] * D); GLC.uniform3f(glU.cr, r[0], r[1], r[2]); GLC.uniform3f(glU.cu, u[0], u[1], u[2]); GLC.uniform3f(glU.cf, f[0], f[1], f[2]);
    GLC.drawArrays(GLC.TRIANGLE_STRIP, 0, 4);
  }
  function shootingStars(ctx, now) {
    if (now > nextSS) { if (nextSS) { const a = rnd() * 6.283, r = 60 + rnd() * rmax, d = rnd() * 6.283, e = (rnd() - 0.5) * 0.5, sp = 260 + rnd() * 220;
        SS.push({ x: Math.cos(a) * r, y: (rnd() - 0.5) * 60, z: Math.sin(a) * r, dx: Math.cos(d) * Math.cos(e) * sp, dy: Math.sin(e) * sp * 0.4, dz: Math.sin(d) * Math.cos(e) * sp, t0: now, life: 900 + rnd() * 700 }); }
      nextSS = now + 9000 + Math.random() * 16000; }
    for (let i = SS.length - 1; i >= 0; i--) { const q = SS[i], u = (now - q.t0) / q.life; if (u > 1) { SS.splice(i, 1); continue; }
      const sec = (now - q.t0) / 1000, hx = q.x + q.dx * sec, hy = q.y + q.dy * sec, hz = q.z + q.dz * sec, tl = 0.09;
      const a = proj(hx, hy, hz), b = proj(hx - q.dx * tl, hy - q.dy * tl, hz - q.dz * tl), fade = Math.sin(Math.min(1, u) * Math.PI);
      const g = ctx.createLinearGradient(a.X, a.Y, b.X, b.Y); g.addColorStop(0, `rgba(255,244,230,${0.95 * fade})`); g.addColorStop(1, "rgba(255,200,160,0)");
      ctx.globalCompositeOperation = "lighter"; ctx.strokeStyle = g; ctx.lineWidth = 1.2; ctx.lineCap = "round"; ctx.beginPath(); ctx.moveTo(a.X, a.Y); ctx.lineTo(b.X, b.Y); ctx.stroke();
      ctx.fillStyle = `rgba(255,250,240,${fade})`; ctx.fillRect(a.X - 0.8, a.Y - 0.8, 1.6, 1.6); ctx.globalCompositeOperation = "source-over"; }
  }
  function frame(now) {
    raf = requestAnimationFrame(frame);
    const dt = Math.min(64, now - (lastFrame || now)); lastFrame = now; const dd = dt / 16.67;
    // quality drops by itself when the PC can't keep up, so it always stays smooth
    ema = ema * 0.92 + dt * 0.08; cool -= dt;
    if (glp && cool <= 0 && ema > 24) { slowFor += dt; if (slowFor > 1200 && Qs > 0.5) { Qs = Math.max(0.5, Qs * 0.78); slowFor = 0; cool = 2500; ema = 16.7; } } else slowFor = 0;
    const e = ease(0.1, dt), ea = ease(0.12, dt);
    const calm = !focus && !els.panel.classList.contains("on") && !tlOn();
    if (calm && !dragging) T.yaw += spin * dd;
    if (!dragging) { T.yaw += mom * dd; T.pitch += momP * dd; const dc = Math.pow(0.95, dd); mom *= dc; momP *= dc; if (Math.abs(mom) < 1e-5) mom = 0; if (Math.abs(momP) < 1e-5) momP = 0; }
    V.yaw += (T.yaw - V.yaw) * e; V.pitch += (T.pitch - V.pitch) * e; V.zoom *= Math.pow(T.zoom / V.zoom, ease(0.08, dt));
    V.fx += (T.fx - V.fx) * e; V.fy += (T.fy - V.fy) * e; V.fz += (T.fz - V.fz) * e;
    const ctx = els.ctx; ctx.clearRect(0, 0, W, H);
    if (!G) return;
    const lit = focus ? neighbors(focus) : (hover ? neighbors(hover) : null);
    const grow = reduce ? 1 : Math.min(1, (now - opened) / 1100), g2 = 1 - Math.pow(1 - grow, 3);
    for (const n of G.nodes) { n.a += ((lit && !lit.has(n) ? 0.16 : 1) - n.a) * ea; n.s += ((n === focus ? 1.5 : n === hover ? 1.2 : 1) - n.s) * ea; }
    const c0 = proj(0, 0, 0), R = BHR * c0.k * 1.25;
    renderBH(c0, R, now);
    // galactic dust, bent around the hole, and the soft glow along the arms
    ctx.globalCompositeOperation = "lighter";
    for (const d of DUST) { const p = proj(d.x, d.y, d.z); let X = p.X, Y = p.Y; const dx = X - c0.X, dy = Y - c0.Y, r = Math.hypot(dx, dy) || 1;
      if (p.d > c0.d && r < R * 7) { if (r < R * 1.05) continue; const nr = r + (R * 1.5) * (R * 1.5) / r * 0.8; X = c0.X + dx / r * nr; Y = c0.Y + dy / r * nr; }
      ctx.globalAlpha = Math.min(1, d.b * 0.45 * (0.5 + p.k * 0.8) * g2); ctx.fillStyle = d.c; ctx.fillRect(X, Y, d.s, d.s); }
    for (const gl of GLOW) { const p = proj(gl.x, gl.y, gl.z), rr = gl.r * p.k * 1.25 * 2; ctx.globalAlpha = 0.1 * g2; ctx.drawImage(sprite(gl.c === "blue" ? "#7896ff" : "#ff8258"), p.X - rr, p.Y - rr, rr * 2, rr * 2); }
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
    orbitTick(now);
    if (focus && focus.orb && fOff) { T.fx = focus.X + fOff.x; T.fy = focus.Y; T.fz = focus.Z + fOff.z; }
    const P = new Map(G.nodes.map(n => [n, proj(n.X * g2, n.Y * g2, n.Z * g2)]));
    drawOrbits(ctx, g2);
    const nearOf = (p) => Math.max(0, Math.min(1, (Math.hypot(p.X - c0.X, p.Y - c0.Y) - R * 1.5) / (R * 3)));
    for (const l of G.links) {
      const pa = P.get(l.source), pb = P.get(l.target), a = Math.min(l.source.a, l.target.a), on = lit && lit.has(l.source) && lit.has(l.target);
      if (!on && l.target.orb) continue;   // trading bodies show their orbits, not lines
      ctx.globalAlpha = g2 * (on ? 0.8 : 0.2 * a + 0.03); ctx.strokeStyle = on ? "#ffc8aa" : "#ff3c3c"; ctx.lineWidth = on ? 1.4 : 0.8;
      ctx.beginPath(); ctx.moveTo(pa.X, pa.Y); ctx.lineTo(pb.X, pb.Y); ctx.stroke();
      if (on && !reduce) { const p = (now / 1000 * 0.6 + (l.index % 5) / 5) % 1; ctx.globalAlpha = g2; ctx.fillStyle = "#ffb3a0"; ctx.beginPath();
        ctx.arc(pa.X + (pb.X - pa.X) * p, pa.Y + (pb.Y - pa.Y) * p, 1.6, 0, 6.283); ctx.fill(); }
    }
    const order = G.nodes.map(n => ({ n, p: P.get(n) })).sort((a, b) => b.p.d - a.p.d);
    for (const { n, p } of order) {
      if (p.d > c0.d && Math.hypot(p.X - c0.X, p.Y - c0.Y) < R) { n.r = 0; continue; }   // behind the hole
      const hub = isHub(n), base = n.sun ? 11 : n.planet ? 7 : n.moon ? 3.4 : hub ? 5.5 : 2.2 + Math.min(2.2, n.deg * 0.35), r = base * p.k * 1.25 * n.s * g2, near = nearOf(p);
      n.r = r; n.sx = p.X; n.sy = p.Y; n.near = near;
      const col = n === focus ? "#ffffff" : n.sun ? "#ffb347" : n.planet ? "#6fa8ff" : hub ? "#ff4a4a" : n.kind === "trade" ? (n.pl === "loss" ? "#ff5a5f" : n.pl === "gain" ? "#35d49a" : "#cfe0ff") : n.kind === "assignment" ? (n.missing ? "#ffd0a0" : "#ffb070") : (TINT[n.kind] || "#ff6b5a");
      ctx.globalAlpha = Math.min(1, n.a * g2 * (0.15 + 0.85 * near) * Math.max(0.45, Math.min(1, 0.55 + p.k * 0.6)));
      ctx.drawImage(sprite(col), p.X - r * 3, p.Y - r * 3, r * 6, r * 6);
      ctx.beginPath(); ctx.arc(p.X, p.Y, Math.max(1.2, r * 0.55), 0, 6.283); ctx.fillStyle = "#fff"; ctx.fill();
    }
    ctx.globalAlpha = 1;
    shootingStars(ctx, now);
    drawLabels(lit, g2, ea, c0, R);
  }

  // Labels: most important first; one that would overlap a label already placed (or run off the screen) fades out.
  function drawLabels(lit, g2, ea, c0, R) {
    const ctx = els.ctx, zs = Math.max(0.85, Math.min(1.3, Math.sqrt(V.zoom / 1.15))), placed = [];
    const rank = (n) => (n === focus ? 4 : 0) + (lit && lit.has(n) ? 2 : 0) + (isHub(n) ? 1 : 0) + n.deg / 1000;
    ctx.textAlign = "center";
    for (const n of [...G.nodes].sort((a, b) => rank(b) - rank(a))) {
      if (!n.r && n.r !== 0) continue;
      const hub = isHub(n), size = (hub ? 13 : 11) * zs, a = n.a * g2, sx = n.sx, sy = n.sy + (n.r || 0) + 13 * zs;
      let want = n.r > 0 && a > 0.4 && (n.near > 0.6 || n === focus) && (hub || V.zoom > 1.5 || (lit && lit.has(n)) || G.nodes.length < 40);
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
    T.fx = T.fy = T.fz = 0; T.pitch = wrapNear(V.pitch, 0.5); T.yaw = V.yaw;
    const per = Math.min(W, H) / 820 * 1.25 * 0.72;   // about this many pixels per world unit at zoom 1
    T.zoom = Math.max(0.3, Math.min(2.4, (Math.min(W * 0.5, H * 0.46)) / (rmax * 0.6 * per)));
    els.mode.textContent = "Overview";
  }
  function focusOn(n, withPanel) {
    if (focus && focus !== n) history.push(focus);
    focus = n; T.zoom = Math.max(T.zoom, n.kind === "folder" ? 1.7 : 2.2);
    const side = withPanel && W > 640 ? 0.22 : 0;   // nudge the star left of centre, clear of the reading panel
    const cy = Math.cos(V.yaw), sy = Math.sin(V.yaw), per = Math.min(W, H) / 820 * 1.25 * 0.72 * T.zoom;
    T.fx = n.X + cy * (side * W) / per; T.fy = n.Y; T.fz = n.Z - sy * (side * W) / per;
    fOff = n.orb ? { x: T.fx - n.X, z: T.fz - n.Z } : null;
    els.mode.textContent = n.label;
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
    els.count.textContent = `${G.nodes.length} stars · ${G.links.length} links`; return true; }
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
    els.count.textContent = `${G.nodes.length} stars · ${G.links.length} links`.replace(/^1 nodes/, "1 node");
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
    layout(); initGL(); focus = null; T.fx = T.fy = T.fz = 0; V.fx = V.fy = V.fz = 0; T.pitch = V.pitch = 0.5; T.yaw = V.yaw = 0.6; overview(); V.zoom = T.zoom * 0.6; ema = 16.7; cool = 2000; nextSS = 0;   // glide in from a little further out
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
    await say(notes ? "Here's your galaxy." : "Your galaxy is empty so far. Ask me to save a note and it'll start growing.");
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
    if (/\bstop (spinning|rotating|turning)\b/i.test(q)) { mom = 0; spin = 0; return true; }
    if (/\b(start|keep|resume) (spinning|rotating)\b/i.test(q)) { spin = 0.0016; return true; }
    if (/\b(spin|rotate|turn)\b[^.?!]*\b(left|right)\b/i.test(q)) { mom = (/\bleft\b/i.test(q) ? -1 : 1) * 0.014; return true; }
    if (STOP.test(q)) { window.__hud.newRun(); window.__hud.done(); if (spoken) speakingBadge(false, "Stopped"); return true; }
    if (OPEN.test(q) || ALL.test(q)) { const had = els.panel.classList.contains("on"); hidePanel();
      if (had && !reduce) await wait(260);   // let the panel fade first, so its text never sits over the map as it spreads out
      overview(); await say("Everything."); return true; }
    if (BACK.test(q)) { const prev = history.pop(); if (prev) { focus = null; focusOn(prev, true); history.pop(); await notePanel(prev); } else { hidePanel(); overview(); } window.__hud.newRun(); window.__hud.done(); return true; }
    if (ZIN.test(q) && !/\bon\b|\bto\b/i.test(q)) { T.zoom = Math.min(6, T.zoom * 1.6); return true; }
    if (ZOUT.test(q)) { T.zoom = Math.max(0.35, T.zoom / 1.6); return true; }
    const target = (q.match(PICK) || [])[1], n = target ? match(target) : null;
    if (n) { await select(n, n.kind === "note" || /\bread\b/i.test(q) || true); return true; }
    // "show me / read me X" with no X in the brain: say so and leave the view as it is
    if (target && /\b(show me|go to|focus on|open|read|pull up|bring up|zoom|take me to|look at)\b/i.test(q)) {
      await say(`I couldn't find ${target.replace(/[.?!]+$/, "")} in your galaxy.`); return true; }
    // anything else ("quiz me on this", "summarize it"): Ultron's brain answers, knowing what's on screen
    const ctx = focus ? `(Kyler is looking at "${focus.id}" in the brain view of their Obsidian notes.) ` : "(Kyler is looking at the brain view of their Obsidian notes.) ";
    const hud = window.__hud; hud.setState("Thinking"); let text;
    try { text = await hud.fallback(ctx + q); } catch { text = "Sorry, I couldn't reach my brain just now."; }
    await say(text); return true;
  }

  // ---------------------------------------------------------------- mouse and touch
  let dragging = false;
  function wirePointer() {
    const c = els.canvas, pts = new Map(); let drag = null, pd = 0;
    const hit = (px, py) => { if (!G) return null; let best = null, bd = 1e9;
      for (const n of G.nodes) { if (!n.r || n.sx == null) continue; const d = Math.hypot(n.sx - px, n.sy - py);
        if (d < Math.max(10, n.r * 1.6) && d < bd) { bd = d; best = n; } } return best; };
    c.addEventListener("contextmenu", (e) => e.preventDefault());
    c.addEventListener("pointerdown", (e) => { e.stopPropagation(); pts.set(e.pointerId, [e.clientX, e.clientY]); c.setPointerCapture(e.pointerId);
      mom = momP = 0; drag = { x: e.clientX, y: e.clientY, lx: e.clientX, ly: e.clientY, moved: false, pan: e.button === 2 || e.shiftKey };
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pd = Math.hypot(a[0] - b[0], a[1] - b[1]); drag = null; } });
    c.addEventListener("pointermove", (e) => {
      if (pts.has(e.pointerId)) pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2) { const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); T.zoom = Math.max(0.35, Math.min(6, T.zoom * d / pd)); pd = d; return; }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.hypot(dx, dy) > 4) drag.moved = true;
        if (drag.moved) { dragging = true; const ddx = e.clientX - drag.lx, ddy = e.clientY - drag.ly;
          if (drag.pan) { const cy = Math.cos(V.yaw), sy = Math.sin(V.yaw), cp = Math.cos(V.pitch), sp = Math.sin(V.pitch), w = 820 / (Math.min(W, H) * V.zoom * 1.25 * 0.7), mx = -ddx * w, my = ddy * w;
            const d = [cy * mx + sy * sp * my, -cp * my, -sy * mx + cy * sp * my]; T.fx += d[0]; T.fy += d[1]; T.fz += d[2]; V.fx += d[0]; V.fy += d[1]; V.fz += d[2]; els.mode.textContent = "Moving it"; }
          else { T.yaw += ddx * 0.006; T.pitch += ddy * 0.006; V.yaw = T.yaw; V.pitch = T.pitch; mom = ddx * 0.006 * 0.8 + mom * 0.2; momP = ddy * 0.006 * 0.8 + momP * 0.2; }
          drag.lx = e.clientX; drag.ly = e.clientY; } }
      else { hover = hit(e.clientX, e.clientY); c.style.cursor = hover ? "pointer" : "grab"; } });
    const up = (e) => { e.stopPropagation(); pts.delete(e.pointerId); const wasDrag = dragging; dragging = false;
      if (drag && !drag.moved) { const n = hit(e.clientX, e.clientY); if (n) select(n, false); else if (focus) { focus = null; hidePanel(); T.fx = T.fy = T.fz = 0; els.mode.textContent = "Overview"; } }
      drag = null; };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    c.addEventListener("dblclick", () => { hidePanel(); overview(); });
    c.addEventListener("wheel", (e) => { e.preventDefault(); T.zoom = Math.max(0.35, Math.min(6, T.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15))); }, { passive: false });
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

  // Ctrl+G opens or closes the galaxy silently (Kyler 2026-12-01: for when he can't talk)
  addEventListener("keydown", (e) => {
    if (!e.ctrlKey || e.altKey || e.shiftKey || e.metaKey || String(e.key).toLowerCase() !== "g") return;
    e.preventDefault();
    if (open) close(true); else openBrain("show me my brain", true);
  });
  // Ctrl+Space, Space (hold Ctrl, tap Space twice) does the same as Ctrl+G (Kyler 2026-12-10)
  let lastCtrlSpace = 0;
  addEventListener("keydown", (e) => {
    if (!e.ctrlKey || e.altKey || e.shiftKey || e.metaKey || e.repeat || (e.code !== "Space" && e.key !== " ")) return;
    e.preventDefault();
    const now = Date.now(), dbl = now - lastCtrlSpace < 700;
    lastCtrlSpace = dbl ? 0 : now;
    if (!dbl) return;
    if (open) close(true); else openBrain("show me my brain", true);
  });
  window.__brain = { handle, open: (q) => openBrain(q || "show me my brain"), close: () => close(true), get isOpen() { return open; },
    _match: (s) => match(s)?.label || null, _dbg: () => ({ rmax, zoom: T.zoom, vz: V.zoom, q: Qs, W, H }) };   // _match is used by tests
})();
