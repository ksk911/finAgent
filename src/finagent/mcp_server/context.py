"""Per-call context: user_id resolution and HMAC envelope verification.

Every MCP tool call must carry a signed HMAC envelope that authenticates the
asserted user_id. This module provides:

1. `resolve_call_context` — verifies the envelope and produces a CallContext.
2. `@mcp_tool` decorator — wraps tool bodies with context resolution and
   exception handling, returning structured errors on failure.

Security notes:
- Uses HMAC-SHA256 with constant-time comparison (via hmac_envelope module).
- Never logs the secret or the raw envelope (Requirement 15.3).
- On any auth failure, returns a structured MCP error and aborts the tool body.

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


def resolve_call_context(
    envelope: dict | None, claimed_user_id: int | None
) -> CallContext:
    """Validate an HMAC envelope and return an authenticated CallContext.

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
    """Decorator that wraps an MCP tool body with auth and error handling.

    The decorated function MUST accept `envelope: dict` and `user_id: int`
    as its first two positional-or-keyword arguments. The decorator:

    1. Calls resolve_call_context(envelope, user_id) to authenticate.
    2. On auth failure, returns a structured error dict (no traceback).
    3. On success, calls the wrapped function with a `ctx` keyword argument
       injected (the authenticated CallContext), removing `envelope` and
       `user_id` from the kwargs passed to the body.
    4. On any unhandled exception inside the tool body, catches it, logs it
       to stderr, and returns a structured error dict (no traceback to caller).

    Usage::

        @mcp_tool
        def goal_manage(*, ctx: CallContext, action: str, goal_name: str, ...) -> dict:
            # ctx is injected by the decorator
            ...

    The raw MCP registration should pass envelope and user_id through::

        @mcp.tool()
        @mcp_tool
        def goal_manage(envelope: dict, user_id: int, *, action: str, ...) -> dict:
            ...

    Or equivalently, the tool can be registered separately and the inner
    function uses ctx directly.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        # Extract envelope and user_id from kwargs (MCP tools receive named args)
        envelope = kwargs.pop("envelope", None)
        user_id = kwargs.pop("user_id", None)

        # --- Authenticate ---
        try:
            ctx = resolve_call_context(envelope, user_id)
        except (ValueError, RuntimeError) as exc:
            _base_log.warning("Auth rejected: %s", str(exc))
            return _make_error_response("auth_error", str(exc))

        # --- Execute tool body ---
        try:
            return fn(*args, ctx=ctx, **kwargs)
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
            # Return structured error — no traceback to caller
            return _make_error_response(
                "tool_error",
                f"Internal error in {fn.__name__}. The operation could not be completed.",
            )

    return wrapper  # type: ignore[return-value]
