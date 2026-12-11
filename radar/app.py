"""The local website."""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from flask import Flask, Response, abort, redirect, render_template, request, url_for

from . import classify, journals as journal_lists, scrape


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

    def people_list() -> dict[str, list[str]]:
        return db.people_matchers()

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
            source=a.get("source", "").strip(),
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
        """Directory of people in the field, with how many items mention each."""
        a = request.args
        q = a.get("q", "").strip().lower()
        field = a.get("field", "")
        inst = a.get("institution", "")
        country = a.get("country", "")
        following = a.get("following", "")
        everyone = db.people()
        counts = db.mention_counts()
        rows = []
        for p in everyone:
            hay = " ".join([p["name"], p["institution"], p["focus"], *p["aliases"]]).lower()
            if q and q not in hay:
                continue
            if field and field not in p["fields"]:
                continue
            if inst and p["institution"] != inst:
                continue
            if country and p["country"] != country:
                continue
            if following == "1" and not p["following"]:
                continue
            if following == "0" and p["following"]:
                continue
            rows.append({**p, "mentions": counts.get(p["name"], 0)})
        institutions = sorted({p["institution"] for p in everyone if p["institution"]})
        countries = sorted({p["country"] for p in everyone if p["country"]})
        return render_template("people.html", rows=rows, total=len(everyone),
                               institutions=institutions, countries=countries, a=a)

    settings = cfg.get("settings", {})

    def _path(key: str, default: str):
        path = scrape.Path(settings.get(key, default))
        return path if path.is_absolute() else scrape.ROOT / path

    @app.get("/journals")
    def journals():
        """Indexed journals and the blogs that go with them."""
        a = request.args
        q = a.get("q", "").strip().lower()
        field, area, index = a.get("field", ""), a.get("area", ""), a.get("index", "")
        all_journals = journal_lists.load_journals(_path("journals_file", "journals.csv"))
        all_blogs = journal_lists.load_blogs(_path("blogs_file", "blogs.csv"))
        blog_by_name = {b["name"]: b for b in all_blogs}

        def hit(*texts):
            return not q or q in " ".join(texts).lower()

        rows = [j for j in all_journals
                if hit(j["name"], j["publisher"], j["description"], j["scope"], *j["related_blogs"])
                and (not field or field in j["fields"]) and (not area or j["area"] == area)
                and (not index or journal_lists.index_matches(j["indexed_in"], index))]
        blogs = [b for b in all_blogs
                 if hit(b["name"], b["run_by"], b["description"], b["scope"])
                 and (not field or field in b["fields"])]
        for b in blogs:
            b["journals"] = [j["name"] for j in all_journals if b["name"] in j["related_blogs"]]
        areas = list(dict.fromkeys(j["area"] for j in all_journals))
        return render_template("journals.html", rows=rows, blogs=blogs, blog_by_name=blog_by_name,
                               areas=areas, indexes=list(journal_lists.INDEXES),
                               total=len(all_journals), total_blogs=len(all_blogs), a=a)

    @app.post("/people/follow")
    def people_follow():
        db.set_following(request.form.get("name", ""), request.form.get("value") == "1")
        return redirect(request.form.get("next") or url_for("people"))

    @app.post("/people/add")
    def people_add():
        f = request.form
        name = f.get("name", "").strip()
        if name:
            split = lambda v: [x.strip() for x in v.split(";") if x.strip()]
            db.add_person(name, f.get("institution", "").strip(), f.get("country", "").strip(),
                          [t for t in f.getlist("field") if t in classify.TOPIC_LABELS],
                          f.get("focus", "").strip(), split(f.get("aliases", "")))
        return redirect(url_for("people", q=name))

    @app.post("/people/delete")
    def people_delete():
        db.delete_person(request.form.get("name", ""))
        return redirect(url_for("people"))

    @app.post("/refresh")
    def refresh():
        scrape.run_in_background(cfg, db, force=request.form.get("force") == "1")
        return redirect(url_for("sources"))

    @app.get("/sources")
    def sources():
        health = {s["name"]: s for s in db.sources()}
        rows = []
        for src in cfg["source"]:
            name = src.get("name") or src.get("url") or src.get("query")
            h = health.get(name)
            rows.append({**src, "name": name, "health": h,
                         "next": scrape.next_check(cfg, src, h.get("last_success") if h else None)})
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
        """Starred items with a date, as one calendar file. Download it and import
        it into Google Calendar (Settings > Import & export), Outlook or Apple Calendar."""
        items = db.query(starred=True, upcoming=False, limit=5000)
        return _ics_response(items, "leag-radar-starred.ics")

    @app.get("/item/<iid>/calendar.ics")
    def item_calendar(iid: str):
        """One item's deadline and event date, as a calendar file."""
        it = db.get(iid)
        if it is None:
            abort(404)
        return _ics_response([it], f"leag-radar-{iid}.ics")

    app.jinja_env.globals["gcal_link"] = gcal_link
    return app


def _ics_escape(s: str) -> str:
    return (s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
             .replace("\n", "\\n"))[:900]


def _description(it: dict) -> str:
    parts = [it["url"]]
    if it.get("location"):
        parts.append("Where: " + it["location"])
    if it.get("notes"):
        parts.append("Notes: " + it["notes"])
    if it.get("summary"):
        parts.append(it["summary"][:500])
    parts.append("Saved from LEAG Radar")
    return "\n\n".join(parts)


def _next_day(iso: str) -> str:
    return (date.fromisoformat(iso) + timedelta(days=1)).strftime("%Y%m%d")


def gcal_link(it: dict, field: str | None = None) -> str:
    """A Google Calendar "add event" link, pre-filled. With field="deadline" or
    "event_date" it is an all-day event on that date; without a date Google
    Calendar opens the form so you can pick one."""
    title = it["title"]
    if field == "deadline":
        title = "Deadline: " + title
    params = {"action": "TEMPLATE", "text": title[:250], "details": _description(it)[:1500]}
    if it.get("location"):
        params["location"] = it["location"]
    if field and it.get(field):
        params["dates"] = it[field].replace("-", "") + "/" + _next_day(it[field])
    return "https://calendar.google.com/calendar/render?" + urlencode(params, quote_via=quote)


def _ics_response(items: list[dict], filename: str) -> Response:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LEAG Radar//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:LEAG Radar"]
    for it in items:
        for field, label in (("deadline", "Deadline: "), ("event_date", "")):
            if not it.get(field):
                continue
            lines += ["BEGIN:VEVENT", f"UID:{it['id']}-{field}@leag-radar",
                      f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{it[field].replace('-', '')}",
                      f"DTEND;VALUE=DATE:{_next_day(it[field])}",
                      "SUMMARY:" + _ics_escape(label + it["title"]),
                      "URL:" + it["url"],
                      "DESCRIPTION:" + _ics_escape(_description(it))]
            if it.get("location"):
                lines.append("LOCATION:" + _ics_escape(it["location"]))
            # Reminders: a week and a day before a deadline, a day before an event
            for trigger in (["-P7D", "-P1D"] if field == "deadline" else ["-P1D"]):
                lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:{trigger}",
                          "DESCRIPTION:" + _ics_escape(label + it["title"]), "END:VALARM"]
            lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(lines) + "\r\n", mimetype="text/calendar",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})
