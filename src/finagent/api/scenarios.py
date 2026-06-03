"""Scenario routes — markdown-driven scenario articles with embedded Arth chat."""
import json
import re
from pathlib import Path

import yaml
import markdown

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["scenarios"])

_UI_DIR = Path(__file__).parent.parent.parent / "ui"
_SCENARIOS_DIR = _UI_DIR / "data" / "scenarios"
_PAGES_DIR = _UI_DIR / "pages"

DOMAIN = "https://askarth.com"


def _parse_scenario(filepath: Path) -> dict | None:
    """Parse a scenario markdown file into metadata + HTML body."""
    text = filepath.read_text(encoding="utf-8")

    # Extract YAML frontmatter
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not fm_match:
        return None

    try:
        meta = yaml.safe_load(fm_match.group(1))
    except yaml.YAMLError:
        return None

    body_md = text[fm_match.end():]

    # Convert arth-chat blocks: preserve them as raw HTML through markdown conversion
    # Replace <div class="arth-chat"> blocks with placeholder, convert rest, then restore
    chat_blocks = []
    def _extract_chat(m):
        chat_blocks.append(m.group(0))
        return f"<!--ARTH_CHAT_{len(chat_blocks) - 1}-->"

    body_md = re.sub(
        r'<div class="arth-chat">.*?</div>',
        _extract_chat,
        body_md,
        flags=re.DOTALL,
    )

    # Convert markdown to HTML
    html_body = markdown.markdown(
        body_md,
        extensions=["tables", "fenced_code", "attr_list"],
    )

    # Restore chat blocks — convert their internal markdown to styled HTML
    for i, chat_block in enumerate(chat_blocks):
        chat_html = _render_chat_block(chat_block)
        html_body = html_body.replace(f"<!--ARTH_CHAT_{i}-->", chat_html)

    meta["body"] = html_body
    meta["_file"] = filepath.stem
    return meta


def _render_chat_block(block: str) -> str:
    """Convert a <div class="arth-chat"> markdown block into styled chat bubbles."""
    # Strip the wrapper div tags
    inner = re.sub(r'^<div class="arth-chat">\s*', '', block)
    inner = re.sub(r'\s*</div>$', '', inner)

    # Split into messages by **You:** and **Arth:** markers
    parts = re.split(r'\n\*\*(?=You:\*\*|\*\*Arth:\*\*)', inner)
    # Alternative split that handles the actual format
    messages = re.split(r'\n(?=\*\*You:\*\*|\*\*Arth:\*\*)', inner.strip())

    html_parts = ['<div class="arth-chat-embed">']

    for msg in messages:
        msg = msg.strip()
        if not msg:
            continue

        if msg.startswith("**You:**"):
            content = msg[len("**You:**"):].strip()
            content_html = markdown.markdown(content, extensions=["tables"])
            html_parts.append(
                f'<div class="chat-bubble chat-bubble-user">'
                f'<div class="chat-bubble-label">You</div>'
                f'<div class="chat-bubble-content">{content_html}</div>'
                f'</div>'
            )
        elif msg.startswith("**Arth:**"):
            content = msg[len("**Arth:**"):].strip()
            content_html = markdown.markdown(content, extensions=["tables", "fenced_code"])
            html_parts.append(
                f'<div class="chat-bubble chat-bubble-arth">'
                f'<div class="chat-bubble-label">🤖 Arth</div>'
                f'<div class="chat-bubble-content">{content_html}</div>'
                f'</div>'
            )

    html_parts.append('</div>')
    return '\n'.join(html_parts)


def _load_all_scenarios() -> dict[str, dict]:
    """Load all published scenario files, return keyed by scenario_id."""
    scenarios = {}
    if not _SCENARIOS_DIR.exists():
        return scenarios

    for f in sorted(_SCENARIOS_DIR.glob("*.md")):
        parsed = _parse_scenario(f)
        if parsed and parsed.get("status") == "published":
            sid = parsed.get("scenario_id", f.stem)
            scenarios[sid] = parsed

    # Sort by published date descending
    scenarios = dict(
        sorted(scenarios.items(), key=lambda x: x[1].get("published", ""), reverse=True)
    )
    return scenarios


# --- Routes ---


@router.get("/api/scenarios")
async def scenarios_api():
    """Return published scenarios as JSON (without body for listing)."""
    scenarios = _load_all_scenarios()
    # Strip body for the listing API (too large)
    listing = {}
    for sid, s in scenarios.items():
        listing[sid] = {
            "title": s.get("title", ""),
            "slug": s.get("slug", ""),
            "meta_description": s.get("meta_description", ""),
            "image": s.get("image", ""),
            "read_time": s.get("read_time", ""),
            "published": s.get("published", ""),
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
async def scenario_article(slug: str):
    """Render a single scenario article."""
    scenarios = _load_all_scenarios()

    # Find scenario by slug
    article = None
    for sid, s in scenarios.items():
        if s.get("slug") == slug:
            article = s
            break

    if not article:
        return HTMLResponse("<h1>Scenario not found</h1>", status_code=404)

    # Load template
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

    # Image — make absolute for OG
    og_image = article.get("image", "")
    if og_image.startswith("/"):
        og_image = f"{DOMAIN}{og_image}"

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
