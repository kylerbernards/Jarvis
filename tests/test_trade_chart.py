"""'Show me my trades': the profit-over-time chart (Kyler approved the mockup 2026-12-01). Read-only."""
import json, shutil, subprocess
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from tests.test_trades import BUY, SELL, FLAT
from ultron.agent import Brain, PANELS
from ultron.config import Settings
from ultron.server import create_app
from ultron.services import Ultron
from ultron.store import Store
from ultron.trades import chart_data, parse_report

HUD = Path(__file__).resolve().parents[1] / "ultron" / "hud"
TOKEN = "t" * 32
TRADES = [parse_report("x", b, d) for b, d in ((BUY, "2026-12-01T13:07:04-08:00"), (SELL, "2026-12-01T13:12:15-08:00"),
                                               (FLAT, "2026-12-01T13:31:12-08:00"))]


def test_chart_data_has_one_line_per_market_with_profit_and_range():
    d = chart_data([dict(t, id=i) for i, t in enumerate(TRADES)])
    assert [m["name"] for m in d["markets"]] == ["MES"] and d["balance"] == 441.25 and d["limit"] == 15
    t = d["markets"][0]["trades"]
    assert [x["pl"] for x in t] == [0, -21.25, -3.75] and [x["rng"] for x in t] == [20.25, 16.0, 6.25]
    assert [x["side"] for x in t] == ["BUY", "SELL", "FLATTEN"] and t[1]["pts"] == -4.25


def test_a_new_market_gets_its_own_steady_colour():
    nq = dict(TRADES[0], asset="NQ", ts="2026-12-01T14:00:00-08:00", id=9)
    one = chart_data([dict(TRADES[0], id=1)])["markets"][0]["color"]
    two = chart_data([dict(TRADES[0], id=1), nq])["markets"]
    assert [m["name"] for m in two] == ["MES", "NQ"] and two[0]["color"] == one != two[1]["color"]


def test_endpoint_needs_the_token_and_reads_saved_trades():
    s = Settings(token=TOKEN)
    svc = Ultron(s, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    svc.store.add_trades(TRADES)
    with TestClient(create_app(s, svc, Brain(svc))) as c:
        assert c.get("/hud/api/trades").status_code == 401
        d = c.get("/hud/api/trades", headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert len(d["markets"][0]["trades"]) == 3
        assert c.get("/hud/trades.js").status_code == 200


def test_page_and_ai_know_the_trades_chart():
    app = (HUD / "app.html").read_text()
    assert "/hud/trades.js" in app and "window.__trades.handle(question)" in app and "trades" in PANELS
    assert app.count("window.__trades.handle(question)") == 2   # both conversation modes
    js = (HUD / "trades.js").read_text()
    assert "/hud/api/trades" in js and "pointerdown" in js and "LIM = 15" in js   # touch + the bot's 15-pt limit


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_loose_wording_opens_the_chart_and_nothing_else_does():
    js = (HUD / "trades.js").read_text()
    import re
    pat = lambda n: re.search(rf"const {n} = (/.*/[a-z]*);", js).group(1)
    code = f"const OPEN={pat('OPEN')},CLOSE={pat('CLOSE')};const yes={json.dumps(YES)},no={json.dumps(NO)};" \
           "console.log(JSON.stringify([yes.filter(q=>!OPEN.test(q)),no.filter(q=>OPEN.test(q)),CLOSE.test('close it')]))"
    miss, wrong, close = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert miss == [] and wrong == [] and close is True


YES = ["show me my trades", "show me the trades", "pull up my trades", "can I see my trades", "let me see the chart of my trades",
       "open my profit chart", "how are my trades doing, show me", "bring up my trading chart", "show me my profit", "my trades",
       "take me to my trades", "show me my bots", "give me the trade graph", "look at my trades"]
NO = ["what's the weather", "play some music", "show me my calendar", "open my email", "close it"]
