"""
Unified markdown content parser for Arth articles.

Handles both blog posts and scenario pages from markdown files with YAML frontmatter.
Files live in:
  - src/ui/data/blogs/{code}.md      → served at /blogs/{code}/{slug}
  - src/ui/data/scenarios/{id}.md    → served at /scenarios/{slug}

Frontmatter fields (shared):
  title, slug, meta_description, image, read_time, published, status, author, faqs

Blog-specific:
  type: blog (default if in blogs/ directory)
  code: 5-char code (defaults to filename stem)

Scenario-specific:
  type: scenario
  scenario_id: unique ID (defaults to filename stem)
  chat_seed: pre-filled question for CTA
  primary_keyword, secondary_keywords, persona
"""
from __future__ import annotations

import re
from pathlib import Path
from functools import lru_cache

import yaml
import markdown


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_article(filepath: Path) -> dict | None:
    """Parse a markdown file with YAML frontmatter into article dict.

    Returns None if the file has no valid frontmatter.
    The returned dict always includes 'body' (rendered HTML) and '_source' (filepath).
    """
    text = filepath.read_text(encoding="utf-8")

    # Extract YAML frontmatter
    fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not fm_match:
        return None

    try:
        meta = yaml.safe_load(fm_match.group(1)) or {}
    except yaml.YAMLError:
        return None

    body_md = text[fm_match.end():]

    # Render markdown body to HTML
    html_body = _render_body(body_md)

    meta["body"] = html_body
    meta["_source"] = str(filepath)
    return meta


def _render_body(body_md: str) -> str:
    """Convert markdown body to HTML, handling special blocks like arth-chat."""
    # Extract <div class="arth-chat"> blocks before markdown conversion
    chat_blocks: list[str] = []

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

    # Restore chat blocks as styled HTML
    for i, chat_block in enumerate(chat_blocks):
        chat_html = _render_chat_block(chat_block)
        html_body = html_body.replace(f"<!--ARTH_CHAT_{i}-->", chat_html)

    return html_body


def _render_chat_block(block: str) -> str:
    """Convert a <div class="arth-chat"> markdown block into styled chat bubbles."""
    # Strip the wrapper div tags
    inner = re.sub(r'^<div class="arth-chat">\s*', '', block)
    inner = re.sub(r'\s*</div>$', '', inner)

    # Split into messages by **You:** and **Arth:** markers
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


# ---------------------------------------------------------------------------
# Loading directories
# ---------------------------------------------------------------------------

def load_articles(directory: Path, *, content_type: str | None = None) -> dict[str, dict]:
    """Load all published articles from a directory of markdown files.

    Args:
        directory: Path to scan for .md files.
        content_type: If set, only return articles matching this type field.

    Returns:
        Dict keyed by article code/id (filename stem), sorted by published date descending.
    """
    articles: dict[str, dict] = {}
    if not directory.exists():
        return articles

    for f in sorted(directory.glob("*.md")):
        parsed = parse_article(f)
        if not parsed:
            continue
        if parsed.get("status") != "published":
            continue
        if content_type and parsed.get("type", "") != content_type:
            continue

        key = parsed.get("code") or parsed.get("scenario_id") or f.stem
        articles[key] = parsed

    # Sort by published date descending (newest first)
    articles = dict(
        sorted(articles.items(), key=lambda x: str(x[1].get("published", "")), reverse=True)
    )
    return articles
