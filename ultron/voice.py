"""Ultron's own voice, made by ElevenLabs from the voice saved in Kyler's account.

Returns the audio plus the time each word starts, so the core can move with every word.
If no ElevenLabs key is set (or ElevenLabs is down) the interface falls back to the
computer's built-in voice, so Ultron is never left mute.
"""

from __future__ import annotations

import asyncio
import base64
import asyncio
import base64
import re
import threading
from collections import OrderedDict
from typing import Any

import httpx

from .config import Settings

API = "https://api.elevenlabs.io/v1"
MODEL = "eleven_multilingual_v2"  # has the speed setting
VOICE_ID = re.compile(r"^[A-Za-z0-9]{20}$")


class VoiceError(RuntimeError):
    pass


def _reason(r: httpx.Response) -> str:
    """ElevenLabs' own short explanation (never includes the key)."""
    try:
        d = r.json().get("detail")
        if isinstance(d, dict):
            return str(d.get("message") or d.get("status") or "")[:200]
        return str(d or "")[:200]
    except ValueError:
        return r.text[:200]


def word_times(chars: list[str], starts: list[float]) -> list[dict]:
    """Character timings -> [{"end": char index after the word, "t": seconds the word starts}]."""
    out: list[dict] = []
    text = "".join(chars)
    for m in re.finditer(r"\S+", text):
        i = m.start()
        out.append({"end": m.end(), "t": round(starts[i] if i < len(starts) else 0.0, 3)})
    return out


class Voice:
    def __init__(self, settings: Settings, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self.http = http or httpx.Client(timeout=30)
        self._voice_id: str | None = None
        self._cache: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        self.last_error = ""
        self.ok: bool | None = None  # did a real ElevenLabs call last work? None = not tried yet

    def check(self) -> bool | None:
        """Make one tiny real clip, so /health shows whether the voice truly works (key, permissions,
        voice name), not just whether a key is set. Costs a handful of credits."""
        if not self.configured:
            return None
        try:
            self.speak("Online.")
        except Exception:
            return self.ok
        return self.ok

    @property
    def configured(self) -> bool:
        return bool(self.settings.elevenlabs_api_key)

    def _headers(self) -> dict:
        return {"xi-api-key": self.settings.elevenlabs_api_key}

    def voice_id(self) -> str:
        if self._voice_id:
            return self._voice_id
        want = self.settings.elevenlabs_voice
        if VOICE_ID.match(want):
            self._voice_id = want
            return want
        r = self.http.get(f"{API}/voices", headers=self._headers())
        if r.status_code != 200:
            raise VoiceError(f"ElevenLabs said {r.status_code} when listing voices: {_reason(r)}")
        for v in r.json().get("voices", []):
            if (v.get("name") or "").strip().lower() == want.lower():
                self._voice_id = v["voice_id"]
                return self._voice_id
        raise VoiceError(f'No voice named "{want}" in the ElevenLabs account')

    def speak(self, text: str) -> dict:
        try:
            out = self._speak(text)
        except VoiceError as err:
            self.last_error = str(err)
            self.ok = False
            raise
        except httpx.HTTPError as err:
            self.last_error = f"Couldn't reach ElevenLabs ({type(err).__name__})"
            self.ok = False
            raise VoiceError(self.last_error) from err
        self.last_error = ""
        self.ok = True
        return out

    def speak_or_free(self, text: str) -> dict:
        """ElevenLabs first; if it fails or isn't set up, the free Microsoft British voice."""
        try:
            return self.speak(text)
        except VoiceError as err:
            if not self.settings.free_voice or str(err) == "Nothing to say":
                raise
            try:
                return self.free(text)
            except Exception as e2:
                raise VoiceError(f"{err}; free voice failed ({type(e2).__name__})") from err

    def free(self, text: str) -> dict:
        text = (text or "").strip()[:1500]
        with self._lock:
            hit = self._cache.get("free:" + text)
        if hit:
            return hit
        out = asyncio.run(_edge(text, self.settings.free_voice_name))
        with self._lock:
            self._cache["free:" + text] = out
            while len(self._cache) > 40:
                self._cache.popitem(last=False)
        return out

    def _speak(self, text: str) -> dict:
        text = (text or "").strip()[:1500]
        if not text:
            raise VoiceError("Nothing to say")
        if not self.configured:
            raise VoiceError("No ElevenLabs key set")
        with self._lock:
            if text in self._cache:
                self._cache.move_to_end(text)
                return self._cache[text]
        speed = min(1.2, max(0.7, self.settings.elevenlabs_speed))
        r = self.http.post(
            f"{API}/text-to-speech/{self.voice_id()}/with-timestamps",
            headers=self._headers(),
            json={"text": text, "model_id": MODEL,
                  "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "speed": speed}},
        )
        if r.status_code != 200:
            raise VoiceError(f"ElevenLabs said {r.status_code}: {_reason(r)}")
        data: dict[str, Any] = r.json()
        al = data.get("alignment") or data.get("normalized_alignment") or {}
        out = {"audio": data.get("audio_base64", ""),
               "words": word_times(al.get("characters", []), al.get("character_start_times_seconds", []))}
        with self._lock:
            self._cache[text] = out
            while len(self._cache) > 40:
                self._cache.popitem(last=False)
        return out


async def _edge(text: str, name: str) -> dict:
    """Microsoft's free neural voice (same ones as Edge Read Aloud): mp3 plus word timings."""
    import edge_tts

    audio = bytearray()
    words: list[dict] = []
    pos = 0
    async for ch in edge_tts.Communicate(text, name, boundary="WordBoundary").stream():
        if ch["type"] == "audio":
            audio += ch["data"]
        elif ch["type"] == "WordBoundary":
            i = text.find(ch["text"], pos)
            if i >= 0:
                pos = i + len(ch["text"])
                words.append({"end": pos, "t": round(ch["offset"] / 1e7, 3)})
    if not audio:
        raise VoiceError("Free voice returned no audio")
    return {"audio": base64.b64encode(bytes(audio)).decode(), "words": words}
