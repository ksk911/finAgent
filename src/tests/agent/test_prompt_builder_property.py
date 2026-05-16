"""Property-based tests for prompt builder round-trip.

Property 3: Prompt builder is invertible on system-controlled inputs
- For arbitrary profile: dict[str, str] (small alphabets, no '<' or '>' in
  values to keep parsing well-defined) and user_text: str (printable, no
  '<context>' substring), parse(build(...)) returns a result whose embedded
  profile and user_text equal the inputs.

Validates: Requirement 14.3, 4.1
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

from hypothesis import given, assume, settings
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from finagent.agent.prompt_builder import build, parse


# --- Strategies ---

# Characters safe for profile values: printable ASCII excluding < and >
# to keep XML-like parsing well-defined.
_safe_chars = st.characters(
    whitelist_categories=("L", "N", "P", "S", "Z"),
    blacklist_characters="<>",
)

# Profile keys: short alphabetic strings (realistic field names)
_profile_keys = st.text(
    alphabet=st.characters(whitelist_categories=("L",), whitelist_characters="_"),
    min_size=1,
    max_size=20,
)

# Profile values: strings without < or > to avoid breaking XML-like tags
_profile_values = st.text(alphabet=_safe_chars, min_size=0, max_size=100)

# Profile dicts: small dictionaries with safe keys and values
_profile_dicts = st.dictionaries(
    keys=_profile_keys,
    values=_profile_values,
    min_size=0,
    max_size=10,
)

# User text: printable text that does NOT contain the '<context>' substring
# (which would confuse the parser).
_user_text_chars = st.characters(
    whitelist_categories=("L", "N", "P", "S", "Z"),
    blacklist_characters="<>",
)
_user_text_st = st.text(alphabet=_user_text_chars, min_size=1, max_size=200)


# --- Helpers ---


def _build_with_profile(profile_dict: dict[str, str], user_text: str) -> str:
    """Call build() with mocked storage that returns the given profile dict.

    We mock the storage layer to inject our generated profile data directly,
    bypassing the DB. This isolates the test to the build/parse logic.
    """
    # The build function calls _profile_to_dict which reads from storage.
    # We mock the four storage functions to return controlled data.
    with (
        patch("finagent.agent.prompt_builder.load_profile") as mock_profile,
        patch("finagent.agent.prompt_builder.load_goals") as mock_goals,
        patch("finagent.agent.prompt_builder.load_holdings") as mock_holdings,
        patch("finagent.agent.prompt_builder.get_latest_snapshot") as mock_snapshot,
    ):
        # Create a mock profile object that asdict() can handle
        mock_obj = MagicMock()
        mock_obj.__class__.__name__ = "UserProfile"

        # We'll patch _profile_to_dict directly to return our controlled dict
        # This is cleaner than trying to mock dataclass asdict behavior
        mock_profile.return_value = None
        mock_goals.return_value = []
        mock_holdings.return_value = []
        mock_snapshot.return_value = None

        # Instead of going through the full _profile_to_dict, we patch it
        # to return exactly our test profile dict
        with patch("finagent.agent.prompt_builder._profile_to_dict") as mock_ptd:
            mock_ptd.return_value = {"profile": profile_dict}
            return build(user_id=1, conversation_id=1, user_text=user_text)


# --- Property 3: Round-trip invertibility ---


class TestPromptBuilderRoundTripProperty:
    """Property: build → parse round-trip preserves profile and user_text."""

    @given(profile=_profile_dicts, user_text=_user_text_st)
    @settings(max_examples=300)
    def test_parse_recovers_profile_and_user_text(
        self, profile: dict[str, str], user_text: str
    ) -> None:
        """parse(build(profile, user_text)) recovers both inputs exactly."""
        # Filter out user_text that contains substrings that would confuse parsing
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        # User text must not start with whitespace-only (strip in parse would lose it)
        assume(user_text.strip() == user_text)
        # User text must not be empty after strip
        assume(len(user_text.strip()) > 0)

        wrapped = _build_with_profile(profile, user_text)
        parsed = parse(wrapped)

        # The profile dict should be recovered exactly
        assert parsed["profile"]["profile"] == profile
        # The user text should be recovered exactly
        assert parsed["user_text"] == user_text

    @given(profile=_profile_dicts, user_text=_user_text_st)
    @settings(max_examples=300)
    def test_wrapped_form_contains_context_tags(
        self, profile: dict[str, str], user_text: str
    ) -> None:
        """The wrapped form always contains the expected structural tags."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        wrapped = _build_with_profile(profile, user_text)

        assert "<context>" in wrapped
        assert "</context>" in wrapped
        assert "<profile>" in wrapped
        assert "</profile>" in wrapped
        assert "User:" in wrapped

    @given(profile=_profile_dicts, user_text=_user_text_st)
    @settings(max_examples=300)
    def test_profile_json_is_valid_in_wrapped_form(
        self, profile: dict[str, str], user_text: str
    ) -> None:
        """The JSON embedded in the profile tags is always valid."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        wrapped = _build_with_profile(profile, user_text)

        import re
        match = re.search(r"<profile>(.*?)</profile>", wrapped, re.DOTALL)
        assert match is not None
        # Should parse without error
        data = json.loads(match.group(1).strip())
        assert isinstance(data, dict)

    @given(profile=_profile_dicts, user_text=_user_text_st)
    @settings(max_examples=200)
    def test_parse_is_deterministic(
        self, profile: dict[str, str], user_text: str
    ) -> None:
        """Parsing the same wrapped form twice yields identical results."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)

        wrapped = _build_with_profile(profile, user_text)

        parsed_1 = parse(wrapped)
        parsed_2 = parse(wrapped)

        assert parsed_1 == parsed_2


class TestPromptBuilderRoundTripWithSnapshot:
    """Property: round-trip works when snapshot is present."""

    @given(
        profile=_profile_dicts,
        snapshot=st.text(alphabet=_safe_chars, min_size=1, max_size=100),
        user_text=_user_text_st,
    )
    @settings(max_examples=200)
    def test_snapshot_survives_round_trip(
        self, profile: dict[str, str], snapshot: str, user_text: str
    ) -> None:
        """When a snapshot is present, it survives the build → parse round-trip."""
        assume("<context>" not in user_text)
        assume("</context>" not in user_text)
        assume("<profile>" not in user_text)
        assume("</profile>" not in user_text)
        assume(user_text.strip() == user_text)
        assume(len(user_text.strip()) > 0)
        assume(snapshot.strip() == snapshot)
        assume(len(snapshot.strip()) > 0)

        with patch("finagent.agent.prompt_builder._profile_to_dict") as mock_ptd:
            mock_ptd.return_value = {"profile": profile, "snapshot": snapshot}

            with (
                patch("finagent.agent.prompt_builder.load_profile"),
                patch("finagent.agent.prompt_builder.load_goals"),
                patch("finagent.agent.prompt_builder.load_holdings"),
                patch("finagent.agent.prompt_builder.get_latest_snapshot"),
            ):
                wrapped = build(user_id=1, conversation_id=1, user_text=user_text)

        parsed = parse(wrapped)

        assert parsed["profile"]["profile"] == profile
        assert parsed["profile"]["snapshot"] == snapshot
        assert parsed["user_text"] == user_text
