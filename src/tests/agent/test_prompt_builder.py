"""Unit tests for finagent.agent.prompt_builder (build + parse).

Validates: Requirement 4.1, 4.2, 4.3, 14.3
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from finagent.agent.prompt_builder import build, parse, _profile_to_dict


# ── Fixtures / helpers ───────────────────────────────────────────────────────


def _mock_profile(user_id):
    """Return a minimal UserProfile-like object."""
    from finagent.models.profile import UserProfile
    return UserProfile(
        user_id=user_id,
        name="Suraj",
        age=30,
        monthly_income=285000,
        occupation="Engineer",
    )


def _mock_goals(user_id):
    """Return a list of Goal objects."""
    from finagent.models.goal import Goal
    return [
        Goal(
            id=1,
            user_id=user_id,
            name="Retirement",
            template="retirement",
            target_amount=10_000_000,
            target_date="2055-01-01",
            growth_rate=0.12,
        ),
    ]


def _mock_holdings(user_id):
    """Return a list of MFHolding objects."""
    from finagent.models.mf import MFHolding
    return [
        MFHolding(
            scheme_name="Axis Bluechip Fund",
            folio="F001",
            amc="Axis",
            current_value=500000,
            invested_value=400000,
            units=1200.5,
            xirr=0.14,
            category="Equity - Large Cap",
        ),
    ]


# ── Tests for build() ────────────────────────────────────────────────────────


class TestBuild:
    """Tests for the build() function."""

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_basic_structure(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Build returns the expected XML-wrapped structure."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = _mock_goals(1)
        mock_holdings.return_value = _mock_holdings(1)
        mock_snapshot.return_value = "Saving 30% of income."

        result = build(user_id=1, conversation_id=10, user_text="Hello")

        assert result.startswith("<context>")
        assert "<profile>" in result
        assert "</profile>" in result
        assert "</context>" in result
        assert "User: Hello" in result

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_profile_json_is_valid(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """The profile section contains valid JSON."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        result = build(user_id=1, conversation_id=10, user_text="Hi")

        # Extract JSON between <profile> tags
        import re
        match = re.search(r"<profile>(.*?)</profile>", result, re.DOTALL)
        assert match is not None
        data = json.loads(match.group(1))
        assert "profile" in data
        assert data["profile"]["name"] == "Suraj"

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_includes_goals(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Goals appear in the profile JSON when present."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = _mock_goals(1)
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        result = build(user_id=1, conversation_id=10, user_text="goals?")
        parsed = parse(result)
        assert "goals" in parsed["profile"]
        assert parsed["profile"]["goals"][0]["name"] == "Retirement"

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_includes_holdings(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Holdings appear in the profile JSON when present."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = []
        mock_holdings.return_value = _mock_holdings(1)
        mock_snapshot.return_value = None

        result = build(user_id=1, conversation_id=10, user_text="portfolio")
        parsed = parse(result)
        assert "holdings" in parsed["profile"]
        assert parsed["profile"]["holdings"][0]["scheme_name"] == "Axis Bluechip Fund"

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_includes_snapshot(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Snapshot appears in the profile JSON when present."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = "You're saving 30% of income."

        result = build(user_id=1, conversation_id=10, user_text="summary")
        parsed = parse(result)
        assert parsed["profile"]["snapshot"] == "You're saving 30% of income."

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_no_profile_returns_empty(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """When no profile exists, profile dict is empty."""
        mock_profile.return_value = None
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        result = build(user_id=1, conversation_id=10, user_text="hello")
        parsed = parse(result)
        assert parsed["profile"]["profile"] == {}
        assert parsed["user_text"] == "hello"

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_user_text_preserved_exactly(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """User text with special characters is preserved."""
        mock_profile.return_value = None
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        text = "What's my ₹50,000 SIP worth in 10 years?"
        result = build(user_id=1, conversation_id=10, user_text=text)
        parsed = parse(result)
        assert parsed["user_text"] == text

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_reads_fresh_each_call(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Each call reads from storage — no caching across turns."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        build(user_id=1, conversation_id=10, user_text="first")
        build(user_id=1, conversation_id=10, user_text="second")

        # load_profile called twice (once per build)
        assert mock_profile.call_count == 2


# ── Tests for parse() ─────────────────────────────────────────────────────────


class TestParse:
    """Tests for the parse() function."""

    def test_basic_round_trip(self):
        """parse(build(...)) recovers profile and user_text."""
        wrapped = (
            "<context>\n"
            '<profile>{"profile": {"name": "Suraj"}, "snapshot": "Good"}</profile>\n'
            "</context>\n"
            "\n"
            "User: Tell me about insurance"
        )
        result = parse(wrapped)
        assert result["user_text"] == "Tell me about insurance"
        assert result["profile"]["profile"]["name"] == "Suraj"
        assert result["profile"]["snapshot"] == "Good"

    def test_tolerates_extra_whitespace(self):
        """Parser is lenient on whitespace around tags."""
        wrapped = (
            "  <context>  \n"
            "  <profile>  {\"profile\": {\"age\": 30}}  </profile>  \n"
            "  </context>  \n"
            "\n"
            "  User:  What is my age?"
        )
        result = parse(wrapped)
        assert result["profile"]["profile"]["age"] == 30
        assert result["user_text"] == "What is my age?"

    def test_tolerates_absent_snapshot(self):
        """Parser works when snapshot key is missing from profile JSON."""
        wrapped = (
            "<context>\n"
            '<profile>{"profile": {"name": "Test"}}</profile>\n'
            "</context>\n"
            "\n"
            "User: hi"
        )
        result = parse(wrapped)
        assert "snapshot" not in result["profile"]
        assert result["user_text"] == "hi"

    def test_malformed_json_returns_empty_profile(self):
        """Malformed JSON in profile tag returns empty dict."""
        wrapped = (
            "<context>\n"
            "<profile>not valid json{{{</profile>\n"
            "</context>\n"
            "\n"
            "User: test"
        )
        result = parse(wrapped)
        assert result["profile"] == {}
        assert result["user_text"] == "test"

    def test_missing_context_returns_empty(self):
        """Missing context block returns empty profile."""
        wrapped = "User: just a message"
        result = parse(wrapped)
        assert result["profile"] == {}
        assert result["user_text"] == "just a message"

    def test_multiline_user_text(self):
        """Multi-line user text is captured fully."""
        wrapped = (
            "<context>\n"
            '<profile>{"profile": {}}</profile>\n'
            "</context>\n"
            "\n"
            "User: Line one\nLine two\nLine three"
        )
        result = parse(wrapped)
        assert result["user_text"] == "Line one\nLine two\nLine three"

    def test_empty_string(self):
        """Empty input returns defaults."""
        result = parse("")
        assert result["profile"] == {}
        assert result["user_text"] == ""


# ── Tests for build/parse round-trip ──────────────────────────────────────────


class TestBuildParseRoundTrip:
    """Verify build → parse round-trip for system-controlled inputs."""

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_round_trip_with_full_context(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Full context survives build → parse."""
        mock_profile.return_value = _mock_profile(1)
        mock_goals.return_value = _mock_goals(1)
        mock_holdings.return_value = _mock_holdings(1)
        mock_snapshot.return_value = "Saving 30%."

        user_text = "Should I increase my SIP?"
        wrapped = build(user_id=1, conversation_id=10, user_text=user_text)
        parsed = parse(wrapped)

        assert parsed["user_text"] == user_text
        assert parsed["profile"]["profile"]["name"] == "Suraj"
        assert parsed["profile"]["goals"][0]["name"] == "Retirement"
        assert parsed["profile"]["holdings"][0]["scheme_name"] == "Axis Bluechip Fund"
        assert parsed["profile"]["snapshot"] == "Saving 30%."

    @patch("finagent.agent.prompt_builder.get_latest_snapshot")
    @patch("finagent.agent.prompt_builder.load_holdings")
    @patch("finagent.agent.prompt_builder.load_goals")
    @patch("finagent.agent.prompt_builder.load_profile")
    def test_round_trip_empty_context(self, mock_profile, mock_goals, mock_holdings, mock_snapshot):
        """Empty context (new user) survives build → parse."""
        mock_profile.return_value = None
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        user_text = "I'm new here"
        wrapped = build(user_id=1, conversation_id=10, user_text=user_text)
        parsed = parse(wrapped)

        assert parsed["user_text"] == user_text
        assert parsed["profile"]["profile"] == {}
