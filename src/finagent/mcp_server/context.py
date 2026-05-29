"""Per-call context: user_id resolution for MCP tool calls.

Every MCP tool call is authenticated via the user_id parameter:
Tools call `resolve_context_from_env()` which validates the user_id
passed by the LLM from the profile context.

Security notes:
- The MCP server is a local subprocess — not network-accessible.
- user_id originates from the authenticated FastAPI layer.
- Never logs secrets or internal details to the caller (Requirement 15.3).

Validates: Requirement 6.2, 6.3, 6.4, 10.2
"""

from __future__ import annotations

import functools
import logging
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar

_base_log = logging.getLogger("finagent.mcp_server.context")

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class CallContext:
    """Authenticated context for a single MCP tool invocation.

    Carries the verified user_id plus a logger pre-bound to that field
    for structured observability.
    """

    user_id: int
    log: logging.LoggerAdapter = field(repr=False, compare=False)


def resolve_context_from_env(user_id: int | None = None) -> CallContext:
    """Resolve a CallContext from the provided user_id.

    The user_id is a required tool parameter. The LLM reads it from the
    <profile> context (which includes "user_id": N) and passes it to every
    tool call. If the LLM fails to pass it, the tool returns an auth error.

    No envelope needed — the MCP server is a local subprocess, and the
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

    adapter = logging.LoggerAdapter(
        _base_log,
        extra={"user_id": user_id},
    )

    return CallContext(user_id=user_id, log=adapter)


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
    """Decorator that wraps an MCP tool body with auth and error handling.

    The decorated function receives a `ctx` keyword argument (CallContext)
    injected automatically. The LLM passes `user_id` as a tool parameter.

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
        span_cm = None
        if tracer is not None:
            span_cm = tracer.start_as_current_span(
                f"tool.{fn.__name__}",
                openinference_span_kind="tool",
            )
            span = span_cm.__enter__()
            span.set_attributes({
                "user.id": str(ctx.user_id),
                "tool.name": fn.__name__,
            })

        # --- Execute tool body ---
        try:
            result = fn(*args, ctx=ctx, **kwargs)
            if span is not None:
                span.set_output(f"tool={fn.__name__} status=success")
            return result
        except Exception as exc:
            _base_log.error(
                "Unhandled exception in tool %s (user_id=%s): %s",
                fn.__name__,
                ctx.user_id,
                str(exc),
            )
            _base_log.debug("Traceback:\n%s", traceback.format_exc())
            if span is not None:
                span.set_status("ERROR")
            return _make_error_response(
                "tool_error",
                f"Internal error in {fn.__name__}. The operation could not be completed.",
            )
        finally:
            if span_cm is not None:
                span_cm.__exit__(None, None, None)

    return wrapper  # type: ignore[return-value]
