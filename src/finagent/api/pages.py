"""Page routes — HTML pages and changelog."""
import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse

router = APIRouter(tags=["pages"])

DOMAIN = "https://askarth.com"
_UI_DIR = Path(__file__).parent.parent.parent / "ui"
_PAGES_DIR = _UI_DIR / "pages"
_DATA_DIR = _UI_DIR / "data"


@router.get("/", response_class=HTMLResponse)
async def landing():
    f = _PAGES_DIR / "landing.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Arth</h1>"

@router.get("/waitlist", response_class=HTMLResponse)
async def waitlist():
    f = _PAGES_DIR / "waitlist.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Waitlist</h1>"

@router.get("/app", response_class=HTMLResponse)
@router.get("/demo", response_class=HTMLResponse)
async def dashboard():
    f = _PAGES_DIR / "app.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Arth</h1>"


@router.get("/app/tax", response_class=HTMLResponse)
async def tax_filing_page():
    f = _PAGES_DIR / "tax.html"
    return f.read_text() if f.exists() else "<h1>Tax Filing</h1>"

@router.get("/tax/test", response_class=HTMLResponse)
async def tax_test_lab():
    """Tax Test Lab — DEV_MODE only page for seeding test data and debugging."""
    f = _PAGES_DIR / "tax-test.html"
    return f.read_text() if f.exists() else "<h1>Tax Test Lab</h1>"

@router.get("/about", response_class=HTMLResponse)
async def about():
    f = _PAGES_DIR / "about.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>About Arth</h1>"

@router.get("/privacy", response_class=HTMLResponse)
async def privacy():
    f = _PAGES_DIR / "privacy.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Privacy Policy</h1>"

@router.get("/terms", response_class=HTMLResponse)
async def terms():
    f = _PAGES_DIR / "terms.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Terms of Service</h1>"

@router.get("/disclaimer", response_class=HTMLResponse)
async def disclaimer():
    f = _PAGES_DIR / "disclaimer.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Disclaimer</h1>"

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
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Careers</h1>"


@router.get("/careers/{job_id}", response_class=HTMLResponse)
async def careers_job_detail(job_id: str):
    if job_id not in JOBS:
        return HTMLResponse("<h1>Job not found</h1>", status_code=404)
    f = _UI_DIR / "pages" / "job-detail.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Job Details</h1>"


@router.get("/api/careers/{job_id}")
async def careers_job_markdown(job_id: str):
    from fastapi.responses import PlainTextResponse
    if job_id not in JOBS:
        return PlainTextResponse("# Job not found", status_code=404)
    docs_dir = Path(__file__).parent.parent.parent.parent / "docs"
    f = docs_dir / JOBS[job_id]["listing"]
    return PlainTextResponse(f.read_text(encoding="utf-8") if f.exists() else "# Job description not found")


@router.get("/api/careers/{job_id}/assignment")
async def careers_job_assignment(job_id: str):
    from fastapi.responses import PlainTextResponse
    if job_id not in JOBS:
        return PlainTextResponse("# Job not found", status_code=404)
    docs_dir = Path(__file__).parent.parent.parent.parent / "docs"
    listing = docs_dir / JOBS[job_id]["listing"]
    assignment = docs_dir / JOBS[job_id]["assignment"]
    listing_content = listing.read_text(encoding="utf-8") if listing.exists() else ""
    assignment_content = assignment.read_text(encoding="utf-8") if assignment.exists() else ""
    combined = listing_content + "\n\n---\n\n" + assignment_content
    return PlainTextResponse(combined)


@router.get("/help/cas", response_class=HTMLResponse)
async def help_cas():
    f = _PAGES_DIR / "help-cas.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>CAS Help</h1>"

@router.get("/changelog")
async def changelog():
    f = _DATA_DIR / "changelog.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

@router.get("/reddit-tool", response_class=HTMLResponse)
async def reddit_tool():
    f = _PAGES_DIR / "reddit-tool.html"
    return f.read_text(encoding="utf-8") if f.exists() else "<h1>Reddit Tool not found</h1>"

@router.get("/blogs", response_class=HTMLResponse)
@router.get("/blogs/", response_class=HTMLResponse)
async def blog_index():
    f = _PAGES_DIR / "blog-index.html"
    return f.read_text(encoding="utf-8") if f.exists() else HTMLResponse("<h1>Blog</h1>")


@router.get("/api/blogs")
async def blog_api():
    """Return published blog articles as JSON, newest first.

    Sources (merged, markdown takes precedence over JSON for same code):
      1. src/ui/data/blogs/*.md  (markdown files)
      2. src/ui/data/blogs.json  (legacy JSON, fallback)
    """
    from finagent.content.parser import load_articles

    all_articles: dict[str, dict] = {}

    # Load from legacy blogs.json
    json_file = _DATA_DIR / "blogs.json"
    if json_file.exists():
        legacy = json.loads(json_file.read_text(encoding="utf-8"))
        for code, article in legacy.items():
            if article.get("status") == "published":
                all_articles[code] = article

    # Load from markdown files (overrides JSON if same code exists)
    blogs_dir = _DATA_DIR / "blogs"
    if blogs_dir.exists():
        md_articles = load_articles(blogs_dir)
        for code, article in md_articles.items():
            all_articles[code] = article

    # Sort by published date descending
    sorted_codes = sorted(
        all_articles.keys(),
        key=lambda c: str(all_articles[c].get("published") or ""),
        reverse=True,
    )
    return {code: all_articles[code] for code in sorted_codes}


@router.get("/blogs/{code}/{slug}", response_class=HTMLResponse)
@router.get("/blogs/{code}", response_class=HTMLResponse)
async def blog_article(request: Request, code: str, slug: str = ""):
    from finagent.content.parser import load_articles

    # Try markdown first
    article = None
    blogs_dir = _DATA_DIR / "blogs"
    if blogs_dir.exists():
        md_file = blogs_dir / f"{code}.md"
        if md_file.exists():
            from finagent.content.parser import parse_article
            article = parse_article(md_file)
            if article and article.get("status") != "published":
                article = None

    # Fallback to blogs.json
    if not article:
        json_file = _DATA_DIR / "blogs.json"
        if json_file.exists():
            articles = json.loads(json_file.read_text(encoding="utf-8"))
            article = articles.get(code)
            if article and article.get("status") != "published":
                article = None

    if not article:
        return HTMLResponse("<h1>Article not found</h1>", status_code=404)

    # Redirect to canonical URL if slug is missing or wrong
    canonical_slug = article.get("slug", "")
    if slug != canonical_slug:
        return RedirectResponse(f"/blogs/{code}/{canonical_slug}", status_code=301)

    # Canonical URL always points to production
    canonical_url = f"https://askarth.com/blogs/{code}/{canonical_slug}"
    # Format published date
    pub_date = ""
    if article.get("published"):
        from datetime import datetime
        dt = datetime.strptime(str(article["published"]), "%Y-%m-%d")
        pub_date = f'<span class="text-gray-400 ml-2">· {dt.day} {dt.strftime("%b %Y")}</span>'
    # Meta description: use explicit field, or extract from body
    import re
    meta_desc = article.get("meta_description", "")
    if not meta_desc:
        meta_desc = re.sub(r'<[^>]+>', '', article["body"])[:160].strip() + "..."
    og_image = article.get("image", "")
    if og_image.startswith("/"):
        # Use request origin so image is reachable from wherever the page is served
        scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
        host = request.headers.get("host", "askarth.com")
        og_image = f"{scheme}://{host}{og_image}"
    # FAQ structured data (JSON-LD)
    faq_jsonld = ""
    faqs = article.get("faqs")
    if faqs:
        faq_entities = [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in faqs
        ]
        faq_schema = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": faq_entities}
        faq_jsonld = f'<script type="application/ld+json">{json.dumps(faq_schema)}</script>'
    tpl = (_PAGES_DIR / "blog-template.html").read_text(encoding="utf-8")
    return HTMLResponse(tpl
        .replace("{{TITLE}}", article.get("title", ""))
        .replace("{{IMAGE}}", article.get("image", ""))
        .replace("{{READ_TIME}}", article.get("read_time", ""))
        .replace("{{PUBLISHED_DATE}}", pub_date)
        .replace("{{META_DESCRIPTION}}", meta_desc)
        .replace("{{OG_IMAGE}}", og_image)
        .replace("{{CANONICAL_URL}}", canonical_url)
        .replace("{{FAQ_JSONLD}}", faq_jsonld)
        .replace("{{BODY}}", article.get("body", ""))
    )


# --- SEO: sitemap.xml & robots.txt ---

_STATIC_PAGES = [
    ("/", "weekly", "1.0"),
    ("/about", "monthly", "0.7"),
    ("/blogs", "daily", "0.9"),
    ("/scenarios", "daily", "0.9"),
    ("/privacy", "yearly", "0.3"),
    ("/terms", "yearly", "0.3"),
    ("/disclaimer", "yearly", "0.3"),
    ("/reddit-tool", "monthly", "0.6"),
    ("/careers", "monthly", "0.5"),
]


@router.get("/sitemap.xml", response_class=PlainTextResponse, include_in_schema=False)
async def sitemap():
    """Generate XML sitemap with static pages + published blog articles."""
    urls: list[str] = []
    today = date.today().isoformat()

    for path, changefreq, priority in _STATIC_PAGES:
        urls.append(
            f"  <url>\n"
            f"    <loc>{DOMAIN}{path}</loc>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            f"  </url>"
        )

    # Published blog articles (JSON legacy + markdown)
    from finagent.content.parser import load_articles

    blog_codes_seen: set[str] = set()

    # Markdown blogs
    blogs_dir = _DATA_DIR / "blogs"
    if blogs_dir.exists():
        md_blogs = load_articles(blogs_dir)
        for code, article in md_blogs.items():
            blog_codes_seen.add(code)
            slug = article.get("slug", "")
            lastmod = str(article.get("published", today))
            urls.append(
                f"  <url>\n"
                f"    <loc>{DOMAIN}/blogs/{code}/{slug}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>monthly</changefreq>\n"
                f"    <priority>0.8</priority>\n"
                f"  </url>"
            )

    # Legacy JSON blogs (skip codes already covered by markdown)
    blogs_file = _DATA_DIR / "blogs.json"
    if blogs_file.exists():
        articles = json.loads(blogs_file.read_text(encoding="utf-8"))
        for code, article in articles.items():
            if code in blog_codes_seen:
                continue
            if article.get("status") != "published":
                continue
            slug = article.get("slug", "")
            lastmod = article.get("published", today)
            urls.append(
                f"  <url>\n"
                f"    <loc>{DOMAIN}/blogs/{code}/{slug}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>monthly</changefreq>\n"
                f"    <priority>0.8</priority>\n"
                f"  </url>"
            )

    # Published scenarios
    scenarios_dir = _DATA_DIR / "scenarios"
    if scenarios_dir.exists():
        md_scenarios = load_articles(scenarios_dir)
        for sid, article in md_scenarios.items():
            slug = article.get("slug", "")
            lastmod = str(article.get("published", today))
            urls.append(
                f"  <url>\n"
                f"    <loc>{DOMAIN}/scenarios/{slug}</loc>\n"
                f"    <lastmod>{lastmod}</lastmod>\n"
                f"    <changefreq>monthly</changefreq>\n"
                f"    <priority>0.8</priority>\n"
                f"  </url>"
            )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(urls) + "\n"
        '</urlset>\n'
    )
    return PlainTextResponse(xml, media_type="application/xml")


@router.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
async def robots():
    """Serve robots.txt with sitemap reference."""
    return PlainTextResponse(
        f"User-agent: *\n"
        f"Allow: /\n"
        f"\n"
        f"Disallow: /api/\n"
        f"Disallow: /dev/\n"
        f"Disallow: /tax/test\n"
        f"\n"
        f"Sitemap: {DOMAIN}/sitemap.xml\n",
        media_type="text/plain",
    )
