"""CLI for a reproducible demo, ingestion, local quotes and parser inspection."""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .db import connect
from .engine import reserve, shop
from .ingest import load_csv
from .intent import parse
from .policy import band, local_time
from .simulate import DEMO_TIME, PROFILE, QUERY, seed_catalog, seed_live


def _json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _when(value):
    return local_time(datetime.fromisoformat(value) if value else None)


def _profile(args):
    if args.profile:
        return _json(args.profile)
    return PROFILE if args.command == "demo" else {}


def _coverage(db):
    data = db.execute("""SELECT size,width_mm,classification FROM products
                         WHERE size IS NOT NULL AND colour IS NOT NULL AND width_mm IS NOT NULL
                         AND bridge_mm IS NOT NULL AND lens_mm IS NOT NULL AND temple_mm IS NOT NULL""")
    rows = list(data)
    checked = [r for r in rows if band(r["width_mm"]) == r["size"]]
    return dict(complete=len(rows), consistent=len(checked),
                consistent_eyeframes=sum(r["classification"] == "eyeframe" for r in checked))


def _run(args):
    if args.command == "parse":
        return parse(args.text, _when(args.now).date())
    if args.command == "demo":
        with closing(connect()) as db:
            if args.skus is None:
                path = args.csv or Path(__file__).resolve().parents[1] / "examples" / "demo_catalog.csv"
                catalog = load_csv(db, path)
            else:
                seed_catalog(db, args.skus)
                catalog = {"synthetic_products": args.skus}
            when = _when(args.now) if args.now else DEMO_TIME
            live = seed_live(db, when)
            user = _profile(args)
            answer = shop(db, args.text, user, now=when)
            result = {"request": args.text, "catalog": catalog, "fit_coverage": _coverage(db),
                      "services": live, "profile_source": "supplied" if args.profile else "fictional",
                      "result": answer}
            if args.hold and answer["status"] == "cart":
                result["local_hold"] = reserve(db, args.text, user, answer, "demo-session", now=when)
            return result

    if args.command == "ingest":
        with closing(connect(args.db)) as db:
            mapping = _json(args.mapping) if args.mapping else None
            catalog = load_csv(db, args.file, mapping)
            result = {"catalog": catalog, "fit_coverage": _coverage(db)}
            if args.simulate:
                result["simulation"] = seed_live(db, _when(args.now))
            return result
    if not args.db.is_file():
        raise ValueError("Create a catalog database using ingest first.")
    with closing(connect(args.db)) as db:
        return shop(db, args.text, _profile(args), now=_when(args.now))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Self-contained simulation at a fixed IST time")
    sources = demo.add_mutually_exclusive_group()
    sources.add_argument("--csv", type=Path, help="Your ODIN purchase CSV")
    sources.add_argument("--skus", type=int, help="Generated catalog size")
    demo.add_argument("--hold", action="store_true", help="Exercise the in-memory reservation")
    demo.add_argument("--text", default=QUERY)
    ingest = commands.add_parser("ingest", help="Import a new catalog snapshot without customer data")
    ingest.add_argument("file", type=Path)
    ingest.add_argument("--simulate", action="store_true", help="Seed fictional stock, routes and lens matrix")
    ingest.add_argument("--mapping", type=Path)
    quote = commands.add_parser("quote", help="Use a saved SQLite snapshot")
    extract = commands.add_parser("parse", help="Inspect intent JSON privately, including any user-supplied Rx")
    for sub in (quote, extract):
        sub.add_argument("text")
    for sub in (ingest, quote):
        sub.add_argument("--db", type=Path, required=True)
    for sub in (demo, quote):
        sub.add_argument("--profile", type=Path, help="Trusted local profile JSON, never sent over the network")
    for sub in (demo, quote, ingest, extract):
        sub.add_argument("--now", help="Test clock, e.g. 2026-12-19T11:00:00+05:30")
    args = parser.parse_args()
    try:
        result = _run(args)
    except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
