"""Regenerate JOURNALS.md from journals.csv and blogs.csv.

    python tools/make_journals_md.py
"""
import csv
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
       "Generated from `journals.csv` and `blogs.csv` by `tools/make_journals_md.py`. "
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
print(f"Wrote {len(journals)} journals and {len(blogs)} blogs to JOURNALS.md")
