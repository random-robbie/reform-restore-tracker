#!/usr/bin/env python3
"""
Reform UK / Restore Britain voting record API.

Start: uvicorn api:app --host 0.0.0.0 --port 8125 --reload
"""

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware
from db import get_db, init_db, DB_PATH
from datetime import date as _date
import os

app = FastAPI(
    title="Reform UK Voting Record API",
    description="Search and explore how Reform UK and Restore Britain MPs have voted, with plain-English AI analysis.",
    version="1.1.0",
)


class NoCacheHTMLMiddleware(BaseHTTPMiddleware):
    """Tell Cloudflare and any proxy not to cache HTML pages."""
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        ct = response.headers.get("content-type", "")
        if "text/html" in ct:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response

app.add_middleware(NoCacheHTMLMiddleware)


@app.on_event("startup")
def on_startup():
    init_db()


def _rows(rows) -> list[dict]:
    return [dict(r) for r in rows]


def _row(row) -> dict:
    return dict(row) if row else {}


# Parliament public URLs — generated from IDs we already have
def _div_url(division_id: int) -> str:
    return f"https://votes.parliament.uk/Votes/Commons/Division/{division_id}"

def _bill_url(bill_id: int) -> str:
    return f"https://bills.parliament.uk/bills/{bill_id}"

def _mp_url(member_id: int) -> str:
    return f"https://members.parliament.uk/member/{member_id}"

def _mp_votes_url(member_id: int) -> str:
    return f"https://members.parliament.uk/member/{member_id}/voting"


def _time_since(date_str: str | None) -> str:
    if not date_str:
        return "unknown"
    try:
        then = _date.fromisoformat(date_str[:10])
    except ValueError:
        return "unknown"
    days = (_date.today() - then).days
    if days == 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{days} days ago"
    if days < 14:
        return "1 week ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    if days < 365:
        months = days // 30
        return f"{months} month{'s' if months != 1 else ''} ago"
    years = days // 365
    return f"{years} year{'s' if years != 1 else ''} ago"


def _enrich_division(d: dict) -> dict:
    d["parliament_url"] = _div_url(d["division_id"])
    if d.get("bill_id"):
        d["bill_url"] = _bill_url(d["bill_id"])
    return d


def _enrich_mp(m: dict) -> dict:
    m["parliament_url"]       = _mp_url(m["member_id"])
    m["parliament_votes_url"] = _mp_votes_url(m["member_id"])
    return m


# ---------------------------------------------------------------------------
# SEO helpers
# ---------------------------------------------------------------------------

@app.get("/robots.txt", include_in_schema=False)
def robots():
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        "User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: https://reform.what-security.co.uk/sitemap.xml\n"
    )

@app.get("/sitemap.xml", include_in_schema=False)
def sitemap():
    from fastapi.responses import Response
    with get_db() as conn:
        mps = conn.execute("SELECT member_id FROM mps").fetchall()
    mp_urls = "".join(
        f"  <url><loc>https://reform.what-security.co.uk/mp/{r['member_id']}</loc><changefreq>weekly</changefreq></url>\n"
        for r in mps
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://reform.what-security.co.uk/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>
  <url><loc>https://reform.what-security.co.uk/votes</loc><changefreq>daily</changefreq><priority>0.9</priority></url>
  <url><loc>https://reform.what-security.co.uk/latest</loc><changefreq>daily</changefreq><priority>0.9</priority></url>
  <url><loc>https://reform.what-security.co.uk/impact</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>
  <url><loc>https://reform.what-security.co.uk/mps</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>
{mp_urls}</urlset>"""
    return Response(xml, media_type="application/xml")


# ---------------------------------------------------------------------------
# Index page
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    with get_db() as conn:
        mps        = conn.execute("SELECT COUNT(*) FROM mps").fetchone()[0]
        divisions  = conn.execute("SELECT COUNT(*) FROM divisions").fetchone()[0]
        votes      = conn.execute("SELECT COUNT(*) FROM mp_votes").fetchone()[0]
        analysed     = conn.execute("SELECT COUNT(*) FROM divisions WHERE analyzed=1").fetchone()[0]
        bills        = conn.execute("SELECT COUNT(*) FROM bills").fetchone()[0]
        last_updated = conn.execute("SELECT MAX(date) FROM divisions").fetchone()[0] or "—"

    pct = round(analysed / divisions * 100) if divisions else 0
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Reform UK &amp; Restore Britain — Voting Tracker</title>
  <meta name="description" content="Track every vote by Reform UK and Restore Britain MPs. See when they vote against bills that help workers, families, and communities — backed by AI impact analysis.">
  <meta name="keywords" content="Reform UK voting record, Nigel Farage votes, Reform MP tracker, parliament votes working class, Reform UK against people">
  <meta property="og:type" content="website">
  <meta property="og:title" content="Reform UK &amp; Restore Britain — Voting Tracker">
  <meta property="og:description" content="Track every vote by Reform UK and Restore Britain MPs. See when they vote against bills that help workers, families, and communities.">
  <meta property="og:url" content="https://reform.what-security.co.uk/">
  <meta name="twitter:card" content="summary">
  <meta name="twitter:title" content="Reform UK Voting Tracker">
  <meta name="twitter:description" content="See when Reform UK MPs vote against bills that would help ordinary people. AI-powered impact analysis on every parliamentary division.">
  <link rel="canonical" href="https://reform.what-security.co.uk/">
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f1117; color: #e2e8f0; min-height: 100vh; }}
    a {{ color: #60a5fa; text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}

    header {{ background: linear-gradient(135deg, #1e1b4b 0%, #312e81 100%); padding: 2.5rem 1.5rem; border-bottom: 1px solid #4338ca; }}
    .header-inner {{ max-width: 900px; margin: 0 auto; }}
    header h1 {{ font-size: clamp(1.3rem, 4vw, 1.9rem); font-weight: 700; color: #fff; line-height: 1.25; }}
    header p {{ margin-top: .6rem; color: #a5b4fc; font-size: clamp(.9rem, 2.5vw, 1rem); max-width: 580px; line-height: 1.6; }}

    .stats {{ display: flex; flex-wrap: wrap; gap: .75rem; padding: 1.25rem 1.5rem; background: #161b27; border-bottom: 1px solid #1e293b; }}
    .stat {{ background: #1e293b; border-radius: .5rem; padding: .75rem 1.1rem; flex: 1; min-width: 100px; text-align: center; }}
    .stat-num {{ font-size: 1.55rem; font-weight: 700; color: #60a5fa; line-height: 1; }}
    .stat-lbl {{ font-size: .68rem; color: #94a3b8; margin-top: .3rem; text-transform: uppercase; letter-spacing: .05em; }}

    main {{ max-width: 900px; margin: 0 auto; padding: 2rem 1.5rem; }}

    .hero {{ text-align: center; padding: 1.75rem 0 2.5rem; }}
    .hero p {{ color: #94a3b8; font-size: 1rem; max-width: 520px; margin: 0 auto 1.75rem; line-height: 1.65; }}

    .cta {{ display: flex; gap: 1rem; justify-content: center; flex-wrap: wrap; }}
    .btn {{ display: inline-flex; align-items: center; justify-content: center; gap: .5rem;
            padding: .9rem 2.2rem; border-radius: .5rem; font-size: 1.05rem; font-weight: 600;
            cursor: pointer; min-width: 190px; transition: background .15s; }}
    .btn-primary {{ background: #4f46e5; color: #fff; }}
    .btn-primary:hover {{ background: #4338ca; text-decoration: none; }}
    .btn-api {{ background: #1e293b; color: #e2e8f0; border: 1px solid #334155; }}
    .btn-api:hover {{ background: #273449; text-decoration: none; }}

    @media (max-width: 480px) {{
      .btn {{ width: 100%; min-width: unset; }}
      .cta {{ flex-direction: column; align-items: stretch; }}
    }}

    h2 {{ font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .1em; color: #475569; margin: 2rem 0 .75rem; }}

    .features {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: .6rem; padding: 1.25rem;
             text-decoration: none; color: inherit; display: flex; flex-direction: column; gap: .45rem;
             transition: border-color .15s; }}
    .card:hover {{ border-color: #4f46e5; text-decoration: none; }}
    .card-icon {{ font-size: 1.4rem; }}
    .card-title {{ font-size: .95rem; font-weight: 600; color: #e2e8f0; }}
    .card-desc {{ font-size: .82rem; color: #94a3b8; line-height: 1.55; }}

    footer {{ text-align: center; padding: 2rem 1.5rem; color: #475569; font-size: .8rem;
              border-top: 1px solid #1e293b; margin-top: 3rem; line-height: 2; }}
    footer a {{ color: #64748b; }}
    footer a:hover {{ color: #94a3b8; text-decoration: underline; }}
  </style>
</head>
<body>

<header>
  <div class="header-inner">
    <h1>Reform UK &amp; Restore Britain — Voting Tracker</h1>
    <p>Every parliamentary vote cast by Reform UK and Restore Britain MPs, with AI plain-English explanations and impact analysis for working people, business, and families.</p>
  </div>
</header>

<div class="stats">
  <div class="stat"><div class="stat-num">{mps}</div><div class="stat-lbl">MPs tracked</div></div>
  <div class="stat"><div class="stat-num">{divisions:,}</div><div class="stat-lbl">Divisions</div></div>
  <div class="stat"><div class="stat-num">{votes:,}</div><div class="stat-lbl">Vote records</div></div>
  <div class="stat"><div class="stat-num">{bills}</div><div class="stat-lbl">Bills linked</div></div>
  <div class="stat"><div class="stat-num">{analysed:,}<span style="font-size:.85rem;color:#94a3b8;font-weight:400"> ({pct}%)</span></div><div class="stat-lbl">AI analysed</div></div>
  <div class="stat"><div class="stat-num" style="font-size:1.1rem">{last_updated}</div><div class="stat-lbl">Last updated</div></div>
</div>

<main>
  <div class="hero">
    <p>See how your representatives voted, what they were voting on, and what it means for ordinary people — all in plain English.</p>
    <div class="cta">
      <a class="btn btn-primary" href="/votes">🗳️ Browse Votes</a>
      <a class="btn btn-api" href="/docs">⚙️ API Reference</a>
    </div>
  </div>

  <h2>Explore</h2>
  <div class="features">
    <a class="card" href="/votes">
      <span class="card-icon">🗳️</span>
      <span class="card-title">Votes Browser</span>
      <span class="card-desc">Search and filter every division. See how MPs voted, read the AI explanation, and filter by impact on working people or business.</span>
    </a>
    <a class="card" href="/mps">
      <span class="card-icon">🏛️</span>
      <span class="card-title">MP Scoreboard</span>
      <span class="card-desc">How active is each MP? Sort by participation rate and see whose votes helped or hurt working people most.</span>
    </a>
    <a class="card" href="/api/sentiment/overview">
      <span class="card-icon">📊</span>
      <span class="card-title">Impact Overview</span>
      <span class="card-desc">AI-scored summary of how these MPs' votes affect working class, business, and families. Most helpful and most harmful votes.</span>
    </a>
    <a class="card" href="/latest">
      <span class="card-icon">🕐</span>
      <span class="card-title">Latest Divisions</span>
      <span class="card-desc">The most recent parliamentary divisions with full MP vote breakdowns and AI analysis.</span>
    </a>
    <a class="card" href="/impact">
      <span class="card-icon">📊</span>
      <span class="card-title">Impact Overview</span>
      <span class="card-desc">How do votes affect working class, business, and women &amp; children? Visual breakdown of helps vs hurts across all analysed divisions.</span>
    </a>
  </div>
</main>

<footer>
  Data: UK Parliament Commons Votes &amp; Bills APIs &bull;
  AI analysis by local LLM &bull;
  <a href="/docs">Swagger UI</a> &bull;
  <a href="/redoc">ReDoc</a> &bull;
  <a href="/api/stats">Stats JSON</a>
</footer>

</body>
</html>""")


# ---------------------------------------------------------------------------
# Votes browser (HTML frontend)
# ---------------------------------------------------------------------------

@app.get("/votes", response_class=HTMLResponse, include_in_schema=False)
def votes_browser():
    return HTMLResponse("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Reform UK — Votes Browser</title>
  <meta name="description" content="Browse every parliamentary division voted on by Reform UK and Restore Britain MPs. Filter by impact on workers, families, and businesses. AI-analysed.">
  <meta property="og:title" content="Reform UK Votes Browser">
  <meta property="og:description" content="Browse every parliamentary division voted on by Reform UK and Restore Britain MPs. Filter by impact on workers, families, and businesses.">
  <meta property="og:url" content="https://reform.what-security.co.uk/votes">
  <meta name="twitter:card" content="summary">
  <link rel="canonical" href="https://reform.what-security.co.uk/votes">
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    :root {
      --bg:      #0f1117;
      --surface: #1e293b;
      --border:  #334155;
      --text:    #e2e8f0;
      --muted:   #94a3b8;
      --accent:  #6366f1;
      --green:   #16a34a;
      --red:     #dc2626;
      --yellow:  #d97706;
      --blue:    #2563eb;
    }
    body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; }
    a { color: #60a5fa; text-decoration: none; }
    a:hover { text-decoration: underline; }
    button { cursor: pointer; font-family: inherit; }

    /* ── Header ── */
    header { background: linear-gradient(135deg,#1e1b4b,#312e81); padding: 1.4rem 1.5rem;
             border-bottom: 1px solid #4338ca; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .75rem; }
    header h1 { font-size: 1.25rem; font-weight: 700; color: #fff; }
    header nav a { font-size: .85rem; color: #a5b4fc; margin-left: 1rem; }

    /* ── Controls ── */
    .controls { padding: 1rem 1.5rem; background: #161b27; border-bottom: 1px solid var(--border);
                display: flex; flex-wrap: wrap; gap: .75rem; align-items: center; }
    .search-wrap { position: relative; flex: 1; min-width: 220px; }
    .search-wrap input { width: 100%; padding: .55rem .9rem .55rem 2.4rem; background: var(--surface);
                         border: 1px solid var(--border); border-radius: .4rem; color: var(--text);
                         font-size: .9rem; outline: none; }
    .search-wrap input:focus { border-color: var(--accent); }
    .search-wrap .ico { position: absolute; left: .7rem; top: 50%; transform: translateY(-50%);
                        color: var(--muted); font-size: .9rem; pointer-events: none; }
    .filters { display: flex; flex-wrap: nowrap; gap: .4rem; overflow-x: auto;
               -webkit-overflow-scrolling: touch; scrollbar-width: none; padding-bottom: .1rem; }
    .filters::-webkit-scrollbar { display: none; }
    .filter-label { flex-shrink: 0; font-size:.75rem; color:var(--muted); align-self:center; white-space: nowrap; }
    .chip { padding: .35rem .8rem; border-radius: 9999px; border: 1px solid var(--border);
            background: var(--surface); color: var(--muted); font-size: .78rem; font-weight: 500; transition: all .15s; }
    .chip:hover { border-color: var(--accent); color: var(--text); }
    .chip.active { background: var(--accent); border-color: var(--accent); color: #fff; }
    .sort-select { padding: .5rem .8rem; background: var(--surface); border: 1px solid var(--border);
                   border-radius: .4rem; color: var(--text); font-size: .82rem; outline: none; }

    /* ── Grid ── */
    .grid { display: flex; flex-direction: column; gap: 0; }

    /* ── Card ── */
    .card { background: var(--surface); border-bottom: 1px solid var(--border); padding: 1.1rem 1.5rem; }
    .card:hover { background: #243049; }
    .card-header { display: flex; align-items: flex-start; gap: .75rem; cursor: pointer; }
    .card-meta { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; margin-bottom: .4rem; }
    .date-badge { font-size: .72rem; color: var(--muted); }
    .result-badge { font-size: .7rem; font-weight: 700; padding: .1rem .5rem; border-radius: .25rem; }
    .passed { background: #14532d; color: #86efac; }
    .failed { background: #450a0a; color: #fca5a5; }
    .bill-tag { font-size: .7rem; background: #1e3a5f; color: #7dd3fc; padding: .1rem .5rem; border-radius: .25rem; }

    .card-title { font-size: .97rem; font-weight: 600; color: var(--text); line-height: 1.35; flex: 1; }
    .vote-bar-wrap { min-width: 110px; text-align: right; }
    .vote-counts { font-size: .78rem; color: var(--muted); display: flex; gap: .5rem; justify-content: flex-end; margin-bottom: .3rem; }
    .aye-n { color: #4ade80; font-weight: 600; }
    .no-n  { color: #f87171; font-weight: 600; }
    .bar { height: 5px; border-radius: 9999px; background: #1e3a2f; overflow: hidden; width: 110px; }
    .bar-fill { height: 100%; background: #4ade80; border-radius: 9999px; transition: width .3s; }

    /* ── Expand ── */
    .card-body { display: none; margin-top: .9rem; padding-top: .9rem; border-top: 1px solid var(--border); }
    .card-body.open { display: block; }

    .explanation { font-size: .88rem; color: var(--muted); line-height: 1.6; margin-bottom: .9rem; }

    .impact-grid { display: flex; flex-wrap: wrap; gap: .75rem; margin-bottom: .9rem; }
    .impact-box { flex: 1; min-width: 180px; background: #0f1117; border: 1px solid var(--border);
                  border-radius: .4rem; padding: .7rem .9rem; }
    .impact-box h4 { font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); margin-bottom: .3rem; }
    .impact-box .impact-val { font-size: .88rem; font-weight: 700; margin-bottom: .25rem; }
    .impact-box .impact-reason { font-size: .8rem; color: var(--muted); line-height: 1.4; }

    .impact-helps  { color: #4ade80; }
    .impact-hurts  { color: #f87171; }
    .impact-mixed  { color: #fbbf24; }
    .impact-neutral { color: var(--muted); }

    .public-impact { font-size: .83rem; color: var(--muted); line-height: 1.6;
                     background: #0f1117; border-radius: .4rem; padding: .7rem .9rem;
                     border: 1px solid var(--border); margin-bottom: .9rem; }
    .public-impact h4 { font-size: .7rem; text-transform: uppercase; letter-spacing: .07em;
                        color: var(--muted); margin-bottom: .3rem; }

    .summary-pill { display: inline-block; background: #1e293b; border: 1px solid var(--border);
                    border-radius: 9999px; padding: .3rem .8rem; font-size: .8rem;
                    color: var(--text); margin-bottom: .9rem; }

    .mp-votes { margin-top: .6rem; }
    .mp-votes h4 { font-size: .7rem; text-transform: uppercase; letter-spacing: .07em;
                   color: var(--muted); margin-bottom: .5rem; }
    .mp-list { display: flex; flex-wrap: wrap; gap: .4rem; }
    .mp-tag { font-size: .75rem; padding: .2rem .6rem; border-radius: .25rem; font-weight: 500; }
    .mp-aye { background: #14532d; color: #86efac; }
    .mp-no  { background: #450a0a; color: #fca5a5; }
    .mp-abs { background: #1c1917; color: var(--muted); }
    .verdict { font-size: .72rem; margin-left: .15rem; }
    .verdict-help { } /* emoji colors itself */

    .ext-links { display: flex; flex-wrap: wrap; gap: .5rem; margin-bottom: .9rem; }
    .ext-link { display: inline-flex; align-items: center; gap: .35rem; font-size: .78rem;
                padding: .3rem .75rem; border-radius: .3rem; border: 1px solid var(--border);
                background: #0f1117; color: #60a5fa; transition: border-color .15s; }
    .ext-link:hover { border-color: #60a5fa; text-decoration: none; }
    .mp-tag a { color: inherit; text-decoration: none; }
    .mp-tag a:hover { text-decoration: underline; }

    .not-analysed { font-size: .83rem; color: var(--muted); font-style: italic; padding: .4rem 0; }

    /* ── Pagination ── */
    .pagination { display: flex; justify-content: center; align-items: center;
                  gap: .5rem; padding: 1.5rem; flex-wrap: wrap; }
    .page-btn { padding: .45rem .9rem; background: var(--surface); border: 1px solid var(--border);
                border-radius: .35rem; color: var(--text); font-size: .85rem; }
    .page-btn:hover { border-color: var(--accent); }
    .page-btn.active { background: var(--accent); border-color: var(--accent); }
    .page-btn:disabled { opacity: .4; cursor: not-allowed; }
    .page-info { font-size: .82rem; color: var(--muted); }

    /* ── Loading / empty ── */
    .loading { text-align: center; padding: 3rem; color: var(--muted); font-size: .95rem; }
    .spinner { display: inline-block; width: 24px; height: 24px; border: 3px solid var(--border);
               border-top-color: var(--accent); border-radius: 50%;
               animation: spin .7s linear infinite; margin-right: .5rem; vertical-align: middle; }
    @keyframes spin { to { transform: rotate(360deg); } }
    .empty { text-align: center; padding: 3rem; color: var(--muted); }

    .impact-chips { display: flex; flex-wrap: wrap; gap: .3rem; margin-top: .35rem; }
    .ic { display: inline-flex; align-items: center; gap: .2rem; padding: .1rem .42rem;
          border-radius: 9999px; font-size: .67rem; font-weight: 600; white-space: nowrap; }
    .ic-helps  { background: #14532d; color: #86efac; }
    .ic-hurts  { background: #450a0a; color: #fca5a5; }
    .ic-mixed  { background: #451a03; color: #fde68a; }
    .ic-neutral { background: #1e293b; color: var(--muted); }

    .card-summary { font-size: .82rem; color: #94a3b8; margin-top: .35rem; line-height: 1.45;
                    font-style: italic; }

    .motivation-box { background: #1e1b4b; border: 1px solid #4338ca; border-radius: .4rem;
                      padding: .7rem .9rem; margin: .9rem 0; }
    .motivation-box h4 { font-size: .68rem; text-transform: uppercase; letter-spacing: .07em;
                         color: #818cf8; margin-bottom: .3rem; }
    .motivation-box p  { font-size: .86rem; color: #c7d2fe; line-height: 1.55; }

    .concrete-box { background: #0f2b1f; border: 1px solid #166534; border-radius: .4rem;
                    padding: .7rem .9rem; margin: .9rem 0; }
    .concrete-box h4 { font-size: .68rem; text-transform: uppercase; letter-spacing: .07em;
                       color: #4ade80; margin-bottom: .3rem; }
    .concrete-box p  { font-size: .86rem; color: #bbf7d0; line-height: 1.55; }

    .rebel-badge { font-size: .62rem; padding: .08rem .3rem; background: #450a0a; color: #fca5a5;
                   border-radius: .2rem; margin-left: .2rem; vertical-align: middle; }
    .interest-flag { font-size: .68rem; padding: .08rem .3rem; background: #3d2600; color: #fde68a;
                     border-radius: .2rem; margin-left: .2rem; vertical-align: middle; cursor: help; }

    .bloc-summary { font-size: .78rem; color: var(--muted); margin-bottom: .6rem;
                    padding: .3rem .5rem; background: var(--card); border-radius: .3rem; }

    @media (max-width: 600px) {{
      .controls {{ flex-direction: column; align-items: stretch; gap: .5rem; }}
      .search-wrap {{ width: 100%; }}
      .filters {{ width: 100%; }}
      .sort-select {{ width: 100%; }}
    }}
  </style>
</head>
<body>

<header>
  <h1>⚖️ Reform UK &amp; Restore Britain — Votes Browser</h1>
  <nav>
    <a href="/">Home</a>
    <a href="/latest">Latest</a>
    <a href="/impact">Impact</a>
    <a href="/mps">MPs</a>
    <a href="/docs">API</a>
  </nav>
</header>

<div class="controls">
  <div class="search-wrap">
    <span class="ico">🔍</span>
    <input id="search" type="text" placeholder="Search votes, bills, topics…" autocomplete="off">
  </div>

  <div class="filters">
    <span class="filter-label">Working class:</span>
    <button class="chip active" data-wc="">All</button>
    <button class="chip" data-wc="helps">✅ Helps</button>
    <button class="chip" data-wc="hurts">❌ Hurts</button>
    <button class="chip" data-wc="mixed">⚠️ Mixed</button>
    <button class="chip" data-wc="neutral">➖ Neutral</button>
  </div>

  <div class="filters">
    <span class="filter-label">Business:</span>
    <button class="chip active" data-biz="">All</button>
    <button class="chip" data-biz="helps">✅ Helps</button>
    <button class="chip" data-biz="hurts">❌ Hurts</button>
    <button class="chip" data-biz="mixed">⚠️ Mixed</button>
    <button class="chip" data-biz="neutral">➖ Neutral</button>
  </div>

  <div class="filters">
    <span class="filter-label">Women &amp; children:</span>
    <button class="chip active" data-wch="">All</button>
    <button class="chip" data-wch="helps">✅ Protects</button>
    <button class="chip" data-wch="hurts">❌ Harms</button>
    <button class="chip" data-wch="mixed">⚠️ Mixed</button>
    <button class="chip" data-wch="neutral">➖ Neutral</button>
  </div>

  <select class="sort-select" id="sort">
    <option value="recent">Most recent</option>
    <option value="analysed">AI analysed first</option>
  </select>
</div>

<div id="grid" class="grid">
  <div class="loading"><span class="spinner"></span>Loading votes…</div>
</div>

<div id="pagination" class="pagination"></div>

<script>
const PAGE = 25;
let skip = 0, total = 0;
let searchTimer = null;
let activeWC = '', activeBiz = '', activeWCh = '';

// ── Fetch & render ──────────────────────────────────────────────────────────
async function load() {
  const q   = document.getElementById('search').value.trim();
  const sort = document.getElementById('sort').value;

  const params = new URLSearchParams({
    limit: PAGE,
    skip,
    ...(q          && { q }),
    ...(activeWC   && { working_class_impact: activeWC }),
    ...(activeBiz  && { business_impact: activeBiz }),
    ...(activeWCh  && { women_children_impact: activeWCh }),
  });

  document.getElementById('grid').innerHTML =
    '<div class="loading"><span class="spinner"></span>Loading…</div>';

  try {
    const r = await fetch('/api/divisions?' + params);
    const data = await r.json();
    total = data.total;
    renderCards(data.divisions);
    renderPagination();
  } catch(e) {
    document.getElementById('grid').innerHTML =
      '<div class="empty">⚠️ Could not load data. Is the API running?</div>';
  }
}

// ── Card rendering ───────────────────────────────────────────────────────────
function impactClass(v) { return v ? 'impact-' + v : 'impact-neutral'; }
function impactLabel(v) { return { helps:'Helps ✅', hurts:'Hurts ❌', mixed:'Mixed ⚠️', neutral:'Neutral ➖' }[v] || '—'; }
function passed(d) { return d.aye_count > d.no_count; }

function impactChips(d) {
  if (!d.analyzed) return '';
  const domains = [
    ['working_class_impact', '👷', 'Working class'],
    ['business_impact',      '🏢', 'Business'],
    ['women_children_impact','👨‍👩‍👧', 'Women & children'],
  ];
  return domains
    .filter(([k]) => d[k] && d[k] !== 'neutral')
    .map(([k, icon, label]) =>
      `<span class="ic ic-${d[k]}" title="${label}: ${d[k]}">${icon} ${d[k]}</span>`)
    .join('');
}

function renderImpactBox(label, impact, reason) {
  return `<div class="impact-box">
    <h4>${label}</h4>
    <div class="impact-val ${impactClass(impact)}">${impactLabel(impact)}</div>
    <div class="impact-reason">${esc(reason || '')}</div>
  </div>`;
}

function renderBody(d) {
  if (!d.analyzed) return '<p class="not-analysed">AI analysis pending for this division.</p>';

  // Rebellion detector
  const votes = d.mp_votes || [];
  const ayeVotes = votes.filter(v => v.voted_aye).length;
  const noVotes  = votes.filter(v => v.voted_no).length;
  const partyLine = ayeVotes > noVotes ? 'aye' : noVotes > ayeVotes ? 'no' : null;

  // Interest flags index: member_id -> flag info
  const flagsMap = {};
  for (const f of (d.interest_flags || [])) flagsMap[f.member_id] = f;

  const sides = d.impact_sides || {};
  const relevant = ['working_class_impact','business_impact','women_children_impact'].filter(k => sides[k]);

  const mpTags = votes.map(v => {
    const voteLabel = v.voted_aye ? 'Aye' : v.voted_no ? 'No' : 'Abstain';
    const cls = v.voted_aye ? 'mp-aye' : v.voted_no ? 'mp-no' : 'mp-abs';
    const profileUrl = v.parliament_url || `https://members.parliament.uk/member/${v.member_id}`;
    const votingUrl  = v.parliament_votes_url || `https://members.parliament.uk/member/${v.member_id}/voting`;

    // Rebellion: voted against party bloc majority?
    const voted = v.voted_aye ? 'aye' : v.voted_no ? 'no' : null;
    const isRebel = voted && partyLine && voted !== partyLine;
    const rebelTag = isRebel ? `<span class="rebel-badge" title="Voted against party majority on this division">⚡ Rebel</span>` : '';

    // Financial interest flag
    const flag = flagsMap[v.member_id];
    const interestTag = flag
      ? `<span class="interest-flag" title="Declared interest may be relevant — ${esc(flag.category)}: ${esc(flag.match_reason)}">💰 Interest</span>`
      : '';

    // Verdict: did this vote help or hurt people?
    let verdict = '';
    if (relevant.length && voted) {
      const opposite = voted === 'aye' ? 'no' : 'aye';
      const helpedCount = relevant.filter(k => sides[k] === voted).length;
      const hurtCount   = relevant.filter(k => sides[k] === opposite).length;
      if (helpedCount > hurtCount && helpedCount > 0)
        verdict = '<span class="verdict verdict-help" title="Voted to help people (per AI impact)">👍</span>';
      else if (hurtCount > helpedCount && hurtCount > 0)
        verdict = '<span class="verdict verdict-hurt" title="Voted to hurt people (per AI impact)">👎</span>';
      else if (helpedCount === hurtCount && helpedCount > 0)
        verdict = '<span class="verdict" title="Split verdict">⚖️</span>';
    }

    return `<span class="mp-tag ${cls}" title="${esc(v.constituency || '')}">
      <a href="${profileUrl}" target="_blank" rel="noopener" title="MP profile">${esc(v.name)}</a>
      ${voteLabel}${rebelTag}${interestTag}${verdict}
      <a href="${votingUrl}" target="_blank" rel="noopener" title="Full voting record" style="opacity:.7;font-size:.7rem">⧉</a>
    </span>`;
  }).join('');

  const blocSummary = partyLine
    ? `<div class="bloc-summary">Reform/Restore bloc: <strong>${ayeVotes} Aye</strong> · <strong>${noVotes} No</strong> — party line was <strong>${partyLine.toUpperCase()}</strong></div>`
    : `<div class="bloc-summary">Reform/Restore bloc: <strong>${ayeVotes} Aye</strong> · <strong>${noVotes} No</strong></div>`;

  const motivationBox = d.party_motivation ? `
    <div class="motivation-box">
      <h4>Why Reform voted this way</h4>
      <p>${esc(d.party_motivation)}</p>
    </div>` : '';

  const concreteBox = d.concrete_effect ? `
    <div class="concrete-box">
      <h4>In practice, this means</h4>
      <p>${esc(d.concrete_effect)}</p>
    </div>` : '';

  const billLink = (d.bill && d.bill.parliament_url)
    ? `<a class="ext-link" href="${d.bill.parliament_url}" target="_blank" rel="noopener">📋 View bill ↗</a>`
    : (d.bill_url ? `<a class="ext-link" href="${d.bill_url}" target="_blank" rel="noopener">📋 View bill ↗</a>` : '');

  return `
    <p class="explanation">${esc(d.plain_explanation || '')}</p>
    ${motivationBox}
    ${concreteBox}
    <div class="impact-grid">
      ${renderImpactBox('Working class', d.working_class_impact, d.working_class_reason)}
      ${renderImpactBox('Business', d.business_impact, d.business_reason)}
      ${renderImpactBox('Women &amp; children', d.women_children_impact, d.women_children_reason)}
    </div>
    ${d.public_impact ? `<div class="public-impact"><h4>Public impact</h4>${esc(d.public_impact)}</div>` : ''}
    ${d.impact_summary ? `<div class="summary-pill">💡 ${esc(d.impact_summary)}</div>` : ''}
    <div class="ext-links">
      <a class="ext-link" href="https://votes.parliament.uk/Votes/Commons/Division/${d.division_id}" target="_blank" rel="noopener">🗳️ Full vote record ↗</a>
      ${billLink}
    </div>
    <div class="mp-votes">
      <h4>Reform / Restore MPs voted</h4>
      ${blocSummary}
      <div class="mp-list">${mpTags || '<span style="color:var(--muted);font-size:.8rem">No tracked MP voted on this</span>'}</div>
    </div>`;
}

function renderCards(divs) {
  if (!divs.length) {
    document.getElementById('grid').innerHTML =
      '<div class="empty">No votes found matching your filters.</div>';
    return;
  }
  document.getElementById('grid').innerHTML = divs.map(d => {
    const total_votes = (d.aye_count || 0) + (d.no_count || 0);
    const ayePct = total_votes ? Math.round(d.aye_count / total_votes * 100) : 0;
    const result = passed(d);

    const billTag = d.bill_short_title
      ? `<a class="bill-tag" href="${d.bill_url || '#'}" target="_blank" rel="noopener"
            title="View bill on Parliament website" onclick="event.stopPropagation()">
           📄 ${esc(d.bill_short_title)} ↗
         </a>` : '';

    const chips = impactChips(d);

    // Skeleton body — full content loads lazily via /api/divisions/{id}
    const body = `<div class="card-body" id="body-${d.division_id}">
      <div class="loading"><span class="spinner"></span>Loading analysis…</div>
    </div>`;

    return `
    <div class="card" id="card-${d.division_id}">
      <div class="card-header" onclick="toggle(${d.division_id})">
        <div style="flex:1;min-width:0">
          <div class="card-meta">
            <span class="date-badge">${d.date || ''}</span>
            <span class="result-badge ${result ? 'passed' : 'failed'}">${result ? 'PASSED' : 'FAILED'}</span>
            ${billTag}
            ${d.analyzed ? '<span class="bill-tag" style="background:#1e3a1e;color:#86efac">✓ AI</span>' : ''}
          </div>
          <div class="card-title">${esc(d.title)}</div>
          ${chips ? `<div class="impact-chips">${chips}</div>` : ''}
          ${d.analyzed && d.impact_summary ? `<div class="card-summary">${esc(d.impact_summary)}</div>` : ''}
        </div>
        <div class="vote-bar-wrap">
          <div class="vote-counts">
            <span class="aye-n">Aye ${d.aye_count || 0}</span>
            <span class="no-n">No ${d.no_count || 0}</span>
          </div>
          <div class="bar"><div class="bar-fill" style="width:${ayePct}%"></div></div>
        </div>
      </div>
      ${body}
    </div>`;
  }).join('');
}

async function toggle(id) {
  const body = document.getElementById('body-' + id);
  if (!body) return;
  const opening = !body.classList.contains('open');
  body.classList.toggle('open');
  if (opening && !body.dataset.loaded) {
    body.dataset.loaded = '1';
    try {
      const r = await fetch('/api/divisions/' + id);
      const d = await r.json();
      body.innerHTML = renderBody(d);
    } catch(e) {
      body.innerHTML = '<p class="not-analysed">Could not load division detail.</p>';
    }
  }
}

// ── Pagination ────────────────────────────────────────────────────────────────
function renderPagination() {
  const pages = Math.ceil(total / PAGE);
  const cur   = Math.floor(skip / PAGE);
  const el    = document.getElementById('pagination');

  if (pages <= 1) { el.innerHTML = ''; return; }

  let html = `<span class="page-info">${total.toLocaleString()} votes</span>`;
  html += `<button class="page-btn" onclick="goPage(${cur-1})" ${cur===0?'disabled':''}>← Prev</button>`;

  const start = Math.max(0, cur - 2), end = Math.min(pages - 1, cur + 2);
  if (start > 0) html += `<button class="page-btn" onclick="goPage(0)">1</button>${start>1?'<span style="color:var(--muted)">…</span>':''}`;
  for (let i = start; i <= end; i++)
    html += `<button class="page-btn ${i===cur?'active':''}" onclick="goPage(${i})">${i+1}</button>`;
  if (end < pages-1) html += `${end<pages-2?'<span style="color:var(--muted)">…</span>':''}<button class="page-btn" onclick="goPage(${pages-1})">${pages}</button>`;

  html += `<button class="page-btn" onclick="goPage(${cur+1})" ${cur>=pages-1?'disabled':''}>Next →</button>`;
  el.innerHTML = html;
}

function goPage(p) { skip = p * PAGE; load(); window.scrollTo(0,0); }

// ── Helpers ───────────────────────────────────────────────────────────────────
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

// ── Event wiring ──────────────────────────────────────────────────────────────
document.getElementById('search').addEventListener('input', () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { skip = 0; load(); }, 400);
});

document.getElementById('sort').addEventListener('change', () => { skip = 0; load(); });

// Working class filter chips
document.querySelectorAll('[data-wc]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-wc]').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    activeWC = btn.dataset.wc;
    skip = 0; load();
  });
});

// Business filter chips
document.querySelectorAll('[data-biz]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-biz]').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    activeBiz = btn.dataset.biz;
    skip = 0; load();
  });
});

// Women & children filter chips
document.querySelectorAll('[data-wch]').forEach(btn => {
  btn.addEventListener('click', () => {
    document.querySelectorAll('[data-wch]').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    activeWCh = btn.dataset.wch;
    skip = 0; load();
  });
});

// ── Boot ──────────────────────────────────────────────────────────────────────
load();
</script>
</body>
</html>""")


# ---------------------------------------------------------------------------
# MPs
# ---------------------------------------------------------------------------

@app.get("/api/mps/stats", summary="Per-MP vote participation and sided counts", tags=["MPs"])
def mps_stats():
    """For every tracked MP: divisions tracked, how many they voted in,
    and — on AI-analysed divisions — how often their vote lined up with the
    impact verdict (helping people) vs against it (hurting people)."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT m.member_id, m.name, m.party, m.constituency,
                   (SELECT COUNT(*) FROM divisions) AS total_divisions,
                   COUNT(v.division_id)             AS voted_count,
                   SUM(v.voted_aye)                 AS aye_votes,
                   SUM(v.voted_no)                  AS no_votes,
                   SUM(CASE WHEN v.voted_aye = 0 AND v.voted_no = 0 THEN 1 ELSE 0 END) AS abstain_count,
                   MAX(d.date)                      AS last_vote_date,
                   SUM(CASE WHEN d.analyzed = 1 THEN 1 ELSE 0 END) AS analysed_opportunity,
                   SUM(CASE WHEN d.analyzed = 1 AND (
                        (v.voted_aye = 1 AND d.working_class_impact = 'helps') OR
                        (v.voted_no  = 1 AND d.working_class_impact = 'hurts') OR
                        (v.voted_aye = 1 AND d.business_impact       = 'helps') OR
                        (v.voted_no  = 1 AND d.business_impact       = 'hurts') OR
                        (v.voted_aye = 1 AND d.women_children_impact = 'helps') OR
                        (v.voted_no  = 1 AND d.women_children_impact = 'hurts')
                    ) THEN 1 ELSE 0 END) AS help_votes,
                   SUM(CASE WHEN d.analyzed = 1 AND (
                        (v.voted_aye = 1 AND d.working_class_impact = 'hurts') OR
                        (v.voted_no  = 1 AND d.working_class_impact = 'helps') OR
                        (v.voted_aye = 1 AND d.business_impact       = 'hurts') OR
                        (v.voted_no  = 1 AND d.business_impact       = 'helps') OR
                        (v.voted_aye = 1 AND d.women_children_impact = 'hurts') OR
                        (v.voted_no  = 1 AND d.women_children_impact = 'helps')
                    ) THEN 1 ELSE 0 END) AS hurt_votes,
                   SUM(CASE WHEN d.analyzed = 1 AND v.voted_aye = 0 AND v.voted_no = 0
                        THEN 1 ELSE 0 END) AS missed_analysed
            FROM mps m
            LEFT JOIN mp_votes v USING(member_id)
            LEFT JOIN divisions d USING(division_id)
            GROUP BY m.member_id
            ORDER BY m.party, m.name
        """).fetchall()
    result = []
    for r in rows:
        mp = _enrich_mp(dict(r))
        st = dict(r)
        total_div = st.get("total_divisions") or 0
        voted     = st.get("voted_count") or 0
        opp       = st.get("analysed_opportunity") or 0
        helps     = st.get("help_votes") or 0
        hurts     = st.get("hurt_votes") or 0
        mp["stats"] = {
            **st,
            "participation_pct":       round(voted / total_div * 100) if total_div else 0,
            "voted_pct_of_analysed":   round(voted / opp * 100) if opp else 0,
            "sided_net":               helps - hurts,
            "help_pct":                round(helps / (helps + hurts) * 100) if (helps + hurts) else None,
        }
        result.append(mp)
    return result


@app.get("/api/mps/activity", summary="Last vote date and time since for every MP", tags=["MPs"])
def mps_activity():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT m.member_id, m.name, m.party, m.constituency,
                   MAX(d.date) AS last_vote_date,
                   COUNT(v.division_id) AS total_votes,
                   SUM(v.voted_aye) AS aye_votes,
                   SUM(v.voted_no) AS no_votes
            FROM mps m
            LEFT JOIN mp_votes v USING(member_id)
            LEFT JOIN divisions d USING(division_id)
            GROUP BY m.member_id
            ORDER BY last_vote_date DESC NULLS LAST
        """).fetchall()
    result = []
    for r in rows:
        mp = _enrich_mp(dict(r))
        mp["last_vote_time_since"] = _time_since(mp.get("last_vote_date"))
        result.append(mp)
    return result


@app.get("/api/mps", summary="List all tracked MPs", tags=["MPs"])
def list_mps(
    party: str | None = Query(None, description="Filter: 'Reform UK' or 'Restore Britain'"),
):
    with get_db() as conn:
        sql = "SELECT * FROM mps WHERE party = ? ORDER BY name" if party else "SELECT * FROM mps ORDER BY party, name"
        params = [party] if party else []
        result = []
        for r in conn.execute(sql, params).fetchall():
            mp = _enrich_mp(dict(r))
            stats = _row(conn.execute("""
                SELECT COUNT(*) AS total_votes, SUM(voted_aye) AS aye_votes, SUM(voted_no) AS no_votes,
                       MAX(d.date) AS last_vote_date
                FROM mp_votes v JOIN divisions d USING(division_id)
                WHERE v.member_id = ?
            """, (mp["member_id"],)).fetchone())
            stats["last_vote_time_since"] = _time_since(stats.get("last_vote_date"))
            mp["vote_stats"] = stats
            result.append(mp)
    return result


@app.get("/api/mps/{member_id}", summary="Single MP with vote summary", tags=["MPs"])
def get_mp(member_id: int):
    with get_db() as conn:
        mp = _row(conn.execute("SELECT * FROM mps WHERE member_id = ?", (member_id,)).fetchone())
        if not mp:
            raise HTTPException(404, "MP not found")
        mp = _enrich_mp(mp)
        stats = _row(conn.execute("""
            SELECT COUNT(*) AS total_votes, SUM(voted_aye) AS aye_votes, SUM(voted_no) AS no_votes,
                   MAX(d.date) AS last_vote_date
            FROM mp_votes v JOIN divisions d USING(division_id)
            WHERE v.member_id = ?
        """, (member_id,)).fetchone())
        stats["last_vote_time_since"] = _time_since(stats.get("last_vote_date"))
        mp["vote_stats"] = stats
    return mp


@app.get("/api/mps/{member_id}/votes", summary="All votes for an MP", tags=["MPs"])
def get_mp_votes(
    member_id: int,
    skip:  int  = Query(0,   ge=0),
    limit: int  = Query(50,  ge=1, le=200),
    q:     str | None = Query(None, description="Search division title"),
    voted: str | None = Query(None, description="aye | no | abstain"),
    working_class_impact: str | None = Query(None, description="helps | hurts | neutral | mixed"),
    business_impact:      str | None = Query(None, description="helps | hurts | neutral | mixed"),
):
    with get_db() as conn:
        mp = conn.execute("SELECT name FROM mps WHERE member_id = ?", (member_id,)).fetchone()
        if not mp:
            raise HTTPException(404, "MP not found")

        filters = ["v.member_id = ?"]
        params  = [member_id]
        if q:
            filters.append("d.title LIKE ?"); params.append(f"%{q}%")
        if voted == "aye":
            filters.append("v.voted_aye = 1")
        elif voted == "no":
            filters.append("v.voted_no = 1")
        elif voted == "abstain":
            filters.append("v.voted_aye = 0 AND v.voted_no = 0")
        if working_class_impact:
            filters.append("d.working_class_impact = ?"); params.append(working_class_impact)
        if business_impact:
            filters.append("d.business_impact = ?"); params.append(business_impact)

        where = " AND ".join(filters)
        total = conn.execute(
            f"SELECT COUNT(*) FROM mp_votes v JOIN divisions d USING(division_id) WHERE {where}", params
        ).fetchone()[0]

        rows = conn.execute(f"""
            SELECT v.voted_aye, v.voted_no, v.was_teller,
                   d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.working_class_reason,
                   d.business_impact,   d.business_reason, d.public_impact, d.impact_summary,
                   d.analyzed,
                   b.bill_id, b.short_title AS bill_short_title, b.current_stage AS bill_stage
            FROM mp_votes v
            JOIN divisions d USING(division_id)
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE {where}
            ORDER BY d.date DESC
            LIMIT ? OFFSET ?
        """, params + [limit, skip]).fetchall()

        return {"mp": mp["name"], "total": total, "skip": skip, "limit": limit,
                "votes": _rows(rows)}


# ---------------------------------------------------------------------------
# Divisions
# ---------------------------------------------------------------------------

@app.get("/api/divisions", summary="List / search divisions", tags=["Divisions"])
def list_divisions(
    q:     str | None = Query(None, description="Search title or AI explanation"),
    from_date: str | None = Query(None, description="YYYY-MM-DD"),
    to_date:   str | None = Query(None, description="YYYY-MM-DD"),
    working_class_impact:  str | None = Query(None),
    business_impact:       str | None = Query(None),
    women_children_impact: str | None = Query(None),
    bill_id: int | None = Query(None, description="Filter to a specific bill"),
    skip:  int = Query(0,  ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    filters, params = [], []
    if q:
        filters.append("(d.title LIKE ? OR d.plain_explanation LIKE ? OR d.impact_summary LIKE ?)")
        params += [f"%{q}%", f"%{q}%", f"%{q}%"]
    if from_date:
        filters.append("d.date >= ?"); params.append(from_date)
    if to_date:
        filters.append("d.date <= ?"); params.append(to_date)
    if working_class_impact:
        filters.append("d.working_class_impact = ?"); params.append(working_class_impact)
    if business_impact:
        filters.append("d.business_impact = ?"); params.append(business_impact)
    if women_children_impact:
        filters.append("d.women_children_impact = ?"); params.append(women_children_impact)
    if bill_id:
        filters.append("db.bill_id = ?"); params.append(bill_id)

    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    join  = "LEFT JOIN division_bills db ON db.division_id = d.division_id" if bill_id else ""

    with get_db() as conn:
        total = conn.execute(
            f"SELECT COUNT(DISTINCT d.division_id) FROM divisions d {join} {where}", params
        ).fetchone()[0]
        rows = conn.execute(f"""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.working_class_reason,
                   d.business_impact, d.business_reason,
                   d.women_children_impact, d.women_children_reason,
                   d.impact_summary, d.party_motivation, d.concrete_effect, d.analyzed,
                   b.bill_id, b.short_title AS bill_short_title, b.current_stage AS bill_stage
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            {where}
            ORDER BY d.date DESC
            LIMIT ? OFFSET ?
        """, params + [limit, skip]).fetchall()

    return {"total": total, "skip": skip, "limit": limit,
            "divisions": [_enrich_division(d) for d in _rows(rows)]}


@app.get("/impact", response_class=HTMLResponse, include_in_schema=False)
def impact_overview_page():
    return HTMLResponse("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Impact Overview -- Reform UK &amp; Restore Britain</title>
  <meta name="description" content="Visual breakdown of how parliamentary votes affect working class people, businesses, women and children. See the balance of helps vs hurts across 2000+ divisions.">
  <meta property="og:title" content="Reform UK Impact Overview">
  <meta property="og:description" content="Visual breakdown of how parliamentary votes affect working class people, businesses, and women and children. Reform UK voting record.">
  <meta property="og:url" content="https://reform.what-security.co.uk/impact">
  <meta name="twitter:card" content="summary">
  <link rel="canonical" href="https://reform.what-security.co.uk/impact">
  <style>
    :root { --bg:#0f1117; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; }
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
    a { color: #60a5fa; text-decoration: none; } a:hover { text-decoration: underline; }
    header { background: linear-gradient(135deg,#1e1b4b,#312e81); padding: 1.25rem 1.5rem;
             border-bottom: 1px solid #4338ca; display:flex; align-items:center; gap:1rem; flex-wrap:wrap; }
    header h1 { font-size:1.1rem; font-weight:700; color:#fff; flex:1; }
    .nav-links { display:flex; gap:.6rem; flex-wrap:wrap; }
    .nav-link { font-size:.8rem; color:#a5b4fc; padding:.25rem .6rem; border:1px solid #4338ca; border-radius:.3rem; }
    main { max-width: 960px; margin: 0 auto; padding: 1.5rem 1.25rem; }
    h2 { font-size:.95rem; font-weight:700; color:#c7d2fe; margin:1.5rem 0 .6rem;
         border-bottom:1px solid var(--border); padding-bottom:.35rem; }
    /* Group cards */
    .groups { display:grid; grid-template-columns: repeat(auto-fit,minmax(280px,1fr)); gap:1rem; margin-bottom:.5rem; }
    .group-card { background:var(--card); border:1px solid var(--border); border-radius:.6rem; padding:1.1rem 1.25rem; }
    .group-title { font-size:1rem; font-weight:700; margin-bottom:.6rem; display:flex; align-items:center; gap:.4rem; }
    /* Bar */
    .impact-bar { display:flex; height:14px; border-radius:9999px; overflow:hidden; margin:.5rem 0 .3rem; gap:1px; }
    .bar-helps  { background:#16a34a; }
    .bar-hurts  { background:#dc2626; }
    .bar-mixed  { background:#ca8a04; }
    .bar-neutral { background:#334155; }
    .bar-legend { display:flex; gap:.8rem; flex-wrap:wrap; font-size:.72rem; color:var(--muted); }
    .leg-dot { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:.2rem; }
    /* Reform vote alignment */
    .align-row { display:flex; align-items:center; gap:.6rem; margin:.3rem 0; font-size:.8rem; }
    .align-lbl { width:7rem; color:var(--muted); flex-shrink:0; }
    .align-bar-wrap { flex:1; background:#0f172a; border-radius:9999px; height:8px; }
    .align-bar-fill { height:8px; border-radius:9999px; }
    .fill-for    { background:#16a34a; }
    .fill-against { background:#dc2626; }
    .align-num { font-size:.72rem; width:3rem; text-align:right; flex-shrink:0; }
    /* Recent harm/protect feeds */
    .two-col { display:grid; grid-template-columns:1fr 1fr; gap:1rem; }
    @media(max-width:640px){ .two-col { grid-template-columns:1fr; } }
    .feed-col h3 { font-size:.82rem; font-weight:700; margin-bottom:.5rem; }
    .feed-col.harm h3  { color:#fca5a5; }
    .feed-col.protect h3 { color:#86efac; }
    .feed-item { padding:.55rem 0; border-bottom:1px solid var(--border); }
    .feed-item:last-child { border-bottom:none; }
    .feed-date { font-size:.7rem; color:var(--muted); }
    .feed-title { font-size:.82rem; font-weight:600; margin:.1rem 0; line-height:1.3; }
    .feed-reason { font-size:.75rem; color:var(--muted); line-height:1.5; }
    /* Stats strip */
    .strip { display:grid; grid-template-columns:repeat(auto-fit,minmax(100px,1fr)); gap:.6rem; margin-bottom:1.25rem; }
    .strip-box { background:var(--card); border:1px solid var(--border); border-radius:.5rem;
                 padding:.7rem .9rem; text-align:center; }
    .strip-num { font-size:1.4rem; font-weight:800; }
    .strip-lbl { font-size:.68rem; color:var(--muted); margin-top:.1rem; }
    .c-green { color:#4ade80; } .c-red { color:#f87171; } .c-yellow { color:#fde68a; }
    /* Tab switcher */
    .tabs { display:flex; gap:.4rem; flex-wrap:wrap; margin-bottom:.8rem; }
    .tab-btn { font-size:.78rem; padding:.25rem .7rem; border:1px solid var(--border);
               border-radius:.3rem; cursor:pointer; background:none; color:var(--muted); }
    .tab-btn.active { background:#312e81; border-color:#4338ca; color:#a5b4fc; }
    .tab-panel { display:none; } .tab-panel.active { display:block; }
    .loading { text-align:center; padding:3rem; color:var(--muted); }
  </style>
</head>
<body>
<header>
  <h1>Impact Overview</h1>
  <nav class="nav-links">
    <a class="nav-link" href="/">Home</a>
    <a class="nav-link" href="/votes">Votes</a>
    <a class="nav-link" href="/mps">MPs</a>
    <a class="nav-link" href="/latest">Latest</a>
  </nav>
</header>
<main>
  <div id="root"><div class="loading">Loading impact data...</div></div>
</main>
<script>
function esc(s){ return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

function pct(n, total) { return total ? Math.round(n/total*100) : 0; }

function impactBar(bk) {
  const tot = bk.reduce((a,b)=>a+b.count,0) || 1;
  const m = {}; bk.forEach(b => m[b.impact]=b.count);
  const helps=m.helps||0, hurts=m.hurts||0, mixed=m.mixed||0, neutral=m.neutral||0;
  return `<div class="impact-bar">
    <div class="bar-helps"  style="width:${pct(helps,tot)}%"  title="Helps: ${helps}"></div>
    <div class="bar-hurts"  style="width:${pct(hurts,tot)}%"  title="Hurts: ${hurts}"></div>
    <div class="bar-mixed"  style="width:${pct(mixed,tot)}%"  title="Mixed: ${mixed}"></div>
    <div class="bar-neutral" style="width:${pct(neutral,tot)}%" title="Neutral: ${neutral}"></div>
  </div>
  <div class="bar-legend">
    <span><span class="leg-dot" style="background:#16a34a"></span>Helps ${helps} (${pct(helps,tot)}%)</span>
    <span><span class="leg-dot" style="background:#dc2626"></span>Hurts ${hurts} (${pct(hurts,tot)}%)</span>
    <span><span class="leg-dot" style="background:#ca8a04"></span>Mixed ${mixed} (${pct(mixed,tot)}%)</span>
    <span><span class="leg-dot" style="background:#334155"></span>Neutral ${neutral} (${pct(neutral,tot)}%)</span>
  </div>`;
}

function feedItems(items, reasonKey) {
  if (!items || !items.length) return '<p style="color:var(--muted);font-size:.8rem">None recorded</p>';
  return items.map(d => `
    <div class="feed-item">
      <div class="feed-date">${d.date||''}</div>
      <div class="feed-title"><a href="/votes" title="${esc(d.impact_summary)}">${esc(d.title)}</a></div>
      <div class="feed-reason">${esc(d[reasonKey]||d.impact_summary||'')}</div>
    </div>`).join('');
}

function groupCard(key, icon, label, data, reasonKey) {
  const bk = data.breakdown || [];
  const tot = bk.reduce((a,b)=>a+b.count,0)||1;
  const m = {}; bk.forEach(b=>m[b.impact]=b.count);
  const helps=m.helps||0, hurts=m.hurts||0;
  const verdict = helps > hurts ? '<span class="c-green">More helps than hurts</span>'
                : hurts > helps ? '<span class="c-red">More hurts than helps</span>'
                : '<span class="c-yellow">Balanced</span>';
  return `
  <div class="group-card">
    <div class="group-title">${icon} ${label}</div>
    ${impactBar(bk)}
    <div style="font-size:.78rem;margin-top:.4rem">${verdict} across ${tot} analysed divisions</div>
  </div>`;
}

async function load() {
  try {
    const r = await fetch('/api/sentiment/overview');
    if (!r.ok) throw new Error('API ' + r.status);
    const d = await r.json();

    const groups = [
      { key:'working_class',    icon:'👷', label:'Working Class', rk:'working_class_reason' },
      { key:'business',         icon:'🏢', label:'Business',      rk:'business_reason' },
      { key:'women_children',   icon:'👨‍👩‍👧', label:'Women & Children', rk:'women_children_reason' },
    ];

    // Top strip totals
    let totalHelps=0, totalHurts=0, totalMixed=0, totalNeutral=0, totalDivs=0;
    groups.forEach(g => {
      const bk = (d[g.key]||{}).breakdown||[];
      bk.forEach(b => {
        if(b.impact==='helps')   totalHelps   += b.count;
        if(b.impact==='hurts')   totalHurts   += b.count;
        if(b.impact==='mixed')   totalMixed   += b.count;
        if(b.impact==='neutral') totalNeutral += b.count;
        totalDivs = Math.max(totalDivs, bk.reduce((a,x)=>a+x.count,0));
      });
    });

    // Build tab panels for each group
    const tabBtns = groups.map((g,i) =>
      `<button class="tab-btn${i===0?' active':''}" onclick="switchTab('${g.key}')">${g.icon} ${g.label}</button>`
    ).join('');

    const tabPanels = groups.map((g,i) => {
      const gd = d[g.key] || {};
      return `<div class="tab-panel${i===0?' active':''}" id="tab-${g.key}">
        <div class="group-card" style="margin-bottom:1rem">
          ${impactBar(gd.breakdown||[])}
        </div>
        <div class="two-col">
          <div class="feed-col harm">
            <h3>Recently hurt ${g.label.toLowerCase()}</h3>
            ${feedItems(gd.recent_harmful, g.rk)}
          </div>
          <div class="feed-col protect">
            <h3>Recently helped ${g.label.toLowerCase()}</h3>
            ${feedItems(gd.recent_protective, g.rk)}
          </div>
        </div>
      </div>`;
    }).join('');

    document.getElementById('root').innerHTML = `
      <div class="strip">
        <div class="strip-box"><div class="strip-num">${totalDivs}</div><div class="strip-lbl">Divisions analysed</div></div>
        <div class="strip-box"><div class="strip-num c-green">${totalHelps}</div><div class="strip-lbl">Helps verdicts</div></div>
        <div class="strip-box"><div class="strip-num c-red">${totalHurts}</div><div class="strip-lbl">Hurts verdicts</div></div>
        <div class="strip-box"><div class="strip-num c-yellow">${totalMixed}</div><div class="strip-lbl">Mixed verdicts</div></div>
        <div class="strip-box"><div class="strip-num">${totalNeutral}</div><div class="strip-lbl">Neutral verdicts</div></div>
      </div>

      <h2>At a glance — which way do votes cut?</h2>
      <div class="groups">
        ${groups.map(g => groupCard(g.key, g.icon, g.label, d[g.key]||{}, g.rk)).join('')}
      </div>

      <h2>Dive into a group</h2>
      <div class="tabs">${tabBtns}</div>
      ${tabPanels}
    `;
  } catch(e) {
    document.getElementById('root').innerHTML =
      '<div class="loading">Failed to load: ' + esc(e.message) + '</div>';
  }
}

function switchTab(key) {
  document.querySelectorAll('.tab-btn').forEach(b =>
    b.classList.toggle('active', b.textContent.includes(key.replace('_',' '))));
  document.querySelectorAll('.tab-panel').forEach(p =>
    p.classList.toggle('active', p.id === 'tab-' + key));
}

load();
</script>
</body>
</html>""")


@app.get("/latest", response_class=HTMLResponse, include_in_schema=False)
def latest_page():
    return HTMLResponse("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Latest Votes — Reform UK &amp; Restore Britain</title>
  <meta name="description" content="The most recent parliamentary votes involving Reform UK and Restore Britain MPs, with AI analysis of how each vote affects ordinary people.">
  <meta property="og:title" content="Latest Reform UK Votes">
  <meta property="og:description" content="Most recent parliamentary divisions involving Reform UK and Restore Britain MPs, with AI impact analysis.">
  <meta property="og:url" content="https://reform.what-security.co.uk/latest">
  <meta name="twitter:card" content="summary">
  <link rel="canonical" href="https://reform.what-security.co.uk/latest">
  <style>
    :root { --bg:#0f1117; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8;
            --purple:#4f46e5; --green:#166534; --red:#450a0a; }
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg);
           color: var(--text); min-height: 100vh; }
    a { color: #60a5fa; text-decoration: none; }
    a:hover { text-decoration: underline; }

    header { background: linear-gradient(135deg, #1e1b4b, #312e81); padding: 1.25rem 1.5rem;
             border-bottom: 1px solid #4338ca; display: flex; align-items: center;
             gap: 1rem; flex-wrap: wrap; }
    header h1 { font-size: 1.1rem; font-weight: 700; color: #fff; flex: 1; }
    .nav-links { display: flex; gap: .6rem; flex-wrap: wrap; }
    .nav-link { font-size: .8rem; color: #a5b4fc; padding: .25rem .6rem;
                border: 1px solid #4338ca; border-radius: .3rem; }
    .nav-link:hover { background: #312e81; text-decoration: none; }

    main { max-width: 820px; margin: 0 auto; padding: 1.5rem 1.25rem; }

    .meta-bar { display: flex; align-items: center; justify-content: space-between;
                margin-bottom: 1.25rem; flex-wrap: wrap; gap: .5rem; }
    .meta-bar span { font-size: .8rem; color: var(--muted); }
    .refresh-btn { font-size: .78rem; color: #60a5fa; cursor: pointer; background: none;
                   border: 1px solid #334155; border-radius: .3rem; padding: .2rem .55rem; }
    .refresh-btn:hover { background: var(--card); }

    .feed { display: flex; flex-direction: column; gap: 1.25rem; }

    .item { background: var(--card); border: 1px solid var(--border); border-radius: .6rem;
            padding: 1.1rem 1.25rem; }
    .item-head { display: flex; align-items: flex-start; gap: .6rem; flex-wrap: wrap;
                 margin-bottom: .55rem; }
    .date { font-size: .72rem; color: var(--muted); white-space: nowrap; padding-top: .1rem; }
    .result { font-size: .68rem; font-weight: 700; padding: .15rem .45rem; border-radius: .25rem;
              white-space: nowrap; }
    .passed { background: #14532d; color: #86efac; }
    .failed { background: #450a0a; color: #fca5a5; }
    .item-title { font-size: 1rem; font-weight: 600; line-height: 1.3; flex: 1; min-width: 0; }
    .bill-tag { font-size: .68rem; padding: .1rem .4rem; background: #1e1b4b; color: #a5b4fc;
                border-radius: .25rem; white-space: nowrap; }

    .chips { display: flex; gap: .3rem; flex-wrap: wrap; margin: .45rem 0; }
    .ic { font-size: .68rem; font-weight: 600; padding: .1rem .4rem; border-radius: 9999px; }
    .ic-helps  { background: #14532d; color: #86efac; }
    .ic-hurts  { background: #450a0a; color: #fca5a5; }
    .ic-mixed  { background: #451a03; color: #fde68a; }

    .explanation { font-size: .88rem; color: var(--text); line-height: 1.6; margin: .5rem 0; }
    .summary { font-size: .82rem; color: #a5b4fc; line-height: 1.5; font-style: italic;
               margin: .4rem 0 .7rem; }
    .summary::before { content: "💡 "; }

    .votes-row { display: flex; flex-wrap: wrap; gap: .3rem; margin-top: .6rem; }
    .mp-tag { font-size: .72rem; padding: .15rem .45rem; border-radius: .25rem;
              display: inline-flex; align-items: center; gap: .2rem; }
    .mp-aye { background: #14532d; color: #86efac; }
    .mp-no  { background: #450a0a; color: #fca5a5; }
    .mp-abs { background: #1e293b; color: var(--muted); }
    .vote-tally { font-size: .75rem; color: var(--muted); margin-bottom: .3rem; }

    .item-footer { margin-top: .7rem; padding-top: .6rem; border-top: 1px solid var(--border);
                   display: flex; gap: .8rem; flex-wrap: wrap; }
    .ext-link { font-size: .75rem; color: #60a5fa; }

    .loading { text-align: center; padding: 3rem; color: var(--muted); }
    .empty   { text-align: center; padding: 3rem; color: var(--muted); }

    @media (max-width: 500px) {
      .item { padding: .85rem 1rem; }
      .item-title { font-size: .92rem; }
    }
  </style>
</head>
<body>

<header>
  <h1>🕐 Latest Parliamentary Votes</h1>
  <nav class="nav-links">
    <a class="nav-link" href="/">Home</a>
    <a class="nav-link" href="/votes">All Votes</a>
    <a class="nav-link" href="/mps">MPs</a>
  </nav>
</header>

<main>
  <div class="meta-bar">
    <span id="meta-text">Loading…</span>
    <button class="refresh-btn" onclick="load()">↻ Refresh</button>
  </div>
  <div class="feed" id="feed"><div class="loading">Loading latest divisions…</div></div>
</main>

<script>
function esc(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function chips(d) {
  const domains = [
    ['working_class_impact','👷','Working class'],
    ['business_impact','🏢','Business'],
    ['women_children_impact','👨‍👩‍👧','Women & children'],
  ];
  return domains
    .filter(([k]) => d[k] && d[k] !== 'neutral')
    .map(([k,icon,label]) =>
      `<span class="ic ic-${d[k]}" title="${label}: ${d[k]}">${icon} ${d[k]}</span>`)
    .join('');
}

async function load() {
  document.getElementById('meta-text').textContent = 'Loading…';
  try {
    const r = await fetch('/api/divisions/latest?limit=30');
    if (!r.ok) throw new Error('API error ' + r.status);
    const divs = await r.json();
    render(divs);
    document.getElementById('meta-text').textContent =
      `${divs.length} most recent divisions · updated ${new Date().toLocaleTimeString()}`;
  } catch(e) {
    document.getElementById('feed').innerHTML =
      `<div class="empty">⚠️ Could not load data: ${esc(e.message)}</div>`;
    document.getElementById('meta-text').textContent = 'Failed to load';
  }
}

function render(divs) {
  if (!divs.length) {
    document.getElementById('feed').innerHTML = '<div class="empty">No divisions found.</div>';
    return;
  }
  document.getElementById('feed').innerHTML = divs.map(d => {
    const result = d.aye_count > d.no_count;
    const billTag = d.bill_short_title
      ? `<span class="bill-tag">📄 ${esc(d.bill_short_title)}</span>` : '';
    const c = chips(d);
    const divisionUrl = `https://votes.parliament.uk/Votes/Commons/Division/${d.division_id}`;
    const billUrl = d.bill_url || (d.bill && d.bill.parliament_url) || '';

    // MP vote tags
    const votes = (d.mp_votes || []);
    const ayeVotes = votes.filter(v => v.voted_aye);
    const noVotes  = votes.filter(v => v.voted_no);
    const tallyStr = `Reform/Restore: ${ayeVotes.length} Aye · ${noVotes.length} No`;
    const mpTags = votes.map(v => {
      const lbl = v.voted_aye ? 'Aye' : v.voted_no ? 'No' : 'Abstain';
      const cls = v.voted_aye ? 'mp-aye' : v.voted_no ? 'mp-no' : 'mp-abs';
      const url = v.parliament_url || `https://members.parliament.uk/member/${v.member_id}`;
      return `<a class="mp-tag ${cls}" href="${url}" target="_blank" rel="noopener" title="${esc(v.constituency)}">${esc(v.name)} ${lbl}</a>`;
    }).join('');

    return `<div class="item">
      <div class="item-head">
        <span class="date">${d.date || ''}</span>
        <span class="result ${result ? 'passed' : 'failed'}">${result ? 'PASSED' : 'FAILED'}</span>
        ${billTag}
      </div>
      <div class="item-title">${esc(d.title)}</div>
      ${c ? `<div class="chips">${c}</div>` : ''}
      ${d.plain_explanation ? `<p class="explanation">${esc(d.plain_explanation)}</p>` : ''}
      ${d.impact_summary ? `<p class="summary">${esc(d.impact_summary)}</p>` : ''}
      ${votes.length ? `<div class="vote-tally">${tallyStr}</div><div class="votes-row">${mpTags}</div>` : ''}
      <div class="item-footer">
        <a class="ext-link" href="${divisionUrl}" target="_blank" rel="noopener">🗳️ Full vote record ↗</a>
        ${billUrl ? `<a class="ext-link" href="${billUrl}" target="_blank" rel="noopener">📋 View bill ↗</a>` : ''}
      </div>
    </div>`;
  }).join('');
}

load();
// Auto-refresh every 10 minutes
setInterval(load, 600000);
</script>
</body>
</html>""")


@app.get("/api/divisions/latest", summary="Most recent divisions with MP votes", tags=["Divisions"])
def latest_divisions(
    limit: int = Query(20, ge=1, le=100),
):
    with get_db() as conn:
        divs = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.working_class_reason,
                   d.business_impact,   d.business_reason, d.public_impact, d.impact_summary,
                   d.analyzed,
                   b.bill_id, b.short_title AS bill_short_title,
                   b.long_title AS bill_long_title, b.current_stage AS bill_stage,
                   b.is_act, b.is_defeated
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            ORDER BY d.date DESC, d.division_id DESC
            LIMIT ?
        """, (limit,)).fetchall()

        result = []
        for div in divs:
            d = _enrich_division(dict(div))
            votes = conn.execute("""
                SELECT m.member_id, m.name, m.party, m.constituency,
                       v.voted_aye, v.voted_no, v.was_teller
                FROM mp_votes v JOIN mps m USING(member_id)
                WHERE v.division_id = ?
                ORDER BY m.party, m.name
            """, (d["division_id"],)).fetchall()
            d["mp_votes"] = [_enrich_mp(dict(v)) for v in votes]
            result.append(d)
    return result


@app.get("/api/divisions/{division_id}", summary="Full division detail with MP votes", tags=["Divisions"])
def get_division(division_id: int):
    with get_db() as conn:
        div = _row(conn.execute("SELECT * FROM divisions WHERE division_id = ?", (division_id,)).fetchone())
        if not div:
            raise HTTPException(404, "Division not found")

        # Attach linked bill
        bill = _row(conn.execute("""
            SELECT b.* FROM bills b
            JOIN division_bills db ON db.bill_id = b.bill_id
            WHERE db.division_id = ?
        """, (division_id,)).fetchone())
        if bill:
            bill["parliament_url"] = _bill_url(bill["bill_id"])
        div["bill"] = bill or None

        div["mp_votes"] = [_enrich_mp(dict(v)) for v in conn.execute("""
            SELECT m.member_id, m.name, m.party, m.constituency,
                   v.voted_aye, v.voted_no, v.was_teller,
                   CASE WHEN d.aye_count > d.no_count THEN 1 ELSE 0 END AS division_passed,
                   v.voted_aye + v.voted_no AS voted
            FROM mp_votes v JOIN mps m USING(member_id)
            CROSS JOIN (SELECT aye_count, no_count FROM divisions WHERE division_id = ?) d
            WHERE v.division_id = ?
            ORDER BY m.party, m.name
        """, (division_id, division_id)).fetchall()]
        _enrich_division(div)

        # Per-impact "did this division hurt people" verdicts for the MP list:
        # sided_with_impact = whether the AYE side matches the side that HELPS people.
        # The AYE side helps people when the division's impact is "helps" — so an MP
        # voting Aye on a "hurts" division voted to hurt; voting No voted to protect.
        impacts = {
            k: div.get(k)
            for k in ("working_class_impact", "business_impact", "women_children_impact")
            if div.get(k)
        }
        div["impact_sides"] = {
            k: ("aye" if v == "helps" else "no" if v == "hurts" else None)
            for k, v in impacts.items()
        }

        # Financial interest flags (populated by interests.py)
        div["interest_flags"] = [dict(f) for f in conn.execute("""
            SELECT f.member_id, f.category, f.match_reason
            FROM division_interest_flags f
            WHERE f.division_id = ?
        """, (division_id,)).fetchall()]

    return div


# ---------------------------------------------------------------------------
# Bills
# ---------------------------------------------------------------------------

@app.get("/api/bills", summary="List bills voted on by tracked MPs", tags=["Bills"])
def list_bills(
    q:     str | None = Query(None, description="Search bill title"),
    is_act: bool | None = Query(None, description="Filter to Acts only"),
    skip:  int = Query(0,  ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    filters, params = [], []
    if q:
        filters.append("(b.short_title LIKE ? OR b.long_title LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    if is_act is not None:
        filters.append("b.is_act = ?"); params.append(1 if is_act else 0)

    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    with get_db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM bills b {where}", params).fetchone()[0]
        rows  = conn.execute(f"""
            SELECT b.*,
                   COUNT(DISTINCT db.division_id) AS division_count
            FROM bills b
            LEFT JOIN division_bills db ON db.bill_id = b.bill_id
            {where}
            GROUP BY b.bill_id
            ORDER BY b.last_update DESC, b.bill_id DESC
            LIMIT ? OFFSET ?
        """, params + [limit, skip]).fetchall()
    bills_out = []
    for b in _rows(rows):
        b["parliament_url"] = _bill_url(b["bill_id"])
        bills_out.append(b)
    return {"total": total, "skip": skip, "limit": limit, "bills": bills_out}


@app.get("/api/bills/{bill_id}", summary="Bill detail with all linked divisions", tags=["Bills"])
def get_bill(bill_id: int):
    with get_db() as conn:
        bill = _row(conn.execute("SELECT * FROM bills WHERE bill_id = ?", (bill_id,)).fetchone())
        if not bill:
            raise HTTPException(404, "Bill not found")
        bill["parliament_url"] = _bill_url(bill_id)

        divs = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.business_impact,
                   d.impact_summary, d.analyzed
            FROM divisions d
            JOIN division_bills db ON db.division_id = d.division_id
            WHERE db.bill_id = ?
            ORDER BY d.date DESC
        """, (bill_id,)).fetchall()

        result = []
        for div in divs:
            d = _enrich_division(dict(div))
            d["mp_votes"] = [_enrich_mp(dict(v)) for v in conn.execute("""
                SELECT m.member_id, m.name, m.party, v.voted_aye, v.voted_no
                FROM mp_votes v JOIN mps m USING(member_id)
                WHERE v.division_id = ?
                ORDER BY m.name
            """, (d["division_id"],)).fetchall()]
            result.append(d)

        bill["divisions"] = result
    return bill


@app.post("/api/bills/sync", summary="Sync bill data from Parliament Bills API", tags=["Bills"])
def sync_bills_endpoint():
    from bills import sync_bills
    try:
        n = sync_bills(verbose=False)
        return {"status": "ok", "linked": n}
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

@app.get("/api/search", summary="Search divisions and bills", tags=["Search"])
def search(
    q:     str = Query(..., min_length=2),
    limit: int = Query(20, ge=1, le=100),
):
    with get_db() as conn:
        divs = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.business_impact,
                   d.impact_summary, d.analyzed,
                   b.bill_id, b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.title LIKE ? OR d.plain_explanation LIKE ?
               OR d.public_impact LIKE ? OR d.impact_summary LIKE ?
            ORDER BY d.date DESC
            LIMIT ?
        """, [f"%{q}%"] * 4 + [limit]).fetchall()

        bills = conn.execute("""
            SELECT b.bill_id, b.short_title, b.long_title, b.current_stage,
                   b.is_act, b.is_defeated,
                   COUNT(DISTINCT db.division_id) AS division_count
            FROM bills b
            LEFT JOIN division_bills db ON db.bill_id = b.bill_id
            WHERE b.short_title LIKE ? OR b.long_title LIKE ?
            GROUP BY b.bill_id
            ORDER BY b.last_update DESC
            LIMIT ?
        """, [f"%{q}%", f"%{q}%", max(5, limit // 4)]).fetchall()

    return {"query": q, "divisions": _rows(divs), "bills": _rows(bills)}


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

@app.get("/api/stats", summary="Overall stats", tags=["Stats"])
def stats():
    with get_db() as conn:
        totals = {
            "mps":                conn.execute("SELECT COUNT(*) FROM mps").fetchone()[0],
            "divisions":          conn.execute("SELECT COUNT(*) FROM divisions").fetchone()[0],
            "votes_recorded":     conn.execute("SELECT COUNT(*) FROM mp_votes").fetchone()[0],
            "divisions_analysed": conn.execute("SELECT COUNT(*) FROM divisions WHERE analyzed=1").fetchone()[0],
            "bills_linked":       conn.execute("SELECT COUNT(*) FROM bills").fetchone()[0],
        }
        return {
            "totals": totals,
            "by_party": _rows(conn.execute("""
                SELECT m.party, COUNT(DISTINCT v.member_id) AS mps,
                       COUNT(*) AS total_votes, SUM(v.voted_aye) AS ayes, SUM(v.voted_no) AS noes
                FROM mp_votes v JOIN mps m USING(member_id) GROUP BY m.party
            """).fetchall()),
            "working_class_impact": _rows(conn.execute("""
                SELECT working_class_impact, COUNT(*) AS count FROM divisions
                WHERE analyzed=1 GROUP BY working_class_impact ORDER BY count DESC
            """).fetchall()),
            "business_impact": _rows(conn.execute("""
                SELECT business_impact, COUNT(*) AS count FROM divisions
                WHERE analyzed=1 GROUP BY business_impact ORDER BY count DESC
            """).fetchall()),
            "most_voted_divisions": _rows(conn.execute("""
                SELECT d.division_id, d.date, d.title, d.impact_summary, COUNT(*) AS reform_votes
                FROM mp_votes v JOIN divisions d USING(division_id)
                GROUP BY d.division_id ORDER BY reform_votes DESC LIMIT 10
            """).fetchall()),
        }


# ---------------------------------------------------------------------------
# Re-analyse a single division
# ---------------------------------------------------------------------------

@app.post("/api/divisions/{division_id}/analyse", summary="Re-run LLM analysis on a division", tags=["Divisions"])
def reanalyse_division(division_id: int):
    from llm import analyse_division as llm_analyse
    with get_db() as conn:
        div = _row(conn.execute("SELECT * FROM divisions WHERE division_id = ?", (division_id,)).fetchone())
    if not div:
        raise HTTPException(404, "Division not found")
    try:
        result = llm_analyse(div["title"], div["date"] or "", div["aye_count"] or 0, div["no_count"] or 0)
        with get_db() as conn:
            conn.execute("""
                UPDATE divisions SET plain_explanation=:plain_explanation,
                    working_class_impact=:working_class_impact, working_class_reason=:working_class_reason,
                    business_impact=:business_impact, business_reason=:business_reason,
                    public_impact=:public_impact, impact_summary=:impact_summary, analyzed=1
                WHERE division_id=:did
            """, {**result, "did": division_id})
        return {"status": "ok", **result}
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ---------------------------------------------------------------------------
# Per-MP recent votes
# ---------------------------------------------------------------------------

@app.get("/api/mps/{member_id}/recent", summary="10 most recent votes for an MP", tags=["MPs"])
def get_mp_recent(member_id: int, limit: int = Query(10, ge=1, le=50)):
    with get_db() as conn:
        mp = conn.execute("SELECT * FROM mps WHERE member_id = ?", (member_id,)).fetchone()
        if not mp:
            raise HTTPException(404, "MP not found")
        rows = conn.execute("""
            SELECT v.voted_aye, v.voted_no, v.was_teller,
                   d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.business_impact,
                   d.impact_summary, d.analyzed,
                   b.bill_id, b.short_title AS bill_short_title, b.current_stage AS bill_stage
            FROM mp_votes v
            JOIN divisions d USING(division_id)
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE v.member_id = ?
            ORDER BY d.date DESC, d.division_id DESC
            LIMIT ?
        """, (member_id, limit)).fetchall()
    return {"mp": dict(mp), "recent_votes": _rows(rows)}


@app.get("/api/mps/all/recent", summary="Most recent N votes for every MP", tags=["MPs"])
def all_mps_recent(limit: int = Query(10, ge=1, le=50)):
    with get_db() as conn:
        mps = conn.execute("SELECT * FROM mps ORDER BY party, name").fetchall()
        result = []
        for mp in mps:
            mid = mp["member_id"]
            rows = conn.execute("""
                SELECT v.voted_aye, v.voted_no,
                       d.division_id, d.date, d.title, d.aye_count, d.no_count,
                       d.plain_explanation, d.working_class_impact, d.business_impact,
                       d.impact_summary, d.analyzed,
                       b.short_title AS bill_short_title
                FROM mp_votes v
                JOIN divisions d USING(division_id)
                LEFT JOIN division_bills db ON db.division_id = d.division_id
                LEFT JOIN bills b ON b.bill_id = db.bill_id
                WHERE v.member_id = ?
                ORDER BY d.date DESC, d.division_id DESC
                LIMIT ?
            """, (mid, limit)).fetchall()
            result.append({
                "member_id":    mid,
                "name":         mp["name"],
                "party":        mp["party"],
                "constituency": mp["constituency"],
                "recent_votes": _rows(rows),
            })
    return result


# ---------------------------------------------------------------------------
# Sentiment / impact endpoints
# ---------------------------------------------------------------------------

@app.get("/api/sentiment/working-class", summary="Divisions by working class impact", tags=["Sentiment"])
def working_class_sentiment(
    impact: str = Query(..., description="helps | hurts | neutral | mixed"),
    skip:   int = Query(0, ge=0),
    limit:  int = Query(50, ge=1, le=200),
):
    valid = {"helps", "hurts", "neutral", "mixed"}
    if impact not in valid:
        raise HTTPException(400, f"impact must be one of: {', '.join(sorted(valid))}")

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM divisions WHERE working_class_impact = ?", (impact,)
        ).fetchone()[0]
        rows = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.working_class_impact, d.working_class_reason,
                   d.business_impact, d.impact_summary,
                   b.bill_id, b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.working_class_impact = ?
            ORDER BY d.date DESC
            LIMIT ? OFFSET ?
        """, (impact, limit, skip)).fetchall()

        # Attach MP votes for each division
        result = []
        for row in rows:
            d = dict(row)
            d["mp_votes"] = _rows(conn.execute("""
                SELECT m.name, m.party, v.voted_aye, v.voted_no
                FROM mp_votes v JOIN mps m USING(member_id)
                WHERE v.division_id = ?
                ORDER BY m.name
            """, (d["division_id"],)).fetchall())
            result.append(d)

    return {
        "impact": impact,
        "label": {
            "helps":   "Pro working class",
            "hurts":   "Anti working class",
            "neutral": "Neutral for working class",
            "mixed":   "Mixed for working class",
        }[impact],
        "total": total, "skip": skip, "limit": limit,
        "divisions": result,
    }


@app.get("/api/sentiment/business", summary="Divisions by business impact", tags=["Sentiment"])
def business_sentiment(
    impact: str = Query(..., description="helps | hurts | neutral | mixed"),
    skip:   int = Query(0, ge=0),
    limit:  int = Query(50, ge=1, le=200),
):
    valid = {"helps", "hurts", "neutral", "mixed"}
    if impact not in valid:
        raise HTTPException(400, f"impact must be one of: {', '.join(sorted(valid))}")

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM divisions WHERE business_impact = ?", (impact,)
        ).fetchone()[0]
        rows = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.business_impact, d.business_reason,
                   d.working_class_impact, d.impact_summary,
                   b.bill_id, b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.business_impact = ?
            ORDER BY d.date DESC
            LIMIT ? OFFSET ?
        """, (impact, limit, skip)).fetchall()

        result = []
        for row in rows:
            d = dict(row)
            d["mp_votes"] = _rows(conn.execute("""
                SELECT m.name, m.party, v.voted_aye, v.voted_no
                FROM mp_votes v JOIN mps m USING(member_id)
                WHERE v.division_id = ?
                ORDER BY m.name
            """, (d["division_id"],)).fetchall())
            result.append(d)

    return {
        "impact": impact,
        "label": {
            "helps":   "Pro business",
            "hurts":   "Anti business",
            "neutral": "Neutral for business",
            "mixed":   "Mixed for business",
        }[impact],
        "total": total, "skip": skip, "limit": limit,
        "divisions": result,
    }


@app.get("/api/sentiment/women-children", summary="Divisions by women and children impact", tags=["Sentiment"])
def women_children_sentiment(
    impact: str = Query(..., description="helps | hurts | neutral | mixed"),
    skip:   int = Query(0, ge=0),
    limit:  int = Query(50, ge=1, le=200),
):
    valid = {"helps", "hurts", "neutral", "mixed"}
    if impact not in valid:
        raise HTTPException(400, f"impact must be one of: {', '.join(sorted(valid))}")

    with get_db() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM divisions WHERE women_children_impact = ?", (impact,)
        ).fetchone()[0]
        rows = conn.execute("""
            SELECT d.division_id, d.date, d.title, d.aye_count, d.no_count,
                   d.plain_explanation, d.women_children_impact, d.women_children_reason,
                   d.working_class_impact, d.business_impact, d.impact_summary,
                   b.bill_id, b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.women_children_impact = ?
            ORDER BY d.date DESC
            LIMIT ? OFFSET ?
        """, (impact, limit, skip)).fetchall()

        result = []
        for row in rows:
            d = dict(row)
            d["mp_votes"] = _rows(conn.execute("""
                SELECT m.name, m.party, v.voted_aye, v.voted_no
                FROM mp_votes v JOIN mps m USING(member_id)
                WHERE v.division_id = ?
                ORDER BY m.name
            """, (d["division_id"],)).fetchall())
            result.append(d)

    return {
        "impact": impact,
        "label": {
            "helps":   "Protects / benefits women and children",
            "hurts":   "Harms / fails to protect women and children",
            "neutral": "Neutral for women and children",
            "mixed":   "Mixed for women and children",
        }[impact],
        "total": total, "skip": skip, "limit": limit,
        "divisions": result,
    }


@app.get("/api/sentiment/overview", summary="Cross-impact summary (working class vs business)", tags=["Sentiment"])
def sentiment_overview():
    with get_db() as conn:
        wc = _rows(conn.execute("""
            SELECT working_class_impact AS impact, COUNT(*) AS count
            FROM divisions WHERE analyzed = 1
            GROUP BY working_class_impact ORDER BY count DESC
        """).fetchall())
        biz = _rows(conn.execute("""
            SELECT business_impact AS impact, COUNT(*) AS count
            FROM divisions WHERE analyzed = 1
            GROUP BY business_impact ORDER BY count DESC
        """).fetchall())

        # Most harmful to working class
        wc_worst = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.working_class_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.working_class_impact = 'hurts'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

        # Most beneficial to working class
        wc_best = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.working_class_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.working_class_impact = 'helps'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

        # Most pro-business
        biz_best = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.business_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.business_impact = 'helps'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

        # Most anti-business
        biz_worst = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.business_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.business_impact = 'hurts'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

        wc_breakdown = _rows(conn.execute("""
            SELECT women_children_impact AS impact, COUNT(*) AS count
            FROM divisions WHERE analyzed = 1 AND women_children_impact IS NOT NULL
            GROUP BY women_children_impact ORDER BY count DESC
        """).fetchall())

        wc_harm = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.women_children_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.women_children_impact = 'hurts'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

        wc_protect = _rows(conn.execute("""
            SELECT d.division_id, d.date, d.title, d.women_children_reason, d.impact_summary,
                   b.short_title AS bill_short_title
            FROM divisions d
            LEFT JOIN division_bills db ON db.division_id = d.division_id
            LEFT JOIN bills b ON b.bill_id = db.bill_id
            WHERE d.women_children_impact = 'helps'
            ORDER BY d.date DESC LIMIT 5
        """).fetchall())

    return {
        "working_class":   {"breakdown": wc,           "recent_harmful":    wc_worst,   "recent_beneficial": wc_best},
        "business":        {"breakdown": biz,           "recent_pro":        biz_best,   "recent_anti":       biz_worst},
        "women_children":  {"breakdown": wc_breakdown,  "recent_harmful":    wc_harm,    "recent_protective": wc_protect},
    }


# ---------------------------------------------------------------------------
# MPs scoreboard (HTML frontend)
# ---------------------------------------------------------------------------

@app.get("/mp/{member_id}", response_class=HTMLResponse, include_in_schema=False)
def mp_profile_page(member_id: int):
    with get_db() as conn:
        mp = conn.execute(
            "SELECT member_id, name, party, constituency FROM mps WHERE member_id = ?",
            (member_id,)
        ).fetchone()
        if not mp:
            return HTMLResponse("<h1>MP not found</h1>", status_code=404)
        interests = conn.execute(
            "SELECT category, description FROM mp_interests WHERE member_id = ? ORDER BY category",
            (member_id,)
        ).fetchall()
        conflict_divs = conn.execute("""
            SELECT d.division_id, d.title, d.date, d.aye_count, d.no_count,
                   d.working_class_impact, d.business_impact, d.women_children_impact,
                   d.impact_summary, v.voted_aye, v.voted_no,
                   f.category AS interest_cat, f.match_reason
            FROM division_interest_flags f
            JOIN divisions d ON d.division_id = f.division_id
            LEFT JOIN mp_votes v ON v.division_id = d.division_id AND v.member_id = ?
            WHERE f.member_id = ?
            ORDER BY d.date DESC
        """, (member_id, member_id)).fetchall()
        # Recent votes with impact
        votes = conn.execute("""
            SELECT d.division_id, d.title, d.date, d.aye_count, d.no_count,
                   d.working_class_impact, d.business_impact, d.women_children_impact,
                   d.impact_summary, d.analyzed,
                   v.voted_aye, v.voted_no,
                   -- for people = voted the right direction
                   CASE WHEN d.analyzed=1 AND (
                        (v.voted_aye=1 AND (d.working_class_impact='helps' OR d.business_impact='helps' OR d.women_children_impact='helps')) OR
                        (v.voted_no=1  AND (d.working_class_impact='hurts' OR d.business_impact='hurts' OR d.women_children_impact='hurts'))
                   ) THEN 1 ELSE 0 END AS voted_for_people,
                   CASE WHEN d.analyzed=1 AND (
                        (v.voted_no=1  AND (d.working_class_impact='helps' OR d.business_impact='helps' OR d.women_children_impact='helps')) OR
                        (v.voted_aye=1 AND (d.working_class_impact='hurts' OR d.business_impact='hurts' OR d.women_children_impact='hurts'))
                   ) THEN 1 ELSE 0 END AS voted_against_people
            FROM mp_votes v
            JOIN divisions d ON d.division_id = v.division_id
            WHERE v.member_id = ?
            ORDER BY d.date DESC LIMIT 100
        """, (member_id,)).fetchall()
        stats = conn.execute("""
            SELECT COUNT(*) total, SUM(voted_for_people) for_p, SUM(voted_against_people) against_p
            FROM (
              SELECT
                CASE WHEN d.analyzed=1 AND (
                     (v.voted_aye=1 AND (d.working_class_impact='helps' OR d.business_impact='helps' OR d.women_children_impact='helps')) OR
                     (v.voted_no=1  AND (d.working_class_impact='hurts' OR d.business_impact='hurts' OR d.women_children_impact='hurts'))
                ) THEN 1 ELSE 0 END AS voted_for_people,
                CASE WHEN d.analyzed=1 AND (
                     (v.voted_no=1  AND (d.working_class_impact='helps' OR d.business_impact='helps' OR d.women_children_impact='helps')) OR
                     (v.voted_aye=1 AND (d.working_class_impact='hurts' OR d.business_impact='hurts' OR d.women_children_impact='hurts'))
                ) THEN 1 ELSE 0 END AS voted_against_people
              FROM mp_votes v JOIN divisions d ON d.division_id=v.division_id
              WHERE v.member_id=?
            )
        """, (member_id,)).fetchone()

    mp = dict(mp)
    interests_by_cat: dict = {}
    for i in interests:
        interests_by_cat.setdefault(i["category"], []).append(i["description"])
    conflicts = [dict(r) for r in conflict_divs]
    votes_list = [dict(r) for r in votes]
    total = stats["total"] or 1
    for_p = stats["for_p"] or 0
    against_p = stats["against_p"] or 0
    net = for_p - against_p

    # Build HTML sections separately to avoid nested f-strings (Python 3.11)
    verdict_cls  = "verdict-for" if net > 0 else "verdict-against" if net < 0 else "verdict-mixed"
    verdict_lbl  = "For People" if net > 0 else "Against People" if net < 0 else "Mixed"
    net_cls      = "net-pos" if net >= 0 else "net-neg"
    net_sign     = "+" if net > 0 else ""
    score_cls    = "net-pos" if net >= 0 else "net-neg"

    conflict_html = '<div class="no-data">No conflict flags found for this MP.</div>'
    if conflicts:
        parts = []
        for c in conflicts:
            vote_lbl = "Aye" if c["voted_aye"] else "No" if c["voted_no"] else "Absent"
            against_flag = ""
            if (c["voted_no"] and c["working_class_impact"] == "helps") or \
               (c["voted_aye"] and c["working_class_impact"] == "hurts"):
                against_flag = '<span style="color:#fde68a">Voted against people\'s interest</span>'
            parts.append(
                '<div class="conflict-box">'
                '<div class="conflict-title">' + (c["title"] or "") + '</div>'
                '<div class="conflict-meta">'
                '<span>' + (c["date"] or "") + '</span>'
                '<span>' + vote_lbl + '</span>'
                '<span>WC: ' + (c["working_class_impact"] or "?") + ' | Biz: ' + (c["business_impact"] or "?") + '</span>'
                + against_flag +
                '</div>'
                '<div class="conflict-interest">Declared interest: ' + (c["interest_cat"] or "") + ' -- ' + (c["match_reason"] or "") + '</div>'
                '</div>'
            )
        conflict_html = "".join(parts)

    vote_html = '<div class="no-data">No votes recorded.</div>'
    if votes_list:
        parts = []
        for v in votes_list:
            badge_cls = "aye" if v["voted_aye"] else "no" if v["voted_no"] else "abs"
            badge_lbl = "AYE" if v["voted_aye"] else "NO" if v["voted_no"] else "ABS"
            impact_pill = ""
            if v.get("voted_for_people"):
                impact_pill = '<span class="impact-pill ip-for">for people</span>'
            elif v.get("voted_against_people"):
                impact_pill = '<span class="impact-pill ip-against">against people</span>'
            summary_line = ""
            if v.get("impact_summary"):
                s = (v["impact_summary"] or "")[:100]
                summary_line = '<div style="font-size:.72rem;color:#94a3b8;margin-top:.15rem">' + s + '...</div>'
            safe_title = (v["impact_summary"] or "").replace('"', "")
            parts.append(
                '<div class="vote-row">'
                '<span class="vote-date">' + (v["date"] or "") + '</span>'
                '<span class="vote-badge ' + badge_cls + '">' + badge_lbl + '</span>'
                + impact_pill +
                '<div class="vote-title">'
                '<a href="/votes" title="' + safe_title + '">' + (v["title"] or "") + '</a>'
                + summary_line +
                '</div>'
                '</div>'
            )
        vote_html = "".join(parts)

    interest_html = '<div class="no-data">No interests on record.</div>'
    total_interests = sum(len(v) for v in interests_by_cat.values())
    if interests_by_cat:
        parts = []
        for cat, descs in interests_by_cat.items():
            parts.append('<div class="interest-cat">' + cat + '</div>')
            for d in descs:
                parts.append('<div class="interest-item">' + d + '</div>')
        interest_html = "".join(parts)

    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{mp["name"]} -- Reform UK Voting Record</title>
  <meta name="description" content="{mp['name']} ({mp['constituency'] or mp['party']}) voting record: {for_p} votes for people, {against_p} against. People score: {net_sign}{net}. See their declared financial interests and conflict flags.">
  <meta property="og:title" content="{mp['name']} -- Reform UK Voting Record">
  <meta property="og:description" content="{mp['name']} has voted against people's interests {against_p} times and for them {for_p} times. People score: {net_sign}{net}. Verdict: {verdict_lbl}.">
  <meta property="og:url" content="https://reform.what-security.co.uk/mp/{mp['member_id']}">
  <meta name="twitter:card" content="summary">
  <meta name="twitter:title" content="{mp['name']} -- Reform UK Voting Record">
  <meta name="twitter:description" content="Verdict: {verdict_lbl}. {against_p} votes against people, {for_p} for them. People score {net_sign}{net}.">
  <link rel="canonical" href="https://reform.what-security.co.uk/mp/{mp['member_id']}">
  <style>
    :root {{ --bg:#0f1117; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; }}
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; }}
    a {{ color: #60a5fa; text-decoration: none; }} a:hover {{ text-decoration: underline; }}
    header {{ background: linear-gradient(135deg, #1e1b4b, #312e81); padding: 1.25rem 1.5rem;
              border-bottom: 1px solid #4338ca; display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; }}
    header h1 {{ font-size: 1.1rem; font-weight: 700; color: #fff; flex: 1; }}
    .nav-links {{ display: flex; gap: .6rem; flex-wrap: wrap; }}
    .nav-link {{ font-size: .8rem; color: #a5b4fc; padding: .25rem .6rem; border: 1px solid #4338ca; border-radius: .3rem; }}
    main {{ max-width: 900px; margin: 0 auto; padding: 1.5rem 1.25rem; }}
    .mp-hero {{ background: var(--card); border: 1px solid var(--border); border-radius: .6rem;
                padding: 1.3rem 1.5rem; margin-bottom: 1.25rem; display: flex; gap: 1.5rem; flex-wrap: wrap; align-items: flex-start; }}
    .mp-name {{ font-size: 1.5rem; font-weight: 800; }}
    .mp-sub {{ color: var(--muted); font-size: .88rem; margin-top: .2rem; }}
    .party-pill {{ display: inline-block; padding: .15rem .6rem; border-radius: 9999px; font-size: .72rem;
                   font-weight: 700; background: #172554; color: #93c5fd; margin-top: .4rem; }}
    .scorecard {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: .6rem; margin-bottom: 1.25rem; }}
    .score-box {{ background: var(--card); border: 1px solid var(--border); border-radius: .5rem; padding: .8rem 1rem; text-align: center; }}
    .score-num {{ font-size: 1.6rem; font-weight: 800; }}
    .score-lbl {{ font-size: .72rem; color: var(--muted); margin-top: .15rem; }}
    .for {{ color: #4ade80; }} .against {{ color: #f87171; }}
    .net-pos {{ color: #4ade80; }} .net-neg {{ color: #f87171; }}
    .verdict-pill {{ font-size: .9rem; font-weight: 700; padding: .2rem .7rem; border-radius: 9999px; }}
    .verdict-for {{ background: #14532d; color: #86efac; }}
    .verdict-against {{ background: #450a0a; color: #fca5a5; }}
    .verdict-mixed {{ background: #451a03; color: #fde68a; }}
    h2 {{ font-size: 1rem; font-weight: 700; margin: 1.25rem 0 .6rem; color: #c7d2fe; border-bottom: 1px solid var(--border); padding-bottom: .4rem; }}
    .interest-cat {{ font-size: .78rem; font-weight: 700; color: #a5b4fc; margin: .6rem 0 .2rem; text-transform: uppercase; }}
    .interest-item {{ font-size: .8rem; color: var(--muted); padding: .3rem .5rem; background: #0f172a;
                      border-left: 2px solid #334155; margin-bottom: .3rem; white-space: pre-wrap; border-radius: 0 .2rem .2rem 0; }}
    .conflict-box {{ background: var(--card); border: 1px solid #7c2d12; border-radius: .5rem; padding: .9rem 1rem; margin-bottom: .6rem; }}
    .conflict-title {{ font-size: .9rem; font-weight: 600; margin-bottom: .3rem; }}
    .conflict-meta {{ font-size: .75rem; color: var(--muted); display: flex; gap: .6rem; flex-wrap: wrap; }}
    .conflict-interest {{ font-size: .75rem; color: #fca5a5; margin-top: .4rem; font-style: italic; }}
    .vote-row {{ display: flex; align-items: flex-start; gap: .6rem; padding: .55rem 0; border-bottom: 1px solid #1e293b; }}
    .vote-badge {{ flex-shrink: 0; font-size: .68rem; font-weight: 700; padding: .15rem .4rem; border-radius: .25rem; white-space: nowrap; }}
    .aye {{ background: #14532d; color: #86efac; }}
    .no  {{ background: #450a0a; color: #fca5a5; }}
    .abs {{ background: #1e293b; color: var(--muted); }}
    .impact-pill {{ flex-shrink: 0; font-size: .65rem; padding: .1rem .35rem; border-radius: 9999px; }}
    .ip-for {{ background: #14532d; color: #86efac; }}
    .ip-against {{ background: #450a0a; color: #fca5a5; }}
    .vote-title {{ font-size: .83rem; color: var(--text); line-height: 1.4; }}
    .vote-date {{ font-size: .72rem; color: var(--muted); flex-shrink: 0; min-width: 5rem; }}
    .no-data {{ text-align: center; padding: 1.5rem; color: var(--muted); font-size: .88rem; }}
    @media (max-width: 500px) {{ .mp-name {{ font-size: 1.2rem; }} }}
  </style>
</head>
<body>
<header>
  <h1>MP Profile</h1>
  <nav class="nav-links">
    <a class="nav-link" href="/">Home</a>
    <a class="nav-link" href="/mps">All MPs</a>
    <a class="nav-link" href="/votes">Votes</a>
  </nav>
</header>
<main>
  <div class="mp-hero">
    <div>
      <div class="mp-name">{mp["name"]}</div>
      <div class="mp-sub">{mp["constituency"] or ""}</div>
      <span class="party-pill">{mp["party"] or "Unknown"}</span>
    </div>
    <div style="flex:1; text-align:right;">
      <span class="verdict-pill {verdict_cls}">{verdict_lbl}</span>
    </div>
  </div>

  <div class="scorecard">
    <div class="score-box"><div class="score-num for">{for_p}</div><div class="score-lbl">Voted for people</div></div>
    <div class="score-box"><div class="score-num against">{against_p}</div><div class="score-lbl">Voted against people</div></div>
    <div class="score-box"><div class="score-num {score_cls}">{net_sign}{net}</div><div class="score-lbl">People score</div></div>
    <div class="score-box"><div class="score-num">{len(conflicts)}</div><div class="score-lbl">Conflict flags</div></div>
    <div class="score-box"><div class="score-num">{total}</div><div class="score-lbl">Divisions voted</div></div>
  </div>

  <h2>Potential Conflicts of Interest ({len(conflicts)})</h2>
  {conflict_html}

  <h2>Recent Votes (last 100)</h2>
  {vote_html}

  <h2>Declared Financial Interests ({len(interests_by_cat)} categories, {total_interests} entries)</h2>
  {interest_html}
</main>
</body>
</html>""")


@app.get("/mps", response_class=HTMLResponse, include_in_schema=False)
def mps_page():
    return HTMLResponse("""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MPs — Voting Record</title>
  <meta name="description" content="Scoreboard of Reform UK and Restore Britain MPs ranked by how often they vote for or against the interests of ordinary people, workers, and families.">
  <meta property="og:title" content="Reform UK MPs — Voting Scoreboard">
  <meta property="og:description" content="Which Reform UK MPs vote for people, and which vote against them? Ranked by people score.">
  <meta property="og:url" content="https://reform.what-security.co.uk/mps">
  <meta name="twitter:card" content="summary">
  <link rel="canonical" href="https://reform.what-security.co.uk/mps">
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    :root { --bg:#0f1117; --surface:#161b27; --border:#1e293b; --text:#e2e8f0; --muted:#94a3b8; --accent:#4f46e5; }
    body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; }
    a { color: #60a5fa; text-decoration: none; }
    a:hover { text-decoration: underline; }
    header { background: linear-gradient(135deg,#1e1b4b,#312e81); padding: 1.4rem 1.5rem;
             border-bottom: 1px solid #4338ca; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: .75rem; }
    header h1 { font-size: 1.25rem; font-weight: 700; color: #fff; }
    header nav a { font-size: .85rem; color: #a5b4fc; margin-left: 1rem; }
    .wrap { max-width: 1200px; margin: 0 auto; padding: 1.5rem; }
    .legend { font-size: .8rem; color: var(--muted); margin-bottom: 1rem; line-height: 1.6; }
    .legend b { color: var(--text); }
    .tbl-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--border); border-radius: .6rem; }
    table { width: 100%; border-collapse: collapse; min-width: 900px; }
    th { padding: .7rem .8rem; text-align: left; font-size: .72rem; text-transform: uppercase;
         letter-spacing: .06em; color: var(--muted); border-bottom: 1px solid var(--border);
         background: #131826; cursor: pointer; user-select: none; white-space: nowrap; }
    th:hover { color: var(--text); }
    td { padding: .65rem .8rem; border-bottom: 1px solid var(--border); font-size: .87rem; vertical-align: middle; }
    tr:last-child td { border-bottom: none; }
    tr:hover td { background: #1b2130; }
    .mp-name { font-weight: 600; }
    .party-badge { display: inline-block; padding: .1rem .55rem; border-radius: 9999px; font-size: .7rem; font-weight: 600; }
    .party-reform  { background: #0e7490; color: #cffafe; }
    .party-restore { background: #7c2d12; color: #fed7aa; }
    .num { text-align: center; font-variant-numeric: tabular-nums; }
    .frac { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .frac .den { color: var(--muted); }
    .bar-cell { min-width: 140px; }
    .mini-bar { height: 8px; border-radius: 4px; background: #1e293b; position: relative; overflow: hidden; }
    .mini-bar .fill { position: absolute; inset: 0; }
    .fill-help { background: linear-gradient(90deg,#16a34a,#22c55e); }
    .fill-hurt { background: linear-gradient(90deg,#dc2626,#f87171); }
    .tag-help { color: #4ade80; font-weight: 600; }
    .tag-hurt { color: #f87171; font-weight: 600; }
    .pct { color: var(--muted); font-size: .78rem; }
    .empty { text-align: center; padding: 3rem; color: var(--muted); }
    .loading { text-align: center; padding: 3rem; color: var(--muted); }
    .verdict { display: inline-block; padding: .15rem .55rem; border-radius: 9999px; font-size: .72rem; font-weight: 700; white-space: nowrap; }
    .verdict-for  { background: #14532d; color: #86efac; }
    .verdict-against { background: #450a0a; color: #fca5a5; }
    .verdict-mixed { background: #451a03; color: #fde68a; }
    .info-box { background: #1e293b; border: 1px solid #334155; border-radius: .5rem;
                padding: .9rem 1.1rem; margin-bottom: 1.1rem; font-size: .83rem; line-height: 1.7; color: #cbd5e1; }
    .info-box strong { color: #e2e8f0; }
    .info-box .ex { margin-top: .4rem; padding-left: .9rem; border-left: 3px solid #4f46e5; font-style: italic; color: #94a3b8; }
  </style>
</head>
<body>
<header>
  <h1>🧑‍⚖️ MP Voting Scoreboard</h1>
  <nav><a href="/">Home</a><a href="/votes">Votes</a><a href="/latest">Latest</a><a href="/docs">API</a></nav>
</header>

<div class="wrap">
  <div class="info-box">
    <strong>How the score works:</strong> Every vote is checked against our AI impact analysis.
    An MP scores a <span class="tag-help">✓ For People</span> point when they <b>vote Yes</b> on a bill that helps workers or families, or <b>vote No</b> on a bill that harms them.
    They score an <span class="tag-hurt">✗ Against People</span> point when they <b>vote No</b> on something that would have helped people, or <b>vote Yes</b> on something that hurts them.
    <div class="ex">Example: A bill to increase the minimum wage is rated "helps working class". An MP who votes <b>No</b> gets scored as <b>Against People</b> — they blocked something that would have helped workers.</div>
  </div>
  <div class="tbl-wrap">
    <div id="loading" class="loading">Loading MP stats…</div>
    <table id="tbl" style="display:none">
      <thead><tr>
        <th data-k="name">MP</th>
        <th data-k="party">Party</th>
        <th data-k="sided_net">Verdict</th>
        <th class="num" data-k="participation_pct">Turnout</th>
        <th class="num" data-k="help_votes" title="Voted Yes on bills that help people, or No on bills that harm them">✓ For People</th>
        <th class="num" data-k="hurt_votes" title="Voted No on bills that help people, or Yes on bills that harm them">✗ Against People</th>
        <th class="bar-cell" data-k="sided_net">People Score</th>
        <th class="num" data-k="total_divisions">Divisions</th>
        <th class="num" data-k="last_vote_date">Last vote</th>
      </tr></thead>
      <tbody id="tbody"></tbody>
    </table>
  </div>
</div>

<script>
let data = [], sortKey = 'sided_net', sortDir = -1;

const partyCls = p => /restore/i.test(p) ? 'party-restore' : 'party-reform';
const partyShort = p => /restore/i.test(p) ? 'Restore' : 'Reform UK';
const fmtDate = s => s ? s.slice(0, 10) : '—';

function render() {
  const rows = [...data].sort((a, b) => {
    const av = a.stats[sKey(a)] ?? '', bv = b.stats[sKey(b)] ?? '';
    if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * sortDir;
    return String(av).localeCompare(String(bv)) * sortDir;
  });
  const tb = document.getElementById('tbody');
  tb.innerHTML = rows.map(m => {
    const s = m.stats;
    const helps = s.help_votes || 0, hurts = s.hurt_votes || 0;
    const net = s.sided_net ?? (helps - hurts);
    const total = helps + hurts;
    const helpPct = total ? Math.round(helps / total * 100) : null;
    const barHtml = total
      ? `<div class="mini-bar"><div class="fill ${net >= 0 ? 'fill-help' : 'fill-hurt'}" style="${net >= 0 ? `left:0;width:${helpPct}%` : `right:0;width:${100 - helpPct}%`}"></div></div>`
      : '<span class="pct">—</span>';
    const netLabel = total ? (net >= 0 ? `<span class="tag-help">+${net}</span>` : `<span class="tag-hurt">−${Math.abs(net)}</span>`) : '—';
    let verdict, verdictCls;
    if (!total) { verdict = 'No data'; verdictCls = ''; }
    else if (net > 0) { verdict = '✓ For People'; verdictCls = 'verdict-for'; }
    else if (net < 0) { verdict = '✗ Against People'; verdictCls = 'verdict-against'; }
    else { verdict = '~ Mixed'; verdictCls = 'verdict-mixed'; }
    return `<tr>
      <td><a class="mp-name" href="/mp/${m.member_id}">${m.name}</a><br><span class="pct">${m.constituency || ''}</span></td>
      <td><span class="party-badge ${partyCls(m.party)}">${partyShort(m.party)}</span></td>
      <td><span class="verdict ${verdictCls}">${verdict}</span></td>
      <td class="num">${s.participation_pct ?? 0}%</td>
      <td class="num tag-help">${helps}</td>
      <td class="num tag-hurt">${hurts}</td>
      <td class="bar-cell">${netLabel} ${barHtml}</td>
      <td class="num frac"><span class="pct">${s.voted_count || 0}/${s.total_divisions || 0}</span></td>
      <td class="frac">${fmtDate(s.last_vote_date)}</td>
    </tr>`;
  }).join('');
}

function sKey() { return sortKey; }

document.querySelectorAll('th[data-k]').forEach(th => {
  th.addEventListener('click', () => {
    const k = th.dataset.k;
    sortDir = (sortKey === k) ? -sortDir : -1;
    sortKey = k;
    const orig = sortKey, dir = sortDir;
    data.sort((a, b) => {
      const av = orig === 'name' || orig === 'party' ? a[orig] : a.stats[orig] ?? '';
      const bv = orig === 'name' || orig === 'party' ? b[orig] : b.stats[orig] ?? '';
      if (typeof av === 'number' && typeof bv === 'number') return (av - bv) * (sortDir = dir);
      return String(av).localeCompare(String(bv)) * dir;
    });
    render();
  });
});

(async () => {
  try {
    const r = await fetch('/api/mps/stats');
    data = await r.json();
    const tbl = document.getElementById('tbl');
    document.getElementById('loading').style.display = 'none';
    tbl.style.display = '';
    render();
  } catch (e) {
    document.getElementById('loading').textContent = '⚠️ Could not load MP stats';
  }
})();
</script>
</body>
</html>""")

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    if not os.path.exists(DB_PATH):
        print(f"WARNING: {DB_PATH} not found — run `python fetch.py` first")
    port = int(os.environ.get("PORT", 8125))
    uvicorn.run("api:app", host="0.0.0.0", port=port, reload=(port == 8125))
