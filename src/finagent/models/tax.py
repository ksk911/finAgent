"""Tax domain models for Arth's digital CA feature.

Covers AY 2026-27 (FY 2025-26) filing under Income Tax Act, 1961.
"""

from enum import Enum
from datetime import datetime

# Domain models are Pydantic v2 BaseModels: validation on construction (type
# coercion + rejection of bad values) and clean serialization via model_dump /
# model_validate (the storage layer uses these instead of a hand-rolled walker).
# Taxation is precise work — a wrong type must fail loudly, not silently persist.
from pydantic import BaseModel, Field


class TaxRegime(Enum):
    """Income tax regime options."""

    OLD = "old"
    NEW = "new"


class ITRForm(Enum):
    """ITR form types supported."""

    ITR1 = "ITR-1"  # Salary + 1 house property + other sources (< ₹50L)
    ITR2 = "ITR-2"  # Salary + capital gains + multiple properties + foreign


# ---------------------------------------------------------------------------
# Section Verification (Arth's CA sign-off on income/deduction sections)
# ---------------------------------------------------------------------------

# Valid verdicts for field-level judgement
VALID_VERDICTS = ("matches_source", "user_confirmed", "calculated", "flagged")

# Valid sources for field-level judgement
VALID_SOURCES = ("form_16", "ais", "bank_cert", "cg_statement", "broker_pnl",
                 "user_verbal", "derived", "")

# Income/deduction section IDs that can be confirmed by Arth
# These are the top-level UI card IDs (not the detailed sub-sections)
CONFIRMABLE_SECTIONS = (
    "salary",
    "interest",
    "capgains",
    "house",
    "dividends",
    "crypto",
    "freelance",
    "winnings",
    "deductions",
    "tds",
    "foreign_assets",
)


class FieldJudgement(BaseModel):
    """Arth's per-field verification verdict for a tax filing section.

    Every non-zero field in a confirmed section must have a judgement entry.
    """

    field: str  # Field name, e.g. "gross_salary", "fd_interest"
    verdict: str  # "matches_source" | "user_confirmed" | "calculated" | "flagged"
    source: str = ""  # "form_16" | "ais" | "bank_cert" | "cg_statement" | "broker_pnl" | "user_verbal" | "derived"
    note: str = ""  # Required when verdict is "flagged" or "calculated"


class SectionConfirmation(BaseModel):
    """Arth's sign-off on one income/deduction section.

    Created when Arth calls tax_confirm_section after verifying a section
    with the user in conversation.
    """

    section: str  # "salary", "interest", "capgains", etc.
    confirmed_at: str = ""  # ISO timestamp
    judgements: list[FieldJudgement] = Field(default_factory=list)
    summary: str = ""  # One-line summary of the verification outcome


class SalaryIncome(BaseModel):
    """Extracted from Form 16 Part B."""

    employer_name: str = ""
    employer_tan: str = ""
    employer_address: str = ""  # Full address from Form 16 Part A
    employer_city: str = ""
    employer_state: str = ""
    employer_pin_code: str = ""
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
    salary_breakup: list[dict] = Field(default_factory=list)


class CapitalGains(BaseModel):
    """Computed from MF transactions + other asset sales."""

    # Equity (MF + Stocks) — LTCG above ₹1.25L taxed at 12.5%
    equity_stcg: float = 0  # Short-term (< 12 months) @ 20%
    equity_ltcg: float = 0  # Long-term (≥ 12 months) @ 12.5%
    equity_ltcg_exempt: float = 0  # First ₹1.25L exempt

    # Mutual Funds (separate from direct equity for reporting)
    mf_stcg: float = 0
    mf_ltcg: float = 0

    # Debt MF — taxed at slab rate
    debt_stcg: float = 0
    debt_ltcg: float = 0

    # F&O / Derivatives — non-speculative business income
    fno_profit: float = 0  # Net profit (or loss as negative)
    fno_turnover: float = 0  # For audit threshold check

    # RSU / ESOP capital gains
    rsu_sale: float = 0  # Sale value
    rsu_cost: float = 0  # FMV on vest date (cost basis)
    rsu_is_ltcg: bool = False  # True if held > 12 months from vest date

    # Property
    property_sale: float = 0
    property_cost: float = 0
    property_improvement: float = 0
    property_year: str = ""  # Year of purchase
    property_stcg: float = 0
    property_ltcg: float = 0

    # Gold & Others
    gold_sale: float = 0
    gold_cost: float = 0
    gold_year: str = ""  # Year of purchase for STCG/LTCG determination (LTCG if > 2 years)

    # Grandfathering (for pre-2018 equity)
    grandfathered_amount: float = 0

    # Transaction details for Schedule 112A
    equity_transactions: list[dict] = Field(default_factory=list)


class InterestIncome(BaseModel):
    """Interest income — Schedule OS, eligible for 80TTA/80TTB."""

    # Savings (80TTA/80TTB eligible)
    savings_interest: float = 0
    po_savings_interest: float = 0

    # Fixed/Recurring Deposits
    fd_interest: float = 0
    rd_interest: float = 0

    # P2P & Bonds (fully taxable, no 80TTA)
    p2p_interest: float = 0
    bond_interest: float = 0

    # EPF (taxable portion post-2021 for contributions > ₹2.5L)
    epf_interest: float = 0

    # IT Refund
    refund_interest: float = 0

    # Other
    other_interest: float = 0

    @property
    def total(self) -> float:
        return (self.savings_interest + self.po_savings_interest +
                self.fd_interest + self.rd_interest +
                self.p2p_interest + self.bond_interest +
                self.epf_interest + self.refund_interest + self.other_interest)

    @property
    def tta_eligible(self) -> float:
        """Amount eligible for 80TTA deduction (savings only)."""
        return self.savings_interest + self.po_savings_interest


class DividendIncome(BaseModel):
    """Dividend income — Schedule OS, taxable at slab rate."""

    total: float = 0  # From stocks, MFs, REITs


class WinningsIncome(BaseModel):
    """Lottery, gaming, betting — Schedule OS, Sec 115BB, flat 30%."""

    total: float = 0


class OtherIncome(BaseModel):
    """Catch-all for any other income under Schedule OS."""

    other_sources: float = 0  # Gifts > ₹50K, family pension, etc.


# ---------------------------------------------------------------------------
# Foreign Assets — Schedule FA (Disclosure only, not a taxable income head)
# ---------------------------------------------------------------------------


class ForeignBankAccount(BaseModel):
    """Table A1: Foreign bank accounts (savings, current, etc.)."""

    country_name: str = ""
    country_code: str = ""  # 2-letter ISO (e.g. "US")
    bank_name: str = ""
    bank_address: str = ""
    zip_code: str = ""
    account_number: str = ""
    owner_status: str = "OWNER"  # OWNER | BENEFICIAL_OWNER | BENIFICIARY
    account_open_date: str = ""  # YYYY-MM-DD
    peak_balance: float = 0  # INR, during the year
    closing_balance: float = 0  # INR, as on 31 Dec
    interest_accrued: float = 0  # INR, interest earned during FY


class ForeignCustodialAccount(BaseModel):
    """Table A2: Foreign custodial/depository accounts (brokerage accounts).

    For Indian investors using platforms like Vested, INDmoney, Interactive Brokers.
    """

    country_name: str = ""
    country_code: str = ""
    institution_name: str = ""  # e.g. "DriveWealth LLC" or "Interactive Brokers"
    institution_address: str = ""
    zip_code: str = ""
    account_number: str = ""
    status: str = "OWNER"  # OWNER | BENEFICIAL_OWNER | BENIFICIARY
    account_open_date: str = ""  # YYYY-MM-DD
    peak_balance: float = 0  # INR
    closing_balance: float = 0  # INR
    gross_amount_paid_credited: float = 0  # INR — dividends/interest/sale proceeds
    nature_of_amount: str = "D"  # I=Interest, D=Dividend, S=Sale proceeds, O=Other, N=None


class ForeignEquityDebtInterest(BaseModel):
    """Table A3: Foreign equity and debt interest held (stocks, ETFs, bonds).

    Each stock/ETF holding should be one entry (or aggregated per broker).
    """

    country_name: str = ""
    country_code: str = ""
    name_of_entity: str = ""  # e.g. "Apple Inc" or "Aggregate US Stocks"
    address_of_entity: str = ""
    zip_code: str = ""
    nature_of_entity: str = "Equity Shares"  # "Equity Shares" | "ETF" | "Bonds"
    date_acquired: str = ""  # YYYY-MM-DD (first purchase date)
    initial_value: float = 0  # INR, cost of acquisition
    peak_balance: float = 0  # INR, max market value during year
    closing_balance: float = 0  # INR, market value as on 31 Dec
    total_gross_amount_paid: float = 0  # INR, dividends + interest received
    total_gross_proceeds: float = 0  # INR, sale proceeds during FY


class ForeignCashValueInsurance(BaseModel):
    """Table A4: Foreign life insurance / annuity contracts."""

    country_name: str = ""
    country_code: str = ""
    institution_name: str = ""
    institution_address: str = ""
    zip_code: str = ""
    contract_date: str = ""  # YYYY-MM-DD
    cash_value_or_surrender_value: float = 0  # INR
    total_gross_amount_paid: float = 0  # INR


class ForeignFinancialInterest(BaseModel):
    """Table B1: Financial interest in any foreign entity.

    Covers direct ownership / beneficial interest in a foreign company,
    partnership, LLP, trust, etc. Relevant for ESOP holders.
    """

    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    nature_of_entity: str = ""  # e.g. "Company"
    name_of_entity: str = ""
    address_of_entity: str = ""
    nature_of_interest: str = "DIRECT"  # DIRECT | BENEFICIAL_OWNER | BENIFICIARY
    date_held: str = ""  # YYYY-MM-DD
    total_investment: float = 0  # INR
    income_from_interest: float = 0  # INR
    nature_of_income: str = "Dividend"  # Dividend, Interest, Capital Gains, etc.
    income_tax_amount: float = 0  # INR, tax on this income
    income_tax_schedule: str = "OS"  # SA|HP|CG|OS|EI|NI
    income_tax_schedule_no: str = "Schedule OS"


class ForeignImmovableProperty(BaseModel):
    """Table B2: Immovable property held outside India."""

    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    address_of_property: str = ""
    ownership: str = "DIRECT"  # DIRECT | BENEFICIAL_OWNER | BENIFICIARY
    date_of_acquisition: str = ""  # YYYY-MM-DD
    total_investment: float = 0  # INR
    income_from_property: float = 0  # INR
    nature_of_income: str = "Rental"
    income_tax_amount: float = 0  # INR
    income_tax_schedule: str = "HP"  # SA|HP|CG|OS|EI|NI
    income_tax_schedule_no: str = "Schedule HP"


class ForeignOtherAsset(BaseModel):
    """Table B3: Any other capital asset held outside India."""

    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    nature_of_asset: str = ""  # e.g. "Cryptocurrency", "Gold", etc.
    ownership: str = "DIRECT"  # DIRECT | BENEFICIAL_OWNER | BENIFICIARY
    date_of_acquisition: str = ""  # YYYY-MM-DD
    total_investment: float = 0  # INR
    income_from_asset: float = 0  # INR
    nature_of_income: str = "Capital Gains"
    income_tax_amount: float = 0  # INR
    income_tax_schedule: str = "CG"  # SA|HP|CG|OS|EI|NI
    income_tax_schedule_no: str = "Schedule CG"


class ForeignSigningAuthority(BaseModel):
    """Table C: Accounts where taxpayer has signing authority (not already included above)."""

    institution_name: str = ""
    institution_address: str = ""
    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    name_in_account: str = ""
    account_number: str = ""
    peak_balance: float = 0  # INR
    income_accrued_flag: str = "N"  # Y | N
    income_accrued: float = 0  # INR
    income_offered_amount: float = 0  # INR
    income_offered_schedule: str = "NI"  # SA|HP|CG|OS|EI|NI
    income_offered_schedule_no: str = ""


class ForeignTrust(BaseModel):
    """Table D: Trusts outside India where taxpayer is trustee/beneficiary."""

    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    name_of_trust: str = ""
    address_of_trust: str = ""
    name_of_other_trustees: str = ""
    address_of_other_trustees: str = ""
    name_of_settlor: str = ""
    address_of_settlor: str = ""
    name_of_beneficiaries: str = ""
    address_of_beneficiaries: str = ""
    date_held: str = ""  # YYYY-MM-DD
    income_derived_flag: str = "N"  # Y | N
    income_from_trust: float = 0  # INR
    income_offered_amount: float = 0  # INR
    income_offered_schedule: str = "NI"  # SA|HP|CG|OS|EI|NI
    income_offered_schedule_no: str = ""


class ForeignOtherIncome(BaseModel):
    """Table E: Any other income from any source outside India."""

    country_name: str = ""
    country_code: str = ""
    zip_code: str = ""
    name_of_person: str = ""  # Person/entity from whom income derived
    address_of_person: str = ""
    income_derived: float = 0  # INR
    nature_of_income: str = ""  # e.g. "Dividend", "Interest", "Capital Gains"
    income_taxable_flag: str = "Y"  # Y | N
    income_offered_amount: float = 0  # INR
    income_offered_schedule: str = "OS"  # SA|HP|CG|OS|EI|NI
    income_offered_schedule_no: str = "Schedule OS"


class ForeignAssets(BaseModel):
    """Schedule FA — Details of Foreign Assets and Income from sources outside India.

    This is a DISCLOSURE schedule. It does NOT add new taxable income — the income
    is already reported in the appropriate schedule (CG, OS, etc.). Schedule FA
    exists solely for compliance with the Black Money Act, 2015.

    Mandatory for all Resident and Ordinarily Resident (ROR) taxpayers who held
    any foreign asset at any time during the calendar year (1 Jan - 31 Dec 2025
    for AY 2026-27), even if no income was earned from it.

    Non-disclosure penalty: ₹10 lakh per year under Black Money Act.
    """

    # Table A1: Foreign bank accounts
    bank_accounts: list[ForeignBankAccount] = Field(default_factory=list)

    # Table A2: Foreign custodial/depository accounts (brokerage)
    custodial_accounts: list[ForeignCustodialAccount] = Field(default_factory=list)

    # Table A3: Foreign equity/debt interest (stocks, ETFs, bonds)
    equity_debt_interests: list[ForeignEquityDebtInterest] = Field(default_factory=list)

    # Table A4: Foreign life insurance / annuity
    cash_value_insurance: list[ForeignCashValueInsurance] = Field(default_factory=list)

    # Table B1: Financial interest in foreign entity
    financial_interests: list[ForeignFinancialInterest] = Field(default_factory=list)

    # Table B2: Immovable property outside India
    immovable_properties: list[ForeignImmovableProperty] = Field(default_factory=list)

    # Table B3: Other capital assets outside India
    other_assets: list[ForeignOtherAsset] = Field(default_factory=list)

    # Table C: Signing authority accounts
    signing_authority_accounts: list[ForeignSigningAuthority] = Field(default_factory=list)

    # Table D: Foreign trusts
    trusts: list[ForeignTrust] = Field(default_factory=list)

    # Table E: Other income from sources outside India
    other_income: list[ForeignOtherIncome] = Field(default_factory=list)

    @property
    def has_any_assets(self) -> bool:
        """Return True if any foreign asset is declared."""
        return bool(
            self.bank_accounts
            or self.custodial_accounts
            or self.equity_debt_interests
            or self.cash_value_insurance
            or self.financial_interests
            or self.immovable_properties
            or self.other_assets
            or self.signing_authority_accounts
            or self.trusts
            or self.other_income
        )


class CryptoIncome(BaseModel):
    """Virtual Digital Assets (VDA) — Schedule VDA in ITR.

    Flat 30% tax on gains. No deductions except cost of acquisition.
    No set-off against other income. 1% TDS on transfers > ₹50K.
    """

    sale_value: float = 0  # Total sale/transfer value
    cost_of_acquisition: float = 0  # Purchase cost (only deduction allowed)

    @property
    def taxable_gain(self) -> float:
        return max(0, self.sale_value - self.cost_of_acquisition)


class FreelanceIncome(BaseModel):
    """Professional/Business income — Schedule BP (44ADA presumptive).

    For salaried users with side income from consulting, tutoring, content creation.
    Under 44ADA: 50% of gross receipts is deemed profit if receipts < ₹75L.
    """

    gross_receipts: float = 0
    expenses: float = 0  # Only relevant if NOT using presumptive (44ADA)
    use_presumptive: bool = True  # Default to 44ADA

    @property
    def taxable_profit(self) -> float:
        if self.use_presumptive:
            return self.gross_receipts * 0.5  # 50% deemed profit under 44ADA
        return max(0, self.gross_receipts - self.expenses)


class HousePropertyEntry(BaseModel):
    """A single house property — self-occupied or let-out."""

    property_type: str = "self_occupied"  # "self_occupied" | "let_out"
    address: str = ""
    ownership_pct: float = 100
    coowner: str = ""
    coowner_pan: str = ""

    # Rental (only for let_out)
    tenant: str = ""
    tenant_pan: str = ""
    annual_rent: float = 0
    municipal_tax: float = 0

    # Loan details
    loan_interest: float = 0  # Sec 24(b): max ₹2L for self-occupied, no cap for let-out
    pre_construction_interest: float = 0  # Claimed over 5 years
    lender_name: str = ""
    lender_pan: str = ""
    loan_date: str = ""  # YYYY-MM-DD

    @property
    def net_income(self) -> float:
        """Compute net income for this property."""
        if self.property_type == "self_occupied":
            # Annual value = 0, only loss from interest (capped at ₹2L)
            return -min(self.loan_interest + (self.pre_construction_interest / 5), 200000)
        else:
            # Let-out: NAV = Rent - Municipal Tax, then 30% std deduction
            nav = max(0, self.annual_rent - self.municipal_tax)
            std_deduction = nav * 0.30
            total_interest = self.loan_interest + (self.pre_construction_interest / 5)
            return nav - std_deduction - total_interest


class HouseProperty(BaseModel):
    """All house properties for a taxpayer — ITR Schedule HP."""

    properties: list[HousePropertyEntry] = Field(default_factory=list)

    @property
    def net_income(self) -> float:
        """Total net income from all house properties."""
        return sum(p.net_income for p in self.properties)

    # Legacy compat fields — used by old code paths
    # These map to the first self-occupied and first let-out property
    @property
    def self_loan_interest(self) -> float:
        for p in self.properties:
            if p.property_type == "self_occupied":
                return p.loan_interest
        return 0

    @property
    def rent_annual(self) -> float:
        for p in self.properties:
            if p.property_type == "let_out":
                return p.annual_rent
        return 0


class Deductions(BaseModel):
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

    # Section 80EEB — Electric vehicle loan interest (max ₹1.5L)
    ev_loan_interest: float = 0

    # Section 80G — Donations
    donations_100_pct: float = 0  # PM Relief etc
    donations_50_pct: float = 0  # Other eligible

    # Section 80GG — Rent paid without HRA
    rent_80gg_monthly: float = 0
    rent_80gg_months: int = 12

    # Section 80DD — Disabled dependent (₹75K / ₹1.25L)
    disability_dependent: float = 0

    # Section 80U — Self disability (₹75K / ₹1.25L)
    disability_self: float = 0

    # Section 80DDB — Specified diseases (₹40K / ₹1L for seniors)
    specified_disease: float = 0

    # Section 80TTA/80TTB
    savings_interest_deduction: float = 0  # Max ₹10K (₹50K for seniors)

    # Section 24(b) — Home loan interest
    home_loan_interest: float = 0  # Max ₹2L for self-occupied


class TaxComputation(BaseModel):
    """Result of tax computation for one regime."""

    regime: TaxRegime = TaxRegime.NEW
    gross_total_income: float = 0
    total_deductions: float = 0
    taxable_income: float = 0
    tax_on_income: float = 0  # Aggregate: slab tax + special rate CG + flat rate (crypto/winnings)
    surcharge: float = 0
    cess: float = 0  # 4% Health & Education cess
    total_tax_liability: float = 0
    tds_already_paid: float = 0  # TDS salary + non-salary + TCS
    advance_tax_paid: float = 0
    self_assessment_tax: float = 0
    tax_refund_or_payable: float = 0  # Negative = refund
    effective_tax_rate: float = 0
    rebate_87a: float = 0  # Up to ₹60K (new) / ₹12.5K (old)
    deduction_breakdown: dict = Field(default_factory=dict)  # e.g. {"80C": 150000, "80CCD(2)": 357978}


class PersonalInfo(BaseModel):
    """Taxpayer personal details needed for ITR filing."""

    name: str = ""  # Full name (legacy / display)
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""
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
    confirmed_sections: list[str] = Field(default_factory=list)
    # Valid values: "identity", "address", "bank"


class TaxFiling(BaseModel):
    """Complete tax filing for a user for one assessment year."""

    user_id: int = 0
    assessment_year: str = "2026-27"
    financial_year: str = "2025-26"
    itr_form: ITRForm | None = None
    status: str = "draft"  # draft | documents_parsed | computed | validated | exported

    # Taxpayer identity
    personal_info: PersonalInfo = Field(default_factory=PersonalInfo)

    # Income sources
    # employer_salaries: raw per-employer Form 16 data (one entry per Form 16 uploaded).
    # salary: aggregate computed by summing across employer_salaries. This is what
    # the tax engine and ITR builder use. Never edit salary directly — edit
    # employer_salaries and call _aggregate_salary().
    employer_salaries: list[SalaryIncome] = Field(default_factory=list)
    salary: SalaryIncome = Field(default_factory=SalaryIncome)
    capital_gains: CapitalGains = Field(default_factory=CapitalGains)
    interest_income: InterestIncome = Field(default_factory=InterestIncome)
    dividend_income: DividendIncome = Field(default_factory=DividendIncome)
    winnings_income: WinningsIncome = Field(default_factory=WinningsIncome)
    other_income: OtherIncome = Field(default_factory=OtherIncome)
    house_property: HouseProperty = Field(default_factory=HouseProperty)
    crypto_income: CryptoIncome = Field(default_factory=CryptoIncome)
    freelance_income: FreelanceIncome = Field(default_factory=FreelanceIncome)
    deductions: Deductions = Field(default_factory=Deductions)

    # Foreign assets disclosure (Schedule FA — not an income head)
    foreign_assets: ForeignAssets = Field(default_factory=ForeignAssets)
    foreign_assets: ForeignAssets = Field(default_factory=ForeignAssets)

    # Taxes already paid (from AIS / Form 26AS)
    tds_salary: float = 0  # TDS on salary (Form 16)
    tds_non_salary: float = 0  # TDS on FD interest, dividends, freelance
    tcs: float = 0  # Tax Collected at Source (foreign travel, car purchase)
    advance_tax_paid: float = 0
    self_assessment_tax_paid: float = 0

    # Computation results (both regimes always computed for comparison)
    old_regime: TaxComputation | None = None
    new_regime: TaxComputation | None = None
    # preferred_regime: explicit user override. When set, overrides the auto-recommendation.
    # None = auto-recommend (pick lower tax).
    preferred_regime: TaxRegime | None = None
    recommended_regime: TaxRegime | None = None
    savings_from_recommendation: float = 0

    # Section confirmations (Arth's verification sign-off)
    # Key = section ID (salary, interest, capgains, etc.), Value = SectionConfirmation
    section_confirmations: dict[str, SectionConfirmation] = Field(default_factory=dict)

    # Sections explicitly edited by user/agent via tax_update_filing.
    # assemble() skips these so doc re-uploads don't overwrite intentional edits.
    # Cleared per-section when a new document covering that section is uploaded.
    user_overridden_sections: list[str] = Field(default_factory=list)

    # Output
    itr_json: dict | None = None  # The JSON blob for portal upload
    validation_errors: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)

    def determine_itr_form(self) -> ITRForm:
        """Auto-detect which ITR form is needed.

        ITR-1 when ALL of:
        - Total income ≤ ₹50L
        - No capital gains except equity LTCG u/s 112A ≤ ₹1.25L (AY 2026-27)
        - No business/professional income (no freelance, no F&O)
        - No crypto/VDA income
        - No foreign assets
        - Single house property only

        ITR-2 when ANY of:
        - Equity STCG exists
        - Equity LTCG > ₹1.25L
        - Debt or property capital gains exist
        - Gold capital gains exist
        - RSU/ESOP capital gains exist
        - F&O income/loss exists
        - Freelance/business income exists
        - Crypto/VDA income exists
        - Salary > ₹50L
        - Multiple house properties
        - Equity transactions listed (Schedule 112A detail needed)
        """
        # LTCG u/s 112A up to ₹1.25L is allowed in ITR-1 from AY 2026-27
        equity_ltcg_exceeds_limit = self.capital_gains.equity_ltcg > 125000

        needs_itr2 = (
            self.capital_gains.equity_stcg > 0
            or equity_ltcg_exceeds_limit
            or self.capital_gains.mf_stcg > 0
            or self.capital_gains.mf_ltcg > 125000
            or self.capital_gains.debt_stcg > 0
            or self.capital_gains.debt_ltcg > 0
            or self.capital_gains.property_stcg > 0
            or self.capital_gains.property_ltcg > 0
            or self.capital_gains.gold_sale > 0
            or self.capital_gains.rsu_sale > 0
            or self.capital_gains.fno_profit != 0
            or self.capital_gains.fno_turnover > 0
            or self.freelance_income.gross_receipts > 0
            or self.crypto_income.sale_value > 0
            or self.salary.gross_salary > 5000000  # > ₹50L
            or len(self.capital_gains.equity_transactions) > 0
            or len(self.house_property.properties) > 1
            or self.foreign_assets.has_any_assets  # Foreign assets → ITR-2 mandatory
        )
        self.itr_form = ITRForm.ITR2 if needs_itr2 else ITRForm.ITR1
        return self.itr_form

    def get_non_zero_sections(self) -> list[str]:
        """Return list of income/deduction section IDs that have non-zero data.

        These are the sections that MUST be confirmed by Arth before ITR export.
        """
        non_zero: list[str] = []

        # Salary — check gross_salary
        if self.salary.gross_salary > 0:
            non_zero.append("salary")

        # Interest — check total
        if self.interest_income.total > 0:
            non_zero.append("interest")

        # Capital gains — check any non-zero field
        cg = self.capital_gains
        if any([
            cg.equity_stcg, cg.equity_ltcg, cg.mf_stcg, cg.mf_ltcg,
            cg.debt_stcg, cg.debt_ltcg, cg.fno_profit, cg.fno_turnover,
            cg.rsu_sale, cg.property_sale, cg.gold_sale,
        ]):
            non_zero.append("capgains")

        # House property
        if self.house_property.properties:
            non_zero.append("house")

        # Dividends
        if self.dividend_income.total > 0:
            non_zero.append("dividends")

        # Crypto
        if self.crypto_income.sale_value > 0:
            non_zero.append("crypto")

        # Freelance
        if self.freelance_income.gross_receipts > 0:
            non_zero.append("freelance")

        # Winnings
        if self.winnings_income.total > 0:
            non_zero.append("winnings")

        # Deductions — check any non-zero field
        d = self.deductions
        if any([
            d.epf_contribution, d.ppf_contribution, d.elss_investment,
            d.life_insurance, d.nsc, d.tuition_fees, d.home_loan_principal,
            d.sukanya_samriddhi, d.tax_saver_fd, d.nps_additional,
            d.employer_nps_80ccd2, d.self_premium, d.parents_premium,
            d.education_loan_interest, d.ev_loan_interest,
            d.donations_100_pct, d.donations_50_pct, d.rent_80gg_monthly,
            d.disability_dependent, d.disability_self, d.specified_disease,
            d.savings_interest_deduction, d.home_loan_interest,
        ]):
            non_zero.append("deductions")

        # TDS — check any tax paid
        if any([
            self.tds_salary, self.tds_non_salary, self.tcs,
            self.advance_tax_paid, self.self_assessment_tax_paid,
        ]):
            non_zero.append("tds")

        # Foreign assets — disclosure mandatory if any assets exist
        if self.foreign_assets.has_any_assets:
            non_zero.append("foreign_assets")

        return non_zero

    def get_unconfirmed_sections(self) -> list[str]:
        """Return non-zero income/deduction sections NOT yet confirmed by Arth."""
        required = self.get_non_zero_sections()
        confirmed = set(self.section_confirmations.keys())
        return [s for s in required if s not in confirmed]

    def get_unconfirmed_personal_sections(self) -> list[str]:
        """Return required personal-info sections not yet confirmed.

        PAN/identity, address, and bank details are mandatory to FILE, so they
        join the same confirmed-data gate as income sections (enforced in
        final-mode compute / at export). Tagged ``personal:*`` to distinguish
        them from income sections in error messages.
        """
        required = ("identity", "address", "bank")
        confirmed = set(self.personal_info.confirmed_sections)
        return [f"personal:{s}" for s in required if s not in confirmed]

    def unconfirm_section(self, section: str) -> None:
        """Remove confirmation for a section (e.g., when data is edited)."""
        self.section_confirmations.pop(section, None)


# --- Section-to-fields mapping for Arth's verification tools ---
# Each key is a UI accordion section ID. The value defines:
#   - model_path: dot-notation path on TaxFiling (e.g. "salary", "capital_gains")
#   - fields: list of field names on that model
#   - tax_treatment: how this section is taxed (for computation logic)
#   - itr_schedule: where it maps in the ITR form

FILING_SECTIONS = {
    # === Salary Detail Modal ===
    "salary_breakup": {
        "model_path": "salary",
        "fields": ["salary_breakup"],
        "tax_treatment": "informational",
        "itr_schedule": "Schedule Salary",
    },
    "salary_gross": {
        "model_path": "salary",
        "fields": ["gross_salary", "perquisites", "profits_in_lieu"],
        "tax_treatment": "slab_rate",
        "itr_schedule": "Schedule Salary — Sec 17",
    },
    "salary_exemptions": {
        "model_path": "salary",
        "fields": ["hra_exemption", "lta_exemption", "other_exemptions"],
        "tax_treatment": "exempt",
        "itr_schedule": "Schedule Salary — Sec 10",
    },
    "salary_deductions": {
        "model_path": "salary",
        "fields": ["standard_deduction", "professional_tax", "entertainment_allowance"],
        "tax_treatment": "deduction_from_salary",
        "itr_schedule": "Schedule Salary — Sec 16",
    },
    "salary_tds": {
        "model_path": "salary",
        "fields": ["tds_deducted", "tds_deposited"],
        "tax_treatment": "tax_paid",
        "itr_schedule": "Schedule TDS1",
    },

    # === Interest Detail Modal ===
    "interest_savings": {
        "model_path": "interest_income",
        "fields": ["savings_interest", "po_savings_interest"],
        "tax_treatment": "slab_rate",
        "deduction": "80TTA (max ₹10K) or 80TTB (max ₹50K for seniors)",
        "itr_schedule": "Schedule OS",
    },
    "interest_fd": {
        "model_path": "interest_income",
        "fields": ["fd_interest", "rd_interest"],
        "tax_treatment": "slab_rate",
        "deduction": "80TTB for seniors only",
        "itr_schedule": "Schedule OS",
    },
    "interest_p2p_bonds": {
        "model_path": "interest_income",
        "fields": ["p2p_interest", "bond_interest"],
        "tax_treatment": "slab_rate",
        "deduction": None,
        "itr_schedule": "Schedule OS",
    },
    "interest_epf": {
        "model_path": "interest_income",
        "fields": ["epf_interest"],
        "tax_treatment": "slab_rate",
        "deduction": None,
        "itr_schedule": "Schedule OS",
        "note": "Only taxable if EPF contribution > ₹2.5L/yr (post April 2021)",
    },
    "interest_refund": {
        "model_path": "interest_income",
        "fields": ["refund_interest"],
        "tax_treatment": "slab_rate",
        "deduction": None,
        "itr_schedule": "Schedule OS",
    },
    "interest_other": {
        "model_path": "interest_income",
        "fields": ["other_interest"],
        "tax_treatment": "slab_rate",
        "deduction": None,
        "itr_schedule": "Schedule OS",
    },

    # === Capital Gains Detail Modal ===
    "cg_equity_mf": {
        "model_path": "capital_gains",
        "fields": ["equity_stcg", "equity_ltcg", "mf_stcg", "mf_ltcg", "debt_stcg", "debt_ltcg"],
        "tax_treatment": {
            "equity_stcg": "flat_20%",
            "equity_ltcg": "flat_12.5% (exempt up to ₹1.25L)",
            "mf_stcg": "flat_20%",
            "mf_ltcg": "flat_12.5% (exempt up to ₹1.25L)",
            "debt_stcg": "slab_rate",
            "debt_ltcg": "slab_rate",
        },
        "itr_schedule": "Schedule CG — 111A / 112A / 112",
    },
    "cg_fno": {
        "model_path": "capital_gains",
        "fields": ["fno_profit", "fno_turnover"],
        "tax_treatment": "slab_rate (business income)",
        "itr_schedule": "Schedule BP",
        "note": "Audit u/s 44AB if turnover > ₹10 Cr (or > ₹2 Cr with loss claimed)",
    },
    "cg_rsu": {
        "model_path": "capital_gains",
        "fields": ["rsu_sale", "rsu_cost", "rsu_is_ltcg"],
        "tax_treatment": "flat_20% (STCG) or flat_12.5% (LTCG)",
        "itr_schedule": "Schedule CG — 111A / 112A",
        "note": "Cost basis = FMV on vest date. Perquisite already taxed under salary.",
    },
    "cg_property": {
        "model_path": "capital_gains",
        "fields": ["property_sale", "property_cost", "property_improvement", "property_year"],
        "tax_treatment": "flat_12.5% (LTCG if held > 2 years)",
        "itr_schedule": "Schedule CG — 112 / 111A",
        "note": "Section 54/54EC exemptions may apply if reinvested.",
    },
    "cg_gold": {
        "model_path": "capital_gains",
        "fields": ["gold_sale", "gold_cost", "gold_year"],
        "tax_treatment": "flat_12.5% (LTCG if held > 2 years)",
        "itr_schedule": "Schedule CG — 112",
        "note": "SGB redemption at maturity is fully exempt.",
    },

    # === House Property ===
    # === House Property ===
    "hp_self_occupied": {
        "model_path": "house_property",
        "fields": ["properties"],
        "filter": "self_occupied",
        "entry_fields": ["address", "coowner", "coowner_pan", "ownership_pct",
                         "loan_interest", "pre_construction_interest",
                         "lender_name", "lender_pan", "loan_date"],
        "tax_treatment": "loss_from_hp (max ₹2L deduction u/s 24b)",
        "itr_schedule": "Schedule HP",
    },
    "hp_let_out": {
        "model_path": "house_property",
        "fields": ["properties"],
        "filter": "let_out",
        "entry_fields": ["address", "tenant", "tenant_pan", "annual_rent",
                         "municipal_tax", "loan_interest", "pre_construction_interest",
                         "lender_name", "lender_pan", "ownership_pct"],
        "tax_treatment": "slab_rate (30% std deduction on NAV, no cap on interest)",
        "itr_schedule": "Schedule HP",
    },

    # === Other Income (standalone cards) ===
    "other_dividend": {
        "model_path": "dividend_income",
        "fields": ["total"],
        "tax_treatment": "slab_rate",
        "itr_schedule": "Schedule OS",
    },
    "other_crypto": {
        "model_path": "crypto_income",
        "fields": ["sale_value", "cost_of_acquisition"],
        "tax_treatment": "flat_30% (no deductions except cost, no set-off)",
        "itr_schedule": "Schedule VDA",
    },
    "other_freelance": {
        "model_path": "freelance_income",
        "fields": ["gross_receipts", "expenses", "use_presumptive"],
        "tax_treatment": "slab_rate (44ADA: 50% deemed profit if receipts < ₹75L)",
        "itr_schedule": "Schedule BP — 44ADA",
    },
    "other_winnings": {
        "model_path": "winnings_income",
        "fields": ["total"],
        "tax_treatment": "flat_30% (no deductions, TDS at source)",
        "itr_schedule": "Schedule OS — 115BB",
    },
    "other_misc": {
        "model_path": "other_income",
        "fields": ["other_sources"],
        "tax_treatment": "slab_rate",
        "itr_schedule": "Schedule OS",
    },
}


def get_section_data(filing: TaxFiling, section_id: str) -> dict | None:
    """Extract field values for a specific UI section from a filing.

    Used by Arth's verification tools to fetch only the relevant data
    for a particular accordion section without loading the entire filing.

    Returns dict of {field_name: value} or None if section not found.
    """
    section = FILING_SECTIONS.get(section_id)
    if not section:
        return None

    model_path = section["model_path"]
    obj = getattr(filing, model_path, None)
    if obj is None:
        return None

    result = {}

    # Handle list-based sections (e.g. house_property.properties)
    if "filter" in section:
        prop_filter = section["filter"]
        entries = getattr(obj, "properties", [])
        filtered = [p for p in entries if p.property_type == prop_filter]
        result["entries"] = [
            {f: getattr(e, f, None) for f in section.get("entry_fields", [])}
            for e in filtered
        ]
        result["count"] = len(filtered)
    else:
        for field_name in section["fields"]:
            result[field_name] = getattr(obj, field_name, None)

    # Include metadata for context
    result["_section_id"] = section_id
    result["_tax_treatment"] = section.get("tax_treatment")
    result["_itr_schedule"] = section.get("itr_schedule")
    if "note" in section:
        result["_note"] = section["note"]
    if "deduction" in section:
        result["_deduction"] = section["deduction"]

    return result


def get_all_section_ids() -> list[str]:
    """Return all available section IDs."""
    return list(FILING_SECTIONS.keys())


# ---------------------------------------------------------------------------
# Section → non-zero fields mapping (for judgement validation)
# ---------------------------------------------------------------------------

# Maps UI card section IDs to the fields the agent must provide judgements for.
# Only fields with non-zero values require judgement entries.

SECTION_FIELD_MAP: dict[str, dict] = {
    "salary": {
        "model_path": "salary",
        "fields": [
            "employer_name", "employer_tan",
            "employer_address", "employer_city", "employer_state", "employer_pin_code",
            "gross_salary", "perquisites", "profits_in_lieu",
            "hra_exemption", "lta_exemption", "other_exemptions",
            "standard_deduction", "professional_tax",
            "tds_deducted",
        ],
        # employer_count surfaces to agent so it knows multiple Form 16s were uploaded
        "meta_fields": ["employer_salaries"],
    },
    "interest": {
        "model_path": "interest_income",
        "fields": [
            "savings_interest", "po_savings_interest",
            "fd_interest", "rd_interest",
            "p2p_interest", "bond_interest",
            "epf_interest", "refund_interest", "other_interest",
        ],
    },
    "capgains": {
        "model_path": "capital_gains",
        "fields": [
            "equity_stcg", "equity_ltcg", "mf_stcg", "mf_ltcg",
            "debt_stcg", "debt_ltcg", "fno_profit", "fno_turnover",
            "rsu_sale", "rsu_cost",
            "property_sale", "property_cost",
            "gold_sale", "gold_cost",
        ],
    },
    "house": {
        "model_path": "house_property",
        "type": "property_list",
        "fields": [
            "loan_interest", "pre_construction_interest",
            "annual_rent", "municipal_tax",
        ],
    },
    "dividends": {
        "model_path": "dividend_income",
        "fields": ["total"],
    },
    "crypto": {
        "model_path": "crypto_income",
        "fields": ["sale_value", "cost_of_acquisition"],
    },
    "freelance": {
        "model_path": "freelance_income",
        "fields": ["gross_receipts", "expenses"],
    },
    "winnings": {
        "model_path": "winnings_income",
        "fields": ["total"],
    },
    "deductions": {
        "model_path": "deductions",
        "fields": [
            "epf_contribution", "ppf_contribution", "elss_investment",
            "life_insurance", "nsc", "tuition_fees", "home_loan_principal",
            "sukanya_samriddhi", "tax_saver_fd", "nps_additional",
            "employer_nps_80ccd2", "self_premium", "parents_premium",
            "preventive_health", "education_loan_interest", "ev_loan_interest",
            "donations_100_pct", "donations_50_pct", "rent_80gg_monthly",
            "disability_dependent", "disability_self", "specified_disease",
            "savings_interest_deduction", "home_loan_interest",
        ],
    },
    "tds": {
        "model_path": None,  # Top-level fields on TaxFiling
        "fields": [
            "tds_salary", "tds_non_salary", "tcs",
            "advance_tax_paid", "self_assessment_tax_paid",
        ],
    },
    "foreign_assets": {
        "model_path": "foreign_assets",
        "type": "asset_list",
        "fields": [
            "bank_accounts", "custodial_accounts", "equity_debt_interests",
            "cash_value_insurance", "financial_interests", "immovable_properties",
            "other_assets", "signing_authority_accounts", "trusts", "other_income",
        ],
    },
}


def get_non_zero_fields_for_section(filing: "TaxFiling", section: str) -> list[str]:
    """Return field names that have non-zero values in a given section.

    Used to validate that the agent has provided judgements for all relevant fields.
    """
    spec = SECTION_FIELD_MAP.get(section)
    if not spec:
        return []

    non_zero: list[str] = []

    if spec.get("type") == "property_list":
        # House property: check across all property entries
        hp = filing.house_property
        for i, prop in enumerate(hp.properties):
            for f in spec["fields"]:
                val = getattr(prop, f, 0)
                if val and val != 0:
                    field_id = f"{f}_{i}" if len(hp.properties) > 1 else f
                    if field_id not in non_zero:
                        non_zero.append(field_id)
    elif spec["model_path"] is None:
        # Top-level fields (tds)
        for f in spec["fields"]:
            val = getattr(filing, f, 0)
            if val and val != 0:
                non_zero.append(f)
    else:
        obj = getattr(filing, spec["model_path"], None)
        if obj:
            for f in spec["fields"]:
                val = getattr(obj, f, 0)
                if val and val != 0:
                    non_zero.append(f)

    return non_zero
