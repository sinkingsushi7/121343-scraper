import urllib.parse
from datetime import date, datetime, timedelta, timezone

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

    def fake_fetch(src, fetcher, **kw):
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
    # Straight away again: everything was checked moments ago, so it is skipped
    assert scrape.run(cfg, db).endswith("2 checked recently (skipped)")
    assert scrape.run(cfg, db, force=True).startswith("0 new, 2 relevant")
    assert db.get(cfp["id"])["starred"] == 1
    assert {s["name"]: s["ok"] for s in db.sources()} == {"feed": 1, "cal": 1, "broken": 0}


def test_past_items_dropped(tmp_path, monkeypatch):
    old = (date.today() - timedelta(days=30)).strftime("%d %B %Y")
    monkeypatch.setattr(scrape, "fetch_source", lambda s, f, **kw: [
        sources.RawItem(title="Law and economics conference", url="https://x.org/old",
                        summary=f"Held on {old}")])
    db = DB(tmp_path / "t.db")
    scrape.run({"settings": {}, "source": [{"name": "s", "type": "rss", "url": "u"}]}, db)
    assert db.query(upcoming=False) == []


# -------------------------------------------------------------------- web --
def test_web_app(tmp_path):
    from radar.app import create_app
    app = create_app({"settings": {"database": str(tmp_path / "w.db"),
                                   "people_file": str(tmp_path / "none.csv")}, "source": []})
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


# ------------------------------------------- courses, fellowships, people --
@pytest.mark.parametrize("title,kind", [
    ("Postdoctoral position in AI governance", "position"),
    ("Research Assistant – law and economics of platforms", "position"),
    ("Berkman Klein Center Fellowship 2027–28", "fellowship"),
    ("Certificate Course on AI and Law", "course"),
    ("Executive programme in competition law and economics", "course"),
    ("LL.M. scholarships in law and technology", "programme"),
    ("Annual conference on law and AI", "conference"),
])
def test_new_kinds(title, kind):
    assert classify.classify(title).kind == kind


def test_prestige_from_text_or_address():
    assert classify.classify("Fellowship at the Oxford Internet Institute").prestige
    assert classify.classify("Contract Law: From Trust to Promise",
                             url="https://www.edx.org/learn/contracts/harvard-university-contract-law").prestige
    assert not classify.classify("Webinar by a small think tank").prestige


def test_people():
    follow = ["Alvin Roth", "Gillian Hadfield"]
    t = classify.classify("New paper on kidney exchange", "by alvin roth and others", people=follow)
    assert t.people == ["Alvin Roth"]
    t2 = classify.classify("Post", source_people=["Kevin Bryan"], people=follow)
    assert t2.people == ["Kevin Bryan"]
    assert classify.classify("Rothschild report", people=follow).people == []


def test_old_database_is_upgraded(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE items (id TEXT PRIMARY KEY, title TEXT NOT NULL, url TEXT NOT NULL, "
        "summary TEXT DEFAULT '', source TEXT DEFAULT '', kind TEXT DEFAULT 'blog', "
        "region TEXT DEFAULT 'international', topics TEXT DEFAULT '[]', location TEXT DEFAULT '', "
        "deadline TEXT, event_date TEXT, published TEXT, score REAL DEFAULT 0, first_seen TEXT NOT NULL, "
        "last_seen TEXT NOT NULL, starred INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, "
        "manual INTEGER DEFAULT 0, notes TEXT DEFAULT '', title_key TEXT DEFAULT '');"
        "INSERT INTO items (id, title, url, first_seen, last_seen) VALUES ('a', 'Old', 'https://o', 'x', 'x');")
    con.close()
    db = DB(path)
    [it] = db.query(upcoming=False)
    assert it["people"] == [] and it["prestige"] == 0


def test_new_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(scrape, "fetch_source", lambda s, f, **kw: [
        sources.RawItem(title="Postdoc in law and economics at Stanford", url="https://x.org/1"),
        sources.RawItem(title="Blog: market design in courts", url="https://x.org/2",
                        author="Alvin Roth"),
        sources.RawItem(title="Certificate course on AI regulation", url="https://x.org/3"),
    ])
    cfg = {"settings": {"people_file": str(tmp_path / "none.csv"), "database": str(tmp_path / "t.db")},
           "people": {"names": ["Alvin Roth"]},
           "source": [{"name": "s", "type": "rss", "url": "u"}]}
    db = scrape.db_from_config(cfg)
    scrape.run(cfg, db)
    titles = lambda **kw: [i["title"] for i in db.query(**kw)]
    assert titles(kinds=["position"]) == ["Postdoc in law and economics at Stanford"]
    assert titles(kinds=["course", "position"], sort="new").__len__() == 2
    assert titles(prestige=True) == ["Postdoc in law and economics at Stanford"]
    assert titles(people=True) == ["Blog: market design in courts"]
    assert titles(person="Alvin Roth") == ["Blog: market design in courts"]

    from radar.app import create_app
    c = create_app(cfg).test_client()
    page = c.get("/?kind=course&kind=position").get_data(as_text=True)
    assert "Certificate course" in page and "Postdoc" in page and "market design" not in page
    assert "top institution" in c.get("/?prestige=1").get_data(as_text=True)
    assert "👤 Alvin Roth" in c.get("/?people=1").get_data(as_text=True)
    assert "Alvin Roth" in c.get("/people").get_data(as_text=True)
    # The filter form sends upcoming=0 then upcoming=1 when ticked
    assert c.get("/?upcoming=0&upcoming=1").status_code == 200


# ---------------------------------------------------------------- people --
def test_people_csv_is_valid():
    rows = scrape.load_people_file(scrape.ROOT / "people.csv")
    names = [r["name"] for r in rows]
    assert len(names) > 150 and len(names) == len(set(names))
    assert all(r["fields"] for r in rows), "every person needs at least one valid field"
    dse = [r for r in rows if r["institution"] == "Delhi School of Economics"]
    assert len(dse) >= 5


def test_people_sync_aliases_and_following(tmp_path):
    csv_path = tmp_path / "p.csv"
    csv_path.write_text(
        "name,institution,country,fields,focus,aliases,auto_match\n"
        "Alvin Roth,Stanford University,USA,economics;game_theory,Market design,Al Roth,yes\n"
        "Ram Singh,Delhi School of Economics,India,law;economics,Law and economics,,no\n"
        "Gone Person,X,Y,law,,,yes\n", encoding="utf-8")
    cfg = {"settings": {"database": str(tmp_path / "d.db"), "people_file": str(csv_path)}, "source": []}
    db = scrape.db_from_config(cfg)
    assert db.people_matchers() == {"Alvin Roth": ["Alvin Roth", "Al Roth"], "Gone Person": ["Gone Person"]}
    assert classify.classify("Keynote by Al Roth", people=db.people_matchers()).people == ["Alvin Roth"]

    db.set_following("Alvin Roth", False)
    db.add_person("Added Here", "Somewhere", fields=["ai"])
    # Edit the file: one person removed, one institution changed
    csv_path.write_text(
        "name,institution,country,fields,focus,aliases,auto_match\n"
        "Alvin Roth,Elsewhere,USA,economics,Market design,Al Roth,yes\n"
        "Ram Singh,Delhi School of Economics,India,law;economics,Law and economics,,no\n", encoding="utf-8")
    db = scrape.db_from_config(cfg)
    people = {p["name"]: p for p in db.people()}
    assert set(people) == {"Alvin Roth", "Ram Singh", "Added Here"}
    assert people["Alvin Roth"]["institution"] == "Elsewhere"
    assert people["Alvin Roth"]["following"] == 0          # your choice survives a reload
    assert "Alvin Roth" not in db.people_matchers()


def test_people_page(tmp_path):
    from radar.app import create_app
    csv_path = tmp_path / "p.csv"
    csv_path.write_text("name,institution,country,fields,focus,aliases,auto_match\n"
                        "Elliott Ash,ETH Zurich,Switzerland,law;economics;ai,Text as data,,yes\n"
                        "Sandra Wachter,Oxford Internet Institute,UK,law;ai,AI law,,yes\n", encoding="utf-8")
    app = create_app({"settings": {"database": str(tmp_path / "d.db"), "people_file": str(csv_path)}, "source": []})
    c = app.test_client()
    page = c.get("/people?institution=ETH+Zurich").get_data(as_text=True)
    assert "Elliott Ash" in page and "Sandra Wachter" not in page
    assert "Sandra Wachter" in c.get("/people?q=oxford").get_data(as_text=True)
    c.post("/people/add", data={"name": "New Scholar", "institution": "LSE", "field": ["law"]})
    assert "New Scholar" in c.get("/people").get_data(as_text=True)
    c.post("/people/follow", data={"name": "Elliott Ash", "value": "0"})
    assert "Elliott Ash" in c.get("/people?following=0").get_data(as_text=True)
    c.post("/people/delete", data={"name": "New Scholar"})
    assert "New Scholar" not in c.get("/people").get_data(as_text=True)
    # Manual items pick up people from the directory
    c.post("/add", data={"title": "Talk by Sandra Wachter on AI law", "url": "https://x.org/t"})
    assert "👤 Sandra Wachter" in c.get("/").get_data(as_text=True)


# ------------------------------------------------------ mechanize & arXiv --
import http.server
import threading as _threading


@pytest.fixture
def local_site():
    """A tiny web server whose robots.txt forbids /private."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            pages = {"/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\n"),
                     "/private/page": (200, "text/html; charset=utf-8", "<p>secret café</p>"),
                     "/feed": (200, "application/rss+xml", RSS)}
            code, ctype, body = pages.get(self.path, (404, "text/plain", "no"))
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    _threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_mechanize_fetcher(local_site, monkeypatch):
    for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    f = sources.Fetcher(delay=0)                       # robots.txt not consulted
    assert f.get(local_site + "/private/page").text == "<p>secret café</p>"
    assert len(sources.parse_feed(f.get(local_site + "/feed").content)) == 2
    with pytest.raises(sources.FetchError, match="HTTP 404"):
        f.get(local_site + "/missing")
    strict = sources.Fetcher(delay=0, respect_robots=True)
    with pytest.raises(sources.FetchError, match="robots.txt"):
        strict.get(local_site + "/private/page")


ARXIV_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
<entry><id>http://arxiv.org/abs/2612.00001v1</id><published>2026-12-08T10:00:00Z</published>
<title>Mechanism Design for  Court
 Scheduling</title><summary>We study incentives in legal procedure.</summary>
<author><name>Alvin Roth</name></author><author><name>Jane Doe</name></author>
<link href="http://arxiv.org/abs/2612.00001v1" rel="alternate" type="text/html"/>
<arxiv:primary_category term="cs.GT"/></entry></feed>"""


def test_arxiv_url_and_parse():
    url = sources.arxiv_url("cat:cs.GT AND abs:law", max_results=500)
    assert url.startswith("https://export.arxiv.org/api/query?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["search_query"] == ["cat:cs.GT AND abs:law"] and q["max_results"] == ["100"]
    assert q["sortBy"] == ["submittedDate"]
    [it] = sources.parse_arxiv(ARXIV_ATOM)
    assert it.title == "Mechanism Design for Court Scheduling"
    assert it.url == "http://arxiv.org/abs/2612.00001v1"
    assert it.author == "Alvin Roth, Jane Doe" and it.summary.startswith("[cs.GT]")
    assert it.published == "2026-12-08"


class _Clock:
    """Fake time for sources.time: sleeping moves the clock on."""
    def __init__(self, monkeypatch):
        self.t, self.sleeps = 1000.0, []
        monkeypatch.setattr(sources.time, "time", lambda: self.t)
        monkeypatch.setattr(sources.time, "monotonic", lambda: self.t)
        monkeypatch.setattr(sources.time, "sleep", self.sleep)

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_arxiv_calls_are_spaced(monkeypatch, tmp_path):
    clock = _Clock(monkeypatch)
    sources.configure_arxiv(interval=5, state_file=str(tmp_path / "gate"))
    calls = []

    class F:
        def get(self, url, conditional=False):
            calls.append(url)
            return sources.Page(url, ARXIV_ATOM.encode(), "utf-8")
    sources.fetch_arxiv("a", F())
    clock.t += 1.0                        # next call only 1 s later
    sources.fetch_arxiv("b", F())
    assert len(calls) == 2 and clock.sleeps == [pytest.approx(4.0)]
    # Another process (a fresh gate on the same file) also waits
    sources.configure_arxiv(interval=5, state_file=str(tmp_path / "gate"))
    sources.arxiv_gate._last = 0.0
    clock.sleeps.clear()
    sources.fetch_arxiv("c", F())
    assert clock.sleeps == [pytest.approx(5.0)]
    # Never closer than arXiv's 3 seconds, whatever the setting
    assert sources.ArxivGate(interval=1).interval == 3.0


def test_arxiv_backs_off_when_asked(monkeypatch, tmp_path):
    clock = _Clock(monkeypatch)
    sources.configure_arxiv(interval=5, state_file=str(tmp_path / "gate"))
    answers = [sources.FetchError("slow down", 429, 20.0), sources.FetchError("busy", 503, None), "ok"]

    class F:
        def get(self, url, conditional=False):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return sources.Page(url, ARXIV_ATOM.encode(), "utf-8")
    [item] = sources.fetch_arxiv("q", F())
    assert item.title.startswith("Mechanism Design")
    waits = [w for w in clock.sleeps if w > 5.5]
    assert waits == [pytest.approx(20.0), pytest.approx(30.0)]   # Retry-After, then 15 * 2**1
    # A different error is not retried
    answers[:] = [sources.FetchError("gone", 404)]
    with pytest.raises(sources.FetchError):
        sources.fetch_arxiv("q", F())


def test_arxiv_asks_only_for_new_papers():
    url = sources.arxiv_url("cat:cs.GT", 40, since=date(2026, 12, 1))
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["search_query"][0]
    assert q.startswith("(cat:cs.GT) AND submittedDate:[202612010000 TO ")


def test_unchanged_pages_and_known_pages_are_skipped(local_site, tmp_path, monkeypatch):
    for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    db = DB(tmp_path / "s.db")
    f = sources.Fetcher(delay=0, state=db)
    src = {"name": "feed", "type": "rss", "url": local_site + "/feed"}
    assert len(sources.fetch_source(src, f, conditional=True)) == 2
    f.commit()
    with pytest.raises(sources.NotModified):        # same bytes as last time
        sources.fetch_source(src, f, conditional=True)
    assert len(sources.fetch_source(src, f, conditional=False)) == 2   # --force

    # Detail pages already stored are not opened again
    opened = []
    page = "<a href='/events/a'>Annual conference A</a> <a href='/events/b'>Annual conference B</a>"

    class F:
        def get(self, url, conditional=False):
            opened.append(url)
            return sources.Page(url, page.encode() if url.endswith("/list") else b"<title>T</title>", "utf-8")
    html_src = {"type": "html", "url": "https://soc.org/list", "follow": 5}
    sources.fetch_source(html_src, F(), known=lambda u: u.endswith("/a"))
    assert opened == ["https://soc.org/list", "https://soc.org/events/b"]


def test_sources_checked_recently_are_skipped(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(scrape, "fetch_source", lambda s, f, **kw: (seen.append((s["name"], kw)), [])[1])
    cfg = {"settings": {"people_file": str(tmp_path / "x.csv"), "database": str(tmp_path / "d.db"),
                        "min_hours": {"rss": 6}},
           "source": [{"name": "feed", "type": "rss", "url": "u"},
                      {"name": "papers", "type": "arxiv", "query": "cat:cs.GT"},
                      {"name": "hourly", "type": "rss", "url": "v", "min_hours": 0}]}
    db = scrape.db_from_config(cfg)
    scrape.run(cfg, db)
    assert [n for n, _ in seen] == ["feed", "papers", "hourly"]
    assert seen[1][1]["since"] is None                      # first arXiv run: no date limit
    seen.clear()
    assert "2 checked recently" in scrape.run(cfg, db)
    assert [n for n, _ in seen] == ["hourly"]
    # Pretend the arXiv source was last checked 2 days ago: it runs, asking only for new papers
    db.conn.execute("UPDATE sources SET last_success = ? WHERE name = 'papers'",
                    ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),))
    seen.clear()
    scrape.run(cfg, db)
    [(name, kw)] = [x for x in seen if x[0] == "papers"]
    assert kw["since"] == date.today() - timedelta(days=4)
    assert kw["conditional"] is True
    seen.clear()
    scrape.run(cfg, db, force=True)
    assert len(seen) == 3 and all(kw["conditional"] is False for _, kw in seen)


def test_arxiv_only_through_api_type():
    with pytest.raises(ValueError, match="arxiv"):
        sources.fetch_source({"type": "rss", "url": "https://export.arxiv.org/api/query?x"}, None)


# --------------------------------------------------------------- calendar --
def test_google_calendar_links():
    from radar.app import gcal_link
    it = {"id": "x", "title": "Workshop on AI & Law", "url": "https://ex.org/w", "summary": "Two days.",
          "notes": "apply early", "location": "NLU Delhi", "deadline": "2027-01-31", "event_date": "2027-03-04"}
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(gcal_link(it, "deadline")).query)
    assert q["action"] == ["TEMPLATE"] and q["text"] == ["Deadline: Workshop on AI & Law"]
    assert q["dates"] == ["20270131/20270201"]           # all-day, end date exclusive
    assert "https://ex.org/w" in q["details"][0] and "apply early" in q["details"][0]
    assert q["location"] == ["NLU Delhi"]
    q2 = urllib.parse.parse_qs(urllib.parse.urlsplit(gcal_link(it, "event_date")).query)
    assert q2["dates"] == ["20270304/20270305"] and q2["text"] == ["Workshop on AI & Law"]
    q3 = urllib.parse.parse_qs(urllib.parse.urlsplit(gcal_link({**it, "deadline": None, "event_date": None})).query)
    assert "dates" not in q3


def test_calendar_files_and_buttons(tmp_path):
    from radar.app import create_app
    app = create_app({"settings": {"database": str(tmp_path / "c.db"),
                                   "people_file": str(tmp_path / "none.csv")}, "source": []})
    c = app.test_client()
    c.post("/add", data={"title": "Conference on law, economics; and AI", "url": "https://ex.org/c",
                         "deadline": f"{NEXT_YEAR}-01-31", "event_date": f"{NEXT_YEAR}-03-04"})
    [it] = app.config["RADAR_DB"].query()
    page = c.get("/").get_data(as_text=True)
    assert "calendar.google.com/calendar/render?action=TEMPLATE" in page
    assert f"/item/{it['id']}/calendar.ics" in page
    ics = c.get(f"/item/{it['id']}/calendar.ics").get_data(as_text=True)
    assert ics.count("BEGIN:VEVENT") == 2 and "TRIGGER:-P7D" in ics
    assert f"DTEND;VALUE=DATE:{NEXT_YEAR}0201" in ics
    assert "SUMMARY:Deadline: Conference on law\\, economics\\; and AI" in ics
    c.post(f"/item/{it['id']}/star", data={"value": "1"})
    assert c.get("/calendar.ics").headers["Content-Disposition"].startswith("attachment")


def test_sources_page_shows_next_check_and_force(tmp_path, monkeypatch):
    from radar.app import create_app
    cfg = {"settings": {"people_file": str(tmp_path / "x.csv"), "database": str(tmp_path / "d.db")},
           "source": [{"name": "feed", "type": "rss", "url": "u"}]}
    app = create_app(cfg)
    app.config["RADAR_DB"].record_source("feed", True, 3, 1)
    page = app.test_client().get("/sources").get_data(as_text=True)
    assert "Fetch everything now" in page and " UTC" in page
    forced = []
    monkeypatch.setattr(scrape, "run_in_background", lambda c, d, force=False: forced.append(force))
    app.test_client().post("/refresh", data={"force": "1"})
    app.test_client().post("/refresh")
    assert forced == [True, False]


# ---- journals and blogs ------------------------------------------------------ #
def test_journals_and_blogs_csv_are_valid():
    from radar import journals
    js, bs = journals.load_journals(), journals.load_blogs()
    assert len(js) >= 30 and len(bs) >= 20
    blog_names = {b["name"] for b in bs}
    for row in js + bs:
        assert row["url"].startswith("https://"), row["name"]
        assert row["fields"] and set(row["fields"]) <= set(classify.TOPIC_LABELS), row["name"]
        assert row["description"] and row["scope"], row["name"]
    for j in js:
        assert j["indexed_in"] and j["area"], j["name"]
        assert set(j["related_blogs"]) <= blog_names, j["name"]
    assert len({j["name"] for j in js}) == len(js) and len(blog_names) == len(bs)


def test_every_listed_blog_is_watched():
    from radar import journals
    names = [s["name"].lower() for s in scrape.load_config()["source"] if s.get("enabled", True)]
    for b in journals.load_blogs():
        assert b["radar_source"], b["name"]
        assert any(b["radar_source"].lower() in n for n in names), b["name"]


def test_journals_page_and_source_filter(tmp_path):
    from radar.app import create_app
    app = create_app({"settings": {"database": str(tmp_path / "j.db")}, "source": []})
    c = app.test_client()
    page = c.get("/journals").get_data(as_text=True)
    assert "Games and Economic Behavior" in page and "Turing&#39;s Invisible Hand" in page
    ssci = c.get("/journals?index=SSCI").get_data(as_text=True)
    rle, hjolt = "<b>Review of Law &amp; Economics</b>", "<b>Harvard Journal of Law &amp; Technology</b>"
    assert "<b>Journal of Law and Economics</b>" in ssci and rle not in ssci
    wos = c.get("/journals?index=Web+of+Science").get_data(as_text=True)
    assert rle in wos and hjolt not in wos
    gt = c.get("/journals?field=game_theory&area=India+and+Asia").get_data(as_text=True)
    assert "<b>Indian Economic Review</b>" in gt and "<b>Indian Law Review</b>" not in gt
    assert "Market Design" in c.get("/journals?q=matching").get_data(as_text=True)
    db = app.config["RADAR_DB"]
    for src, title in (("ProMarket (Stigler Center)", "Antitrust and AI"), ("SpicyIP", "Patents and AI law")):
        db.upsert(url=f"https://x.org/{src[:4]}", title=title, summary="", source=src, kind="blog",
                  region="international", topics=["law", "ai"], deadline=None, event_date=None,
                  published=date.today().isoformat(), score=3)
    listed = c.get("/?source=ProMarket&upcoming=0").get_data(as_text=True)
    assert "Antitrust and AI" in listed and "Patents and AI law" not in listed
    assert "Source: ProMarket" in listed


def test_static_site_build(tmp_path):
    import json
    from radar.static_site import build
    db = DB(str(tmp_path / "s.db"))
    db.upsert(url="https://x.org/a", title="CFP: AI and law", summary="", source="WikiCFP: law", kind="cfp",
              region="online", topics=["law", "ai"], deadline=date.today() + timedelta(days=9),
              event_date=None, published=date.today().isoformat(), score=4, people=["Alvin Roth"])
    db.record_source("WikiCFP: law", True, 3, 1, "")
    cfg = {"settings": {}, "source": [{"name": "WikiCFP: law", "type": "rss", "url": "https://x.org/feed"},
                                      {"name": "Off", "type": "rss", "url": "https://y.org", "enabled": False}]}
    msg = build(cfg, db, tmp_path / "site", actions_url="https://github.com/o/r/actions/workflows/site.yml")
    assert msg.startswith("Wrote 1 items and 1 sources")
    out = tmp_path / "site"
    for f in ("index.html", "data.json", "shim.js", "classify.js", "people.js", "journals.js", ".nojekyll"):
        assert (out / f).exists(), f
    page = (out / "index.html").read_text(encoding="utf-8")
    assert page.index('charset="utf-8"') < page.index("<script")
    assert 'src="shim.js"' in page and "actions/workflows/site.yml" in page
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    it = data["items"][0]
    assert it["topics"] == "law,ai" and it["people"] == "Alvin Roth" and it["starred"] == 0
    assert [s["name"] for s in data["sources"]] == ["WikiCFP: law"] and data["sources"][0]["ok"] == 1
