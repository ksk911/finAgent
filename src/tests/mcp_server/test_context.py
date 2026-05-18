"""Unit tests for finagent.mcp_server.context.

Covers:
- resolve_context_from_env: valid user_id returns context; missing user_id rejected;
  invalid user_id rejected.
- @mcp_tool decorator: auth failure returns structured error; unhandled exception
  inside the tool body produces a structured error and the process keeps running.

Validates: Requirement 6.2, 6.3, 6.4, 10.2
"""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from finagent.mcp_server.context import (
    CallContext,
    _make_error_response,
    mcp_tool,
    resolve_context_from_env,
)


# ---------------------------------------------------------------------------
# resolve_context_from_env tests
# ---------------------------------------------------------------------------


class TestResolveContextFromEnv:
    """Tests for resolve_context_from_env."""

    def test_valid_user_id_returns_context(self) -> None:
        ctx = resolve_context_from_env(user_id=42)

        assert isinstance(ctx, CallContext)
        assert ctx.user_id == 42
        assert ctx.log is not None

    def test_context_logger_has_bound_fields(self) -> None:
        with patch.dict(os.environ, {"ARTH_CONVERSATION_ID": "7"}):
            ctx = resolve_context_from_env(user_id=10)

        assert ctx.log.extra["user_id"] == 10
        assert ctx.log.extra["conversation_id"] == 7

    def test_conversation_id_from_env(self) -> None:
        with patch.dict(os.environ, {"ARTH_CONVERSATION_ID": "99"}):
            ctx = resolve_context_from_env(user_id=1)
        assert ctx.conversation_id == 99

    def test_conversation_id_defaults_to_zero(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ARTH_CONVERSATION_ID", None)
            ctx = resolve_context_from_env(user_id=1)
        assert ctx.conversation_id == 0

    def test_none_user_id_rejected(self) -> None:
        with pytest.raises(RuntimeError, match="user_id is required"):
            resolve_context_from_env(user_id=None)

    def test_zero_user_id_rejected(self) -> None:
        with pytest.raises(RuntimeError, match="positive integer"):
            resolve_context_from_env(user_id=0)

    def test_negative_user_id_rejected(self) -> None:
        with pytest.raises(RuntimeError, match="positive integer"):
            resolve_context_from_env(user_id=-1)

    def test_non_int_user_id_rejected(self) -> None:
        with pytest.raises(RuntimeError, match="positive integer"):
            resolve_context_from_env(user_id="hello")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# @mcp_tool decorator tests
# ---------------------------------------------------------------------------


class TestMcpToolDecorator:
    """Tests for the @mcp_tool decorator (env-based auth)."""

    def test_valid_call_passes_context_to_body(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext, action: str) -> dict:
            return {"user_id": ctx.user_id, "action": action}

        result = my_tool(user_id=5, action="create")

        assert result == {"user_id": 5, "action": "create"}

    def test_missing_user_id_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        result = my_tool(user_id=None)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_user_id_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        result = my_tool(user_id=0)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_negative_user_id_returns_auth_error(self) -> None:
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        result = my_tool(user_id=-1)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_unhandled_exception_returns_tool_error(self) -> None:
        @mcp_tool
        def exploding_tool(*, ctx: CallContext) -> dict:
            raise RuntimeError("something went very wrong")

        result = exploding_tool(user_id=5)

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

        # First call fails
        result1 = flaky_tool(user_id=1, fail=True)
        assert result1["error"] is True

        # Second call succeeds — process didn't crash
        result2 = flaky_tool(user_id=1, fail=False)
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

        result = multi_param_tool(
            user_id=7, action="create", amount=100000, name="Retire"
        )

        assert result == {
            "action": "create",
            "amount": 100000,
            "name": "Retire",
            "user": 7,
        }

    def test_envelope_kwarg_is_silently_ignored(self) -> None:
        """If the LLM passes envelope, it's stripped without error (backward compat)."""
        @mcp_tool
        def my_tool(*, ctx: CallContext) -> dict:
            return {"ok": True}

        result = my_tool(envelope={"fake": "envelope"}, user_id=1)
        assert result == {"ok": True}


# ---------------------------------------------------------------------------
# _make_error_response tests
# ---------------------------------------------------------------------------


class TestMakeErrorResponse:
    """Tests for the error response builder."""

    def test_structure(self) -> None:
        resp = _make_error_response("auth_error", "bad request")
        assert resp == {
            "error": True,
            "error_type": "auth_error",
            "message": "bad request",
        }

    def test_tool_error_type(self) -> None:
        resp = _make_error_response("tool_error", "something broke")
        assert resp["error_type"] == "tool_error"
        assert resp["message"] == "something broke"
