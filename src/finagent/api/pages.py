"""Page routes — HTML pages and changelog."""
import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["pages"])
_UI_DIR = Path(__file__).parent.parent.parent / "ui"


@router.get("/", response_class=HTMLResponse)
async def landing():
    f = _UI_DIR / "new-landing.html"
    if not f.exists():
        f = _UI_DIR / "index.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/waitlist", response_class=HTMLResponse)
async def waitlist():
    f = _UI_DIR / "waitlist.html"
    return f.read_text() if f.exists() else "<h1>Waitlist</h1>"

@router.get("/landing", response_class=HTMLResponse)
async def landing_v2():
    f = _UI_DIR / "landing.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/new-landing-page", response_class=HTMLResponse)
async def landing_v3():
    f = _UI_DIR / "new-landing.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/app", response_class=HTMLResponse)
@router.get("/demo", response_class=HTMLResponse)
async def dashboard():
    f = _UI_DIR / "app.html"
    return f.read_text() if f.exists() else "<h1>Arth</h1>"

@router.get("/about", response_class=HTMLResponse)
async def about():
    f = _UI_DIR / "about.html"
    return f.read_text() if f.exists() else "<h1>About Arth</h1>"

@router.get("/help/cas", response_class=HTMLResponse)
async def help_cas():
    f = _UI_DIR / "help-cas.html"
    return f.read_text() if f.exists() else "<h1>CAS Help</h1>"

@router.get("/mockup-profile", response_class=HTMLResponse)
async def mockup_profile():
    f = _UI_DIR / "mockup-profile.html"
    return f.read_text() if f.exists() else "<h1>Mockup not found</h1>"

@router.get("/changelog")
async def changelog():
    f = _UI_DIR / "changelog.json"
    return json.loads(f.read_text()) if f.exists() else []

@router.get("/reddit-tool", response_class=HTMLResponse)
async def reddit_tool():
    f = _UI_DIR / "reddit-tool.html"
    return f.read_text() if f.exists() else "<h1>Reddit Tool not found</h1>"

@router.get("/blogs", response_class=HTMLResponse)
@router.get("/blogs/", response_class=HTMLResponse)
async def blog_index():
    articles = json.loads((_UI_DIR / "blogs.json").read_text()) if (_UI_DIR / "blogs.json").exists() else {}
    if not articles:
        return HTMLResponse("<h1>No articles yet</h1>")
    cards = "".join(
        f'<a href="/blogs/{slug}" class="block bg-white rounded-2xl overflow-hidden shadow-sm hover:shadow-md transition-shadow">'
        f'<img src="{a["image"]}" class="w-full h-40 object-cover">'
        f'<div class="p-5"><span class="text-xs font-bold text-emerald-600 uppercase tracking-widest">{a["read_time"]}</span>'
        f'<h2 class="text-lg font-bold text-gray-900 mt-1">{a["title"]}</h2></div></a>'
        for slug, a in articles.items()
    )
    return HTMLResponse(
        '<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">'
        '<title>Blog — Arth</title><script src="https://cdn.tailwindcss.com"></script></head>'
        '<body class="bg-gray-50 min-h-screen"><nav class="bg-white border-b sticky top-0 z-10">'
        '<div class="max-w-4xl mx-auto px-4 py-3"><a href="/" class="text-sm font-bold text-gray-500 hover:text-gray-900">← Back to Arth</a></div></nav>'
        f'<div class="max-w-4xl mx-auto px-4 py-10"><h1 class="text-3xl font-extrabold text-gray-900 mb-8">Blog</h1>'
        f'<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-6">{cards}</div></div></body></html>'
    )


@router.get("/blogs/{slug}", response_class=HTMLResponse)
async def blog_article(slug: str):
    articles = json.loads((_UI_DIR / "blogs.json").read_text()) if (_UI_DIR / "blogs.json").exists() else {}
    article = articles.get(slug)
    if not article:
        return HTMLResponse("<h1>Article not found</h1>", status_code=404)
    tpl = (_UI_DIR / "blog-template.html").read_text()
    return tpl.replace("{{TITLE}}", article["title"]).replace("{{IMAGE}}", article["image"]).replace("{{READ_TIME}}", article["read_time"]).replace("{{BODY}}", article["body"])
