"""Unit tests for finagent.agent.hmac_envelope.

Validates: Requirement 6.2, 6.3, 6.5, 6.6, 15.3
"""

from __future__ import annotations

import os
import time
from unittest.mock import patch

import pytest

from finagent.agent.hmac_envelope import (
    load_mcp_secret,
    make_envelope,
    sign,
    verify,
    verify_envelope,
)


class TestSignVerify:
    """Test the low-level sign/verify primitives."""

    def test_sign_returns_base64_string(self) -> None:
        secret = b"test-secret-key-16bytes"
        payload = b"hello world"
        result = sign(secret, payload)
        assert isinstance(result, str)
        # Should be valid base64
        import base64
        base64.b64decode(result)

    def test_verify_valid_signature(self) -> None:
        secret = b"test-secret-key-16bytes"
        payload = b"hello world"
        sig = sign(secret, payload)
        assert verify(secret, payload, sig) is True

    def test_verify_wrong_secret(self) -> None:
        secret = b"test-secret-key-16bytes"
        wrong_secret = b"wrong-secret-key-16byte"
        payload = b"hello world"
        sig = sign(secret, payload)
        assert verify(wrong_secret, payload, sig) is False

    def test_verify_wrong_payload(self) -> None:
        secret = b"test-secret-key-16bytes"
        payload = b"hello world"
        sig = sign(secret, payload)
        assert verify(secret, b"different payload", sig) is False

    def test_verify_tampered_signature(self) -> None:
        secret = b"test-secret-key-16bytes"
        payload = b"hello world"
        sig = sign(secret, payload)
        # Tamper with the signature
        tampered = sig[:-1] + ("A" if sig[-1] != "A" else "B")
        assert verify(secret, payload, tampered) is False


class TestMakeEnvelope:
    """Test envelope construction."""

    def test_make_envelope_contains_required_fields(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=42, conversation_id=7)
        assert envelope["user_id"] == 42
        assert envelope["conversation_id"] == 7
        assert "issued_at" in envelope
        assert "sig" in envelope
        assert isinstance(envelope["issued_at"], int)
        assert isinstance(envelope["sig"], str)

    def test_make_envelope_issued_at_is_recent(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        before = int(time.time())
        envelope = make_envelope(secret, user_id=1, conversation_id=1)
        after = int(time.time())
        assert before <= envelope["issued_at"] <= after


class TestVerifyEnvelope:
    """Test envelope verification."""

    def test_round_trip_success(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        result = verify_envelope(secret, envelope)
        assert result == 99

    def test_wrong_secret_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        wrong = b"different-secret-16-bytes-long!!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        result = verify_envelope(wrong, envelope)
        assert result is None

    def test_tampered_user_id_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        envelope["user_id"] = 100  # tamper
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_tampered_conversation_id_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        envelope["conversation_id"] = 999  # tamper
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_tampered_issued_at_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        envelope["issued_at"] = envelope["issued_at"] + 1  # tamper
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_tampered_sig_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        sig = envelope["sig"]
        envelope["sig"] = sig[:-1] + ("X" if sig[-1] != "X" else "Y")
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_missing_sig_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        del envelope["sig"]
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_missing_user_id_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        del envelope["user_id"]
        result = verify_envelope(secret, envelope)
        assert result is None

    def test_empty_envelope_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        result = verify_envelope(secret, {})
        assert result is None

    def test_non_string_sig_rejects(self) -> None:
        secret = b"a-secret-at-least-16-bytes-long!"
        envelope = make_envelope(secret, user_id=99, conversation_id=5)
        envelope["sig"] = 12345  # not a string
        result = verify_envelope(secret, envelope)
        assert result is None


class TestLoadMcpSecret:
    """Test environment variable loading."""

    def test_loads_valid_secret(self) -> None:
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": "this-is-a-valid-secret"}):
            secret = load_mcp_secret()
            assert secret == b"this-is-a-valid-secret"

    def test_raises_on_missing_env(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            # Ensure ARTH_MCP_SECRET is not set
            os.environ.pop("ARTH_MCP_SECRET", None)
            with pytest.raises(RuntimeError, match="ARTH_MCP_SECRET.*not set"):
                load_mcp_secret()

    def test_raises_on_empty_env(self) -> None:
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": ""}):
            with pytest.raises(RuntimeError, match="ARTH_MCP_SECRET.*not set"):
                load_mcp_secret()

    def test_raises_on_short_secret(self) -> None:
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": "short"}):
            with pytest.raises(RuntimeError, match="at least 16 bytes"):
                load_mcp_secret()

    def test_accepts_exactly_16_bytes(self) -> None:
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": "exactly16bytesXX"}):
            secret = load_mcp_secret()
            assert len(secret) == 16
