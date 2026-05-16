"""Tests for orchestrator — post-Milestone D (legacy dispatch removed).

The legacy `handle_query` and `handle_query_stream` functions have been removed.
All chat turns now flow through the ACP path. This test module verifies:
- The remaining helpers in engine.py still work.
- The FastAPI app still loads correctly.
"""
import pytest
from unittest.mock import patch, AsyncMock

from finagent.orchestrator.engine import (
    _maybe_suggest_emergency_fund,
    _build_profile_context,
    _extraction_hint,
)


class TestLegacyHelpers:
    """Verify helpers moved/retained in engine.py still work."""

    def test_build_profile_context_empty(self):
        """Empty profile returns empty JSON and hint."""
        ctx_json, hint = _build_profile_context(None, 0)
        assert ctx_json == "{}"
        assert "No profile data" in hint

    def test_extraction_hint_empty(self):
        """Empty extractions returns empty string."""
        assert _extraction_hint({}) == ""

    def test_extraction_hint_with_numbers(self):
        """Numeric extractions produce a hint string."""
        hint = _extraction_hint({"income": 100000, "expenses": 50000})
        assert "income" in hint
        assert "100000" in hint


class TestAPIImport:
    """Verify FastAPI app loads and expected routes are registered."""

    def test_app_imports(self):
        from finagent.main import app
        assert app.title == "FinAgent"

    def test_routes_exist(self):
        from finagent.main import app
        routes = [r.path for r in app.routes]
        assert "/" in routes
        assert "/upload" in routes
        assert "/chat" in routes
        assert "/holdings" in routes
