"""Characterization + invariant tests for the deterministic compute engine.

These freeze headline behavior so the P1 (gate) and P3 (re-home) refactors are
provably non-breaking, and assert structural invariants that must hold for any
filing.
"""

import pytest

from finagent.models.tax import TaxRegime
from finagent.tax.optimize import compare_regimes
from finagent.tax.compute_engine import compute_tax
from tests.tax._simul import salary_only, all_heads


def test_new_regime_12L_salary_is_tax_free():
    """Headline AY2026-27: income up to ₹12L → nil tax after 87A rebate."""
    f = compare_regimes(salary_only(1_200_000))
    assert f.new_regime.total_tax_liability == 0


def test_12L_salary_recommends_new_regime():
    f = compare_regimes(salary_only(1_200_000))
    assert f.recommended_regime == TaxRegime.NEW
    assert f.savings_from_recommendation > 0


def test_both_regimes_always_computed():
    f = compare_regimes(all_heads())
    assert f.old_regime is not None and f.new_regime is not None
    assert f.old_regime.total_tax_liability >= 0
    assert f.new_regime.total_tax_liability >= 0


def test_recommended_is_the_lower_liability():
    f = compare_regimes(all_heads())
    lower = min(f.old_regime.total_tax_liability, f.new_regime.total_tax_liability)
    chosen = (f.old_regime if f.recommended_regime == TaxRegime.OLD
              else f.new_regime).total_tax_liability
    assert chosen == lower


def test_refund_or_payable_identity():
    f = compare_regimes(all_heads())
    for comp in (f.old_regime, f.new_regime):
        prepaid = comp.tds_already_paid + comp.advance_tax_paid + comp.self_assessment_tax
        assert comp.tax_refund_or_payable == pytest.approx(
            comp.total_tax_liability - prepaid, abs=1.0
        )


def test_engine_is_deterministic():
    f = all_heads()
    a = compute_tax(f, TaxRegime.NEW).total_tax_liability
    b = compute_tax(f, TaxRegime.NEW).total_tax_liability
    assert a == b


def test_higher_income_pays_more_new_regime():
    low = compute_tax(salary_only(1_500_000), TaxRegime.NEW).total_tax_liability
    high = compute_tax(salary_only(3_000_000), TaxRegime.NEW).total_tax_liability
    assert high > low > 0


# --- P1: confirmed-data gate wired into the optimizer ----------------------

def test_compare_regimes_preview_is_default_and_ungated():
    from tests.tax._simul import all_heads
    f = compare_regimes(all_heads())  # default preview — must not raise
    assert f.new_regime is not None


def test_compare_regimes_final_raises_on_unconfirmed():
    from tests.tax._simul import all_heads
    from finagent.tax.compute_engine.gate import UnconfirmedDataError
    with pytest.raises(UnconfirmedDataError):
        compare_regimes(all_heads(), mode="final")


def test_compare_regimes_final_succeeds_when_confirmed():
    from tests.tax._simul import all_heads, fully_confirm
    f = fully_confirm(all_heads())
    f = compare_regimes(f, mode="final")
    assert f.recommended_regime is not None
