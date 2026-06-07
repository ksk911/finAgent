"""Unit tests for the knowledge_search MCP tool.

Tests the tool against a real knowledge base at:
/Users/jhsuraj/Desktop/external/arth-knowledge-repo/knowledge

Validates: knowledge_search tool actions (domains, topics, search, read)
"""

import logging
import os

import pytest

# Point to the real knowledge repo
os.environ["KNOWLEDGE_BASE_PATH"] = "/Users/jhsuraj/Desktop/external/arth-knowledge-repo/knowledge"
os.environ["DEV_MODE"] = "1"

from finagent.mcp_server.context import CallContext
from finagent.mcp_server.tools.knowledge_search import knowledge_search


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ctx():
    """Create a test CallContext."""
    adapter = logging.LoggerAdapter(
        logging.getLogger("test"), extra={"user_id": 1}
    )
    return CallContext(user_id=1, log=adapter)


# ---------------------------------------------------------------------------
# Tests: domains action
# ---------------------------------------------------------------------------


class TestDomains:
    def test_lists_available_domains(self):
        result = knowledge_search(action="domains", user_id=1)
        assert "error" not in result
        assert "domains" in result
        assert "nps" in result["domains"]
        assert "agent_summary" in result

    def test_domains_shows_article_count(self):
        result = knowledge_search(action="domains", user_id=1)
        assert "articles" in result["agent_summary"]


# ---------------------------------------------------------------------------
# Tests: topics action
# ---------------------------------------------------------------------------


class TestTopics:
    def test_lists_nps_topics(self):
        result = knowledge_search(action="topics", domain="nps", user_id=1)
        assert "error" not in result
        assert "topics" in result
        assert len(result["topics"]) > 0
        assert result["domain"] == "nps"

    def test_topic_has_path_and_title(self):
        result = knowledge_search(action="topics", domain="nps", user_id=1)
        topic = result["topics"][0]
        assert "path" in topic
        assert "title" in topic
        assert topic["path"].endswith(".md")

    def test_invalid_domain_returns_error(self):
        result = knowledge_search(action="topics", domain="nonexistent", user_id=1)
        assert result["error"] is True
        assert result["error_type"] == "not_found"

    def test_missing_domain_returns_error(self):
        result = knowledge_search(action="topics", domain=None, user_id=1)
        assert result["error"] is True
        assert result["error_type"] == "validation_error"


# ---------------------------------------------------------------------------
# Tests: search action
# ---------------------------------------------------------------------------


class TestSearch:
    def test_search_withdrawal(self):
        result = knowledge_search(
            action="search", domain="nps", query="withdrawal", user_id=1
        )
        assert "error" not in result
        assert "articles" in result
        assert result["count"] > 0
        assert result["domain"] == "nps"

    def test_search_tax(self):
        result = knowledge_search(
            action="search", domain="nps", query="tax benefits deduction", user_id=1
        )
        assert "error" not in result
        assert result["count"] > 0

    def test_search_annuity(self):
        result = knowledge_search(
            action="search", domain="nps", query="annuity", user_id=1
        )
        assert "error" not in result
        assert result["count"] > 0

    def test_search_returns_content(self):
        result = knowledge_search(
            action="search", domain="nps", query="withdrawal", user_id=1
        )
        article = result["articles"][0]
        assert "path" in article
        assert "content" in article
        assert len(article["content"]) > 0

    def test_search_no_results(self):
        result = knowledge_search(
            action="search", domain="nps", query="xyznonexistent123", user_id=1
        )
        assert result["error"] is True
        assert result["error_type"] == "not_found"

    def test_search_missing_query_returns_error(self):
        result = knowledge_search(
            action="search", domain="nps", query=None, user_id=1
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"

    def test_search_limit_respected(self):
        result = knowledge_search(
            action="search", domain="nps", query="nps", user_id=1, limit=2
        )
        if "error" not in result:
            assert result["count"] <= 2

    def test_search_vatsalya(self):
        result = knowledge_search(
            action="search", domain="nps", query="vatsalya", user_id=1
        )
        assert "error" not in result
        assert result["count"] > 0


# ---------------------------------------------------------------------------
# Tests: read action
# ---------------------------------------------------------------------------


class TestRead:
    def test_read_existing_file(self):
        # First get a valid file path from topics
        topics = knowledge_search(action="topics", domain="nps", user_id=1)
        file_path = topics["topics"][0]["path"]

        result = knowledge_search(
            action="read", domain="nps", file_path=file_path, user_id=1
        )
        assert "error" not in result
        assert "content" in result
        assert len(result["content"]) > 0
        assert result["domain"] == "nps"

    def test_read_nonexistent_file(self):
        result = knowledge_search(
            action="read", domain="nps", file_path="does-not-exist.md", user_id=1
        )
        assert result["error"] is True
        assert result["error_type"] == "not_found"

    def test_read_missing_file_path_returns_error(self):
        result = knowledge_search(
            action="read", domain="nps", file_path=None, user_id=1
        )
        assert result["error"] is True
        assert result["error_type"] == "validation_error"

    def test_read_path_traversal_blocked(self):
        """Ensure ../../../etc/passwd style paths are blocked."""
        result = knowledge_search(
            action="read", domain="nps", file_path="../../etc/passwd", user_id=1
        )
        assert result["error"] is True


# ---------------------------------------------------------------------------
# Tests: auth
# ---------------------------------------------------------------------------


class TestAuth:
    def test_missing_user_id_returns_auth_error(self):
        result = knowledge_search(action="domains", user_id=None)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_user_id_returns_auth_error(self):
        result = knowledge_search(action="domains", user_id=0)
        assert result["error"] is True
        assert result["error_type"] == "auth_error"

    def test_invalid_action_returns_validation_error(self):
        result = knowledge_search(action="invalid", user_id=1)
        assert result["error"] is True
        assert result["error_type"] == "validation_error"
