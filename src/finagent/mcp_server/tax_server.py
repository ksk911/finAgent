"""Tax-only MCP server (:8766) — the scoped tool surface for the `arth-tax` agent.

A FastMCP server whose tools are **thin**: each takes a Pydantic input model
(from ``tax/contracts.py``), so FastMCP auto-generates a precise JSON schema and
validates inputs at the boundary, and delegates to ``tax/service.py`` (the shared
backend logic). The main server (:8765) shares that same service — logic never
drifts; only the transport differs. Agent surface ⊆ backend surface.

Run: ``python -m finagent.mcp_server.tax_server``
"""

import logging

from mcp.server.fastmcp import FastMCP

from finagent.mcp_server.context import _make_error_response, resolve_context_from_env
from finagent.storage.tax_ops import get_tax_filing
from finagent.tax import schema as tax_schema
from finagent.tax import service
from finagent.tax.contracts import FieldUpdate, SectionConfirmInput

log = logging.getLogger("finagent.mcp_server.tax")

mcp = FastMCP(
    name="arth-tax-tools",
    host="127.0.0.1",
    port=8766,
    instructions=(
        "Arth tax MCP server — Indian income-tax filing tools. Pass `user_id` "
        "(from the profile context) to every tool. Read/edit the working filing, "
        "verify sections, then compute deterministically. You never author the "
        "filed number — the engine does, and only from confirmed data."
    ),
)


@mcp.tool(
    description="Start (or resume) a tax filing for an assessment year. Use when the "
    "user wants to file taxes / file ITR. Returns the current filing status."
)
def tax_filing_start(user_id: int, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    filing = service.start_filing(ctx.user_id, assessment_year)
    return {
        "agent_summary": f"Filing ready for AY {assessment_year} (status: {filing.status}).",
        "ui_data": {"assessment_year": assessment_year, "status": filing.status},
        "ui_component": "tax_filing_start",
    }


@mcp.tool(
    description="Read the full data schema: every section, its fields + current values, "
    "editable vs read-only, confirmed status, and HOW to edit each. Use to learn what "
    "you can read/write before reconciling. Pass `section` to scope to one section."
)
def tax_get_schema(user_id: int, assessment_year: str = "2026-27", section: str | None = None) -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    filing = get_tax_filing(ctx.user_id, assessment_year)
    data = tax_schema.describe_section(filing, section) if section else tax_schema.describe_schema(filing)
    return {"agent_summary": f"Tax schema ({section or 'all sections'}).",
            "ui_data": data, "ui_component": "tax_schema"}


@mcp.tool(
    description="Read the raw uploaded documents (Form 16, AIS, other) — the read-only "
    "SOURCE layer. Use to reconcile against the working filing. You cannot edit these."
)
def tax_get_source_data(user_id: int, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    sd = service.get_source_data(ctx.user_id, assessment_year)
    return {
        "agent_summary": (
            f"Form 16: {'yes' if sd.form16 else 'no'}, AIS: {'yes' if sd.ais else 'no'}, "
            f"other: {len(sd.other)}."
        ),
        "form16": sd.form16,
        "ais": sd.ais,
        "other": sd.other,
    }


@mcp.tool(
    description="Edit a field of the working filing. For scalar sections, pass a FieldUpdate "
    "(section + field + value). For foreign_assets, pass section='foreign_assets' and value as "
    "a dict with lists: custodial_accounts, equity_debt_interests, bank_accounts, other_income, etc. "
    "Editing unconfirms that section (re-verify after)."
)
def tax_update_field(user_id: int, update: FieldUpdate | None = None, section: str | None = None, value: dict | None = None, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))

    # Foreign assets path: accepts section="foreign_assets" + value={...} with nested lists
    if section == "foreign_assets" or (update and update.section == "foreign_assets"):
        from finagent.models.tax import ForeignAssets
        from finagent.storage.tax_ops import save_tax_filing

        assets = value if value else {}
        if update and update.section == "foreign_assets":
            # If called via FieldUpdate with section=foreign_assets, reject (can't use scalar)
            if not value:
                return _make_error_response(
                    "validation_error",
                    "For foreign_assets, call with section='foreign_assets' and value={custodial_accounts: [...], ...}"
                )

        filing = get_tax_filing(ctx.user_id, assessment_year)
        if filing is None:
            return _make_error_response("validation_error", f"No filing for AY {assessment_year}. Start one first.")

        fa_fields = {k: v for k, v in assets.items() if k in ForeignAssets.model_fields}
        if not fa_fields:
            return _make_error_response(
                "validation_error",
                "No valid foreign asset lists provided. Expected keys: "
                "custodial_accounts, equity_debt_interests, bank_accounts, other_income, etc."
            )

        filing.foreign_assets = ForeignAssets.model_validate(fa_fields)
        if "foreign_assets" not in filing.user_overridden_sections:
            filing.user_overridden_sections.append("foreign_assets")
        filing.unconfirm_section("foreign_assets")
        save_tax_filing(filing)

        fa = filing.foreign_assets
        total_entries = (
            len(fa.bank_accounts) + len(fa.custodial_accounts)
            + len(fa.equity_debt_interests) + len(fa.cash_value_insurance)
            + len(fa.financial_interests) + len(fa.immovable_properties)
            + len(fa.other_assets) + len(fa.signing_authority_accounts)
            + len(fa.trusts) + len(fa.other_income)
        )
        return {
            "agent_summary": f"Saved {total_entries} foreign asset entries. Section needs verification.",
            "ui_data": {"section": "foreign_assets", "total_entries": total_entries,
                        "status": "accepted"},
            "ui_component": "tax_update_field",
        }

    # Scalar field path (original behavior)
    if not update:
        return _make_error_response("validation_error", "Provide `update` (FieldUpdate) for scalar fields.")

    try:
        service.update_field(ctx.user_id, assessment_year, update.section, update.field, update.value)
    except service.FilingNotFound:
        return _make_error_response("validation_error", f"No filing for AY {assessment_year}.")
    except ValueError as exc:
        return _make_error_response("validation_error", str(exc))
    return {
        "agent_summary": f"Set {update.section}.{update.field} = {update.value:,.0f}. "
                         f"Section '{update.section}' now needs re-verification.",
        "ui_data": {"section": update.section, "field": update.field,
                    "value": update.value, "status": "accepted"},
        "ui_component": "tax_update_field",
    }


@mcp.tool(
    description="Confirm a section after verifying it. `confirmation` carries a judgement "
    "for EVERY non-zero field (field, verdict, source, note). Required before ITR export."
)
def tax_confirm_section(user_id: int, confirmation: SectionConfirmInput, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    try:
        filing = service.confirm_section(ctx.user_id, assessment_year, confirmation)
    except service.FilingNotFound:
        return _make_error_response("validation_error", f"No filing for AY {assessment_year}.")
    except service.ValidationFailed as exc:
        return _make_error_response("validation_error", "; ".join(exc.errors))
    remaining = filing.get_unconfirmed_sections()
    return {
        "agent_summary": (
            f"Section '{confirmation.section}' confirmed. "
            + (f"Remaining: {', '.join(remaining)}." if remaining else "All sections verified.")
        ),
        "ui_data": {"section": confirmation.section, "status": "confirmed", "remaining": remaining},
        "ui_component": "tax_section_confirmed",
    }


@mcp.tool(
    description="Compute tax under both regimes (live preview) and recommend the cheaper one. "
    "Use when the user asks how much tax / which regime. Provisional until sections confirmed."
)
def tax_compute(user_id: int, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    try:
        result = service.compute_filing(ctx.user_id, assessment_year, mode="preview")
    except service.FilingNotFound:
        return _make_error_response("validation_error", f"No filing for AY {assessment_year}.")
    f = result.filing
    return {
        "agent_summary": (
            f"Recommended: {f.recommended_regime.value.upper() if f.recommended_regime else '?'} regime; "
            f"ITR form {f.itr_form.value if f.itr_form else '?'}. {result.reason} "
            "Provisional — confirm each section before filing."
        ),
        "ui_data": {
            "recommended_regime": f.recommended_regime.value if f.recommended_regime else None,
            "itr_form": f.itr_form.value if f.itr_form else None,
            "status": "computed",
        },
        "ui_component": "tax_regime_comparison",
    }


@mcp.tool(
    description="Generate the ITR JSON for upload to incometax.gov.in. Requires compute to "
    "have run and ALL non-zero + personal sections confirmed (filed numbers come from "
    "confirmed data only)."
)
def tax_generate_itr(user_id: int, assessment_year: str = "2026-27") -> dict:
    try:
        ctx = resolve_context_from_env(user_id=user_id)
    except RuntimeError as exc:
        return _make_error_response("auth_error", str(exc))
    try:
        result = service.generate_itr(ctx.user_id, assessment_year)
    except service.FilingNotFound:
        return _make_error_response("validation_error", f"No filing for AY {assessment_year}.")
    except service.NotComputed as exc:
        return _make_error_response("validation_error", f"Run tax_compute first (status: {exc.status}).")
    except service.UnconfirmedSections as exc:
        return _make_error_response(
            "validation_error",
            f"Cannot generate ITR — verify these first: {', '.join(exc.sections)}.",
        )
    except service.ValidationFailed as exc:
        return {
            "agent_summary": (
                f"Cannot generate ITR — {len(exc.errors)} validation error(s) must be resolved:\n"
                + "\n".join(f"• {e}" for e in exc.errors)
            ),
            "ui_data": {
                "assessment_year": assessment_year,
                "status": "validation_failed",
                "errors": exc.errors,
                "issues": [i.model_dump() for i in exc.result.errors],
            },
            "ui_component": "tax_validation_errors",
        }
    except service.ITRBuildError as exc:
        return _make_error_response("tool_error", str(exc))
    except service.SchemaInvalid as exc:
        # The built JSON fails CBDT portal validation (schema + business rules).
        return {
            "agent_summary": (
                f"⚠️ Generated {exc.itr_form} JSON has {len(exc.errors)} portal-validation "
                f"error(s) that would cause rejection:\n"
                + "\n".join(f"• {e}" for e in exc.errors[:10])
                + ("\n..." if len(exc.errors) > 10 else "")
            ),
            "ui_data": {
                "assessment_year": assessment_year,
                "status": "schema_validation_failed",
                "errors": exc.errors[:20],
                "warnings": exc.warnings[:10],
                "issues": [i.model_dump() for i in exc.result.errors[:20]],
            },
            "ui_component": "tax_validation_errors",
        }
    return {
        "agent_summary": f"✅ {result.itr_form} JSON ready for AY {assessment_year}. "
                         f"Download at {result.download_path}, then upload at incometax.gov.in.",
        "ui_data": {"itr_form": result.itr_form, "download_path": result.download_path,
                    "status": "exported", "warnings": result.warnings},
        "ui_component": "tax_itr_download",
    }


if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(level="INFO", format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    log.info("Starting Arth tax MCP server on http://127.0.0.1:8766/mcp ...")
    mcp.run(transport="streamable-http")
