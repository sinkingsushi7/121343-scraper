"""Command line.

    python -m radar scrape            fetch every source once
    python -m radar scrape -s NAME    fetch one source
    python -m radar scrape --force    fetch everything, even if checked recently
    python -m radar serve             start the website on http://127.0.0.1:8000
    python -m radar build --out site  write the website as static files (for GitHub Pages)
"""
import argparse
import logging

from . import scrape


def main() -> None:
    p = argparse.ArgumentParser(prog="radar")
    p.add_argument("--config", help="path to sources.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scrape", help="fetch sources now")
    s.add_argument("-s", "--source", help="only this source (its name)")
    s.add_argument("--force", action="store_true",
                   help="fetch everything in full, even sources checked recently or unchanged")
    s.add_argument("--grace", type=float, default=0, metavar="HOURS",
                   help="check sources up to this many hours before they are due")
    b = sub.add_parser("build", help="write the website as static files")
    b.add_argument("--out", default="site", help="folder to write to (default: site)")
    b.add_argument("--actions-url", default="",
                   help="address of the GitHub Actions workflow, for the site's refresh button")
    v = sub.add_parser("serve", help="run the website")
    v.add_argument("--host", default="127.0.0.1")
    v.add_argument("--port", type=int, default=8000)
    v.add_argument("--refresh-hours", type=float, default=None,
                   help="refresh in the background every N hours (default from sources.toml)")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    cfg = scrape.load_config(args.config)

    if args.cmd == "scrape":
        db = scrape.db_from_config(cfg)
        print(scrape.run(cfg, db, only=args.source, force=args.force, grace_hours=args.grace))
    elif args.cmd == "build":
        from .static_site import build
        db = scrape.db_from_config(cfg)
        print(build(cfg, db, args.out, actions_url=args.actions_url))
    else:
        from .app import create_app
        app = create_app(cfg)
        hours = args.refresh_hours
        if hours is None:
            hours = float(cfg["settings"].get("refresh_hours", 0))
        if hours > 0:
            scrape.schedule(cfg, app.config["RADAR_DB"], hours)
        print(f"LEAG Radar running at http://{args.host}:{args.port}")
        app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()
