"""Page routes — HTML pages and changelog."""
import json
from pathlib import Path

from fastapi import APIRouter, Request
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
    f = _UI_DIR / "pages" / "careers.html"
    return f.read_text() if f.exists() else "<h1>Careers</h1>"


@router.get("/careers/{job_id}", response_class=HTMLResponse)
async def careers_job_detail(job_id: str):
    if job_id not in JOBS:
        return HTMLResponse("<h1>Job not found</h1>", status_code=404)
    f = _UI_DIR / "pages" / "job-detail.html"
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
    f = _PAGES_DIR / "blog-index.html"
    return f.read_text() if f.exists() else HTMLResponse("<h1>Blog</h1>")


@router.get("/api/blogs")
async def blog_api():
    """Return published blog articles as JSON for client-side rendering."""
    f = _DATA_DIR / "blogs.json"
    if not f.exists():
        return {}
    all_articles = json.loads(f.read_text())
    # Only return published articles
    return {
        slug: article for slug, article in all_articles.items()
        if article.get("status") == "published"
    }


@router.get("/blogs/{code}/{slug}", response_class=HTMLResponse)
@router.get("/blogs/{code}", response_class=HTMLResponse)
async def blog_article(request: Request, code: str, slug: str = ""):
    articles = json.loads((_DATA_DIR / "blogs.json").read_text()) if (_DATA_DIR / "blogs.json").exists() else {}
    article = articles.get(code)
    if not article or article.get("status") != "published":
        return HTMLResponse("<h1>Article not found</h1>", status_code=404)
    # Redirect to canonical URL if slug is missing or wrong
    canonical_slug = article.get("slug", "")
    if slug != canonical_slug:
        from fastapi.responses import RedirectResponse
        return RedirectResponse(f"/blogs/{code}/{canonical_slug}", status_code=301)
    # Build base URL from request (works on any domain — beta, prod, localhost)
    base_url = str(request.base_url).rstrip("/")
    # Format published date
    pub_date = ""
    if article.get("published"):
        from datetime import datetime
        dt = datetime.strptime(article["published"], "%Y-%m-%d")
        pub_date = f'<span class="text-gray-400 ml-2">· {dt.strftime("%-d %b %Y")}</span>'
    # OG meta: extract first ~160 chars of text for description
    import re
    og_desc = re.sub(r'<[^>]+>', '', article["body"])[:160].strip() + "..."
    og_image = article["image"]
    # Make image absolute URL for OG tags
    if og_image.startswith("/"):
        og_image = f"{base_url}{og_image}"
    og_url = f"{base_url}/blogs/{code}/{canonical_slug}"
    tpl = (_PAGES_DIR / "blog-template.html").read_text()
    return (tpl
        .replace("{{TITLE}}", article["title"])
        .replace("{{IMAGE}}", article["image"])
        .replace("{{READ_TIME}}", article["read_time"])
        .replace("{{PUBLISHED_DATE}}", pub_date)
        .replace("{{OG_DESCRIPTION}}", og_desc)
        .replace("{{OG_IMAGE}}", og_image)
        .replace("{{OG_URL}}", og_url)
        .replace("{{BODY}}", article["body"])
    )
