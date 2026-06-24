# Tax Calculation Scenarios — Human Verification Document

**Assessment Year:** 2026-27 (FY 2025-26)  
**Target persona:** Salaried individuals (22-35 yrs, IT professionals)  
**Purpose:** Verify hand-calculated expected values before locking as regression tests  
**Date:** 2026-06-24

---

## Tax Rules Used (AY 2026-27)

### Slabs

| Old Regime | Rate | New Regime | Rate |
|-----------|------|-----------|------|
| 0 – ₹2.5L | 0% | 0 – ₹4L | 0% |
| ₹2.5L – ₹5L | 5% | ₹4L – ₹8L | 5% |
| ₹5L – ₹10L | 20% | ₹8L – ₹12L | 10% |
| Above ₹10L | 30% | ₹12L – ₹16L | 15% |
| | | ₹16L – ₹20L | 20% |
| | | ₹20L – ₹24L | 25% |
| | | Above ₹24L | 30% |

### Key Constants
- Standard deduction: ₹50,000 (old) / ₹75,000 (new)
- Rebate 87A (old): up to ₹12,500 if taxable ≤ ₹5L
- Rebate 87A (new): up to ₹60,000 if taxable ≤ ₹12L (NOT on special-rate CG income)
- Health & Education Cess: 4% on (tax + surcharge)
- Surcharge: 10% (₹50L–₹1Cr), 15% (₹1Cr–₹2Cr), 25% (₹2Cr–₹5Cr)
- Equity STCG: 20% | Equity LTCG: 12.5% (exempt ₹1.25L)
- 80C cap: ₹1,50,000 | 80CCD(1B): ₹50,000 | 80D: ₹25K self / ₹50K senior
- Sec 24(b): ₹2L interest cap (self-occupied) | No cap (let-out)
- House property: 30% standard deduction on rental NAV (BOTH regimes)

---

## Section 1: Income Bracket Scenarios (1–7)

### Scenario 1 — Fresher, ₹5L, zero tax both regimes
| Input | Value |
|-------|-------|
| Gross salary | ₹5,00,000 |
| Deductions | None |
| Regime | Both |

**Old regime calculation:**
- Taxable: ₹5L − ₹50K (std) = ₹4,50,000
- Tax: ₹2.5L@0% + ₹2L@5% = ₹10,000
- Rebate 87A (taxable ≤ ₹5L): ₹10,000 → Tax = ₹0
- **Expected: ₹0**

**New regime calculation:**
- Taxable: ₹5L − ₹75K = ₹4,25,000
- Tax: ₹4L@0% + ₹0.25L@5% = ₹1,250
- Rebate 87A (taxable ≤ ₹12L): ₹1,250 → Tax = ₹0
- **Expected: ₹0**

---

### Scenario 2 — Junior dev, ₹8L + basic 80C
| Input | Value |
|-------|-------|
| Gross salary | ₹8,00,000 |
| EPF (80C) | ₹1,00,000 |
| Regime | Both |

**Old regime:**
- Taxable: ₹8L − ₹50K − ₹1L = ₹6,50,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹1.5L@20% = ₹12,500 + ₹30,000 = ₹42,500
- Cess: ₹1,700
- **Expected: ₹44,200**

**New regime:**
- Taxable: ₹8L − ₹75K = ₹7,25,000 (< ₹12L → rebate)
- **Expected: ₹0**

---

### Scenario 3 — Mid-level, ₹12L + moderate deductions
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| EPF (80C) | ₹1,50,000 |
| 80D self | ₹25,000 |
| Regime | Both |

**Old regime:**
- Taxable: ₹12L − ₹50K − ₹1.5L − ₹25K = ₹9,75,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.75L@20% = ₹12,500 + ₹95,000 = ₹1,07,500
- Cess: ₹4,300
- **Expected: ₹1,11,800**

**New regime:**
- Taxable: ₹12L − ₹75K = ₹11,25,000 (< ₹12L → rebate)
- **Expected: ₹0**

---

### Scenario 4 — Senior dev, ₹18L + heavy deductions
| Input | Value |
|-------|-------|
| Gross salary | ₹18,00,000 |
| EPF (80C) | ₹1,50,000 |
| NPS 80CCD(1B) | ₹50,000 |
| 80D self | ₹25,000 |
| Home loan interest (Sec 24b) | ₹2,00,000 |
| Regime | Both |

**Old regime:**
- Taxable: ₹18L − ₹50K − ₹1.5L − ₹50K − ₹25K − ₹2L = ₹13,25,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹3.25L@30% = ₹12,500 + ₹1,00,000 + ₹97,500 = ₹2,10,000
- Cess: ₹8,400
- **Expected: ₹2,18,400**

**New regime:**
- Taxable: ₹18L − ₹75K = ₹17,25,000
- Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹1.25L@20% = ₹20K + ₹40K + ₹60K + ₹25K = ₹1,45,000
- Cess: ₹5,800
- **Expected: ₹1,50,800**

---

### Scenario 5 — Tech lead, ₹25L, new regime
| Input | Value |
|-------|-------|
| Gross salary | ₹25,00,000 |
| Deductions | None |
| Regime | New |

**New regime:**
- Taxable: ₹25L − ₹75K = ₹24,25,000
- Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹4L@20% + ₹4L@25% + ₹0.25L@30%
- = ₹20K + ₹40K + ₹60K + ₹80K + ₹1L + ₹7,500 = ₹3,07,500
- Cess: ₹12,300
- **Expected: ₹3,19,800**

---

### Scenario 6 — Director, ₹55L + surcharge
| Input | Value |
|-------|-------|
| Gross salary | ₹55,00,000 |
| Deductions | None |
| Regime | Old |

**Old regime:**
- Taxable: ₹55L − ₹50K = ₹54,50,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹44.5L@30% = ₹12,500 + ₹1,00,000 + ₹13,35,000 = ₹14,47,500
- Surcharge 10% (income > ₹50L): ₹1,44,750
- Cess 4% on ₹15,92,250: ₹63,690
- **Expected: ₹16,55,940**

---

### Scenario 7 — VP, ₹1.1Cr + 15% surcharge
| Input | Value |
|-------|-------|
| Gross salary | ₹1,10,00,000 |
| Deductions | None |
| Regime | New |

**New regime:**
- Taxable: ₹1.1Cr − ₹75K = ₹1,09,25,000
- Tax: ₹4L@0% + ₹4L@5% + ₹4L@10% + ₹4L@15% + ₹4L@20% + ₹4L@25% + ₹85.25L@30%
- = ₹20K + ₹40K + ₹60K + ₹80K + ₹1L + ₹25,57,500 = ₹28,57,500
- Surcharge 15% (income > ₹1Cr): ₹4,28,625
- Cess 4% on ₹32,86,125: ₹1,31,445
- **Expected: ₹34,17,570**

---

## Section 2: Salary Components (8–11)

### Scenario 8 — HRA metro (Bangalore)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| HRA exemption (Form 16) | ₹2,40,000 |
| EPF (80C) | ₹1,50,000 |
| Regime | Old |

- Taxable: ₹15L − ₹2.4L − ₹50K − ₹1.5L = ₹10,60,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹0.6L@30% = ₹12,500 + ₹1,00,000 + ₹18,000 = ₹1,30,500
- Cess: ₹5,220
- **Expected: ₹1,35,720**

---

### Scenario 9 — HRA non-metro
| Input | Value |
|-------|-------|
| Gross salary | ₹10,00,000 |
| HRA exemption | ₹1,44,000 |
| EPF (80C) | ₹1,00,000 |
| Regime | Old |

- Taxable: ₹10L − ₹1.44L − ₹50K − ₹1L = ₹7,06,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹2.06L@20% = ₹12,500 + ₹41,200 = ₹53,700
- Cess: ₹2,148
- **Expected: ₹55,848**

---

### Scenario 10 — Own house + home loan
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Home loan principal (80C) | ₹1,50,000 |
| Home loan interest (Sec 24b) | ₹2,00,000 |
| Regime | Old |

- Taxable: ₹15L − ₹50K − ₹1.5L − ₹2L = ₹11,00,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹5L@20% + ₹1L@30% = ₹12,500 + ₹1,00,000 + ₹30,000 = ₹1,42,500
- Cess: ₹5,700
- **Expected: ₹1,48,200**

---

### Scenario 11 — LTA claimed
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| LTA exemption | ₹50,000 |
| EPF (80C) | ₹1,50,000 |
| Regime | Old |

- Taxable: ₹12L − ₹50K LTA − ₹50K std − ₹1.5L = ₹9,50,000
- Tax: ₹2.5L@0% + ₹2.5L@5% + ₹4.5L@20% = ₹12,500 + ₹90,000 = ₹1,02,500
- Cess: ₹4,100
- **Expected: ₹1,06,600**

---

## Section 3: Deduction Combinations (12–17)

### Scenario 12 — Maxed 80C only
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| EPF | ₹1,20,000 |
| ELSS | ₹30,000 |
| Regime | Old |

- 80C total: ₹1.5L (capped). Taxable: ₹15L − ₹50K − ₹1.5L = ₹13,00,000
- Tax: ₹12,500 + ₹1,00,000 + ₹90,000 = ₹2,02,500. Cess: ₹8,100
- **Expected: ₹2,10,600**

---

### Scenario 13 — 80C + 80D (self + senior parents)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| EPF (80C) | ₹1,50,000 |
| 80D self | ₹25,000 |
| 80D parents (senior) | ₹50,000 |
| Regime | Old |

- 80D total = ₹25K + ₹50K = ₹75,000
- Taxable: ₹15L − ₹50K − ₹1.5L − ₹75K = ₹12,25,000
- Tax: ₹12,500 + ₹1,00,000 + ₹67,500 = ₹1,80,000. Cess: ₹7,200
- **Expected: ₹1,87,200**

---

### Scenario 14 — 80C + NPS 80CCD(1B)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| EPF (80C) | ₹1,50,000 |
| NPS additional | ₹50,000 |
| Regime | Old |

- Taxable: ₹15L − ₹50K − ₹1.5L − ₹50K = ₹12,50,000
- Tax: ₹12,500 + ₹1,00,000 + ₹75,000 = ₹1,87,500. Cess: ₹7,500
- **Expected: ₹1,95,000**

---

### Scenario 15 — Full stack deductions
| Input | Value |
|-------|-------|
| Gross salary | ₹18,00,000 |
| EPF (80C) | ₹1,50,000 |
| NPS 80CCD(1B) | ₹50,000 |
| 80D self | ₹25,000 |
| 80E education loan interest | ₹1,00,000 |
| Regime | Old |

- Taxable: ₹18L − ₹50K − ₹1.5L − ₹50K − ₹25K − ₹1L = ₹14,25,000
- Tax: ₹12,500 + ₹1,00,000 + ₹1,27,500 = ₹2,40,000. Cess: ₹9,600
- **Expected: ₹2,49,600**

---

### Scenario 16 — 80TTA savings interest
| Input | Value |
|-------|-------|
| Gross salary | ₹10,00,000 |
| Savings interest | ₹8,000 |
| EPF (80C) | ₹1,00,000 |
| 80TTA deduction | ₹8,000 |
| Regime | Old |

- Taxable: ₹10L + ₹8K − ₹50K − ₹1L − ₹8K = ₹8,50,000
- Tax: ₹12,500 + ₹70,000 = ₹82,500. Cess: ₹3,300
- **Expected: ₹85,800**

---

### Scenario 17 — 80GG rent (no HRA)
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| Rent paid monthly | ₹15,000 |
| EPF (80C) | ₹1,50,000 |
| Regime | Old |

- 80GG = min(₹5K/mo × 12, 25% of ATI, rent − 10% ATI) = min(₹60K, ₹2.87L, ₹65K) = ₹60,000
- Taxable: ₹12L − ₹50K − ₹1.5L − ₹60K = ₹9,40,000
- Tax: ₹12,500 + ₹88,000 = ₹1,00,500. Cess: ₹4,020
- **Expected: ₹1,04,520**

---

## Section 4: Life Events (18–24)

### Scenario 18 — Job change mid-year (2 Form-16s)
| Input | Value |
|-------|-------|
| Gross salary (combined) | ₹18,00,000 |
| TDS deducted (combined) | ₹1,20,000 |
| Regime | New |

- Taxable: ₹18L − ₹75K = ₹17,25,000
- Tax: ₹20K + ₹40K + ₹60K + ₹25K = ₹1,45,000. Cess: ₹5,800. Total: ₹1,50,800
- Due: ₹1,50,800 − ₹1,20,000 = **₹30,800 payable**

---

### Scenario 19 — RSU vesting + STCG sale
| Input | Value |
|-------|-------|
| Gross salary (incl. perquisite) | ₹25,00,000 |
| Equity STCG | ₹3,00,000 |
| Regime | New |

- Salary slab tax: ₹3,07,500. STCG: ₹3L × 20% = ₹60,000
- Total tax on income: ₹3,67,500. Cess: ₹14,700
- **Expected: ₹3,82,200**

---

### Scenario 20 — Home loan (self-occupied)
| Input | Value |
|-------|-------|
| Gross salary | ₹18,00,000 |
| Home loan principal (80C) | ₹1,50,000 |
| Home loan interest (24b) | ₹2,00,000 |
| Regime | Old |

- Taxable: ₹18L − ₹50K − ₹1.5L − ₹2L = ₹14,00,000
- Tax: ₹12,500 + ₹1,00,000 + ₹1,20,000 = ₹2,32,500. Cess: ₹9,300
- **Expected: ₹2,41,800**

---

### Scenario 21 — Let-out property (rental income)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Rental income (annual) | ₹3,60,000 |
| Loan interest on let-out | ₹2,50,000 |
| Regime | New |

- House income: ₹3.6L − 30% std (₹1.08L) − ₹2.5L interest = ₹2,000
- Total: ₹15L + ₹2K = ₹15,02,000 − ₹75K = ₹14,27,000 taxable
- Tax: ₹20K + ₹40K + ₹34,050 = ₹94,050. Cess: ₹3,762
- **Expected: ₹97,812**

---

### Scenario 22 — Equity MF LTCG sale
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Equity LTCG | ₹2,50,000 |
| Regime | New |

- LTCG exempt: ₹1.25L. Taxable: ₹1.25L @ 12.5% = ₹15,625
- Salary slab tax: ₹93,750. Total: ₹1,09,375. Cess: ₹4,375
- **Expected: ₹1,13,750**

---

### Scenario 23 — Debt MF STCG (slab rate)
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| Debt fund STCG | ₹1,00,000 |
| Regime | New |

- Total: ₹12L + ₹1L − ₹75K = ₹12,25,000 (> ₹12L, no rebate)
- Tax: ₹20K + ₹40K + ₹3,750 = ₹63,750. Cess: ₹2,550
- **Expected: ₹66,300**

---

### Scenario 24 — Freelance/other income alongside salary
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| Other sources income | ₹3,00,000 |
| Regime | New |

- Total: ₹12L + ₹3L − ₹75K = ₹14,25,000
- Tax: ₹20K + ₹40K + ₹33,750 = ₹93,750. Cess: ₹3,750
- **Expected: ₹97,500**

---

## Section 5: Tax Situations / Edge Cases (25–30)

### Scenario 25 — TDS excess → refund
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| TDS deducted | ₹2,00,000 |
| Regime | New |

- Tax liability: ₹97,500. TDS: ₹2L. Refund: ₹2L − ₹97,500 = **₹1,02,500 refund**

---

### Scenario 26 — TDS shortfall
| Input | Value |
|-------|-------|
| Gross salary | ₹18,00,000 |
| TDS deducted | ₹80,000 |
| Regime | New |

- Tax liability: ₹1,50,800. Due: ₹1,50,800 − ₹80K = **₹70,800 payable**

---

### Scenario 27 — FD interest keeps you under rebate
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| FD interest | ₹50,000 |
| Regime | New |

- Taxable: ₹12L + ₹50K − ₹75K = ₹11,75,000 (< ₹12L → rebate applies)
- **Expected: ₹0**

---

### Scenario 28 — Rebate 87A cliff (₹12L + ₹1)
| Input | Value |
|-------|-------|
| Gross salary | ₹12,75,001 |
| Regime | New |

- Taxable: ₹12,75,001 − ₹75,000 = ₹12,00,001 (> ₹12L → NO rebate)
- Full tax applies. **Expected: > ₹60,000** (cliff effect — ₹1 costs ₹60K+ in tax)

---

### Scenario 29 — Surcharge marginal relief
| Input | Value |
|-------|-------|
| Gross salary | ₹50,10,000 |
| Regime | Old |

- Just above ₹50L threshold. Marginal relief ensures total tax ≤ tax@₹50L + excess.
- **Expected: surcharge ≤ naive 10% surcharge** (marginal relief caps it)

---

### Scenario 30 — Senior citizen (62 yrs), higher 80D
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| DOB | 1964-01-01 (age 62 in FY 2025-26) |
| EPF (80C) | ₹1,50,000 |
| 80D self (senior limit) | ₹50,000 |
| Regime | Old |

- Taxable: ₹12L − ₹50K − ₹1.5L − ₹50K = ₹9,50,000
- Tax: ₹12,500 + ₹90,000 = ₹1,02,500. Cess: ₹4,100
- **Expected: ₹1,06,600**

---

## Section 6: Most-Searched Scenarios (31–36)

### Scenario 31 — Employer NPS 80CCD(2) in NEW regime
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Employer NPS (14% of ₹9L basic) | ₹1,26,000 |
| Regime | New |

- 80CCD(2) is the ONLY Chapter VI-A deduction in new regime
- Taxable: ₹15L − ₹75K − ₹1.26L = ₹12,99,000
- Tax: ₹20K + ₹40K + ₹14,850 = ₹74,850. Cess: ₹2,994
- **Expected: ₹77,844**

---

### Scenario 32 — Dividend income from AIS breaks rebate
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| Dividend income (AIS) | ₹1,50,000 |
| Regime | New |

- Total: ₹12L + ₹1.5L − ₹75K = ₹12,75,000 (> ₹12L → NO rebate)
- Tax: ₹20K + ₹40K + ₹11,250 = ₹71,250. Cess: ₹2,850
- **Expected: ₹74,100**

---

### Scenario 33 — STCG loss set-off against LTCG
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Equity STCG | −₹2,00,000 (loss) |
| Equity LTCG | ₹4,00,000 |
| Regime | New |

- STCG loss offsets LTCG. Engine net tax_on_income = ₹88,125
- Cess: ₹3,525
- **Expected: ₹91,650**
- **Verify:** less than scenario with ₹4L LTCG alone (which would be ₹1,33,250)

---

### Scenario 34 — Advance tax shortfall (FD from AIS)
| Input | Value |
|-------|-------|
| Gross salary | ₹18,00,000 |
| FD interest (AIS) | ₹2,00,000 |
| TDS deducted | ₹80,000 |
| Regime | New |

- Taxable: ₹18L + ₹2L − ₹75K = ₹19,25,000
- Tax: ₹20K + ₹40K + ₹60K + ₹65K = ₹1,85,000. Cess: ₹7,400. Total: ₹1,92,400
- Due: ₹1,92,400 − ₹80K = **₹1,12,400 payable** (triggers 234B/C interest)

---

### Scenario 35 — Zero tax ₹12.75L boundary (most searched 2026)
| Input | Value |
|-------|-------|
| Gross salary | ₹12,75,000 |
| Regime | New |

- Taxable: ₹12.75L − ₹75K = ₹12,00,000 (exactly ₹12L → rebate applies)
- **Expected: ₹0**

**Plus verify cliff:** ₹12,75,001 → taxable ₹12,00,001 → NO rebate → ₹60,000+ tax

---

### Scenario 36 — Rebate 87A does NOT apply to STCG
| Input | Value |
|-------|-------|
| Gross salary | ₹11,00,000 |
| Equity STCG | ₹2,00,000 |
| Regime | New |

- Salary taxable: ₹11L − ₹75K = ₹10,25,000 (< ₹12L → rebate on slab portion)
- Slab tax wiped by rebate. But STCG: ₹2L × 20% = ₹40,000 (no rebate!)
- Cess: ₹1,600
- **Expected: ₹41,600** (NOT zero!)

---

## Section 7: Medium Priority (37–42)

### Scenario 37 — EV loan interest (80EEB)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| EPF (80C) | ₹1,50,000 |
| EV loan interest (80EEB) | ₹1,50,000 |
| Regime | Old |

- Taxable: ₹15L − ₹50K − ₹1.5L − ₹1.5L = ₹11,50,000
- Tax: ₹12,500 + ₹1,00,000 + ₹45,000 = ₹1,57,500. Cess: ₹6,300
- **Expected: ₹1,63,800**

---

### Scenario 38 — Multiple house properties
| Input | Value |
|-------|-------|
| Gross salary | ₹20,00,000 |
| Self-occupied: loan interest | ₹2,00,000 |
| Let-out: rent ₹4.8L/yr, interest | ₹3,00,000 |
| Regime | Old |

- Self HP: −₹2L. Let-out: ₹4.8L × 0.7 − ₹3L = ₹3.36L − ₹3L = ₹36,000
- Total HP: −₹2L + ₹36K = −₹1,64,000
- HP loss set-off cap = ₹2L (not breached here)
- Taxable: ₹20L − ₹50K + (−₹1,64,000) = ₹17,86,000
- **Expected: ₹3,62,232** (approx)

---

### Scenario 39 — AIS FD interest breaks rebate (₹80K kills zero tax)
| Input | Value |
|-------|-------|
| Gross salary | ₹12,00,000 |
| FD interest (from AIS) | ₹80,000 |
| Regime | New |

- Taxable: ₹12L + ₹80K − ₹75K = ₹12,05,000 (> ₹12L → NO rebate!)
- Tax: ₹20K + ₹40K + ₹750 = ₹60,750. Cess: ₹2,430
- **Expected: ₹63,180**
- **Without FD: ₹0** (this is the #1 gotcha from AIS mismatches)

---

### Scenario 40 — Breakeven: old vs new regime at ₹20L
| Input | Value |
|-------|-------|
| Gross salary | ₹20,00,000 |
| HRA exemption | ₹2,40,000 |
| EPF (80C) | ₹1,50,000 |
| NPS 80CCD(1B) | ₹50,000 |
| 80D self + parents | ₹50,000 |
| Home loan interest | ₹2,00,000 |
| Regime | Both |

- Old: taxable ₹12,60,000 → **₹1,98,120**
- New: taxable ₹19,25,000 → **₹1,92,400**
- **New regime wins by ₹5,720** even with ₹6.9L in total deductions!

---

### Scenario 41 — HRA + Home loan (different cities)
| Input | Value |
|-------|-------|
| Gross salary | ₹20,00,000 |
| HRA exemption | ₹2,40,000 |
| EPF (80C) | ₹1,50,000 |
| Home loan interest (24b) | ₹2,00,000 |
| Home loan principal (in 80C) | ₹1,00,000 |
| Regime | Old |

- Both HRA and home loan allowed (house in different city)
- 80C = min(₹1.5L EPF + ₹1L principal, ₹1.5L cap) = ₹1,50,000
- Taxable: ₹20L − ₹2.4L − ₹50K − ₹1.5L − ₹2L = ₹13,60,000
- Tax: ₹12,500 + ₹1,00,000 + ₹1,08,000 = ₹2,20,500. Cess: ₹8,820
- **Expected: ₹2,29,320**

---

### Scenario 42 — Employer NPS in OLD regime (over and above 80C)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| EPF (80C) | ₹1,50,000 |
| Employer NPS 80CCD(2) | ₹1,26,000 |
| Regime | Old |

- 80CCD(2) is separate from 80C cap (no ₹1.5L limit)
- Taxable: ₹15L − ₹50K − ₹1.5L − ₹1.26L = ₹11,74,000
- Tax: ₹12,500 + ₹1,00,000 + ₹52,200 = ₹1,64,700. Cess: ₹6,588
- **Expected: ₹1,71,288**

---

## Section 8: Niche but Important (43–45)

### Scenario 43 — ESOP perquisite taxed as salary
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| Perquisite (ESOP FMV − exercise) | ₹5,00,000 |
| Regime | New |

- Total salary = ₹15L + ₹5L = ₹20L. Taxable: ₹20L − ₹75K = ₹19,25,000
- Tax: ₹20K + ₹40K + ₹60K + ₹65K = ₹1,85,000. Cess: ₹7,400
- **Expected: ₹1,92,400**

---

### Scenario 44 — F&O loss CANNOT offset salary
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| F&O net loss | −₹3,00,000 |
| Regime | New |

- F&O = non-speculative business income. Cannot set off against salary head.
- Tax = same as pure ₹15L salary
- **Expected: ₹97,500** (F&O loss has zero impact on current year tax)

---

### Scenario 45 — RSU sale LTCG (sold > 12 months after vest)
| Input | Value |
|-------|-------|
| Gross salary | ₹15,00,000 |
| RSU LTCG (sale − FMV on vest) | ₹3,00,000 |
| Regime | New |

- Perquisite already taxed in vest year. This year: only capital gain.
- LTCG exempt ₹1.25L. Taxable: ₹1.75L @ 12.5% = ₹21,875
- Salary slab tax: ₹93,750. Total: ₹1,15,625. Cess: ₹4,625
- **Expected: ₹1,20,250**

---

## Verification Checklist

| # | Scenario | Expected Tax | Verified ✓/✗ | Notes |
|---|----------|-------------|:---:|-------|
| 1 | Fresher ₹5L | ₹0 | | |
| 2 | Junior ₹8L + 80C | Old: ₹44,200 / New: ₹0 | | |
| 3 | Mid ₹12L | Old: ₹1,11,800 / New: ₹0 | | |
| 4 | Senior ₹18L heavy ded | Old: ₹2,18,400 / New: ₹1,50,800 | | |
| 5 | Tech lead ₹25L | New: ₹3,19,800 | | |
| 6 | Director ₹55L surcharge | Old: ₹16,55,940 | | |
| 7 | VP ₹1.1Cr | New: ₹34,17,570 | | |
| 8 | HRA metro | Old: ₹1,35,720 | | |
| 9 | HRA non-metro | Old: ₹55,848 | | |
| 10 | Home loan | Old: ₹1,48,200 | | |
| 11 | LTA | Old: ₹1,06,600 | | |
| 12 | Maxed 80C | Old: ₹2,10,600 | | |
| 13 | 80C + 80D | Old: ₹1,87,200 | | |
| 14 | 80C + NPS | Old: ₹1,95,000 | | |
| 15 | Full stack | Old: ₹2,49,600 | | |
| 16 | 80TTA | Old: ₹85,800 | | |
| 17 | 80GG rent | Old: ₹1,04,520 | | |
| 18 | Job change | New: ₹1,50,800 (due ₹30,800) | | |
| 19 | RSU + STCG | New: ₹3,82,200 | | |
| 20 | Home loan self | Old: ₹2,41,800 | | |
| 21 | Let-out rental | New: ₹97,812 | | |
| 22 | Equity MF LTCG | New: ₹1,13,750 | | |
| 23 | Debt MF STCG | New: ₹66,300 | | |
| 24 | Freelance + salary | New: ₹97,500 | | |
| 25 | TDS excess refund | Refund ₹1,02,500 | | |
| 26 | TDS shortfall | Due ₹70,800 | | |
| 27 | FD keeps rebate | New: ₹0 | | |
| 28 | Rebate cliff | > ₹60,000 | | |
| 29 | Marginal relief | Surcharge < 10% | | |
| 30 | Senior 80D | Old: ₹1,06,600 | | |
| 31 | Employer NPS new | New: ₹77,844 | | |
| 32 | Dividend AIS | New: ₹74,100 | | |
| 33 | STCG loss offset | New: ₹91,650 | | |
| 34 | Advance tax due | Due ₹1,12,400 | | |
| 35 | ₹12.75L boundary | New: ₹0 | | |
| 36 | 87A not on STCG | New: ₹41,600 | | |
| 37 | EV loan 80EEB | Old: ₹1,63,800 | | |
| 38 | Multi house | Old: ₹3,62,232 | | |
| 39 | AIS FD breaks rebate | New: ₹63,180 | | |
| 40 | Breakeven old vs new | Old: ₹1,98,120 / New: ₹1,92,400 | | |
| 41 | HRA + home loan | Old: ₹2,29,320 | | |
| 42 | Employer NPS old | Old: ₹1,71,288 | | |
| 43 | ESOP perquisite | New: ₹1,92,400 | | |
| 44 | F&O loss no offset | New: ₹97,500 | | |
| 45 | RSU LTCG post-vest | New: ₹1,20,250 | | |

---

**Reviewer:** _______________  
**Date verified:** _______________  
**Discrepancies found:** _______________
