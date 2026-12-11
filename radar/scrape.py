"""Run every enabled source, tag what it returns and store what is relevant."""
from __future__ import annotations

import logging
import threading
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # Python 3.9 and 3.10: same library, from pip
    import tomli as tomllib
from datetime import date, timedelta
from pathlib import Path

from . import classify
from .db import DB
from .sources import Fetcher, fetch_source

log = logging.getLogger("radar")
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "sources.toml"

_lock = threading.Lock()
status = {"running": False, "last_summary": ""}


def load_config(path: str | Path | None = None) -> dict:
    with open(path or DEFAULT_CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("settings", {})
    cfg.setdefault("source", [])
    return cfg


def load_people_file(path: str | Path) -> list[dict]:
    """Read people.csv. Columns: name, institution, country, fields (separated
    by ;), focus, aliases (separated by ;), auto_match (yes/no)."""
    import csv
    split = lambda v: [x.strip() for x in (v or "").split(";") if x.strip()]
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            name = (r.get("name") or "").strip()
            if not name or name.startswith("#"):
                continue
            rows.append({
                "name": name,
                "institution": (r.get("institution") or "").strip(),
                "country": (r.get("country") or "").strip(),
                "fields": [x for x in split(r.get("fields")) if x in classify.TOPIC_LABELS],
                "focus": (r.get("focus") or "").strip(),
                "aliases": split(r.get("aliases")),
                "auto_match": (r.get("auto_match") or "yes").strip().lower() not in ("no", "false", "0"),
            })
    return rows


def db_from_config(cfg: dict) -> DB:
    path = Path(cfg["settings"].get("database", "data/radar.db"))
    if not path.is_absolute():
        path = ROOT / path
    db = DB(path)
    people_file = Path(cfg["settings"].get("people_file", "people.csv"))
    if not people_file.is_absolute():
        people_file = ROOT / people_file
    rows = load_people_file(people_file) if people_file.exists() else []
    # Names listed under [people] in sources.toml are added too.
    known = {r["name"] for r in rows}
    rows += [{"name": n} for n in cfg.get("people", {}).get("names", []) if n not in known]
    db.sync_people(rows)
    return db


def short_error(exc: Exception) -> str:
    """A readable one-liner for the Sources page."""
    import requests
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"The site answered HTTP {exc.response.status_code}"
    if isinstance(exc, requests.exceptions.ProxyError):
        return "Blocked by a proxy or firewall"
    if isinstance(exc, requests.ConnectionError):
        return "Could not connect (site down, address wrong, or no internet)"
    if isinstance(exc, requests.Timeout):
        return "The site took too long to answer"
    if isinstance(exc, PermissionError):
        return "The site's robots.txt asks bots not to fetch this page"
    return f"{type(exc).__name__}: {exc}"[:300]


def run(cfg: dict, db: DB, only: str | None = None) -> str:
    """Scrape all sources (or one, by name). Returns a one-line summary."""
    if not _lock.acquire(blocking=False):
        return "A refresh is already running."
    status["running"] = True
    try:
        return _run(cfg, db, only)
    finally:
        status["running"] = False
        _lock.release()


def _run(cfg: dict, db: DB, only: str | None) -> str:
    s = cfg["settings"]
    fetcher = Fetcher(delay=float(s.get("delay_seconds", 1.0)),
                      respect_robots=bool(s.get("respect_robots_txt", True)))
    min_score = float(s.get("min_score", 1.0))
    people = db.people_matchers()
    max_age = int(s.get("max_age_days", 180))
    cutoff = (date.today() - timedelta(days=max_age)).isoformat()
    total_new = total_kept = failures = 0

    for src in cfg["source"]:
        name = src.get("name") or src.get("url") or src.get("query")
        if only and name != only:
            continue
        if not src.get("enabled", True):
            continue
        try:
            raw = fetch_source(src, fetcher)
        except Exception as exc:  # one bad source must not stop the rest
            failures += 1
            log.warning("%s: %s", name, exc)
            db.record_source(name, False, 0, 0, short_error(exc))
            continue

        kept = new = 0
        min_topics = int(src.get("min_topics", s.get("min_topics", 1)))
        for it in raw:
            if it.published and it.published < cutoff:
                continue
            tags = classify.classify(
                it.title, f"{it.summary} {it.location} {it.author}",
                default_kind=src.get("default_kind", "blog"),
                source_topics=src.get("topics"),
                default_region=src.get("region"),
                url=it.url, people=people,
                source_people=src.get("authors"),
            )
            if src.get("kind"):
                tags.kind = src["kind"]
            event_date = it.event_date or tags.event_date
            # Past events and closed calls are not worth storing.
            latest = max(filter(None, [tags.deadline, event_date]), default=None)
            if latest and latest < date.today() - timedelta(days=1):
                continue
            if len(tags.topics) < min_topics or tags.score < min_score:
                continue
            kept += 1
            new += db.upsert(
                url=it.url, title=it.title, summary=it.summary, source=name,
                kind=tags.kind, region=tags.region, topics=tags.topics,
                deadline=tags.deadline, event_date=event_date,
                published=it.published, score=tags.score, location=it.location,
                prestige=tags.prestige or bool(src.get("prestige")), people=tags.people,
            )
        db.record_source(name, True, len(raw), kept)
        log.info("%s: %d found, %d kept, %d new", name, len(raw), kept, new)
        total_kept += kept
        total_new += new

    summary = f"{total_new} new, {total_kept} relevant, {failures} source(s) failed"
    status["last_summary"] = summary
    return summary


def run_in_background(cfg: dict, db: DB) -> bool:
    if status["running"]:
        return False
    threading.Thread(target=run, args=(cfg, db), daemon=True).start()
    return True


def schedule(cfg: dict, db: DB, hours: float) -> None:
    """Refresh now and then every `hours` hours, in a background thread."""
    def loop():
        while True:
            try:
                log.info("Scheduled refresh: %s", run(cfg, db))
            except Exception:
                log.exception("Scheduled refresh failed")
            stop.wait(hours * 3600)
    stop = threading.Event()
    threading.Thread(target=loop, daemon=True).start()
