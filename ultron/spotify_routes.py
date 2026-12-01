"""Web pages for linking Kyler's Spotify account, plus a now-playing feed.

  GET  /spotify/connect?link=...   one-time link from Ultron: goes straight to Spotify's Agree page
  GET  /spotify/connect            without a link: asks for the Ultron key first
  POST /spotify/connect            checks the Ultron key, then goes to Spotify
  GET  /spotify/callback           Spotify sends Kyler back here; Ultron saves the sign-in
  GET  /spotify/api/now            what's playing (for the interface)              [token]
  GET  /spotify/api/playlists      Kyler's playlists (name, song count)            [token]
  GET  /spotify/api/next           the next song in the queue                      [token]
"""

from __future__ import annotations

import asyncio
import hmac
from html import escape
from typing import Callable

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .spotify import Spotify, SpotifyError, public_base

STYLE = """<style>body{font-family:system-ui,sans-serif;background:#0b0b0d;color:#eee;display:grid;place-items:center;
min-height:100vh;margin:0;padding:16px;box-sizing:border-box}.box{max-width:420px;text-align:center}
h1{font-weight:500;color:#ff3b3b;letter-spacing:.08em}input,button{font:inherit;padding:12px;border-radius:8px;
border:1px solid #444;background:#16161a;color:#eee;width:100%;box-sizing:border-box;margin-top:10px}
button{background:#b3121b;border:none;cursor:pointer}.err{color:#ff8080}</style>"""


def page(title: str, body: str) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ultron · Spotify</title>{STYLE}</head>
<body><div class="box"><h1>{escape(title)}</h1>{body}</div></body></html>""")


def build_spotify_router(spotify: Spotify, owner_key: str, require_token: Callable) -> APIRouter:
    router = APIRouter()

    def base(request: Request) -> str:
        return public_base(spotify.settings) or str(request.base_url).rstrip("/")

    def key_form(error: str = "") -> HTMLResponse:
        err = f'<p class="err">{escape(error)}</p>' if error else ""
        return page("LINK SPOTIFY", f"""<p>Type your Ultron key to link your Spotify account.</p>{err}
<form method="post" action="/spotify/connect"><input type="password" name="key" placeholder="Ultron key"
autocomplete="current-password" required><button type="submit">Continue to Spotify</button></form>""")

    def not_ready() -> HTMLResponse | None:
        if not spotify.configured:
            return page("NOT READY", "<p>Spotify's app keys aren't on the server yet.</p>")
        return None

    @router.get("/spotify/connect", response_model=None)
    def connect(request: Request, link: str = "") -> HTMLResponse | RedirectResponse:
        if (bad := not_ready()):
            return bad
        if link:
            if spotify.use_link(link):
                return RedirectResponse(spotify.authorize_url(base(request)), status_code=303)
            return key_form("That link was already used or has expired.")
        return key_form()

    @router.post("/spotify/connect", response_model=None)
    def connect_with_key(request: Request, key: str = Form(...)) -> HTMLResponse | RedirectResponse:
        if (bad := not_ready()):
            return bad
        if not hmac.compare_digest(key.strip(), owner_key):
            return key_form("That isn't the Ultron key.")
        return RedirectResponse(spotify.authorize_url(base(request)), status_code=303)

    @router.get("/spotify/callback")
    def callback(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
        if error:
            msg = "You chose not to link Spotify." if error == "access_denied" else f"Spotify said: {error}"
            return page("NOT LINKED", f"<p>{escape(msg)}</p>")
        try:
            spotify.finish(code, state)
        except SpotifyError as exc:
            return page("NOT LINKED", f'<p class="err">{escape(str(exc))}</p>')
        return page("SPOTIFY LINKED", "<p>Done. You can close this page. Try saying "
                    "“Ultron, play some music.”</p>")

    @router.get("/spotify/api/now", dependencies=[Depends(require_token)])
    async def now() -> dict:
        if not spotify.connected:
            return {"linked": False}
        try:
            return {"linked": True, **await asyncio.to_thread(spotify.now_playing)}
        except SpotifyError as exc:
            return {"linked": True, "playing": False, "error": str(exc)}

    @router.get("/spotify/api/next", dependencies=[Depends(require_token)])
    async def up_next() -> dict:
        if not spotify.connected:
            return {"next": ""}
        try:
            q = await asyncio.to_thread(spotify.up_next)
        except SpotifyError:
            q = []
        return {"next": q[0] if q else ""}

    @router.get("/spotify/api/playlists", dependencies=[Depends(require_token)])
    async def playlists() -> dict:
        if not spotify.connected:
            return {"linked": False, "playlists": []}
        try:
            items = await asyncio.to_thread(spotify.my_playlists)
        except SpotifyError as exc:
            return {"linked": True, "playlists": None, "error": str(exc)}
        return {"linked": True, "playlists": [{"name": p["name"], "tracks": p["tracks"]} for p in items]}

    return router
