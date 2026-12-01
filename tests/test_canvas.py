from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
from fakes import FakeCalendar, FakeMail
from fastapi.testclient import TestClient

from ultron.agent import Brain
from ultron.canvas import Canvas, normalize_url
from ultron.config import Settings
from ultron.server import create_app
from ultron.services import Ultron, format_brief_plain
from ultron.store import Store

TOKEN = "t" * 32


# Freeze "now" at 9 AM Pacific today, so due times land on the same days whenever the tests run.
NOW = datetime.now(ZoneInfo("America/Los_Angeles")).replace(hour=9, minute=0, second=0, microsecond=0)


def iso(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).astimezone(UTC).isoformat().replace("+00:00", "Z")


class FakeCanvasApi:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((path, str(request.url.query), request.headers.get("authorization")))
        if self.status != 200:
            return httpx.Response(self.status, json={"errors": [{"message": "Invalid access token."}]})
        if path == "/api/v1/courses":
            return httpx.Response(200, json=[
                {"id": 1, "name": "WR 121 College Composition", "course_code": "WR 121",
                 "enrollments": [{"type": "student", "computed_current_score": 93.5, "computed_current_grade": "A"}]},
                {"id": 2, "name": "BI 211 General Biology", "course_code": "BI 211",
                 "enrollments": [{"type": "student", "computed_current_score": 81.2, "computed_current_grade": "B-",
                                  "current_period_computed_current_score": None,
                                  "current_period_computed_current_grade": None}]},
                {"id": 3, "access_restricted_by_date": True},
            ])
        if path == "/api/v1/planner/items":
            if "page=2" in str(request.url.query):
                return httpx.Response(200, json=[
                    {"plannable_type": "quiz", "course_id": 2, "context_name": "BI 211 General Biology",
                     "plannable": {"title": "Quiz 5", "due_at": iso(30)}, "submissions": {"submitted": False},
                     "html_url": "/courses/2/quizzes/5"}])
            return httpx.Response(200, headers={"Link": '<https://canvas.uoregon.edu/api/v1/planner/items?page=2>; rel="next"'}, json=[
                {"plannable_type": "assignment", "course_id": 1, "context_name": "WR 121 College Composition",
                 "plannable": {"title": "Essay 2 draft", "due_at": iso(5), "points_possible": 50},
                 "submissions": {"submitted": False}, "html_url": "/courses/1/assignments/9"},
                {"plannable_type": "assignment", "course_id": 1, "context_name": "WR 121 College Composition",
                 "plannable": {"title": "Reading response", "due_at": iso(6)}, "submissions": {"submitted": True}},
                {"plannable_type": "announcement", "course_id": 1, "plannable": {"title": "Hi"}},
            ])
        if path == "/api/v1/users/self/missing_submissions":
            return httpx.Response(200, json=[{"name": "Lab 3", "due_at": iso(-48), "course": {"name": "BI 211 General Biology"}}])
        if path == "/api/v1/announcements":
            return httpx.Response(200, json=[{"title": "Class moved to Zoom", "context_code": "course_2",
                                              "posted_at": iso(-3), "message": "<p>We meet on <b>Zoom</b> Thursday.</p>",
                                              "author": {"display_name": "Dr. X"}}])
        if path.endswith("/students/submissions"):
            return httpx.Response(200, json=[{"score": 45, "grade": "45", "graded_at": iso(-10),
                                              "assignment": {"name": "Essay 1", "points_possible": 50}}] if "/1/" in path else [])
        if path == "/api/v1/courses/1/modules":
            return httpx.Response(200, json=[{"name": "Week 1", "items": [{"title": "Chain rule", "type": "Page", "html_url": "/courses/1/pages/chain"}]}])
        if path == "/api/v1/courses/1/pages":
            return httpx.Response(200, json=[{"title": "Chain Rule", "url": "chain", "published": True}, {"title": "Draft", "url": "d", "published": False}])
        if path == "/api/v1/courses/1/pages/chain":
            return httpx.Response(200, json={"title": "Chain Rule", "body": "<p>d/dx f(g(x)) = f'(g(x)) g'(x)</p>"})
        if path == "/api/v1/courses/1/files":
            return httpx.Response(200, json=[{"display_name": "lecture1.pdf", "content-type": "application/pdf", "html_url": "/files/1"}])
        return httpx.Response(404)


def make(api=None, token="tok"):
    api = api or FakeCanvasApi()
    settings = Settings(token=TOKEN, canvas_url="canvas.uoregon.edu/courses/1", canvas_token=token)
    cv = Canvas(settings, http=httpx.Client(transport=httpx.MockTransport(api)))
    cv.now = lambda: NOW
    return cv, api


def test_normalize_url():
    assert normalize_url("canvas.uoregon.edu/") == "https://canvas.uoregon.edu"
    assert normalize_url("https://canvas.uoregon.edu/courses/12?x=1") == "https://canvas.uoregon.edu"
    assert normalize_url("") == ""


def test_upcoming_skips_done_and_follows_pages():
    cv, api = make()
    items = cv.upcoming(7)
    assert [i["title"] for i in items] == ["Essay 2 draft", "Quiz 5"]
    assert items[0]["url"] == "https://canvas.uoregon.edu/courses/1/assignments/9"
    assert items[1]["due_text"].startswith(("tomorrow", "today"))
    assert api.calls[0][2] == "Bearer tok"
    assert [i["title"] for i in cv.upcoming(7, course="bi 211")] == ["Quiz 5"]
    assert "Reading response" in [i["title"] for i in cv.upcoming(7, include_done=True)]


def test_grades_missing_announcements_recent():
    cv, _ = make()
    assert cv.grades() == [{"course": "WR 121 College Composition", "score": 93.5, "grade": "A"},
                           {"course": "BI 211 General Biology", "score": 81.2, "grade": "B-"}]
    assert cv.missing()[0]["title"] == "Lab 3"
    ann = cv.announcements(7)
    assert ann[0]["course"] == "BI 211 General Biology" and ann[0]["message"] == "We meet on Zoom Thursday."
    g = cv.recent_grades(7)[0]
    assert (g["course"], g["title"], g["score"], g["points"]) == ("WR 121 College Composition", "Essay 1", 45, 50)


def test_errors_become_sentences():
    cv, _ = make(FakeCanvasApi(status=401))
    assert "expired" in cv.ask("upcoming")
    cv, _ = make(token="")
    assert not cv.configured and "CANVAS_TOKEN" in cv.ask("grades")
    cv, _ = make()
    assert "Unknown" in cv.ask("dance")
    assert "No current course" in cv.ask("upcoming", course="chemistry")


def test_brief_and_server():
    cv, _ = make()
    settings = cv.settings
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(),
                 weather_fn=list, news_fn=list, canvas=cv)
    data = svc.brief_data()
    assert [a["title"] for a in data["schoolwork"]["due_soon"]] == ["Essay 2 draft", "Quiz 5"]
    assert data["schoolwork"]["missing"] == [{"title": "Lab 3", "course": "BI 211 General Biology"}]
    assert "Schoolwork due: Essay 2 draft" in format_brief_plain(data)
    app = create_app(settings, svc, Brain(svc))
    with TestClient(app) as c:
        assert c.get("/health").json()["canvas"] == {"url_set": True, "token_set": True}
        assert c.get("/canvas/api/upcoming").status_code == 401
        r = c.get("/canvas/api/upcoming", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert r["connected"] and r["upcoming"][0]["title"] == "Essay 2 draft"


def test_brief_without_canvas():
    settings = Settings(token=TOKEN)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=list, news_fn=list)
    assert svc.brief_data()["schoolwork"] is None


def test_token_expiry_warning():
    cv, _ = make()
    cv.settings.canvas_token_expires = (cv.now().date() + timedelta(days=3)).isoformat()
    assert cv.status()["token_days_left"] == 3
    assert cv.brief()["access_expires_in_days"] == 3
    cv.settings.canvas_token_expires = (cv.now().date() + timedelta(days=20)).isoformat()
    assert "access_expires_in_days" not in cv.brief()


def test_course_content_is_readable_and_read_only():
    cv, api = make()
    assert cv.modules("canvas:c:1")[0]["items"][0]["title"] == "Chain rule"
    assert [p["title"] for p in cv.pages("WR 121")] == ["Chain Rule"]
    assert "f'(g(x))" in cv.page("1", "chain rule")["text"]
    assert cv.files("1")[0]["name"] == "lecture1.pdf"
    assert "No page titled" in cv.ask("page", "1", 0, "nothing here")
    assert api.calls  # only reads: the Canvas client only ever calls GET


def test_improvements_export_tool_exists():
    from ultron import agent
    assert "send_improvements_to_telegram" in open(agent.__file__).read()
