"""Test the hybrid table+text parser on a real Form 16 PDF."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pdfplumber
from finagent.connectors.form16_text_parser import parse_form16_pdf, parse_form16_text
from finagent.connectors.form16_table_parser import parse_form16_tables, parse_form16_part_a_tables


def main():
    if len(sys.argv) < 2:
        print("Usage: python scripts/test_hybrid_parser.py /path/to/form16.pdf")
        sys.exit(1)

    pdf_path = Path(sys.argv[1])
    print(f"Testing hybrid parser on: {pdf_path.name}")
    print("=" * 70)

    # Run hybrid parser
    result = parse_form16_pdf(pdf_path)

    part_a = result["form16"]["part_a"]
    part_b = result["form16"]["part_b"]

    print("\n--- HYBRID RESULT ---\n")
    print("Part A:")
    print(f"  Employer: {part_a['employer']['name']}")
    print(f"  TAN: {part_a['employer']['tan']}")
    print(f"  Employee: {part_a['employee']['name']}")
    print(f"  PAN: {part_a['employee']['pan']}")
    print(f"  Assessment Year: {part_a['assessment_year']}")
    tds_data = part_a.get("quarterly_tds_summary", part_a.get("total_tds", {}))
    if "total_tds" in tds_data:
        print(f"  TDS Deducted: {tds_data['total_tds']['deducted']:,.0f}")
        print(f"  TDS Deposited: {tds_data['total_tds']['deposited']:,.0f}")
        quarters = tds_data.get("quarters", [])
    else:
        print(f"  TDS Deducted: {tds_data.get('deducted', 0):,.0f}")
        quarters = []
    print(f"  Quarters: {len(quarters)}")
    for q in quarters:
        print(f"    {q['quarter']}: paid={q['amount_paid']:,.0f} ded={q['tds_deducted']:,.0f} dep={q['tds_deposited']:,.0f}")

    print("\nPart B - Gross Salary:")
    gs = part_b["gross_salary"]
    print(f"  17(1) Salary: {gs['section_17_1_salary']:,.0f}")
    print(f"  17(2) Perquisites: {gs['section_17_2_perquisites']:,.0f}")
    print(f"  17(3) Profits in lieu: {gs['section_17_3_profits_in_lieu']:,.0f}")
    print(f"  Total: {gs['total']:,.0f}")

    print("\nPart B - Section 10 Exemptions:")
    ex = part_b["allowances_exempt_under_section_10"]
    print(f"  HRA: {ex['house_rent_allowance']:,.0f}")
    print(f"  LTA: {ex['leave_travel_allowance']:,.0f}")
    print(f"  Total Exemption: {ex['total_exemption']:,.0f}")

    print("\nPart B - Section 16:")
    s16 = part_b["deductions_under_section_16"]
    print(f"  Standard Deduction: {s16['standard_deduction']:,.0f}")
    print(f"  Entertainment: {s16['entertainment_allowance']:,.0f}")
    print(f"  Professional Tax: {s16['professional_tax']:,.0f}")

    print(f"\nPart B - Income under Salaries: {part_b['income_chargeable_under_salaries']:,.0f}")
    print(f"Part B - Gross Total Income: {part_b['gross_total_income']:,.0f}")

    print("\nPart B - Chapter VI-A:")
    vi_a = part_b["chapter_vi_a_deductions"]
    print(f"  80C gross: {vi_a['section_80C']['gross_amount']:,.0f}")
    print(f"  80C deductible: {vi_a['section_80C']['deductible_amount']:,.0f}")
    print(f"  80CCC: {vi_a['section_80CCC']['deductible_amount']:,.0f}")
    print(f"  80CCD(1): {vi_a['section_80CCD_1']['deductible_amount']:,.0f}")
    print(f"  80CCD(1B): {vi_a['section_80CCD_1B']['deductible_amount']:,.0f}")
    print(f"  80CCD(2): {vi_a['section_80CCD_2']['deductible_amount']:,.0f}")
    print(f"  80D: {vi_a['section_80D']['deductible_amount']:,.0f}")
    print(f"  80E: {vi_a['section_80E']['deductible_amount']:,.0f}")
    print(f"  80G: {vi_a['section_80G']['deductible_amount']:,.0f}")
    print(f"  80TTA: {vi_a['section_80TTA']['deductible_amount']:,.0f}")
    print(f"  Total VI-A: {vi_a['total_deductions']:,.0f}")

    print(f"\nPart B - Total Taxable Income: {part_b['total_taxable_income']:,.0f}")

    print("\nPart B - Tax Computation:")
    tax = part_b["tax_computation"]
    print(f"  Tax on income: {tax['tax_on_total_income']:,.0f}")
    print(f"  Rebate 87A: {tax['rebate_87a']:,.0f}")
    print(f"  Surcharge: {tax['surcharge']:,.0f}")
    print(f"  Cess: {tax['health_education_cess']:,.0f}")
    print(f"  Relief 89: {tax['relief_89']:,.0f}")
    print(f"  Net tax payable: {tax['net_tax_payable']:,.0f}")

    # --- Compare with text-only ---
    print("\n" + "=" * 70)
    print("COMPARISON: Table vs Text-Only")
    print("=" * 70)

    with pdfplumber.open(pdf_path) as pdf:
        raw_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    text_only = parse_form16_text(raw_text)
    text_b = text_only["form16"]["part_b"]

    comparisons = [
        ("Gross Salary Total", gs["total"], text_b["gross_salary"]["total"]),
        ("17(1) Salary", gs["section_17_1_salary"], text_b["gross_salary"]["section_17_1_salary"]),
        ("17(2) Perquisites", gs["section_17_2_perquisites"], text_b["gross_salary"]["section_17_2_perquisites"]),
        ("Standard Deduction", s16["standard_deduction"], text_b["deductions_under_section_16"]["standard_deduction"]),
        ("Income under Salaries", part_b["income_chargeable_under_salaries"], text_b["income_chargeable_under_salaries"]),
        ("Gross Total Income", part_b["gross_total_income"], text_b["gross_total_income"]),
        ("80CCD(2)", vi_a["section_80CCD_2"]["deductible_amount"], text_b["chapter_vi_a_deductions"]["section_80CCD_2"]["deductible_amount"]),
        ("Total VI-A", vi_a["total_deductions"], text_b["chapter_vi_a_deductions"]["total_deductions"]),
        ("Total Taxable Income", part_b["total_taxable_income"], text_b["total_taxable_income"]),
        ("Tax on Income", tax["tax_on_total_income"], text_b["tax_computation"]["tax_on_total_income"]),
        ("Surcharge", tax["surcharge"], text_b["tax_computation"]["surcharge"]),
        ("Cess", tax["health_education_cess"], text_b["tax_computation"]["health_education_cess"]),
        ("Net Tax Payable", tax["net_tax_payable"], text_b["tax_computation"]["net_tax_payable"]),
    ]

    print(f"\n{'Field':<25} {'Hybrid (Table)':<18} {'Text-Only':<18} {'Match'}")
    print("-" * 75)
    for name, hybrid_val, text_val in comparisons:
        match = "✅" if abs(hybrid_val - text_val) < 1 else "❌ DIFF"
        print(f"{name:<25} {hybrid_val:>15,.0f}   {text_val:>15,.0f}   {match}")


if __name__ == "__main__":
    main()
