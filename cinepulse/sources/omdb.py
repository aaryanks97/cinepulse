"""OMDb client: adds IMDb rating, Rotten Tomatoes and Metacritic scores by IMDb id."""
import httpx

BASE = "https://www.omdbapi.com/"


class OMDb:
    def __init__(self, api_key: str, client: httpx.Client | None = None):
        self.api_key = api_key
        self.client = client or httpx.Client(timeout=20)

    def scores(self, imdb_id: str) -> dict:
        r = self.client.get(BASE, params={"apikey": self.api_key, "i": imdb_id})
        r.raise_for_status()
        data = r.json()
        if data.get("Response") == "False":
            return {}
        ratings = {x["Source"]: x["Value"] for x in data.get("Ratings", [])}
        imdb = data.get("imdbRating")
        meta = data.get("Metascore")
        return {
            "imdb_rating": None if imdb in (None, "N/A") else imdb,
            "rt_score": ratings.get("Rotten Tomatoes"),
            "metascore": None if meta in (None, "N/A") else meta,
        }
