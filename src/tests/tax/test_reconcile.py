"""Unit tests — tax.reconcile (advisory discrepancy detection)."""

from finagent.models.tax import TaxFiling
from finagent.tax import reconcile as R
from tests.tax._simul import salary_only, all_heads


def test_80c_over_cap_flagged_from_raw_components():
    f = salary_only()
    f.deductions.ppf_contribution = 100_000
    f.deductions.elss_investment = 100_000  # raw 200k > 150k cap
    issues = R.reconcile(f)
    over = [i for i in issues if i.type == "deduction_over_limit"]
    assert over and over[0].amount_difference == 50_000


def test_80c_within_cap_not_flagged():
    f = salary_only()
    f.deductions.ppf_contribution = 120_000
    assert not any(i.type == "deduction_over_limit" for i in R.reconcile(f))


def test_unconfirmed_sections_emit_info():
    f = all_heads()
    infos = [i for i in R.reconcile(f) if i.type == "unconfirmed_section"]
    assert len(infos) == len(f.get_unconfirmed_sections())


def test_empty_filing_no_issues():
    assert R.reconcile(TaxFiling(user_id=1)) == []


def test_issues_sorted_errors_then_warnings_then_info():
    f = all_heads()
    f.deductions.ppf_contribution = 200_000  # warning
    sev = [i.severity.value for i in R.reconcile(f)]
    assert sev == sorted(sev, key=["error", "warning", "info"].index)


def test_reuses_existing_issue_type():
    from finagent.tax.reconciler import Issue as LegacyIssue
    f = salary_only()
    f.deductions.ppf_contribution = 200_000
    assert all(isinstance(i, LegacyIssue) for i in R.reconcile(f))


def test_reconciler_shim_reexports_from_reconcile():
    """Legacy import path must resolve to the migrated implementation."""
    import finagent.tax.reconcile as home
    import finagent.tax.reconciler as shim
    assert shim.reconcile is home.reconcile
    assert shim.Issue is home.Issue
    assert shim.IssueSeverity is home.IssueSeverity


def test_80ccd1b_over_cap_flagged():
    f = salary_only()
    f.deductions.nps_additional = 80_000  # cap is 50k
    over = [i for i in R.reconcile(f) if i.type == "deduction_over_limit"
            and "80CCD(1B)" in i.message]
    assert over and over[0].amount_difference == 30_000


def test_internal_tds_mismatch_flagged():
    f = salary_only(tds=0)
    f.salary.tds_deducted = 90_000
    f.tds_salary = 80_000  # inconsistent with Form 16 value
    mism = [i for i in R.reconcile(f) if i.type == "tds_mismatch"]
    assert mism and mism[0].amount_difference == 10_000


def test_consistent_tds_not_flagged():
    f = salary_only(tds=80_000)  # sets both salary.tds_deducted and tds_salary
    assert not any(i.type == "tds_mismatch" for i in R.reconcile(f))
