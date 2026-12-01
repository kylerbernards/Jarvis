import json
from datetime import datetime, timedelta, timezone

from fakes import FakeCalendar, FakeMail
from test_agent import fake_client, msg
from ultron import learn
from ultron.agent import Brain, make_tools
from ultron.config import Settings
from ultron.services import Ultron
from ultron.store import Store


def svc():
    return Ultron(Settings(), Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])


def answer(obj):
    return msg([{"type": "text", "text": json.dumps(obj)}])


def age_messages(store, minutes=10):
    old = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    store._exec("UPDATE messages SET created_at = ?", (old,))


def test_parse_learning_drops_junk():
    adds, updates = learn.parse_learning(
        'ok {"add": [{"topic": "Food!", "fact": "Kyler loves ramen"}, {"fact": ""}, "x"],'
        ' "update": [{"id": "3", "fact": "Kyler works nights now"}, {"id": "no", "fact": "y"}]}')
    assert adds == [{"topic": "food", "fact": "Kyler loves ramen"}]
    assert updates == [{"id": 3, "fact": "Kyler works nights now"}]
    assert learn.parse_learning("nothing") == ([], [])


def test_learns_from_kylers_messages_after_the_conversation_pauses():
    s = svc()
    old = s.store.remember("work", "Kyler works mornings at the cafe")
    s.store.add_message("telegram", "user", "My sister Maya is visiting this weekend. Also I switched to night shifts.")
    s.store.add_message("telegram", "assistant", "Noted.\n\n[Ultron's record of tools actually run for this reply: none]")
    s.store.add_message("selftest", "user", "Put MATH 241 study session Thursday at 7")
    client, sent = fake_client([answer({
        "add": [{"topic": "people", "fact": "Kyler's sister is Maya."}],
        "update": [{"id": old, "fact": "Kyler works night shifts at the cafe."}],
    })])
    brain = Brain(s, client=client)

    assert learn.learn_from_conversations(brain) == {"added": [], "updated": []}  # still talking: wait
    assert sent == []
    age_messages(s.store)
    result = learn.learn_from_conversations(brain)
    assert result == {"added": ["Kyler's sister is Maya."], "updated": ["Kyler works night shifts at the cafe."]}
    prompt = sent[0]["messages"][0]["content"]
    assert "kyler: My sister Maya" in prompt and "record of tools" not in prompt
    assert "MATH 241" not in prompt  # self-tests aren't Kyler talking
    facts = {f["fact"]: f for f in s.store.recall()}
    assert "Kyler works mornings at the cafe" not in facts and facts["Kyler's sister is Maya."]["source"] == "conversation"
    # nothing new: no second call; and at most one review an hour even when there is
    assert learn.learn_from_conversations(brain) == {"added": [], "updated": []}
    s.store.add_message("app", "user", "I hate olives.")
    age_messages(s.store, minutes=20)
    assert learn.learn_from_conversations(brain) == {"added": [], "updated": []}
    assert len(sent) == 1


def test_learned_facts_reach_the_prompt_and_the_brain_view():
    s = svc()
    s.store.remember("music", "Kyler listens to lo-fi while studying", source="observed")
    s.store.remember("people", "Kyler's sister is Maya.")
    s.store.remember("people", "kyler's sister is maya.")  # duplicates are not saved twice
    assert len(s.store.recall()) == 2
    prompt = Brain(s).system_prompt()
    assert "lo-fi while studying (noticed, not told)" in prompt and "Maya" in prompt
    nodes = {n["id"]: n for n in s.brain_graph()["nodes"]}
    lofi = next(n for n in nodes.values() if n["kind"] == "memory" and "lo-fi" in n["text"])
    assert lofi["source"] == "observed" and "noticed" in lofi["text"]
    assert "mem:music" in nodes and "mem:people" in nodes


def test_account_patterns_never_overwrite_what_kyler_said():
    s = svc()
    told = s.store.remember("school", "Kyler's favorite class is WR 121.")
    client, _ = fake_client([answer({
        "add": [{"topic": "school", "fact": "Kyler has MATH 241 Monday, Wednesday and Friday at 10 AM."}],
        "update": [{"id": told, "fact": "Kyler's favorite class is MATH 241."}],
    })])
    start = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    for d in range(3):
        s.calendar.add_event("MATH 241", start - timedelta(days=7 * d), start - timedelta(days=7 * d) + timedelta(hours=1))
    result = learn.learn_from_accounts(Brain(s, client=client), force=True)
    assert result["added"] and result["updated"] == []
    assert s.store.recall("favorite")[0]["fact"] == "Kyler's favorite class is WR 121."
    assert s.store.recall("monday")[0]["source"] == "observed"


def test_accounts_run_once_a_day():
    s = svc()
    client, sent = fake_client([answer({"add": [], "update": []})])
    brain = Brain(s, client=client)
    s.calendar.add_event("Gym", datetime.now(), datetime.now() + timedelta(hours=1))
    learn.learn_from_accounts(brain)
    learn.learn_from_accounts(brain)
    assert len(sent) == 1


def test_kyler_can_correct_and_forget_memories():
    s = svc()
    fid = s.store.remember("food", "Kyler loves olives")
    tools = {t.name: t for t in make_tools(s)}
    assert "updated" in tools["correct_memory"].call({"fact_id": fid, "fact": "Kyler hates olives"})
    assert s.store.recall("olives")[0]["fact"] == "Kyler hates olives"
    assert "Forgotten" in tools["forget_memory"].call({"fact_id": fid})
    assert s.store.recall("olives") == []


def test_old_databases_get_the_new_columns(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY, topic TEXT NOT NULL, fact TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute("INSERT INTO facts (topic, fact, created_at) VALUES ('food', 'Kyler likes Thai food', 'x')")
    db.commit()
    db.close()
    store = Store(path)
    assert store.recall()[0]["source"] == "conversation"
    store.remember("music", "Kyler likes lo-fi", source="observed")


def test_health_shows_learning_but_never_the_facts():
    from fastapi.testclient import TestClient
    from test_server import TOKEN, build

    app, s, _ = build()
    s.store.remember("people", "Kyler's sister is Maya.")
    with TestClient(app) as c:
        health = c.get("/health").json()
        assert health["learning"]["facts"] == 1 and "Maya" not in str(health)
        assert c.get("/memory").status_code == 401
        mem = c.get("/memory", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert mem["facts"][0]["fact"] == "Kyler's sister is Maya."
