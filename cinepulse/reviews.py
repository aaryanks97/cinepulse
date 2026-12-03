"""Draft review generation, grounded in stored data, with a basic automated fact check.

Every draft lands in the queue as status='draft'. Nothing is published until approved.
"""
import json
import logging
import re

from . import db

log = logging.getLogger(__name__)

SYSTEM = """You are a film and TV critic writing for a review site. Write an original, spoiler-free review.
Rules:
- Use ONLY the facts in the provided data. Do not invent cast, plot points, awards, box office, or years.
- Do not quote or closely paraphrase the audience reviews; use them only to gauge general sentiment.
- Mention scores only if they appear in the data, exactly as given.
- Return ONLY valid JSON with keys: headline (string), body (string, 120-200 words), verdict (one sentence),
  pros (list of 2-3 short strings), cons (list of 1-3 short strings)."""


def build_context(conn, title_id: int) -> dict:
    t = conn.execute("SELECT * FROM titles WHERE id=?", (title_id,)).fetchone()
    audience = conn.execute(
        "SELECT content, rating FROM audience_reviews WHERE title_id=? LIMIT 5", (title_id,)
    ).fetchall()
    return {
        "title": t["title"],
        "type": "movie" if t["media_type"] == "movie" else "TV series",
        "year": t["year"],
        "genres": json.loads(t["genres"]),
        "overview": t["overview"],
        "scores": {
            "TMDB (out of 10)": t["tmdb_rating"],
            "IMDb (out of 10)": t["imdb_rating"],
            "Rotten Tomatoes": t["rt_score"],
            "Metacritic": t["metascore"],
        },
        "audience_reviews_for_sentiment_only": [dict(a) for a in audience],
    }


def check_grounding(review: dict, ctx: dict) -> list[str]:
    """Cheap automated checks. Returns a list of issues; empty means nothing suspicious found."""
    issues = []
    text = " ".join([review["headline"], review["body"], review["verdict"], *review["pros"], *review["cons"]])
    allowed_years = {str(ctx["year"])} if ctx["year"] else set()
    for y in re.findall(r"\b(?:19|20)\d{2}\b", text):
        if y not in allowed_years:
            issues.append(f"year {y} not in source data")
    allowed_numbers = {str(v).rstrip("%").rstrip("0").rstrip(".") for v in ctx["scores"].values() if v is not None}
    for n in re.findall(r"\b\d+(?:\.\d+)?(?:/10|%)", text):
        core = re.sub(r"(/10|%)$", "", n).rstrip("0").rstrip(".")
        if core not in allowed_numbers:
            issues.append(f"score {n} not in source data")
    wc = len(review["body"].split())
    if not 80 <= wc <= 260:
        issues.append(f"body length {wc} words outside expected range")
    return issues


def response_text(msg) -> str:
    """Join the text blocks of a response. Newer models may also return thinking blocks, which have no .text."""
    parts = [b.text for b in msg.content if getattr(b, "type", "text") == "text" and getattr(b, "text", None)]
    if not parts:
        raise ValueError(f"model returned no text block (stop_reason={getattr(msg, 'stop_reason', None)})")
    return "".join(parts)


def parse_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError("model returned no JSON")
    data = json.loads(match.group(0))
    for key in ("headline", "body", "verdict", "pros", "cons"):
        if key not in data:
            raise ValueError(f"missing key {key}")
    return data


def generate_review(conn, client, model: str, title_id: int) -> int:
    """`client` is an anthropic.Anthropic (or anything with .messages.create)."""
    ctx = build_context(conn, title_id)
    msg = client.messages.create(
        model=model,
        max_tokens=4000,  # headroom in case the model spends tokens on thinking before the JSON
        system=SYSTEM,
        messages=[{"role": "user", "content": json.dumps(ctx, ensure_ascii=False)}],
    )
    review = parse_json(response_text(msg))
    issues = check_grounding(review, ctx)
    cur = conn.execute(
        """INSERT INTO generated_reviews
           (title_id, status, headline, body, verdict, pros, cons, model, grounding_issues, created_at)
           VALUES (?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            title_id, review["headline"], review["body"], review["verdict"],
            json.dumps(review["pros"]), json.dumps(review["cons"]), model,
            json.dumps(issues), db.now(),
        ),
    )
    conn.commit()
    return cur.lastrowid


def titles_needing_reviews(conn) -> list[int]:
    rows = conn.execute(
        "SELECT id FROM titles WHERE id NOT IN (SELECT title_id FROM generated_reviews WHERE status != 'rejected')"
    ).fetchall()
    return [r["id"] for r in rows]


def generate_missing(conn, client, model: str) -> list[int]:
    out = []
    for tid in titles_needing_reviews(conn):
        try:
            out.append(generate_review(conn, client, model, tid))
        except Exception as exc:
            log.error("Review generation failed for title %s: %s", tid, exc)
    return out


def set_status(conn, review_id: int, status: str) -> None:
    published = db.now() if status == "approved" else None
    conn.execute(
        "UPDATE generated_reviews SET status=?, published_at=? WHERE id=?", (status, published, review_id)
    )
    conn.commit()


def approve_clean(conn) -> int:
    """Auto-approve drafts with zero grounding issues. Opt-in via the CLI's --auto-approve flag."""
    ids = [
        r["id"]
        for r in conn.execute(
            "SELECT id FROM generated_reviews WHERE status='draft' AND grounding_issues='[]'"
        )
    ]
    for i in ids:
        set_status(conn, i, "approved")
    return len(ids)
