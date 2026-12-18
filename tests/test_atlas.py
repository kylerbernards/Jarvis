"""The Atlas "fusion ring" dashboard inside Obsidian (Kyler approved the design 2026-12-16).
Read-only: it only reads the Daily notes Atlas writes, and never changes them."""

from pathlib import Path

from fastapi.testclient import TestClient

from fakes import FakeCalendar, FakeMail
from ultron.agent import Brain
from ultron.atlas import VIEW_NOTE, atlas_key, dashboard_data, ensure_view_note, parse_daily, parse_dashboard_notes, parse_rules
from ultron.config import Settings
from ultron.server import create_app
from ultron.services import Ultron
from ultron.store import Store

HUD = Path(__file__).resolve().parents[1] / "ultron" / "hud"
TOKEN = "t" * 32
DAILY = """---
title: Tue Jan 5, 2027
date: 2027-01-05
pnl_fact: 110.5
kill_hit: yes
tags:
  - atlas/daily
---

# Tue Jan 5, 2027 · +$110.50 FACT

> [!info] Labels
> FACT = confirmed by fills.

## Trading for Dummies

> [!tip] In plain words
> The market finished the day about 1,120 points lower than the open.
> One big winner paid for two small losers.

## Trades

| # | Entry PT | Exit PT | Side | Entry | Exit | P&L FACT | Fade/follow EST | Exit reason |
|---|---|---|---|---|---|---|---|---|
| 1 | 06:05 | 06:05 | Long | 20,000.50 | 19,991.50 | \u2212$19.88 | test | arming test (not an engine trade) |
| 2 | 07:00 | 07:19 | Short | 20,100.00 | 20,010.00 | +$1,178.12 | fade | profit target |
| 3 | 07:19 | 07:24 | Long | 20,010.00 | 19,970.00 | \u2212$81.88 | Follow | stop |
| | | | | | **Day total** | **+$1,076.36 FACT** | | |

P&L per trade = gross minus fees.
"""
RULES = """# Atlas Live Rules

> [!info] Labels
> These are the rules in force as of Mon Jan 4, 2027 evening (PT). Changes need an OK.

| Rule | Setting |
|---|---|
| Stop | 40 points |
| Daily floor | trading halts after a **\u2212$300 daily loss** |
"""


FULL_DAY = """---
date: 2026-12-16
pnl_fact: -239.92
replay_est: -301.6
kill_hit: yes
contract: MNQH7
---
> [!tip] In plain words
> Line one.
> Line two.

## What happened

9 round trips.

![[2026-12-16.png]]

## Day numbers

| Item | Value |
|---|---|
| Net P&L | **-$239.92 FACT** |
| Balance start \u2192 end | $1,980.38 \u2192 $1,740.46 FACT |

## Trades

| # | Entry PT | Exit PT | Side | Entry | Exit | P&L FACT | Fade/follow EST | Exit reason |
|---|---|---|---|---|---|---|---|---|
| 1 | 07:00 | 07:02 | Short | 26,217.75 | 26,255.50 | \u2212$77.38 | follow | bracket stop |

## Live vs replay (reconcile)

- Replay of the rules: \u2212$301.60 EST (9 trades).
- Engine book (full live window): \u2212$301.10 EST (9 trades).

| Source | Amount |
|---|---|
| Entry fills | +$22.00 |

Daily kill (\u2212$300): HIT at 10:47:34 PT.

## Tonight's deploy

A safety fix.
- Audit fixes: x
"""
RULES_FULL = RULES + """
Size, kill level and added capital stay as above.

> [!warning] Access
> **A1.** Read-only for Atlas.
> **A2.** No hand orders.
"""
DASH = """# Atlas Trading Dashboard

| Day | P&L |
|---|---|
| [[2026-12-09]] | +$1 |

Live has kept about 48% of the replay total.

Dec 12\u201313 was a weekend.

See [[Rules]] for the live rules.
"""


def make(tmp_path, base="https://ultron.example"):
    settings = Settings(token=TOKEN, data_dir=tmp_path, public_base_url=base)
    svc = Ultron(settings, Store(), mail=FakeMail(), calendar=FakeCalendar(), weather_fn=lambda: [], news_fn=lambda: [])
    daily = svc.notes.root / "Atlas Trading" / "Daily"
    daily.mkdir(parents=True)
    (daily / "2027-01-05.md").write_text(DAILY, encoding="utf-8")
    (daily / "2027-01-04.md").write_text(DAILY.replace("2027-01-05", "2027-01-04").replace("kill_hit: yes", "kill_hit: no"), encoding="utf-8")
    (daily / "notes about trading.md").write_text("not a day", encoding="utf-8")
    (daily.parent / "Rules.md").write_text(RULES, encoding="utf-8")
    return settings, svc


def test_a_daily_note_becomes_trades_with_exact_numbers():
    d = parse_daily(DAILY)
    assert (d["d"], d["w"], d["kill"], d["mv"]) == ("2027-01-05", "Tue", 1, "about 1,120 points lower")
    assert d["t"] == [["06:05", "06:05", "Long", 20000.5, 19991.5, -19.88, "test", "arming test (not an engine trade)"],
                      ["07:00", "07:19", "Short", 20100.0, 20010.0, 1178.12, "fade", "profit target"],
                      ["07:19", "07:24", "Long", 20010.0, 19970.0, -81.88, "follow", "stop"]]   # the total row is not a trade
    assert "One big winner" in d["story"] and "[!tip]" not in d["story"]
    assert parse_daily("# no date here") is None and parse_daily("---\ndate: 2027-01-06\n---\nno trades") is None


def test_rules_come_from_the_rules_note():
    r = parse_rules(RULES)
    assert r["asof"] == "Mon Jan 4, 2027 evening"
    assert r["rows"] == [["Stop", "40 points"], ["Daily floor", "trading halts after a \u2212$300 daily loss"]]


def test_days_are_read_oldest_first_and_other_files_are_ignored(tmp_path):
    _, svc = make(tmp_path)
    data = dashboard_data(svc.notes)
    assert [d["d"] for d in data["days"]] == ["2027-01-04", "2027-01-05"] and len(data["rules"]["rows"]) == 2


def test_data_needs_the_dashboard_key_and_the_page_holds_no_data(tmp_path):
    settings, svc = make(tmp_path)
    key = atlas_key(settings)
    assert key and key != TOKEN and TOKEN not in key
    with TestClient(create_app(settings, svc, Brain(svc))) as c:
        assert c.get("/atlas/data").status_code == 401
        assert c.get("/atlas/data", headers={"X-Atlas-Key": "wrong"}).status_code == 401
        assert len(c.get("/atlas/data", headers={"X-Atlas-Key": key}).json()["days"]) == 2
        assert c.get("/atlas/data", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 200
        assert c.get("/hud/api/panels", headers={"Authorization": f"Bearer {key}"}).status_code == 401  # opens nothing else
        page = c.get("/atlas")
        assert page.status_code == 200 and "X-Frame-Options" not in page.headers   # Obsidian shows it in a frame
        note = (svc.notes.root / VIEW_NOTE).read_text(encoding="utf-8")   # written at start-up
    assert f'<iframe src="https://ultron.example/atlas#k={key}"' in note and TOKEN not in note


def test_the_obsidian_note_is_written_once_and_atlas_notes_are_never_touched(tmp_path):
    settings, svc = make(tmp_path)
    daily = svc.notes.root / "Atlas Trading" / "Daily" / "2027-01-05.md"
    assert ensure_view_note(svc.notes, settings) is True and ensure_view_note(svc.notes, settings) is False
    dashboard_data(svc.notes)
    assert daily.read_text(encoding="utf-8") == DAILY
    no_base = Settings(token=TOKEN, data_dir=tmp_path / "x", public_base_url="")
    assert ensure_view_note(svc.notes, no_base) is False   # no public address, no note


def test_page_is_the_atlas_apollo_ring_and_is_fed_live():
    # Kyler 2026-12-18 replaced the old ring with the Atlas + Apollo model (one top-down Fusion Ring, two coils per day).
    page = (HUD / "atlas.html").read_text(encoding="utf-8")
    assert "/atlas/data" in page and "DATA.days||[]).slice(-6)" in page   # last 6 trading days, fed live
    assert "26,531" not in page and "904.36" not in page   # no baked-in trades or totals
    assert "const S={yaw:.4,pit:1.5," in page   # opens in the top view every time (Kyler)
    assert 'data-m="0"' in page and 'data-m="1"' in page and 'data-m="both"' in page   # ATLAS / BOTH / APOLLO switch
    assert "openDV(" in page and "double-tap a day" in page   # double-tap a day opens the full-screen report
    assert "['dum','DUMMIES']" in page and "['rul','RULES']" in page and "['all','ALL DAYS']" in page   # report tabs
    assert "\u25a4 CHARTS" in page or "▤ CHARTS" in page   # the CHARTS page
    assert "'190,140,255'" in page and "95,233,255" in page   # Apollo purple, Atlas blue
    assert "requestAnimationFrame" in page


def test_full_screen_page_has_a_corner_close_button():
    # Kyler 2026-12-16: sliding the mouse to the top corner shows a close button.
    from pathlib import Path
    page = (Path(__file__).parent.parent / "ultron" / "hud" / "atlas.html").read_text(encoding="utf-8")
    assert 'id="xzone"' in page and 'id="xbtn"' in page
    assert "window.close()" in page
    assert "window.top!==window" in page  # never shown inside the Obsidian note


def test_ring_keeps_moving_and_the_page_refreshes_itself():
    # Kyler 2026-12-16: the ring should look on, with the plasma always moving.
    page = (HUD / "atlas.html").read_text(encoding="utf-8")
    assert "f2.ph+now*.0006" in page and "requestAnimationFrame(loop)" in page
    assert "location.reload()" in page   # new Daily notes show up without reopening it


def test_the_full_day_report_comes_from_the_notes():
    d = parse_daily(FULL_DAY)
    assert d["pnl"] == -239.92 and d["contract"] == "MNQH7" and d["replay"] == -301.6 and d["eng"] == -301.1
    assert d["plain"] == ["Line one.", "Line two."] and d["what"] == "9 round trips."
    assert d["killtxt"] == "HIT at 10:47:34 PT"
    assert d["nums"] == [["Net P&L", "-$239.92 FACT"], ["Balance start \u2192 end", "$1,980.38 \u2192 $1,740.46 FACT"]]
    assert d["recon"][0].startswith("Replay of the rules") and "Entry fills: +$22.00" in d["recon"]
    assert d["deploy"].startswith("A safety fix")


def test_rules_guardrails_and_dashboard_notes_are_read():
    r = parse_rules(RULES_FULL)
    assert r["guards"] == [{"title": "Access", "items": ["A1. Read-only for Atlas.", "A2. No hand orders."]}]
    assert r["note"].startswith("Size, kill level")
    assert parse_dashboard_notes(DASH) == ["Live has kept about 48% of the replay total.", "Dec 12\u201313 was a weekend."]
