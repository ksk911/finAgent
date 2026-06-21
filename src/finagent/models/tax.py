"""Tax domain models for Arth's digital CA feature.

Covers AY 2026-27 (FY 2025-26) filing under Income Tax Act, 1961.
"""

from dataclasses import dataclass, field
from enum import Enum


class TaxRegime(Enum):
    """Income tax regime options."""

    OLD = "old"
    NEW = "new"


class ITRForm(Enum):
    """ITR form types supported."""

    ITR1 = "ITR-1"  # Salary + 1 house property + other sources (< ₹50L)
    ITR2 = "ITR-2"  # Salary + capital gains + multiple properties + foreign


@dataclass
class SalaryIncome:
    """Extracted from Form 16 Part B."""

    employer_name: str = ""
    employer_tan: str = ""
    assessment_year: str = ""
    gross_salary: float = 0  # Section 17(1)
    perquisites: float = 0  # Section 17(2)
    profits_in_lieu: float = 0  # Section 17(3)

    # Exemptions under Section 10
    hra_exemption: float = 0
    lta_exemption: float = 0
    other_exemptions: float = 0

    # Section 16 deductions
    standard_deduction: float = 0  # Set from Form 16; calculator applies regime-appropriate fallback
    professional_tax: float = 0
    entertainment_allowance: float = 0

    # TDS
    tds_deducted: float = 0
    tds_deposited: float = 0

    # Salary breakup from Form 16 Annexure / Form 12BA
    # List of {"component": "Basic Pay", "amount": 3579762} dicts
    salary_breakup: list[dict] = field(default_factory=list)


@dataclass
class CapitalGains:
    """Computed from MF transactions + other asset sales."""

    # Equity (MF + Stocks) — LTCG above ₹1.25L taxed at 12.5%
    equity_stcg: float = 0  # Short-term (< 12 months) @ 20%
    equity_ltcg: float = 0  # Long-term (≥ 12 months) @ 12.5%
    equity_ltcg_exempt: float = 0  # First ₹1.25L exempt

    # Debt MF — taxed at slab rate
    debt_stcg: float = 0
    debt_ltcg: float = 0

    # Property
    property_stcg: float = 0
    property_ltcg: float = 0

    # Grandfathering (for pre-2018 equity)
    grandfathered_amount: float = 0

    # Transaction details for Schedule 112A
    equity_transactions: list[dict] = field(default_factory=list)


@dataclass
class OtherIncome:
    """Interest, dividends, rental, etc."""

    savings_interest: float = 0  # 80TTA deduction up to ₹10K
    fd_interest: float = 0
    rd_interest: float = 0
    dividend_income: float = 0  # Taxable from FY 2020-21
    rental_income: float = 0
    rental_municipal_tax: float = 0
    other_sources: float = 0


@dataclass
class Deductions:
    """Chapter VI-A deductions (applicable under old regime)."""

    # Section 80C (max ₹1.5L)
    epf_contribution: float = 0
    ppf_contribution: float = 0
    elss_investment: float = 0
    life_insurance: float = 0
    nsc: float = 0
    tuition_fees: float = 0
    home_loan_principal: float = 0
    sukanya_samriddhi: float = 0
    tax_saver_fd: float = 0

    @property
    def sec_80c_total(self) -> float:
        """Sum of all 80C components, capped at ₹1.5L."""
        raw = (
            self.epf_contribution
            + self.ppf_contribution
            + self.elss_investment
            + self.life_insurance
            + self.nsc
            + self.tuition_fees
            + self.home_loan_principal
            + self.sukanya_samriddhi
            + self.tax_saver_fd
        )
        return min(raw, 150000)

    # Section 80CCD(1B) — NPS additional (max ₹50K)
    nps_additional: float = 0

    # Section 80CCD(2) — Employer NPS contribution (max 14% of basic for govt, 10% for others)
    # Allowed under BOTH old and new regimes
    employer_nps_80ccd2: float = 0

    # Section 80D — Medical insurance
    self_premium: float = 0  # Max ₹25K (₹50K if senior)
    parents_premium: float = 0  # Max ₹25K (₹50K if senior parent)
    preventive_health: float = 0  # Max ₹5K (within 80D limit)

    # Section 80E — Education loan interest (no limit)
    education_loan_interest: float = 0

    # Section 80G — Donations
    donations_100_pct: float = 0  # PM Relief etc
    donations_50_pct: float = 0  # Other eligible

    # Section 80TTA/80TTB
    savings_interest_deduction: float = 0  # Max ₹10K (₹50K for seniors)

    # Section 24(b) — Home loan interest
    home_loan_interest: float = 0  # Max ₹2L for self-occupied


@dataclass
class TaxComputation:
    """Result of tax computation for one regime."""

    regime: TaxRegime = TaxRegime.NEW
    gross_total_income: float = 0
    total_deductions: float = 0
    taxable_income: float = 0
    tax_on_income: float = 0
    surcharge: float = 0
    cess: float = 0  # 4% Health & Education cess
    total_tax_liability: float = 0
    tds_already_paid: float = 0
    advance_tax_paid: float = 0
    self_assessment_tax: float = 0
    tax_refund_or_payable: float = 0  # Negative = refund
    effective_tax_rate: float = 0
    rebate_87a: float = 0  # Up to ₹25K (new) / ₹12.5K (old)
    deduction_breakdown: dict = field(default_factory=dict)  # e.g. {"80C": 150000, "80CCD(2)": 357978}


@dataclass
class PersonalInfo:
    """Taxpayer personal details needed for ITR filing."""

    name: str = ""
    pan: str = ""
    aadhaar: str = ""
    dob: str = ""  # YYYY-MM-DD (ISO format for storage)
    mobile: str = ""
    email: str = ""
    address: str = ""
    city: str = ""
    state: str = ""
    pin_code: str = ""

    # Bank details (for refund)
    bank_name: str = ""
    bank_account: str = ""
    bank_ifsc: str = ""
    bank_type: str = "savings"  # savings | current

    # Section confirmation status (explicit user confirmation)
    confirmed_sections: list[str] = field(default_factory=list)
    # Valid values: "identity", "address", "bank"


@dataclass
class TaxFiling:
    """Complete tax filing for a user for one assessment year."""

    user_id: int = 0
    assessment_year: str = "2026-27"
    financial_year: str = "2025-26"
    itr_form: ITRForm | None = None
    status: str = "draft"  # draft | documents_parsed | computed | validated | exported

    # Taxpayer identity
    personal_info: PersonalInfo = field(default_factory=PersonalInfo)

    # Income sources
    salary: SalaryIncome = field(default_factory=SalaryIncome)
    capital_gains: CapitalGains = field(default_factory=CapitalGains)
    other_income: OtherIncome = field(default_factory=OtherIncome)
    deductions: Deductions = field(default_factory=Deductions)

    # Taxes already paid (from AIS)
    advance_tax_paid: float = 0
    self_assessment_tax_paid: float = 0

    # Computation results (both regimes computed, user picks or we recommend)
    old_regime: TaxComputation | None = None
    new_regime: TaxComputation | None = None
    recommended_regime: TaxRegime | None = None
    savings_from_recommendation: float = 0

    # Output
    itr_json: dict | None = None  # The JSON blob for portal upload
    validation_errors: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)

    def determine_itr_form(self) -> ITRForm:
        """Auto-detect which ITR form is needed.

        ITR-1 when ALL of:
        - Total income ≤ ₹50L
        - No capital gains except equity LTCG u/s 112A ≤ ₹1.25L (AY 2026-27)
        - No business income, no foreign assets

        ITR-2 when ANY of:
        - Equity STCG exists
        - Equity LTCG > ₹1.25L
        - Debt or property capital gains exist
        - Salary > ₹50L
        - Equity transactions listed (Schedule 112A detail needed)
        """
        # LTCG u/s 112A up to ₹1.25L is allowed in ITR-1 from AY 2026-27
        equity_ltcg_exceeds_limit = self.capital_gains.equity_ltcg > 125000

        needs_itr2 = (
            self.capital_gains.equity_stcg > 0
            or equity_ltcg_exceeds_limit
            or self.capital_gains.debt_stcg > 0
            or self.capital_gains.debt_ltcg > 0
            or self.capital_gains.property_stcg > 0
            or self.capital_gains.property_ltcg > 0
            or self.salary.gross_salary > 5000000  # > ₹50L
            or len(self.capital_gains.equity_transactions) > 0
        )
        self.itr_form = ITRForm.ITR2 if needs_itr2 else ITRForm.ITR1
        return self.itr_form
