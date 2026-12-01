"""Fake iCloud services so tests never touch the network."""

from datetime import date, datetime


class FakeMail:
    def __init__(self, messages=None):
        self.messages = messages or [
            {"uid": "101", "from": "Sam <sam@example.com>", "to": "k@icloud.com", "subject": "Dinner Friday?",
             "date": "2026-11-30T08:00:00", "unread": True, "snippet": "Are we still on?", "body": "Are we still on?"},
        ]
        self.sent, self.trashed, self.drafts, self.moved = [], [], [], []

    def list_messages(self, folder="INBOX", unread_only=True, limit=10):
        return [dict(m) for m in self.messages][:limit]

    def search(self, query, folder="INBOX", limit=10):
        return [m for m in self.messages if query.lower() in (m["subject"] + m["body"]).lower()]

    def read_message(self, uid, folder="INBOX"):
        for m in self.messages:
            if m["uid"] == uid:
                return dict(m)
        raise ValueError("missing")

    def mark_read(self, uid, folder="INBOX", read=True):
        pass

    def move_message(self, uid, destination, folder="INBOX"):
        self.moved.append((uid, destination))

    def save_draft(self, to, subject, body, cc=""):
        self.drafts.append((to, subject))

    def send(self, to, subject, body, cc=""):
        self.sent.append((to, subject, body))

    def trash(self, uid, folder="INBOX"):
        self.trashed.append(uid)


class FakeCalendar:
    def __init__(self):
        self.events_list = [
            {"uid": "e1", "title": "Standup", "start": "2026-11-30T09:00:00-08:00", "end": "2026-11-30T09:30:00-08:00", "all_day": False},
            {"uid": "e2", "title": "Dentist", "start": "2026-11-30T09:15:00-08:00", "end": "2026-11-30T10:00:00-08:00", "all_day": False},
        ]
        self.todos = [{"uid": "t1", "title": "Pay rent", "due": "2026-11-30", "completed": False}]
        self.deleted = []
        self.added = []
        self.updated = []

    def events(self, start, end):
        return list(self.events_list)

    def events_for_day(self, day=None):
        return list(self.events_list)

    def reminders(self, include_completed=False):
        return list(self.todos)

    def add_event(self, title, start, end, notes="", location="", calendar=None, tentative=False,
                  repeat="", alert_minutes=None, text_me=False):
        self.added.append(dict(title=title, start=start, end=end, tentative=tentative, repeat=repeat,
                               alert_minutes=alert_minutes, text_me=text_me))
        self.events_list.append({"uid": "new@ultron", "title": title, "made_by_ultron": True,
                                 "start": start.isoformat(), "end": end.isoformat(), "all_day": False})
        return "new@ultron"

    def get_event(self, uid):
        for e in self.events_list:
            if e["uid"] == uid:
                return dict(e, calendar="Home")
        raise ValueError(f"No event with id {uid}")

    def update_event(self, uid, title=None, notes=None, location=None, shift=None, duration=None):
        self.get_event(uid)
        self.updated.append((uid, dict(title=title, notes=notes, location=location, shift=shift, duration=duration)))

    def add_reminder(self, title, due=None, notes="", list_name=None):
        return "t-new"

    def complete_reminder(self, uid):
        pass

    def delete_event(self, uid):
        self.deleted.append(uid)

    def delete_reminder(self, uid):
        self.deleted.append(uid)
