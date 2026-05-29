"""Property-based tests for prompt builder round-trip.

Property: ``parse(build(profile, user_text))`` recovers the embedded
identity dict and user_text exactly, for arbitrary user-text input that
doesn't contain the wrapper tags.

The prompt builder now emits an identity-only payload (user_id, optional
name, currency). Domain context is loaded by tools, not embedded in the
prompt — so this test fixtures the storage layer with a simple profile
and only varies the user_text.

Validates: Requirement 14.3, 4.1
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

from hypothesis import given, assume, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from finagent.kiro.prompt_builder import build, parse


# --- Strategies ---

# User text: printable text that doesn't contain the wrapper tags. We exclude
# < and > to keep XML-like parsing well-defined and avoid generating strings
# that would themselves look like wrappers.
_user_text_chars = st.characters(
    whitelist_categories=("L", "N", "P", "S", "Z"),
    blacklist_characters="<>",
)
_user_text_st = st.text(alphabet=_user_text_chars, min_size=1, max_size=200)

# Names: short alphabetic strings.
_name_st = st.text(
    alphabet=st.characters(whitelist_categories=("L",), whitelist_characters=" "),
    min_size=1,
    max_size=40,
)


def _profile_with_name(name: str) -> MagicMock:
    """Build a UserProfile-shaped mock with the given name and no other data."""
    profile = MagicMock()
    profile.name = name
    # Older profiles don't have a currency attribute; the builder treats
    # missing as None and falls back to the default. Mirror that here.
    del profile.currency
    return profile


# --- Property: round-trip invertibility ---


class TestPromptBuilderRoundTripProperty:
    """parse(build(...)) preserves user_id, name (when set), and user_text."""

    @given(user_text=_user_text_st)
    @settings(max_examples=200)
    def test_user_text_round_trips_no_profile(self, user_text: str) -> None:
        """With no profile, user_text survives build → parse."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        # User: marker collision — if user_text starts with "User:", parse
        # could over-match. The build/parse contract assumes well-formed
        # system-controlled inputs.
        assume(not user_text.lstrip().startswith("User:"))
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        with patch("finagent.kiro.prompt_builder.load_profile", return_value=None):
            wrapped = build(user_id=1, conversation_id=1, user_text=user_text)

        parsed = parse(wrapped)
        assert parsed["user_text"] == user_text
        assert parsed["profile"]["user_id"] == 1
        assert parsed["profile"]["currency"] == "INR"

    @given(user_text=_user_text_st, name=_name_st)
    @settings(max_examples=200)
    def test_user_text_and_name_round_trip(
        self, user_text: str, name: str
    ) -> None:
        """With a profile name set, both user_text and name survive."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        assume(not user_text.lstrip().startswith("User:"))
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)
        assume(name.strip() == name)
        assume(len(name.strip()) > 0)

        with patch(
            "finagent.kiro.prompt_builder.load_profile",
            return_value=_profile_with_name(name),
        ):
            wrapped = build(user_id=1, conversation_id=1, user_text=user_text)

        parsed = parse(wrapped)
        assert parsed["user_text"] == user_text
        assert parsed["profile"]["user_id"] == 1
        assert parsed["profile"]["name"] == name


class TestPromptBuilderStructuralInvariants:
    """The wrapped form is well-formed regardless of user_text content."""

    @given(user_text=_user_text_st)
    @settings(max_examples=200)
    def test_wrapped_form_contains_required_tags(self, user_text: str) -> None:
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        with patch("finagent.kiro.prompt_builder.load_profile", return_value=None):
            wrapped = build(user_id=1, conversation_id=1, user_text=user_text)

        assert "<context>" in wrapped
        assert "</context>" in wrapped
        assert "<profile>" in wrapped
        assert "</profile>" in wrapped
        assert "User:" in wrapped
        # The pre-shrink builder emitted a <system> block. The new builder
        # must not — soul / steering / skills carry that content.
        assert "<system>" not in wrapped

    @given(user_text=_user_text_st)
    @settings(max_examples=200)
    def test_parse_is_deterministic(self, user_text: str) -> None:
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        assume(not user_text.lstrip().startswith("User:"))
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        with patch("finagent.kiro.prompt_builder.load_profile", return_value=None):
            wrapped = build(user_id=1, conversation_id=1, user_text=user_text)

        assert parse(wrapped) == parse(wrapped)
