"""Unit tests for finagent.mcp_server.context.

Covers:
- resolve_call_context: valid envelope returns context; missing envelope rejected;
  wrong secret rejected; mismatched user_id rejected.
- @mcp_tool decorator: auth failure returns structured error; unhandled exception
  inside the tool body produces a structured error and the process keeps running.

Validates: Requirement 6.2, 6.3, 6.4, 10.2
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from finagent.agent.hmac_envelope import make_envelope
from finagent.mcp_server.context import (
    CallContext,
    _make_error_response,
    get_mcp_secret,
    mcp_tool,
    resolve_call_context,
)

# A valid test secret (>= 16 bytes)
TEST_SECRET = b"test-secret-for-mcp-context-32b!"
TEST_SECRET_STR = TEST_SECRET.decode("utf-8")


@pytest.fixture(autouse=True)
def _set_mcp_secret():
    """Ensure ARTH_MCP_SECRET is set for all tests in this module."""
    with patch.dict(os.environ, {"ARTH_MCP_SECRET": TEST_SECRET_STR}):
        yield


# ---------------------------------------------------------------------------
# resolve_call_context tests
# ---------------------------------------------------------------------------


class TestResolveCallContext:
    """Tests for resolve_call_context."""

    def test_valid_envelope_returns_context(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=42, conversation_id=7)
        ctx = resolve_call_context(envelope, claimed_user_id=42)

        assert isinstance(ctx, CallContext)
        assert ctx.user_id == 42
        assert ctx.conversation_id == 7
        assert ctx.log is not None

    def test_context_logger_has_bound_fields(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=10, conversation_id=3)
        ctx = resolve_call_context(envelope, claimed_user_id=10)

        assert ctx.log.extra["user_id"] == 10
        assert ctx.log.extra["conversation_id"] == 3

    def test_missing_envelope_rejected(self) -> None:
        with pytest.raises(ValueError, match="Missing HMAC envelope"):
            resolve_call_context(None, claimed_user_id=1)

    def test_non_dict_envelope_rejected(self) -> None:
        with pytest.raises(ValueError, match="must be a dict"):
            resolve_call_context("not-a-dict", claimed_user_id=1)  # type: ignore[arg-type]

    def test_envelope_missing_keys_rejected(self) -> None:
        with pytest.raises(ValueError, match="missing keys"):
            resolve_call_context({"user_id": 1}, claimed_user_id=1)

    def test_none_claimed_user_id_rejected(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=5, conversation_id=1)
        with pytest.raises(ValueError, match="claimed user_id is required"):
            resolve_call_context(envelope, claimed_user_id=None)

    def test_wrong_secret_rejected(self) -> None:
        wrong_secret = b"wrong-secret-at-least-16-bytes!!"
        envelope = make_envelope(wrong_secret, user_id=42, conversation_id=7)
        with pytest.raises(ValueError, match="signature verification failed"):
            resolve_call_context(envelope, claimed_user_id=42)

    def test_tampered_sig_rejected(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=42, conversation_id=7)
        sig = envelope["sig"]
        envelope["sig"] = sig[:-1] + ("X" if sig[-1] != "X" else "Y")
        with pytest.raises(ValueError, match="signature verification failed"):
            resolve_call_context(envelope, claimed_user_id=42)

    def test_mismatched_user_id_rejected(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=42, conversation_id=7)
        with pytest.raises(ValueError, match="user_id mismatch"):
            resolve_call_context(envelope, claimed_user_id=99)

    def test_tampered_payload_rejected(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=42, conversation_id=7)
        envelope["conversation_id"] = 999  # tamper
        with pytest.raises(ValueError, match="signature verification failed"):
            resolve_call_context(envelope, claimed_user_id=42)

    def test_missing_secret_env_raises_runtime_error(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=1, conversation_id=1)
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("ARTH_MCP_SECRET", None)
            with pytest.raises(RuntimeError, match="ARTH_MCP_SECRET"):
                resolve_call_context(envelope, claimed_user_id=1)

    def test_short_secret_env_raises_runtime_error(self) -> None:
        envelope = make_envelope(TEST_SECRET, user_id=1, conversation_id=1)
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": "short"}):
            with pytest.raises(RuntimeError, match="at least 16 bytes"):
                resolve_call_context(envelope, claimed_user_id=1)


# ---------------------------------------------------------------------------
# get_mcp_secret tests
# ---------------------------------------------------------------------------


class TestGetMcpSecret:
    """Tests for get_mcp_secret."""

    def test_returns_bytes(self) -> None:
        secret = get_mcp_secret()
        assert isinstance(secret, bytes)
        assert secret == TEST_SECRET

    def test_raises_on_missing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("ARTH_MCP_SECRET", None)
            with pytest.raises(RuntimeError, match="not set"):
                get_mcp_secret()

    def test_raises_on_short(self) -> None:
        with patch.dict(os.environ, {"ARTH_MCP_SECRET": "tiny"}):
            with pytest.raises(RuntimeError, match="at least 16 bytes"):
                get_mcp_secret()


# ---------------------------------------------------------------------------
# @mcp_tool decorator tests
# ---------------------------------------------------------------------------


class TestMcpToolDecorator:
    """Tests for the @mcp_tool decorator."""

    def test_valid_call_passes_context_to_body(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext, action: str) -> dict:
            return {"user_id": ctx.user_id, "action": action}

        envelope = make_envelope(TEST_SECRET, user_id=5, conversation_id=2)
        result = my_tool(envelope=envelope, user_id=5, action="create")

        assert result == {"user_id": 5, "action": "create"}

    def test_missing_envelope_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        result = my_tool(user_id=5)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"
        assert "Missing HMAC envelope" in result["message"]

    def test_invalid_envelope_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        wrong_secret = b"wrong-secret-at-least-16-bytes!!"
        envelope = make_envelope(wrong_secret, user_id=5, conversation_id=1)
        result = my_tool(envelope=envelope, user_id=5)

        assert result["error"] is True
        assert result["error_type"] == "auth_error"
        assert "signature verification failed" in result["message"]

    def test_mismatched_user_id_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        envelope = make_envelope(TEST_SECRET, user_id=5, conversation_id=1)
        result = my_tool(envelope=envelope, user_id=99)

        assert result["error"] is True
        assert result["error_type"] == "auth_error"
        assert "mismatch" in result["message"]

    def test_unhandled_exception_returns_tool_error(self) -> None:
        @mcp_tool
        def exploding_tool(*, ctx: CallContext) -> dict:
            raise RuntimeError("something went very wrong")

        envelope = make_envelope(TEST_SECRET, user_id=5, conversation_id=2)
        result = exploding_tool(envelope=envelope, user_id=5)

        assert result["error"] is True
        assert result["error_type"] == "tool_error"
        assert "Internal error" in result["message"]
        assert "exploding_tool" in result["message"]
        # No traceback leaked to caller
        assert "something went very wrong" not in result["message"]

    def test_process_keeps_running_after_exception(self) -> None:
        """After an exception, subsequent calls still work."""

        call_count = {"n": 0}

        @mcp_tool
        def flaky_tool(*, ctx: CallContext, fail: bool = False) -> dict:
            call_count["n"] += 1
            if fail:
                raise ValueError("intentional failure")
            return {"ok": True, "call": call_count["n"]}

        envelope = make_envelope(TEST_SECRET, user_id=1, conversation_id=1)

        # First call fails
        result1 = flaky_tool(envelope=envelope, user_id=1, fail=True)
        assert result1["error"] is True

        # Second call succeeds — process didn't crash
        envelope2 = make_envelope(TEST_SECRET, user_id=1, conversation_id=1)
        result2 = flaky_tool(envelope=envelope2, user_id=1, fail=False)
        assert result2 == {"ok": True, "call": 2}

    def test_decorator_preserves_function_name(self) -> None:
        @mcp_tool
        def my_named_tool(*, ctx: CallContext) -> dict:
            return {}

        assert my_named_tool.__name__ == "my_named_tool"

    def test_extra_kwargs_passed_through(self) -> None:
        @mcp_tool
        def multi_param_tool(
            *, ctx: CallContext, action: str, amount: int, name: str
        ) -> dict:
            return {
                "action": action,
                "amount": amount,
                "name": name,
                "user": ctx.user_id,
            }

        envelope = make_envelope(TEST_SECRET, user_id=7, conversation_id=3)
        result = multi_param_tool(
            envelope=envelope, user_id=7, action="create", amount=100000, name="Retire"
        )

        assert result == {
            "action": "create",
            "amount": 100000,
            "name": "Retire",
            "user": 7,
        }

    def test_runtime_error_from_missing_secret_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        envelope = make_envelope(TEST_SECRET, user_id=1, conversation_id=1)
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("ARTH_MCP_SECRET", None)
            result = my_tool(envelope=envelope, user_id=1)

        assert result["error"] is True
        assert result["error_type"] == "auth_error"


# ---------------------------------------------------------------------------
# _make_error_response tests
# ---------------------------------------------------------------------------


class TestMakeErrorResponse:
    """Tests for the error response builder."""

    def test_structure(self) -> None:
        resp = _make_error_response("auth_error", "bad envelope")
        assert resp == {
            "error": True,
            "error_type": "auth_error",
            "message": "bad envelope",
        }

    def test_tool_error_type(self) -> None:
        resp = _make_error_response("tool_error", "something broke")
        assert resp["error_type"] == "tool_error"
        assert resp["message"] == "something broke"
