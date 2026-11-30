"""Ultron's visual interface (the HUD): a full-screen page for the PC and iPhone.

The page itself is public (it holds no data). Everything it shows comes from the
token-protected endpoints below, using the same ULTRON_TOKEN as the launcher.

  GET  /hud                           the interface
  GET  /hud/{file}                    its styles, script, icons, app manifest
  GET  /hud/api/state                 everything the panels show            [token]
  POST /hud/api/reminders/{uid}/done  tick off a reminder                    [token]
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from .agent import Brain

HUD_DIR = Path(__file__).parent / "hud"
STATE_CACHE_SECONDS = 45
FILES = {
    "hud.css": "text/css",
    "hud.js": "text/javascript",
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
    "apple-touch-icon.png": "image/png",
}
NO_CACHE = {"Cache-Control": "no-cache"}


def build_hud_router(brain: Brain, require_token: Callable) -> APIRouter:
    svc = brain.svc
    router = APIRouter()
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

    @router.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/hud")

    @router.get("/hud", include_in_schema=False)
    def hud_page() -> FileResponse:
        return FileResponse(HUD_DIR / "index.html", media_type="text/html", headers=NO_CACHE)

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

    @router.get("/hud/{name}", include_in_schema=False)
    def hud_file(name: str) -> FileResponse:
        if name not in FILES or not (HUD_DIR / name).exists():
            raise HTTPException(status_code=404)
        return FileResponse(HUD_DIR / name, media_type=FILES[name], headers=NO_CACHE)

    return router
