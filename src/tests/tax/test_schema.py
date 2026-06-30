"""Unit tests — tax.schema (the one schema + how-to-edit tool)."""

from finagent.models.tax import SECTION_FIELD_MAP, HousePropertyEntry
from finagent.tax import schema as S
from tests.tax._simul import salary_only, all_heads, confirm


def test_describe_schema_covers_every_section():
    out = S.describe_schema()
    ids = {s["section"] for s in out["sections"]}
    assert ids == set(SECTION_FIELD_MAP)


def test_layers_mark_source_readonly_and_working_readwrite():
    layers = S.describe_schema()["layers"]
    assert layers["source"]["access"] == "read-only"
    assert layers["working"]["access"] == "read-write"


def test_editable_sections_point_at_existing_tool():
    by_id = {s["section"]: s for s in S.describe_schema()["sections"]}
    for sec in ("interest", "capgains", "deductions", "dividends"):
        assert by_id[sec]["editable"] is True
        assert by_id[sec]["how_to_edit"]["tool"] == "tax_update_filing"


def test_known_gaps_flagged_not_editable():
    by_id = {s["section"]: s for s in S.describe_schema()["sections"]}
    # tds is sourced from docs/AIS today — honestly flagged as not editable
    assert by_id["tds"]["editable"] is False
    assert by_id["tds"]["how_to_edit"].get("note")
    # salary is now editable via tax_update_filing
    assert by_id["salary"]["editable"] is True


def test_current_values_surface_from_filing():
    by_id = {s["section"]: s for s in S.describe_schema(salary_only(900_000))["sections"]}
    vals = {f["name"]: f["value"] for f in by_id["salary"]["fields"]}
    assert vals["gross_salary"] == 900_000


def test_confirmed_status_reflects_filing():
    f = confirm(all_heads(), "salary")
    by_id = {s["section"]: s for s in S.describe_schema(f)["sections"]}
    assert by_id["salary"]["confirmed"] is True
    assert by_id["interest"]["confirmed"] is False


def test_non_zero_fields_reported():
    by_id = {s["section"]: s for s in S.describe_schema(all_heads())["sections"]}
    assert "gross_salary" in by_id["salary"]["non_zero_fields"]
    assert "fd_interest" in by_id["interest"]["non_zero_fields"]


def test_property_list_values_indexed():
    f = salary_only()
    f.house_property.properties.append(
        HousePropertyEntry(property_type="let_out", annual_rent=240_000)
    )
    sec = S.describe_section(f, "house")
    assert sec["type"] == "property_list"
    names = {fld["name"] for fld in sec["fields"]}
    assert names == set(SECTION_FIELD_MAP["house"]["fields"])


def test_describe_schema_without_filing_is_static_shape():
    out = S.describe_schema(None)
    assert out["assessment_year"] is None
    # fields present but values None, no confirm state
    sal = next(s for s in out["sections"] if s["section"] == "salary")
    assert all(f["value"] is None for f in sal["fields"])
    assert sal["confirmed"] is False
