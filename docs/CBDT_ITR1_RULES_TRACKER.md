# CBDT ITR-1 Validation Rules Tracker (AY 2026-27)

> Source: CBDT e-Filing ITR-1 Validation Rules v1.0, 15 May 2026
> Code: `src/finagent/tax/engine/cbdt_rules_itr1.py`
> Total: 339 Category A + 9 Category B + 1 Category D = 349 rules

Legend:
- ✅ = Implemented
- ❌ = Not yet implemented
- Function = which function in `cbdt_rules_itr1.py` handles it

---

## Section 1: Chapter VI-A Deduction Caps (Old Regime)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 1 | 80C + 80CCC + 80CCD(1) ≤ ₹1,50,000 | ✅ | `_check_old_regime_deduction_caps` |
| 2 | 80CCD(1) ≤ 20% of GTI for pensioners/NA | ❌ | — |
| 3 | 80CCD(1) ≤ 10% of Salary for non-pensioners | ❌ | — |
| 4 | 80CCD(2) ≤ 10% of salary for non-CG/SG employer | ❌ | — |
| 5 | 80DDB ≤ ₹1,00,000 max | ❌ | — |
| 6 | 80DDB claimed but category description not provided | ❌ | — |
| 7 | 80DDB "Self or Dependent" ≤ ₹40,000 | ❌ | — |
| 8 | 80G claimed but Schedule 80G details not provided | ❌ | — |
| 9 | Schedule 80G Table F: Donation = sum of 4 categories | ❌ | — |
| 10 | Schedule VIA 80G ≤ eligible amount in Schedule 80G | ❌ | — |
| 11 | 80TTA ≤ ₹10,000 | ✅ | `_check_old_regime_deduction_caps` |
| 12 | 80TTA restricted to savings account interest only | ❌ | — |
| 13 | 80TTA cannot be claimed by Senior Citizen (DOB ≤ 01.04.1966) | ❌ | — |
| 14 | 80TTB ≤ ₹50,000 | ❌ | — |
| 15 | 80TTB only for ≥ 60 years (DOB before 02.04.1966) | ❌ | — |
| 16 | 80TTB only on interest income from other sources | ❌ | — |
| 17 | Total Chapter VI-A = sum of individual deductions restricted to GTI | ✅ | `_check_old_regime_deduction_caps` |
| 18 | Total deductions ≤ Gross Total Income | ✅ | `_check_old_regime_deduction_caps` |
| 115 | 80CCD(1B) ≤ ₹50,000 | ✅ | `_check_old_regime_deduction_caps` |
| 116 | 80CCD(2) cannot be claimed by pensioners/NA | ❌ | — |
| 119 | HRA 10(13A) claimed → 80GG not allowed | ❌ | — |
| 120 | 80CCD(2) ≤ 14% of salary for CG/SG | ❌ | — |
| 121 | 80EE ≤ ₹50,000 | ❌ | — |
| 122 | 80EEA ≤ ₹1,50,000 | ❌ | — |
| 123 | Only one of 80EE / 80EEA allowed | ❌ | — |
| 124 | 80EEB ≤ ₹1,50,000 | ❌ | — |
| 114 | 80GG max = ₹60,000 or 25% of total income (excl LTCG) | ❌ | — |

---

## Section 2: Salary Arithmetic

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 59 | Gross Salary = 17(1) + 17(2) + 17(3) | ✅ | `_check_salary_arithmetic` |
| 60 | Net Salary = Gross Salary - Exempt u/s 10 | ✅ | `_check_salary_arithmetic` |
| 61 | Deduction u/s 16 = 16(ia) + 16(ii) + 16(iii) | ✅ | `_check_salary_arithmetic` |
| 62 | Income from Salary = Net Salary - Deduction u/s 16 | ✅ | `_check_salary_arithmetic` |
| 63 | Exempt u/s 10 ≤ Gross Salary | ✅ | `_check_salary_arithmetic` |
| 57 | Entertainment allowance 16(ii) ≤ ₹5000 or 1/5th salary (CG/SG/PSU) | ❌ | — |
| 58 | Entertainment allowance = 0 for non-CG/SG/PSU | ❌ | — |
| 77 | Allowance exempt u/s 10 = sum of individual values | ❌ | — |
| 112 | Old regime: Standard deduction ≤ ₹50,000 | ✅ | `_check_standard_deduction` |
| 215 | New regime: Standard deduction ≤ ₹75,000 | ✅ | `_check_standard_deduction` |
| 210 | Nature of employment mandatory when salary > 0 | ❌ | — |
| 264 | Nature of employment required if salary + exempt allowances | ❌ | — |

---

## Section 3: Exempt Allowances (Section 10)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 64 | 10(5) LTA ≤ Salary 17(1) (old regime) | ❌ | — |
| 65 | 10(6) Embassy remuneration ≤ Gross Salary | ❌ | — |
| 66 | 10(7) Govt allowances outside India ≤ Gross Salary | ❌ | — |
| 67 | 10(10) Gratuity ≤ ₹20,00,000 (PSU/others) | ❌ | — |
| 68 | 10(10A) Commuted pension ≤ Salary 17(1) | ❌ | — |
| 69 | 10(10AA) Leave encashment ≤ Salary 17(1); max ₹25L non-govt | ❌ | — |
| 70 | 10(10B) First proviso compensation ≤ ₹5,00,000 | ❌ | — |
| 71 | 10(10C) VRS ≤ ₹5,00,000 | ❌ | — |
| 72 | Only one of 10(10B)(i) / 10(10B)(ii) / 10(10C) | ❌ | — |
| 73 | 10(10CC) Tax on perquisites ≤ Value of perquisites 17(2) | ❌ | — |
| 74 | 10(13A) HRA ≤ Salary 17(1) (old regime) | ❌ | — |
| 75 | 10(14)(i) Prescribed allowances ≤ Salary 17(1) (old regime) | ❌ | — |
| 76 | 10(14)(ii) Personal expenses allowance ≤ Salary 17(1) (old regime) | ❌ | — |
| 142 | 10(10AA) ≤ ₹25L for non-CG/SG employees | ❌ | — |
| 148 | New regime: 10(14)(ii) transport for disabled ≤ ₹38,400 | ❌ | — |
| 149 | New regime: 10(5), 10(13A), 10(14)(i), 10(14)(ii) must be 0 | ❌ | — |
| 150 | Old regime: 10(14)(i) sub-rule 2BB, 10(14)(ii) transport disabled must be 0 | ❌ | — |
| 161 | New regime: 10(17) MP/MLA allowance must be 0 | ❌ | — |
| 164 | New regime: 10(5) LTA must be 0 | ❌ | — |
| 165 | New regime: 10(13A) HRA must be 0 | ❌ | — |
| 166 | New regime: 10(14)(i) must be 0 | ❌ | — |
| 167 | New regime: 10(14)(ii) must be 0 | ❌ | — |
| 176 | Old regime: HRA ≤ 1/3 of Salary 17(1) | ❌ | — |
| 177 | 10(10CC) ≤ TDS claimed u/s 192 in TDS1 | ❌ | — |
| 185 | 10(10B)(i)/(ii) not for CG/SG/pensioners | ❌ | — |
| 188 | 10(10B) second proviso ≤ ₹5,00,000 | ❌ | — |
| 213 | Exempt allowances: each section in one dropdown only | ❌ | — |
| 267 | 10(10) Gratuity ≤ ₹25,00,000 for CG/SG | ❌ | — |
| 269 | 10(13A) in salary schedule = eligible per Schedule 10(13A) | ❌ | — |
| 270 | "Exempt income by judge" only for CG/SG | ❌ | — |
| 301 | "Exempt income by judge" = 0 under new regime | ❌ | — |

---

## Section 4: Exempt Income Dropdown (Each selected only once)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 29 | Agriculture income exempt ≤ ₹5,000 | ❌ | — |
| 30 | Exempt income total = sum of individual items | ❌ | — |
| 31 | 10(10BC) disaster compensation — once only | ❌ | — |
| 32 | 10(10D) life insurance — once only | ❌ | — |
| 33 | 10(11) Statutory PF — once only | ❌ | — |
| 34 | 10(12) Recognized PF — once only | ❌ | — |
| 35 | 10(13) Superannuation fund — once only | ❌ | — |
| 36 | 10(16) Scholarship — once only | ❌ | — |
| 37 | 10(17) MP/MLA allowance — once only (old regime) | ❌ | — |
| 38 | 10(18) Gallantry award pension — once only | ❌ | — |
| 39 | Defense Medical Disability Pension — once only | ❌ | — |
| 40 | 10(19) Armed Forces family pension — once only | ❌ | — |
| 41 | 10(26) NE Region/Ladakh income — once only | ❌ | — |
| 42 | 10(26AAA) Sikkimese income — once only | ❌ | — |
| 141 | 10(17A) Govt award — once only | ❌ | — |
| 184 | Any exempt income dropdown — once only (general) | ❌ | — |
| 303 | 10(2) HUF share — once only | ❌ | — |
| 304 | 10(10BB) Bhopal Gas — once only | ❌ | — |
| 305 | 10(11A) Sukanya Samriddhi — once only | ❌ | — |
| 306 | 10(12A) NPS partial withdrawal — once only | ❌ | — |
| 307 | 10(12AA) NPS Trust payment — once only | ❌ | — |
| 308 | 10(12AB) NPS lump sum — once only | ❌ | — |
| 309 | 10(12B) NPS exit/closure — once only | ❌ | — |
| 310 | 10(12BA) NPS partial withdrawal — once only | ❌ | — |
| 311 | 10(12C) Agniveer Corpus Fund — once only | ❌ | — |
| 312 | 10(15) Interest on specified securities — once only | ❌ | — |
| 313 | 10(19A) Ex-ruler palace — once only | ❌ | — |
| 314 | 10(23AA) Armed forces fund — once only | ❌ | — |
| 315 | 10(23FBB) Investment fund unit holder — once only | ❌ | — |
| 316 | 10(23FD) Business Trust unit holder — once only | ❌ | — |
| 317 | 10(25) Superannuation/gratuity/pension fund trustee — once only | ❌ | — |
| 318 | Minor child income exemption — once only | ❌ | — |
| 319 | 10(35) Specified MF income — once only | ❌ | — |
| 320 | 10(35A) Securitization trust — once only | ❌ | — |
| 321 | 10(43) Reverse mortgage — once only | ❌ | — |
| 322 | 10(44) NPS Trust income — once only | ❌ | — |
| 323 | New regime: 10(32) Minor child income = 0 | ❌ | — |

---

## Section 5: House Property

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 43 | HP standard deduction = 30% of Annual Value | ❌ | — |
| 44 | Gross rent > 0 or null where municipal tax claimed | ❌ | — |
| 45 | Let-out/deemed let-out: Gross rent > 0 | ❌ | — |
| 46 | Annual Value = Gross rent - Municipal tax | ❌ | — |
| 47 | Income from HP = AV - Std deduction - Interest + Arrears | ❌ | — |
| 48 | Old regime: Self-occupied interest ≤ ₹2,00,000 | ❌ | — |
| 49 | Self-occupied: Municipal tax = 0 | ❌ | — |
| 162 | New regime: Self-occupied interest = 0 | ❌ | — |
| 240 | HP interest = total per Schedule 24(b) | ❌ | — |
| 253 | New regime: Interest on borrowed capital for self-occupied = 0 | ❌ | — |
| 271 | Type of HP mandatory if interest u/s 24(b) claimed | ❌ | — |
| 295 | Co-owned: assessee share + co-owner share = 100% | ❌ | — |
| 296 | Co-owned: Annual value = share % × total annual value | ❌ | — |
| 297 | Co-owned: if share = 0, interest must be 0 | ❌ | — |
| 298 | HP Sl.1d = 1b + 1c | ❌ | — |
| 299 | HP Sl.1i = 1g + 1h | ❌ | — |
| 300 | Co-owned: assessee PAN ≠ co-owner PAN | ❌ | — |
| 332 | Co-owned=Yes: assessee share < 100% | ❌ | — |
| 333 | Co-owned=Yes: co-owner share > 0 and < 100% | ❌ | — |
| 334 | Not co-owned: share = 100% | ❌ | — |
| 336 | Rent unrealized ≤ Gross rent | ❌ | — |

---

## Section 6: Income from Other Sources

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 50 | "Interest from savings account" — once only | ❌ | — |
| 51 | "Interest from Deposits" — once only | ❌ | — |
| 52 | Other sources total = sum of individual items | ❌ | — |
| 53 | Deduction u/s 57(iia) only if Family pension offered & old regime | ❌ | — |
| 54 | Old regime: 57(iia) ≤ min(1/3 of family pension, ₹15,000) | ❌ | — |
| 55 | "Interest from IT Refund" — once only | ❌ | — |
| 56 | "Family pension" — once only | ❌ | — |
| 145 | Dividend income = sum of quarterly breakup | ❌ | — |
| 214 | New regime: 57(iia) ≤ min(1/3 of family pension, ₹25,000) | ❌ | — |

---

## Section 7: Tax Computation & Totals

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 20 | GTI and income heads > 0 if tax liability computed and paid | ❌ | — |
| 21 | Income details + Tax computation required if Taxes Paid disclosed | ❌ | — |
| 22 | Old regime: GTI = Salary + HP + Other Sources + LTCG 112A | ✅ | `_check_income_totals` |
| 23 | Old regime: Rebate 87A only if total income ≤ ₹5,00,000 | ✅ | `_check_rebate_87a` |
| 24 | Total Income = max(0, GTI - Deductions) | ✅ | `_check_tax_computation_arithmetic` |
| 25 | Tax after Rebate = Tax on Income - Rebate 87A | ✅ | `_check_tax_computation_arithmetic` |
| 26 | Total Tax + Cess = Tax after Rebate + Health & Education Cess | ✅ | `_check_tax_computation_arithmetic` |
| 27 | Total Tax, Fees & Interest = Tax+Cess + Interest 234A/B/C + Fee 234F - Relief 89 | ✅ | `_check_tax_computation_arithmetic` |
| 28 | Total Interest/Fee Payable = 234A + 234B + 234C + 234F + 234-I | ❌ | — |
| 117 | Total income excl LTCG ≤ ₹50 lakhs | ✅ | `validate` (inline) |
| 140 | Total Tax, Fee & Interest = Balance Tax + Total Interest/Fee | ❌ | — |
| 160 | New regime: HP loss excluded from GTI | ❌ | — |
| 174 | New regime: GTI = Salary + HP(if +ve) + OS + LTCG 112A | ✅ | `_check_income_totals` |
| 191 | New regime: Rebate 87A only if income excl LTCG ≤ ₹12,70,590 | ✅ | `_check_rebate_87a` |
| 192 | Old regime: Rebate 87A ≤ ₹12,500 | ✅ | `_check_rebate_87a` |
| 292 | LTCG 112A = GTI incl LTCG - GTI excl LTCG | ❌ | — |

---

## Section 8: Taxes Paid & TDS/TCS Schedules

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 95 | Schedule IT: total col 4 = sum of individual values | ❌ | — |
| 96 | Schedule TCS: TCS claimed ≤ Tax collected | ❌ | — |
| 97 | Schedule TCS: total col 6 = sum of individual values | ❌ | — |
| 98 | Schedule TDS2: TDS claimed ≤ Tax deducted | ❌ | — |
| 99 | TDS(2)/TDS(3)/TCS: year ≠ 0/null if claim exists | ❌ | — |
| 100 | Schedule TDS1: total col 5 = sum of individual values | ❌ | — |
| 101 | Schedule TDS2: total col 6 = sum of individual values | ❌ | — |
| 102 | Schedule TDS3: total col 7 = sum of individual values | ❌ | — |
| 103 | TDS/TCS/Tax paid in Taxes Paid = amounts in Schedules IT/TDS1/TDS2/TCS | ❌ | — |
| 104 | Total Taxes Paid = TDS + TCS + Advance + Self-Assessment | ✅ | `_check_taxes_paid_consistency` |
| 105 | Refund = Total Paid - Total Tax (if paid > liability) | ✅ | `_check_taxes_paid_consistency` |
| 106 | Tax Payable = Total Tax - Total Paid (if liability > paid) | ✅ | `_check_taxes_paid_consistency` |
| 107 | IFSC in 80G/80GGC must match RBI database | ❌ | — |
| 108 | Total TDS Claimed = sum of TDS1 + TDS2 + TDS3 | ❌ | — |
| 109 | Total TCS Claimed = sum of TCS schedule | ❌ | — |
| 110 | Advance Tax = sum where deposit date in PY range | ❌ | — |
| 111 | Self-Assessment Tax = sum where deposit date after 31/03/AY | ❌ | — |
| 113 | TDS claimed but income not offered in any schedule | ❌ | — |

---

## Section 9: New Regime Restrictions

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 146 | B5(a) through B5(s) deductions = 0 | ✅ (covered by individual checks) | `_check_new_regime_restrictions` |
| 148 | 10(14)(ii) transport for disabled ≤ ₹38,400 | ✅ | `_check_new_regime_restrictions` |
| 149 | 10(5), 10(13A), 10(14)(i), 10(14)(ii) must be 0 | ✅ (via 164-167) | `_check_new_regime_restrictions` |
| 153 | 80C + 80CCC + 80CCD(1) = 0 | ✅ | `_check_new_regime_restrictions` |
| 154 | 80DD = 0 | ✅ | `_check_new_regime_restrictions` |
| 155 | 80DDB = 0 | ✅ | `_check_new_regime_restrictions` |
| 156 | 80G = 0, no Schedule 80G details | ✅ | `_check_new_regime_restrictions` |
| 157 | 80TTA = 0 | ✅ | `_check_new_regime_restrictions` |
| 158 | 80TTB = 0 | ✅ | `_check_new_regime_restrictions` |
| 159 | 80U = 0 | ✅ | `_check_new_regime_restrictions` |
| 160 | HP loss excluded from GTI | ✅ (via `_check_income_totals`) | `_check_income_totals` |
| 161 | 10(17) MP/MLA allowance = 0 | ✅ | `_check_new_regime_restrictions` |
| 162 | Self-occupied HP interest = 0 | ✅ | `_check_new_regime_restrictions` |
| 163 | Entertainment allowance 16(ii) = 0 | ✅ | `_check_new_regime_restrictions` |
| 164 | 10(5) LTA = 0 | ✅ | `_check_new_regime_restrictions` |
| 165 | 10(13A) HRA = 0 | ✅ | `_check_new_regime_restrictions` |
| 166 | 10(14)(i) = 0 | ✅ | `_check_new_regime_restrictions` |
| 167 | 10(14)(ii) = 0 (except disabled transport ≤ ₹38,400) | ✅ | `_check_new_regime_restrictions` |
| 168 | Professional tax 16(iii) = 0 | ✅ | `_check_new_regime_restrictions` |
| 169 | 80CCD(1B) = 0 | ✅ | `_check_new_regime_restrictions` |
| 170 | 80EE = 0 | ✅ | `_check_new_regime_restrictions` |
| 171 | 80EEA = 0 | ✅ | `_check_new_regime_restrictions` |
| 172 | 80EEB = 0 | ✅ | `_check_new_regime_restrictions` |
| 173 | 80D = 0, no Schedule 80D details | ✅ | `_check_new_regime_restrictions` |
| 175 | 80GGA = 0, no Schedule 80GGA details | ✅ | `_check_new_regime_restrictions` |
| 216 | 80CCD(2) ≤ 14% of salary for PSU/Others/CG/SG | ✅ | `_check_new_regime_restrictions` |
| 255 | No 80C/10(13A)/80E/80EE/80EEA/80EEB schedules filled | ✅ | `_check_new_regime_restrictions` |

---

## Section 10: Schedule 80G / 80GGA / 80GGC

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 78 | Donee PAN ≠ assessee PAN or verification PAN | ❌ | — |
| 79 | 80G Table A: cash or other mode mandatory for entry | ❌ | — |
| 80 | 80G Table B: cash or other mode mandatory for entry | ❌ | — |
| 81 | 80G Table C: cash or other mode mandatory for entry | ❌ | — |
| 82 | 80G Table D: cash or other mode mandatory for entry | ❌ | — |
| 83 | 80G Table E: total = sum of 4 tables | ❌ | — |
| 84 | 80G Table A: Total = Cash + Other mode | ❌ | — |
| 85 | 80G Table B: Total = Cash + Other mode | ❌ | — |
| 86 | 80G Table C: Total = Cash + Other mode | ❌ | — |
| 87 | 80G Table D: Total = Cash + Other mode | ❌ | — |
| 88 | Cash donation > ₹2000 with same PAN → eligible = 0 | ❌ | — |
| 89 | 80GGA: cash or other mode mandatory | ❌ | — |
| 90 | 80GGA: Total = Cash + Other mode | ❌ | — |
| 91 | If 80GGA claimed, Schedule 80GGA must have details | ❌ | — |
| 92 | 80GGA: Eligible ≤ Total Donations | ❌ | — |
| 93 | Schedule VIA 80GGA ≤ eligible in Schedule 80GGA | ❌ | — |
| 94 | 80GGA: Donee PAN ≠ assessee PAN | ❌ | — |
| 118 | 80GGA: same PAN cannot appear more than once (cash) | ❌ | — |
| 139 | 80G: Eligible ≤ Total Donations | ❌ | — |
| 143 | 80GGA: cash donation > ₹2000 not allowed | ❌ | — |
| 144 | 80GGA: same PAN donee cannot appear more than once | ❌ | — |
| 147 | 80G: same PAN cannot appear in multiple blocks | ❌ | — |
| 193 | 80GGC claimed → details in Schedule 80GGC | ❌ | — |
| 194 | 80GGC: Eligible = "contribution in other mode" restricted to GTI | ❌ | — |
| 195 | 80GGC: Total = Cash + Other mode | ❌ | — |
| 196 | 80GGC Sl.D = sum of individual amounts restricted to GTI | ❌ | — |
| 197 | 80GGC: sl.A, B, C totals = sum of individual | ❌ | — |
| 198 | 80GGC: Date of contribution mandatory | ❌ | — |
| 199 | 80GGC: Details of other mode contribution required | ❌ | — |
| 211 | 80GGC: Contribution date between 01.04.2025 and 31.03.2026 | ❌ | — |
| 325 | 80G: IFSC + transaction ref mandatory for non-cash | ❌ | — |
| 326 | 80G: IFSC + transaction ref mandatory for non-cash (duplicate rule) | ❌ | — |
| 327 | Old regime: same PAN cash ≤ ₹2000 → eligible ≤ ₹2000 | ❌ | — |
| 329 | 80GGC: Name and PAN of political party mandatory | ❌ | — |
| 330 | Either cash OR other mode per row (not both) | ❌ | — |

---

## Section 11: Schedule 80D (Medical Insurance)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 127 | 80D Sl.1a Self & Family ≤ ₹25,000 | ❌ | — |
| 128 | 80D Sl.1a = sum(i+ii) if < 25000 | ❌ | — |
| 129 | Preventive health checkup total ≤ ₹5,000 | ❌ | — |
| 130 | 80D Sl.1b Self & Family (Senior) ≤ ₹50,000 | ❌ | — |
| 131 | 80D Sl.1b = sum(i+ii+iii) if < 50000 | ❌ | — |
| 132 | 80D Sl.2a Parents ≤ ₹25,000 | ❌ | — |
| 133 | 80D Sl.2a = sum(i+ii) if < 25000 | ❌ | — |
| 134 | 80D Sl.2b Parents (Senior) ≤ ₹50,000 | ❌ | — |
| 135 | 80D Sl.2b = sum(i+ii+iii) if < 50000 | ❌ | — |
| 136 | 80D Sl.3 total ≤ ₹1,00,000 | ❌ | — |
| 137 | 80D Sl.3 = sum(1a+1b+2a+2b) restricted to GTI | ❌ | — |
| 138 | 80D claimed in VIA → same amount in Schedule 80D | ❌ | — |
| 178 | Sl.1a only if "senior citizen?" = No | ❌ | — |
| 179 | Sl.1b only if "senior citizen?" = Yes | ❌ | — |
| 180 | Sl.2a only if "parent senior?" = No | ❌ | — |
| 181 | Sl.2b only if "parent senior?" = Yes | ❌ | — |
| 182 | If "Not claiming for Self/Family" → 1a and 1b = 0 | ❌ | — |
| 183 | If "Not claiming for Parents" → 2a and 2b = 0 | ❌ | — |
| 234 | Premium breakup rows = Health insurance at sl.1a | ❌ | — |
| 235 | Premium breakup rows = Health insurance at sl.1b | ❌ | — |
| 236 | Premium breakup rows = Health insurance at sl.2a | ❌ | — |
| 237 | Premium breakup rows = Health insurance at sl.2b | ❌ | — |
| 254 | Old regime: 80D claimed but Schedule 80D not filled | ❌ | — |
| 256 | Schedule 80D: insurer name + policy number required at sl.1a(i) | ❌ | — |
| 257 | Schedule 80D: insurer name + policy number required at sl.1b(i) | ❌ | — |
| 258 | Schedule 80D: insurer name + policy number required at sl.2a(i) | ❌ | — |
| 259 | Schedule 80D: insurer name + policy number required at sl.2b(i) | ❌ | — |

---

## Section 12: Schedule 80U / 80DD / 80DDB

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 200 | 80U "severe disability" = ₹1,25,000 subject to GTI | ❌ | — |
| 201 | 80U "disability" = ₹75,000 subject to GTI | ❌ | — |
| 202 | 80U claimed in VIA → same in Schedule 80U | ❌ | — |
| 203 | 80DD "dependent person with disability" = ₹75,000 subject to GTI | ❌ | — |
| 204 | 80DD "dependent person with severe disability" = ₹1,25,000 subject to GTI | ❌ | — |
| 205 | 80DD claimed in VIA → same in Schedule 80DD | ❌ | — |
| 206 | 80DD: if deduction > 0, details required | ❌ | — |
| 207 | 80U: if deduction > 0, details required | ❌ | — |
| 208 | 80U: if deduction > 0, donation details required | ❌ | — |
| 209 | 80DD: if deduction > 0, donation details required | ❌ | — |
| 238 | Form 10IA needed for 80U and 80DD | ❌ | — |
| 239 | 80DDB: specified disease details required | ❌ | — |

---

## Section 13: Schedule 80C / 80E / 80EE / 80EEA / 80EEB / 24(b)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 220 | 24(b): Bank details required if interest claimed | ❌ | — |
| 221 | 80EE/80EEA: only when 24(b) limit exhausted | ❌ | — |
| 222 | 80EE: bank details must be in Schedule 24(b) | ❌ | — |
| 223 | 80EEA: bank details must be in Schedule 24(b) | ❌ | — |
| 224 | 80C: amount + identification number required | ❌ | — |
| 225 | 80EE: bank details required in Schedule 80EE | ❌ | — |
| 226 | PRAN required for 80CCD(1) or 80CCD(1B) | ❌ | — |
| 227 | 80EE: loan ≤ ₹35 lakhs | ❌ | — |
| 228 | 80EEA: bank details required in Schedule 80EEA | ❌ | — |
| 229 | 80EEA: stamp duty value ≤ ₹45 lakhs | ❌ | — |
| 230 | 80EEA: loan sanction date between 1.4.19 and 31.3.22 | ❌ | — |
| 231 | 80EEB: bank details required in Schedule 80EEB | ❌ | — |
| 232 | 80EEB: loan sanction date between 1.4.19 and 31.3.23 | ❌ | — |
| 233 | 80GG: Form 10BA details required | ❌ | — |
| 241 | 80C claimed in VIA = Total of Schedule 80C | ❌ | — |
| 242 | 80E in VIA = Total interest in Schedule 80E | ❌ | — |
| 243 | 80EE in VIA = Total interest in Schedule 80EE | ❌ | — |
| 244 | 80EEA in VIA = Total interest in Schedule 80EEA | ❌ | — |
| 245 | 80EEB in VIA = Total interest in Schedule 80EEB | ❌ | — |
| 246 | Schedule 24(b): sum of rows = Total of Payments | ❌ | — |
| 247 | Schedule 80C: sum of rows = Total of Payments | ❌ | — |
| 248 | Schedule 80E: sum of rows = Total of Payments | ❌ | — |
| 249 | Schedule 80EE: sum of rows = Total of Payments | ❌ | — |
| 250 | Schedule 80EEA: sum of rows = Total of Payments | ❌ | — |
| 251 | Schedule 80EEB: sum of rows = Total of Payments | ❌ | — |
| 252 | 80EE: loan sanction date between 1.4.16 and 31.3.17 | ❌ | — |
| 272-291 | Eligible amount ≤ user enterable amount (per section) | ❌ | — |
| 302 | 80CCC: sum of individual = Total | ❌ | — |
| 335 | If PRAN entered but 80CCD(1) and 80CCD(1B) = 0 | ❌ | — |
| 337 | 80CCC > 0 → at least one row with type/identifier/amount | ❌ | — |

---

## Section 14: HRA Schedule 10(13A)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 261 | HRA ≤ Actual rent - 10% of (Basic + DA) | ❌ | — |
| 262 | HRA ≤ 40%/50% of (Basic + DA) | ❌ | — |
| 263 | HRA = min(Actual HRA, Rent-10%, 40/50%) | ❌ | — |
| 265 | Schedule 10(13A) required for HRA exemption | ❌ | — |
| 266 | Basic + DA + Actual HRA ≤ Salary 17(1) | ❌ | — |

---

## Section 15: Filing Status & Miscellaneous

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 19 | Name must match PAN database (checked at upload) | ❌ | — |
| 125 | Relief u/s 89 requires salary/perquisites/profits > 0 | ❌ | — |
| 126 | Cannot file u/s 139 if originally u/s 142(1) (upload check) | ❌ | — |
| 151 | Old regime cannot be selected after due date 139(1) | ❌ | — |
| 152 | Cannot file u/s 139 after s148 proceeding (upload check) | ❌ | — |
| 186 | 80CCH ≤ 46.2% of Salary 17(1) | ❌ | — |
| 187 | 80CCH: CG employer + age 17-27 on joining | ❌ | — |
| 189 | Revised return u/s 139(5) of belated 139(4) → old regime not allowed | ❌ | — |
| 190 | Cannot withdraw from new regime after due date | ❌ | — |
| 212 | Aadhaar must match profile | ❌ | — |
| 219 | 139(9) responses must match original ITR | ❌ | — |
| 268 | DOB on/after 01.04.2008 → cannot file for AY 26-27 | ❌ | — |
| 293 | Representative: Name, Email, Contact mandatory | ❌ | — |
| 294 | Representative flag Y → details required | ❌ | — |
| 324 | Fee u/s 234-I = ₹1000 if revised after 31/12 and income ≤ 5L | ❌ | — |
| 328 | Fee u/s 234-I = ₹5000 if revised after 31/12 and income > 5L | ❌ | — |
| 331 | Representative email/contact ≠ taxpayer email/contact | ❌ | — |
| 338 | Secondary Address mandatory | ❌ | — |
| 339 | Secondary ≠ Primary if "No" for same address | ❌ | — |

---

## Section 16: LTCG u/s 112A (New for AY 2026-27)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 217 | LTCG 112A exempt ≤ ₹1,25,000 | ❌ | — |
| 218 | LTCG 112A exempt = Sl.(i) - Sl.(ii) | ❌ | — |

---

## Section 17: Schedule TDS (Section-specific)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| 260 | Section 192 (salary TDS) cannot appear in TDS2/TDS3 | ❌ | — |

---

## Category B Rules (Upload allowed, defect notice issued)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| B1 | Aadhaar-PAN linking required | ❌ | — |
| B2 | Aadhaar quoting required u/s 139(AA) | ❌ | — |
| B3 | TDS section 194B/194BB/194BA/194IA/194IC/194LA/194S in TDS2 → not ITR-1 eligible | ❌ | — |
| B4 | Same as B3 in TDS3 | ❌ | — |
| B5 | NRI TDS sections in TDS2 → not ITR-1 eligible | ❌ | — |
| B6 | Same as B5 in TDS3 | ❌ | — |
| B7 | 194Q/194C/194R in TDS2 → not ITR-1 applicable | ❌ | — |
| B8 | Same as B7 in TDS3 | ❌ | — |
| B9 | TDS in TDS1 ≤ Total Gross Salary | ❌ | — |

---

## Category D Rules (Upload allowed, deduction may not be entertained)

| Rule | Description | Status | Function |
|------|-------------|--------|----------|
| D1 | Relief u/s 89(1) claimed without Form 10E | ❌ | — |

---

## Summary

| Category | Total | Implemented | Pending |
|----------|-------|-------------|---------|
| A | 339 | 44 | 295 |
| B | 9 | 0 | 9 |
| D | 1 | 0 | 1 |
| **Total** | **349** | **44** | **305** |
