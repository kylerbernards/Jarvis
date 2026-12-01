"""Everything Ultron is connected to, as one graph for the "show me my brain" view.

Each source is read-only and fails on its own: a source that errors or is slow is simply
left out, and the brain still opens. Slow sources are fetched in parallel; email and
Spotify are cached for a few minutes, while the calendar is read live every time so
Kyler's own edits on the iPhone show up straight away.
"""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from email.utils import parseaddr
from datetime import datetime
from typing import Any, Callable

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 10  # seconds the brain waits for the slowest source
MAIL_TTL = 600      # email contacts don't need to be fresher than 10 minutes
SPOTIFY_TTL = 180
PC_TTL = 1800       # file names on the PC change slowly
PC_MAX_NODES = 150
PC_PER_FOLDER = 30   # one busy folder (Downloads) shouldn't crowd out the rest of the map
PC_SKIP = re.compile(r"\.(exe|msi|tmp|crdownload|part|lnk|ini)$|^~\$|^desktop\.ini$", re.I)  # installers and temp files aren't "your stuff"
AUTOMATED = re.compile(r"no-?reply|do-?not-?reply|notifications?@|mailer-daemon|newsletter|marketing|"
                       r"^(info|news|alerts?|support|hello|team|billing|receipts?|updates?)@", re.I)
GROK = re.compile(r"\bgrok\b|x\.ai\b", re.I)
COMMON = {"the", "and", "for", "with", "my", "mix", "hits", "songs", "song", "playlist", "music", "liked",
          "your", "this", "that", "from", "new", "best", "top", "radio", "vibes", "chill"}


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def _short(text: str, n: int = 42) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 2].rsplit(" ", 1)[0] + "…"


def _day(iso: str) -> str:
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return f"{d:%b} {d.day}"
    except ValueError:
        return ""


def _cached(svc: Any, key: str, ttl: float, fn: Callable[[], Any]) -> Any:
    cache = svc.__dict__.setdefault("_brain_cache", {})
    hit = cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    value = fn()
    cache[key] = (time.time() + ttl, value)
    return value


def fetch(svc: Any) -> dict:
    """Read every outside source at once; whatever isn't back within FETCH_TIMEOUT is skipped."""
    jobs: dict[str, Callable[[], Any]] = {"calendar": lambda: svc.calendar_events(days_back=7, days_ahead=30)}
    if svc.canvas.configured:
        jobs["courses"] = svc.canvas.courses
        jobs["upcoming"] = lambda: svc.canvas.upcoming(14)
        jobs["missing"] = svc.canvas.missing
        jobs["graded"] = lambda: svc.canvas.recent_grades(14)
    if getattr(svc, "mail", None) is not None:
        jobs["mail"] = lambda: _cached(svc, "mail", MAIL_TTL,
                                       lambda: svc.mail.list_messages("INBOX", unread_only=False, limit=80))
    if svc.spotify.connected:
        jobs["spotify"] = lambda: _cached(svc, "spotify", SPOTIFY_TTL, lambda: {
            "now": svc.spotify.now_playing(), "playlists": svc.spotify.my_playlists(),
            "recent": svc.spotify.recently_played(20)})
    if svc.pc.online():
        jobs["pc"] = lambda: _cached(svc, "pc", PC_TTL, lambda: _pc_map(svc))
    jobs["lessons"] = lambda: svc.store.lessons(40)
    jobs["weather"] = lambda: _cached(svc, "weather", 1800, lambda: svc._week_weather_fn()[:8])
    jobs["news"] = lambda: _cached(svc, "news", 1800, lambda: svc._news_fn())
    out: dict[str, Any] = {}
    pool = ThreadPoolExecutor(max_workers=len(jobs))
    futures = {pool.submit(fn): name for name, fn in jobs.items()}
    done, _ = wait(futures, timeout=FETCH_TIMEOUT)
    for f in done:
        try:
            out[futures[f]] = f.result()
        except Exception:
            log.warning("%s left out of the brain view", futures[f], exc_info=True)
    pool.shutdown(wait=False, cancel_futures=True)
    return out


def build(svc: Any, g: dict) -> dict:
    data = fetch(svc)
    for name, step in (("Canvas", _canvas), ("calendar", _calendar), ("email", _mail),
                       ("Spotify", _spotify), ("Telegram", _telegram), ("PC files", _pc_files),
                       ("lessons", _lessons), ("weather and news", _outside), ("trading", _trading)):
        try:
            step(svc, g, data)
        except Exception:
            log.warning("%s left out of the brain view", name, exc_info=True)
    return g


def _hubs(g: dict, min_len: int = 4) -> list[tuple[str, str]]:
    """(squashed label, id) of classes and folders, for linking things that mention them."""
    return [(_squash(n["label"]), n["id"]) for n in g["nodes"]
            if (n["kind"] in ("folder", "course") or n.get("hub"))
            and not str(n["id"]).endswith(":") and not str(n["id"]).startswith(("mem:", "cal:", "mail:", "sp:", "tg:", "pc:", "ls:", "wx:", "news:"))
            and len(_squash(n["label"])) >= min_len]


def _link_mentions(g: dict, node_id: str, text: str, hubs: list[tuple[str, str]], limit: int = 2) -> None:
    t, made = _squash(text), 0
    for key, nid in hubs:
        if key in t:
            g["links"].append({"source": nid, "target": node_id})
            made += 1
            if made >= limit:
                return


def _canvas(svc: Any, g: dict, data: dict) -> None:
    """Classes join the vault folder or hub note with the same name, so "show me MATH 241"
    brings notes, grade, due work and graded work up together."""
    courses = data.get("courses") or []
    if not courses:
        return
    code_re = re.compile(r"\b([A-Z]{2,4})\s*(\d{3}[A-Z]?)\b")
    vault = {}
    for n in g["nodes"]:
        if n["kind"] == "folder" or n.get("hub"):
            vault.setdefault(_squash(n["label"]), n)
    hub = "canvas:"
    g["nodes"].append({"id": hub, "label": "Canvas", "kind": "folder", "folder": ""})
    by_name = {}
    for c in courses:
        m = code_re.search(c.get("code") or "") or code_re.search(c.get("name") or "")
        short = f"{m.group(1)} {m.group(2)}" if m else (c.get("code") or c["name"])
        score = c.get("score") if isinstance(c.get("score"), (int, float)) else None
        grade = " ".join(x for x in (c.get("grade") or "", f"({score:g}%)" if score is not None else "") if x)
        about = f"{c['name']} on Canvas." + (f" Current grade {grade}." if grade else "")
        node = vault.get(_squash(short))
        if node is not None:
            node["extra"] = about
        else:
            node = {"id": f"canvas:c:{c['id']}", "label": short, "kind": "course", "hub": True,
                    "folder": "Canvas", "text": about}
            g["nodes"].append(node)
        g["links"].append({"source": hub, "target": node["id"]})
        by_name[c["name"]] = node
        if grade:
            gid = f"canvas:g:{c['id']}"
            g["nodes"].append({"id": gid, "label": f"{short} grade: {c.get('grade') or f'{score:g}%'}", "kind": "grade",
                               "folder": short, "text": f"Your current grade in {c['name']} is {grade}."})
            g["links"].append({"source": node["id"], "target": gid})
    seen = {n["id"] for n in g["nodes"]}
    work = [(a, False) for a in data.get("upcoming") or []] + [(a, True) for a in data.get("missing") or []]
    for a, missing in work:
        parent = by_name.get(a.get("course", ""))
        aid = f"canvas:a:{a.get('course', '')}:{a.get('title', '')}"
        if aid in seen:
            continue
        seen.add(aid)
        pts = a.get("points")
        text = (f"Missing. It was due {a.get('due_text') or 'earlier'}." if missing
                else f"Due {a.get('due_text') or 'soon'}.")
        if isinstance(pts, (int, float)):
            text += f" Worth {pts:g} points."
        g["nodes"].append({"id": aid, "label": a.get("title") or "Untitled", "kind": "assignment",
                           "folder": parent["label"] if parent else "Canvas", "text": text,
                           "due": a.get("due"), "missing": missing})
        g["links"].append({"source": parent["id"] if parent else hub, "target": aid})
    for r in (data.get("graded") or [])[:20]:
        parent = by_name.get(r.get("course", ""))
        rid = f"canvas:r:{r.get('course', '')}:{r.get('title', '')}"
        if rid in seen:
            continue
        seen.add(rid)
        pts = r.get("points")
        score = f"{r['score']:g}" + (f" out of {pts:g}" if isinstance(pts, (int, float)) else "")
        g["nodes"].append({"id": rid, "label": f"{r.get('title')}: {r['score']:g}" + (f"/{pts:g}" if isinstance(pts, (int, float)) else ""),
                           "kind": "grade", "folder": parent["label"] if parent else "Canvas",
                           "text": f"Graded {_day(r.get('graded_at', ''))}: {score}."})
        g["links"].append({"source": parent["id"] if parent else hub, "target": rid})


def _calendar(svc: Any, g: dict, data: dict) -> None:
    """The last week and next month of events. An event naming a class or folder
    ("MATH 241 midterm") also links to it."""
    events = data.get("calendar") or []
    if not events:
        return
    hubs = _hubs(g)
    hub = "cal:"
    g["nodes"].append({"id": hub, "label": "Calendar", "kind": "folder", "folder": ""})
    seen: set[str] = set()
    for e in sorted(events, key=lambda e: str(e.get("start") or ""))[:120]:
        eid = f"cal:{e.get('uid')}:{e.get('start')}"
        if eid in seen:
            continue
        seen.add(eid)
        try:
            when = svc._when_text(e.get("start"), e.get("end"))
        except Exception:
            when = str(e.get("start") or "")
        text = when + "."
        if e.get("location"):
            text += f" At {e['location']}."
        if e.get("calendar"):
            text += f" On your {e['calendar']} calendar."
        if e.get("made_by_ultron"):
            text += " I added this one."
        title = e.get("title") or "Untitled event"
        g["nodes"].append({"id": eid, "label": title, "kind": "event", "folder": "Calendar",
                           "text": text, "start": str(e.get("start") or "")})
        g["links"].append({"source": hub, "target": eid})
        _link_mentions(g, eid, title, hubs, limit=1)


def _mail(svc: Any, g: dict, data: dict) -> None:
    """People who email Kyler (not newsletters or no-reply senders), plus Grok reports."""
    msgs = data.get("mail") or []
    if not msgs:
        return
    people: dict[str, dict] = {}
    reports = []
    for m in msgs:  # newest first
        name, addr = parseaddr(m.get("from", ""))
        addr = addr.lower()
        if GROK.search(m.get("from", "")) or GROK.search(m.get("subject", "")):
            reports.append(m)
            continue
        if not addr or AUTOMATED.search(addr):
            continue
        p = people.setdefault(addr, {"name": name.strip('" ') or addr.split("@")[0], "n": 0, "last": m})
        p["n"] += 1
    if people:
        hub = "mail:"
        g["nodes"].append({"id": hub, "label": "Contacts", "kind": "folder", "folder": ""})
        events = [n for n in g["nodes"] if n["kind"] == "event"]
        for addr, p in sorted(people.items(), key=lambda kv: -kv[1]["n"])[:25]:
            cid = f"mail:{addr}"
            last = p["last"]
            day = _day(last.get("date", ""))
            text = (f"{p['n']} recent email{'s' if p['n'] != 1 else ''}. Latest: \"{last.get('subject', '')}\""
                    + (f", {day}." if day else "."))
            g["nodes"].append({"id": cid, "label": p["name"], "kind": "contact", "folder": "Contacts", "text": text})
            g["links"].append({"source": hub, "target": cid})
            first = p["name"].split()[0].lower() if p["name"].split() else ""
            if len(first) >= 3 and "@" not in first:
                for ev in events:  # "Dinner with Sam" links to Sam
                    if re.search(rf"\b{re.escape(first)}\b", ev["label"].lower()):
                        g["links"].append({"source": cid, "target": ev["id"]})
    if reports:
        hub = "grok:"
        g["nodes"].append({"id": hub, "label": "Grok reports", "kind": "folder", "folder": ""})
        for m in reports[:8]:
            rid = f"grok:{m.get('uid')}"
            day = _day(m.get("date", ""))
            g["nodes"].append({"id": rid, "label": _short(m.get("subject") or "Grok report"), "kind": "report",
                               "folder": "Grok reports",
                               "text": (f"From {day}. " if day else "") + (m.get("snippet") or "")})
            g["links"].append({"source": hub, "target": rid})


LOSS = re.compile(r"(^|[\s(])-\s?\$?\d|\bloss|\blost\b|\bdown\b", re.I)
GAIN = re.compile(r"(^|[\s(])\+\s?\$?\d|\bprofit|\bgain|\bwon\b|\bup\b", re.I)


def _trading(svc: Any, g: dict, data: dict) -> None:
    """The trading solar system: "Trading" in the middle, a planet per Grok bot, a moon per remembered trade."""
    try:
        svc.sync_bot_trades()  # pick up new reports first (at most every couple of minutes)
    except Exception:
        log.warning("trade sync skipped", exc_info=True)
    trades = svc.store.trades(limit=150)
    if not trades:
        return
    hub = "trading:"
    g["nodes"].append({"id": hub, "label": "Trading", "kind": "folder", "folder": ""})
    bots: dict[str, str] = {}
    for t in trades:
        name = t.get("bot") or "Grok bot"
        if name not in bots:
            bots[name] = f"trading:bot:{_squash(name)}"
            g["nodes"].append({"id": bots[name], "label": _short(name), "kind": "folder", "folder": "Trading"})
            g["links"].append({"source": hub, "target": bots[name]})
        res = t.get("result", "")
        pl = "loss" if LOSS.search(res) else "gain" if GAIN.search(res) else ""
        label = " ".join(x for x in (t.get("side", ""), t.get("size", ""), t.get("asset", "")) if x) or "Trade"
        text = ". ".join(x for x in (
            f"{t.get('ts', '')}".strip(), " ".join(y for y in (t.get("side", ""), t.get("size", ""), t.get("asset", ""),
                                                                  f"at {t['price']}" if t.get("price") else "") if y),
            f"Result: {res}" if res else "", t.get("note", "")) if x)
        tid = f"trading:{t['id']}"
        g["nodes"].append({"id": tid, "label": _short(label), "kind": "trade", "folder": "Trading",
                           "pl": pl, "text": text})
        g["links"].append({"source": bots[name], "target": tid})


def _spotify(svc: Any, g: dict, data: dict) -> None:
    sp = data.get("spotify")
    if not sp:
        return
    hub = "sp:"
    g["nodes"].append({"id": hub, "label": "Spotify", "kind": "folder", "folder": ""})
    now = sp.get("now") or {}
    if now.get("playing") and now.get("text"):
        g["nodes"].append({"id": "sp:now", "label": "Now playing: " + _short(now.get("title") or now["text"], 30),
                           "kind": "music", "folder": "Spotify",
                           "text": f"Playing {now['text']}" + (f" on {now['device']}." if now.get("device") else ".")})
        g["links"].append({"source": hub, "target": "sp:now"})
    words_of = lambda s: {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) >= 3 and w not in COMMON}
    others = [n for n in g["nodes"] if n["kind"] in ("note", "event") and not str(n["id"]).startswith("mem:")]
    for p in (sp.get("playlists") or [])[:15]:
        pid = f"sp:pl:{p.get('uri')}"
        n = p.get("tracks")
        g["nodes"].append({"id": pid, "label": p.get("name") or "Playlist", "kind": "music", "folder": "Spotify",
                           "text": f"Playlist" + (f" with {n} songs." if isinstance(n, int) else ".")})
        g["links"].append({"source": hub, "target": pid})
        mine, made = words_of(p.get("name") or ""), 0
        for o in others:  # "Gym Hits" links to the Gym routine note and the Gym event
            if mine and mine & words_of(o["label"]):
                g["links"].append({"source": pid, "target": o["id"]})
                made += 1
                if made >= 2:
                    break
    artists: dict[str, list[str]] = {}
    for t in sp.get("recent") or []:
        song, _, who = str(t).rpartition(" by ")
        if song and who:
            artists.setdefault(who.split(", ")[0], [])
            if song not in artists[who.split(", ")[0]]:
                artists[who.split(", ")[0]].append(song)
    for who, songs in sorted(artists.items(), key=lambda kv: -len(kv[1]))[:8]:
        aid = f"sp:ar:{_squash(who)}"
        g["nodes"].append({"id": aid, "label": who, "kind": "music", "folder": "Spotify",
                           "text": "Lately you played " + ", ".join(songs[:4]) + "."})
        g["links"].append({"source": hub, "target": aid})


def _telegram(svc: Any, g: dict, data: dict) -> None:
    """Recent conversations with Ultron on Telegram, newest first."""
    rows = svc.store._all("SELECT role, content, created_at FROM messages WHERE channel = 'telegram' "
                          "ORDER BY id DESC LIMIT 40")
    pairs, reply = [], None
    for r in rows:  # newest first: an assistant reply comes before the message it answered
        if r["role"] == "assistant":
            reply = r
        elif r["role"] == "user":
            pairs.append((r, reply))
            reply = None
    if not pairs:
        return
    hub = "tg:"
    g["nodes"].append({"id": hub, "label": "Telegram", "kind": "folder", "folder": ""})
    hubs = _hubs(g)
    for i, (q, a) in enumerate(pairs[:12]):
        tid = f"tg:{i}"
        text = f"You said: {_short(q['content'], 220)}" + (f" I replied: {_short(a['content'], 260)}" if a else "")
        day = _day(q.get("created_at", ""))
        g["nodes"].append({"id": tid, "label": _short(q["content"], 36), "kind": "chat", "folder": "Telegram",
                           "text": (f"On {day}. " if day else "") + text})
        g["links"].append({"source": hub, "target": tid})
        _link_mentions(g, tid, q["content"], hubs, limit=1)


def _pc_map(svc: Any) -> dict:
    """Folder and file names (never contents) from the PC's Desktop, Documents and Downloads,
    via the read-only map_files PC action."""
    import json

    raw = svc.pc.run("map_files", {"target": "", "value": 300, "destination": ""}, wait=8)
    data = json.loads(raw)  # an offline or refused PC answers with a sentence, which is skipped
    if not isinstance(data, dict) or "folders" not in data:
        raise ValueError("unexpected map_files answer")
    return data


def _pc_files(svc: Any, g: dict, data: dict) -> None:
    pc = data.get("pc")
    if not pc or not pc.get("folders"):
        return
    hub = "pc:"
    g["nodes"].append({"id": hub, "label": "PC files", "kind": "folder", "folder": ""})
    hubs, made = _hubs(g), 0
    for top in pc["folders"]:
        name = top.get("name") or "Folder"
        tid = f"pc:{name}"
        items = [i for i in (top.get("items") or []) if i.get("dir") or not PC_SKIP.search(str(i.get("name", "")))]
        items = sorted(items, key=lambda i: (not i.get("dir"),))[:PC_PER_FOLDER]  # folders first
        g["nodes"].append({"id": tid, "label": name, "kind": "pcfolder", "hub": True, "folder": "PC files",
                           "text": f"{name} on your PC has {len(items)} item{'s' if len(items) != 1 else ''} at the top level."})
        g["links"].append({"source": hub, "target": tid})
        for it in items:
            if made >= PC_MAX_NODES:
                return
            made += 1
            iid = f"{tid}/{it.get('name')}"
            kids = it.get("items") or []
            if it.get("dir"):
                text = f"A folder in {name}" + (f" with {len(kids)} item{'s' if len(kids) != 1 else ''}: " + ", ".join(k.get("name", "") for k in kids[:8]) + ("…" if len(kids) > 8 else "") if kids else "") + "."
            else:
                text = f"A file in {name}."
            g["nodes"].append({"id": iid, "label": _short(it.get("name") or "?", 36), "kind": "pcfolder" if it.get("dir") else "file",
                               "folder": f"PC / {name}", "text": text})
            g["links"].append({"source": tid, "target": iid})
            _link_mentions(g, iid, it.get("name") or "", hubs, limit=1)
            for k in kids:
                if made >= PC_MAX_NODES:
                    return
                if not _squash(k.get("name", "")) or (not k.get("dir") and PC_SKIP.search(str(k.get("name", "")))):
                    continue
                kid_id = f"{iid}/{k.get('name')}"
                made += 1
                g["nodes"].append({"id": kid_id, "label": _short(k.get("name") or "?", 36), "kind": "pcfolder" if k.get("dir") else "file",
                                   "folder": f"PC / {name} / {it.get('name')}",
                                   "text": f"A {'folder' if k.get('dir') else 'file'} in {name} / {it.get('name')}."})
                g["links"].append({"source": iid, "target": kid_id})
                _link_mentions(g, kid_id, k.get("name") or "", hubs, limit=1)


def _lessons(svc: Any, g: dict, data: dict) -> None:
    """What Ultron has learned from its own mistakes and from Kyler's feedback."""
    rows = data.get("lessons") or []
    if not rows:
        return
    hub = "ls:"
    g["nodes"].append({"id": hub, "label": "What I've learned", "kind": "folder", "folder": ""})
    hubs = _hubs(g)
    for r in rows[:30]:
        lid = f"ls:{r.get('id')}"
        day = _day(r.get("created_at", ""))
        how = "from your feedback" if str(r.get("source", "")).lower() in ("feedback", "user", "kyler") else "on my own"
        g["nodes"].append({"id": lid, "label": _short(r.get("lesson") or "", 42), "kind": "lesson", "folder": "What I've learned",
                           "text": f"{r.get('lesson', '')} (I learned this {how}" + (f", {day}" if day else "") + ".)"})
        g["links"].append({"source": hub, "target": lid})
        _link_mentions(g, lid, r.get("lesson") or "", hubs, limit=1)


def _outside(svc: Any, g: dict, data: dict) -> None:
    """The forecast for the next few days and today's headlines, cached for 30 minutes."""
    days, news = data.get("weather") or [], data.get("news") or []
    if days:
        hub = "wx:"
        g["nodes"].append({"id": hub, "label": "Weather", "kind": "folder", "folder": ""})
        events = [n for n in g["nodes"] if n["kind"] == "event"]
        for i, d in enumerate(days):
            wid = f"wx:{i}"
            t = d.get("temperature")
            temp = f"{t}\u00b0{d.get('unit', 'F')}" if t is not None else ""
            rain = d.get("rain_chance")
            text = (d.get("detail") or d.get("summary") or "").strip() or f"{d.get('summary', '')}."
            g["nodes"].append({"id": wid, "label": f"{d.get('name', 'Day')}: {temp}".strip(": ") + (f" {d.get('summary', '')}" if d.get("summary") and len(d.get("summary", "")) < 18 else ""),
                               "kind": "weather", "folder": "Weather",
                               "day": str(d.get("name", "")), "temp": temp, "sky": str(d.get("summary", "")),
                               "text": text + (f" {rain}% chance of rain." if rain and str(rain) not in text else "")})
            g["links"].append({"source": hub, "target": wid})
            name = str(d.get("name", "")).lower().replace(" night", "")
            if name and name not in ("tonight", "overnight"):
                for ev in events:  # a day's weather links to that day's events ("Thursday")
                    try:
                        if datetime.fromisoformat(str(ev.get("start"))).strftime("%A").lower() == name:
                            g["links"].append({"source": wid, "target": ev["id"]})
                    except ValueError:
                        pass
    if news:
        hub = "news:"
        g["nodes"].append({"id": hub, "label": "Headlines", "kind": "folder", "folder": ""})
        for i, n in enumerate(news[:6]):
            nid = f"news:{i}"
            g["nodes"].append({"id": nid, "label": _short(n.get("title") or "", 42), "kind": "news", "folder": "Headlines",
                               "text": (n.get("title") or "").strip() + "."})
            g["links"].append({"source": hub, "target": nid})
