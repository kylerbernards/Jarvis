"""Ultron's visual interface (the HUD): a full-screen page for the PC and iPhone.

The page itself is public (it holds no data). Everything it shows comes from the
token-protected endpoints below, using the same ULTRON_TOKEN as the launcher.

  GET  /hud                           the interface (start-up, core, pop-up panels, mute, voice ID)
  GET  /hud/{file}                    icons, app manifest
  GET  /hud/api/state                 everything the brief shows             [token]
  GET  /hud/api/panels                mail, calendar, reminders, weather      [token]
  GET  /hud/api/trades                profit-over-time chart data            [token]
  GET  /hud/api/week                  the next 7 days of events + weather     [token]
  GET  /hud/api/mail/{uid}            one email in full (stays unread)       [token]
  POST /hud/api/reminders/{uid}/done  tick off a reminder                    [token]
  GET  /hud/api/voice                 is Ultron's own voice set up?           [token]
  POST /hud/api/speak                 Ultron's voice + word timings          [token]
"""

from __future__ import annotations

import asyncio
import base64
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from .agent import Brain
from .agent import strip_record
from .voice import Voice, VoiceError

HUD_DIR = Path(__file__).parent / "hud"
STATE_CACHE_SECONDS = 45
FILES = {
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "apple-touch-icon.png": "image/png",
    "brain.js": "text/javascript",
    "trades.js": "text/javascript",
}
NO_CACHE = {"Cache-Control": "no-cache"}


def sender_name(raw: str) -> str:
    """'"Ava Martinez" <ava@x.com>' -> 'Ava Martinez' (falls back to the address)."""
    name = raw.split("<")[0].strip().strip('"').strip()
    if not name:
        m = re.search(r"<([^>]+)>", raw)
        name = (m.group(1) if m else raw).split("@")[0]
    return name


def _event(e: dict) -> dict:
    return {k: e.get(k) for k in ("uid", "title", "start", "end", "all_day", "location")}


def build_hud_router(brain: Brain, require_token: Callable, voice: Voice | None = None) -> APIRouter:
    svc = brain.svc
    router = APIRouter()
    voice = voice or Voice(svc.settings)

    @router.get("/hud/api/voice", dependencies=[Depends(require_token)])
    def voice_status() -> dict:
        return {"enabled": voice.configured, "name": svc.settings.elevenlabs_voice, "last_error": voice.last_error}

    @router.post("/hud/api/speak", dependencies=[Depends(require_token)])
    async def speak(text: str = Body(..., embed=True)) -> dict:
        if not voice.configured and not svc.settings.free_voice:
            raise HTTPException(status_code=404, detail="Ultron's voice isn't set up")
        try:
            text = strip_record(text) or "Done."  # the tool-record line is never spoken
            return await asyncio.to_thread(voice.speak_or_free, text)
        except VoiceError as err:
            raise HTTPException(status_code=502, detail=str(err)) from err
    cache: dict[str, Any] = {"at": 0.0, "data": None}
    lock = asyncio.Lock()

    def collect() -> dict:
        data = svc.brief_data()
        s = svc.settings
        data["status"] = {"icloud": s.icloud_configured, "brain": bool(brain.client), "sms": s.sms_configured}
        data["lessons"] = len(svc.store.lessons())
        data["server_time"] = svc.now().isoformat(timespec="seconds")
        data["timezone"] = s.timezone
        return data


    # Temporary listening page: a few free Microsoft voices saying one fixed sentence (no input, 5 cached clips).
    lab_voices = {"ryan": ("en-GB-RyanNeural", "Ryan (British)"), "thomas": ("en-GB-ThomasNeural", "Thomas (British)"),
                  "brian": ("en-US-BrianMultilingualNeural", "Brian Multilingual (American)"),
                  "andrew": ("en-US-AndrewMultilingualNeural", "Andrew Multilingual (American)"),
                  "william": ("en-AU-WilliamMultilingualNeural", "William Multilingual (Australian)")}
    lab_text = ("Good evening, Kyler. Your calendar is clear until ten, and your math assignment is due tomorrow. "
                "Shall I read you the rest of the morning brief?")
    lab_cache: dict[str, bytes] = {}
    lab_up: dict[str, bytes] = {}  # clips Kyler's PC uploads for listening (memory only, max 12, 3 MB each)

    @router.get("/voice-lab", include_in_schema=False)
    def voice_lab() -> HTMLResponse:
        rows = "".join(f'<h3>{label}</h3><audio controls preload="none" src="/voice-lab/{k}.mp3"></audio>'
                       for k, (_, label) in lab_voices.items())
        rows += "".join(f'<h3>{n}</h3><audio controls preload="none" src="/voice-lab/up/{n}.wav"></audio>' for n in lab_up)
        return HTMLResponse('<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">'
                            '<title>Voices</title><body style="font-family:system-ui;padding:16px;background:#111;color:#eee">'
                            f'<h2>Free voices</h2>{rows}<style>audio{{width:100%}}</style>')

    @router.post("/voice-lab/upload/{name}", include_in_schema=False, dependencies=[Depends(require_token)])
    async def voice_lab_upload(name: str, request: Request) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", name) or (name not in lab_up and len(lab_up) >= 12):
            raise HTTPException(status_code=400, detail="bad name")
        body = await request.body()
        if not body.startswith(b"RIFF") or len(body) > 3_000_000:
            raise HTTPException(status_code=400, detail="need a wav under 3 MB")
        lab_up[name] = body
        return {"ok": True, "count": len(lab_up)}

    @router.get("/voice-lab/up/{name}.wav", include_in_schema=False)
    def voice_lab_up(name: str) -> Response:
        if name not in lab_up:
            raise HTTPException(status_code=404)
        return Response(lab_up[name], media_type="audio/wav")

    @router.get("/voice-lab/{name}.mp3", include_in_schema=False)
    async def voice_lab_clip(name: str) -> Response:
        if name not in lab_voices:
            raise HTTPException(status_code=404)
        if name not in lab_cache:
            from .voice import _edge
            try:
                d = await _edge(lab_text, lab_voices[name][0])
            except Exception as err:
                raise HTTPException(status_code=502, detail=type(err).__name__) from err
            lab_cache[name] = base64.b64decode(d["audio"])
        return Response(lab_cache[name], media_type="audio/mpeg")

    @router.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/hud")

    brain_cache: dict[str, Any] = {}

    def warm_brain() -> None:
        """Builds the galaxy graph in the background so the first 'show me my galaxy' / Ctrl+G opens at once."""
        if brain_cache.get("busy") or time.time() - brain_cache.get("at", 0) < 90:
            return
        brain_cache["busy"] = True

        def work() -> None:
            try:
                brain_cache["graph"] = svc.brain_graph()
                brain_cache["at"] = time.time()
            except Exception:
                pass
            finally:
                brain_cache["busy"] = False

        threading.Thread(target=work, daemon=True).start()

    @router.get("/hud", include_in_schema=False)
    def hud_page() -> FileResponse:
        warm_brain()  # the interface is loading: get the galaxy ready now
        return FileResponse(HUD_DIR / "app.html", media_type="text/html", headers=NO_CACHE)

    panels_cache: dict[str, Any] = {"at": 0.0, "data": None}

    def collect_panels() -> dict:
        """What the pop-up panels show. Each part fails on its own (None = not available)."""
        now = svc.now()
        today = now.date()
        out: dict[str, Any] = {"city": svc.settings.city, "now": now.isoformat(timespec="seconds"), "errors": []}

        def attempt(key: str, fn: Callable[[], Any]) -> None:
            try:
                out[key] = fn()
            except Exception as exc:  # NotConfigured or a network hiccup: that panel just says so
                out[key] = None
                out["errors"].append(f"{key}: {exc}")

        attempt("mail", lambda: [{"uid": m["uid"], "from": sender_name(m.get("from", "")), "subject": m.get("subject", ""),
                                  "date": m.get("date", ""), "snippet": m.get("snippet", "")[:160]}
                                 for m in svc.mail.list_messages("INBOX", True, 12)])
        attempt("today", lambda: [_event(e) for e in svc.calendar.events_for_day(today)])
        attempt("tomorrow", lambda: [_event(e) for e in svc.calendar.events_for_day(today + timedelta(days=1))])
        attempt("reminders", lambda: [{"uid": r["uid"], "title": r["title"], "due": r.get("due")}
                                      for r in svc.calendar.reminders() if not r.get("completed")][:12])
        attempt("hourly", svc._hourly_fn)
        attempt("forecast", svc._weather_fn)
        return out

    @router.get("/hud/api/panels", dependencies=[Depends(require_token)])
    async def panels(fresh: bool = False) -> dict:
        if fresh or not panels_cache["data"] or time.monotonic() - panels_cache["at"] > STATE_CACHE_SECONDS:
            panels_cache["data"] = await asyncio.to_thread(collect_panels)
            panels_cache["at"] = time.monotonic()
        return panels_cache["data"]

    def collect_week() -> dict:
        start = datetime.combine(svc.now().date(), datetime.min.time(), svc.tz)
        out: dict[str, Any] = {"start": start.date().isoformat(), "events": None, "forecast": None}
        try:
            out["events"] = [_event(e) for e in svc.calendar.events(start, start + timedelta(days=7))]
        except Exception:
            pass
        try:
            out["forecast"] = svc._week_weather_fn()
        except Exception:
            pass
        return out

    @router.get("/hud/api/week", dependencies=[Depends(require_token)])
    async def week() -> dict:
        return await asyncio.to_thread(collect_week)

    @router.get("/hud/api/mail/{uid}", dependencies=[Depends(require_token)])
    async def mail_one(uid: str) -> dict:
        try:
            m = await asyncio.to_thread(svc.mail.read_message, uid)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"uid": m["uid"], "from": sender_name(m.get("from", "")), "address": m.get("from", ""),
                "subject": m.get("subject", ""), "date": m.get("date", ""), "body": m.get("body", "")[:6000]}

    @router.get("/hud/api/state", dependencies=[Depends(require_token)])
    async def state(fresh: bool = False) -> dict:
        async with lock:
            if fresh or not cache["data"] or time.monotonic() - cache["at"] > STATE_CACHE_SECONDS:
                cache["data"] = await asyncio.to_thread(collect)
                cache["at"] = time.monotonic()
            return cache["data"]

    @router.post("/hud/api/reminders/{uid}/done", dependencies=[Depends(require_token)])
    async def reminder_done(uid: str) -> dict:
        text = await asyncio.to_thread(svc.complete_reminder, uid)
        cache["data"] = None
        return {"text": text}

    brain_cache: dict[str, Any] = {}

    # ---- "show me my brain": Kyler's Obsidian notes as a graph -------------------------
    @router.get("/hud/api/brain", dependencies=[Depends(require_token)])
    async def brain_graph() -> dict:
        # The graph reads the calendar, Canvas, mail and more, which took up to 10 s every time Kyler said "show me my
        # galaxy". Now the last graph is handed over at once and refreshed in the background when it is over 90 s old,
        # so the galaxy opens quickly and edits still show up within about a minute and a half.
        now = time.time()
        have = brain_cache.get("graph")
        if have is not None:
            if now - brain_cache["at"] > 90 and not brain_cache.get("busy"):
                brain_cache["busy"] = True

                async def refresh() -> None:
                    try:
                        brain_cache["graph"] = await asyncio.to_thread(svc.brain_graph)
                        brain_cache["at"] = time.time()
                    except Exception:
                        pass
                    finally:
                        brain_cache["busy"] = False

                asyncio.create_task(refresh())
            return have
        graph = await asyncio.to_thread(svc.brain_graph)
        brain_cache["graph"], brain_cache["at"] = graph, time.time()
        return graph

    # ---- "show me my trades": profit chart from the saved Grok bot reports (read-only) ----
    @router.get("/hud/api/trades", dependencies=[Depends(require_token)])
    async def trades_chart() -> dict:
        from .trades import chart_data
        return chart_data(await asyncio.to_thread(svc.trade_history, "", 500))

    brain_perf: list[dict] = []   # last few ?demo=brain runs, newest first (memory only)

    @router.post("/hud/api/brain/perf", dependencies=[Depends(require_token)])
    async def brain_perf_post(data: dict = Body(...)) -> dict:
        keep = {k: data[k] for k in ("frames", "median_ms", "p95_ms", "max_ms", "janky", "screen", "agent") if k in data}
        brain_perf.insert(0, {"at": datetime.now().isoformat(timespec="seconds"), **keep})
        del brain_perf[5:]
        return {"ok": True}

    @router.get("/hud/api/brain/perf", dependencies=[Depends(require_token)])
    async def brain_perf_get() -> dict:
        return {"runs": brain_perf}

    @router.get("/hud/api/brain/note", dependencies=[Depends(require_token)])
    async def brain_note(path: str) -> dict:
        from .notes import NoteError

        try:
            return await asyncio.to_thread(svc.notes.read, path)
        except NoteError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/hud/{name}", include_in_schema=False)
    def hud_file(name: str) -> FileResponse:
        if name not in FILES or not (HUD_DIR / name).exists():
            raise HTTPException(status_code=404)
        return FileResponse(HUD_DIR / name, media_type=FILES[name], headers=NO_CACHE)

    return router
