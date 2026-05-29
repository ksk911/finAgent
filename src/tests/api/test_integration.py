"""Integration tests: full pipeline upload → store → chat."""
import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from pathlib import Path

from fastapi.testclient import TestClient

from finagent.main import app


@pytest.fixture(autouse=True)
def skip_enrichment(monkeypatch):
    monkeypatch.setattr("finagent.api.holdings.enrich_holdings", lambda h: h)


@pytest.fixture
def client():
    return TestClient(app)


def _mock_casparser_data():
    """Fake casparser output matching real pydantic structure."""
    m = MagicMock
    tx1 = m(date="15-Jan-2026", description="SIP", amount=5000, units=100.5, nav=49.75, balance=100.5, type="PURCHASE", dividend_rate=None)
    tx2 = m(date="15-Feb-2026", description="SIP", amount=5000, units=98.2, nav=50.92, balance=198.7, type="PURCHASE", dividend_rate=None)
    valuation = m(nav=51.23, value=10179.4, cost=10000.0, date=None)
    scheme = m(scheme="Test Fund - Direct Growth", isin="INF123", amfi="999999",
               rta="CAMS", open=0, close=198.7, close_calculated=198.7,
               valuation=valuation, transactions=[tx1, tx2],
               advisor=None, rta_code=None, type=None, nominees=None)
    folio = m(folio="F12345", amc="Test AMC", schemes=[scheme], PAN=None, KYC=None, PANKYC=None)
    cas_data = m(folios=[folio], cas_type="DETAILED", file_type="CAMS",
                 statement_period=m(from_date="2025-01-01", to_date="2026-03-31"),
                 investor_info=m(name="Test User", email="test@test.com", mobile="", address=""))
    return cas_data


class TestChatPipeline:
    def test_chat_with_no_data(self, client):
        # Mock the ACP path to return a simple text response.
        async def _fake_acp_chat(user_id, query):
            return "I can help you with expense ratios once you upload your portfolio."

        with patch("finagent.api.chat._acp_chat", new_callable=AsyncMock,
                   side_effect=_fake_acp_chat):
            resp = client.post("/chat", data={"query": "What are my expense ratios?"})
        data = resp.json()
        assert data["status"] == "ok"
        assert len(data["response"]) > 0  # ACP agent responds
