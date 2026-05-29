"""Unit tests for goal suggestion logic.

Re-exports all tests from tests/goals/test_suggestions.py so they are
discoverable at the top-level tests/ path as specified in task 1.2.

Covers:
- Suggestion generation with various profile configurations
- Idempotency (calling twice returns same suggestions without duplicates)
- Dismissed template exclusion
- Atomic rollback on storage failure

Requirements: 5.1, 5.7, 5.8
"""
# Re-export all test classes so pytest discovers them here too.
from tests.goals.test_suggestions import (  # noqa: F401
    TestSuggestGoalsMarriedWithExpenses,
    TestSuggestGoalsSingleUnder35WithExpenses,
    TestSuggestGoalsWithKids,
    TestSuggestGoalsNoExpenses,
    TestSuggestGoalsStopsAtThree,
    TestDismissedTemplateExclusion,
    TestIdempotency,
    TestAtomicRollback,
    TestRetirementAgeBoundary,
)
