"""Tests for orchestrator and app boot.

Verifies:
- The FastAPI app loads correctly.
- Expected routes are registered.
"""
import pytest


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
