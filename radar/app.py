"""The local website."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from . import classify, scrape


def create_app(cfg: dict | None = None) -> Flask:
    cfg = cfg or scrape.load_config()
    db = scrape.db_from_config(cfg)
    app = Flask(__name__)
    app.config["RADAR_DB"] = db
    app.config["RADAR_CFG"] = cfg

    @app.context_processor
    def labels():
        return dict(TOPICS=classify.TOPIC_LABELS, KINDS=classify.KIND_LABELS,
                    KIND_GROUPS=classify.KIND_GROUPS, REGIONS=classify.REGION_LABELS,
                    today=date.today().isoformat(), status=scrape.status)

    def people_list() -> list[str]:
        return cfg.get("people", {}).get("names", [])

    def filters_from_request() -> dict:
        a = request.args
        return dict(
            q=a.get("q", "").strip(),
            topics=[t for t in a.getlist("topic") if t in classify.TOPIC_LABELS],
            kinds=[k for k in a.getlist("kind") if k in classify.KIND_LABELS],
            region=a.get("region", "") if a.get("region", "") in classify.REGION_LABELS else "",
            # The form sends a hidden "0" plus "1" when ticked; links may send neither.
            upcoming="1" in a.getlist("upcoming") if "upcoming" in a else True,
            intersection=a.get("intersection") == "1",
            starred=a.get("starred") == "1",
            prestige=a.get("prestige") == "1",
            people=a.get("people") == "1",
            person=a.get("person", "").strip(),
            show_hidden=a.get("hidden") == "1",
            sort=a.get("sort", "smart"),
        )

    @app.get("/")
    def index():
        f = filters_from_request()
        items = db.query(**f)
        return render_template("index.html", items=items, f=f, counts=db.counts())

    @app.post("/item/<iid>/<action>")
    def item_action(iid: str, action: str):
        if db.get(iid) is None:
            abort(404)
        if action == "star":
            db.set_flag(iid, "starred", request.form.get("value") == "1")
        elif action == "hide":
            db.set_flag(iid, "hidden", request.form.get("value") == "1")
        elif action == "notes":
            db.set_notes(iid, request.form.get("notes", "")[:2000])
        elif action == "delete":
            db.delete(iid)
        else:
            abort(400)
        return redirect(request.form.get("next") or url_for("index"))

    @app.route("/add", methods=["GET", "POST"])
    def add():
        """Add something by hand, e.g. an event seen in a LinkedIn post."""
        if request.method == "GET":
            return render_template("add.html", error=None, form={})
        form = request.form
        title, url = form.get("title", "").strip(), form.get("url", "").strip()
        if not title or not url.startswith(("http://", "https://")):
            return render_template("add.html", form=form,
                                   error="A title and a link starting with http(s):// are needed.")
        text = form.get("summary", "").strip()
        tags = classify.classify(title, text, url=url, people=people_list())
        topics = [t for t in form.getlist("topic") if t in classify.TOPIC_LABELS] or tags.topics
        kind = form.get("kind") if form.get("kind") in classify.KIND_LABELS else tags.kind
        region = form.get("region") if form.get("region") in classify.REGION_LABELS else tags.region
        db.upsert(
            url=url, title=title, summary=text, source=form.get("source", "").strip() or "Added by hand",
            kind=kind, region=region, topics=topics,
            deadline=classify.parse_any_date(form.get("deadline")) or tags.deadline,
            event_date=classify.parse_any_date(form.get("event_date")) or tags.event_date,
            published=date.today().isoformat(), score=tags.score + 2, manual=True,
            notes=form.get("notes", "").strip(), prestige=tags.prestige, people=tags.people,
        )
        return redirect(url_for("index", sort="new"))

    @app.get("/people")
    def people():
        """The people you follow, with how many stored items mention each."""
        rows = [(name, len(db.query(person=name, upcoming=False, limit=5000)))
                for name in people_list()]
        return render_template("people.html", rows=rows)

    @app.post("/refresh")
    def refresh():
        scrape.run_in_background(cfg, db)
        return redirect(url_for("sources"))

    @app.get("/sources")
    def sources():
        health = {s["name"]: s for s in db.sources()}
        rows = []
        for src in cfg["source"]:
            name = src.get("name") or src.get("url") or src.get("query")
            rows.append({**src, "name": name, "health": health.get(name)})
        return render_template("sources.html", rows=rows)

    @app.get("/export.csv")
    def export_csv():
        items = db.query(**filters_from_request(), limit=5000)
        buf = io.StringIO()
        cols = ["title", "url", "kind", "region", "topics", "deadline", "event_date",
                "prestige", "people", "source", "starred", "notes", "summary"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for it in items:
            w.writerow({**it, "topics": ", ".join(it["topics"]), "people": ", ".join(it["people"])})
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=radar.csv"})

    @app.get("/calendar.ics")
    def calendar():
        """Starred items with a date, for Google Calendar / Outlook / Apple Calendar."""
        items = db.query(starred=True, upcoming=False, limit=5000)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LEAG Radar//EN",
                 "X-WR-CALNAME:LEAG Radar (starred)"]
        for it in items:
            for field, label in (("deadline", "Deadline: "), ("event_date", "")):
                if not it[field]:
                    continue
                d = it[field].replace("-", "")
                lines += ["BEGIN:VEVENT", f"UID:{it['id']}-{field}@leag-radar",
                          f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{d}",
                          "SUMMARY:" + _ics_escape(label + it["title"]),
                          "URL:" + it["url"],
                          "DESCRIPTION:" + _ics_escape(it["url"] + " " + (it["notes"] or "")),
                          "END:VEVENT"]
        lines.append("END:VCALENDAR")
        return Response("\r\n".join(lines) + "\r\n", mimetype="text/calendar")

    return app


def _ics_escape(s: str) -> str:
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
             .replace("\n", "\\n"))[:900]
