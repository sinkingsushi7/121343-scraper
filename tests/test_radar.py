from datetime import date, timedelta

import pytest

from radar import classify, scrape, sources
from radar.db import DB

NEXT_YEAR = date.today().year + 1


# ---------------------------------------------------------------- classify --
def test_topics_and_crossover():
    t = classify.classify(
        "Call for Papers: Workshop on AI, Law and Mechanism Design",
        "Submissions on algorithmic regulation and game theory are invited.",
    )
    assert t.topics == ["law", "ai", "game_theory"]
    assert t.kind == "cfp"
    assert t.score > 4


def test_ai_acronym_is_case_sensitive():
    assert "ai" in classify.topics_in("Regulating AI in courts")
    assert "ai" not in classify.topics_in("He said the Thai court ruled")


def test_region():
    assert classify.region_of("Conference at NLSIU, Bengaluru") == "india"
    assert classify.region_of("A webinar on Zoom") == "online"
    assert classify.region_of("Held in Rotterdam") == "international"


@pytest.mark.parametrize("text,deadline,event", [
    (f"Submission deadline: 15 January {NEXT_YEAR}. Conference on 3rd March {NEXT_YEAR}.",
     date(NEXT_YEAR, 1, 15), date(NEXT_YEAR, 3, 3)),
    (f"The symposium is on September 9, {NEXT_YEAR}; abstracts due Jul 1st, {NEXT_YEAR}",
     date(NEXT_YEAR, 7, 1), date(NEXT_YEAR, 9, 9)),
    (f"Apply by {NEXT_YEAR}-02-28", date(NEXT_YEAR, 2, 28), None),
    (f"Conference – March 29 – April 2, {NEXT_YEAR}", None, date(NEXT_YEAR, 3, 29)),
    (f"Held 4–6 May {NEXT_YEAR}", None, date(NEXT_YEAR, 5, 4)),
    ("No dates here", None, None),
])
def test_extract_dates(text, deadline, event):
    assert classify.extract_dates(text) == (deadline, event)


def test_parse_any_date():
    assert classify.parse_any_date("2027-05-01") == date(2027, 5, 1)
    assert classify.parse_any_date("1 May 2027") == date(2027, 5, 1)
    assert classify.parse_any_date("") is None


# ----------------------------------------------------------------- sources --
RSS = f"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>CFP: Law &amp; Economics of AI</title><link>https://ex.org/a?utm_source=x</link>
<description>&lt;p&gt;Deadline 1 March {NEXT_YEAR}&lt;/p&gt;</description>
<pubDate>Mon, 07 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Cooking tips</title><link>https://ex.org/b</link></item>
</channel></rss>"""

ICS = f"""BEGIN:VCALENDAR\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:{NEXT_YEAR}0410\r
SUMMARY:Panel: Antitrust\\, Algorithms and Pricing\r
DESCRIPTION:A roundtable on algorithmic collusion and competition law\r
 continued line.\r
URL:https://law.example.edu/event/panel/\r
LOCATION:Room 190\r
END:VEVENT\r
END:VCALENDAR\r
"""

HTML = """<html><body><nav><a href="/conference-nav">Annual Conference (nav)</a></nav>
<div class="news"><h2><a href="/events/2027-annual-meeting">2027 Annual Meeting call for papers</a></h2>
<p>Paper submission deadline: 20 January 2027. Meeting in Toronto, May 2027.</p></div>
<a href="https://www.google.com/calendar/event?x=1">Add this conference to Google Calendar</a>
<a href="/about">About the association and its members</a>
<a href="https://www.linkedin.com/company/x">Follow our conference on LinkedIn</a>
</body></html>"""


def test_parse_feed():
    items = sources.parse_feed(RSS)
    assert [i.title for i in items] == ["CFP: Law & Economics of AI", "Cooking tips"]
    assert items[0].summary == f"Deadline 1 March {NEXT_YEAR}"
    assert items[0].published == "2026-12-07"


def test_parse_ics():
    [it] = sources.parse_ics(ICS)
    assert it.title == "Panel: Antitrust, Algorithms and Pricing"
    assert it.event_date == date(NEXT_YEAR, 4, 10)
    assert "continued line" in it.summary
    assert it.location == "Room 190"


def test_parse_html_links():
    items = sources.parse_html_links(HTML, "https://society.org/")
    assert [i.url for i in items] == ["https://society.org/events/2027-annual-meeting"]
    assert "20 January 2027" in items[0].summary


def test_normalize_url():
    assert sources.normalize_url("HTTPS://Ex.org/a?utm_source=x&id=3#frag") == "https://ex.org/a?id=3"


# --------------------------------------------------------------- pipeline --
def test_run_end_to_end(tmp_path, monkeypatch):
    payload = {"feed": RSS, "cal": ICS}

    def fake_fetch(src, fetcher):
        if src["type"] == "boom":
            raise RuntimeError("site down")
        text = payload[src["url"]]
        return sources.parse_feed(text) if src["type"] == "rss" else sources.parse_ics(text)

    monkeypatch.setattr(scrape, "fetch_source", fake_fetch)
    cfg = {"settings": {"min_score": 1.0}, "source": [
        {"name": "feed", "type": "rss", "url": "feed"},
        {"name": "cal", "type": "ical", "url": "cal", "topics": ["law"], "min_topics": 2},
        {"name": "broken", "type": "boom", "url": "x"},
    ]}
    db = DB(tmp_path / "t.db")
    summary = scrape.run(cfg, db)
    assert summary == "2 new, 2 relevant, 1 source(s) failed"

    items = {i["title"]: i for i in db.query(upcoming=False)}
    assert set(items) == {"CFP: Law & Economics of AI", "Panel: Antitrust, Algorithms and Pricing"}
    cfp = items["CFP: Law & Economics of AI"]
    assert cfp["kind"] == "cfp" and cfp["deadline"] == f"{NEXT_YEAR}-03-01"
    assert items["Panel: Antitrust, Algorithms and Pricing"]["kind"] == "webinar"

    # Star survives a re-run, nothing is duplicated
    db.set_flag(cfp["id"], "starred", True)
    assert scrape.run(cfg, db).startswith("0 new, 2 relevant")
    assert db.get(cfp["id"])["starred"] == 1
    assert {s["name"]: s["ok"] for s in db.sources()} == {"feed": 1, "cal": 1, "broken": 0}


def test_past_items_dropped(tmp_path, monkeypatch):
    old = (date.today() - timedelta(days=30)).strftime("%d %B %Y")
    monkeypatch.setattr(scrape, "fetch_source", lambda s, f: [
        sources.RawItem(title="Law and economics conference", url="https://x.org/old",
                        summary=f"Held on {old}")])
    db = DB(tmp_path / "t.db")
    scrape.run({"settings": {}, "source": [{"name": "s", "type": "rss", "url": "u"}]}, db)
    assert db.query(upcoming=False) == []


# -------------------------------------------------------------------- web --
def test_web_app(tmp_path):
    from radar.app import create_app
    app = create_app({"settings": {"database": str(tmp_path / "w.db")}, "source": []})
    c = app.test_client()
    assert c.get("/").status_code == 200
    r = c.post("/add", data={
        "title": "LinkedIn: Winter school on AI regulation and game theory",
        "url": "https://www.linkedin.com/posts/example",
        "summary": f"Applications close 10 February {NEXT_YEAR}. Held at NLU Delhi.",
        "source": "LinkedIn post",
    })
    assert r.status_code == 302
    page = c.get("/").get_data(as_text=True)
    assert "Winter school on AI regulation" in page
    assert f"Deadline {NEXT_YEAR}-02-10" in page
    db = app.config["RADAR_DB"]
    [it] = db.query()
    assert it["region"] == "india" and it["kind"] == "workshop"
    assert c.post(f"/item/{it['id']}/star", data={"value": "1"}).status_code == 302
    assert "BEGIN:VEVENT" in c.get("/calendar.ics").get_data(as_text=True)
    assert "Winter school" in c.get("/export.csv").get_data(as_text=True)
    assert c.get("/sources").status_code == 200
    assert c.get("/?topic=law&kind=cfp&region=india&intersection=1&sort=deadline").status_code == 200
