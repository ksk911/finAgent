"""HMAC envelope signer and verifier for MCP per-call authentication.

Provides sign/verify primitives and higher-level envelope construction
and validation. The canonical envelope shape on the wire is:

    {"user_id": int, "conversation_id": int, "issued_at": int, "sig": str}

where `sig` covers the canonical JSON serialisation of the remaining fields.

Security notes:
- Uses HMAC-SHA256 with constant-time comparison (hmac.compare_digest).
- Never log the secret or the raw envelope content (Requirement 15.3).
- ARTH_MCP_SECRET is loaded from environment only; never persisted to DB or logs.

Validates: Requirement 6.2, 6.3, 6.5, 6.6, 15.3
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any


def sign(secret: bytes, payload: bytes) -> str:
    """Compute HMAC-SHA256 of payload with secret, return base64-encoded signature.

    Args:
        secret: The shared secret key (at least 16 bytes).
        payload: The data to sign.

    Returns:
        Base64-encoded HMAC-SHA256 digest string.
    """
    digest = hmac.new(secret, payload, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def verify(secret: bytes, payload: bytes, signature: str) -> bool:
    """Verify an HMAC-SHA256 signature using constant-time comparison.

    Args:
        secret: The shared secret key.
        payload: The data that was signed.
        signature: The base64-encoded signature to verify.

    Returns:
        True if the signature is valid, False otherwise.
    """
    expected = sign(secret, payload)
    return hmac.compare_digest(expected, signature)


def _canonical_json(data: dict[str, Any]) -> bytes:
    """Serialize a dict to canonical JSON (sorted keys, compact separators).

    This ensures deterministic serialisation for signing/verification.
    """
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def make_envelope(secret: bytes, user_id: int, conversation_id: int) -> dict[str, Any]:
    """Build a signed HMAC envelope for an MCP tool call.

    The envelope contains user_id, conversation_id, issued_at (current epoch
    seconds), and a sig field covering the canonical JSON of the other fields.

    Args:
        secret: The shared HMAC secret (at least 16 bytes).
        user_id: The authenticated user's ID.
        conversation_id: The conversation this call belongs to.

    Returns:
        A dict with keys: user_id, conversation_id, issued_at, sig.
    """
    payload = {
        "user_id": user_id,
        "conversation_id": conversation_id,
        "issued_at": int(time.time()),
    }
    canonical = _canonical_json(payload)
    sig = sign(secret, canonical)
    return {**payload, "sig": sig}


def verify_envelope(secret: bytes, envelope: dict[str, Any]) -> int | None:
    """Verify an HMAC envelope and return the asserted user_id on success.

    Extracts the sig from the envelope, rebuilds the payload dict without sig,
    serializes it canonically, and verifies the signature.

    Args:
        secret: The shared HMAC secret.
        envelope: The envelope dict (must contain user_id, conversation_id,
                  issued_at, and sig).

    Returns:
        The user_id (int) if the envelope is valid, None otherwise.
    """
    try:
        sig = envelope.get("sig")
        if not isinstance(sig, str):
            return None

        # Rebuild the payload without the sig field
        payload = {
            "user_id": envelope["user_id"],
            "conversation_id": envelope["conversation_id"],
            "issued_at": envelope["issued_at"],
        }
        canonical = _canonical_json(payload)

        if verify(secret, canonical, sig):
            return int(payload["user_id"])
        return None
    except (KeyError, TypeError, ValueError):
        return None


def load_mcp_secret() -> bytes:
    """Load ARTH_MCP_SECRET from environment variables.

    Validates that the secret is present and at least 16 bytes long.
    Called at MCP server boot time.

    Returns:
        The secret as bytes.

    Raises:
        RuntimeError: If ARTH_MCP_SECRET is missing or shorter than 16 bytes.
    """
    raw = os.environ.get("ARTH_MCP_SECRET")
    if not raw:
        raise RuntimeError(
            "ARTH_MCP_SECRET environment variable is required but not set. "
            "Set it to a secret of at least 16 bytes."
        )
    secret = raw.encode("utf-8")
    if len(secret) < 16:
        raise RuntimeError(
            "ARTH_MCP_SECRET must be at least 16 bytes long. "
            f"Got {len(secret)} bytes."
        )
    return secret
