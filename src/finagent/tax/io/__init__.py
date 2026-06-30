"""IO layer — data movement only, ZERO tax logic.

Assembler: merges raw parsed-document dicts + manual inputs into a TaxFiling.
Assembly always happens at write time (upload). DB is the authoritative assembled
view — tax_get_schema reads directly from DB without re-assembling.
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling


# Maps doc_type → sections it populates. Used to:
# (a) determine which sections to snapshot for auto-unconfirm comparison
# (b) determine which user_overridden_sections to skip
DOC_TYPE_TO_SECTIONS: dict[str, list[str]] = {
    "form16":       ["salary", "deductions"],
    "bank_interest": ["interest"],
    "mf_capital_gains": ["capgains"],
    "stock_pnl":    ["capgains"],
    "capital_gains": ["capgains"],
    "ais":          ["interest", "capgains", "tds"],
}


def _snapshot_sections(filing: TaxFiling, sections: list[str]) -> dict:
    """Capture field values for listed sections before assembly.

    Uses SECTION_FIELD_MAP to generically snapshot any confirmable section.
    This ensures new sections are automatically covered without manual additions.
    """
    from finagent.models.tax import SECTION_FIELD_MAP

    snap = {}
    for s in sections:
        spec = SECTION_FIELD_MAP.get(s)
        if not spec:
            continue
        model_path = spec.get("model_path")
        fields = spec.get("fields", [])
        if spec.get("type") == "property_list":
            # House property — snapshot the serialized list
            obj = getattr(filing, model_path, None)
            snap[s] = obj.model_dump() if obj else {}
        elif model_path is None:
            # Top-level fields (tds)
            snap[s] = {f: getattr(filing, f, 0) for f in fields}
        else:
            obj = getattr(filing, model_path, None)
            if obj:
                snap[s] = {f: getattr(obj, f, 0) for f in fields}
            else:
                snap[s] = {}
    return snap


def _unconfirm_changed_sections(filing: TaxFiling, before: dict, sections: list[str]) -> None:
    """Unconfirm any section whose field values changed during assembly."""
    after = _snapshot_sections(filing, sections)
    for s in sections:
        if before.get(s) != after.get(s):
            filing.unconfirm_section(s)


_STANDARD_DEDUCTION_AY2026 = 75000.0
_PROFESSIONAL_TAX_CAP = 2500.0


def _aggregate_salary(employer_salaries: list) -> "SalaryIncome":
    """Sum across multiple Form 16s (multi-employer / mid-year job switch).

    Rules:
    - gross_salary, perquisites, profits_in_lieu, hra_exemption,
      lta_exemption, other_exemptions, tds_deducted — SUM
    - standard_deduction — fixed ₹75,000 (AY 2026-27), not multiplied per employer
    - professional_tax — SUM but cap at ₹2,500/year
    - employer_name — primary (first) employer; full list in salary_breakup
    - salary_breakup — concatenate all employer breakups
    """
    from finagent.models.tax import SalaryIncome

    if not employer_salaries:
        return SalaryIncome()

    agg = SalaryIncome()
    breakups = []
    for s in employer_salaries:
        agg.gross_salary       += s.gross_salary
        agg.perquisites        += s.perquisites
        agg.profits_in_lieu    += s.profits_in_lieu
        agg.hra_exemption      += s.hra_exemption
        agg.lta_exemption      += s.lta_exemption
        agg.other_exemptions   += s.other_exemptions
        agg.tds_deducted       += s.tds_deducted
        agg.professional_tax   += s.professional_tax
        if s.salary_breakup:
            breakups.extend(s.salary_breakup)

    # Statutory caps
    agg.standard_deduction = _STANDARD_DEDUCTION_AY2026
    agg.professional_tax   = min(agg.professional_tax, _PROFESSIONAL_TAX_CAP)

    # Primary employer name + full list embedded in breakup
    agg.employer_name   = employer_salaries[0].employer_name
    agg.salary_breakup  = breakups
    return agg


def apply_form16(filing: TaxFiling, form16_results) -> TaxFiling:
    """Apply parsed Form 16 result(s) to filing.

    Supports multiple Form 16s (multi-employer / mid-year job switch):
    - Merges incoming results into filing.employer_salaries, deduped by employer_tan
      (falls back to employer_name if TAN absent).
    - Recomputes filing.salary as the sum across all employer_salaries.
    - Respects user_overridden_sections and section_confirmations for 'salary' and 'deductions'.
    - Auto-unconfirms sections where values change.
    """
    results = [
        r for r in (form16_results or [])
        if hasattr(r, "salary") and hasattr(r, "deductions")
    ]
    if not results:
        return filing

    before = _snapshot_sections(filing, ["salary", "deductions"])
    protected = set(filing.user_overridden_sections) | set(filing.section_confirmations.keys())

    if "salary" not in protected:
        # Merge incoming employer records — dedup by TAN or employer_name.
        # When multiple results share the same key (re-parses of the same doc),
        # keep the highest-confidence version.
        existing: dict[str, tuple[float, object]] = {
            (s.employer_tan or s.employer_name): (0.0, s)
            for s in filing.employer_salaries
        }
        for r in results:
            key = r.salary.employer_tan or r.salary.employer_name or str(len(existing))
            conf = getattr(r, "confidence", 0.0)
            prev_conf = existing.get(key, (-1.0, None))[0]
            if conf >= prev_conf:
                existing[key] = (conf, r.salary)
        filing.employer_salaries = [v[1] for v in existing.values()]
        filing.salary = _aggregate_salary(filing.employer_salaries)

    if "deductions" not in protected:
        # Deductions: take highest-confidence Form 16 (usually only one has full deduction data)
        # TODO: multi-employer deduction aggregation if needed
        best = max(results, key=lambda r: getattr(r, "confidence", 0.0))
        filing.deductions = best.deductions

    _unconfirm_changed_sections(filing, before, ["salary", "deductions"])
    return filing


def assemble(
    user_id: int,
    parsed_documents: list[dict] | None = None,
    manual_inputs: dict | None = None,
    base: TaxFiling | None = None,
) -> TaxFiling:
    """Merge parsed documents + manual inputs into a TaxFiling.

    - Skips sections in filing.user_overridden_sections (user/agent edits protected).
    - Skips sections already confirmed in filing.section_confirmations
      (user has verified the data — don't overwrite behind their back).
    - Auto-unconfirms sections where assembled values differ from prior values.
    - Should be called at document upload time; result saved to DB.
    """
    filing = base or TaxFiling(user_id=user_id)
    overridden = set(filing.user_overridden_sections)
    confirmed = set(filing.section_confirmations.keys())

    for doc in parsed_documents or []:
        dtype = doc.get("doc_type")
        data = doc.get("extraction_json") or {}
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            continue

        sections_for_doc = DOC_TYPE_TO_SECTIONS.get(dtype, [])

        # Skip this document entirely if ALL its target sections are already
        # confirmed or user-overridden — nothing to do.
        protected = overridden | confirmed
        if sections_for_doc and all(s in protected for s in sections_for_doc):
            continue

        before = _snapshot_sections(filing, sections_for_doc)

        if dtype == "form16":
            # Normalise extraction shape:
            # UI  → [{salary: {gross_salary: ...}, deductions: {...}}]
            # MCP → {data: {gross_salary: ...}}
            # flat → {gross_salary: ...}
            salary_dict = data.get("salary")
            if isinstance(salary_dict, dict):
                src = salary_dict
            elif "gross_salary" in data:
                src = data
            else:
                src = data.get("data") or {}

            if "salary" not in protected and src.get("gross_salary"):
                from finagent.models.tax import SalaryIncome as _SI
                _float = lambda k: float(src.get(k) or 0)
                emp = _SI(
                    employer_name   = src.get("employer_name", ""),
                    employer_tan    = src.get("employer_tan", ""),
                    employer_address = src.get("employer_address", ""),
                    employer_city   = src.get("employer_city", ""),
                    employer_state  = src.get("employer_state", ""),
                    employer_pin_code = src.get("employer_pin_code", "") or src.get("employer_pincode", ""),
                    gross_salary    = _float("gross_salary"),
                    perquisites     = _float("perquisites"),
                    profits_in_lieu = _float("profits_in_lieu"),
                    hra_exemption   = _float("hra_exemption"),
                    lta_exemption   = _float("lta_exemption"),
                    other_exemptions= _float("other_exemptions"),
                    standard_deduction = _float("standard_deduction"),
                    professional_tax   = _float("professional_tax"),
                    tds_deducted       = _float("tds_deducted"),
                    salary_breakup     = src.get("salary_breakup") or [],
                )
                # Dedup by TAN or employer_name; last upload wins per employer
                key = emp.employer_tan or emp.employer_name or doc.get("filename", "")
                existing_map = {
                    (s.employer_tan or s.employer_name): s
                    for s in filing.employer_salaries
                }
                existing_map[key] = emp
                filing.employer_salaries = list(existing_map.values())
                filing.salary = _aggregate_salary(filing.employer_salaries)

            if "deductions" not in protected:
                ded_dict = data.get("deductions")
                if isinstance(ded_dict, dict):
                    d = filing.deductions
                    _fd = lambda k, default: float(ded_dict.get(k) or default)
                    if ded_dict.get("section_80c"):
                        # section_80c maps to epf_contribution as a placeholder
                        # (Form 16 text parser doesn't break down 80C components)
                        d.epf_contribution = _fd("section_80c", d.epf_contribution)
                    if ded_dict.get("health_insurance"):
                        d.self_premium = _fd("health_insurance", d.self_premium)

        elif dtype == "bank_interest" and "interest" not in protected:
            i = filing.interest_income
            i.savings_interest = float(data.get("savings_interest", i.savings_interest) or 0)
            i.fd_interest      = float(data.get("fd_interest",      i.fd_interest)      or 0)

        elif dtype in ("mf_capital_gains", "stock_pnl", "capital_gains") and "capgains" not in protected:
            cg = filing.capital_gains
            cg.equity_stcg = float(data.get("equity_stcg", cg.equity_stcg) or 0)
            cg.equity_ltcg = float(data.get("equity_ltcg", cg.equity_ltcg) or 0)
            cg.mf_stcg     = float(data.get("mf_stcg",     cg.mf_stcg)     or 0)
            cg.mf_ltcg     = float(data.get("mf_ltcg",     cg.mf_ltcg)     or 0)

        _unconfirm_changed_sections(filing, before, sections_for_doc)

    for section, values in (manual_inputs or {}).items():
        obj = getattr(filing, section, None)
        if obj is None or not isinstance(values, dict):
            continue
        for field_name, val in values.items():
            if hasattr(obj, field_name):
                setattr(obj, field_name, val)

    filing.determine_itr_form()
    return filing


__all__ = ["apply_form16", "assemble", "DOC_TYPE_TO_SECTIONS"]
