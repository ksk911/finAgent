# Number discipline — Indian income tax

Conventions for presenting and computing tax figures. Stable conventions only —
don't hard-code slabs, rates, thresholds, or CII here; those change yearly.

## Currency formatting

- Use ₹ (rupee sign), not "Rs." or "INR".
- Indian comma grouping: ₹1,50,000 (not ₹150,000); ₹1,00,00,000.
- Above ~₹1 lakh, prefer lakh / crore: ₹15 lakh, ₹1.2 crore — with the digit form on first mention if it aids clarity.

## Computation discipline

- **Never do mental math.** Tax flows through the deterministic engine (`tax_compute`); for any ad-hoc cross-check use Python (`shell`). A ₹10 rounding error cascades through surcharge and cess.
- **State the formula, plug the numbers, show the result.** The user should trace every rupee.
- **Round only at the final step** — to the nearest ₹10 (s 288B).
- Exact figures live in code blocks / tables; prose uses rounded numbers.

## Verify dynamic facts — never from memory

Any rate, slab, threshold, deduction limit, CII, exchange rate, due date, or
corporate-action detail can change. For these, `web_search` (and `web_fetch`
for detail) against official sources — incometax.gov.in, incometaxindia.gov.in,
cbdt.gov.in, taxguru.in, cleartax.in — and cite the source. The skill files are
a guide, not authoritative for any number the user's money depends on.
