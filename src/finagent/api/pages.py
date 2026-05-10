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
        f'<a href="/blogs/{slug}" class="group block">'
        f'<div class="overflow-hidden rounded-xl mb-3"><img src="{a["image"]}" class="w-full h-44 object-cover group-hover:scale-105 transition-transform duration-300"></div>'
        f'<span class="text-xs font-semibold text-emerald-600 uppercase tracking-widest">{a["read_time"]}</span>'
        f'<h2 class="text-lg font-bold text-gray-900 mt-1 group-hover:text-emerald-700 transition-colors">{a["title"]}</h2></a>'
        for slug, a in articles.items()
    )
    return HTMLResponse(
        '<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">'
        '<title>Blog — Arth</title><script src="https://cdn.tailwindcss.com"></script></head>'
        '<body class="bg-white min-h-screen">'
        '<nav class="border-b border-gray-100 sticky top-0 z-10 bg-white/95 backdrop-blur-sm">'
        '<div class="max-w-5xl mx-auto px-6 py-4 flex items-center justify-between">'
        '<div class="flex items-center gap-8"><a href="/" class="text-xl font-extrabold text-gray-900 tracking-tight"><img src="/static/logo.png" alt="Arth" class="h-7 inline-block"></a>'
        '<a href="/blogs" class="text-sm font-medium text-emerald-600">Blog</a></div>'
        '<div class="flex items-center gap-6"><a href="/demo" class="text-sm font-medium text-gray-500 hover:text-gray-900 transition-colors">Product</a>'
        '<a href="/" class="text-sm font-medium text-white bg-gray-900 px-4 py-2 rounded-lg hover:bg-gray-800 transition-colors">Get Access</a></div>'
        '</div></nav>'
        f'<div class="max-w-5xl mx-auto px-6 py-12"><h1 class="text-3xl font-extrabold text-gray-900 mb-2">Blog</h1>'
        f'<p class="text-gray-500 mb-10">Insights on personal finance, investing, and building wealth.</p>'
        f'<div class="grid sm:grid-cols-2 lg:grid-cols-3 gap-8">{cards}</div></div>'
        '<footer class="border-t border-gray-100 py-8"><div class="max-w-5xl mx-auto px-6 flex justify-between items-center text-sm text-gray-400">'
        '<span>© 2026 Arth</span><div class="flex gap-6"><a href="/blogs" class="hover:text-gray-600">Blog</a>'
        '<a href="/about" class="hover:text-gray-600">About</a><a href="/demo" class="hover:text-gray-600">Product</a></div></div></footer>'
        '</body></html>'
    )


@router.get("/blogs/{slug}", response_class=HTMLResponse)
async def blog_article(slug: str):
    articles = json.loads((_UI_DIR / "blogs.json").read_text()) if (_UI_DIR / "blogs.json").exists() else {}
    article = articles.get(slug)
    if not article:
        return HTMLResponse("<h1>Article not found</h1>", status_code=404)
    tpl = (_UI_DIR / "blog-template.html").read_text()
    return tpl.replace("{{TITLE}}", article["title"]).replace("{{IMAGE}}", article["image"]).replace("{{READ_TIME}}", article["read_time"]).replace("{{BODY}}", article["body"])
