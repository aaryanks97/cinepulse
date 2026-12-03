import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cinepulse import db, ingest, reviews, site  # noqa: E402


class FakeTMDB:
    def trending(self, media_type, window="week"):
        return [{"id": 1 if media_type == "movie" else 2}]

    def search(self, query, media_type=None):
        return [{"id": 1, "media_type": "movie"}]

    def details(self, tmdb_id, media_type):
        title = "Test Movie" if media_type == "movie" else "Test Series"
        return {
            "tmdb_id": tmdb_id, "media_type": media_type, "imdb_id": f"tt000{tmdb_id}",
            "title": title, "year": 2024, "release_date": "2024-05-01",
            "overview": "A test overview.", "genres": ["Drama", "Sci-Fi"],
            "poster_path": None, "tmdb_rating": 7.8, "tmdb_votes": 1000, "popularity": 50.0,
            "audience_reviews": [{"source": "tmdb", "author": "a", "rating": 8, "content": "Loved it."}],
        }


class FakeOMDb:
    def scores(self, imdb_id):
        return {"imdb_rating": "7.9", "rt_score": "91%", "metascore": "80"}


BODY = " ".join(["word"] * 120)


class FakeLLM:
    def __init__(self, review=None):
        self.review = review or {
            "headline": "A solid watch", "body": BODY, "verdict": "Worth your time.",
            "pros": ["Strong lead"], "cons": ["Slow middle"],
        }
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        # simulate a model wrapping JSON in prose, which parse_json must tolerate
        text = "Here you go:\n" + json.dumps(self.review)
        # a thinking block first (no .text), then the text block, like newer models return
        return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="hmm"), SimpleNamespace(type="text", text=text)])


def make_conn():
    return db.connect(":memory:")


def test_ingest_is_idempotent_and_enriches():
    conn = make_conn()
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    assert conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM audience_reviews").fetchone()[0] == 2
    row = conn.execute("SELECT * FROM titles WHERE media_type='movie'").fetchone()
    assert row["rt_score"] == "91%" and row["imdb_rating"] == "7.9"


def test_ingest_by_query():
    conn = make_conn()
    assert ingest.ingest_by_query(conn, FakeTMDB(), FakeOMDb(), "test") is not None


def test_review_drafted_clean_then_approved_and_built(tmp_path):
    conn = make_conn()
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    ids = reviews.generate_missing(conn, FakeLLM(), "fake-model")
    assert len(ids) == 2
    assert reviews.generate_missing(conn, FakeLLM(), "fake-model") == []  # no duplicates
    assert reviews.approve_clean(conn) == 2
    n = site.build(conn, str(tmp_path), "now")
    assert n == 2
    index = (tmp_path / "index.html").read_text()
    assert "Test Movie" in index and "Test Series" in index
    page = (tmp_path / "test-movie-1.html").read_text()
    assert "A solid watch" in page and "IMDb 7.9" in page and "TMDB" in page


def test_grounding_flags_invented_facts():
    conn = make_conn()
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    bad = {
        "headline": "Won in 1999", "body": BODY + " It scored 9.9/10 and 99%.",
        "verdict": "ok", "pros": ["a"], "cons": ["b"],
    }
    rid = reviews.generate_review(conn, FakeLLM(bad), "m", 1)
    issues = json.loads(conn.execute("SELECT grounding_issues FROM generated_reviews WHERE id=?", (rid,)).fetchone()[0])
    assert any("1999" in i for i in issues)
    assert any("9.9/10" in i for i in issues)
    assert any("99%" in i for i in issues)
    assert reviews.approve_clean(conn) == 0  # flagged drafts never auto-publish


def test_unapproved_reviews_not_published(tmp_path):
    conn = make_conn()
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    reviews.generate_missing(conn, FakeLLM(), "m")
    assert site.build(conn, str(tmp_path), "now") == 0


def test_rejected_title_gets_regenerated():
    conn = make_conn()
    ingest.ingest_trending(conn, FakeTMDB(), FakeOMDb())
    ids = reviews.generate_missing(conn, FakeLLM(), "m")
    reviews.set_status(conn, ids[0], "rejected")
    assert len(reviews.titles_needing_reviews(conn)) == 1
