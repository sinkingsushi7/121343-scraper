"""Regenerate apps-script/People.gs from people.csv.

    python tools/make_people_gs.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from radar.scrape import load_people_file  # noqa: E402

rows = load_people_file(ROOT / "people.csv")
lines = [json.dumps({"name": r["name"], "institution": r["institution"], "country": r["country"],
                     "fields": r["fields"], "focus": r["focus"], "aliases": r["aliases"],
                     "autoMatch": r["auto_match"]}, ensure_ascii=False) for r in rows]
out = ("/**\n * People in law, economics, AI and game theory.\n"
       " * Generated from people.csv by tools/make_people_gs.py: edit the CSV and rerun that,\n"
       " * or edit here directly. People added on the web page are stored separately.\n */\n"
       "var PEOPLE_DIRECTORY = [\n  " + ",\n  ".join(lines) + "\n];\n")
(ROOT / "apps-script" / "People.gs").write_text(out, encoding="utf-8")
print(f"Wrote {len(rows)} people to apps-script/People.gs")
