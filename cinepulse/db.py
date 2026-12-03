"""SQLite storage. Schema is deliberately plain so it ports to Postgres (+pgvector) later."""
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS titles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tmdb_id INTEGER NOT NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('movie','tv')),
    imdb_id TEXT,
    title TEXT NOT NULL,
    year INTEGER,
    release_date TEXT,
    overview TEXT,
    genres TEXT NOT NULL DEFAULT '[]',
    poster_path TEXT,
    tmdb_rating REAL,
    tmdb_votes INTEGER,
    imdb_rating TEXT,
    rt_score TEXT,
    metascore TEXT,
    popularity REAL,
    updated_at TEXT NOT NULL,
    UNIQUE (tmdb_id, media_type)
);
CREATE TABLE IF NOT EXISTS audience_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    author TEXT,
    rating REAL,
    content TEXT NOT NULL,
    UNIQUE (title_id, source, author, content)
);
CREATE TABLE IF NOT EXISTS generated_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','rejected')),
    headline TEXT NOT NULL,
    body TEXT NOT NULL,
    verdict TEXT,
    pros TEXT NOT NULL DEFAULT '[]',
    cons TEXT NOT NULL DEFAULT '[]',
    model TEXT,
    grounding_issues TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    published_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_reviews_status ON generated_reviews(status);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def upsert_title(conn: sqlite3.Connection, t: dict) -> int:
    """Insert or refresh a title; returns its internal id. Existing OMDb fields survive if t omits them."""
    row = conn.execute(
        "SELECT id FROM titles WHERE tmdb_id=? AND media_type=?", (t["tmdb_id"], t["media_type"])
    ).fetchone()
    values = {
        "imdb_id": t.get("imdb_id"),
        "title": t["title"],
        "year": t.get("year"),
        "release_date": t.get("release_date"),
        "overview": t.get("overview"),
        "genres": json.dumps(t.get("genres", [])),
        "poster_path": t.get("poster_path"),
        "tmdb_rating": t.get("tmdb_rating"),
        "tmdb_votes": t.get("tmdb_votes"),
        "popularity": t.get("popularity"),
        "updated_at": now(),
    }
    if row:
        sets = ", ".join(f"{k}=?" for k in values)
        conn.execute(f"UPDATE titles SET {sets} WHERE id=?", (*values.values(), row["id"]))
        conn.commit()
        return row["id"]
    cols = ", ".join(["tmdb_id", "media_type", *values])
    marks = ", ".join("?" * (len(values) + 2))
    cur = conn.execute(
        f"INSERT INTO titles ({cols}) VALUES ({marks})",
        (t["tmdb_id"], t["media_type"], *values.values()),
    )
    conn.commit()
    return cur.lastrowid


def set_external_scores(conn, title_id: int, imdb_rating, rt_score, metascore) -> None:
    conn.execute(
        "UPDATE titles SET imdb_rating=?, rt_score=?, metascore=?, updated_at=? WHERE id=?",
        (imdb_rating, rt_score, metascore, now(), title_id),
    )
    conn.commit()


def add_audience_reviews(conn, title_id: int, reviews: list[dict]) -> None:
    for r in reviews:
        conn.execute(
            "INSERT OR IGNORE INTO audience_reviews (title_id, source, author, rating, content) VALUES (?,?,?,?,?)",
            (title_id, r["source"], r.get("author"), r.get("rating"), r["content"]),
        )
    conn.commit()
