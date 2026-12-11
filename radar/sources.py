"""Fetchers. Each turns one configured source into a list of RawItem.

Source types (set with `type =` in sources.toml):
  rss          any RSS or Atom feed (blogs, WikiCFP, ...)
  google_news  a Google News search, given as `query`
  ical         an iCalendar feed (most university event calendars have one)
  html         an ordinary web page; links that look like events are kept
  arxiv        a search of arXiv through its official API, given as `query`

Web pages and feeds are fetched with mechanize (a programmable browser).
arXiv is queried only through its API at export.arxiv.org, one request at a
time and at most one every 3 seconds, as arXiv asks of API users.
"""
from __future__ import annotations

import html as htmllib
import re
import socket
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime

import feedparser
import mechanize
from bs4 import BeautifulSoup

USER_AGENT = "Mozilla/5.0 (compatible; LEAG-Radar/1.0; personal research aggregator)"
TIMEOUT = 25

ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_MIN_INTERVAL = 3.0      # seconds between two arXiv API calls
ARXIV_MAX_RESULTS = 100       # per query; small, regular queries rather than bulk
ARXIV_ACKNOWLEDGEMENT = "Thank you to arXiv for use of its open access interoperability."

# One arXiv request at a time across the whole program, threads included.
_arxiv_lock = threading.Lock()
_arxiv_last = [0.0]


@dataclass
class RawItem:
    title: str
    url: str
    summary: str = ""
    published: str | None = None      # ISO date, when the source gives one
    event_date: date | None = None    # when the source states it (iCal)
    location: str = ""
    author: str = ""


class Page:
    """What a fetch returns: the bytes, and the text decoded with the page's charset."""

    def __init__(self, url: str, content: bytes, charset: str | None):
        self.url = url
        self.content = content
        self.text = content.decode(charset or "utf-8", errors="replace")


class FetchError(Exception):
    """A fetch failed; the message is short and readable."""


def _new_browser(respect_robots: bool) -> mechanize.Browser:
    br = mechanize.Browser()
    br.set_handle_robots(respect_robots)  # False: robots.txt is not consulted
    br.set_handle_redirect(True)
    br.set_handle_equiv(True)
    br.set_handle_referer(True)
    br.set_handle_refresh(False)          # never sit waiting on <meta refresh>
    br.addheaders = [
        ("User-Agent", USER_AGENT),
        ("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "application/rss+xml,application/atom+xml,text/calendar,*/*;q=0.8"),
        ("Accept-Language", "en-IN,en;q=0.9"),
    ]
    return br


class Fetcher:
    """Fetches with mechanize, pausing between two requests to the same host.

    respect_robots=False (the default in sources.toml) skips robots.txt."""

    def __init__(self, delay: float = 1.0, respect_robots: bool = False):
        self.delay = delay
        self.respect_robots = respect_robots
        self.browser = _new_browser(respect_robots)
        self._last_hit: dict[str, float] = {}

    def get(self, url: str) -> Page:
        host = urllib.parse.urlsplit(url).netloc
        wait = self.delay - (time.monotonic() - self._last_hit.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.browser.open(url, timeout=TIMEOUT)
            try:
                content = resp.read()
                info = resp.info()
                charset = info.get_content_charset() if hasattr(info, "get_content_charset") else None
                return Page(resp.geturl(), content, charset)
            finally:
                resp.close()
                self.browser.clear_history()  # don't keep every page in memory
        except mechanize.RobotExclusionError:
            raise FetchError("The site's robots.txt asks bots not to fetch this page")
        except mechanize.HTTPError as e:
            e.close()
            raise FetchError(f"The site answered HTTP {e.code}")
        except mechanize.URLError as e:
            reason = e.reason
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise FetchError("The site took too long to answer")
            if "403" in str(reason) or "Tunnel" in str(reason):
                raise FetchError("Blocked by a proxy or firewall")
            raise FetchError(f"Could not connect ({reason})")
        except (socket.timeout, TimeoutError):
            raise FetchError("The site took too long to answer")
        finally:
            self._last_hit[host] = time.monotonic()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def clean_text(value: str | None, limit: int = 1200) -> str:
    if not value:
        return ""
    if "<" in value:
        value = BeautifulSoup(value, "html.parser").get_text(" ")
    value = htmllib.unescape(value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit]


_TRACKING = re.compile(r"^(utm_|fbclid|gclid|mc_|mkt_tok|ref$|refid$)", re.I)


def normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if not _TRACKING.match(k)]
    return urllib.parse.urlunsplit((
        parts.scheme.lower(), parts.netloc.lower(), parts.path or "/",
        urllib.parse.urlencode(query), "",
    ))


def _struct_to_iso(st) -> str | None:
    if not st:
        return None
    try:
        return datetime(*st[:6]).date().isoformat()
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# RSS / Atom
# --------------------------------------------------------------------------- #
def parse_feed(content: bytes | str) -> list[RawItem]:
    feed = feedparser.parse(content)
    items = []
    for e in feed.entries:
        title = clean_text(e.get("title"), 300)
        link = e.get("link") or ""
        if not title or not link:
            continue
        summary = clean_text(e.get("summary") or e.get("description"))
        if "content" in e and e.content:
            summary = clean_text(e.content[0].get("value")) or summary
        published = _struct_to_iso(e.get("published_parsed") or e.get("updated_parsed"))
        author = clean_text(e.get("author"), 200)
        items.append(RawItem(title=title, url=link, summary=summary, published=published,
                             author=author))
    return items


def arxiv_url(query: str, max_results: int = 50) -> str:
    """URL for the arXiv API, newest submissions first. `query` is in arXiv's
    search syntax, e.g. 'cat:cs.GT AND abs:law'."""
    params = {
        "search_query": query,
        "start": 0,
        "max_results": max(1, min(int(max_results), ARXIV_MAX_RESULTS)),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    return ARXIV_API + "?" + urllib.parse.urlencode(params)


def parse_arxiv(content: bytes | str) -> list[RawItem]:
    """Atom from the arXiv API. Each item links to the paper's abstract page
    on arXiv, and lists every author so followed people are recognised."""
    feed = feedparser.parse(content)
    items = []
    for e in feed.entries:
        title = clean_text(e.get("title"), 300)
        url = e.get("link") or e.get("id") or ""
        if not title or not url or title.lower() == "error":
            continue
        authors = ", ".join(a.get("name", "") for a in e.get("authors", []) if a.get("name"))
        cat = (e.get("arxiv_primary_category") or {}).get("term", "")
        summary = clean_text(e.get("summary"))
        if cat:
            summary = f"[{cat}] {summary}"
        items.append(RawItem(
            title=title, url=url, summary=summary, author=authors,
            published=_struct_to_iso(e.get("published_parsed") or e.get("updated_parsed")),
        ))
    return items


def fetch_arxiv(query: str, fetcher: Fetcher, max_results: int = 50) -> list[RawItem]:
    """One API call, waiting so that calls are at least 3 seconds apart and
    never overlap."""
    with _arxiv_lock:
        wait = ARXIV_MIN_INTERVAL - (time.monotonic() - _arxiv_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            page = fetcher.get(arxiv_url(query, max_results))
        finally:
            _arxiv_last[0] = time.monotonic()
    return parse_arxiv(page.content)


def google_news_url(query: str, region: str = "IN") -> str:
    q = urllib.parse.quote(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-{region}&gl={region}&ceid={region}:en"


# --------------------------------------------------------------------------- #
# iCalendar
# --------------------------------------------------------------------------- #
def _ics_unescape(v: str) -> str:
    return (v.replace("\\n", " ").replace("\\N", " ").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\"))


def _ics_date(v: str) -> date | None:
    m = re.match(r"(\d{4})(\d{2})(\d{2})", v)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def parse_ics(text: str, base_url: str = "") -> list[RawItem]:
    # Unfold continuation lines (RFC 5545 3.1)
    text = re.sub(r"\r?\n[ \t]", "", text)
    items = []
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        fields: dict[str, str] = {}
        for line in block.strip().splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            name = key.split(";", 1)[0].upper()
            fields.setdefault(name, value)
        title = clean_text(_ics_unescape(fields.get("SUMMARY", "")), 300)
        if not title:
            continue
        url = fields.get("URL") or base_url
        items.append(RawItem(
            title=title,
            url=url,
            summary=clean_text(_ics_unescape(fields.get("DESCRIPTION", ""))),
            event_date=_ics_date(fields.get("DTSTART", "")),
            location=clean_text(_ics_unescape(fields.get("LOCATION", "")), 200),
        ))
    return items


# --------------------------------------------------------------------------- #
# Plain web pages
# --------------------------------------------------------------------------- #
EVENTISH = re.compile(
    r"call for|cfp|conference|symposium|workshop|summer school|winter school|"
    r"webinar|seminar|colloquium|lecture|panel|roundtable|annual meeting|"
    r"congress|summit|fellowship|scholarship|programme|program|submission|"
    r"deadline|event|talk|session",
    re.I,
)
_SKIP_HREF = re.compile(
    r"^(mailto:|tel:|javascript:|#)|google\.com/calendar|[?&]ical=|"
    r"\.(ics|jpg|jpeg|png|gif|zip)$|/(login|signin|share|tag|category)/|"
    r"//(?:www\.)?(?:facebook|twitter|x|linkedin|instagram|youtube)\.com",
    re.I,
)


_GENERIC_TITLE = re.compile(
    r"^(learn|read|find out|click|register|more|details|view|see|know)\b", re.I)


def parse_html_links(html_text: str, base_url: str, pattern: str | None = None,
                     min_len: int = 12) -> list[RawItem]:
    """Pick the links on a page whose text (or address) looks like an event,
    CFP or programme. The text of the link's surrounding block becomes the
    summary, which is where dates usually are."""
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    want = re.compile(pattern, re.I) if pattern else EVENTISH
    seen: set[str] = set()
    items = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if _SKIP_HREF.search(href):
            continue
        title = clean_text(a.get_text(" "), 300)
        if len(title) < min_len:
            continue
        if not (want.search(title) or want.search(href)):
            continue
        url = urllib.parse.urljoin(base_url, href)
        key = normalize_url(url)
        if key in seen or key == normalize_url(base_url):
            continue
        seen.add(key)
        # Walk up to a block that has some more text than the link itself.
        block = a
        for _ in range(4):
            if block.parent is None:
                break
            block = block.parent
            if len(block.get_text(" ", strip=True)) > len(title) + 40:
                break
        summary = clean_text(block.get_text(" "), 600)
        if _GENERIC_TITLE.match(title):
            # "Learn more about our conference": use a nearby heading instead
            heading = block.find(["h1", "h2", "h3", "h4"])
            if heading and len(heading.get_text(strip=True)) >= min_len:
                title = clean_text(heading.get_text(" "), 300)
        items.append(RawItem(title=title, url=url, summary=summary))
    return items


def page_title(soup: BeautifulSoup) -> str:
    tag = soup.find("meta", attrs={"property": "og:title"})
    if tag and tag.get("content"):
        return clean_text(tag["content"], 300)
    return clean_text(soup.title.get_text(" ") if soup.title else "", 300)


def page_description(html_text: str) -> tuple[str, str]:
    """(title, text) of a page: its title, meta description and the start of
    its main text."""
    soup = BeautifulSoup(html_text, "html.parser")
    title = page_title(soup)
    parts = []
    for name in ("description", "og:description"):
        tag = soup.find("meta", attrs={"name": name}) or soup.find("meta", attrs={"property": name})
        if tag and tag.get("content"):
            parts.append(tag["content"])
            break
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.body
    if main:
        parts.append(main.get_text(" "))
    return title, clean_text(" ".join(parts), 1500)


# --------------------------------------------------------------------------- #
# Dispatcher
# --------------------------------------------------------------------------- #
def fetch_source(src: dict, fetcher: Fetcher) -> list[RawItem]:
    kind = src.get("type", "rss")
    if kind == "google_news":
        url = google_news_url(src["query"], src.get("country", "IN"))
        return parse_feed(fetcher.get(url).content)
    if kind == "arxiv":
        return fetch_arxiv(src["query"], fetcher, int(src.get("max_results", 50)))
    url = src["url"]
    if "arxiv.org/api" in url:
        raise ValueError("Use type = \"arxiv\" with a `query` for arXiv, so its API limits are kept")
    if kind == "rss":
        return parse_feed(fetcher.get(url).content)
    if kind == "ical":
        return parse_ics(fetcher.get(url).text, base_url=url)
    if kind == "html":
        items = parse_html_links(fetcher.get(url).text, url, src.get("link_pattern"))
        # Optionally open each found page for its description (dates live there).
        for item in items[: int(src.get("follow", 0))]:
            try:
                title, desc = page_description(fetcher.get(item.url).text)
                item.summary = (item.summary + " " + desc).strip()
                if title and _GENERIC_TITLE.match(item.title):
                    item.title = title
            except FetchError:
                pass
        return items
    raise ValueError(f"unknown source type {kind!r}")
