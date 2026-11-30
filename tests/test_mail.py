from email.message import EmailMessage

from ultron.icloud.mail import ICloudMail, summarize


def raw(subject="Hi", body="Hello there", html=None):
    m = EmailMessage()
    m["From"] = "Sam <sam@example.com>"
    m["To"] = "k@icloud.com"
    m["Subject"] = subject
    m["Date"] = "Mon, 30 Nov 2026 08:00:00 -0800"
    if html:
        m.set_content(body)
        m.add_alternative(html, subtype="html")
    else:
        m.set_content(body)
    return m.as_bytes()


def test_summarize_plain():
    d = summarize(raw(), "7", "(\\Seen)")
    assert d["subject"] == "Hi" and d["uid"] == "7" and not d["unread"]
    assert d["snippet"].startswith("Hello there")
    assert d["date"].startswith("2026-11-30T08:00")


def test_summarize_html_only():
    m = EmailMessage()
    m["Subject"] = "Promo"
    m.set_content("<html><style>x{}</style><p>Big <b>sale</b></p></html>", subtype="html")
    d = summarize(m.as_bytes(), "8")
    assert d["body"] == "Big sale" and d["unread"]


class FakeIMAP:
    def __init__(self, store):
        self.store = store
        self.calls = []

    def login(self, u, p):
        self.calls.append(("login", u))

    def select(self, folder, readonly=True):
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        self.calls.append((cmd, args))
        if cmd == "SEARCH":
            return "OK", [b" ".join(k.encode() for k in self.store)]
        if cmd == "FETCH":
            uid = args[0]
            return "OK", [(f"{uid} (FLAGS () UID {uid})".encode(), self.store[uid]), b")"]
        if cmd == "MOVE":
            return "OK", [b""]
        return "OK", [b""]

    def append(self, *a):
        self.calls.append(("APPEND", a[0]))
        return "OK", [b""]

    def logout(self):
        pass


def test_list_messages_newest_first():
    store = {"1": raw("old"), "2": raw("new")}
    fake = FakeIMAP(store)
    mail = ICloudMail("k@icloud.com", "pw", imap_factory=lambda: fake)
    msgs = mail.list_messages(limit=10)
    assert [m["subject"] for m in msgs] == ["new", "old"]
    assert "body" not in msgs[0]


def test_read_and_draft():
    fake = FakeIMAP({"5": raw("x", "full body")})
    mail = ICloudMail("k@icloud.com", "pw", imap_factory=lambda: fake)
    assert mail.read_message("5")["body"] == "full body"
    mail.save_draft("a@b.c", "s", "b")
    assert ("APPEND", '"Drafts"') in fake.calls


def test_send_uses_tls_and_login():
    events = []

    class FakeSMTP:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self): events.append("tls")
        def login(self, u, p): events.append("login")
        def send_message(self, m): events.append(("send", m["To"], m["Subject"]))

    mail = ICloudMail("k@icloud.com", "pw", smtp_factory=FakeSMTP)
    mail.send("a@b.c", "Hello", "Body")
    assert events == ["tls", "login", ("send", "a@b.c", "Hello")]
