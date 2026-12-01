"""Spotify: Ultron plays, pauses, skips, searches and queues music on Kyler's account.

Kyler links Spotify once: Ultron (in the Claude app, or by voice) hands out a
one-time link, Kyler opens it, taps Agree on Spotify's page, and Ultron keeps the
refresh token in its memory database. Playback control needs Spotify Premium and
a Spotify app that is open on some device (PC, phone, speaker).

Needs SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET from a Spotify developer app whose
redirect URI is <server>/spotify/callback.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from .config import Settings
from .store import Store

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = " ".join([
    "user-read-playback-state",
    "user-modify-playback-state",
    "user-read-currently-playing",
    "user-read-recently-played",
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-library-read",
])
LINK_TTL = 15 * 60
KINDS = ("track", "artist", "album", "playlist")
NO_DEVICE = ("Spotify isn't open on any of your devices. Open the Spotify app on your PC or phone "
             "(it can stay in the background), then ask me again.")


class SpotifyError(RuntimeError):
    pass


def public_base(settings: Settings) -> str:
    if settings.public_base_url:
        return settings.public_base_url
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "")
    return f"https://{domain}" if domain else ""


def _track_text(item: dict | None) -> str:
    if not item:
        return ""
    who = ", ".join(a["name"] for a in item.get("artists", []) if a.get("name"))
    if not who and item.get("show"):
        who = item["show"].get("name", "")
    return f"{item.get('name', '?')} by {who}" if who else item.get("name", "?")


class Spotify:
    def __init__(self, settings: Settings, store: Store, http: httpx.Client | None = None) -> None:
        self.settings, self.store = settings, store
        self.http = http or httpx.Client(timeout=15)

    # --- setup ---------------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.settings.spotify_client_id and self.settings.spotify_client_secret)

    @property
    def connected(self) -> bool:
        return bool(self.store.get("spotify:refresh"))

    def status(self) -> dict:
        return {"app_keys_set": self.configured, "account_linked": self.connected,
                "redirect_uri": self.redirect_uri()}

    def redirect_uri(self, base: str = "") -> str:
        base = (base or public_base(self.settings)).rstrip("/")
        return f"{base}/spotify/callback" if base else "/spotify/callback"

    def connect_link(self) -> str:
        """A one-time link (15 minutes) that starts Spotify sign-in without the Ultron key."""
        if not self.configured:
            return ("Spotify's app keys aren't set on the server yet "
                    "(SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET in Railway).")
        code = secrets.token_urlsafe(24)
        self.store.set(f"spotify:link:{code}", str(time.time() + LINK_TTL))
        base = public_base(self.settings)
        return f"{base}/spotify/connect?link={code}"

    def use_link(self, code: str) -> bool:
        key = f"spotify:link:{code}"
        exp = self.store.get(key)
        self.store.set(key, "")
        return bool(code and exp and float(exp) > time.time())

    def authorize_url(self, base: str) -> str:
        state = secrets.token_urlsafe(24)
        redirect = self.redirect_uri(base)
        self.store.set(f"spotify:state:{state}", json.dumps({"exp": time.time() + LINK_TTL, "redirect": redirect}))
        return AUTH_URL + "?" + urlencode({
            "client_id": self.settings.spotify_client_id, "response_type": "code",
            "redirect_uri": redirect, "scope": SCOPES, "state": state, "show_dialog": "true",
        })

    def _basic(self) -> dict:
        raw = f"{self.settings.spotify_client_id}:{self.settings.spotify_client_secret}".encode()
        return {"Authorization": "Basic " + base64.b64encode(raw).decode()}

    def finish(self, code: str, state: str) -> None:
        key = f"spotify:state:{state}"
        raw = self.store.get(key)
        self.store.set(key, "")
        data = json.loads(raw) if raw else {}
        if not state or data.get("exp", 0) < time.time():
            raise SpotifyError("That sign-in link expired. Ask Ultron for a new one.")
        r = self.http.post(TOKEN_URL, headers=self._basic(), data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": data["redirect"]})
        if r.status_code != 200:
            raise SpotifyError(f"Spotify refused the sign-in ({r.status_code}).")
        self._save_tokens(r.json())
        self.store.audit("kyler", "spotify_linked", "")

    def disconnect(self) -> str:
        for k in ("spotify:refresh", "spotify:access", "spotify:access_exp"):
            self.store.set(k, "")
        return "Spotify unlinked."

    def _save_tokens(self, tok: dict) -> None:
        if tok.get("refresh_token"):
            self.store.set("spotify:refresh", tok["refresh_token"])
        self.store.set("spotify:access", tok["access_token"])
        self.store.set("spotify:access_exp", str(time.time() + int(tok.get("expires_in", 3600)) - 60))

    def _access(self, force: bool = False) -> str:
        if not self.configured:
            raise SpotifyError("Spotify isn't set up on the server yet.")
        refresh = self.store.get("spotify:refresh")
        if not refresh:
            raise SpotifyError("Spotify isn't linked yet. Ask me to connect Spotify and open the link I give you.")
        if not force and float(self.store.get("spotify:access_exp", "0") or 0) > time.time():
            return self.store.get("spotify:access")
        r = self.http.post(TOKEN_URL, headers=self._basic(),
                           data={"grant_type": "refresh_token", "refresh_token": refresh})
        if r.status_code != 200:
            if r.status_code == 400:
                self.disconnect()
                raise SpotifyError("Spotify signed me out. Ask me to connect Spotify again.")
            raise SpotifyError(f"Spotify is having trouble ({r.status_code}). Try again in a minute.")
        self._save_tokens(r.json())
        return self.store.get("spotify:access")

    # --- raw API -------------------------------------------------------------
    def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> Any:
        for attempt in (0, 1):
            headers = {"Authorization": f"Bearer {self._access(force=attempt == 1)}"}
            r = self.http.request(method, API + path, params=params, json=body, headers=headers)
            if r.status_code == 401 and attempt == 0:
                continue
            break
        if r.status_code in (200, 201) and r.content:
            return r.json()
        if r.status_code < 300:
            return None
        reason = ""
        try:
            err = r.json().get("error", {})
            reason = err.get("reason", "") if isinstance(err, dict) else ""
        except ValueError:
            pass
        if reason == "NO_ACTIVE_DEVICE" or (r.status_code == 404 and path.startswith("/me/player")):
            raise SpotifyError(NO_DEVICE)
        if reason == "PREMIUM_REQUIRED" or r.status_code == 403 and "PREMIUM" in r.text:
            raise SpotifyError("Spotify only allows playback control on a Premium account.")
        if r.status_code == 429:
            raise SpotifyError("Spotify asked me to slow down. Try again in a minute.")
        raise SpotifyError(f"Spotify said no ({r.status_code}): {r.text[:200]}")

    # --- devices -------------------------------------------------------------
    def devices(self) -> list[dict]:
        data = self._call("GET", "/me/player/devices") or {}
        return [{"id": d["id"], "name": d["name"], "type": d["type"], "active": d["is_active"],
                 "volume": d.get("volume_percent")} for d in data.get("devices", []) if d.get("id")]

    def _pick_device(self, name: str = "") -> str | None:
        """Device to use: the named one, else the active one, else the last used, else a computer."""
        devs = self.devices()
        if not devs:
            raise SpotifyError(NO_DEVICE)
        if name:
            for d in devs:
                if name.lower() in d["name"].lower() or name.lower() == d["type"].lower():
                    return d["id"]
            raise SpotifyError(f"I can't see a Spotify device called {name}. Open: "
                               + ", ".join(d["name"] for d in devs))
        if any(d["active"] for d in devs):
            return None
        last = self.store.get("spotify:last_device")
        for d in devs:
            if d["id"] == last:
                return d["id"]
        devs.sort(key=lambda d: d["type"] != "Computer")
        return devs[0]["id"]

    def _player(self, method: str, path: str, params: dict | None = None, body: dict | None = None,
                device: str = "") -> None:
        params = dict(params or {})
        try:
            dev = self._pick_device(device) if device else None
            if dev:
                params["device_id"] = dev
            self._call(method, "/me/player" + path, params, body)
        except SpotifyError as exc:
            if str(exc) != NO_DEVICE or device:
                raise
            dev = self._pick_device()  # nothing active yet: wake a device
            if not dev:
                raise
            params["device_id"] = dev
            self._call(method, "/me/player" + path, params, body)
        if dev:
            self.store.set("spotify:last_device", dev)

    # --- what Ultron can do -------------------------------------------------
    def now_playing(self) -> dict:
        data = self._call("GET", "/me/player", {"additional_types": "track,episode"})
        if not data:
            return {"playing": False, "text": "Nothing is playing."}
        item = data.get("item") or {}
        images = (item.get("album") or item.get("show") or {}).get("images") or [{}]
        dev = data.get("device") or {}
        if dev.get("id"):
            self.store.set("spotify:last_device", dev["id"])
        return {
            "playing": bool(data.get("is_playing")),
            "text": _track_text(item),
            "title": item.get("name", ""),
            "artist": ", ".join(a["name"] for a in item.get("artists", [])),
            "album": (item.get("album") or {}).get("name", ""),
            "art": images[0].get("url", ""),
            "progress_ms": data.get("progress_ms"),
            "duration_ms": item.get("duration_ms"),
            "device": dev.get("name", ""),
            "volume": dev.get("volume_percent"),
            "shuffle": data.get("shuffle_state"),
            "repeat": data.get("repeat_state"),
            "uri": item.get("uri", ""),
        }

    def search(self, query: str, kind: str = "track", limit: int = 5) -> list[dict]:
        kind = kind if kind in KINDS else "track"
        data = self._call("GET", "/search", {"q": query, "type": kind, "limit": max(1, min(limit, 10))}) or {}
        out = []
        for it in (data.get(kind + "s") or {}).get("items", []):
            if not it:
                continue
            row = {"name": it.get("name"), "uri": it.get("uri"), "type": kind}
            if kind in ("track", "album"):
                row["artist"] = ", ".join(a["name"] for a in it.get("artists", []))
            if kind == "playlist":
                row["owner"] = (it.get("owner") or {}).get("display_name", "")
            out.append(row)
        return out

    def my_playlists(self) -> list[dict]:
        data = self._call("GET", "/me/playlists", {"limit": 50}) or {}
        out = []
        for p in data.get("items", []):
            if not p:
                continue
            count = (p.get("items") or p.get("tracks") or {}).get("total")  # Spotify renamed tracks -> items in 2026
            out.append({"name": p["name"], "uri": p["uri"], "tracks": count,
                        "owner": (p.get("owner") or {}).get("display_name", "")})
        return out

    def _find(self, query: str, kind: str) -> dict:
        if query.startswith("spotify:"):
            return {"uri": query, "name": query, "type": query.split(":")[1]}
        if kind == "playlist":
            q = query.lower().strip()
            mine = self.my_playlists()
            for p in mine:
                if p["name"].lower().strip() == q:
                    return dict(p, type="playlist")
            for p in mine:
                if q in p["name"].lower():
                    return dict(p, type="playlist")
        found = self.search(query, kind, 1)
        if not found:
            raise SpotifyError(f"I couldn't find a {kind} called {query} on Spotify.")
        return found[0]

    def play(self, query: str = "", kind: str = "track", device: str = "") -> str:
        """Resume, or play a song, artist, album or playlist found by name."""
        if not query:
            self._player("PUT", "/play", device=device)
            return "Resumed."
        hit = self._find(query, kind if kind in KINDS else "track")
        body = {"uris": [hit["uri"]]} if hit["type"] == "track" else {"context_uri": hit["uri"]}
        self._player("PUT", "/play", body=body, device=device)
        label = hit["name"] + (f" by {hit['artist']}" if hit.get("artist") else "")
        return f"Playing {label}."

    def pause(self) -> str:
        self._player("PUT", "/pause")
        return "Paused."

    def next(self) -> str:
        self._player("POST", "/next")
        return "Skipped."

    def previous(self) -> str:
        self._player("POST", "/previous")
        return "Back one."

    def volume(self, percent: int) -> str:
        percent = max(0, min(100, int(percent)))
        self._player("PUT", "/volume", {"volume_percent": percent})
        return f"Volume {percent}%."

    def change_volume(self, step: int) -> str:
        now = self.now_playing().get("volume")
        return self.volume((now if now is not None else 50) + step)

    def queue(self, query: str) -> str:
        hit = self._find(query, "track")
        self._player("POST", "/queue", {"uri": hit["uri"]})
        return f"Queued {hit['name']}" + (f" by {hit['artist']}." if hit.get("artist") else ".")

    def up_next(self) -> list[str]:
        data = self._call("GET", "/me/player/queue") or {}
        return [_track_text(t) for t in (data.get("queue") or [])[:10]]

    def shuffle(self, on: bool) -> str:
        self._player("PUT", "/shuffle", {"state": "true" if on else "false"})
        return "Shuffle on." if on else "Shuffle off."

    def repeat(self, mode: str) -> str:
        mode = mode if mode in ("track", "context", "off") else "context"
        self._player("PUT", "/repeat", {"state": mode})
        return {"track": "Repeating this song.", "context": "Repeat on.", "off": "Repeat off."}[mode]

    def transfer(self, device: str) -> str:
        dev = self._pick_device(device)
        self._call("PUT", "/me/player", body={"device_ids": [dev], "play": True})
        self.store.set("spotify:last_device", dev)
        return "Moved the music over."

    def recently_played(self, limit: int = 10) -> list[str]:
        data = self._call("GET", "/me/player/recently-played", {"limit": max(1, min(limit, 50))}) or {}
        return [_track_text(i.get("track")) for i in data.get("items", [])]

    def control(self, action: str, query: str = "", kind: str = "track", value: int = 0, device: str = "") -> str:
        """One entry point for every Spotify action, so tools stay simple. Errors become plain sentences."""
        try:
            a = action.lower().strip()
            if a == "play":
                return self.play(query, kind, device)
            if a in ("pause", "stop"):
                return self.pause()
            if a in ("resume", "unpause"):
                return self.play("", device=device)
            if a in ("next", "skip"):
                return self.next()
            if a in ("previous", "back"):
                return self.previous()
            if a == "volume":
                return self.volume(value)
            if a in ("louder", "volume_up"):
                return self.change_volume(value or 10)
            if a in ("quieter", "volume_down"):
                return self.change_volume(-(value or 10))
            if a == "queue":
                return self.queue(query)
            if a == "shuffle_on":
                return self.shuffle(True)
            if a == "shuffle_off":
                return self.shuffle(False)
            if a == "repeat":
                return self.repeat(query or "context")
            if a == "transfer":
                return self.transfer(device or query)
            if a == "now_playing":
                np = self.now_playing()
                if not np.get("text") or np["text"] == "Nothing is playing.":
                    return "Nothing is playing."
                state = "Playing" if np["playing"] else "Paused on"
                return f"{state} {np['text']} on {np['device'] or 'Spotify'}, volume {np['volume']}%."
            if a == "up_next":
                return json.dumps(self.up_next(), ensure_ascii=False)
            if a == "devices":
                return json.dumps(self.devices(), ensure_ascii=False)
            if a == "search":
                return json.dumps(self.search(query, kind, value or 5), ensure_ascii=False)
            if a == "my_playlists":
                return json.dumps([p["name"] for p in self.my_playlists()], ensure_ascii=False)
            if a == "recently_played":
                return json.dumps(self.recently_played(value or 10), ensure_ascii=False)
            if a == "connect":
                return self.connect_link()
            return f"Unknown Spotify action {action!r}."
        except SpotifyError as exc:
            return str(exc)
        except httpx.HTTPError:
            return "I couldn't reach Spotify just now. Try again in a moment."


ACTIONS_DOC = (
    "play (query + kind = track|artist|album|playlist; empty query resumes), pause, resume, next, previous, "
    "volume (value 0-100), louder / quieter (value = step, default 10), queue (query = song), now_playing, "
    "up_next, shuffle_on, shuffle_off, repeat (query = track|context|off), devices, transfer (device = name, "
    "e.g. 'phone' or the PC's name), search (query + kind), my_playlists, recently_played, connect "
    "(gives Kyler a one-time link to link their Spotify account)"
)
