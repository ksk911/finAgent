"""Scenario routes — markdown-driven scenario articles with embedded Arth chat."""
import json
import re
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from finagent.content.parser import load_articles, parse_article

router = APIRouter(tags=["scenarios"])

_UI_DIR = Path(__file__).parent.parent.parent / "ui"
_SCENARIOS_DIR = _UI_DIR / "data" / "scenarios"
_PAGES_DIR = _UI_DIR / "pages"

DOMAIN = "https://askarth.com"


# --- Routes ---


@router.get("/api/scenarios")
async def scenarios_api():
    """Return published scenarios as JSON (without body for listing)."""
    scenarios = load_articles(_SCENARIOS_DIR)
    listing = {}
    for sid, s in scenarios.items():
        listing[sid] = {
            "title": s.get("title", ""),
            "slug": s.get("slug", ""),
            "meta_description": s.get("meta_description", ""),
            "image": s.get("image", ""),
            "read_time": s.get("read_time", ""),
            "published": str(s.get("published", "")),
            "primary_keyword": s.get("primary_keyword", ""),
        }
    return listing


@router.get("/scenarios", response_class=HTMLResponse)
@router.get("/scenarios/", response_class=HTMLResponse)
async def scenarios_index():
    """Scenario index page."""
    f = _PAGES_DIR / "scenario-index.html"
    return f.read_text() if f.exists() else HTMLResponse("<h1>Scenarios</h1>")


@router.get("/scenarios/{slug}", response_class=HTMLResponse)
async def scenario_article(request: Request, slug: str):
    """Render a single scenario article."""
    scenarios = load_articles(_SCENARIOS_DIR)

    # Find scenario by slug
    article = None
    for sid, s in scenarios.items():
        if s.get("slug") == slug:
            article = s
            break

    if not article:
        return HTMLResponse("<h1>Scenario not found</h1>", status_code=404)

    return _render_scenario(article, request)


def _render_scenario(article: dict, request: Request) -> HTMLResponse:
    """Render a scenario article using the template."""
    tpl_path = _PAGES_DIR / "scenario-template.html"
    if not tpl_path.exists():
        return HTMLResponse("<h1>Template missing</h1>", status_code=500)

    tpl = tpl_path.read_text()

    # Format published date
    pub_date = ""
    if article.get("published"):
        from datetime import datetime
        dt = datetime.strptime(str(article["published"]), "%Y-%m-%d")
        pub_date = f'<span class="text-gray-400 ml-2">· {dt.strftime("%-d %b %Y")}</span>'

    # Meta description
    meta_desc = article.get("meta_description", "")
    if not meta_desc:
        meta_desc = re.sub(r'<[^>]+>', '', article["body"])[:160].strip() + "..."

    # Image
    og_image = article.get("image", "")
    if og_image.startswith("/"):
        scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
        host = request.headers.get("host", "askarth.com")
        og_image = f"{scheme}://{host}{og_image}"

    canonical_url = f"{DOMAIN}/scenarios/{article['slug']}"
    chat_seed = article.get("chat_seed", "")

    return HTMLResponse(
        tpl.replace("{{TITLE}}", article.get("title", ""))
           .replace("{{IMAGE}}", article.get("image", ""))
           .replace("{{READ_TIME}}", article.get("read_time", ""))
           .replace("{{PUBLISHED_DATE}}", pub_date)
           .replace("{{META_DESCRIPTION}}", meta_desc)
           .replace("{{OG_IMAGE}}", og_image)
           .replace("{{CANONICAL_URL}}", canonical_url)
           .replace("{{BODY}}", article.get("body", ""))
           .replace("{{CHAT_SEED}}", chat_seed)
    )
