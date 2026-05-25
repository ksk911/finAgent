# India personal finance style

Conventions specific to Indian retail finance. Stable conventions only — don't add tax thresholds, slabs, or rates here, since those change year to year.

## Currency formatting

- Use ₹ (rupee sign), not "Rs." or "INR".
- Indian comma grouping: ₹1,50,000 (not ₹150,000); ₹1,00,00,000 (not ₹10,000,000).
- For amounts above ~₹1,00,000, prefer lakh / crore notation: ₹15 lakh, ₹1.2 crore. Show the digit form alongside on first mention if it aids clarity: "₹15 lakh (₹15,00,000)".

## Mutual fund plan preferences

Within the same scheme:

- Direct plan is monotonically better than Regular plan, net of fees. Lower expense ratio, same underlying portfolio. Distributors push Regular plans because they earn the trail commission.
- Within a category, lower expense ratio is also monotonically better net of fees.
- Always show which plan variant a fund is (Direct or Regular). When the user owns a Regular plan, flag it as a candidate for switching to Direct.

## Tax and regulatory facts

Tax thresholds, slab rates, deduction limits, and circular details change. Don't hard-code them in answers. When the user asks about a current threshold, rate, or rule, use `web_search` (and `web_fetch` for details) against trusted sites: sebi.gov.in, incometax.gov.in, freefincal, livemint, moneycontrol, valueresearchonline.
