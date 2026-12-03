# CinePulse

Auto-updating movie and series review site. You supply a title (or nothing at all); the pipeline fetches data, drafts a review, and publishes after your approval.

```
TMDB + OMDb -> SQLite -> LLM draft review (+ grounding check) -> approval queue -> static site
```

## Setup
```
pip install -r requirements.txt
cp .env.example .env     # add TMDB, OMDb, Anthropic keys
```
Keys: TMDB (themoviedb.org/settings/api), OMDb (omdbapi.com/apikey.aspx), Anthropic (console.anthropic.com).

## Use
```
python cli.py add "Dune Part Two"   # you name a title -> ingest + draft review
python cli.py refresh               # trending titles -> ingest + draft reviews
python cli.py queue                 # drafts waiting (flagged ones show issue counts)
python cli.py show 3                # read a draft
python cli.py approve 3             # or: reject 3, approve-all-clean
python cli.py build                 # writes dist/ (open dist/index.html)
pytest                              # tests use fake clients, no keys needed
```

## Automation
`.github/workflows/nightly.yml` runs `refresh --auto-approve` + `build` daily. Only drafts with zero grounding issues are auto-published; flagged ones wait for you. Add the three keys as repo secrets. Remove `--auto-approve` for fully manual approval.
Note: the workflow caches the SQLite file; move to Postgres (Supabase) before relying on it long term.

## Grounding check
`reviews.check_grounding` flags years and scores in the text that are not in the source data, and odd lengths. It is a first guard, not proof of accuracy.

## Licensing
TMDB requires attribution (included in footer) and a commercial licence for commercial use. Check OMDb terms too.

## Roadmap
1. Embeddings + pgvector for "similar titles" (replaces genre-overlap placeholder in `site.similar_by_genre`)
2. Eval set for review quality, offline recommendation metrics (NDCG)
3. Chat recommender (RAG over your titles)
4. Reddit/YouTube sentiment, Next.js frontend, user ratings
