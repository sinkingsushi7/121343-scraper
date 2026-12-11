"""Write the website as static files, for hosting on GitHub Pages.

The page is the same one the Google Apps Script version uses (apps-script/Index.html).
A small script (radar/site/shim.js) stands in for the Apps Script server: it reads
data.json and keeps stars, notes, hidden and deleted items, follows and items added
by hand in the browser's local storage.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .db import DB
from .scrape import ROOT

ITEM_FIELDS = ["id", "url", "title", "summary", "source", "kind", "region", "topics", "location",
               "deadline", "event_date", "published", "first_seen", "score", "prestige", "people"]
SOURCE_FIELDS = ["name", "last_run", "ok", "found", "kept", "message", "last_success"]


def site_data(cfg: dict, db: DB) -> dict:
    items = []
    for it in db.query(upcoming=False, limit=20000):
        row = {k: it.get(k) for k in ITEM_FIELDS}
        row["topics"] = ",".join(it["topics"])
        row["people"] = ",".join(it["people"])
        row["prestige"] = 1 if it.get("prestige") else 0
        row.update(starred=0, hidden=0, notes="")
        items.append(row)
    health = {s["name"]: s for s in db.sources()}
    sources = []
    for src in cfg["source"]:
        if not src.get("enabled", True):
            continue
        name = src.get("name") or src.get("url") or src.get("query")
        h = health.get(name) or {}
        sources.append({k: h.get(k) for k in SOURCE_FIELDS} | {"name": name})
    built = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return {"items": items, "sources": sources, "lastSummary": built}


def build(cfg: dict, db: DB, out: str | Path, actions_url: str = "") -> str:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    gas = ROOT / "apps-script"
    for src, dst in (("Classify.gs", "classify.js"), ("People.gs", "people.js"), ("Journals.gs", "journals.js")):
        shutil.copyfile(gas / src, out / dst)
    shutil.copyfile(Path(__file__).parent / "site" / "shim.js", out / "shim.js")
    settings = {"actionsUrl": actions_url, "refreshHours": cfg["settings"].get("site_refresh_hours", 6)}
    head = ("<script>window.RADAR_STATIC = " + json.dumps(settings) + ";</script>\n"
            '<script src="classify.js"></script>\n<script src="people.js"></script>\n'
            '<script src="journals.js"></script>\n<script src="shim.js"></script>\n')
    page = (gas / "Index.html").read_text(encoding="utf-8")
    if "</head>" not in page:
        raise ValueError("apps-script/Index.html has no </head>")
    page = page.replace("</head>", head + "</head>", 1)
    if "<title>" not in page:
        page = page.replace("<head>", "<head>\n<title>LEAG Radar</title>", 1)
    if "charset" not in page:
        page = page.replace("<head>", "<head>\n<meta charset=\"utf-8\">", 1)
    (out / "index.html").write_text(page, encoding="utf-8")
    data = site_data(cfg, db)
    (out / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return f"Wrote {len(data['items'])} items and {len(data['sources'])} sources to {out}/"
