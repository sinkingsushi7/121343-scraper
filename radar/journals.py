"""The journals and blogs lists (journals.csv, blogs.csv)."""
from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _split(v: str) -> list[str]:
    return [x.strip() for x in (v or "").split(";") if x.strip()]


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def load_journals(path: str | Path = ROOT / "journals.csv") -> list[dict]:
    """Columns: area, name, publisher, indexed_in, fields, description, scope, url,
    related_blogs. indexed_in, fields and related_blogs are separated by `;`."""
    return [{**r, "indexed_in": _split(r.get("indexed_in", "")), "fields": _split(r.get("fields", "")),
             "related_blogs": _split(r.get("related_blogs", ""))} for r in _read(Path(path))]


def load_blogs(path: str | Path = ROOT / "blogs.csv") -> list[dict]:
    """Columns: name, run_by, fields, description, scope, url, radar_source.
    radar_source is text found in the names of the sources that watch the blog
    (blank if none does)."""
    return [{**r, "fields": _split(r.get("fields", ""))} for r in _read(Path(path))]


# Labels for the "Indexed in" filter, and the text each looks for.
INDEXES = {
    "SSCI": "SSCI", "SCIE": "SCIE", "ESCI": "ESCI", "Scopus": "Scopus",
    "Web of Science": "Web of Science", "Law review": "HeinOnline",
}


def index_matches(indexed_in: list[str], key: str) -> bool:
    """Whether a journal's indexing list matches a key of INDEXES. "Web of Science"
    also matches SSCI, SCIE and ESCI, which are parts of it."""
    text = " ".join(indexed_in)
    if key == "Web of Science":
        return any(x in text for x in ("Web of Science", "SSCI", "SCIE", "ESCI"))
    return INDEXES.get(key, key) in text
