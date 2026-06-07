"""MCP tool: knowledge_search — query the Arth knowledge base.

Reads from an external knowledge base repo (separate repo, synced to disk)
organized by domain folders (nps/, insurance/, mutual-funds/, tax/, etc.).

The knowledge repo root is configured via the KNOWLEDGE_BASE_PATH environment
variable. Each domain is a subfolder containing markdown files.

The agent passes a `domain` parameter to scope the search to the right folder.
Skills teach the agent which domain to use.

Tool body MUST NOT call any LLM. Returns raw knowledge base content for the
agent to synthesize.
"""

import logging
import os
from pathlib import Path
from typing import Any

from finagent.mcp_server.context import CallContext, resolve_context_from_env, _make_error_response
from finagent.mcp_server.server import mcp

log = logging.getLogger("finagent.mcp_server.tools.knowledge_search")

_DEFAULT_KNOWLEDGE_BASE_PATH = "/opt/arth-knowledge"


def _get_base_path() -> Path:
    """Resolve the knowledge base root from environment."""
    return Path(os.environ.get("KNOWLEDGE_BASE_PATH", _DEFAULT_KNOWLEDGE_BASE_PATH))


def _list_topics(domain_path: Path) -> list[dict[str, str]]:
    """List all available knowledge base files in a domain folder."""
    topics = []
    if not domain_path.exists():
        return topics

    for f in sorted(domain_path.rglob("*.md")):
        rel = f.relative_to(domain_path)
        title = f.stem.replace("-", " ").replace("_", " ").title()
        try:
            with open(f, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line.startswith("# "):
                        title = line[2:].strip()
                        break
        except Exception:
            pass
        topics.append({"path": str(rel), "title": title})
    return topics


def _search_content(domain_path: Path, query: str) -> list[dict[str, Any]]:
    """Search knowledge base files by keyword matching in filename and content."""
    if not domain_path.exists():
        return []

    query_words = query.lower().split()
    results = []

    for f in domain_path.rglob("*.md"):
        rel = str(f.relative_to(domain_path))
        filename_lower = f.stem.lower().replace("-", " ").replace("_", " ")

        filename_score = sum(1 for w in query_words if w in filename_lower) * 3

        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue

        content_lower = content.lower()
        content_score = sum(1 for w in query_words if w in content_lower)

        total_score = filename_score + content_score
        if total_score > 0:
            results.append({
                "path": rel,
                "score": total_score,
                "content": content,
            })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def _read_file(domain_path: Path, file_path: str) -> str | None:
    """Read a specific file from the knowledge base."""
    target = domain_path / file_path
    try:
        target = target.resolve()
        domain_resolved = domain_path.resolve()
        if not str(target).startswith(str(domain_resolved)):
            return None
    except Exception:
        return None

    if not target.exists() or not target.is_file():
        return None

    try:
        return target.read_text(encoding="utf-8")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Search the Arth knowledge base for authoritative reference material "
        "on financial topics — regulations, tax rules, product details, and "
        "operational procedures.\n"
        "\n"
        "The knowledge base is organized by domain. Pass the `domain` parameter "
        "to scope your search:\n"
        "  • 'nps' — NPS regulations, tax, withdrawal, annuity, PFM rules\n"
        "  • 'insurance' — insurance products, regulations, claim rules\n"
        "  • 'tax' — income tax, capital gains, deductions\n"
        "  • 'mutual-funds' — MF regulations, SEBI rules, categories\n"
        "  (more domains may be available — use action='domains' to check)\n"
        "\n"
        "ACTIONS:\n"
        "\n"
        '• "search" — Find relevant articles by keyword within a domain. '
        "Returns matching content ranked by relevance.\n"
        '  Requires: domain, query\n'
        "\n"
        '• "read" — Read a specific file by path within a domain.\n'
        '  Requires: domain, file_path\n'
        "\n"
        '• "topics" — List all available files in a domain.\n'
        '  Requires: domain\n'
        "\n"
        '• "domains" — List all available knowledge domains.\n'
        "\n"
        "IMPORTANT: Always consult this tool BEFORE answering regulatory or "
        "policy questions. Do not guess on rules — if the knowledge base "
        "doesn't have the answer, say so."
    )
)
def knowledge_search(
    action: str,
    user_id: int | None = None,
    domain: str | None = None,
    query: str | None = None,
    file_path: str | None = None,
    limit: int = 3,
) -> dict:
    """Search the Arth knowledge base.

    Parameters:
    - action: Operation to perform. One of:
        - "search" — search by keyword within a domain (requires domain, query)
        - "read" — read a specific file (requires domain, file_path)
        - "topics" — list all files in a domain (requires domain)
        - "domains" — list all available domains
    - user_id: The user's ID (from the profile context).
    - domain: Knowledge domain folder to search in (e.g., "nps", "insurance",
      "tax", "mutual-funds"). Required for search, read, topics actions.
    - query: Search keywords (e.g., "withdrawal rules", "PFM switch",
      "tax 80CCD"). Required for search action.
    - file_path: Relative path to a file within the domain (from search
      results or topics list). Required for read action.
    - limit: Max number of search results to return (default: 3, max: 5).
    """
    # Authenticate
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        log.warning("knowledge_search auth FAILED: %s", str(exc))
        return _make_error_response("auth_error", str(exc))

    valid_actions = ("search", "read", "topics", "domains")
    action = (action or "").strip().lower()
    if action not in valid_actions:
        return _make_error_response(
            "validation_error",
            f"Invalid action '{action}'. Must be one of: {valid_actions}",
        )

    base_path = _get_base_path()

    if not base_path.exists():
        return _make_error_response(
            "configuration_error",
            f"Knowledge base not found at '{base_path}'. "
            f"Set KNOWLEDGE_BASE_PATH environment variable to the correct path.",
        )

    ctx.log.info("knowledge_search: action=%s domain=%s query=%s", action, domain, query)

    try:
        # --- domains action (no domain required) ---
        if action == "domains":
            domains = [
                d.name for d in sorted(base_path.iterdir())
                if d.is_dir() and not d.name.startswith(".")
            ]
            if not domains:
                return _make_error_response(
                    "not_found",
                    "Knowledge base exists but contains no domain folders.",
                )
            summary = f"Available knowledge domains ({len(domains)}):\n"
            for d in domains:
                file_count = len(list((base_path / d).rglob("*.md")))
                summary += f"  • {d} ({file_count} articles)\n"
            return {
                "agent_summary": summary,
                "domains": domains,
            }

        # --- All other actions require domain ---
        if not domain:
            return _make_error_response(
                "validation_error",
                "domain is required. Use action='domains' to see available domains.",
            )

        domain = domain.strip().lower()
        domain_path = base_path / domain

        if not domain_path.exists() or not domain_path.is_dir():
            available = [
                d.name for d in base_path.iterdir()
                if d.is_dir() and not d.name.startswith(".")
            ]
            return _make_error_response(
                "not_found",
                f"Domain '{domain}' not found. Available: {available}",
            )

        if action == "topics":
            topics = _list_topics(domain_path)
            if not topics:
                return _make_error_response(
                    "not_found",
                    f"Domain '{domain}' exists but contains no .md files.",
                )
            summary = f"Knowledge base — {domain} ({len(topics)} topics):\n"
            for t in topics:
                summary += f"  • {t['title']} ({t['path']})\n"
            return {
                "agent_summary": summary,
                "topics": topics,
                "domain": domain,
            }

        elif action == "search":
            if not query:
                return _make_error_response(
                    "validation_error",
                    "query is required for 'search' action.",
                )
            limit = max(1, min(limit, 5))
            results = _search_content(domain_path, query)

            if not results:
                return _make_error_response(
                    "not_found",
                    f"No articles found matching '{query}' in domain '{domain}'. "
                    f"Try different keywords or use action='topics' to see available files.",
                )

            results = results[:limit]

            summary_parts = [f"Found {len(results)} article(s) for '{query}' in {domain}:\n"]
            articles = []
            for r in results:
                summary_parts.append(f"--- {r['path']} ---")
                content = r["content"]
                if len(content) > 2000:
                    content = content[:2000] + "\n\n[... truncated — use action='read' for full content]"
                summary_parts.append(content)
                summary_parts.append("")
                articles.append({"path": r["path"], "content": r["content"]})

            return {
                "agent_summary": "\n".join(summary_parts),
                "articles": articles,
                "count": len(results),
                "domain": domain,
            }

        elif action == "read":
            if not file_path:
                return _make_error_response(
                    "validation_error",
                    "file_path is required for 'read' action.",
                )
            content = _read_file(domain_path, file_path)
            if content is None:
                return _make_error_response(
                    "not_found",
                    f"File '{file_path}' not found in domain '{domain}'.",
                )
            return {
                "agent_summary": f"--- {domain}/{file_path} ---\n{content}",
                "file_path": file_path,
                "content": content,
                "domain": domain,
            }

    except Exception as exc:
        log.error("Unhandled exception in knowledge_search (user_id=%s): %s", ctx.user_id, str(exc))
        return _make_error_response(
            "tool_error",
            "Internal error in knowledge_search. The operation could not be completed.",
        )

    return _make_error_response("tool_error", "Unexpected state in knowledge_search.")
