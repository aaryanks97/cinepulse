"""Thin TMDB client. Normalises responses into the dict shape db.upsert_title expects.

TMDB terms: attribution is required, and commercial use needs a licence. See https://www.themoviedb.org/api-terms-of-use
"""
import time

import httpx

BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w500"


class TMDB:
    def __init__(self, api_key: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=20)

    def _get(self, path: str, **params) -> dict:
        params["api_key"] = self.api_key
        for attempt in range(4):
            r = self.client.get(f"{BASE}{path}", params=params)
            if r.status_code == 429:  # rate limited: back off and retry
                time.sleep(2**attempt)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"TMDB rate limit persisted for {path}")

    def trending(self, media_type: str, window: str = "week") -> list[dict]:
        return self._get(f"/trending/{media_type}/{window}")["results"]

    def search(self, query: str, media_type: str | None = None) -> list[dict]:
        if media_type:
            results = self._get(f"/search/{media_type}", query=query)["results"]
            return [{**r, "media_type": media_type} for r in results]
        results = self._get("/search/multi", query=query)["results"]
        return [r for r in results if r.get("media_type") in ("movie", "tv")]

    def details(self, tmdb_id: int, media_type: str) -> dict:
        raw = self._get(f"/{media_type}/{tmdb_id}", append_to_response="external_ids,reviews")
        date = raw.get("release_date") or raw.get("first_air_date") or ""
        imdb_id = raw.get("imdb_id") or (raw.get("external_ids") or {}).get("imdb_id")
        return {
            "tmdb_id": raw["id"],
            "media_type": media_type,
            "imdb_id": imdb_id or None,
            "title": raw.get("title") or raw.get("name"),
            "year": int(date[:4]) if date[:4].isdigit() else None,
            "release_date": date or None,
            "overview": raw.get("overview"),
            "genres": [g["name"] for g in raw.get("genres", [])],
            "poster_path": f"{IMAGE_BASE}{raw['poster_path']}" if raw.get("poster_path") else None,
            "tmdb_rating": raw.get("vote_average"),
            "tmdb_votes": raw.get("vote_count"),
            "popularity": raw.get("popularity"),
            "audience_reviews": [
                {
                    "source": "tmdb",
                    "author": r.get("author"),
                    "rating": (r.get("author_details") or {}).get("rating"),
                    "content": r["content"][:1500],
                }
                for r in (raw.get("reviews") or {}).get("results", [])[:5]
                if r.get("content")
            ],
        }
