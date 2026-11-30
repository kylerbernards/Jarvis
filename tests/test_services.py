from datetime import date

import pytest

from fakes import FakeCalendar, FakeMail
from ultron.config import Settings
from ultron.services import NotConfigured, Ultron, format_brief_plain
from ultron.store import Store


def make(**kw):
    mail, cal = FakeMail(), FakeCalendar()
    svc = Ultron(Settings(), Store(), mail=mail, calendar=cal,
                 weather_fn=lambda: [{"temperature": 45, "unit": "F", "summary": "Light Rain"}],
                 news_fn=lambda: [{"title": "Headline one"}], **kw)
    return svc, mail, cal


def test_send_email_needs_approval():
    svc, mail, _ = make()
    msg = svc.send_email("sam@example.com", "Re: Dinner", "Yes!")
    assert mail.sent == [] and "approval" in msg.lower()
    aid = svc.store.pending_approvals()[0]["id"]
    assert svc.execute_approval(aid).startswith("Done")
    assert mail.sent == [("sam@example.com", "Re: Dinner", "Yes!")]
    assert "already approved" in svc.execute_approval(aid)


def test_deny_and_delete_paths():
    svc, mail, cal = make()
    svc.trash_email("101")
    svc.delete_event("e1", "Standup")
    a, b = svc.store.pending_approvals()
    assert svc.deny_approval(a["id"]).startswith("Cancelled")
    svc.execute_approval(b["id"])
    assert mail.trashed == [] and cal.deleted == ["e1"]


def test_low_risk_runs_immediately():
    svc, mail, _ = make()
    svc.file_email("101", "Archive")
    svc.draft_email("a@b.c", "s", "b")
    assert mail.moved == [("101", "Archive")] and mail.drafts == [("a@b.c", "s")]
    assert "Added tentative" in svc.add_event("Hold", "2026-12-01T09:00", "2026-12-01T10:00")


def test_bad_date_is_explained():
    svc, _, _ = make()
    with pytest.raises(ValueError, match="ISO"):
        svc.add_event("x", "tomorrow at 3", "2026-12-01T10:00")


def test_not_configured():
    svc = Ultron(Settings(), Store(), weather_fn=lambda: [], news_fn=lambda: [])
    with pytest.raises(NotConfigured):
        svc.list_email()
    data = svc.brief_data(date(2026, 11, 30))
    assert data["events"] is None and data["errors"] == []


def test_brief_plain():
    svc, _, _ = make()
    svc.send_email("x@y.z", "s", "b")
    text = format_brief_plain(svc.brief_data(date(2026, 11, 30)))
    assert "Monday, November 30" in text and "45°F" in text and "Standup" in text
    assert "Pay rent" in text and "Dinner Friday?" in text and "await your approval" in text
