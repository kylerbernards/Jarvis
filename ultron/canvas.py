"""Canvas: Ultron reads Kyler's college Canvas (assignments, due dates, grades, announcements).

Read-only. Needs two Railway variables:
  CANVAS_URL    the school's Canvas address, e.g. https://canvas.uoregon.edu
  CANVAS_TOKEN  an access token Kyler makes in Canvas: Account > Settings >
                "+ New Access Token". Ultron never submits, posts or changes anything.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from html import unescape
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .config import Settings

MAX_PAGES = 5


class CanvasError(RuntimeError):
    pass


def normalize_url(raw: str) -> str:
    """Accept 'school.instructure.com', 'https://school.instructure.com/' or a pasted page link."""
    raw = raw.strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    m = re.match(r"(https?://[^/?#]+)", raw)
    return m.group(1).rstrip("/") if m else ""


def _plain(html: str, limit: int = 600) -> str:
    text = re.sub(r"<(br|/p|/div|/li)[^>]*>", "\n", html or "", flags=re.IGNORECASE)
    text = unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _when(iso: str | None, tz: ZoneInfo) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(tz)
    except ValueError:
        return None


def _say_due(dt: datetime | None, now: datetime) -> str:
    """'today 11:59 PM', 'tomorrow 9:00 AM', 'Thu Dec 4 11:59 PM'."""
    if not dt:
        return "no due date"
    clock = dt.strftime("%I:%M %p").lstrip("0")
    days = (dt.date() - now.date()).days
    if days == 0:
        return f"today {clock}"
    if days == 1:
        return f"tomorrow {clock}"
    if days == -1:
        return f"yesterday {clock}"
    return f"{dt:%a %b} {dt.day} {clock}"


class Canvas:
    def __init__(self, settings: Settings, http: httpx.Client | None = None) -> None:
        self.settings = settings
        self.base = normalize_url(settings.canvas_url)
        self.tz = ZoneInfo(settings.timezone)
        self.http = http or httpx.Client(timeout=20, follow_redirects=True)
        self._courses: tuple[float, list[dict]] | None = None

    # --- setup ---------------------------------------------------------------
    @property
    def configured(self) -> bool:
        return bool(self.base and self.settings.canvas_token)

    def status(self) -> dict:
        out = {"url_set": bool(self.base), "token_set": bool(self.settings.canvas_token)}
        if (days := self.token_days_left()) is not None:
            out["token_days_left"] = days
        return out

    def token_days_left(self) -> int | None:
        """Days until the access token expires (UO caps tokens at 30 days), from CANVAS_TOKEN_EXPIRES."""
        raw = self.settings.canvas_token_expires.strip()
        if not raw:
            return None
        try:
            return (date.fromisoformat(raw[:10]) - self.now().date()).days
        except ValueError:
            return None

    def now(self) -> datetime:
        return datetime.now(self.tz)

    # --- HTTP ----------------------------------------------------------------
    def _get(self, path: str, params: Any = None) -> Any:
        """GET a Canvas API path, following page links. Lists are joined across pages."""
        if not self.configured:
            missing = [n for n, v in (("CANVAS_URL", self.base), ("CANVAS_TOKEN", self.settings.canvas_token)) if not v]
            raise CanvasError(f"Canvas isn't connected yet ({' and '.join(missing)} missing in Railway).")
        url = f"{self.base}/api/v1{path}"
        headers = {"Authorization": f"Bearer {self.settings.canvas_token}"}
        out: list = []
        for _ in range(MAX_PAGES):
            try:
                r = self.http.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                raise CanvasError(f"Couldn't reach Canvas ({exc.__class__.__name__}).") from exc
            if r.status_code == 401:
                raise CanvasError("Canvas rejected the access token. It may have expired: make a new one in "
                                  "Canvas (Account > Settings > New Access Token) and replace CANVAS_TOKEN in Railway.")
            if r.status_code == 404:
                raise CanvasError(f"Canvas says {path} doesn't exist (check CANVAS_URL).")
            if r.status_code >= 400:
                raise CanvasError(f"Canvas answered {r.status_code} for {path}.")
            data = r.json()
            if not isinstance(data, list):
                return data
            out.extend(data)
            nxt = r.links.get("next", {}).get("url")
            if not nxt:
                break
            url, params = nxt, None  # the next link already carries the query
        return out

    # --- courses & grades ------------------------------------------------------
    def courses(self) -> list[dict]:
        """Kyler's current courses with their current grade, cached for 10 minutes."""
        import time

        if self._courses and self._courses[0] > time.time():
            return self._courses[1]
        raw = self._get("/courses", [("enrollment_state", "active"), ("per_page", "100"),
                                     ("include[]", "total_scores"), ("include[]", "term"),
                                     ("include[]", "current_grading_period_scores")])
        out = []
        for c in raw:
            if not isinstance(c, dict) or c.get("access_restricted_by_date") or not c.get("name"):
                continue
            enr = next((e for e in c.get("enrollments", []) if e.get("type") in ("student", "StudentEnrollment")),
                       (c.get("enrollments") or [{}])[0])
            # Grading-period fields come back null at UO, so fall back to the course total.
            score = next((v for v in (enr.get("current_period_computed_current_score"),
                                      enr.get("computed_current_score")) if v is not None), None)
            grade = next((v for v in (enr.get("current_period_computed_current_grade"),
                                      enr.get("computed_current_grade")) if v is not None), None)
            out.append({"id": c["id"], "name": c["name"], "code": c.get("course_code", ""),
                        "term": (c.get("term") or {}).get("name", ""),
                        "score": score, "grade": grade})
        self._courses = (time.time() + 600, out)
        return out

    def _course_names(self) -> dict[int, str]:
        return {c["id"]: c["name"] for c in self.courses()}

    def _match_course(self, name: str) -> dict | None:
        name = name.strip().lower().removeprefix("canvas:c:")
        if not name:
            return None
        for c in self.courses():
            if name == str(c.get("id")):
                return c
            if name in c["name"].lower() or name in c["code"].lower():
                return c
        return None

    def grades(self) -> list[dict]:
        return [{"course": c["name"], "score": c["score"], "grade": c["grade"]} for c in self.courses()]

    # --- assignments --------------------------------------------------------------
    def upcoming(self, days: int = 7, course: str = "", include_done: bool = False) -> list[dict]:
        """Assignments, quizzes and discussions due in the next `days` days, soonest first."""
        now = self.now()
        start = now - timedelta(hours=1)
        end = now + timedelta(days=max(1, min(days, 60)))
        items = self._get("/planner/items", [
            ("start_date", start.astimezone(UTC).isoformat()),
            ("end_date", end.astimezone(UTC).isoformat()),
            ("per_page", "100"),
        ])
        want = self._match_course(course) if course else None
        if course and not want:
            raise CanvasError(f"No current course matches '{course}'.")
        out = []
        for it in items:
            p = it.get("plannable") or {}
            kind = it.get("plannable_type", "")
            if kind in ("announcement", "calendar_event", "planner_note") and not p.get("due_at"):
                continue
            if want and it.get("course_id") != want["id"]:
                continue
            sub = it.get("submissions") or {}
            done = bool(sub.get("submitted") or sub.get("graded") or sub.get("excused")
                        or (it.get("planner_override") or {}).get("marked_complete"))
            if done and not include_done:
                continue
            due = _when(p.get("due_at") or it.get("plannable_date"), self.tz)
            out.append({
                "title": p.get("title") or p.get("name") or "Untitled",
                "course": it.get("context_name") or "",
                "type": kind.replace("_", " "),
                "due": due.isoformat() if due else None,
                "due_text": _say_due(due, now),
                "points": p.get("points_possible"),
                "done": done,
                "late": bool(sub.get("late")),
                "missing": bool(sub.get("missing")),
                "url": self.base + it["html_url"] if str(it.get("html_url", "")).startswith("/") else it.get("html_url", ""),
            })
        out.sort(key=lambda a: a["due"] or "9999")
        return out

    def missing(self) -> list[dict]:
        """Past-due work Canvas marks missing."""
        now = self.now()
        raw = self._get("/users/self/missing_submissions", [("include[]", "course"), ("filter[]", "submittable"),
                                                           ("per_page", "100")])
        out = []
        for a in raw:
            due = _when(a.get("due_at"), self.tz)
            out.append({"title": a.get("name", "Untitled"), "course": (a.get("course") or {}).get("name", ""),
                        "due": due.isoformat() if due else None, "due_text": _say_due(due, now),
                        "points": a.get("points_possible"), "url": a.get("html_url", "")})
        out.sort(key=lambda a: a["due"] or "")
        return out

    def recent_grades(self, days: int = 7) -> list[dict]:
        """Assignments graded in the last `days` days, newest first."""
        since = (self.now() - timedelta(days=max(1, min(days, 60)))).astimezone(UTC).isoformat()
        out = []
        for c in self.courses():
            try:
                subs = self._get(f"/courses/{c['id']}/students/submissions", [
                    ("student_ids[]", "self"), ("graded_since", since), ("include[]", "assignment"),
                    ("per_page", "100")])
            except CanvasError:
                continue
            for s in subs:
                if s.get("score") is None or not s.get("graded_at"):
                    continue
                a = s.get("assignment") or {}
                out.append({"course": c["name"], "title": a.get("name", "Assignment"),
                            "score": s["score"], "points": a.get("points_possible"),
                            "grade": s.get("grade"), "graded_at": s["graded_at"]})
        out.sort(key=lambda g: g["graded_at"], reverse=True)
        return out

    # --- announcements ----------------------------------------------------------------
    def announcements(self, days: int = 7, course: str = "") -> list[dict]:
        courses = self.courses()
        if course:
            match = self._match_course(course)
            if not match:
                raise CanvasError(f"No current course matches '{course}'.")
            courses = [match]
        if not courses:
            return []
        start = self.now() - timedelta(days=max(1, min(days, 60)))
        params = [("context_codes[]", f"course_{c['id']}") for c in courses]
        params += [("start_date", start.date().isoformat()), ("end_date", (self.now() + timedelta(days=1)).date().isoformat()),
                   ("per_page", "50")]
        raw = self._get("/announcements", params)
        names = {f"course_{c['id']}": c["name"] for c in courses}
        out = []
        for a in raw:
            posted = _when(a.get("posted_at"), self.tz)
            out.append({"course": names.get(a.get("context_code", ""), ""), "title": a.get("title", ""),
                        "posted": posted.isoformat() if posted else None,
                        "by": (a.get("author") or {}).get("display_name", ""),
                        "message": _plain(a.get("message", "")), "url": a.get("html_url", "")})
        out.sort(key=lambda a: a["posted"] or "", reverse=True)
        return out

    # --- course content (read-only): modules, pages, file names --------------------------
    def _need_course(self, course: str) -> dict:
        match = self._match_course(course)
        if not match:
            raise CanvasError(f"No current course matches '{course}'. Say which course (name, code or id).")
        return match

    def modules(self, course: str) -> list[dict]:
        c = self._need_course(course)
        raw = self._get(f"/courses/{c['id']}/modules", [("include[]", "items"), ("per_page", "50")])
        return [{"course": c["name"], "module": m.get("name", ""),
                 "items": [{"title": i.get("title", ""), "type": i.get("type", ""), "url": i.get("html_url", "")}
                           for i in m.get("items") or []]} for m in raw]

    def pages(self, course: str) -> list[dict]:
        c = self._need_course(course)
        raw = self._get(f"/courses/{c['id']}/pages", [("per_page", "100"), ("sort", "title")])
        return [{"course": c["name"], "title": p.get("title", ""), "slug": p.get("url", "")}
                for p in raw if p.get("published", True)]

    def page(self, course: str, title: str, limit: int = 6000) -> dict:
        c = self._need_course(course)
        want = title.strip().lower()
        if not want:
            raise CanvasError("Which page? Give its title (use pages to list them).")
        hits = [p for p in self.pages(course) if want == p["title"].lower() or want == p["slug"].lower()]
        hits = hits or [p for p in self.pages(course) if want in p["title"].lower()]
        if not hits:
            raise CanvasError(f"No page titled '{title}' in {c['name']}.")
        data = self._get(f"/courses/{c['id']}/pages/{hits[0]['slug']}")
        return {"course": c["name"], "title": data.get("title", ""), "text": _plain(data.get("body", ""), limit)}

    def files(self, course: str) -> list[dict]:
        c = self._need_course(course)
        raw = self._get(f"/courses/{c['id']}/files", [("per_page", "100")])
        return [{"course": c["name"], "name": f.get("display_name", ""), "type": f.get("content-type", ""),
                 "url": f.get("url", "") and f.get("html_url", "")} for f in raw if not f.get("locked")]

    # --- the morning brief ------------------------------------------------------------
    def brief(self, today: date | None = None) -> dict:
        """What's due today and tomorrow, anything missing, and new announcements since yesterday."""
        due = [a for a in self.upcoming(days=2)
               if a["due"] and datetime.fromisoformat(a["due"]).date() <= (today or self.now().date()) + timedelta(days=1)]
        out: dict[str, Any] = {"due_soon": [{k: a[k] for k in ("title", "course", "due_text")} for a in due[:8]]}
        days_left = self.token_days_left()
        if days_left is not None and days_left <= 5:
            out["access_expires_in_days"] = max(days_left, 0)
        try:
            out["missing"] = [{k: a[k] for k in ("title", "course")} for a in self.missing()[:5]]
        except CanvasError:
            out["missing"] = []
        try:
            out["new_announcements"] = [{"course": a["course"], "title": a["title"]} for a in self.announcements(days=1)[:4]]
        except CanvasError:
            out["new_announcements"] = []
        return out

    # --- one entry point for the voice brain and connector ------------------------------
    def ask(self, what: str, course: str = "", days: int = 0, item: str = "") -> str:
        """Plain-text answers; errors become sentences so tools never crash."""
        import json

        try:
            w = what.lower().strip()
            if w in ("upcoming", "due", "assignments", "homework"):
                items = self.upcoming(days or 7, course)
                if not items:
                    return f"Nothing due in the next {days or 7} days" + (f" for {course}." if course else ".")
                return json.dumps(items, ensure_ascii=False)
            if w == "missing":
                items = self.missing()
                return json.dumps(items, ensure_ascii=False) if items else "Nothing is marked missing."
            if w in ("grades", "grade"):
                g = self.grades()
                if course:
                    g = [x for x in g if course.lower() in x["course"].lower()]
                return json.dumps(g, ensure_ascii=False) if g else "No current courses found."
            if w in ("recent_grades", "graded"):
                items = self.recent_grades(days or 7)
                return json.dumps(items, ensure_ascii=False) if items else "Nothing new was graded."
            if w in ("announcements", "news"):
                items = self.announcements(days or 7, course)
                return json.dumps(items, ensure_ascii=False) if items else "No new announcements."
            if w == "courses":
                return json.dumps(self.courses(), ensure_ascii=False)
            if w == "modules":
                return json.dumps(self.modules(course), ensure_ascii=False)
            if w == "pages":
                return json.dumps(self.pages(course), ensure_ascii=False)
            if w == "page":
                return json.dumps(self.page(course, item), ensure_ascii=False)
            if w == "files":
                return json.dumps(self.files(course), ensure_ascii=False)
            return ("Unknown Canvas request. Use upcoming, missing, grades, recent_grades, announcements, courses, "
                    "modules, pages, page or files.")
        except CanvasError as exc:
            return str(exc)
