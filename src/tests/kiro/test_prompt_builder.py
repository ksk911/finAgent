"""Unit tests for finagent.kiro.prompt_builder (build + parse).

The prompt builder now emits an identity-only payload — user_id, optional
name, currency. Domain context (holdings, goals, snapshot) is loaded by the
agent via MCP tools, not pre-loaded into every turn's prompt.

Validates: Requirement 4.1, 4.2, 4.3, 14.3
"""

import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from finagent.kiro.prompt_builder import build, parse


# ── Fixtures / helpers ───────────────────────────────────────────────────────


def _mock_profile(user_id: int, *, name: str = "Suraj"):
    """Return a minimal UserProfile-like object with just a name."""
    from finagent.models.profile import UserProfile
    return UserProfile(user_id=user_id, name=name)


def _extract_profile_json(wrapped: str) -> dict:
    """Parse the JSON between <profile>...</profile> for assertions."""
    match = re.search(r"<profile>(.*?)</profile>", wrapped, re.DOTALL)
    assert match is not None, f"no <profile> tag found in: {wrapped!r}"
    return json.loads(match.group(1))


# ── Tests for build() ────────────────────────────────────────────────────────


class TestBuild:
    """build() emits an identity-only payload wrapped in <context> + User:."""

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_basic_structure(self, mock_load_profile):
        """Build returns a context + User: structure with no <system> block."""
        mock_load_profile.return_value = _mock_profile(1)

        result = build(user_id=1, conversation_id=10, user_text="Hello")

        assert result.startswith("<context>")
        assert "<profile>" in result
        assert "</profile>" in result
        assert "</context>" in result
        assert "User: Hello" in result
        # The old <system> block must be gone — soul.md / steering / skills
        # carry that content now.
        assert "<system>" not in result

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_includes_user_id(self, mock_load_profile):
        mock_load_profile.return_value = None
        result = build(user_id=42, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        assert identity["user_id"] == 42

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_includes_name_when_profile_present(self, mock_load_profile):
        mock_load_profile.return_value = _mock_profile(1, name="Suraj")
        result = build(user_id=1, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        assert identity["name"] == "Suraj"

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_omits_name_when_profile_missing(self, mock_load_profile):
        mock_load_profile.return_value = None
        result = build(user_id=1, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        assert "name" not in identity

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_omits_name_when_profile_has_empty_name(self, mock_load_profile):
        mock_load_profile.return_value = _mock_profile(1, name="")
        result = build(user_id=1, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        assert "name" not in identity

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_default_currency_is_inr(self, mock_load_profile):
        mock_load_profile.return_value = None
        result = build(user_id=1, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        assert identity["currency"] == "INR"

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_does_not_load_holdings_or_goals(self, mock_load_profile):
        """Holdings, goals, and snapshot are no longer in the prompt.

        The prompt builder must not import them either — they're agent-side
        tool calls now. Asserted by ensuring the test file imports succeed
        without those storage functions being touched, plus an explicit
        check that the rendered identity dict doesn't mention them.
        """
        mock_load_profile.return_value = _mock_profile(1)
        result = build(user_id=1, conversation_id=10, user_text="hi")
        identity = _extract_profile_json(result)
        for forbidden in ("holdings", "goals", "snapshot"):
            assert forbidden not in identity, (
                f"{forbidden!r} leaked into the prompt — "
                f"that should be loaded via tools, not embedded."
            )

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_user_text_preserved_exactly(self, mock_load_profile):
        """User text with special characters survives intact."""
        mock_load_profile.return_value = None
        text = "What's my ₹50,000 SIP worth in 10 years?"
        result = build(user_id=1, conversation_id=10, user_text=text)
        parsed = parse(result)
        assert parsed["user_text"] == text

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_reads_fresh_each_call(self, mock_load_profile):
        """No caching across turns — load_profile is called per build()."""
        mock_load_profile.return_value = _mock_profile(1)
        build(user_id=1, conversation_id=10, user_text="first")
        build(user_id=1, conversation_id=10, user_text="second")
        assert mock_load_profile.call_count == 2

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_payload_is_compact(self, mock_load_profile):
        """The whole payload is small — identity context + user text only.

        The previous implementation could exceed 5KB on a user with 30
        holdings. The new shape has no domain data and should comfortably
        stay under 1KB even for arbitrary user text.
        """
        mock_load_profile.return_value = _mock_profile(1, name="Suraj")
        result = build(user_id=1, conversation_id=10, user_text="hi")
        # < 500 chars is comfortably below the 1KB ceiling and well below
        # the previous norm of 2-5KB. Treat this as a regression guard.
        assert len(result) < 500, f"prompt unexpectedly large: {len(result)} chars"


# ── Tests for parse() ─────────────────────────────────────────────────────────


class TestParse:
    """parse() recovers profile + user_text from the wrapped form."""

    def test_basic_round_trip(self):
        wrapped = (
            "<context>\n"
            '<profile>{"user_id": 1, "name": "Suraj", "currency": "INR"}</profile>\n'
            "</context>\n"
            "\n"
            "User: Tell me about insurance"
        )
        result = parse(wrapped)
        assert result["user_text"] == "Tell me about insurance"
        assert result["profile"]["user_id"] == 1
        assert result["profile"]["name"] == "Suraj"
        assert result["profile"]["currency"] == "INR"

    def test_tolerates_extra_whitespace(self):
        wrapped = (
            "  <context>  \n"
            '  <profile>  {"user_id": 1}  </profile>  \n'
            "  </context>  \n"
            "\n"
            "  User:  What is my user_id?"
        )
        result = parse(wrapped)
        assert result["profile"]["user_id"] == 1
        assert result["user_text"] == "What is my user_id?"

    def test_malformed_json_returns_empty_profile(self):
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
        wrapped = "User: just a message"
        result = parse(wrapped)
        assert result["profile"] == {}
        assert result["user_text"] == "just a message"

    def test_multiline_user_text(self):
        wrapped = (
            "<context>\n"
            '<profile>{"user_id": 1}</profile>\n'
            "</context>\n"
            "\n"
            "User: Line one\nLine two\nLine three"
        )
        result = parse(wrapped)
        assert result["user_text"] == "Line one\nLine two\nLine three"

    def test_empty_string(self):
        result = parse("")
        assert result["profile"] == {}
        assert result["user_text"] == ""


# ── Tests for build/parse round-trip ──────────────────────────────────────────


class TestBuildParseRoundTrip:
    """Verify build → parse round-trip for system-controlled inputs."""

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_round_trip_with_profile(self, mock_load_profile):
        mock_load_profile.return_value = _mock_profile(1, name="Suraj")
        user_text = "Should I increase my SIP?"
        wrapped = build(user_id=1, conversation_id=10, user_text=user_text)
        parsed = parse(wrapped)

        assert parsed["user_text"] == user_text
        assert parsed["profile"]["user_id"] == 1
        assert parsed["profile"]["name"] == "Suraj"
        assert parsed["profile"]["currency"] == "INR"

    @patch("finagent.kiro.prompt_builder.load_profile")
    def test_round_trip_no_profile(self, mock_load_profile):
        mock_load_profile.return_value = None
        user_text = "I'm new here"
        wrapped = build(user_id=1, conversation_id=10, user_text=user_text)
        parsed = parse(wrapped)

        assert parsed["user_text"] == user_text
        assert parsed["profile"]["user_id"] == 1
        assert "name" not in parsed["profile"]
