"""Ingestion: pull titles from TMDB, enrich with OMDb scores, store. Safe to re-run (idempotent)."""
import logging

from . import db

log = logging.getLogger(__name__)


def ingest_one(conn, tmdb, omdb, tmdb_id: int, media_type: str) -> int:
    details = tmdb.details(tmdb_id, media_type)
    reviews = details.pop("audience_reviews", [])
    title_id = db.upsert_title(conn, details)
    db.add_audience_reviews(conn, title_id, reviews)
    if omdb and details.get("imdb_id"):
        try:
            scores = omdb.scores(details["imdb_id"])
            if scores:
                db.set_external_scores(conn, title_id, **scores)
        except Exception as exc:  # OMDb is optional enrichment: never fail the title because of it
            log.warning("OMDb failed for %s: %s", details["title"], exc)
    log.info("Ingested %s (%s)", details["title"], media_type)
    return title_id


def ingest_trending(conn, tmdb, omdb, limit: int = 10) -> list[int]:
    ids = []
    for media_type in ("movie", "tv"):
        for item in tmdb.trending(media_type)[:limit]:
            try:
                ids.append(ingest_one(conn, tmdb, omdb, item["id"], media_type))
            except Exception as exc:  # one bad title should not stop the run
                log.error("Skipping %s %s: %s", media_type, item.get("id"), exc)
    return ids


def ingest_by_query(conn, tmdb, omdb, query: str, media_type: str | None = None) -> int | None:
    """'Add this title for me': search, take the best match, ingest it."""
    results = tmdb.search(query, media_type)
    if not results:
        return None
    best = results[0]
    return ingest_one(conn, tmdb, omdb, best["id"], best["media_type"])
