#!/usr/bin/env python3
"""CinePulse CLI.

  python cli.py add "Dune Part Two"       # ingest a title you name, draft its review
  python cli.py refresh                   # ingest trending, draft missing reviews (what the nightly job runs)
  python cli.py queue                     # list drafts awaiting approval
  python cli.py show 3                    # read a draft
  python cli.py approve 3 | reject 3 | approve-all-clean
  python cli.py build                     # generate the static site from approved reviews
"""
import argparse
import json
import logging
from datetime import datetime, timezone

from cinepulse import config, db, ingest, reviews, site


def clients(need_llm: bool = True):
    from cinepulse.sources.omdb import OMDb
    from cinepulse.sources.tmdb import TMDB

    tmdb = TMDB(config.require("TMDB_API_KEY"))
    omdb = OMDb(config.get("OMDB_API_KEY")) if config.get("OMDB_API_KEY") else None
    llm = None
    if need_llm:
        import anthropic

        config.require("ANTHROPIC_API_KEY")
        llm = anthropic.Anthropic()
    return tmdb, omdb, llm


def main(argv=None):
    p = argparse.ArgumentParser(prog="cinepulse")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("query")
    a.add_argument("--type", choices=["movie", "tv"])
    r = sub.add_parser("refresh")
    r.add_argument("--limit", type=int, default=10)
    r.add_argument("--auto-approve", action="store_true", help="publish drafts with no grounding issues")
    sub.add_parser("queue")
    s = sub.add_parser("show")
    s.add_argument("id", type=int)
    for name in ("approve", "reject"):
        sub.add_parser(name).add_argument("id", type=int)
    sub.add_parser("approve-all-clean")
    sub.add_parser("build")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # httpx logs full request URLs, and TMDB puts the API key in the URL. Keep that out of the console and CI logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    conn = db.connect(config.DB_PATH)

    if args.cmd == "add":
        tmdb, omdb, llm = clients()
        tid = ingest.ingest_by_query(conn, tmdb, omdb, args.query, args.type)
        if tid is None:
            raise SystemExit(f"No match found for {args.query!r}")
        rid = reviews.generate_review(conn, llm, config.REVIEW_MODEL, tid)
        print(f"Draft #{rid} created. Run: python cli.py show {rid}")
    elif args.cmd == "refresh":
        tmdb, omdb, llm = clients()
        ids = ingest.ingest_trending(conn, tmdb, omdb, args.limit)
        drafts = reviews.generate_missing(conn, llm, config.REVIEW_MODEL)
        print(f"Ingested {len(ids)} titles, drafted {len(drafts)} reviews.")
        if args.auto_approve:
            print(f"Auto-approved {reviews.approve_clean(conn)} clean drafts.")
    elif args.cmd == "queue":
        rows = conn.execute(
            """SELECT r.id, t.title, r.grounding_issues FROM generated_reviews r
               JOIN titles t ON t.id=r.title_id WHERE r.status='draft' ORDER BY r.id"""
        ).fetchall()
        for row in rows:
            issues = json.loads(row["grounding_issues"])
            flag = f"  [{len(issues)} issue(s)]" if issues else ""
            print(f"#{row['id']:>3}  {row['title']}{flag}")
        if not rows:
            print("Queue is empty.")
    elif args.cmd == "show":
        row = conn.execute(
            "SELECT r.*, t.title FROM generated_reviews r JOIN titles t ON t.id=r.title_id WHERE r.id=?",
            (args.id,),
        ).fetchone()
        if not row:
            raise SystemExit("No such review")
        print(f"# {row['title']}: {row['headline']}\n\n{row['body']}\n\nVerdict: {row['verdict']}")
        print("Pros:", *json.loads(row["pros"]), sep="\n  - ")
        print("Cons:", *json.loads(row["cons"]), sep="\n  - ")
        print("Grounding issues:", json.loads(row["grounding_issues"]) or "none")
    elif args.cmd in ("approve", "reject"):
        reviews.set_status(conn, args.id, "approved" if args.cmd == "approve" else "rejected")
        print(f"Review #{args.id} {args.cmd}d.")
    elif args.cmd == "approve-all-clean":
        print(f"Approved {reviews.approve_clean(conn)} drafts with no grounding issues.")
    elif args.cmd == "build":
        built = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        n = site.build(conn, config.SITE_DIR, built)
        print(f"Built {n} review pages into {config.SITE_DIR}/")


if __name__ == "__main__":
    main()
