"""Ultron on Telegram: Kyler messages the bot like a text, and Ultron messages back.

Setup is two Railway variables: TELEGRAM_BOT_TOKEN (from @BotFather) and PUBLIC_BASE_URL.
On startup Ultron points the bot's webhook at /telegram itself. Kyler then opens the
bot once through its link code (/start <code>), which saves their chat as the owner.
Messages from any other chat are ignored.
"""

from __future__ import annotations

import hashlib

import httpx

from .config import Settings

API = "https://api.telegram.org/bot{token}/{method}"
OWNER_KEY = "telegram_owner_chat"
MAX_LEN = 4000  # Telegram's limit is 4096 characters per message


def _digest(settings: Settings, purpose: str) -> str:
    return hashlib.sha256(f"{purpose}:{settings.telegram_bot_token}".encode()).hexdigest()


def link_code(settings: Settings) -> str:
    """The code in Kyler's one-time link (t.me/<bot>?start=<code>). Only someone with the
    bot token, or that link, can claim the bot."""
    return _digest(settings, "link")[:20]


def webhook_secret(settings: Settings) -> str:
    """Telegram sends this back in a header on every update, proving the update is real."""
    return _digest(settings, "webhook")[:48]


def owner_chat(settings: Settings, store) -> str:
    return settings.telegram_owner_chat or store.get(OWNER_KEY, "")


def call(settings: Settings, method: str, **params) -> dict:
    url = API.format(token=settings.telegram_bot_token, method=method)
    r = httpx.post(url, json=params, timeout=20)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram {method}: {data.get('description', r.status_code)}")
    return data.get("result") or {}


def send(settings: Settings, store, text: str, chat_id: str = "") -> bool:
    """Message Kyler. Returns False when there's no bot or Kyler hasn't linked it yet."""
    chat = chat_id or owner_chat(settings, store)
    if not (settings.telegram_configured and chat):
        return False
    text = text or "..."
    for start in range(0, len(text), MAX_LEN):
        call(settings, "sendMessage", chat_id=chat, text=text[start:start + MAX_LEN])
    return True


def connect(settings: Settings) -> str:
    """Point the bot's webhook at Ultron. Safe to run on every startup."""
    if not (settings.telegram_configured and settings.public_base_url):
        return "skipped"
    call(settings, "setWebhook", url=f"{settings.public_base_url}/telegram",
         secret_token=webhook_secret(settings), allowed_updates=["message"],
         drop_pending_updates=False)
    me = call(settings, "getMe")
    return f"ok @{me.get('username', '')}"


def bot_link(settings: Settings) -> str:
    """Kyler's one-time link to claim the bot."""
    me = call(settings, "getMe")
    return f"https://t.me/{me['username']}?start={link_code(settings)}"
