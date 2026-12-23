"""Ultron's always-on server.

Endpoints
  GET  /health                 liveness check
  GET  /hud                    the visual interface (see hud_routes.py)
  GET  /atlas                  the Atlas trading fusion ring shown in Obsidian (see atlas.py)
  POST /brief                  startup brief (used by the clap launcher)      [token]
  POST /chat                   talk to Ultron                                  [token]
  POST /chat/stream            talk by voice: the reply streams as it's written [token]
  POST /approvals/{id}/approve run a queued action                             [token]
  POST /approvals/{id}/deny    cancel a queued action                          [token]
  GET  /pc/next                next command for Kyler's PC (launcher)          [token]
  POST /pc/result/{id}         the PC's answer to a command                    [token]
  POST /feedback               "good" / "bad" + why, so Ultron learns          [token]
  GET  /improvements           lessons learned and improvement ideas           [token]
  POST /lessons/{id}/forget    remove a wrong lesson                           [token]
  POST /improvements/review    run the self-review now                         [token]
  POST /sms                    Twilio webhook for texts from Kyler's phone     [Twilio signature]
  GET  /sms/consent            public page carriers read when the number is registered
  POST /telegram               Telegram webhook for messages from Kyler       [Telegram secret header]
  GET  /privacy /terms         public Privacy Policy and Terms carriers require
  /mcp/                        the iCloud bridge for the Claude app (MCP)       [OAuth sign-in]
  /mcp/<ULTRON_TOKEN>/         same bridge, key in the link (for other tools)
  /authorize /token /register  OAuth sign-in for the Claude app connector
  /spotify/...                 link Kyler's Spotify, now playing (see spotify_routes.py)
  /canvas/api/upcoming         Canvas assignments + grades for the interface   [token]
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import threading
from xml.sax.saxutils import escape

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from .agent import Brain
from .bridge import create_bridge
from .atlas import build_atlas_router, ensure_view_note
from .hud_routes import build_hud_router
from .voice import Voice
from .canvas_routes import build_canvas_router
from .spotify_routes import build_spotify_router
from .oauth import OAuth, RequireBearer, build_router
from .config import Settings, load_settings
from .icloud.calendar import MAIN_CALENDAR_NAMES
from .services import Ultron
from .store import Store
from . import improve, learn, telegram, watchers, widget_watch

WATCH_INTERVAL_SECONDS = 600
REFLECT_INTERVAL_SECONDS = 24 * 3600
APPROVE_RE = re.compile(r"^\s*(yes|y|approve|ok)\s*#?(\d{4})\s*$", re.I)
DENY_RE = re.compile(r"^\s*(no|n|deny|cancel)\s*#?(\d{4})\s*$", re.I)


class ChatIn(BaseModel):
    text: str
    channel: str = "app"


class SpokenIn(BaseModel):
    text: str
    channel: str = "hud"
    screen: list[str] = []


class PcResultIn(BaseModel):
    ok: bool
    result: str = ""


class FeedbackIn(BaseModel):
    rating: str  # "good" or "bad"
    comment: str = ""
    channel: str = "app"


def sms_reply(text: str) -> Response:
    inner = f"<Message>{escape(text)}</Message>" if text else ""
    body = f'<?xml version="1.0" encoding="UTF-8"?><Response>{inner}</Response>'
    return Response(content=body, media_type="application/xml")


def phone_digits(number: str) -> str:
    """'+1 (541) 555-0100', '541-555-0100' and '+15415550100' all become '15415550100'."""
    digits = re.sub(r"\D", "", number or "")
    return "1" + digits if len(digits) == 10 else digits


def same_phone(a: str, b: str) -> bool:
    return bool(phone_digits(a)) and phone_digits(a) == phone_digits(b)


def e164(number: str) -> str:
    return "+" + phone_digits(number)


CARRIER_KEYWORDS = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "START", "UNSTOP", "HELP", "INFO"}

BRAND = "Ultron personal assistant"
PAGE_HEAD = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px}}</style>
</head><body><h1>{title}</h1>"""
OPT_IN_CONFIRMATION = (
    "Ultron: You're subscribed to your personal assistant texts (reminders, email and "
    "calendar alerts, replies). Msg frequency varies. Msg & data rates may apply. "
    "Reply HELP for help, STOP to opt out."
)

CONSENT_PAGE = PAGE_HEAD.format(title="Ultron text messages") + f"""
<p>{BRAND} is a private AI assistant used by one person, its owner (a sole proprietor).
It texts only the owner's own mobile phone. No one else is ever texted.</p>
<p><b>How the owner opts in:</b> the owner texts the keyword START from their own phone to the
assistant's number. The assistant replies:</p>
<blockquote>{OPT_IN_CONFIRMATION}</blockquote>
<p>Nothing is sent before this opt-in. The number is never advertised.</p>
<p><b>What is sent:</b> reminders the owner set, alerts about the owner's own email and
calendar, and replies to texts the owner sends. Message frequency varies, usually a few
messages a day. Message and data rates may apply.</p>
<p><b>Stop or get help:</b> reply STOP to stop all messages, START to resume, or HELP for help.</p>
<p><a href="/privacy">Privacy Policy</a> · <a href="/terms">Terms &amp; Conditions</a></p>
</body></html>"""

PRIVACY_PAGE = PAGE_HEAD.format(title="Privacy Policy") + f"""
<p>This Privacy Policy covers {BRAND}, a private AI assistant run by a sole proprietor for
their own use.</p>
<p><b>What we collect:</b> the owner's mobile phone number, the text messages exchanged with
the assistant, and the owner's own email, calendar and reminders that the assistant reads to
do its job.</p>
<p><b>How it is used:</b> only to run the assistant for its owner: sending the owner
reminders and alerts and answering the owner's texts. Data is stored on the assistant's
private server.</p>
<p><b>We do not sell or share your SMS opt-in data or personal information with third
parties for marketing purposes.</b> Mobile opt-in data and consent are never shared with
anyone.</p>
<p>Reply STOP to opt out of texts at any time. Contact: reply HELP to the assistant's number.</p>
</body></html>"""

TERMS_PAGE = PAGE_HEAD.format(title="Terms & Conditions") + f"""
<p>These terms cover text messages from {BRAND}, a private AI assistant run by a sole
proprietor for their own use.</p>
<h2>SMS Terms</h2>
<ul>
<li><b>Program:</b> {BRAND} texts its owner reminders, alerts about the owner's own email and
calendar, and replies to the owner's texts.</li>
<li><b>Opt-in:</b> the owner opts in by texting START to the assistant's number.</li>
<li><b>Frequency:</b> message frequency varies, usually a few messages a day.</li>
<li><b>Message and data rates may apply.</b></li>
<li><b>Opt-out:</b> reply STOP at any time to stop all messages. Reply START to resume.</li>
<li><b>Help:</b> reply HELP for help.</li>
<li>Carriers are not liable for delayed or undelivered messages.</li>
</ul>
<p>See the <a href="/privacy">Privacy Policy</a>.</p>
</body></html>"""


def handle_owner_text(brain: Brain, text: str, channel: str = "sms") -> str:
    """What Ultron does with a text from Kyler. Approvals never go through the model."""
    if m := APPROVE_RE.match(text):
        return brain.svc.execute_approval(m.group(2))
    if m := DENY_RE.match(text):
        return brain.svc.deny_approval(m.group(2))
    if text.strip().lower() in {"brief", "start", "wake up", "good morning"}:
        return brain.brief()
    if fb := improve.parse_feedback(text):
        rating, comment = fb
        last = [h for h in brain.svc.store.history(channel, 4) if h["role"] == "assistant"]
        brain.svc.store.add_feedback(rating, comment, last[-1]["content"] if last else "")
        if rating == "good":
            return "Noted."
        if comment:
            brain.svc.store.add_lesson(f"Kyler corrected me: {comment}", source="feedback")
            return "Understood. I've made a note so it doesn't happen again."
        return "Noted. Tell me what I got wrong and I'll learn from it."
    return brain.chat(text, channel=channel)


def send_sms(settings: Settings, text: str) -> None:
    if not settings.sms_configured:
        return
    from twilio.rest import Client

    Client(settings.twilio_account_sid, settings.twilio_auth_token).messages.create(
        to=e164(settings.owner_phone), from_=e164(settings.twilio_from_number), body=text[:1500]
    )


def notify(settings: Settings, store, text: str) -> None:
    """Send Kyler an alert: Telegram once it's linked, otherwise a text if Twilio is set up."""
    if telegram.send(settings, store, text):
        return
    send_sms(settings, text)


def point_twilio_at_ultron(settings: Settings) -> str:
    """Make texts to Ultron's number reach /sms, so nobody has to set it in Twilio's console.

    Sets the number's incoming-message webhook, and tells any Messaging Service that
    holds the number to use the number's own webhook.
    """
    if not (settings.sms_configured and settings.public_base_url):
        return "skipped"
    from twilio.rest import Client

    client = Client(settings.twilio_account_sid, settings.twilio_auth_token)
    url = f"{settings.public_base_url}/sms"
    numbers = client.incoming_phone_numbers.list(phone_number=e164(settings.twilio_from_number))
    if not numbers:
        return "number not found"
    number = numbers[0]
    if number.sms_url != url:
        number.update(sms_url=url, sms_method="POST")
    for service in client.messaging.v1.services.list():
        sids = {p.sid for p in client.messaging.v1.services(service.sid).phone_numbers.list()}
        if number.sid in sids and not service.use_inbound_webhook_on_number:
            client.messaging.v1.services(service.sid).update(use_inbound_webhook_on_number=True)
    return "ok"


class AddMcpSlash:
    """Serve /mcp/<token> the same as /mcp/<token>/ instead of redirecting.

    Behind Railway's proxy a redirect can point at http://, which the Claude app
    refuses, so the connector must work with or without the trailing slash.
    """

    def __init__(self, app, prefixes: tuple[str, ...]) -> None:
        self.app, self.prefixes = app, prefixes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] in self.prefixes:
            path = scope["path"] + "/"
            scope = dict(scope, path=path, raw_path=path.encode())
        await self.app(scope, receive, send)


def create_app(settings: Settings | None = None, svc: Ultron | None = None, brain: Brain | None = None) -> FastAPI:
    settings = settings or load_settings()
    if not settings.token or len(settings.token) < 24:
        raise RuntimeError("Set ULTRON_TOKEN to a long random string (24+ characters).")
    run_calendar_check = svc is None  # only against the real iCloud, never in tests
    svc = svc or Ultron(settings, Store(settings.db_path))
    voice = Voice(settings)
    threading.Thread(target=voice.check, daemon=True).start()  # /health then shows if the voice really works
    brain = brain or Brain(svc)
    bridge = create_bridge(svc, brain)
    mcp_app = bridge.streamable_http_app(streamable_http_path="/", stateless_http=True, host="0.0.0.0")

    async def watch_loop() -> None:
        while True:
            await asyncio.sleep(WATCH_INTERVAL_SECONDS)
            alerts = await asyncio.to_thread(watchers.run_all, brain)
            for alert in alerts:
                await asyncio.to_thread(notify, settings, svc.store, alert)

    async def reminder_loop() -> None:
        while True:
            await asyncio.sleep(watchers.REMINDER_INTERVAL_SECONDS)
            try:
                alerts = await asyncio.to_thread(watchers.reminder_alerts, brain)
            except Exception as exc:
                svc.store.audit("ultron", "watcher_error", f"reminder_alerts: {exc}")
                continue
            for alert in alerts:
                await asyncio.to_thread(notify, settings, svc.store, alert)

    async def widget_loop() -> None:
        while True:
            await asyncio.sleep(widget_watch.CHECK_INTERVAL_SECONDS)
            try:
                await asyncio.to_thread(widget_watch.check, settings, svc.store, svc.notes)
            except Exception as exc:
                svc.store.audit("ultron", "watcher_error", f"widget_watch: {exc}")

    calendar_check: dict = {"write_test": svc.store.get("calendar.write_test", "not run"),
                            "request_test": svc.store.get("calendar.request_test", "not run"),
                            "default_calendar_is_main": None}

    def check_calendar() -> None:
        """Prove Ultron can add, move, read back and delete events. Runs at start until it
        has passed once, so later restarts don't keep adding test events to Kyler's calendar."""
        try:
            name = svc.calendar.default_calendar_name()
            calendar_check["default_calendar_is_main"] = name.strip().lower() in MAIN_CALENDAR_NAMES
            if calendar_check["write_test"] != "ok":
                calendar_check["write_test"] = svc.calendar_self_test()
                svc.store.set("calendar.write_test", calendar_check["write_test"])
            tries = int(svc.store.get("calendar.request_test_tries", "0") or 0)
            if (calendar_check["write_test"] == "ok" and calendar_check["request_test"] != "ok"
                    and brain.client and tries < 3):
                from .agent import calendar_agent_self_test

                svc.store.set("calendar.request_test_tries", str(tries + 1))
                calendar_check["request_test"] = "running"
                try:
                    calendar_check["request_test"] = calendar_agent_self_test(brain)
                except Exception as exc:
                    calendar_check["request_test"] = f"failed: {exc}"
                svc.store.set("calendar.request_test", calendar_check["request_test"])
        except Exception as exc:
            calendar_check["write_test"] = f"failed: {exc}"
        svc.store.audit("ultron", "calendar_self_test", str(calendar_check))

    try:
        voice_chat_check: dict = json.loads(svc.store.get("voice_chat.test", "") or "{}") or {"result": "not run"}
    except ValueError:
        voice_chat_check = {"result": "not run"}

    def check_voice_chat() -> None:
        """Prove the new talking path works with the real AI (streams, answers, opens a panel). Runs at start
        until it has passed once (at most 3 tries, about 1-2 cents each)."""
        nonlocal voice_chat_check
        tries = int(svc.store.get("voice_chat.tries", "0") or 0)
        if voice_chat_check.get("result") == "ok" or tries >= 3:
            return
        svc.store.set("voice_chat.tries", str(tries + 1))
        voice_chat_check = {"result": "running"}
        try:
            from .agent import voice_chat_self_test

            voice_chat_check = voice_chat_self_test(brain)
        except Exception as exc:
            voice_chat_check = {"result": f"failed: {type(exc).__name__}: {exc}"[:300]}
        svc.store.set("voice_chat.test", json.dumps(voice_chat_check))
        svc.store.audit("ultron", "voice_chat_self_test", json.dumps(voice_chat_check)[:500])

    async def connect_twilio() -> None:
        try:
            result = await asyncio.to_thread(point_twilio_at_ultron, settings)
            svc.store.audit("ultron", "twilio_webhook", result)
        except Exception as exc:
            svc.store.audit("ultron", "tool_error", f"twilio webhook: {exc}")

    async def connect_telegram() -> None:
        try:
            result = await asyncio.to_thread(telegram.connect, settings)
            svc.store.audit("ultron", "telegram_webhook", result)
        except Exception as exc:
            svc.store.audit("ultron", "tool_error", f"telegram webhook: {exc}")

    async def learn_loop() -> None:
        """Keep getting to know Kyler: from new conversations every few minutes, and from
        connected accounts once a day."""
        while True:
            await asyncio.sleep(learn.LEARN_INTERVAL_SECONDS)
            for step in (learn.learn_from_conversations, learn.learn_from_accounts):
                try:
                    await asyncio.to_thread(step, brain)
                except Exception as exc:
                    svc.store.audit("ultron", "watcher_error", f"{step.__name__}: {exc}")

    async def reflect_loop() -> None:
        while True:
            await asyncio.sleep(REFLECT_INTERVAL_SECONDS)
            try:
                await asyncio.to_thread(improve.reflect, brain)
            except Exception as exc:
                svc.store.audit("ultron", "reflect_error", str(exc))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = [asyncio.create_task(reflect_loop()), asyncio.create_task(learn_loop())] if brain.client else []
        if settings.icloud_configured and run_calendar_check:
            threading.Thread(target=check_calendar, daemon=True).start()
        if brain.client and run_calendar_check:  # same switch: tests don't run start-up self-tests
            threading.Thread(target=check_voice_chat, daemon=True).start()
        if settings.sms_configured:
            tasks.append(asyncio.create_task(connect_twilio()))
        if settings.telegram_configured:
            tasks.append(asyncio.create_task(connect_telegram()))
        if settings.sms_configured or settings.telegram_configured:
            tasks.append(asyncio.create_task(watch_loop()))
            if settings.icloud_configured:
                tasks.append(asyncio.create_task(reminder_loop()))
        if settings.widget_watch_configured:
            tasks.append(asyncio.create_task(widget_loop()))
        async with bridge.session_manager.run():
            yield
        if pending_replies:  # let replies already being written finish before shutting down
            await asyncio.wait(set(pending_replies), timeout=25)
        for task in tasks:
            task.cancel()

    pending_replies: set[asyncio.Task] = set()
    app = FastAPI(title="Ultron", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc, app.state.brain = svc, brain

    def require_token(authorization: str = Header(default="")) -> None:
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied, settings.token):
            raise HTTPException(status_code=401, detail="Bad token")

    @app.get("/health")
    def health() -> dict:
        import os

        return {"ok": True, "icloud": settings.icloud_configured, "brain": bool(brain.client),
                "sms": settings.sms_configured,
                "telegram": {"bot": settings.telegram_configured,
                             "linked": bool(telegram.owner_chat(settings, svc.store))},
                "spotify": {"keys": svc.spotify.configured, "linked": svc.spotify.connected},
                "canvas": svc.canvas.status(),
                "obsidian": svc.notes.status(),
                "pc": svc.pc.status(),
                "voice": bool(settings.elevenlabs_api_key),
                "voice_error": voice.last_error,
                "voice_ok": voice.ok,
                "calendar": calendar_check,
                "voice_chat": voice_chat_check,
                "learning": learn.status(svc.store),
                # True when the data folder is a mounted volume, so memory survives redeploys
                "memory_saved": bool(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH"))
                or os.path.ismount(str(settings.data_dir.resolve())),
                "data_dir": str(settings.data_dir)}

    @app.post("/brief", dependencies=[Depends(require_token)])
    def brief() -> dict:
        return {"text": brain.brief()}

    @app.post("/chat", dependencies=[Depends(require_token)])
    def chat(body: ChatIn) -> dict:
        return {"text": brain.chat(body.text, body.channel)}

    @app.post("/chat/stream", dependencies=[Depends(require_token)])
    def chat_stream(body: SpokenIn) -> StreamingResponse:
        """Talking by voice: the reply arrives a few words at a time (one JSON object per line), so the
        screen starts speaking the first sentence while the rest is still being written."""

        def lines():
            try:
                for item in brain.chat_stream(body.text, body.channel, body.screen[:12]):
                    yield json.dumps(item, ensure_ascii=False) + "\n"
            except Exception as exc:  # the screen says something natural instead of going silent
                svc.store.audit("ultron", "chat_stream_error", f"{type(exc).__name__}: {exc}"[:300])
                yield json.dumps({"error": True}) + "\n"

        return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})

    @app.post("/approvals/{approval_id}/approve", dependencies=[Depends(require_token)])
    def approve(approval_id: str) -> dict:
        return {"text": svc.execute_approval(approval_id)}

    @app.post("/approvals/{approval_id}/deny", dependencies=[Depends(require_token)])
    def deny(approval_id: str) -> dict:
        return {"text": svc.deny_approval(approval_id)}

    @app.get("/pc/next", dependencies=[Depends(require_token)])
    async def pc_next(wait: float = 0) -> dict:
        """The PC launcher asks for its next command (waits up to `wait` seconds, max 25)."""
        loop_until = asyncio.get_running_loop().time() + max(0.0, min(wait, 25.0))
        while True:
            cmd = await asyncio.to_thread(svc.pc.next_command)
            if cmd or asyncio.get_running_loop().time() >= loop_until:
                return {"command": cmd}
            await asyncio.sleep(0.4)

    @app.post("/pc/result/{command_id}", dependencies=[Depends(require_token)])
    def pc_result(command_id: str, body: PcResultIn) -> dict:
        return {"ok": svc.pc.report(command_id, body.ok, body.result)}

    @app.post("/feedback", dependencies=[Depends(require_token)])
    def feedback(body: FeedbackIn) -> dict:
        if body.rating not in {"good", "bad"}:
            raise HTTPException(status_code=422, detail="rating must be good or bad")
        last = [h for h in svc.store.history(body.channel, 4) if h["role"] == "assistant"]
        svc.store.add_feedback(body.rating, body.comment, last[-1]["content"] if last else "")
        if body.rating == "bad" and body.comment:
            svc.store.add_lesson(f"Kyler corrected me: {body.comment}", source="feedback")
        return {"text": "Noted."}

    @app.get("/improvements", dependencies=[Depends(require_token)])
    def improvements() -> dict:
        return {"proposed": svc.store.improvements("proposed"), "lessons": svc.store.lessons()}

    @app.post("/lessons/{lesson_id}/forget", dependencies=[Depends(require_token)])
    def forget_lesson(lesson_id: int) -> dict:
        """Remove a wrong lesson (ids are listed by GET /improvements)."""
        return {"ok": svc.store.forget_lesson(lesson_id)}

    @app.get("/memory", dependencies=[Depends(require_token)])
    def memory() -> dict:
        """Everything Ultron has learned about Kyler, newest first."""
        return {"facts": svc.store.recall("", limit=1000), "learning": learn.status(svc.store)}

    @app.post("/memory/learn", dependencies=[Depends(require_token)])
    def learn_now() -> dict:
        """Run both kinds of learning right away (for checks)."""
        return {"conversations": learn.learn_from_conversations(brain, force=True),
                "accounts": learn.learn_from_accounts(brain, force=True)}

    @app.post("/improvements/review", dependencies=[Depends(require_token)])
    def review_now() -> dict:
        return improve.reflect(brain, force=True)

    @app.post("/sms")
    async def sms(request: Request) -> Response:
        if not settings.sms_configured:
            raise HTTPException(status_code=404)
        form = dict(await request.form())
        from twilio.request_validator import RequestValidator

        url = f"{settings.public_base_url}/sms" if settings.public_base_url else str(request.url)
        valid = RequestValidator(settings.twilio_auth_token).validate(
            url, form, request.headers.get("X-Twilio-Signature", "")
        )
        if not valid:
            raise HTTPException(status_code=403)
        if not same_phone(str(form.get("From", "")), settings.owner_phone):
            svc.store.audit("stranger", "sms_ignored", str(form.get("From")))
            return Response(status_code=204)

        # Twilio gives up on a reply after 15 seconds, and a thoughtful answer can take
        # longer, so answer the webhook right away and text the reply when it's ready.
        async def answer(text: str) -> None:
            try:
                reply = await asyncio.to_thread(handle_owner_text, brain, text)
            except Exception as exc:
                svc.store.audit("ultron", "tool_error", f"sms: {exc}")
                reply = "Something went wrong on my end. Try again in a moment."
            try:
                await asyncio.to_thread(send_sms, settings, reply)
            except Exception as exc:
                svc.store.audit("ultron", "tool_error", f"sms send: {exc}")

        body = str(form.get("Body", ""))
        keyword = body.strip().upper()
        if keyword in {"START", "UNSTOP"}:
            return sms_reply(OPT_IN_CONFIRMATION)
        if keyword in CARRIER_KEYWORDS:  # Twilio answers these itself
            return sms_reply("")
        task = asyncio.create_task(answer(body))
        pending_replies.add(task)
        task.add_done_callback(pending_replies.discard)
        return sms_reply("")

    @app.post("/telegram")
    async def telegram_update(request: Request) -> Response:
        if not settings.telegram_configured:
            raise HTTPException(status_code=404)
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(supplied, telegram.webhook_secret(settings)):
            raise HTTPException(status_code=403)
        update = await request.json()
        message = update.get("message") or {}
        chat = str((message.get("chat") or {}).get("id", ""))
        text = (message.get("text") or "").strip()
        if not chat or not text:
            return Response(status_code=200)
        owner = telegram.owner_chat(settings, svc.store)

        if text.startswith("/start"):
            code = text.removeprefix("/start").strip()
            # The secret link code always (re)claims the bot. A plain /start claims it only
            # while nobody has yet, which is the moment right after the bot is created.
            if code == telegram.link_code(settings) or (not owner and not code):
                svc.store.set(telegram.OWNER_KEY, chat)
                svc.store.audit("ultron", "telegram_linked", chat)
                reply = "Ultron here. You're linked. Message me anytime, and I'll send your reminders and alerts here."
                await asyncio.to_thread(telegram.send, settings, svc.store, reply, chat)
                return Response(status_code=200)
        if chat != owner:
            svc.store.audit("stranger", "telegram_ignored", chat)
            return Response(status_code=200)

        async def answer(body: str) -> None:
            try:
                reply = await asyncio.to_thread(handle_owner_text, brain, body, "telegram")
            except Exception as exc:
                svc.store.audit("ultron", "tool_error", f"telegram: {exc}")
                reply = "Something went wrong on my end. Try again in a moment."
            try:
                await asyncio.to_thread(telegram.send, settings, svc.store, reply, chat)
            except Exception as exc:
                svc.store.audit("ultron", "tool_error", f"telegram send: {exc}")

        # Answer Telegram right away; the reply follows as its own message when it's ready.
        task = asyncio.create_task(answer(text))
        pending_replies.add(task)
        task.add_done_callback(pending_replies.discard)
        return Response(status_code=200)

    @app.get("/sms/consent", response_class=HTMLResponse)
    def sms_consent() -> str:
        """Public page describing who gets Ultron's texts and how they opted in.

        Carriers ask for this when the texting number is registered."""
        return CONSENT_PAGE

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy() -> str:
        return PRIVACY_PAGE

    @app.get("/terms", response_class=HTMLResponse)
    def terms() -> str:
        return TERMS_PAGE

    app.include_router(build_hud_router(brain, require_token, voice))
    app.include_router(build_spotify_router(svc.spotify, settings.token, require_token))
    app.include_router(build_canvas_router(svc.canvas, require_token))
    app.include_router(build_atlas_router(svc.notes, settings))

    oauth = OAuth(svc.store, settings.token, settings.public_base_url)
    app.include_router(build_router(oauth))
    app.mount(f"/mcp/{settings.token}", mcp_app)  # old style: key in the link
    app.mount("/mcp", RequireBearer(mcp_app, oauth))  # Claude app connector, signs in with OAuth
    try:  # Obsidian sync (Remotely Save over WebDAV); never let it stop the rest of Ultron
        from .notes_dav import DAV_PREFIX, build_dav_app

        app.mount(DAV_PREFIX, build_dav_app(settings, svc.notes))
        svc.sync_memory_note()
    except Exception as exc:
        svc.store.audit("ultron", "tool_error", f"obsidian webdav: {exc}")
    try:  # the note that shows the Atlas fusion ring inside Obsidian
        ensure_view_note(svc.notes, settings)
    except Exception as exc:
        svc.store.audit("ultron", "tool_error", f"atlas note: {exc}")
    app.add_middleware(AddMcpSlash, prefixes=(f"/mcp/{settings.token}", "/mcp"))
    return app


def main() -> None:
    """Start the server.

    Railway's health check uses $PORT, while the public web address may be set to
    port 8000. Listen on both so the address always reaches Ultron.
    """
    import os
    import socket

    import uvicorn

    ports = sorted({int(os.environ.get("PORT", "8000")), 8000})
    sockets = []
    for port in ports:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
        sockets.append(sock)
    print(f"Ultron listening on port(s) {', '.join(map(str, ports))}", flush=True)
    config = uvicorn.Config(create_app(), proxy_headers=True, forwarded_allow_ips="*")  # Railway terminates HTTPS
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == "__main__":
    main()
