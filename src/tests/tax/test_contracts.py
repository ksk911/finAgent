"""Unit tests — Pydantic interface contracts (tax/contracts.py).

Boundary validation must be tight: reject unknown sections/fields/verdicts,
enforce note-on-judgement rules, forbid extra keys. Taxation is precise work.
"""

import pytest
from pydantic import ValidationError

from finagent.tax.contracts import (
    FieldUpdate,
    FieldJudgementInput,
    SectionConfirmInput,
    TaxSchema,
)
from finagent.tax import schema as S
from tests.tax._simul import salary_only


# --- FieldUpdate ------------------------------------------------------------

def test_field_update_valid():
    assert FieldUpdate(section="interest", field="fd_interest", value=5000).value == 5000.0


def test_field_update_rejects_unknown_section():
    with pytest.raises(ValidationError):
        FieldUpdate(section="nope", field="x", value=1)


def test_field_update_rejects_field_not_in_section():
    with pytest.raises(ValidationError):
        FieldUpdate(section="interest", field="gross_salary", value=1)


def test_field_update_forbids_extra_keys():
    with pytest.raises(ValidationError):
        FieldUpdate(section="interest", field="fd_interest", value=1, bogus=2)


def test_field_update_coerces_numeric_string():
    assert FieldUpdate(section="interest", field="fd_interest", value="5000").value == 5000.0


# --- FieldJudgementInput ----------------------------------------------------

def test_judgement_valid():
    j = FieldJudgementInput(field="gross_salary", verdict="matches_source", source="form_16")
    assert j.verdict == "matches_source"


def test_judgement_rejects_bad_verdict():
    with pytest.raises(ValidationError):
        FieldJudgementInput(field="x", verdict="nope")


def test_judgement_rejects_bad_source():
    with pytest.raises(ValidationError):
        FieldJudgementInput(field="x", verdict="matches_source", source="bogus")


@pytest.mark.parametrize("verdict", ["flagged", "calculated"])
def test_judgement_requires_note_for_flagged_or_calculated(verdict):
    with pytest.raises(ValidationError):
        FieldJudgementInput(field="x", verdict=verdict, note="")


def test_judgement_flagged_with_note_ok():
    FieldJudgementInput(field="x", verdict="flagged", note="Form 16 ≠ AIS")


# --- SectionConfirmInput ----------------------------------------------------

def _ok_judgement():
    return {"field": "gross_salary", "verdict": "matches_source", "source": "form_16"}


def test_section_confirm_valid():
    c = SectionConfirmInput(section="salary", summary="ok", judgements=[_ok_judgement()])
    assert c.judgements[0].field == "gross_salary"


def test_section_confirm_rejects_bad_section():
    with pytest.raises(ValidationError):
        SectionConfirmInput(section="nope", summary="x", judgements=[_ok_judgement()])


def test_section_confirm_rejects_empty_summary():
    with pytest.raises(ValidationError):
        SectionConfirmInput(section="salary", summary="   ", judgements=[_ok_judgement()])


def test_section_confirm_allows_empty_judgements_for_zero_sections():
    # Empty judgements are valid — confirm_section enforces coverage, not this model
    c = SectionConfirmInput(section="salary", summary="section has no reportable data", judgements=[])
    assert c.judgements == []


# --- Schema output is contract-backed --------------------------------------

def test_describe_schema_round_trips_through_contract():
    out = S.describe_schema(salary_only(900_000))
    model = TaxSchema(**out)  # the dict re-validates against the contract
    assert model.assessment_year == "2026-27"
    assert any(s.section == "salary" for s in model.sections)
    assert model.layers["source"].access == "read-only"
