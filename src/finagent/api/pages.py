"""Page routes — HTML pages and changelog."""
import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["pages"])
_UI_DIR = Path(__file__).parent.parent.parent / "ui"
_PAGES_DIR = _UI_DIR / "pages"
_DATA_DIR = _UI_DIR / "data"


@router.get("/", response_class=HTMLResponse)
async def landing():
    f = _PAGES_DIR / "landing.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/waitlist", response_class=HTMLResponse)
async def waitlist():
    f = _PAGES_DIR / "waitlist.html"
    return f.read_text() if f.exists() else "<h1>Waitlist</h1>"

@router.get("/app", response_class=HTMLResponse)
@router.get("/demo", response_class=HTMLResponse)
async def dashboard():
    f = _PAGES_DIR / "app.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/about", response_class=HTMLResponse)
async def about():
    f = _PAGES_DIR / "about.html"
    return f.read_text() if f.exists() else "<h1>About Arth</h1>"

@router.get("/privacy", response_class=HTMLResponse)
async def privacy():
    f = _PAGES_DIR / "privacy.html"
    return f.read_text() if f.exists() else "<h1>Privacy Policy</h1>"

@router.get("/terms", response_class=HTMLResponse)
async def terms():
    f = _PAGES_DIR / "terms.html"
    return f.read_text() if f.exists() else "<h1>Terms of Service</h1>"

@router.get("/disclaimer", response_class=HTMLResponse)
async def disclaimer():
    f = _PAGES_DIR / "disclaimer.html"
    return f.read_text() if f.exists() else "<h1>Disclaimer</h1>"

# --- Careers ---

JOBS = {
    "D58E2810": {
        "listing": "JOB_RESEARCH_INTERN.md",
        "assignment": "JOB_RESEARCH_INTERN_ASSIGNMENT.md",
    },
}


@router.get("/careers", response_class=HTMLResponse)
async def careers():
    f = _UI_DIR / "careers.html"
    return f.read_text() if f.exists() else "<h1>Careers</h1>"


@router.get("/careers/{job_id}", response_class=HTMLResponse)
async def careers_job_detail(job_id: str):
    if job_id not in JOBS:
        return HTMLResponse("<h1>Job not found</h1>", status_code=404)
    f = _UI_DIR / "job-detail.html"
    return f.read_text() if f.exists() else "<h1>Job Details</h1>"


@router.get("/api/careers/{job_id}")
async def careers_job_markdown(job_id: str):
    from fastapi.responses import PlainTextResponse
    if job_id not in JOBS:
        return PlainTextResponse("# Job not found", status_code=404)
    docs_dir = Path(__file__).parent.parent.parent.parent / "docs"
    f = docs_dir / JOBS[job_id]["listing"]
    return PlainTextResponse(f.read_text() if f.exists() else "# Job description not found")


@router.get("/api/careers/{job_id}/assignment")
async def careers_job_assignment(job_id: str):
    from fastapi.responses import PlainTextResponse
    if job_id not in JOBS:
        return PlainTextResponse("# Job not found", status_code=404)
    docs_dir = Path(__file__).parent.parent.parent.parent / "docs"
    listing = docs_dir / JOBS[job_id]["listing"]
    assignment = docs_dir / JOBS[job_id]["assignment"]
    listing_content = listing.read_text() if listing.exists() else ""
    assignment_content = assignment.read_text() if assignment.exists() else ""
    combined = listing_content + "\n\n---\n\n" + assignment_content
    return PlainTextResponse(combined)


@router.get("/help/cas", response_class=HTMLResponse)
async def help_cas():
    f = _PAGES_DIR / "help-cas.html"
    return f.read_text() if f.exists() else "<h1>CAS Help</h1>"

@router.get("/changelog")
async def changelog():
    f = _DATA_DIR / "changelog.json"
    return json.loads(f.read_text()) if f.exists() else []

@router.get("/reddit-tool", response_class=HTMLResponse)
async def reddit_tool():
    f = _PAGES_DIR / "reddit-tool.html"
    return f.read_text() if f.exists() else "<h1>Reddit Tool not found</h1>"

@router.get("/blogs", response_class=HTMLResponse)
@router.get("/blogs/", response_class=HTMLResponse)
async def blog_index():
    articles = json.loads((_DATA_DIR / "blogs.json").read_text()) if (_DATA_DIR / "blogs.json").exists() else {}
    if not articles:
        return HTMLResponse("<h1>No articles yet</h1>")
    cards = "".join(
        f'<a href="/blogs/{slug}" class="group block">'
        f'<div class="overflow-hidden rounded-xl mb-3"><img src="{a["image"]}" class="w-full h-44 object-cover group-hover:scale-105 transition-transform duration-300"></div>'
        f'<span class="text-xs font-semibold text-emerald-600 uppercase tracking-widest">{a["read_time"]}</span>'
        f'<h2 class="text-lg font-bold text-gray-900 mt-1 group-hover:text-emerald-700 transition-colors">{a["title"]}</h2></a>'
        for slug, a in articles.items()
    )
    return HTMLResponse(
        '<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">'
        '<title>Blog — Arth</title>'
        '<link rel="icon" type="image/png" href="/static/img/logo.png">'
        '<link rel="stylesheet" href="/static/css/theme.css">'
        '<script src="https://cdn.tailwindcss.com"></script></head>'
        '<body class="bg-white min-h-screen flex flex-col antialiased">'
        '<script src="/static/js/common-ui.js" data-active="blog"></script>'
        f'<main class="flex-1"><div class="max-w-5xl mx-auto px-6 py-12"><h1 class="text-3xl font-extrabold text-gray-900 mb-2">Blog</h1>'
        f'<p class="text-gray-500 mb-10">Insights on personal finance, investing, and building wealth.</p>'
        f'<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-8">{cards}</div></div></main>'
        '</body></html>'
    )


@router.get("/blogs/{slug}", response_class=HTMLResponse)
async def blog_article(slug: str):
    articles = json.loads((_DATA_DIR / "blogs.json").read_text()) if (_DATA_DIR / "blogs.json").exists() else {}
    article = articles.get(slug)
    if not article:
        return HTMLResponse("<h1>Article not found</h1>", status_code=404)
    tpl = (_PAGES_DIR / "blog-template.html").read_text()
    return tpl.replace("{{TITLE}}", article["title"]).replace("{{IMAGE}}", article["image"]).replace("{{READ_TIME}}", article["read_time"]).replace("{{BODY}}", article["body"])
