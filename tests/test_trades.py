from tests.fakes import FakeMail
from ultron.services import Ultron
from ultron.store import Store
from ultron.trades import parse_report

BUY = ("Official chop sim (no broker order): BUY 1 MES @ 7423.00 at 1:03 PM PT\r\n(V3 Sell-&gt;Buy flip).\r\n"
       "rng 20.25 (&gt;=15), so it opened long. No closed leg (was flat).\r\n"
       "Official trial realized since 8:58 AM PT restart: -$33.75, balance $466.25.\r\n"
       "Current official position: long 1 MES from 7423.00.\r\nThis is a sim only; no broker or paper order was placed.")
SELL = ("Official chop sim (no broker order): SELL 1 MES @ 7418.75 at 1:06 PM\r\nPT (V3 Buy-&gt;Sell flip).\r\n"
        "rng 16.00 (&gt;=15), so it reversed to short.\r\nClosed-leg P&amp;L: long 7423.00 -&gt; 7418.75 = -4.25 pts, -$21.25.\r\n"
        "Official trial realized since 8:58 AM PT restart: -$55.00, balance $445.00.\r\n"
        "Current official position: short 1 MES from 7418.75.\r\nThis is a sim only; no broker or paper order was placed.")
FLAT = ("Official chop sim (no broker order): FLATTEN @ 7419.50 at 1:25 PM PT\r\n(V3 Sell-&gt;Buy flip).\r\n"
        "rng 6.25 (&lt;15), so it closed the short and did not open long.\r\n"
        "Closed-leg P&amp;L: short 7418.75 -&gt; 7419.50 = -0.75 pts, -$3.75.\r\n"
        "Official trial realized since 8:58 AM PT restart: -$58.75, balance $441.25.\r\n"
        "Current official position: flat.\r\nThis is a sim only; no broker or paper order was placed.")


def test_parses_open_reverse_and_flatten_reports():
    b = parse_report("Grok bot report — MES1! official chop BUY @ 7423.00", BUY, "2026-12-01T13:07:04-08:00")
    assert (b["ts"], b["bot"], b["asset"], b["side"], b["size"], b["price"], b["result"]) == (
        "2026-12-01T13:03:00-08:00", "Official chop sim (V3)", "MES", "buy", "1", "7423.00", "")
    s = parse_report("x", SELL, "2026-12-01T13:12:15-08:00")
    assert s["side"] == "sell" and s["result"] == "-4.25 pts, -$21.25" and s["ts"].startswith("2026-12-01T13:06")
    f = parse_report("Grok bot report — MES1! official chop FLATTEN @ 7419.50", FLAT, "2026-12-01T13:31:12-08:00")
    assert f["side"] == "flatten" and f["asset"] == "MES" and f["price"] == "7419.50"
    assert f["result"] == "-0.75 pts, -$3.75" and "position: flat" in f["note"] and "balance $441.25" in f["note"]


def test_other_mail_is_not_a_trade():
    assert parse_report("Grok bot report", "Hello, your weekly summary.", "2026-12-01T09:00:00-08:00") is None


def test_sync_saves_every_report_once_even_when_run_twice():
    row = {"from": "k@gmail.com", "to": "x", "unread": True, "snippet": ""}
    svc = Ultron.__new__(Ultron)
    svc.store = Store()
    svc._mail = FakeMail([
        {**row, "uid": "1", "subject": "Grok bot report — MES1! official chop BUY @ 7423.00", "date": "2026-12-01T13:07:04-08:00", "body": BUY},
        {**row, "uid": "2", "subject": "Grok bot report — MES1! official chop SELL @ 7418.75", "date": "2026-12-01T13:12:15-08:00", "body": SELL},
        {**row, "uid": "3", "subject": "Grok bot report — MES1! official chop FLATTEN @ 7419.50", "date": "2026-12-01T13:31:12-08:00", "body": FLAT}])
    assert svc.sync_bot_trades(0) == 3
    assert svc.sync_bot_trades(0) == 0
    assert [t["side"] for t in svc.trade_history()] == ["flatten", "sell", "buy"]
