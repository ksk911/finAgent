"""Unit tests — compute_engine confirmation gate."""

import pytest

from finagent.tax.compute_engine import gate
from finagent.tax.compute_engine.gate import UnconfirmedDataError
from tests.tax._simul import salary_only, all_heads, confirm, confirm_personal, fully_confirm


def test_confirmed_view_passes_when_nothing_required():
    from finagent.models.tax import TaxFiling
    f = TaxFiling(user_id=1)  # no income; personal info still required to file
    confirm_personal(f)
    assert gate.confirmed_view(f) is f


def test_confirmed_view_raises_listing_income_and_personal():
    f = all_heads()
    with pytest.raises(UnconfirmedDataError) as ei:
        gate.confirmed_view(f)
    expected = set(f.get_unconfirmed_sections()) | set(f.get_unconfirmed_personal_sections())
    assert set(ei.value.unconfirmed) == expected
    assert "salary" in ei.value.unconfirmed
    assert "personal:bank" in ei.value.unconfirmed  # personal info now gated too


def test_partial_confirmation_still_blocks_final():
    f = confirm(all_heads(), "salary")
    assert "salary" not in f.get_unconfirmed_sections()
    with pytest.raises(UnconfirmedDataError):
        gate.gated(f, "final")


def test_income_confirmed_but_personal_missing_still_blocks():
    f = all_heads()
    confirm(f, *f.get_non_zero_sections())  # income only, no personal
    with pytest.raises(UnconfirmedDataError):
        gate.gated(f, "final")


def test_full_confirmation_unblocks_final():
    f = fully_confirm(all_heads())
    assert gate.gated(f, "final") is f


def test_preview_never_blocks():
    assert gate.gated(all_heads(), "preview") is not None
    assert gate.gated(salary_only(), "preview") is not None


@pytest.mark.parametrize("bad", ["", "FINAL", "draft", None, 1])
def test_invalid_mode_rejected(bad):
    with pytest.raises(ValueError):
        gate.gated(salary_only(), bad)
