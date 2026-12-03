"""Static site generator: approved reviews -> dist/index.html + one page per title."""
import json
import re
from pathlib import Path

from jinja2 import Environment, select_autoescape

CSS = """
:root{--bg:#0f1115;--card:#181b22;--text:#e8e9ed;--muted:#9aa0ad;--accent:#f5b84b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 system-ui,sans-serif}
a{color:var(--accent);text-decoration:none}header,main,footer{max-width:960px;margin:0 auto;padding:20px}
header h1{margin:0}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:16px}
.card{background:var(--card);border-radius:10px;overflow:hidden;display:block;color:var(--text)}
.card img{width:100%;aspect-ratio:2/3;object-fit:cover;background:#222}.card div{padding:10px}
.muted{color:var(--muted);font-size:.9em}.scores span{display:inline-block;margin-right:12px}
.pros li::marker{color:#6fcf97}.cons li::marker{color:#eb5757}.hero{display:flex;gap:24px;flex-wrap:wrap}
.hero img{width:240px;border-radius:10px}footer{color:var(--muted);font-size:.85em}
"""

BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ page_title }}</title><meta name="description" content="{{ description }}">
<style>{{ css }}</style></head><body>
<header><h1><a href="{{ root }}index.html">CinePulse</a></h1><p class="muted">Movie and series reviews, recommendations, auto-updated.</p></header>
<main>{% block main %}{% endblock %}</main>
<footer>Data from TMDB and OMDb. This product uses the TMDB API but is not endorsed or certified by TMDB.
Reviews are AI-assisted and published after human approval. Last built {{ built }}.</footer></body></html>"""

INDEX = """{% extends base %}{% block main %}<h2>Latest reviews</h2><div class="grid">
{% for r in reviews %}<a class="card" href="{{ r.slug }}.html">{% if r.poster_path %}<img src="{{ r.poster_path }}" alt="{{ r.title }} poster" loading="lazy">{% endif %}
<div><strong>{{ r.title }}</strong><div class="muted">{{ r.year or '' }} · {{ 'Series' if r.media_type == 'tv' else 'Movie' }}</div></div></a>
{% else %}<p>No approved reviews yet.</p>{% endfor %}</div>{% endblock %}"""

TITLE = """{% extends base %}{% block main %}<div class="hero">{% if r.poster_path %}<img src="{{ r.poster_path }}" alt="{{ r.title }} poster">{% endif %}
<div style="flex:1;min-width:260px"><h2>{{ r.title }} <span class="muted">({{ r.year or 'n/a' }})</span></h2>
<p class="muted">{{ genres|join(' · ') }}</p>
<p class="scores">{% if r.tmdb_rating %}<span>TMDB {{ '%.1f'|format(r.tmdb_rating) }}</span>{% endif %}
{% if r.imdb_rating %}<span>IMDb {{ r.imdb_rating }}</span>{% endif %}{% if r.rt_score %}<span>RT {{ r.rt_score }}</span>{% endif %}
{% if r.metascore %}<span>Metacritic {{ r.metascore }}</span>{% endif %}</p>
<h3>{{ r.headline }}</h3>{% for p in r.body.split('\\n\\n') %}<p>{{ p }}</p>{% endfor %}
<p><strong>Verdict:</strong> {{ r.verdict }}</p></div></div>
<div class="grid" style="grid-template-columns:1fr 1fr"><div><h4>Pros</h4><ul class="pros">{% for x in pros %}<li>{{ x }}</li>{% endfor %}</ul></div>
<div><h4>Cons</h4><ul class="cons">{% for x in cons %}<li>{{ x }}</li>{% endfor %}</ul></div></div>
{% if similar %}<h3>If you liked this</h3><div class="grid">{% for s in similar %}<a class="card" href="{{ s.slug }}.html">
{% if s.poster_path %}<img src="{{ s.poster_path }}" alt="{{ s.title }} poster" loading="lazy">{% endif %}<div><strong>{{ s.title }}</strong></div></a>{% endfor %}</div>{% endif %}
{% endblock %}"""


def slugify(title: str, tmdb_id: int) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "title"
    return f"{base}-{tmdb_id}"


def similar_by_genre(target: dict, others: list[dict], k: int = 4) -> list[dict]:
    """Placeholder recommender (Jaccard over genres). Replaced by embeddings in milestone 2."""
    tg = set(json.loads(target["genres"]))
    scored = []
    for o in others:
        if o["id"] == target["id"]:
            continue
        og = set(json.loads(o["genres"]))
        if tg and og and tg & og:
            scored.append((len(tg & og) / len(tg | og), o))
    scored.sort(key=lambda x: -x[0])
    return [o for _, o in scored[:k]]


def build(conn, out_dir: str, built: str) -> int:
    rows = conn.execute(
        """SELECT r.*, t.tmdb_id, t.media_type, t.title, t.year, t.genres, t.poster_path,
                  t.tmdb_rating, t.imdb_rating, t.rt_score, t.metascore, t.id AS tid
           FROM generated_reviews r JOIN titles t ON t.id = r.title_id
           WHERE r.status='approved' ORDER BY r.published_at DESC"""
    ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["id"] = d["tid"]
        d["slug"] = slugify(d["title"], d["tmdb_id"])
        items.append(d)

    env = Environment(autoescape=select_autoescape(default=True))
    base = env.from_string(BASE)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    def render(template: str, **ctx):
        tpl = env.from_string(template)
        ctx.update(base=base, css=CSS, built=built)
        return tpl.render(**ctx)

    (out / "index.html").write_text(
        render(INDEX, reviews=items, page_title="CinePulse", description="Movie and series reviews", root=""),
        encoding="utf-8",
    )
    for it in items:
        html = render(
            TITLE,
            r=it,
            genres=json.loads(it["genres"]),
            pros=json.loads(it["pros"]),
            cons=json.loads(it["cons"]),
            similar=similar_by_genre(it, items),
            page_title=f"{it['title']} review | CinePulse",
            description=it["verdict"] or "",
            root="",
        )
        (out / f"{it['slug']}.html").write_text(html, encoding="utf-8")
    return len(items)
