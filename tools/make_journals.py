"""Regenerate JOURNALS.md and apps-script/Journals.gs from journals.csv and blogs.csv.

    python tools/make_journals.py
"""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELD = {"law": "Law", "economics": "Economics", "ai": "AI", "game_theory": "Game theory"}


def read(name):
    with open(ROOT / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def fields(s):
    return ", ".join(FIELD.get(x, x) for x in s.split(";") if x)


journals, blogs = read("journals.csv"), read("blogs.csv")
blog_url = {b["name"]: b["url"] for b in blogs}

out = ["# Journals and blogs in law, economics, AI and game theory", "",
       "Generated from `journals.csv` and `blogs.csv` by `tools/make_journals.py`. "
       "Edit the CSV files and rerun it.", "",
       "## What the indexing labels mean", "",
       "- **SSCI**: Clarivate Web of Science, Social Sciences Citation Index.",
       "- **SCIE**: Clarivate Web of Science, Science Citation Index Expanded.",
       "- **ESCI**: Clarivate Web of Science, Emerging Sources Citation Index.",
       "- **Web of Science**: in Web of Science; check which index in the Master Journal List.",
       "- **Scopus**: Elsevier's Scopus database.",
       "- **HeinOnline; Westlaw; Lexis**: student-edited law reviews. These are the standard databases in law, "
       "but law reviews are often not in Scopus or Web of Science.", "",
       "Indexing labels were compiled from memory of published listings up to 2025 and were **not checked live**. "
       "Indexing also changes from year to year. Before you submit, check a journal at "
       "the [Clarivate Master Journal List](https://mjl.clarivate.com) and the "
       "[Scopus source list](https://www.scopus.com/sources).", "",
       f"## Journals ({len(journals)})", ""]

area = None
for j in journals:
    if j["area"] != area:
        area = j["area"]
        out += [f"### {area}", ""]
    rel = ", ".join(f"[{b}]({blog_url[b]})" for b in j["related_blogs"].split(";") if b)
    out += [f"#### [{j['name']}]({j['url']})", "",
            f"- **Publisher:** {j['publisher']}",
            f"- **Indexed in:** {j['indexed_in']}",
            f"- **Fields:** {fields(j['fields'])}",
            f"- **Description:** {j['description']}",
            f"- **Scope:** {j['scope']}",
            f"- **Related blogs:** {rel}", ""]

out += [f"## Blogs ({len(blogs)})", "",
        "The radar watches all of these blogs (see `sources.toml`), and shows them on its Journals page. "
        "Journals that a blog is listed with are shown under each blog.", ""]
for b in blogs:
    used = [j["name"] for j in journals if b["name"] in j["related_blogs"].split(";")]
    out += [f"### [{b['name']}]({b['url']})", "",
            f"- **Run by:** {b['run_by']}",
            f"- **Fields:** {fields(b['fields'])}",
            f"- **Description:** {b['description']}",
            f"- **Scope:** {b['scope']}"]
    if used:
        out.append(f"- **Related journals:** {', '.join(used)}")
    out.append("")

(ROOT / "JOURNALS.md").write_text("\n".join(out), encoding="utf-8")


def split(v):
    return [x.strip() for x in v.split(";") if x.strip()]


def js_rows(rows, lists):
    return ",\n  ".join(json.dumps({k: split(v) if k in lists else v for k, v in r.items()}, ensure_ascii=False)
                        for r in rows)


gs = ("/**\n * Journals and blogs in law, economics, AI and game theory.\n"
      " * Generated from journals.csv and blogs.csv by tools/make_journals.py: edit the CSV files and rerun that,\n"
      " * or edit here directly.\n */\n"
      "var JOURNALS = [\n  " + js_rows(journals, {"indexed_in", "fields", "related_blogs"}) + "\n];\n\n"
      "var BLOGS = [\n  " + js_rows(blogs, {"fields"}) + "\n];\n")
(ROOT / "apps-script" / "Journals.gs").write_text(gs, encoding="utf-8")
print(f"Wrote {len(journals)} journals and {len(blogs)} blogs to JOURNALS.md and apps-script/Journals.gs")
