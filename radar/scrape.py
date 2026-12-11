"""Run every enabled source, tag what it returns and store what is relevant."""
from __future__ import annotations

import logging
import threading
try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # Python 3.9 and 3.10: same library, from pip
    import tomli as tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import classify
from .db import DB
from . import sources
from .sources import FetchError, Fetcher, NotModified, fetch_source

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
    if isinstance(exc, FetchError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"[:300]


# How often each kind of source is checked, in hours. A source checked more
# recently than this is skipped. Override in sources.toml under
# [settings.min_hours], or per source with `min_hours = ...`.
DEFAULT_MIN_HOURS = {"arxiv": 24, "rss": 6, "google_news": 6, "ical": 12, "html": 24}


def _hours_since(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds() / 3600


def run(cfg: dict, db: DB, only: str | None = None, force: bool = False,
        grace_hours: float = 0) -> str:
    """Scrape all sources (or one, by name). Returns a one-line summary.

    Without force, sources checked recently are skipped, unchanged pages are
    not parsed again, and arXiv is asked only for papers since the last check.
    force=True fetches everything in full. grace_hours lets a source be checked
    that much early, so a schedule that runs every N hours doesn't skip sources
    that are due every N hours because the timer ran a little early."""
    if not _lock.acquire(blocking=False):
        return "A refresh is already running."
    status["running"] = True
    try:
        return _run(cfg, db, only, force, grace_hours)
    finally:
        status["running"] = False
        _lock.release()


def _run(cfg: dict, db: DB, only: str | None, force: bool = False, grace_hours: float = 0) -> str:
    s = cfg["settings"]
    fetcher = Fetcher(delay=float(s.get("delay_seconds", 1.0)),
                      respect_robots=bool(s.get("respect_robots_txt", False)), state=db)
    sources.configure_arxiv(
        interval=float(s.get("arxiv_interval_seconds", 5)),
        state_file=str(Path(db.path).parent / "arxiv_last_call"),
    )
    min_hours_by_type = {**DEFAULT_MIN_HOURS, **s.get("min_hours", {})}
    skipped = unchanged = 0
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
        state = db.source_state(name) or {}
        age = _hours_since(state.get("last_success"))
        min_hours = float(src.get("min_hours", min_hours_by_type.get(src.get("type", "rss"), 6)))
        if not force and not only and age is not None and age < min_hours - grace_hours:
            skipped += 1
            log.info("%s: checked %.1f h ago, next check after %.0f h", name, age, min_hours)
            continue
        since = None
        if src.get("type") == "arxiv" and not force and state.get("last_success"):
            # A couple of days of overlap, as arXiv announces papers in batches.
            since = datetime.fromisoformat(state["last_success"]).date() - timedelta(days=2)
        try:
            raw = fetch_source(src, fetcher, known=db.has_url, since=since, conditional=not force)
        except NotModified:
            fetcher.commit()
            unchanged += 1
            db.record_source(name, True, state.get("found") or 0, state.get("kept") or 0,
                             "Unchanged since the last check")
            log.info("%s: unchanged since the last check", name)
            continue
        except Exception as exc:  # one bad source must not stop the rest
            fetcher.discard()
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
        fetcher.commit()
        db.record_source(name, True, len(raw), kept)
        log.info("%s: %d found, %d kept, %d new", name, len(raw), kept, new)
        total_kept += kept
        total_new += new

    summary = f"{total_new} new, {total_kept} relevant, {failures} source(s) failed"
    if unchanged or skipped:
        summary += f"; {unchanged} unchanged, {skipped} checked recently (skipped)"
    status["last_summary"] = summary
    return summary


def run_in_background(cfg: dict, db: DB, force: bool = False) -> bool:
    if status["running"]:
        return False
    threading.Thread(target=run, args=(cfg, db), kwargs={"force": force}, daemon=True).start()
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


def next_check(cfg: dict, src: dict, last_success: str | None) -> str | None:
    """When a source is next due, as 'YYYY-MM-DD HH:MM' UTC, or None if due now."""
    if not last_success:
        return None
    hours = float(src.get("min_hours", {**DEFAULT_MIN_HOURS, **cfg["settings"].get("min_hours", {})}
                           .get(src.get("type", "rss"), 6)))
    then = datetime.fromisoformat(last_success)
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    due = then + timedelta(hours=hours)
    if due <= datetime.now(timezone.utc):
        return None
    return due.strftime("%Y-%m-%d %H:%M")
