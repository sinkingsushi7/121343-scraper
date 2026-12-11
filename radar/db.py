"""SQLite storage for items and per-source fetch status."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    url         TEXT NOT NULL,
    summary     TEXT DEFAULT '',
    source      TEXT DEFAULT '',
    kind        TEXT DEFAULT 'blog',
    region      TEXT DEFAULT 'international',
    topics      TEXT DEFAULT '[]',
    location    TEXT DEFAULT '',
    deadline    TEXT,
    event_date  TEXT,
    published   TEXT,
    score       REAL DEFAULT 0,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    starred     INTEGER DEFAULT 0,
    hidden      INTEGER DEFAULT 0,
    manual      INTEGER DEFAULT 0,
    notes       TEXT DEFAULT '',
    title_key   TEXT DEFAULT '',
    prestige    INTEGER DEFAULT 0,
    people      TEXT DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS items_title_key ON items(title_key);
CREATE TABLE IF NOT EXISTS people (
    name        TEXT PRIMARY KEY,
    institution TEXT DEFAULT '',
    country     TEXT DEFAULT '',
    fields      TEXT DEFAULT '[]',
    focus       TEXT DEFAULT '',
    aliases     TEXT DEFAULT '[]',
    auto_match  INTEGER DEFAULT 1,
    following   INTEGER DEFAULT 1,
    origin      TEXT DEFAULT 'csv'
);
CREATE TABLE IF NOT EXISTS sources (
    name        TEXT PRIMARY KEY,
    last_run    TEXT,
    ok          INTEGER,
    found       INTEGER DEFAULT 0,
    kept        INTEGER DEFAULT 0,
    message     TEXT DEFAULT '',
    last_success TEXT
);
-- What each fetched address looked like last time, to skip unchanged pages.
CREATE TABLE IF NOT EXISTS http_state (
    url           TEXT PRIMARY KEY,
    etag          TEXT DEFAULT '',
    last_modified TEXT DEFAULT '',
    content_hash  TEXT DEFAULT '',
    updated       TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def title_key(title: str) -> str:
    """A loose key so the same CFP posted on two sites is stored once."""
    words = re.findall(r"[a-z0-9]+", title.lower())
    return " ".join(w for w in words if len(w) > 2)[:120]


def item_id(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # Databases made by an older version lack the newer columns.
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(items)")}
        for col, decl in (("prestige", "INTEGER DEFAULT 0"), ("people", "TEXT DEFAULT '[]'")):
            if col not in have:
                self.conn.execute(f"ALTER TABLE items ADD COLUMN {col} {decl}")
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(sources)")}
        if "last_success" not in have:
            self.conn.execute("ALTER TABLE sources ADD COLUMN last_success TEXT")
            self.conn.execute("UPDATE sources SET last_success = last_run WHERE ok = 1")
        self.conn.commit()

    # ---- writes ---------------------------------------------------------- #
    def upsert(self, *, url: str, title: str, summary: str, source: str, kind: str,
               region: str, topics: list[str], deadline: date | None,
               event_date: date | None, published: str | None, score: float,
               location: str = "", manual: bool = False, notes: str = "",
               prestige: bool = False, people: list[str] | None = None) -> bool:
        """Insert or refresh an item. Returns True when it is new."""
        ts = now()
        key = title_key(title)
        iid = item_id(url)
        row = self.conn.execute("SELECT id FROM items WHERE id = ?", (iid,)).fetchone()
        if row is None and len(key) > 25:
            row = self.conn.execute("SELECT id FROM items WHERE title_key = ?", (key,)).fetchone()
        values = dict(
            title=title, url=url, summary=summary, source=source, kind=kind,
            region=region, topics=json.dumps(topics), location=location,
            deadline=deadline.isoformat() if deadline else None,
            event_date=event_date.isoformat() if event_date else None,
            published=published, score=score, last_seen=ts, title_key=key,
            prestige=int(prestige), people=json.dumps(people or []),
        )
        if row:
            # Keep what the user set (star, hide, notes, manual entries).
            sets = ", ".join(f"{k} = :{k}" for k in values if k not in ("url",))
            existing = self.conn.execute("SELECT manual FROM items WHERE id = ?", (row["id"],)).fetchone()
            if existing["manual"] and not manual:
                self.conn.execute("UPDATE items SET last_seen = ? WHERE id = ?", (ts, row["id"]))
            else:
                self.conn.execute(f"UPDATE items SET {sets} WHERE id = :id", {**values, "id": row["id"]})
            self.conn.commit()
            return False
        self.conn.execute(
            """INSERT INTO items (id, title, url, summary, source, kind, region, topics,
               location, deadline, event_date, published, score, first_seen, last_seen,
               manual, notes, title_key, prestige, people)
               VALUES (:id, :title, :url, :summary, :source, :kind, :region, :topics,
               :location, :deadline, :event_date, :published, :score, :first_seen,
               :last_seen, :manual, :notes, :title_key, :prestige, :people)""",
            {**values, "id": iid, "first_seen": ts, "manual": int(manual), "notes": notes},
        )
        self.conn.commit()
        return True

    def set_flag(self, iid: str, flag: str, value: bool) -> None:
        if flag not in ("starred", "hidden"):
            raise ValueError(flag)
        self.conn.execute(f"UPDATE items SET {flag} = ? WHERE id = ?", (int(value), iid))
        self.conn.commit()

    def set_notes(self, iid: str, notes: str) -> None:
        self.conn.execute("UPDATE items SET notes = ? WHERE id = ?", (notes, iid))
        self.conn.commit()

    def delete(self, iid: str) -> None:
        self.conn.execute("DELETE FROM items WHERE id = ?", (iid,))
        self.conn.commit()

    def record_source(self, name: str, ok: bool, found: int, kept: int, message: str = "") -> None:
        ts = now()
        self.conn.execute(
            """INSERT INTO sources (name, last_run, ok, found, kept, message, last_success)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET last_run = excluded.last_run,
               ok = excluded.ok, found = excluded.found, kept = excluded.kept,
               message = excluded.message,
               last_success = COALESCE(excluded.last_success, sources.last_success)""",
            (name, ts, int(ok), found, kept, message[:500], ts if ok else None),
        )
        self.conn.commit()

    def source_state(self, name: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM sources WHERE name = ?", (name,)).fetchone()
        return dict(row) if row else None

    def has_url(self, url: str) -> bool:
        """Is this address already stored as an item?"""
        return self.conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id(url),)).fetchone() is not None

    # ---- conditional fetching -------------------------------------------- #
    def get_http_state(self, url: str) -> dict:
        row = self.conn.execute("SELECT * FROM http_state WHERE url = ?", (url,)).fetchone()
        return dict(row) if row else {}

    def set_http_state(self, url: str, etag: str, last_modified: str, content_hash: str) -> None:
        self.conn.execute(
            """INSERT INTO http_state (url, etag, last_modified, content_hash, updated)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(url) DO UPDATE SET etag = excluded.etag,
               last_modified = excluded.last_modified, content_hash = excluded.content_hash,
               updated = excluded.updated""",
            (url, etag or "", last_modified or "", content_hash, now()),
        )
        self.conn.commit()

    def clear_http_state(self) -> None:
        self.conn.execute("DELETE FROM http_state")
        self.conn.commit()

    # ---- reads ----------------------------------------------------------- #
    def get(self, iid: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
        return _row(row) if row else None

    def query(self, *, q: str = "", topics: list[str] | None = None,
              kinds: list[str] | None = None, region: str = "", upcoming: bool = False,
              intersection: bool = False, starred: bool = False, prestige: bool = False,
              people: bool = False, person: str = "", source: str = "",
              show_hidden: bool = False,
              sort: str = "smart", limit: int = 500) -> list[dict]:
        where, args = [], []
        if not show_hidden:
            where.append("hidden = 0")
        if starred:
            where.append("starred = 1")
        if kinds:
            where.append(f"kind IN ({','.join('?' * len(kinds))})"); args += kinds
        if prestige:
            where.append("prestige = 1")
        if people:
            where.append("people != '[]'")
        if person:
            where.append("people LIKE ?"); args.append(f'%"{person}"%')
        if source:
            where.append("source LIKE ?"); args.append(f"%{source}%")
        if region:
            where.append("region = ?"); args.append(region)
        for t in topics or []:
            where.append("topics LIKE ?"); args.append(f'%"{t}"%')
        if q:
            where.append("(title LIKE ? OR summary LIKE ? OR notes LIKE ? OR source LIKE ?)")
            args += [f"%{q}%"] * 4
        if upcoming:
            today = date.today().isoformat()
            where.append("(COALESCE(deadline, event_date) IS NULL OR COALESCE(deadline, event_date) >= ?)")
            args.append(today)
        if intersection:
            # two or more topics means the JSON list has a comma in it
            where.append("topics LIKE '%,%'")
        order = {
            "deadline": "CASE WHEN deadline IS NULL THEN 1 ELSE 0 END, deadline",
            "event": "CASE WHEN event_date IS NULL THEN 1 ELSE 0 END, event_date",
            "new": "first_seen DESC",
            "score": "score DESC",
        }.get(sort, "starred DESC, score DESC, first_seen DESC")
        sql = "SELECT * FROM items"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY {order} LIMIT ?"
        args.append(limit)
        return [_row(r) for r in self.conn.execute(sql, args)]

    # ---- people ---------------------------------------------------------- #
    def sync_people(self, rows: list[dict]) -> None:
        """Load the people file. Rows added on the website are left alone, and
        so is each person's following setting. People removed from the file
        are removed here too."""
        names = set()
        for r in rows:
            names.add(r["name"])
            self.conn.execute(
                """INSERT INTO people (name, institution, country, fields, focus, aliases,
                   auto_match, origin) VALUES (?, ?, ?, ?, ?, ?, ?, 'csv')
                   ON CONFLICT(name) DO UPDATE SET institution = excluded.institution,
                   country = excluded.country, fields = excluded.fields, focus = excluded.focus,
                   aliases = excluded.aliases, auto_match = excluded.auto_match
                   WHERE people.origin = 'csv'""",
                (r["name"], r.get("institution", ""), r.get("country", ""),
                 json.dumps(r.get("fields", [])), r.get("focus", ""),
                 json.dumps(r.get("aliases", [])), int(r.get("auto_match", True))),
            )
        for (name,) in self.conn.execute("SELECT name FROM people WHERE origin = 'csv'").fetchall():
            if name not in names:
                self.conn.execute("DELETE FROM people WHERE name = ?", (name,))
        self.conn.commit()

    def add_person(self, name: str, institution: str = "", country: str = "",
                   fields: list[str] | None = None, focus: str = "",
                   aliases: list[str] | None = None) -> None:
        self.conn.execute(
            """INSERT INTO people (name, institution, country, fields, focus, aliases, origin)
               VALUES (?, ?, ?, ?, ?, ?, 'manual')
               ON CONFLICT(name) DO UPDATE SET institution = excluded.institution,
               country = excluded.country, fields = excluded.fields, focus = excluded.focus,
               aliases = excluded.aliases""",
            (name, institution, country, json.dumps(fields or []), focus, json.dumps(aliases or [])),
        )
        self.conn.commit()

    def delete_person(self, name: str) -> None:
        self.conn.execute("DELETE FROM people WHERE name = ? AND origin = 'manual'", (name,))
        self.conn.commit()

    def set_following(self, name: str, value: bool) -> None:
        self.conn.execute("UPDATE people SET following = ? WHERE name = ?", (int(value), name))
        self.conn.commit()

    def people(self) -> list[dict]:
        out = []
        for r in self.conn.execute("SELECT * FROM people ORDER BY name"):
            d = dict(r)
            d["fields"] = json.loads(d["fields"] or "[]")
            d["aliases"] = json.loads(d["aliases"] or "[]")
            out.append(d)
        return out

    def people_matchers(self) -> dict[str, list[str]]:
        """{name: [name, alias, ...]} for everyone followed and safe to match."""
        return {p["name"]: [p["name"], *p["aliases"]]
                for p in self.people() if p["following"] and p["auto_match"]}

    def mention_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for (people,) in self.conn.execute("SELECT people FROM items WHERE hidden = 0"):
            for name in json.loads(people or "[]"):
                counts[name] = counts.get(name, 0) + 1
        return counts

    def sources(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM sources ORDER BY name")]

    def counts(self) -> dict:
        r = self.conn.execute(
            "SELECT COUNT(*) total, SUM(starred) starred, SUM(hidden) hidden FROM items"
        ).fetchone()
        return {k: r[k] or 0 for k in ("total", "starred", "hidden")}


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["topics"] = json.loads(d.get("topics") or "[]")
    d["people"] = json.loads(d.get("people") or "[]")
    return d
