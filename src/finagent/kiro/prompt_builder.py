"""PromptBuilder — assembles per-turn wrapped payload for an ACP turn.

Builds: ``<context><profile>{json}</profile></context>\\n\\nUser: {text}``

The payload is intentionally minimal. Identity is what tools need to
authenticate (``user_id``) plus a small amount of locale context (``name``,
``currency``). Domain context — holdings, goals, snapshot — is loaded on
demand by the agent via MCP tools (``portfolio_view``, ``goal_manage``, etc.),
not pre-loaded into every turn's prompt.

Identity, formatting, and routing rules live in the agent's ``soul.md``,
``steering/*.md``, and ``skills/*/SKILL.md`` (see ``agent/<name>/``). The
per-turn payload only carries what kiro-cli's ACP transport needs: a routing
key for tool calls and a wrapper around the user's text.

Validates: Requirement 4.1, 4.2, 4.3, 14.3
"""

from __future__ import annotations

import json
import re
from typing import Any

from finagent.storage import load_profile

# Default currency when the profile is empty or doesn't carry one.
# Arth is India-first; tools and steering already assume INR.
_DEFAULT_CURRENCY = "INR"


def _identity_context(user_id: int) -> dict[str, Any]:
    """Build the small identity dict embedded in every turn's prompt.

    Always includes ``user_id``. When a profile exists, also includes
    ``name`` (for personalization) and ``currency`` (for tool/UI hints).
    Domain data (holdings, goals, snapshot) is intentionally not loaded —
    the agent fetches it via tools when the user's question warrants it.
    """
    context: dict[str, Any] = {"user_id": user_id, "currency": _DEFAULT_CURRENCY}

    profile = load_profile(user_id)
    if profile is not None:
        name = getattr(profile, "name", None)
        if name:
            context["name"] = name
        # Respect a profile-level currency override when one is set.
        profile_currency = getattr(profile, "currency", None)
        if profile_currency:
            context["currency"] = profile_currency

    return context


def build_context(user_id: int) -> str:
    """Build the system + context block only (no user text).

    Send this once at session creation so the model can cache the prefix.
    Subsequent turns should only send ``User: {text}``.
    """
    from finagent.tracing import get_tracer
    tracer = get_tracer()
    context_data = _profile_to_dict(user_id)
    context_data["user_id"] = user_id
    profile_json = json.dumps(context_data, ensure_ascii=False, default=str)
    parts = [
        "<system>",
        "You are Arth, an Indian personal finance advisor. You help users "
        "understand their investments, plan goals, and make better financial decisions.",
        "",
        "CRITICAL: ALWAYS use tools for financial data queries. NEVER answer from "
        "general knowledge when the user asks about fund performance, returns, risk, "
        "or portfolio data.",
        "",
        "TOOL ROUTING:",
        "- Fund performance/returns/risk → mf_search(query=...) to get amfi_code, "
        "then mf_analyze(amfi_code=..., aspects=[...])",
        "- User's own holdings/portfolio → portfolio_view(asset_type='mf')",
        "- 'How is my X fund doing' → portfolio_view(match='X') + mf_analyze",
        "- Goal creation/updates → goal_manage",
        "- Insurance queries → insurance_search",
        "",
        "Pass user_id from the profile context to every tool call.",
        "Never refuse to look up a fund. If the user asks about any fund, use the tools.",
        "Use ₹ for Indian Rupees. Format large numbers with commas (₹1,50,000).",
        "</system>",
        "",
        "<context>",
        f"<profile>{profile_json}</profile>",
        "</context>",
    ]
    return "\n".join(parts)


def build(user_id: int, conversation_id: int, user_text: str) -> str:
    """Build the wrapped prompt payload for a single ACP turn.

    Returns a string of the form::

        <context><profile>{identity_json}</profile></context>

        User: {user_text}

    ``identity_json`` carries only what tools need to route the call:
    ``user_id`` (required for every MCP tool), and optional ``name`` /
    ``currency`` for personalization. Holdings, goals, and snapshots are
    intentionally not embedded — the agent loads them via tools on demand.

    Args:
        user_id: The authenticated user's ID. Becomes the ``user_id`` parameter
            on every MCP tool call the agent makes during this turn.
        conversation_id: The conversation this turn belongs to. Currently used
            only for tracing; the prompt itself does not carry it.
        user_text: The clean user message text. Embedded verbatim after the
            ``User:`` marker so the agent can distinguish it from the wrapped
            context.

    Returns:
        The fully wrapped prompt string ready to send via ACP.
    """
    from finagent.tracing import get_tracer

    tracer = get_tracer()
    span = None
    span_cm = None
    if tracer is not None:
        span_cm = tracer.start_as_current_span(
            "chain.prompt_builder.build",
            openinference_span_kind="chain",
        )
        span = span_cm.__enter__()
        span.set_attributes({
            "user.id": str(user_id),
            "conversation.id": conversation_id,
        })

    try:
        identity = _identity_context(user_id)
        identity_json = json.dumps(identity, ensure_ascii=False, default=str)

        parts = [
            "<context>",
            f"<profile>{identity_json}</profile>",
            "</context>",
            "",
            f"User: {user_text}",
        ]
        result = "\n".join(parts)

        if span is not None:
            span.set_output(f"prompt_length={len(result)}")

        return result
    except Exception:
        if span is not None:
            span.set_status("ERROR")
        raise
    finally:
        if span_cm is not None:
            span_cm.__exit__(None, None, None)


# ── Parse (inverse of build) ────────────────────────────────────────────────

# Regex patterns for parsing the wrapped prompt.
# Lenient on whitespace.
_PROFILE_RE = re.compile(
    r"<context>\s*<profile>(.*?)</profile>",
    re.DOTALL,
)
_USER_TEXT_RE = re.compile(
    r"(?:^|\n)\s*User:\s?(.*)",
    re.DOTALL,
)


def parse(wrapped: str) -> dict[str, Any]:
    """Parse a wrapped prompt back into its components.

    Returns a dict with keys:
        - ``profile``: the parsed identity dict (or {} if absent/malformed)
        - ``user_text``: the user's message text

    This is the inverse of :func:`build` for system-controlled inputs and is
    used by the round-trip property test (Requirement 14.3).

    The parser is lenient:
        - Tolerates extra whitespace around tags.
        - Returns empty profile dict if the JSON is malformed.
    """
    result: dict[str, Any] = {"profile": {}, "user_text": ""}

    profile_match = _PROFILE_RE.search(wrapped)
    if profile_match:
        raw_json = profile_match.group(1).strip()
        try:
            result["profile"] = json.loads(raw_json)
        except (json.JSONDecodeError, ValueError):
            result["profile"] = {}

    user_match = _USER_TEXT_RE.search(wrapped)
    if user_match:
        result["user_text"] = user_match.group(1).strip()

    return result
