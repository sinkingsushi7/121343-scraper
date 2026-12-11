"""Rule-based tagging of scraped items.

Every item gets:
  * topics  - which of law / economics / ai / game_theory it touches
  * kind    - cfp, conference, workshop, webinar, programme, blog, paper
  * region  - india, online or international
  * dates   - submission deadline and event date, when they can be found
  * score   - a relevance score; items touching several areas score highest

All the word lists live here so they are easy to tune.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

# --------------------------------------------------------------------------- #
# Topic vocabularies
# --------------------------------------------------------------------------- #
TOPIC_TERMS: dict[str, list[str]] = {
    "law": [
        "law", "laws", "legal", "jurisprudence", "regulation", "regulatory",
        "court", "courts", "judicial", "judiciary", "constitutional", "antitrust",
        "competition law", "contract law", "tort", "torts", "litigation",
        "legislation", "statute", "lawyer", "lawyers", "legal tech", "legaltech",
        "arbitration", "intellectual property", "copyright", "patent",
        "data protection", "privacy law", "gdpr", "dpdp", "llm programme",
        "ll.m", "ll.m.", "juris", "legal informatics", "rule of law",
    ],
    "economics": [
        "economics", "economic", "economist", "economists", "econometric",
        "econometrics", "industrial organization", "industrial organisation",
        "behavioral economics", "behavioural economics", "finance", "financial",
        "welfare", "market", "markets", "pricing", "competition policy",
        "political economy", "public policy", "macroeconomic", "microeconomic",
        "fiscal", "monetary", "trade policy", "development economics",
    ],
    "ai": [
        "artificial intelligence", "machine learning", "deep learning",
        "large language model", "large language models", "llm", "llms",
        "generative ai", "genai", "algorithm", "algorithms", "algorithmic",
        "automated decision", "automated decision-making", "neural network",
        "data science", "ai governance", "ai regulation", "ai act", "ai ethics",
        "chatgpt", "foundation model", "foundation models", "computational",
    ],
    "game_theory": [
        "game theory", "game-theoretic", "game theoretic", "mechanism design",
        "auction", "auctions", "bargaining", "nash", "equilibrium", "equilibria",
        "social choice", "voting theory", "matching", "market design",
        "contract theory", "incentive", "incentives", "strategic behavior",
        "strategic behaviour", "cooperative games", "repeated games",
        "information design", "economics and computation", "sigecom",
    ],
}

# "AI" in upper case is matched separately and case-sensitively, so words
# like "said" or "Thai" never count.
_AI_ACRONYM = re.compile(r"(?<![A-Za-z])A\.?I\.?(?![A-Za-z])")

KIND_TERMS: list[tuple[str, list[str]]] = [
    # Order matters: the first kind that matches wins. The title is checked
    # before the summary, so a title saying "Fellowship" beats a summary
    # mentioning a conference.
    ("cfp", [
        "call for papers", "call for paper", "call for submissions",
        "call for abstracts", "call for proposals", "call for chapters",
        "call for contributions", "call for participation", "cfp", "c.f.p",
        "submission deadline", "submit your paper", "submissions are invited",
        "papers are invited", "abstracts are invited", "abstract submission",
    ]),
    ("position", [
        "research assistant", "research assistants", "research associate",
        "research associates", "research fellow", "research scientist",
        "postdoc", "postdocs", "postdoctoral", "post-doctoral", "post-doc",
        "phd position", "phd positions", "doctoral position", "phd studentship",
        "phd scholarship", "funded phd", "assistant professor", "associate professor",
        "faculty position", "tenure-track", "tenure track", "lecturer in",
        "vacancy", "vacancies", "we are hiring", "job opening", "job openings",
        "now hiring", "research position", "research positions", "research internship",
        "policy analyst", "research analyst", "law clerk", "career opportunity",
    ]),
    ("fellowship", [
        "fellowship", "fellowships", "fellows program", "fellows programme",
        "visiting fellow", "visiting fellows", "visiting scholar", "visiting scholars",
        "fellows wanted", "call for fellows", "residency",
    ]),
    ("course", [
        "certificate course", "certificate courses", "certificate programme",
        "certificate program", "certification", "certification course",
        "online course", "online courses", "short course", "short courses",
        "credit course", "credit courses", "executive programme", "executive program",
        "executive education", "pg diploma", "post graduate diploma",
        "postgraduate diploma", "diploma", "diploma course", "mooc", "moocs",
        "e-learning", "course on", "course in", "courses on", "courses in", "new course",
        "free course", "self-paced", "professional programme",
        "harvardx", "mitx", "stanfordonline", "coursera", "edx",
    ]),
    ("programme", [
        "scholarship", "scholarships", "llm programme", "ll.m", "master programme",
        "masters programme", "master's programme", "master of laws", "admissions",
        "applications open", "internship", "internships", "research grant",
        "research grants", "grant programme", "prize", "essay competition", "moot",
    ]),
    ("conference", [
        "conference", "symposium", "congress", "annual meeting", "summit",
        "convention",
    ]),
    ("workshop", [
        "workshop", "summer school", "winter school", "spring school",
        "masterclass", "master class", "bootcamp", "training programme",
        "colloquium", "seminar series", "seminar",
    ]),
    ("webinar", [
        "webinar", "lecture", "talk", "panel discussion", "panel", "roundtable",
        "round table", "fireside chat", "book launch", "session", "in conversation",
    ]),
]

# Institutions whose courses, fellowships and jobs get a "top institution" badge.
PRESTIGE_TERMS = [
    # Abroad
    "harvard", "harvardx", "stanford", "yale", "princeton", "mit", "mitx",
    "massachusetts institute of technology", "oxford", "cambridge", "lse",
    "london school of economics", "university of chicago", "uchicago", "berkeley",
    "columbia university", "columbia law", "nyu", "new york university",
    "university of pennsylvania", "upenn", "wharton", "duke", "georgetown",
    "cornell", "ucl", "university college london", "kings college london",
    "eth zurich", "epfl", "max planck", "sciences po", "european university institute",
    "eui", "toulouse school of economics", "tse", "bocconi", "tilburg", "erasmus",
    "leiden", "hebrew university", "tel aviv university", "national university of singapore",
    "nus", "university of toronto", "nber", "cepr", "brookings", "simons institute",
    "alan turing institute", "oxford internet institute", "berkman klein",
    "institute for advanced study", "santa fe institute", "codex",
    # India
    "iit", "iim", "iisc", "indian institute of science", "isi", "indian statistical institute",
    "nlsiu", "national law school of india", "nalsar", "nlu delhi",
    "national law university delhi", "nujs", "jnu", "delhi school of economics",
    "igidr", "ashoka university", "ncaer", "icrier", "nipfp", "iiit", "tifr",
    "rbi", "niti aayog",
]

INDIA_TERMS = [
    "india", "indian", "new delhi", "delhi", "mumbai", "bombay", "bengaluru",
    "bangalore", "kolkata", "calcutta", "chennai", "madras", "hyderabad", "pune",
    "ahmedabad", "gandhinagar", "jodhpur", "bhopal", "kochi", "goa", "gurugram",
    "gurgaon", "noida", "sonipat", "lucknow", "jaipur", "patiala", "raipur",
    "nlsiu", "nlu", "nalsar", "nujs", "nliu", "gnlu", "iim", "iit", "isi delhi",
    "igidr", "jnu", "jindal", "jgls", "ashoka university", "icrier", "ncaer",
    "nipfp", "vidhi", "ccg", "niti aayog", "sebi", "rbi", "cci",
]
ONLINE_TERMS = [
    "online", "virtual", "webinar", "zoom", "hybrid", "livestream",
    "live stream", "google meet", "ms teams", "microsoft teams",
]

# --------------------------------------------------------------------------- #
# Date extraction
# --------------------------------------------------------------------------- #
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MON = (r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|"
        r"july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DAY = r"(?P<day>[0-3]?\d)(?:st|nd|rd|th)?"
_YEAR = r"(?P<year>20\d\d)"
_MON2 = _MON.replace("?P<mon>", "?:")
_DATE_PATTERNS = [
    # Ranges give their first day: "March 29 – April 2, 2027", "May 4-6, 2027"
    re.compile(_MON + r"\.?\s+" + _DAY + r"\s*[–—-]\s*(?:" + _MON2 + r"\.?\s+)?[0-3]?\d(?:st|nd|rd|th)?,?\s+" + _YEAR, re.I),
    # "4-6 May 2027", "29 March – 2 April 2027"
    re.compile(_DAY + r"\s*[–—-]\s*[0-3]?\d(?:st|nd|rd|th)?\s+" + _MON + r"\.?,?\s+" + _YEAR, re.I),
    re.compile(_DAY + r"\s+" + _MON + r"\s*[–—-]\s*[0-3]?\d(?:st|nd|rd|th)?\s+" + _MON2 + r"\.?,?\s+" + _YEAR, re.I),
    # 15 January 2027 / 15th Jan, 2027 / 15-Jan-2027
    re.compile(_DAY + r"[\s\-]+(?:of\s+)?" + _MON + r"\.?,?[\s\-]+" + _YEAR, re.I),
    # January 15, 2027 / Jan 15th 2027
    re.compile(_MON + r"\.?\s+" + _DAY + r",?\s+" + _YEAR, re.I),
    # 2027-01-15
    re.compile(r"(?P<year>20\d\d)-(?P<month>[01]\d)-(?P<day>[0-3]\d)"),
]
_DEADLINE_CUES = re.compile(
    r"deadline|due|submit(?:ted)?\s+(?:by|before|until|no later than)|"
    r"last date|apply by|closes?|closing date|until|on or before|"
    r"abstracts?\s+(?:by|due)|registration\s+(?:by|ends)",
    re.I,
)


def _to_date(m: re.Match) -> date | None:
    gd = m.groupdict()
    try:
        year = int(gd["year"])
        month = int(gd["month"]) if gd.get("month") else _MONTHS[gd["mon"].lower()[:3]]
        return date(year, month, int(gd["day"]))
    except (KeyError, ValueError, TypeError):
        return None


def find_dates(text: str) -> list[tuple[int, date]]:
    """All dates in the text with their character offset, in order. Patterns
    are tried in order, so a range wins over the single dates inside it."""
    spans: list[tuple[int, int, date]] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(text):
            d = _to_date(m)
            if d and not any(m.start() < e and s < m.end() for s, e, _ in spans):
                spans.append((m.start(), m.end(), d))
    return sorted((s, d) for s, _, d in spans)


def extract_dates(text: str) -> tuple[date | None, date | None]:
    """Return (deadline, event_date) guessed from free text.

    A date counts as a deadline when a cue such as "deadline" or "submit by"
    appears in the 60 characters before it, within the same sentence. The first other date is taken as
    the event date.
    """
    deadline = event = None
    for pos, d in find_dates(text):
        window = text[max(0, pos - 60):pos]
        window = re.split(r"[.;!?|\n]\s", window)[-1]  # same sentence only
        if _DEADLINE_CUES.search(window):
            if deadline is None:
                deadline = d
        elif event is None:
            event = d
    return deadline, event


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #
def _compile(terms: list[str]) -> re.Pattern:
    alts = sorted({re.escape(t) for t in terms}, key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(alts) + r")(?![a-z0-9])", re.I)


_TOPIC_RE = {k: _compile(v) for k, v in TOPIC_TERMS.items()}
_KIND_RE = [(k, _compile(v)) for k, v in KIND_TERMS]
_INDIA_RE = _compile(INDIA_TERMS)
_ONLINE_RE = _compile(ONLINE_TERMS)
_PRESTIGE_RE = _compile(PRESTIGE_TERMS)

TOPIC_LABELS = {
    "law": "Law", "economics": "Economics", "ai": "AI", "game_theory": "Game theory",
}
KIND_LABELS = {
    "cfp": "Call for papers", "conference": "Conference", "workshop": "Workshop / school",
    "webinar": "Talk / session", "course": "Course / certificate",
    "fellowship": "Fellowship", "position": "Research position / job",
    "programme": "Degree / scholarship / prize", "blog": "Blog / article", "paper": "Paper",
}
# Shortcuts shown above the list
KIND_GROUPS = {
    "Events": ["conference", "workshop", "webinar"],
    "Calls for papers": ["cfp"],
    "Courses": ["course"],
    "Fellowships": ["fellowship"],
    "Positions": ["position"],
    "Degrees & prizes": ["programme"],
    "Reading": ["blog", "paper"],
}
REGION_LABELS = {"india": "India", "online": "Online", "international": "International"}


@dataclass
class Tags:
    topics: list[str] = field(default_factory=list)
    kind: str = "blog"
    region: str = "international"
    deadline: date | None = None
    event_date: date | None = None
    score: float = 0.0
    prestige: bool = False
    people: list[str] = field(default_factory=list)


def topics_in(text: str) -> list[str]:
    hits = [k for k, rx in _TOPIC_RE.items() if rx.search(text)]
    if "ai" not in hits and _AI_ACRONYM.search(text):
        hits.append("ai")
    return [k for k in TOPIC_TERMS if k in hits]


def kind_of(text: str, default: str = "blog") -> str:
    for kind, rx in _KIND_RE:
        if rx.search(text):
            return kind
    return default


def region_of(text: str) -> str:
    if _INDIA_RE.search(text):
        return "india"
    if _ONLINE_RE.search(text):
        return "online"
    return "international"


def is_prestigious(text: str) -> bool:
    return bool(_PRESTIGE_RE.search(text))


def people_in(text: str, people: list[str] | dict[str, list[str]] | None) -> list[str]:
    """Names from the follow list that appear in the text. `people` is a list
    of names, or {name: [name, other spellings...]}."""
    if not people:
        return []
    if not isinstance(people, dict):
        people = {p: [p] for p in people}
    found = []
    for name, variants in people.items():
        for v in variants:
            if re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", text, re.I):
                found.append(name)
                break
    return found


def classify(title: str, summary: str = "", *, default_kind: str = "blog",
             source_topics: list[str] | None = None,
             default_region: str | None = None, url: str = "",
             people: list[str] | dict[str, list[str]] | None = None,
             source_people: list[str] | None = None) -> Tags:
    """Tag one item. The title counts double when scoring.

    `people` is the follow list: names found in the text are recorded.
    `source_people` are the authors of the source (e.g. a personal blog)."""
    text = f"{title}\n{summary}"
    topics = topics_in(text)
    for t in source_topics or []:
        if t not in topics:
            topics.append(t)
    topics = [k for k in TOPIC_TERMS if k in topics]
    kind = kind_of(title, default="") or kind_of(summary, default=default_kind)
    region = region_of(text)
    if region == "international" and default_region:
        region = default_region
    deadline, event = extract_dates(text)

    title_topics = topics_in(title)
    score = len(topics) + 0.5 * len(title_topics)
    if len(topics) >= 2:
        score += 1.0  # an intersection of fields is what we are after
    if kind in ("cfp", "conference", "workshop", "course", "fellowship", "position"):
        score += 0.5
    # The address counts for prestige ("edx.org/learn/harvard-university-...")
    url_words = re.sub(r"[^a-z0-9]+", " ", url.lower())
    prestige = is_prestigious(f"{text} {url_words}")
    if prestige:
        score += 1.0
    found = list(source_people or [])
    found += [p for p in people_in(text, people) if p not in found]
    if found:
        score += 1.0
    return Tags(topics=topics, kind=kind, region=region, deadline=deadline,
                event_date=event, score=round(score, 2), prestige=prestige,
                people=found)


def parse_any_date(value: str | None) -> date | None:
    """Parse an ISO date string or free text containing one date."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        pass
    found = find_dates(value)
    return found[0][1] if found else None
