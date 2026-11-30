"""iCloud Mail over IMAP (reading, filing, drafts) and SMTP (sending).

iCloud has no public mail API, so this uses the standard protocols with an
app-specific password. Hosts are Apple's documented ones.
"""

from __future__ import annotations

import email
import email.policy
import imaplib
import re
import smtplib
import time
from contextlib import contextmanager
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from typing import Callable, Iterator

IMAP_HOST = "imap.mail.me.com"
IMAP_PORT = 993
SMTP_HOST = "smtp.mail.me.com"
SMTP_PORT = 587

MAX_BODY_CHARS = 20_000
SNIPPET_CHARS = 200

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return _WS_RE.sub(" ", _TAG_RE.sub(" ", html)).strip()


def body_text(msg: email.message.Message) -> str:
    """Best plain-text body of a message (falls back to stripped HTML)."""
    plain, html = None, None
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.get_content_maintype() == "multipart":
            continue
        if part.get("Content-Disposition", "").lower().startswith("attachment"):
            continue
        ctype = part.get_content_type()
        try:
            payload = part.get_payload(decode=True)
            if payload is None:
                continue
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if ctype == "text/plain" and plain is None:
            plain = text
        elif ctype == "text/html" and html is None:
            html = text
    if plain is not None:
        return plain.strip()
    if html is not None:
        return _html_to_text(html)
    return ""


def summarize(raw: bytes, uid: str, flags: str = "") -> dict:
    """Turn raw RFC822 bytes into a small dict the assistant can read."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    text = body_text(msg)
    try:
        date = parsedate_to_datetime(msg["Date"]).isoformat() if msg["Date"] else ""
    except (TypeError, ValueError):
        date = str(msg["Date"] or "")
    return {
        "uid": uid,
        "from": str(msg["From"] or ""),
        "to": str(msg["To"] or ""),
        "subject": str(msg["Subject"] or "(no subject)"),
        "date": date,
        "unread": "\\Seen" not in flags,
        "snippet": _WS_RE.sub(" ", text)[:SNIPPET_CHARS],
        "body": text[:MAX_BODY_CHARS],
    }


def _imap_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class ICloudMail:
    def __init__(
        self,
        username: str,
        app_password: str,
        imap_factory: Callable[..., imaplib.IMAP4] | None = None,
        smtp_factory: Callable[..., smtplib.SMTP] | None = None,
    ):
        self.username = username
        self.app_password = app_password
        self._imap_factory = imap_factory or (lambda: imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT))
        self._smtp_factory = smtp_factory or (lambda: smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30))

    @contextmanager
    def _imap(self, folder: str = "INBOX", readonly: bool = True) -> Iterator[imaplib.IMAP4]:
        conn = self._imap_factory()
        try:
            conn.login(self.username, self.app_password)
            typ, _ = conn.select(_imap_quote(folder), readonly=readonly)
            if typ != "OK":
                raise ValueError(f"Mailbox not found: {folder}")
            yield conn
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    # ---- reading -------------------------------------------------------

    def folders(self) -> list[str]:
        conn = self._imap_factory()
        try:
            conn.login(self.username, self.app_password)
            _, data = conn.list()
        finally:
            conn.logout()
        names = []
        for line in data or []:
            text = line.decode() if isinstance(line, bytes) else str(line)
            m = re.search(r'"([^"]*)"\s*$', text) or re.search(r"(\S+)\s*$", text)
            if m:
                names.append(m.group(1))
        return names

    def _fetch(self, conn: imaplib.IMAP4, uids: list[str], with_body: bool) -> list[dict]:
        out = []
        for uid in uids:
            what = "(FLAGS BODY.PEEK[])" if with_body else "(FLAGS BODY.PEEK[HEADER] BODY.PEEK[TEXT]<0.4000>)"
            typ, data = conn.uid("FETCH", uid, what)
            if typ != "OK" or not data:
                continue
            raw, flags = b"", ""
            for item in data:
                if isinstance(item, tuple):
                    flags += item[0].decode(errors="replace")
                    raw += item[1]
            if raw:
                d = summarize(raw, uid, flags)
                if not with_body:
                    d.pop("body", None)
                out.append(d)
        return out

    def list_messages(self, folder: str = "INBOX", unread_only: bool = True, limit: int = 10) -> list[dict]:
        with self._imap(folder) as conn:
            typ, data = conn.uid("SEARCH", None, "UNSEEN" if unread_only else "ALL")
            uids = (data[0].split() if typ == "OK" and data and data[0] else [])
            uids = [u.decode() for u in uids][-limit:][::-1]  # newest first
            return self._fetch(conn, uids, with_body=False)

    def search(self, query: str, folder: str = "INBOX", limit: int = 10) -> list[dict]:
        with self._imap(folder) as conn:
            typ, data = conn.uid("SEARCH", "CHARSET", "UTF-8", "TEXT", _imap_quote(query))
            uids = (data[0].split() if typ == "OK" and data and data[0] else [])
            uids = [u.decode() for u in uids][-limit:][::-1]
            return self._fetch(conn, uids, with_body=False)

    def read_message(self, uid: str, folder: str = "INBOX") -> dict:
        with self._imap(folder) as conn:
            found = self._fetch(conn, [uid], with_body=True)
        if not found:
            raise ValueError(f"No message {uid} in {folder}")
        return found[0]

    # ---- low-risk changes ------------------------------------------------

    def mark_read(self, uid: str, folder: str = "INBOX", read: bool = True) -> None:
        with self._imap(folder, readonly=False) as conn:
            conn.uid("STORE", uid, "+FLAGS" if read else "-FLAGS", "(\\Seen)")

    def move_message(self, uid: str, destination: str, folder: str = "INBOX") -> None:
        with self._imap(folder, readonly=False) as conn:
            typ, _ = conn.uid("MOVE", uid, _imap_quote(destination))
            if typ != "OK":
                typ, _ = conn.uid("COPY", uid, _imap_quote(destination))
                if typ != "OK":
                    raise ValueError(f"Could not move message to {destination}")
                conn.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
                conn.uid("EXPUNGE", uid)

    def save_draft(self, to: str, subject: str, body: str, cc: str = "") -> None:
        msg = self._build(to, subject, body, cc)
        conn = self._imap_factory()
        try:
            conn.login(self.username, self.app_password)
            conn.append(_imap_quote("Drafts"), "(\\Draft)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        finally:
            conn.logout()

    # ---- risky changes (only called after Kyler approves) ----------------

    def send(self, to: str, subject: str, body: str, cc: str = "") -> None:
        msg = self._build(to, subject, body, cc)
        with self._smtp_factory() as smtp:
            smtp.starttls()
            smtp.login(self.username, self.app_password)
            smtp.send_message(msg)

    def trash(self, uid: str, folder: str = "INBOX") -> None:
        self.move_message(uid, "Deleted Messages", folder)

    def _build(self, to: str, subject: str, body: str, cc: str = "") -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = self.username
        msg["To"] = to
        if cc:
            msg["Cc"] = cc
        msg["Subject"] = subject
        msg.set_content(body)
        return msg
