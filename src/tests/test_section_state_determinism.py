"""Property-based tests for section state determinism.

**Validates: Requirements 1.1, 3.1, 3.2**

Property 5: Section State Determinism
    Given the same flags from the /overview response, the frontend always
    renders the same section states (visible/locked/hidden) and ordering.

Requirements validated:
    1.1 — Home_Screen SHALL render each section in one of three states:
          fully visible, blurred/locked, or hidden.
    3.1 — WHEN has_holdings is true, sections order: Wealth Snapshot,
          Financial Planning, Monthly Money Flow, Nudges, Data Gaps.
    3.2 — WHEN has_holdings is false, sections order: Monthly Money Flow,
          Suggested Goals, Wealth Snapshot (locked), Nudges, Data Gaps.
"""
from __future__ import annotations

from typing import Literal

from hypothesis import given, settings
from hypothesis import strategies as st


# ---------------------------------------------------------------------------
# Python model of the frontend section visibility logic (from design.md)
# ---------------------------------------------------------------------------

SectionState = Literal["visible", "locked", "hidden"]

VALID_STATES: frozenset[str] = frozenset({"visible", "locked", "hidden"})

# Canonical section ordering from design.md
ORDER_WITH_HOLDINGS: list[str] = ["wealth", "goals", "cashflow", "nudges", "dataGaps"]
ORDER_WITHOUT_HOLDINGS: list[str] = ["cashflow", "suggested", "wealth", "nudges", "dataGaps"]


def compute_section_states(
    has_holdings: bool,
    has_income: bool,
    has_goals: bool,
    suggested_goals_count: int,
    nudges_count: int,
    data_gaps_count: int,
) -> dict[str, SectionState]:
    """Mirror the frontend section-state logic from loadOverviewDashboard().

    Directly models the JavaScript from design.md:

        const sections = {
          wealth:    data.has_holdings ? 'visible' : 'locked',
          cashflow:  data.has_income   ? 'visible' : 'locked',
          goals:     data.has_goals    ? 'visible' : 'hidden',
          suggested: data.suggested_goals?.length > 0 && !data.has_goals
                       ? 'visible' : 'hidden',
          nudges:    data.nudges?.length > 0   ? 'visible' : 'hidden',
          dataGaps:  data.data_gaps?.length > 0 ? 'visible' : 'hidden',
        };
    """
    return {
        "wealth":    "visible" if has_holdings else "locked",
        "cashflow":  "visible" if has_income   else "locked",
        "goals":     "visible" if has_goals    else "hidden",
        "suggested": "visible" if (suggested_goals_count > 0 and not has_goals) else "hidden",
        "nudges":    "visible" if nudges_count > 0    else "hidden",
        "dataGaps":  "visible" if data_gaps_count > 0 else "hidden",
    }


def compute_render_order(has_holdings: bool) -> list[str]:
    """Mirror the frontend ordering logic from loadOverviewDashboard().

    Directly models the JavaScript from design.md:

        const order = data.has_holdings
          ? ['wealth', 'goals', 'cashflow', 'nudges', 'dataGaps']
          : ['cashflow', 'suggested', 'wealth', 'nudges', 'dataGaps'];
    """
    return ORDER_WITH_HOLDINGS if has_holdings else ORDER_WITHOUT_HOLDINGS


def rendered_order(
    has_holdings: bool,
    has_income: bool,
    has_goals: bool,
    suggested_goals_count: int,
    nudges_count: int,
    data_gaps_count: int,
) -> list[str]:
    """Return the list of sections that would actually be rendered (hidden excluded)."""
    states = compute_section_states(
        has_holdings, has_income, has_goals,
        suggested_goals_count, nudges_count, data_gaps_count,
    )
    order = compute_render_order(has_holdings)
    return [key for key in order if states[key] != "hidden"]


# ---------------------------------------------------------------------------
# Hypothesis strategies
# ---------------------------------------------------------------------------

def _overview_flags_strategy() -> st.SearchStrategy[dict]:
    """Generate arbitrary combinations of /overview boolean flags and counts."""
    return st.fixed_dictionaries({
        "has_holdings":          st.booleans(),
        "has_income":            st.booleans(),
        "has_goals":             st.booleans(),
        "suggested_goals_count": st.integers(min_value=0, max_value=10),
        "nudges_count":          st.integers(min_value=0, max_value=10),
        "data_gaps_count":       st.integers(min_value=0, max_value=10),
    })


# ---------------------------------------------------------------------------
# Property 5a: Determinism — same inputs always produce same outputs
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_section_states_are_deterministic(flags: dict) -> None:
    """Given the same flags, section states are always identical.

    **Validates: Requirements 1.1**

    Calling the visibility logic twice with the same inputs must return
    byte-for-byte identical results — no randomness, no side effects.
    """
    states_first  = compute_section_states(**flags)
    states_second = compute_section_states(**flags)

    assert states_first == states_second, (
        f"Section states differ between two calls with identical flags {flags}. "
        f"First: {states_first}, Second: {states_second}. "
        f"Requirement 1.1 violated: visibility must be a pure function of flags."
    )


@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_render_order_is_deterministic(flags: dict) -> None:
    """Given the same flags, the rendered section order is always identical.

    **Validates: Requirements 3.1, 3.2**
    """
    order_first  = rendered_order(**flags)
    order_second = rendered_order(**flags)

    assert order_first == order_second, (
        f"Rendered order differs between two calls with identical flags {flags}. "
        f"First: {order_first}, Second: {order_second}. "
        f"Requirements 3.1/3.2 violated: ordering must be a pure function of flags."
    )


# ---------------------------------------------------------------------------
# Property 5b: Valid states — every section is in exactly one of three states
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_every_section_has_a_valid_state(flags: dict) -> None:
    """Every section is always in exactly one of: 'visible', 'locked', 'hidden'.

    **Validates: Requirements 1.1**
    """
    states = compute_section_states(**flags)

    assert set(states.keys()) == {"wealth", "cashflow", "goals", "suggested", "nudges", "dataGaps"}, (
        f"Unexpected section keys: {set(states.keys())}"
    )

    for section, state in states.items():
        assert state in VALID_STATES, (
            f"Section '{section}' has invalid state '{state}' for flags {flags}. "
            f"Requirement 1.1 violated: only 'visible', 'locked', or 'hidden' are allowed."
        )


# ---------------------------------------------------------------------------
# Property 5c: Ordering correctness
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_ordering_follows_has_holdings_true_rule(flags: dict) -> None:
    """When has_holdings=True, rendered sections follow the has_holdings=True order.

    **Validates: Requirements 3.1**

    The relative order of any two non-hidden sections must match their
    positions in ORDER_WITH_HOLDINGS.
    """
    flags_with_holdings = {**flags, "has_holdings": True}
    order = rendered_order(**flags_with_holdings)

    # Verify relative ordering: for every pair (a, b) in the rendered list,
    # a must appear before b in the canonical ORDER_WITH_HOLDINGS.
    for i, section_a in enumerate(order):
        for section_b in order[i + 1:]:
            pos_a = ORDER_WITH_HOLDINGS.index(section_a)
            pos_b = ORDER_WITH_HOLDINGS.index(section_b)
            assert pos_a < pos_b, (
                f"Section '{section_a}' (canonical pos {pos_a}) appears before "
                f"'{section_b}' (canonical pos {pos_b}) in rendered order {order}, "
                f"but should come after it. Flags: {flags_with_holdings}. "
                f"Requirement 3.1 violated."
            )


@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_ordering_follows_has_holdings_false_rule(flags: dict) -> None:
    """When has_holdings=False, rendered sections follow the has_holdings=False order.

    **Validates: Requirements 3.2**
    """
    flags_without_holdings = {**flags, "has_holdings": False}
    order = rendered_order(**flags_without_holdings)

    for i, section_a in enumerate(order):
        for section_b in order[i + 1:]:
            pos_a = ORDER_WITHOUT_HOLDINGS.index(section_a)
            pos_b = ORDER_WITHOUT_HOLDINGS.index(section_b)
            assert pos_a < pos_b, (
                f"Section '{section_a}' (canonical pos {pos_a}) appears before "
                f"'{section_b}' (canonical pos {pos_b}) in rendered order {order}, "
                f"but should come after it. Flags: {flags_without_holdings}. "
                f"Requirement 3.2 violated."
            )


# ---------------------------------------------------------------------------
# Property 5d: Wealth section — always visible or locked, never hidden
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_wealth_section_never_hidden(flags: dict) -> None:
    """Wealth section is always 'visible' or 'locked', never 'hidden'.

    **Validates: Requirements 1.1, 1.2**

    The Wealth Snapshot section is always relevant — it is either shown
    (when has_holdings=True) or locked (when has_holdings=False), but
    never completely hidden.
    """
    states = compute_section_states(**flags)

    assert states["wealth"] != "hidden", (
        f"Wealth section is 'hidden' for flags {flags}. "
        f"Requirement 1.2 violated: wealth must be visible or locked, never hidden."
    )


@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_wealth_section_state_matches_has_holdings(flags: dict) -> None:
    """Wealth section is 'visible' iff has_holdings=True, else 'locked'.

    **Validates: Requirements 1.2**
    """
    states = compute_section_states(**flags)

    if flags["has_holdings"]:
        assert states["wealth"] == "visible", (
            f"Wealth should be 'visible' when has_holdings=True, "
            f"got '{states['wealth']}' for flags {flags}."
        )
    else:
        assert states["wealth"] == "locked", (
            f"Wealth should be 'locked' when has_holdings=False, "
            f"got '{states['wealth']}' for flags {flags}."
        )


# ---------------------------------------------------------------------------
# Property 5e: Cashflow section — always visible or locked, never hidden
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_cashflow_section_never_hidden(flags: dict) -> None:
    """Cashflow section is always 'visible' or 'locked', never 'hidden'.

    **Validates: Requirements 1.1, 1.3**
    """
    states = compute_section_states(**flags)

    assert states["cashflow"] != "hidden", (
        f"Cashflow section is 'hidden' for flags {flags}. "
        f"Requirement 1.3 violated: cashflow must be visible or locked, never hidden."
    )


@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_cashflow_section_state_matches_has_income(flags: dict) -> None:
    """Cashflow section is 'visible' iff has_income=True, else 'locked'.

    **Validates: Requirements 1.3**
    """
    states = compute_section_states(**flags)

    if flags["has_income"]:
        assert states["cashflow"] == "visible", (
            f"Cashflow should be 'visible' when has_income=True, "
            f"got '{states['cashflow']}' for flags {flags}."
        )
    else:
        assert states["cashflow"] == "locked", (
            f"Cashflow should be 'locked' when has_income=False, "
            f"got '{states['cashflow']}' for flags {flags}."
        )


# ---------------------------------------------------------------------------
# Property 5f: Goals section — visible iff has_goals, else hidden
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_goals_section_state_matches_has_goals(flags: dict) -> None:
    """Goals section is 'visible' iff has_goals=True, else 'hidden'.

    **Validates: Requirements 1.4**
    """
    states = compute_section_states(**flags)

    if flags["has_goals"]:
        assert states["goals"] == "visible", (
            f"Goals should be 'visible' when has_goals=True, "
            f"got '{states['goals']}' for flags {flags}."
        )
    else:
        assert states["goals"] == "hidden", (
            f"Goals should be 'hidden' when has_goals=False, "
            f"got '{states['goals']}' for flags {flags}."
        )


# ---------------------------------------------------------------------------
# Property 5g: Suggested section — visible only when suggestions exist AND no active goals
# ---------------------------------------------------------------------------

@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_suggested_section_state(flags: dict) -> None:
    """Suggested section is 'visible' iff suggested_goals_count > 0 AND NOT has_goals.

    **Validates: Requirements 1.5**
    """
    states = compute_section_states(**flags)

    should_be_visible = (flags["suggested_goals_count"] > 0) and (not flags["has_goals"])

    if should_be_visible:
        assert states["suggested"] == "visible", (
            f"Suggested should be 'visible' when suggested_goals_count>0 and not has_goals, "
            f"got '{states['suggested']}' for flags {flags}."
        )
    else:
        assert states["suggested"] == "hidden", (
            f"Suggested should be 'hidden' when suggested_goals_count==0 or has_goals=True, "
            f"got '{states['suggested']}' for flags {flags}."
        )


@given(flags=_overview_flags_strategy())
@settings(max_examples=200)
def test_suggested_and_goals_never_both_visible(flags: dict) -> None:
    """Suggested Goals and Financial Planning sections are never both visible.

    **Validates: Requirements 1.4, 1.5**

    The suggested section is only shown when there are no active goals, so
    it is mutually exclusive with the goals section being visible.
    """
    states = compute_section_states(**flags)

    assert not (states["suggested"] == "visible" and states["goals"] == "visible"), (
        f"Both 'suggested' and 'goals' are 'visible' simultaneously for flags {flags}. "
        f"Requirements 1.4/1.5 violated: they are mutually exclusive."
    )
