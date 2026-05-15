"""Property-based tests for HMAC envelope sign/verify round-trip.

Property 1: HMAC sign-verify round-trip
- For arbitrary secret (16–64 bytes), user_id (positive int), conversation_id
  (positive int), issued_at (epoch int): verify_envelope(secret,
  make_envelope(secret, user_id, conversation_id)) returns user_id.
- Mutating exactly one byte of the envelope's sig, payload, or the secret
  causes verify_envelope to return None.

Validates: Requirement 14.1, 6.5
"""

from __future__ import annotations

import copy
import json

from hypothesis import given, assume, settings
from hypothesis import strategies as st

from finagent.agent.hmac_envelope import (
    make_envelope,
    sign,
    verify,
    verify_envelope,
    _canonical_json,
)


# --- Strategies ---

# Secrets between 16 and 64 bytes (the valid range for ARTH_MCP_SECRET)
secrets_st = st.binary(min_size=16, max_size=64)

# Positive integers for user_id and conversation_id
positive_int_st = st.integers(min_value=1, max_value=2**31 - 1)

# Epoch timestamps (reasonable range: 2020-01-01 to 2040-01-01)
epoch_st = st.integers(min_value=1577836800, max_value=2208988800)


# --- Property 1a: Round-trip success ---


class TestHMACRoundTripProperty:
    """Property: sign-verify round-trip always succeeds with matching inputs."""

    @given(secret=secrets_st, user_id=positive_int_st, conversation_id=positive_int_st)
    @settings(max_examples=200)
    def test_verify_envelope_returns_user_id_on_valid_envelope(
        self, secret: bytes, user_id: int, conversation_id: int
    ) -> None:
        """make_envelope followed by verify_envelope returns the original user_id."""
        envelope = make_envelope(secret, user_id, conversation_id)
        result = verify_envelope(secret, envelope)
        assert result == user_id

    @given(
        secret=secrets_st,
        payload=st.binary(min_size=1, max_size=512),
    )
    @settings(max_examples=200)
    def test_sign_verify_round_trip(self, secret: bytes, payload: bytes) -> None:
        """Low-level sign/verify round-trip: verify(secret, payload, sign(secret, payload)) is True."""
        sig = sign(secret, payload)
        assert verify(secret, payload, sig) is True


# --- Property 1b: Mutation detection ---


class TestHMACMutationDetectionProperty:
    """Property: any single-byte mutation in sig, payload fields, or secret is detected."""

    @given(
        secret=secrets_st,
        user_id=positive_int_st,
        conversation_id=positive_int_st,
        byte_offset=st.integers(min_value=0, max_value=63),
        xor_value=st.integers(min_value=1, max_value=255),
    )
    @settings(max_examples=200)
    def test_mutated_secret_rejects(
        self,
        secret: bytes,
        user_id: int,
        conversation_id: int,
        byte_offset: int,
        xor_value: int,
    ) -> None:
        """Mutating one byte of the secret causes verification to fail."""
        envelope = make_envelope(secret, user_id, conversation_id)

        # Mutate one byte of the secret (XOR with a non-zero value)
        idx = byte_offset % len(secret)
        mutated_secret = bytearray(secret)
        mutated_secret[idx] ^= xor_value
        # Ensure the mutation actually changed the byte
        assume(mutated_secret[idx] != secret[idx])
        mutated_secret = bytes(mutated_secret)

        result = verify_envelope(mutated_secret, envelope)
        assert result is None

    @given(
        secret=secrets_st,
        user_id=positive_int_st,
        conversation_id=positive_int_st,
        xor_value=st.integers(min_value=1, max_value=255),
        sig_byte_offset=st.integers(min_value=0, max_value=43),
    )
    @settings(max_examples=200)
    def test_mutated_sig_rejects(
        self,
        secret: bytes,
        user_id: int,
        conversation_id: int,
        xor_value: int,
        sig_byte_offset: int,
    ) -> None:
        """Mutating one byte of the base64 signature causes verification to fail."""
        envelope = make_envelope(secret, user_id, conversation_id)

        # The sig is a base64 string (~44 chars for SHA256).
        # Mutate one character in the sig string.
        sig = envelope["sig"]
        idx = sig_byte_offset % len(sig)
        sig_bytes = bytearray(sig.encode("ascii"))
        sig_bytes[idx] ^= xor_value
        mutated_sig = sig_bytes.decode("latin-1")  # may not be valid base64, that's fine

        # Ensure the mutation actually changed the sig
        assume(mutated_sig != sig)

        mutated_envelope = {**envelope, "sig": mutated_sig}
        result = verify_envelope(secret, mutated_envelope)
        assert result is None

    @given(
        secret=secrets_st,
        user_id=positive_int_st,
        conversation_id=positive_int_st,
        delta=st.integers(min_value=1, max_value=1000),
    )
    @settings(max_examples=200)
    def test_mutated_user_id_rejects(
        self,
        secret: bytes,
        user_id: int,
        conversation_id: int,
        delta: int,
    ) -> None:
        """Changing user_id in the envelope causes verification to fail."""
        envelope = make_envelope(secret, user_id, conversation_id)

        mutated_envelope = copy.copy(envelope)
        mutated_envelope["user_id"] = user_id + delta
        # Ensure the mutation actually changed the value
        assume(mutated_envelope["user_id"] != user_id)

        result = verify_envelope(secret, mutated_envelope)
        assert result is None

    @given(
        secret=secrets_st,
        user_id=positive_int_st,
        conversation_id=positive_int_st,
        delta=st.integers(min_value=1, max_value=1000),
    )
    @settings(max_examples=200)
    def test_mutated_conversation_id_rejects(
        self,
        secret: bytes,
        user_id: int,
        conversation_id: int,
        delta: int,
    ) -> None:
        """Changing conversation_id in the envelope causes verification to fail."""
        envelope = make_envelope(secret, user_id, conversation_id)

        mutated_envelope = copy.copy(envelope)
        mutated_envelope["conversation_id"] = conversation_id + delta
        # Ensure the mutation actually changed the value
        assume(mutated_envelope["conversation_id"] != conversation_id)

        result = verify_envelope(secret, mutated_envelope)
        assert result is None

    @given(
        secret=secrets_st,
        user_id=positive_int_st,
        conversation_id=positive_int_st,
        delta=st.integers(min_value=1, max_value=1000),
    )
    @settings(max_examples=200)
    def test_mutated_issued_at_rejects(
        self,
        secret: bytes,
        user_id: int,
        conversation_id: int,
        delta: int,
    ) -> None:
        """Changing issued_at in the envelope causes verification to fail."""
        envelope = make_envelope(secret, user_id, conversation_id)

        mutated_envelope = copy.copy(envelope)
        mutated_envelope["issued_at"] = envelope["issued_at"] + delta

        result = verify_envelope(secret, mutated_envelope)
        assert result is None
