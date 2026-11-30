from ultron.store import Store


def test_facts_roundtrip():
    s = Store()
    s.remember("Food", "Kyler likes Thai food")
    assert s.recall("thai")[0]["fact"] == "Kyler likes Thai food"
    assert "[food]" in s.all_facts_text()


def test_history_starts_with_user_turn():
    s = Store()
    s.add_message("sms", "assistant", "hello")
    s.add_message("sms", "user", "hi")
    s.add_message("sms", "assistant", "yes?")
    h = s.history("sms")
    assert [r["role"] for r in h] == ["user", "assistant"]


def test_approval_lifecycle():
    s = Store()
    aid = s.request_approval("send_email", {"to": "a@b.c"}, "Send it")
    assert len(aid) == 4 and s.pending_approvals()[0]["payload"] == {"to": "a@b.c"}
    s.decide(aid, "approved", "done")
    assert s.pending_approvals() == []
    assert s.get_approval(aid)["status"] == "approved"
    assert any(a["action"] == "approval_approved" for a in s.recent_audit())


def test_kv():
    s = Store()
    assert s.get("x", "d") == "d"
    s.set("x", "1"); s.set("x", "2")
    assert s.get("x") == "2"
