#!/usr/bin/env python3
"""
Publish a blog from a marketing repo markdown draft into blogs.json.

This script handles the DETERMINISTIC parts of blog publishing only:
    - Converts markdown → single-line HTML body
    - Rewrites image paths (charts/*.png → /static/img/blog/{slug}/...)
    - Copies chart images to src/ui/static/img/blog/{slug}/
    - Calculates read time from word count
    - Extracts title from first H1
    - Generates a unique 5-char code
    - Generates a URL slug from the title

The LLM agent calling this script is responsible for:
    - Reviewing/overriding the slug (pass --slug)
    - Writing the meta_description (pass --meta-description)
    - Writing the FAQs array (pass --faqs-json)
    - Choosing the publish date (pass --date)

Usage:
    # Minimal (script generates what it can, agent fills the rest):
    python scripts/publish_blog.py /path/to/draft.md --dry-run

    # Full (agent provides all metadata):
    python scripts/publish_blog.py /path/to/draft.md \
        --slug "tax-saving-1-5-2cr-salaried-india" \
        --meta-description "Earning ₹1.5–2 Cr salary? Here are the verified options." \
        --faqs-json '[["Q1?","A1"],["Q2?","A2"]]' \
        --code "txs15" \
        --date "2026-05-28"

Requires:
    pip install markdown  (in src/.venv)
"""

import argparse
import json
import re
import shutil
import string
import sys
from datetime import date
from pathlib import Path

try:
    import markdown
except ImportError:
    print("ERROR: 'markdown' package not installed. Run: pip install markdown")
    sys.exit(1)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
BLOGS_JSON = REPO_ROOT / "src" / "ui" / "data" / "blogs.json"
STATIC_IMG_DIR = REPO_ROOT / "src" / "ui" / "static" / "img" / "blog"


# ---------------------------------------------------------------------------
# Deterministic helpers
# ---------------------------------------------------------------------------


def extract_title(md_text: str) -> str:
    """Extract the first H1 from markdown."""
    match = re.search(r"^#\s+(.+)$", md_text, re.MULTILINE)
    if match:
        return match.group(1).strip()
    # Fallback: first non-empty line
    for line in md_text.splitlines():
        if line.strip():
            return line.strip()
    return "Untitled"


def title_to_slug(title: str) -> str:
    """Convert title to URL-friendly slug."""
    slug = title.lower()
    # Normalize unicode dashes/special chars to ASCII
    slug = slug.replace("–", "-").replace("—", "-").replace("'", "").replace("'", "")
    # Remove special chars except hyphens and spaces
    slug = re.sub(r"[₹%,.()\[\]{}:;\"'!?&@#$^*+=<>/\\|~`]", "", slug)
    # Replace spaces and multiple hyphens
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    slug = slug.strip("-")
    # Truncate to reasonable length
    if len(slug) > 60:
        slug = slug[:60].rsplit("-", 1)[0]
    return slug


def calculate_read_time(text: str) -> str:
    """Estimate read time based on word count (200 wpm average)."""
    words = len(text.split())
    minutes = max(1, round(words / 200))
    return f"{minutes} min read"


def rewrite_image_paths(html: str, slug: str) -> str:
    """Rewrite relative image src to /static/img/blog/{slug}/filename."""
    def replace_src(match):
        src = match.group(1)
        # Already absolute
        if src.startswith("/") or src.startswith("http"):
            return match.group(0)
        # Extract just the filename
        filename = Path(src).name
        new_src = f"/static/img/blog/{slug}/{filename}"
        return f'src="{new_src}"'

    return re.sub(r'src="([^"]+)"', replace_src, html)


def md_to_single_line_html(md_text: str, slug: str) -> str:
    """Convert markdown to single-line HTML suitable for blogs.json body field."""
    # Remove the title (first H1) — it's rendered from the title field
    md_text = re.sub(r"^#\s+.+\n*", "", md_text, count=1)

    # Remove front-matter-like metadata lines at the top
    md_text = re.sub(r"^\*\*Last updated:\*\*.*\n*", "", md_text)

    # Convert markdown images to HTML before processing
    # ![alt](src) → <img src="..." alt="...">
    def md_img_to_html(match):
        alt = match.group(1)
        src = match.group(2)
        return f'<img src="{src}" alt="{alt}">'

    md_text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", md_img_to_html, md_text)

    # Convert using python-markdown
    html = markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "nl2br"],
    )

    # Rewrite image paths
    html = rewrite_image_paths(html, slug)

    # Add figcaption after images (use alt text)
    def add_figcaption(match):
        full_tag = match.group(0)
        alt = re.search(r'alt="([^"]*)"', full_tag)
        if alt and alt.group(1):
            return f'{full_tag}<figcaption>{alt.group(1)}</figcaption>'
        return full_tag

    html = re.sub(r"<img[^>]+>", add_figcaption, html)

    # Remove newlines and excess whitespace to make single-line
    html = re.sub(r"\n+", "", html)
    html = re.sub(r">\s+<", "><", html)

    return html.strip()


def extract_faqs_from_md(md_text: str) -> list[list[str]]:
    """Try to extract FAQ pairs from markdown (looks for Q&A patterns)."""
    faqs = []

    # Pattern 1: **Question?** followed by answer paragraph
    pattern1 = r"\*\*(.+?\?)\*\*\s*\n+(.+?)(?=\n\*\*|\n---|\n##|\Z)"
    matches = re.findall(pattern1, md_text, re.DOTALL)

    for q, a in matches:
        answer = a.strip()
        answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer)
        answer = re.sub(r"\*(.+?)\*", r"\1", answer)
        answer = re.sub(r"\n+", " ", answer)
        if len(answer) > 20:
            faqs.append([q.strip(), answer.strip()])

    # Pattern 2: ### heading as question, next paragraph(s) as answer
    if not faqs:
        pattern2 = r"###\s+\d*\.?\s*(.+?\??)\s*\n+(.+?)(?=\n###|\n##|\n---|\Z)"
        matches = re.findall(pattern2, md_text, re.DOTALL)
        for q, a in matches:
            answer = a.strip()
            # Take first paragraph only
            answer = answer.split("\n\n")[0]
            answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer)
            answer = re.sub(r"\*(.+?)\*", r"\1", answer)
            answer = re.sub(r"\n+", " ", answer)
            # Make it a question if it isn't already
            question = q.strip()
            if not question.endswith("?"):
                question = f"What is {question}?"
            if len(answer) > 20:
                faqs.append([question, answer.strip()])

    return faqs[:5]  # Max 5 FAQs


def find_chart_images(md_path: Path) -> list[Path]:
    """Find chart images referenced in the markdown."""
    charts_dir = md_path.parent / "charts"
    if charts_dir.exists():
        return sorted(charts_dir.glob("*.png")) + sorted(charts_dir.glob("*.jpg"))
    return []


def copy_images(images: list[Path], dest_dir: Path):
    """Copy image files to destination directory."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    for img in images:
        shutil.copy2(img, dest_dir / img.name)
        print(f"  Copied: {img.name}")


def generate_code(existing_codes: set[str]) -> str:
    """Generate a random 5-char alphanumeric code not already in use."""
    import random
    chars = string.ascii_lowercase + string.digits
    for _ in range(100):
        code = "".join(random.choices(chars, k=5))
        if code not in existing_codes:
            return code
    raise RuntimeError("Could not generate unique code after 100 attempts")


def generate_meta_description(title: str, body_text: str) -> str:
    """Generate a meta description from the content (first ~155 chars of meaningful text)."""
    # Strip HTML tags for plain text
    plain = re.sub(r"<[^>]+>", "", body_text)
    # Take first sentence or 155 chars
    sentences = re.split(r"[.!?]\s", plain)
    desc = ""
    for s in sentences:
        if len(desc) + len(s) < 155:
            desc += s + ". "
        else:
            break
    if not desc:
        desc = plain[:155]
    return desc.strip()[:155]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description="Publish a blog from markdown draft")
    parser.add_argument("markdown_path", help="Path to the markdown draft file")
    parser.add_argument("--dry-run", action="store_true", help="Print output without writing")
    parser.add_argument("--code", help="Override the 5-char blog code")
    parser.add_argument("--slug", help="Override the URL slug")
    parser.add_argument("--meta-description", help="SEO meta description (~155 chars)")
    parser.add_argument("--faqs-json", help="FAQs as JSON array: [[\"Q?\",\"A\"],[...]]")
    parser.add_argument("--date", help="Publish date (YYYY-MM-DD)", default=str(date.today()))
    args = parser.parse_args()

    md_path = Path(args.markdown_path).resolve()
    if not md_path.exists():
        print(f"ERROR: File not found: {md_path}")
        sys.exit(1)

    print(f"📄 Reading: {md_path}")
    md_text = md_path.read_text(encoding="utf-8")

    # Load existing blogs
    blogs = json.loads(BLOGS_JSON.read_text(encoding="utf-8"))
    existing_codes = set(blogs.keys())

    # --- Extract / generate metadata ---
    title = extract_title(md_text)
    slug = args.slug or title_to_slug(title)
    code = args.code or generate_code(existing_codes)
    read_time = calculate_read_time(md_text)

    print(f"  Title: {title}")
    print(f"  Slug: {slug}")
    print(f"  Code: {code}")
    print(f"  Read time: {read_time}")

    # --- Convert body ---
    body_html = md_to_single_line_html(md_text, slug)

    # --- Images ---
    images = find_chart_images(md_path)
    hero_image = None
    if images:
        print(f"  Found {len(images)} chart image(s)")
        dest_dir = STATIC_IMG_DIR / slug
        if not args.dry_run:
            copy_images(images, dest_dir)
        # Use last image as hero (usually the summary/ranking chart)
        hero_image = f"/static/img/blog/{slug}/{images[-1].name}"
    else:
        hero_image = f"https://images.unsplash.com/photo-1554224155-6726b3ff858f?w=800&h=400&fit=crop"
        print("  No chart images found, using placeholder hero image")

    # --- Metadata from CLI args or fallback ---
    meta_description = args.meta_description or generate_meta_description(title, body_html)
    if not args.meta_description:
        print("  ⚠️  No --meta-description provided, using fallback (first ~155 chars)")

    faqs = []
    if args.faqs_json:
        faqs = json.loads(args.faqs_json)
    else:
        faqs = extract_faqs_from_md(md_text)
        if faqs:
            print(f"  Extracted {len(faqs)} FAQs from markdown")
        else:
            print("  ⚠️  No --faqs-json provided and none extracted from content")

    # --- Build entry ---
    entry = {
        "slug": slug,
        "title": title,
        "meta_description": meta_description,
        "image": hero_image,
        "read_time": read_time,
        "published": args.date,
        "status": "published",
    }
    if faqs:
        entry["faqs"] = faqs
    entry["body"] = body_html

    # --- Output ---
    if args.dry_run:
        print("\n--- DRY RUN (not writing) ---")
        preview = {k: v for k, v in entry.items() if k != "body"}
        preview["body"] = body_html[:200] + "..."
        print(json.dumps({code: preview}, indent=2, ensure_ascii=False))
        print(f"\nBody length: {len(body_html)} chars")
    else:
        # Insert at the beginning of the dict (newest first)
        new_blogs = {code: entry}
        new_blogs.update(blogs)
        BLOGS_JSON.write_text(
            json.dumps(new_blogs, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"\n✅ Published! Entry added with code '{code}'")
        print(f"   URL: /blogs/{code}/{slug}")
        print(f"   Verify: http://localhost:8000/blogs/{code}/{slug}")


if __name__ == "__main__":
    main()
