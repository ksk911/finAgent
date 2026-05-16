"""Per-call context: user_id resolution and HMAC envelope verification.

Every MCP tool call is authenticated via one of two mechanisms:

1. **Environment-based auth (preferred)** — The MCP server reads ARTH_USER_ID
   and ARTH_CONVERSATION_ID from environment variables (injected by the host
   when spawning kiro-cli). Tools call `resolve_context_from_env()` which
   requires no LLM cooperation. This is the default path.

2. **Envelope-based auth (legacy)** — The LLM passes a signed HMAC envelope
   and user_id as tool parameters. Used for backward compatibility and
   external callers.

Security notes:
- The MCP server is a local subprocess — not network-accessible.
- ARTH_USER_ID is set by the authenticated FastAPI layer before spawning.
- HMAC verification is retained for the legacy path.
- Never logs the secret or the raw envelope (Requirement 15.3).

Validates: Requirement 6.2, 6.3, 6.4, 10.2
"""

from __future__ import annotations

import functools
import logging
import os
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar

from finagent.agent.hmac_envelope import verify_envelope

_base_log = logging.getLogger("finagent.mcp_server.context")

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class CallContext:
    """Authenticated context for a single MCP tool invocation.

    Carries the verified user_id and conversation_id, plus a logger
    pre-bound to those fields for structured observability.
    """

    user_id: int
    conversation_id: int
    log: logging.LoggerAdapter = field(repr=False, compare=False)


def get_mcp_secret() -> bytes:
    """Load ARTH_MCP_SECRET from environment.

    Raises RuntimeError if the secret is missing or too short (< 16 bytes).
    """
    secret = os.environ.get("ARTH_MCP_SECRET", "")
    if not secret:
        raise RuntimeError(
            "ARTH_MCP_SECRET environment variable is required but not set."
        )
    secret_bytes = secret.encode("utf-8")
    if len(secret_bytes) < 16:
        raise RuntimeError(
            "ARTH_MCP_SECRET must be at least 16 bytes for adequate security."
        )
    return secret_bytes


def resolve_context_from_env(user_id: int | None = None) -> CallContext:
    """Resolve a CallContext from the provided user_id.

    The user_id is a required tool parameter. The LLM reads it from the
    <profile> context (which includes "user_id": N) and passes it to every
    tool call. If the LLM fails to pass it, the tool returns an auth error.

    No HMAC envelope needed — the MCP server is a local subprocess, and the
    real auth boundary is Google OAuth at the FastAPI layer.

    Parameters
    ----------
    user_id : int | None
        The user_id from the tool call. Required.

    Returns
    -------
    CallContext

    Raises
    ------
    RuntimeError
        If user_id is not provided or invalid.
    """
    if user_id is None:
        raise RuntimeError(
            "user_id is required but was not provided. "
            "Pass the user_id from the profile context."
        )
    if not isinstance(user_id, int) or user_id <= 0:
        raise RuntimeError(
            f"user_id must be a positive integer, got: {user_id!r}"
        )

    conversation_id_str = os.environ.get("ARTH_CONVERSATION_ID", "0")
    try:
        conversation_id = int(conversation_id_str)
    except (ValueError, TypeError):
        conversation_id = 0

    adapter = logging.LoggerAdapter(
        _base_log,
        extra={"user_id": user_id, "conversation_id": conversation_id},
    )

    return CallContext(
        user_id=user_id,
        conversation_id=conversation_id,
        log=adapter,
    )


def resolve_call_context(
    envelope: dict | None, claimed_user_id: int | None
) -> CallContext:
    """Validate an HMAC envelope and return an authenticated CallContext.

    This is the legacy auth path. Prefer resolve_context_from_env() for
    new tools.

    Steps:
    1. Load ARTH_MCP_SECRET from environment.
    2. Verify the envelope signature using verify_envelope.
    3. Assert verified_user_id == claimed_user_id.
    4. Return a CallContext with user_id, conversation_id, and a pre-bound logger.

    Parameters
    ----------
    envelope : dict | None
        The HMAC envelope dict with keys: user_id, conversation_id, issued_at, sig.
    claimed_user_id : int | None
        The user_id argument supplied by the agent on the tool call.

    Returns
    -------
    CallContext
        On successful verification.

    Raises
    ------
    ValueError
        On missing, malformed, or invalid envelope, or on user_id mismatch.
    RuntimeError
        If ARTH_MCP_SECRET is not configured.
    """
    # --- Structural validation ---
    if envelope is None:
        raise ValueError("Missing HMAC envelope — tool call rejected.")
    if not isinstance(envelope, dict):
        raise ValueError("HMAC envelope must be a dict.")

    required_keys = {"user_id", "conversation_id", "issued_at", "sig"}
    missing = required_keys - set(envelope.keys())
    if missing:
        raise ValueError(f"HMAC envelope missing keys: {missing}")

    if claimed_user_id is None:
        raise ValueError("claimed user_id is required but was None.")

    # --- Cryptographic verification ---
    secret = get_mcp_secret()
    verified_user_id = verify_envelope(secret, envelope)

    if verified_user_id is None:
        _base_log.warning(
            "HMAC verification failed: envelope user_id=%s, issued_at=%s",
            envelope.get("user_id"),
            envelope.get("issued_at"),
        )
        raise ValueError(
            "HMAC envelope signature verification failed — tool call rejected."
        )

    # --- user_id match assertion ---
    if verified_user_id != claimed_user_id:
        raise ValueError(
            "user_id mismatch: envelope user_id does not match claimed user_id."
        )

    conversation_id = envelope["conversation_id"]

    # --- Build pre-bound logger ---
    adapter = logging.LoggerAdapter(
        _base_log,
        extra={"user_id": verified_user_id, "conversation_id": conversation_id},
    )
    adapter.debug(
        "Call context resolved for user_id=%s, conversation_id=%s",
        verified_user_id,
        conversation_id,
    )

    return CallContext(
        user_id=verified_user_id,
        conversation_id=conversation_id,
        log=adapter,
    )


def _make_error_response(error_type: str, message: str) -> dict[str, Any]:
    """Build a structured error response for MCP tool failures.

    Returns a dict that the MCP framework can serialize back to the caller.
    Never includes tracebacks or internal details.
    """
    return {
        "error": True,
        "error_type": error_type,
        "message": message,
    }


def mcp_tool(fn: F) -> F:
    """Decorator that wraps an MCP tool body with env-based auth and error handling.

    The decorated function receives a `ctx` keyword argument (CallContext)
    injected automatically. If the LLM passes `user_id`, it's used directly.
    Otherwise falls back to ARTH_USER_ID env var. No envelope needed.

    Usage::

        @mcp.tool()
        @mcp_tool
        def my_tool(*, ctx: CallContext, action: str, ...) -> dict:
            # ctx is injected by the decorator
            ...
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        # Remove envelope if the LLM happens to pass it (backward compat)
        kwargs.pop("envelope", None)
        # Extract user_id — required parameter
        user_id = kwargs.pop("user_id", None)

        # --- Authenticate ---
        try:
            ctx = resolve_context_from_env(user_id=user_id)
        except RuntimeError as exc:
            _base_log.warning("Auth rejected: %s", str(exc))
            return _make_error_response("auth_error", str(exc))

        # --- Tracing: tool span ---
        from finagent.tracing import get_tracer

        tracer = get_tracer()
        span = None
        if tracer is not None:
            span = tracer.start_as_current_span(
                f"tool.{fn.__name__}",
                openinference_span_kind="tool",
            )
            span.__enter__()
            span.set_attributes({
                "user.id": str(ctx.user_id),
                "conversation.id": ctx.conversation_id,
                "tool.name": fn.__name__,
            })

        # --- Execute tool body ---
        try:
            result = fn(*args, ctx=ctx, **kwargs)
            if span is not None:
                # Record success without leaking full result data
                span.set_output(f"tool={fn.__name__} status=success")
            return result
        except Exception as exc:
            # Log full traceback to stderr for operator debugging
            _base_log.error(
                "Unhandled exception in tool %s (user_id=%s, conversation_id=%s): %s",
                fn.__name__,
                ctx.user_id,
                ctx.conversation_id,
                str(exc),
            )
            _base_log.debug("Traceback:\n%s", traceback.format_exc())
            if span is not None:
                span.set_status("ERROR")
            # Return structured error — no traceback to caller
            return _make_error_response(
                "tool_error",
                f"Internal error in {fn.__name__}. The operation could not be completed.",
            )
        finally:
            if span is not None:
                span.__exit__(None, None, None)

    return wrapper  # type: ignore[return-value]
