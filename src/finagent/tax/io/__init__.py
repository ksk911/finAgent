"""IO layer — data movement only, ZERO tax logic.

Future home of the assembler: raw document extraction (SOURCE, read-only)
-> working ``TaxFiling``. Today the raw->working merge leaks into
``api/tax.py``; the canonical assembler lives here so Phase P2 makes the API
delegate to it (removing the leak) behind tests.

WORKING: ``assemble`` is callable and merges parsed-document dicts + manual
inputs into a ``TaxFiling``. v0 covers the common Form 16 / interest / capital
gains fields defensively; richer connectors land in P2. Self-contained — no
import of ``api`` (the dependency only ever points api -> tax, never back).
"""

from __future__ import annotations

from finagent.models.tax import TaxFiling


def apply_form16(filing: TaxFiling, form16_results) -> TaxFiling:
    """Apply parsed Form 16 result(s) to the filing's salary + deductions.

    Picks the highest-confidence extraction and overwrites ``salary`` and
    ``deductions``. Duck-typed: each result only needs ``.salary``,
    ``.deductions`` and optionally ``.confidence`` (matching
    ``connectors.form16.Form16Result``) — so ``io`` stays decoupled from the
    connectors package. Returns the same filing for chaining.

    This is the canonical Form 16 merge; ``api/tax.py`` delegates to it.
    """
    results = [
        r for r in (form16_results or [])
        if hasattr(r, "salary") and hasattr(r, "deductions")
    ]
    if not results:
        return filing
    best = max(results, key=lambda r: getattr(r, "confidence", 0.0))
    filing.salary = best.salary
    filing.deductions = best.deductions
    return filing


def assemble(
    user_id: int,
    parsed_documents: list[dict] | None = None,
    manual_inputs: dict | None = None,
    base: TaxFiling | None = None,
) -> TaxFiling:
    """Merge parsed documents + manual inputs into a ``TaxFiling`` (v0).

    Args:
        user_id: authenticated user id.
        parsed_documents: list of ``{doc_type, extraction_json}`` dicts
            (as returned by ``list_tax_documents``).
        manual_inputs: optional ``{section: {field: value}}`` overrides.
        base: optional existing filing to merge onto (preserves prior edits).
    """
    filing = base or TaxFiling(user_id=user_id)

    for doc in parsed_documents or []:
        dtype = doc.get("doc_type")
        data = doc.get("extraction_json") or {}
        if isinstance(data, list):
            data = data[0] if data else {}
        if not isinstance(data, dict):
            continue

        if dtype == "form16":
            s = filing.salary
            # extraction_json has two shapes depending on upload path:
            # UI  → _serialize(Form16Result) → [{salary: {gross_salary: ...}, deductions: {...}}]
            # MCP → _build_extraction_summary → {data: {gross_salary: ...}, domain: "tax"}
            # Normalise: try nested "salary" dict first, then flat, then "data" sub-dict.
            salary_dict = data.get("salary")
            if isinstance(salary_dict, dict):
                src = salary_dict
            elif "gross_salary" in data:
                src = data
            else:
                src = data.get("data") or {}

            _float = lambda k, default: float(src.get(k) or default)
            if src.get("gross_salary"):
                s.gross_salary    = _float("gross_salary",    s.gross_salary)
                s.perquisites     = _float("perquisites",     s.perquisites)
                s.profits_in_lieu = _float("profits_in_lieu", s.profits_in_lieu)
                s.hra_exemption   = _float("hra_exemption",   s.hra_exemption)
                s.lta_exemption   = _float("lta_exemption",   s.lta_exemption)
                s.other_exemptions= _float("other_exemptions",s.other_exemptions)
                s.standard_deduction = _float("standard_deduction", s.standard_deduction)
                s.professional_tax   = _float("professional_tax",   s.professional_tax)
                s.tds_deducted       = _float("tds_deducted",       s.tds_deducted)
            if src.get("employer_name"):
                s.employer_name = src["employer_name"]
            # salary_breakup list
            if src.get("salary_breakup"):
                s.salary_breakup = src["salary_breakup"]

            # Also pull deductions if present in the same record
            ded_dict = data.get("deductions")
            if isinstance(ded_dict, dict):
                d = filing.deductions
                _fd = lambda k, default: float(ded_dict.get(k) or default)
                if ded_dict.get("section_80c"):
                    d.section_80c = _fd("section_80c", d.section_80c)
                if ded_dict.get("health_insurance"):
                    d.health_insurance = _fd("health_insurance", d.health_insurance)
        elif dtype == "bank_interest":
            i = filing.interest_income
            i.savings_interest = float(data.get("savings_interest", i.savings_interest) or 0)
            i.fd_interest = float(data.get("fd_interest", i.fd_interest) or 0)
        elif dtype in ("mf_capital_gains", "stock_pnl", "capital_gains"):
            cg = filing.capital_gains
            cg.equity_stcg = float(data.get("equity_stcg", cg.equity_stcg) or 0)
            cg.equity_ltcg = float(data.get("equity_ltcg", cg.equity_ltcg) or 0)

    for section, values in (manual_inputs or {}).items():
        obj = getattr(filing, section, None)
        if obj is None or not isinstance(values, dict):
            continue
        for field_name, val in values.items():
            if hasattr(obj, field_name):
                setattr(obj, field_name, val)

    filing.determine_itr_form()
    return filing


__all__ = ["apply_form16", "assemble"]
