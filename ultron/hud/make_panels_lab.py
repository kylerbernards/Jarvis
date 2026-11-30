"""Builds panels-lab.html from boot.html: the interface with the core, where asking about a topic
(mail, calls, weather, calendar, reminders) pops up that panel while Ultron answers.
Preview only, with sample data, until Kyler approves it. Run: python3 make_panels_lab.py"""
from pathlib import Path

HERE = Path(__file__).parent
src = (HERE / "boot.html").read_text()

CSS = r"""
  /* ---------- panels lab: panels pop up beside the core as Ultron answers ---------- */
  #panels-flag ~ .ui .stack .slot { display: none; }
  #panels-flag ~ .ui .stack { display: flex; flex-direction: column; gap: 14px; justify-content: center; }
  #panels-flag ~ .ui .chips, #panels-flag ~ .ui .cap, #panels-flag ~ .ui .ask, #panels-flag ~ .ui #say-form, #panels-flag ~ .caption, #panels-flag ~ .controls, #panels-flag ~ .corner { display: none !important; }
  .big .ph .meta { margin-right: 30px; }
  .vid .rw { opacity: .3; transform: none; padding: 14px 12px; } .vid .rw.in { opacity: .45; } .vid .rw.hot { opacity: 1; }
  .vid .rw .t { white-space: normal; font-size: clamp(16px, 2.2vw, 22px); line-height: 1.4; }
  .big:has(.vid) .x { display: none; }
  :root { --acc: #7fd6ff; --hot: #ff7ad9; --glow: #7fd6ff; --pbg: rgba(6, 14, 24, .74); }
  .pw { transform-origin: center; animation: pwIn .62s cubic-bezier(.2,.8,.2,1) both; }
  .pw.out { animation: pwOut .38s ease both; }
  .left .pw { --dx: -26px; } .right .pw { --dx: 26px; }
  @keyframes pwIn { 0% { opacity: 0; transform: translateX(var(--dx)) scaleY(.02); } 14% { opacity: 1; } 22% { opacity: .35; } 30% { opacity: 1; transform: translateX(0) scaleY(.02); } 100% { opacity: 1; transform: none; } }
  @keyframes pwOut { to { opacity: 0; transform: translateX(var(--dx)) scaleY(.6); filter: blur(4px); } }
  .pn { position: relative; background: var(--pbg); border: 1px solid rgba(127, 214, 255, .32); padding: 14px 16px 12px; backdrop-filter: blur(8px);
    clip-path: polygon(16px 0, 100% 0, 100% calc(100% - 16px), calc(100% - 16px) 100%, 0 100%, 0 16px);
    box-shadow: inset 0 0 40px rgba(127, 214, 255, .06); transition: border-color .4s, opacity .4s; }
  .pw.past .pn { opacity: .6; border-color: rgba(127, 214, 255, .16); }
  /* the panel Ultron is talking about right now is the biggest; earlier ones shrink back */
  .stack .pw { scale: 1.1; transition: scale .6s cubic-bezier(.2,.8,.2,1); }
  .stack.left .pw { transform-origin: left center; } .stack.right .pw { transform-origin: right center; }
  .stack .pw.past { scale: .74; }
  .left .pw.past { translate: 0 0; } 
  .pn::before { content: ""; position: absolute; left: 16px; top: 0; height: 2px; width: 0; background: var(--acc); box-shadow: 0 0 10px var(--acc); animation: line 0.9s .3s ease forwards; }
  .pn::after { content: ""; position: absolute; inset: 0; pointer-events: none; background: repeating-linear-gradient(0deg, rgba(255,255,255,.025) 0 1px, transparent 1px 3px); }
  @keyframes line { to { width: 38%; } }
  .ph { display: flex; align-items: baseline; gap: 10px; font: 500 11px var(--mono); letter-spacing: .18em; text-transform: uppercase; color: var(--acc); margin-bottom: 10px; }
  .ph b { font: 600 14px var(--display); letter-spacing: .26em; color: #eaf6ff; }
  .ph .meta { margin-left: auto; color: var(--hot); }
  .rows { display: grid; gap: 6px; }
  .rw { display: grid; grid-template-columns: auto 1fr auto; gap: 4px 10px; align-items: baseline; padding: 7px 9px; border-left: 2px solid rgba(127, 214, 255, .25);
    background: rgba(127, 214, 255, .04); opacity: 0; transform: translateX(-8px); transition: opacity .4s, transform .4s, background .4s, border-color .4s; }
  .rw.in { opacity: 1; transform: none; }
  .rw.hot { background: rgba(255, 122, 217, .12); border-color: var(--hot); }
  .rw .k { font: 500 10px var(--mono); letter-spacing: .12em; color: var(--acc); text-transform: uppercase; }
  .rw .t { font: 500 13px var(--display); color: #eef6fb; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rw .s { grid-column: 2 / -1; font: 400 11px/1.4 var(--mono); color: #9fb3c2; }
  .rw .r { font: 400 11px var(--mono); color: #9fb3c2; }
  .sub { font: 500 10px var(--mono); letter-spacing: .2em; color: #8aa2b3; text-transform: uppercase; margin: 10px 0 2px; opacity: 0; transition: opacity .4s; }
  .sub.in { opacity: 1; }
  .wx-now { display: flex; align-items: center; gap: 14px; margin-bottom: 8px; }
  .wx-now .deg { font: 600 44px/1 var(--display); color: #f2f9ff; text-shadow: 0 0 18px rgba(127,214,255,.45); }
  .wx-now .d { font: 400 12px/1.5 var(--mono); color: #a9bccb; }
  .wx-now svg { width: 46px; height: 46px; stroke: var(--acc); fill: none; stroke-width: 1.6; stroke-linecap: round; }
  .hours { display: grid; grid-template-columns: repeat(6, 1fr); gap: 4px; position: relative; padding-top: 34px; }
  .hours svg.spark { position: absolute; left: 0; top: 0; width: 100%; height: 34px; overflow: visible; }
  .spark path { fill: none; stroke: var(--hot); stroke-width: 1.5; stroke-dasharray: 400; stroke-dashoffset: 400; transition: stroke-dashoffset 2.2s ease; }
  .spark.in path { stroke-dashoffset: 0; }
  .hr { text-align: center; padding: 6px 2px; background: rgba(127,214,255,.05); opacity: 0; transform: translateY(6px); transition: opacity .35s, transform .35s; }
  .hr.in { opacity: 1; transform: none; }
  .hr .h { font: 500 10px var(--mono); color: #8aa2b3; letter-spacing: .08em; }
  .hr .v { font: 600 15px var(--display); color: #eef6fb; margin: 3px 0; }
  .hr .p { height: 3px; background: rgba(255,255,255,.08); margin: 4px 4px 0; position: relative; }
  .hr .p i { position: absolute; inset: 0 auto 0 0; background: var(--acc); box-shadow: 0 0 6px var(--acc); }
  .hr .pc { font: 400 9px var(--mono); color: var(--acc); margin-top: 3px; }
  .cap { position: absolute; left: 50%; bottom: 72px; translate: -50% 0; width: min(92%, 620px); text-align: center; font: 400 14px/1.55 var(--mono);
    color: rgba(234, 246, 255, .28); pointer-events: none; min-height: 3.1em; }
  .cap .said { color: #eaf6ff; text-shadow: 0 0 10px rgba(127,214,255,.4); }
  .cap .you { display: block; font-size: 11px; letter-spacing: .14em; text-transform: uppercase; color: var(--hot); margin-bottom: 6px; }
  .ask { position: absolute; left: 0; right: 0; bottom: 0; display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; align-items: center; padding: 8px; }
  .ask input { flex: 1 1 240px; max-width: 380px; min-width: 0; background: rgba(0,0,0,.5); border: 1px solid rgba(127,214,255,.3); color: #eaf6ff; font: 400 13px var(--mono); padding: 10px 12px; }
  .ask input:focus { outline: 1px solid var(--acc); }
  .ask button { font: 500 11px var(--mono); letter-spacing: .12em; text-transform: uppercase; color: #eaf6ff; background: rgba(127,214,255,.1); border: 1px solid rgba(127,214,255,.4); padding: 10px 13px; cursor: pointer; }
  .ask button:focus-visible { outline: 1px solid var(--acc); outline-offset: 2px; }
  .ask button.rec { border-color: var(--hot); color: var(--hot); }
  .chips { position: absolute; left: 0; right: 0; top: 6px; display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; padding: 0 8px; }
  .chips button { font: 400 11px var(--mono); color: #b9cbd8; background: rgba(127,214,255,.05); border: 1px solid rgba(127,214,255,.18); padding: 6px 10px; cursor: pointer; border-radius: 0; }
  .chips button:hover { color: #fff; border-color: var(--acc); }
  .ui-top b { text-shadow: 0 0 14px var(--acc); }
  .ui-top .st { transition: color .3s; } .muted .ui-top .st { color: #ff3b3b; text-shadow: 0 0 10px #ff2a2a; }
  .ear { position: absolute; right: 0; top: 22px; font: 400 10px var(--mono); letter-spacing: .12em; color: var(--hot); }
  .ui-top { position: relative; }
  .muted .cap .said { color: #ffb3b3; text-shadow: none; }
  #mic:disabled { opacity: .4; cursor: not-allowed; }
  /* big window: takes the middle, side panels shrink, the core slides to the corner */
  .ui .stack { transition: transform .7s cubic-bezier(.2,.8,.2,1), opacity .7s; }
  .ui.bigmode .stack.left { transform: scale(.82) translateX(-6%); transform-origin: left center; opacity: .45; }
  .ui.bigmode .stack.right { transform: scale(.82) translateX(6%); transform-origin: right center; opacity: .45; }
  .ui.bigmode .chips { opacity: 0; pointer-events: none; }
  .big { position: fixed; left: 50%; top: 45%; translate: -50% -50%; width: min(880px, 64vw); max-height: min(560px, 62vh); z-index: 7; display: flex; flex-direction: column; }
  .big .pn { overflow: auto; max-height: inherit; padding: 18px 22px 16px; }
  .big .x { position: absolute; right: 10px; top: 8px; z-index: 2; background: none; border: 0; color: #9fb3c2; font: 500 16px var(--mono); cursor: pointer; padding: 6px 10px; }
  .big .x:hover { color: #fff; }
  .mail-h { display: grid; grid-template-columns: auto 1fr auto; gap: 2px 14px; align-items: baseline; padding-bottom: 12px; margin-bottom: 12px; border-bottom: 1px solid rgba(127,214,255,.18); }
  .mail-h .from { font: 600 18px var(--display); color: #f2f9ff; } .mail-h .addr { font: 400 11px var(--mono); color: #8aa2b3; }
  .mail-h .subj { grid-column: 1 / -1; font: 500 14px var(--display); color: var(--acc); letter-spacing: .04em; }
  .mail-b p { font: 400 14px/1.7 var(--display); color: #c7d6e1; margin: 0 0 12px; padding: 4px 10px; border-left: 2px solid transparent; transition: background .4s, border-color .4s, color .4s; }
  .mail-b p.hot { background: rgba(255,122,217,.1); border-color: var(--hot); color: #f4f9fc; }
  .acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
  .acts span { font: 500 10px var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--acc); border: 1px solid rgba(127,214,255,.35); padding: 7px 10px; }
  .week { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
  .day { background: rgba(127,214,255,.04); border-top: 2px solid rgba(127,214,255,.25); padding: 8px 6px; min-height: 230px; transition: background .4s, border-color .4s; }
  .day.hot { background: rgba(255,122,217,.09); border-color: var(--hot); }
  .day .dn { font: 600 12px var(--display); letter-spacing: .2em; color: #eaf6ff; text-transform: uppercase; } .day .dd { font: 400 10px var(--mono); color: #8aa2b3; margin-bottom: 8px; }
  .ev { font: 500 11px/1.35 var(--display); color: #eef6fb; background: rgba(127,214,255,.1); border-left: 2px solid var(--acc); padding: 5px 6px; margin-bottom: 5px; }
  .ev i { display: block; font: 400 10px var(--mono); font-style: normal; color: #9fb3c2; }
  .ev.wx { background: none; border-color: transparent; color: #9fb3c2; font: 400 10px var(--mono); padding: 0 6px; }
  @media (max-width: 760px) {
    .big { width: calc(100vw - 24px); top: 120px; translate: -50% 0; max-height: calc(100vh - 360px); }
    .ui.haspanel .chips, .ui.bigmode .chips { display: none; }
    .ui.bigmode .cap { display: none; }
    .big { max-height: calc(100vh - 250px); }
    .week { grid-template-columns: repeat(7, 120px); overflow-x: auto; }
    #panels-flag ~ .ui .stack { display: block; position: fixed; left: 12px; right: 12px; top: 96px; z-index: 6; pointer-events: none; }
    .pw.past { display: none; }
    .cap { bottom: 120px; font-size: 13px; }
    .ask { bottom: 0; }
  }
"""

LEFT = '<div class="stack left" id="pcol-left" aria-live="polite"></div>'
RIGHT = '<div class="stack right" id="pcol-right" aria-live="polite"></div>'
STACK = '<div class="stack"><div class="slot"></div><div class="slot"></div><div class="slot"></div></div>'

STAGE_EXTRA = """<div class="chips" id="chips"></div>
    <div class="cap" id="cap"></div>
    <div class="big" id="big" hidden></div>
    <form class="ask" id="ask">
      <button type="button" id="mic" title="Speak">Mic</button>
      <input id="q" type="text" autocomplete="off" placeholder="Ask Ultron something, like: any new email?" aria-label="Ask Ultron">
      <button type="submit">Ask</button>
    </form>
    """

JS = r"""
// =====================================================================
// PANELS LAB: ask about something and its panel pops up while Ultron answers.
// Sample data for the preview; the real server fills these in later.
// =====================================================================
{
const esc = (s) => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const PT = "America/Los_Angeles";
const hourFmt = new Intl.DateTimeFormat("en-US", { hour: "numeric", timeZone: PT });
const dayFmt = new Intl.DateTimeFormat("en-US", { weekday: "long", month: "short", day: "numeric", timeZone: PT });
const nextHours = () => { const out = []; const t = new Date(); t.setMinutes(0, 0, 0); for (let i = 1; i <= 6; i++) out.push(hourFmt.format(new Date(t.getTime() + i * 3600e3))); return out; };
const tomorrow = () => dayFmt.format(new Date(Date.now() + 864e5));

const ICON = {
  rain: '<svg viewBox="0 0 48 48"><path d="M14 30h20a8 8 0 0 0 0-16 11 11 0 0 0-21 3 7 7 0 0 0 1 13z"/><path d="M17 35l-2 5M25 35l-2 5M33 35l-2 5"/></svg>',
};

// Each topic: which side, how to draw it, and what Ultron says. cues = words in the answer that light up a row.
const TOPICS = {
  mail: {
    side: "left",
    test: /\b(e-?mails?|mail|inbox|unread|messages?|anyone (write|wrote|email)|letters?)\b/i,
    build: () => panel("01", "Inbox", "4 unread", rows([
      ["Ava Martinez", "Saturday plans?", "2:12 PM", "Are you still free Saturday afternoon?"],
      ["Pacific Power", "Your bill is ready", "11:05 AM", "$84.17 due Dec 18"],
      ["UO Registrar", "Spring registration opens", "9:30 AM", "Your window opens Monday at 8 AM"],
      ["Amazon", "Your package has shipped", "7:48 AM", "Arriving Wednesday"],
    ])),
    say: () => "You have four unread emails. Ava Martinez is asking if you're free Saturday afternoon. Pacific Power says your bill is ready, eighty four dollars. Spring registration opens Monday. And your Amazon package has shipped.",
    cues: ["Ava", "Pacific", "registration", "Amazon"],
  },
  calls: {
    side: "left",
    test: /\b(calls?|called|voicemails?|phone|rang|ring|missed)\b/i,
    build: () => panel("02", "Calls", "1 missed", rows([
      ["Missed", "Mom", "11:42 AM", "Mobile"],
      ["Voicemail", "Mom", "0:21", "“Call me back when you get a chance, love you.”"],
      ["Voicemail", "Dr. Patel's office", "0:34", "Reminder: cleaning Thursday at 10 AM"],
    ])),
    say: () => "You missed a call from Mom at eleven forty two. She left a voicemail asking you to call her back. There's also one from Doctor Patel's office reminding you about Thursday.",
    cues: ["missed", "voicemail", "Patel"],
  },
  weather: {
    side: "right",
    test: /\b(weather|rain(ing)?|temp(erature)?|forecast|cold|hot|warm|outside|umbrella|jacket|coat|sunny|snow(ing)?|wind(y)?)\b/i,
    build: () => {
      const hs = nextHours(), temps = [46, 45, 44, 43, 41, 40], rain = [80, 70, 55, 40, 25, 15];
      const lo = 38, hi = 48, pts = temps.map((t, i) => `${(i + 0.5) / 6 * 100},${30 - (t - lo) / (hi - lo) * 26}`).join(" L");
      return panel("03", "Atmosphere", "Eugene, OR", `
        <div class="wx-now rw in" style="border:0;background:none;padding:0">${ICON.rain}<div class="deg">46&deg;</div><div class="d">Light rain<br>Feels like 42&deg; &middot; Wind 8 mph</div></div>
        <div class="sub" data-cue="0">Next few hours</div>
        <div class="hours"><svg class="spark" viewBox="0 0 100 34" preserveAspectRatio="none"><path d="M${pts}" vector-effect="non-scaling-stroke"/></svg>
        ${hs.map((h, i) => `<div class="hr"><div class="h">${esc(h)}</div><div class="v">${temps[i]}&deg;</div><div class="p"><i style="width:${rain[i]}%"></i></div><div class="pc">${rain[i]}%</div></div>`).join("")}</div>`);
    },
    say: () => { const hs = nextHours(); return `Right now in Eugene it's forty six degrees with light rain. Over the next few hours it stays wet, easing off around ${hs[3]}, and cooling to about forty by ${hs[5]}. I'd grab a jacket.`; },
    cues: ["next few hours", "easing", "forty by"],
    onCue: (el, i) => { if (i === 0) { el.querySelector(".sub").classList.add("in"); el.querySelector(".spark").classList.add("in"); el.querySelectorAll(".hr").forEach((h, k) => setTimeout(() => h.classList.add("in"), k * 160)); } },
  },
  calendar: {
    side: "right",
    test: /\b(calendar|schedule|events?|meetings?|appointments?|plans|agenda|busy|free|today|tomorrow|my day)\b/i,
    build: () => panel("04", "Schedule", "Today clear", `
      <div class="rows"><div class="rw"><span class="k">Today</span><span class="t">Nothing else scheduled</span><span class="r"></span></div></div>
      <div class="sub" data-cue="1">Tomorrow &middot; ${esc(tomorrow())}</div>
      ${rows([["9:00 AM", "Work", "8 hrs", "Downtown store"], ["1:30 PM", "Dentist", "1 hr", "Dr. Patel, Oakway Center"], ["7:00 PM", "Dinner with Ava", "", "Sweet Basil"]], 1)}`),
    say: () => "Nothing else is on your calendar today. Tomorrow you've got work at nine, the dentist at one thirty, and dinner with Ava at seven.",
    cues: ["Nothing", "Tomorrow", "dentist", "dinner"],
  },
  reminders: {
    side: "right",
    test: /\b(remind(er|ers)?|to-?dos?|tasks?|list|need to do|forget)\b/i,
    build: () => panel("05", "Reminders", "3 open", rows([["Today", "Pay Pacific Power bill", "", ""], ["Thu", "Pick up dry cleaning", "", ""], ["Sun", "Call Grandpa", "", ""]])),
    say: () => "You've got three reminders. Pay the power bill today, pick up dry cleaning Thursday, and call Grandpa on Sunday.",
    cues: ["power", "dry", "Grandpa"],
  },
};
const ORDER = ["mail", "calls", "weather", "calendar", "reminders"];
const BRIEF = /\b(catch me up|brief(ing)?|what did i miss|what'?s (going on|new|up)|my day|update me|rundown)\b/i;

function panel(idx, title, meta, body) {
  return `<div class="pn"><div class="ph"><span>${idx}</span><b>${esc(title)}</b><span class="meta">${esc(meta)}</span></div>${body}</div>`;
}
let rowSeq = 0;
function rows(list, cueOffset = 0) {
  return `<div class="rows">${list.map(([k, t, r, s], i) => `<div class="rw" data-cue="${i + cueOffset}"><span class="k">${esc(k)}</span><span class="t">${esc(t)}</span><span class="r">${esc(r)}</span>${s ? `<span class="s">${esc(s)}</span>` : ""}</div>`).join("")}</div>`;
}

let shown = [];   // panels on screen now
let runId = 0;
function clearPanels() {
  shown.forEach(w => { w.classList.add("out"); setTimeout(() => w.remove(), 400); }); shown = [];
  document.querySelector(".ui").classList.remove("haspanel");
}
function popPanel(key) {
  const T = TOPICS[key];
  shown.forEach(w => w.classList.add("past")); document.querySelector(".ui").classList.add("haspanel");
  const w = document.createElement("div"); w.className = "pw"; w.dataset.topic = key; w.innerHTML = T.build();
  $("pcol-" + T.side).appendChild(w); shown.push(w); return w;
}

function caption(text, upto, you) {
  const a = text.slice(0, upto), b = text.slice(upto);
  $("cap").innerHTML = (you ? `<span class="you">You: ${esc(you)}</span>` : "") + `<span class="said">${esc(a)}</span>${esc(b)}`;
}

const wait = (ms) => new Promise(r => setTimeout(r, ms));
// speak one piece; calls onIdx(charIndex) as words go by (real word timings when the browser gives them, an estimate otherwise)
function speakPiece(text, onIdx, myRun) {
  return new Promise((resolve) => {
    let done = false, started = false, fell = false, gotB = false, est = null;
    const finish = () => { if (done) return; done = true; clearInterval(est); onIdx(text.length); resolve(); };
    const silent = () => {
      if (fell || started) return; fell = true; speaking = true; setState("Speaking");
      const ws = [...text.matchAll(/\S+/g)]; let k = 0;
      const step = () => { if (myRun !== runId) return finish(); if (k >= ws.length) return setTimeout(finish, 250);
        const m = ws[k++]; onIdx(m.index + m[0].length); wordPulse(0.6 + Math.min(m[0].length, 9) * 0.07);
        setTimeout(step, 150 + m[0].length * 55 + (/[,.!?]$/.test(m[0]) ? 260 : 0) + rnd(-30, 60)); };
      step();
    };
    if (!("speechSynthesis" in window)) return silent();
    const u = new SpeechSynthesisUtterance(text);
    const v = pickVoice(); if (v) u.voice = v; u.rate = 0.98; u.pitch = 0.85;
    u.onstart = () => { if (fell) return; started = true; speaking = true; setState("Speaking"); const t0 = performance.now();
      est = setInterval(() => { if (gotB) return; onIdx(Math.min(text.length, (performance.now() - t0) / 1000 * 14)); if (Math.random() < 0.4) wordPulse(rnd(0.6, 1)); }, 170); };
    u.onboundary = (ev) => { if (ev.name && ev.name !== "word") return; gotB = true; const w = text.slice(ev.charIndex).split(/\s/)[0] || ""; onIdx(ev.charIndex + w.length); wordPulse(0.6 + Math.min(w.length, 9) * 0.07); };
    u.onend = () => { if (!fell) finish(); };
    u.onerror = () => { if (started) finish(); else silent(); };
    try { speechSynthesis.cancel(); speechSynthesis.speak(u); } catch { silent(); }
    setTimeout(() => { if (!started && !fell && !done) { try { speechSynthesis.cancel(); } catch {} silent(); } }, 1200);
  });
}

async function answer(question) {
  if (muted) { if (UNMUTE.test(question)) setMuted(false); else caption("Muted. Tap the core to unmute me.", 999, question); return; }
  if (UNMUTE.test(question)) { const t = "I'm already listening."; const r = ++runId; await speakPiece(t, (i) => caption(t, i, question), r); speaking = false; return; }
  if (MUTE.test(question)) { closeBig(); clearPanels(); const t = "Going quiet."; const r = ++runId; await speakPiece(t, (i) => caption(t, i, question), r); if (r === runId) setMuted(true); return; }
  const myRun = ++runId; try { speechSynthesis.cancel(); } catch {}
  const bigKind = Object.keys(BIG).find(k => BIG[k].test.test(question));
  if (bigKind) {
    clearPanels(); const b = openBig(bigKind); await wait(500);
    const text = BIG[bigKind].say(), cuePos = BIG[bigKind].cues.map(c => text.toLowerCase().indexOf(c.toLowerCase())); let fired = -1;
    await speakPiece(text, (i) => { if (myRun !== runId) return; caption(text, i, question);
      cuePos.forEach((pos, ci) => { if (ci <= fired || pos < 0 || i < pos) return; fired = ci;
        b.querySelectorAll(".hot").forEach(r => r.classList.remove("hot")); const el = b.querySelector(`[data-cue="${ci}"]`); if (el) { el.classList.add("hot"); el.scrollIntoView({ block: "nearest", behavior: "smooth" }); } }); }, myRun);
    if (myRun === runId) { b.querySelectorAll(".hot").forEach(r => r.classList.remove("hot")); speaking = false; setState("Listening"); }
    return;
  }
  closeBig();
  let keys = BRIEF.test(question) ? ["mail", "calls", "weather", "calendar"] : ORDER.filter(k => TOPICS[k].test.test(question));
  clearPanels(); await wait(shown.length ? 0 : 150);
  const pieces = keys.length ? keys.map(k => ({ key: k, text: TOPICS[k].say() }))
    : [{ key: null, text: "Once my full brain is switched on I'll be able to help with that. For now, try asking me about your email, calls, the weather, your calendar or reminders." }];
  for (let p = 0; p < pieces.length; p++) {
    if (myRun !== runId) return;
    const { key, text } = pieces[p];
    const el = key ? popPanel(key) : null;
    if (el) await wait(420);
    const T = key && TOPICS[key];
    const cuePos = T ? T.cues.map(c => text.toLowerCase().indexOf(c.toLowerCase())) : [];
    let fired = -1;
    await speakPiece(text, (i) => {
      if (myRun !== runId) return;
      caption(text, i, p === 0 ? question : "");
      if (!el) return;
      cuePos.forEach((pos, ci) => {
        if (ci <= fired || pos < 0 || i < pos) return;
        fired = ci;
        el.querySelectorAll(".rw.hot").forEach(r => r.classList.remove("hot"));
        el.querySelectorAll(`[data-cue="${ci}"]`).forEach(r => { r.classList.add("in"); if (r.classList.contains("rw")) r.classList.add("hot"); });
        if (T.onCue) T.onCue(el, ci);
      });
    }, myRun);
    if (el) { el.querySelectorAll(".rw, .sub").forEach(r => r.classList.add("in")); el.querySelectorAll(".rw.hot").forEach(r => r.classList.remove("hot")); if (T.onCue) T.onCue(el, 0); }
    await wait(380);
  }
  if (myRun === runId) { speaking = false; setState("Listening"); }
}

// ---- big views: open in the middle; side panels shrink and the core moves to the corner ----
const BIG = {
  email: {
    test: /\b(read|open|show)\b.*\b(e-?mail|mail|message)\b|\bava'?s (e-?mail|message)\b/i,
    build: () => panel("01", "Message", "From inbox", `
      <div class="mail-h"><span class="from">Ava Martinez</span><span class="addr">ava.m@example.com</span><span class="addr">Today 2:12 PM</span><span class="subj">Saturday plans?</span></div>
      <div class="mail-b">
        <p data-cue="0">Hey! Are you still free Saturday afternoon? A few of us were thinking about going to the Saturday Market and then grabbing food after.</p>
        <p data-cue="1">If the weather's bad we could do bowling instead. Let me know by Thursday so I can tell everyone.</p>
        <p data-cue="2">Also, I still have your jacket from last week, I'll bring it.</p>
      </div>
      <div class="acts"><span>Reply</span><span>Remind me Thursday</span><span>Add Saturday to calendar</span></div>`),
    say: () => "Here's Ava's email. She's asking if you're still free Saturday afternoon, for the Saturday Market and food after. If the weather's bad, bowling instead, and she needs to know by Thursday. She also says she still has your jacket. Want me to draft a reply?",
    cues: ["Here's", "If the weather", "jacket"],
  },
  week: {
    test: /\b(this|the|my|next) week\b|\bweek ahead\b|\bnext few days\b|\bweekend\b/i,
    build: () => {
      const f = new Intl.DateTimeFormat("en-US", { weekday: "short", timeZone: PT }), g = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: PT });
      const EV = [[], [["9:00 AM", "Work"], ["1:30 PM", "Dentist"], ["7:00 PM", "Dinner with Ava"]], [["9:00 AM", "Work"]], [["10:00 AM", "Dr. Patel cleaning"], ["5:00 PM", "Gym"]], [["9:00 AM", "Work"]], [["2:00 PM", "Saturday Market?"]], [["Call Grandpa", ""]]];
      const WX = ["46\u00b0 rain", "49\u00b0 showers", "52\u00b0 cloudy", "50\u00b0 rain", "54\u00b0 sun", "51\u00b0 cloudy", "48\u00b0 rain"];
      return panel("04", "The week", "7 days", `<div class="week">${EV.map((evs, i) => { const d = new Date(Date.now() + i * 864e5);
        return `<div class="day" data-cue="${i}"><div class="dn">${i ? esc(f.format(d)) : "Today"}</div><div class="dd">${esc(g.format(d))}</div>${evs.map(([t, n]) => `<div class="ev">${esc(n || t)}${n ? `<i>${esc(t)}</i>` : ""}</div>`).join("")}<div class="ev wx">${WX[i]}</div></div>`; }).join("")}</div>`);
    },
    say: () => "Here's your week. Today's clear. Tomorrow's the busy one: work, the dentist, and dinner with Ava. Then work again, your cleaning with Doctor Patel, and the gym. Work the day after, the Saturday Market maybe on Saturday, and a reminder to call Grandpa on Sunday.",
    cues: ["Today", "Tomorrow", "Then work", "cleaning", "day after", "Saturday", "Grandpa"],
  },
};
let bigOpen = false;
function openBig(kind) {
  const b = $("big"); b.innerHTML = `<div class="pw" style="--dx:0px"><button class="x" type="button" aria-label="Close">&times;</button>${BIG[kind].build()}</div>`;
  b.hidden = false; bigOpen = true; document.querySelector(".ui").classList.add("bigmode");
  b.querySelector(".x").addEventListener("click", closeBig);
  return b;
}
function closeBig() {
  if (!bigOpen) return; bigOpen = false; document.querySelector(".ui").classList.remove("bigmode");
  const w = $("big").firstElementChild; if (w) { w.classList.add("out"); setTimeout(() => { if (!bigOpen) $("big").hidden = true; }, 380); }
}
$("big").addEventListener("pointerdown", (e) => e.stopPropagation());
// the core glides between its home in the middle and the top corner
let coreCur = null, lastT = performance.now();
const stageR = () => { const r = stageEl().getBoundingClientRect(); return { cx: r.left + r.width / 2, cy: r.top + r.height / 2, m: Math.min(r.width, r.height) }; };
const cornerR = () => { const m = Math.min(190, innerWidth * 0.32); return { cx: innerWidth - m * 0.55, cy: 40 + m * 0.42, m }; };
window.__coreRect = () => coreCur;
(function glide(t) {
  const dt = Math.min((t - lastT) / 1000, 0.05); lastT = t;
  const to = bigOpen ? cornerR() : stageR();
  if (!coreCur) coreCur = { ...to };
  const k = 1 - Math.exp(-dt * 3.2);
  coreCur.cx += (to.cx - coreCur.cx) * k; coreCur.cy += (to.cy - coreCur.cy) * k; coreCur.m += (to.m - coreCur.m) * k;
  if (mode === "interface") layoutBurst();
  requestAnimationFrame(glide);
})(performance.now());

// ---- mute: tap the core (or say "mute") -> solid red, frozen, not listening. Tap again to wake it. ----
PALETTES.muted = { hot: "#ffd9d2", mid: "#ff2323", edge: "#b80000", ring: "#ff3b3b" };
let muted = false, freezeT = null, rec = null;
const topState = document.querySelector(".ui-top span:last-child"); if (topState) topState.classList.add("st");
function setMuted(on) {
  muted = on; runId++; try { speechSynthesis.cancel(); } catch {} try { recA && recA.abort(); } catch {}
  speaking = false; clearTimeout(freezeT);
  document.body.classList.toggle("muted", on);
  if (topState) topState.textContent = on ? "Muted" : "Online";
  if (on) { setPalette("muted"); setState("Muted"); caption("Muted. I'm not listening. Tap me when you need me.", 999);
    freezeT = setTimeout(() => { window.__frozen = true; }, 350); }
  else { window.__frozen = false; setPalette("nova"); setState("Listening"); listen(); }
}
window.__tap = () => setMuted(!muted);
["chips", "ask", "big"].forEach(id => $(id).addEventListener("pointerup", (e) => e.stopPropagation()));
// when the core is up in the corner, tapping it there works too
addEventListener("pointerup", (e) => { if (!bigOpen || !coreCur || e.target.closest("#big, form, .chips")) return;
  if (Math.hypot(e.clientX - coreCur.cx, e.clientY - coreCur.cy) < coreCur.m * 0.35) window.__tap(); });
const MUTE = /\b(mute|stop listening|go quiet|be quiet|quiet mode)\b/i, UNMUTE = /\b(unmute|start listening|wake up|you can listen)\b/i;

// ---- asking: type, tap a suggestion, or use the mic ----
const SUGGEST = ["Any new emails?", "Read me Ava's email", "Did anyone call?", "Do I need a jacket?", "What's my week look like?", "Catch me up"];
$("chips").innerHTML = SUGGEST.map(s => `<button type="button">${esc(s)}</button>`).join("");
$("chips").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) answer(b.textContent); });
$("ask").addEventListener("submit", (e) => { e.preventDefault(); const q = $("q").value.trim(); if (q) { $("q").value = ""; answer(q); } });
$("chips").addEventListener("pointerdown", (e) => e.stopPropagation());
$("ask").addEventListener("pointerdown", (e) => e.stopPropagation());
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let recA = null, micBlocked = false;
const ear = document.createElement("span"); ear.className = "ear"; ear.hidden = true;
document.querySelector(".ui-top").appendChild(ear);
function hint(t) { ear.textContent = t; ear.hidden = !t; }
// always listening (no typing): hears a question, answers it; ignores what it hears while it is talking
function listen() {
  if (!SR || muted || recA || micBlocked) return;
  const r = new SR(); recA = r; r.lang = "en-US"; r.continuous = true; r.interimResults = false;
  r.onresult = (e) => { const res = e.results[e.results.length - 1]; if (!res.isFinal) return;
    const t = res[0].transcript.trim(); if (!t || speaking || muted || enrolling) return; heard(t); };
  r.onerror = (e) => { if (e.error === "not-allowed" || e.error === "service-not-allowed") { micBlocked = true; hint("Allow the microphone so I can hear you"); } };
  r.onend = () => { recA = null; if (!muted && !micBlocked) setTimeout(listen, 250); };
  try { r.start(); } catch { recA = null; }
}
if (!SR) hint("Voice needs Edge or Chrome");

// =====================================================================
// VOICE ID: Ultron only answers Kyler. A one-time setup (read three lines out loud) saves a
// voiceprint on this device only (never sent anywhere). Speech that doesn't match is ignored.
// It's a lightweight sound-of-your-voice match, not bank-grade security.
// =====================================================================
const VID_KEY = "ultron.voiceprint.v1";
let vp = null; try { vp = JSON.parse(localStorage.getItem(VID_KEY) || "null"); } catch {}
let enrolling = false, an = null, actx = null, td, fd, melFB, frames = [], noise = 1e-3, sr = 48000;
const hz2mel = (f) => 2595 * Math.log10(1 + f / 700), mel2hz = (m) => 700 * (10 ** (m / 2595) - 1);
const FN = 1024;
function makeMel() {
  const n = 26, lo = hz2mel(80), hi = hz2mel(7600), bins = FN / 2;
  const pts = [...Array(n + 2)].map((_, i) => mel2hz(lo + (hi - lo) * i / (n + 1)) * FN / sr);
  return [...Array(n)].map((_, m) => { const a = pts[m], b = pts[m + 1], c = pts[m + 2], w = new Float32Array(bins);
    for (let k = 0; k < bins; k++) w[k] = k < a || k > c ? 0 : k <= b ? (k - a) / (b - a || 1) : (c - k) / (c - b || 1); return w; });
}
const HANN = Float32Array.from({ length: FN }, (_, i) => 0.5 - 0.5 * Math.cos(2 * Math.PI * i / (FN - 1)));
function power(x) {   // radix-2 FFT power spectrum of one windowed frame
  const re = new Float32Array(FN), im = new Float32Array(FN);
  for (let i = 0; i < FN; i++) re[i] = x[i] * HANN[i];
  for (let i = 1, j = 0; i < FN; i++) { let bit = FN >> 1; for (; j & bit; bit >>= 1) j ^= bit; j ^= bit; if (i < j) { [re[i], re[j]] = [re[j], re[i]]; } }
  for (let len = 2; len <= FN; len <<= 1) { const ang = -2 * Math.PI / len, wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < FN; i += len) { let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) { const a = i + k, b = a + len / 2, tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti; const nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr; } } }
  const p = new Float32Array(FN / 2); for (let k = 0; k < FN / 2; k++) p[k] = re[k] * re[k] + im[k] * im[k]; return p;
}
async function startEar() {
  if (an) return true;
  try {
    const st = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false } });
    actx = new (window.AudioContext || window.webkitAudioContext)(); sr = actx.sampleRate; melFB = makeMel();
    const src = actx.createMediaStreamSource(st);
    an = actx.createScriptProcessor(4096, 1, 1);   // hands over every sample, even when the page is busy drawing
    an.onaudioprocess = (ev) => { const x = ev.inputBuffer.getChannelData(0); const t = performance.now();
      for (let o = 0; o + FN <= x.length; o += FN / 2) analyse(x.subarray(o, o + FN), t - (x.length - o) / sr * 1000); };
    const mute = actx.createGain(); mute.gain.value = 0;
    src.connect(an); an.connect(mute); mute.connect(actx.destination);
    return true;
  } catch { return false; }
}
function analyse(x, now) {
  let e = 0; for (let i = 0; i < FN; i++) e += x[i] * x[i]; e /= FN;
  noise = e < noise ? noise * 0.8 + e * 0.2 : noise * 1.002;
  const voiced = e > noise * 8 && e > 2e-6;
  if (!voiced) { frames.push({ t: now, v: false }); trim(now); return; }
  const pw = power(x), mel = melFB.map(w => { let s = 0; for (let k = 0; k < w.length; k++) s += w[k] * pw[k]; return Math.log(s + 1e-10); });
  const c = []; for (let k = 1; k <= 12; k++) { let s = 0; for (let m = 0; m < 26; m++) s += mel[m] * Math.cos(Math.PI * k * (m + 0.5) / 26); c.push(s); }
  let best = 0, lag = 0; const L0 = Math.floor(sr / 400), L1 = Math.floor(sr / 70), N = FN - L1;
  let e0 = 0; for (let i = 0; i < N; i++) e0 += x[i] * x[i];
  for (let L = L0; L <= L1; L++) { let s = 0, e1 = 0; for (let i = 0; i < N; i++) { s += x[i] * x[i + L]; e1 += x[i + L] * x[i + L]; } const r = s / Math.sqrt(e0 * e1 + 1e-12); if (r > best) { best = r; lag = L; } }
  frames.push({ t: now, v: true, c, p: best > 0.55 ? sr / lag : 0, s: speaking });
  trim(now);
}
function trim(now) { while (frames.length && now - frames[0].t > 15000) frames.shift(); }
function printOf(fs) {
  const v = fs.filter(f => f.v && !f.s); if (v.length < 40) return null;
  const m = Array(12).fill(0), sd = Array(12).fill(0);
  v.forEach(f => f.c.forEach((x, i) => m[i] += x / v.length));
  v.forEach(f => f.c.forEach((x, i) => sd[i] += (x - m[i]) ** 2 / v.length));
  const ps = v.map(f => f.p).filter(Boolean).sort((a, b) => a - b);
  return { m, sd: sd.map(Math.sqrt), p: ps.length > 5 ? ps[ps.length >> 1] : 0, n: v.length };
}
function vdist(a, b, scale) {
  let d = 0; for (let i = 0; i < 12; i++) d += ((a.m[i] - b.m[i]) / (scale[i] + 1e-3)) ** 2;
  d = Math.sqrt(d / 12);
  if (a.p && b.p) d += 1.5 * Math.abs(Math.log(a.p / b.p));
  return d;
}
const wait2 = (ms) => new Promise(r => setTimeout(r, ms));
// one line read aloud: wait for enough voice followed by a pause
async function captureLine(maxMs = 14000) {
  const t0 = performance.now();
  while (performance.now() - t0 < maxMs) {
    await wait2(150);
    const fs = frames.filter(f => f.t >= t0), voiced = fs.filter(f => f.v && !f.s);
    const lastV = voiced.length ? voiced[voiced.length - 1].t : 0;
    if (voiced.length > 140 && performance.now() - lastV > 800) return fs;
  }
  return frames.filter(f => f.t >= t0);
}
const LINES = [
  "Ultron, it's me. Remember the sound of my voice.",
  "The quick brown fox jumps over the lazy dog near the river bank.",
  "Check my calendar, read my email, and tell me the weather in Eugene.",
];
async function enroll() {
  if (!(await startEar())) { hint("Voice ID needs the microphone"); return false; }
  enrolling = true; runId++; clearPanels();
  const b = openBig("voice"); await wait2(400);
  const say1 = "Before we start, I need to learn your voice. Read each line on the screen out loud, at your normal volume.";
  await speakPiece(say1, () => {}, runId); speaking = false; await wait2(400);
  const parts = [];
  let tries = 0;
  for (let i = 0; i < LINES.length && tries < 7; i++, tries++) {
    b.querySelectorAll(".rw").forEach((r, k) => { r.classList.toggle("hot", k === i); r.classList.toggle("in", k <= i); });
    const fs = await captureLine(); const pr = printOf(fs);
    if (pr) parts.push(pr); else { i--; const t = "I didn't quite catch that. Try that line again."; await speakPiece(t, () => {}, runId); speaking = false; }
    if (parts.length >= 3) break;
  }
  if (parts.length < 2) { enrolling = false; closeBig(); hint("Voice setup didn't finish. Say: learn my voice"); return false; }
  const all = printOf(frames.filter(f => f.v && !f.s).slice(-600)) || parts[0];
  const scale = all.sd;
  let worst = 0;
  parts.forEach((pr, i) => { const rest = parts.filter((_, k) => k !== i); const m = Array(12).fill(0); rest.forEach(r => r.m.forEach((x, j) => m[j] += x / rest.length));
    const ps = rest.map(r => r.p).filter(Boolean); worst = Math.max(worst, vdist(pr, { m, p: ps.length ? ps.reduce((a, b) => a + b) / ps.length : 0 }, scale)); });
  const m = Array(12).fill(0); parts.forEach(r => r.m.forEach((x, j) => m[j] += x / parts.length));
  const ps = parts.map(r => r.p).filter(Boolean);
  vp = { m, p: ps.length ? ps.reduce((a, b) => a + b) / ps.length : 0, scale, thr: Math.max(0.55, worst * 1.8) };
  try { localStorage.setItem(VID_KEY, JSON.stringify(vp)); } catch {}
  b.querySelectorAll(".rw").forEach(r => { r.classList.add("in"); r.classList.remove("hot"); });
  const t = "Got it. From now on, I'll only answer to you."; await speakPiece(t, () => {}, runId); speaking = false;
  closeBig(); enrolling = false; setState("Listening"); return true;
}
BIG.voice = { test: /^$/, build: () => `<div class="vid">${panel("ID", "Voice ID", "Read each line out loud", rows(LINES.map((l, i) => [String(i + 1).padStart(2, "0"), l, "", ""])))}</div>`, say: () => "", cues: [] };
let lastHeard = performance.now();
function isKyler() {
  if (!vp || !an) return true;                        // no voiceprint yet: answer anyone
  const now = performance.now(), from = Math.max(lastHeard, now - 9000);
  const pr = printOf(frames.filter(f => f.t >= from)) || printOf(frames.filter(f => f.t >= now - 4000));
  lastHeard = now;
  if (!pr) return true;                               // too short to judge (like "mute"): let it through
  const d = vdist(pr, vp, vp.scale); window.__lastVid = d;
  return d <= vp.thr;
}
const RELEARN = /\b(learn|relearn|re-?learn) my voice\b|\bvoice (id|setup) again\b/i, FORGET = /\bforget my voice\b/i;
function heard(t) {
  if (!isKyler()) { hint("Not your voice, ignored"); setTimeout(() => hint(""), 2200); return; }
  if (RELEARN.test(t)) { enroll(); return; }
  if (FORGET.test(t)) { vp = null; try { localStorage.removeItem(VID_KEY); } catch {} const x = "Done. I'll answer anyone until you set up your voice again."; const r = ++runId; speakPiece(x, () => {}, r).then(() => { speaking = false; }); return; }
  answer(t);
}
window.__vid = { startEar, printNow: (ms) => printOf(frames.filter(f => f.t >= performance.now() - ms)), vdist, get vp() { return vp; }, set vp(v) { vp = v; }, enroll, isKyler, frames: () => frames };

window.__ask = answer;   // used by tests
setPalette("nova");
setTimeout(() => { const t = greeting() + ". All systems are online. What can I help you with, sir?"; speakPiece(t, (i) => caption(t, i), runId).then(async () => { speaking = false; setState("Listening");
  if (!vp && !new URLSearchParams(location.search).has("novid")) await enroll(); else startEar(); listen(); }); }, 600);
// browsers only allow the mic / voice after a first touch: any tap also starts listening
addEventListener("pointerdown", () => { if (actx && actx.state === "suspended") actx.resume(); if (micBlocked) { micBlocked = false; hint(""); } listen(); }, { once: false, passive: true });
}
"""

out = src.replace("<title>Ultron Start-up</title>", "<title>Ultron Panels Lab</title>")
out = out.replace('<div class="desk"', '<div id="panels-flag" hidden></div>\n<div class="desk"', 1)
out = out.replace('!!document.getElementById("lab-flag")', '!!document.getElementById("lab-flag") || !!document.getElementById("panels-flag")', 1)
old = "const cx = r.left + r.width / 2, cy = r.top + r.height / 2, m = Math.min(r.width, r.height);"
assert old in out
out = out.replace(old, "const o = window.__coreRect && window.__coreRect(); const cx = o ? o.cx : r.left + r.width / 2, cy = o ? o.cy : r.top + r.height / 2, m = o ? o.m : Math.min(r.width, r.height);")
for a, b in [
    ("if (mode === \"interface\") { burstFrame(now, dt); requestAnimationFrame(frame); return; }",
     "if (mode === \"interface\") { if (!window.__frozen) burstFrame(now, dt); else composer.render(); requestAnimationFrame(frame); return; }"),
    ("if (drag.moved < 6) wordPulse(0.8);", "if (drag.moved < 6) (window.__tap ? window.__tap() : wordPulse(0.8));"),
]:
    assert a in out, a
    out = out.replace(a, b)
out = out.replace("</style>", CSS + "</style>", 1)
assert out.count(STACK) == 2
out = out.replace(STACK, LEFT, 1).replace(STACK, RIGHT, 1)
out = out.replace('<form class="stage-foot" id="say-form">', STAGE_EXTRA + '<form class="stage-foot" id="say-form">', 1)
head, tail = out.rsplit("</script>", 1)
out = head + JS + "</script>" + tail
(HERE / "panels-lab.html").write_text(out)
print("wrote panels-lab.html")
