"""Tests for MF holdings storage CRUD and NAV cache."""
import pytest

from finagent.models.mf import MFHolding
from finagent.storage import save_holdings, load_holdings, clear_holdings, save_nav_cache, get_cached_nav


class TestHoldingsCRUD:
    """Holdings save/load/clear operations."""

    def _make_holding(self, name="Test Fund", folio="F1"):
        return MFHolding(scheme_name=name, folio=folio, amc="Test AMC",
                         current_value=50000, expense_ratio=0.01)

    def test_save_and_load(self):
        h = self._make_holding()
        save_holdings([h], user_id=1)
        loaded = load_holdings(user_id=1)
        assert len(loaded) == 1
        assert loaded[0].scheme_name == "Test Fund"
        assert loaded[0].current_value == 50000

    def test_upsert_replaces_by_folio(self):
        """Second save with same folio+scheme replaces the first."""
        h1 = self._make_holding(name="Fund A", folio="F1")
        save_holdings([h1], user_id=1)
        h2 = MFHolding(scheme_name="Fund A", folio="F1", amc="Test", current_value=60000)
        save_holdings([h2], user_id=1)
        loaded = load_holdings(user_id=1)
        assert len(loaded) == 1
        assert loaded[0].current_value == 60000

    def test_multiple_holdings(self):
        save_holdings([
            self._make_holding("Fund A", "F1"),
            self._make_holding("Fund B", "F2"),
        ], user_id=1)
        assert len(load_holdings(user_id=1)) == 2

    def test_clear(self):
        save_holdings([self._make_holding()], user_id=1)
        clear_holdings(user_id=1)
        assert len(load_holdings(user_id=1)) == 0


class TestNAVCache:
    """NAV cache read/write."""

    def test_save_and_retrieve(self):
        save_nav_cache("120503", 45.67, "Axis Bluechip", 0.005)
        cached = get_cached_nav("120503")
        assert cached["nav"] == 45.67
        assert cached["expense_ratio"] == 0.005

    def test_cache_miss_returns_none(self):
        assert get_cached_nav("nonexistent") is None
