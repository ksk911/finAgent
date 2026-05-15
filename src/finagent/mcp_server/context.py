"""Per-call context: user_id resolution and HMAC envelope verification.

Every MCP tool call must carry a signed HMAC envelope that authenticates the
asserted user_id. This module provides the verification logic and a CallContext
dataclass that tools receive after successful authentication.

The full HMAC envelope implementation (sign/verify) is added in task 10
(hmac_envelope.py). This module provides the scaffolding that tools will use.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

log = logging.getLogger("finagent.mcp_server.context")


@dataclass(frozen=True)
class CallContext:
    """Authenticated context for a single MCP tool invocation."""

    user_id: int
    conversation_id: int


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

    This is a placeholder that will be fully implemented in task 10 when
    the HMAC envelope signer/verifier is built. For now it performs basic
    structural validation so the server can boot and respond to tools/list.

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
        On missing, malformed, or invalid envelope.
    """
    if envelope is None:
        raise ValueError("Missing HMAC envelope — tool call rejected.")
    if not isinstance(envelope, dict):
        raise ValueError("HMAC envelope must be a dict.")

    required_keys = {"user_id", "conversation_id", "issued_at", "sig"}
    missing = required_keys - set(envelope.keys())
    if missing:
        raise ValueError(f"HMAC envelope missing keys: {missing}")

    envelope_user_id = envelope.get("user_id")
    conversation_id = envelope.get("conversation_id")

    if claimed_user_id is not None and envelope_user_id != claimed_user_id:
        raise ValueError(
            "user_id mismatch: envelope user_id does not match claimed user_id."
        )

    # Full HMAC signature verification is implemented in task 10.
    # For now, accept structurally valid envelopes so the server can boot.
    log.debug(
        "Call context resolved for user_id=%s, conversation_id=%s",
        envelope_user_id,
        conversation_id,
    )

    return CallContext(user_id=envelope_user_id, conversation_id=conversation_id)
