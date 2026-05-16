"""Profile data extraction utilities.

Provides:
- extract_profile_data(): LLM-based extraction from user messages
- apply_extractions(): Apply extracted data to profile
"""
import json
import logging

from finagent.llm import get_provider
from finagent.models.profile import UserProfile
from finagent.storage import save_assets, load_assets

log = logging.getLogger("finagent")


def _fmt_inr(n: float) -> str:
    """Format number in Indian comma style: 1,10,000."""
    s = str(int(n))
    if len(s) <= 3:
        return s
    last3 = s[-3:]
    rest = s[:-3]
    parts = []
    while rest:
        parts.append(rest[-2:])
        rest = rest[:-2]
    return ",".join(reversed(parts)) + "," + last3


def _strip_nulls(item: dict) -> dict:
    """Replace None values with safe defaults (0 for numbers, '' for strings)."""
    out = {}
    for k, v in item.items():
        if v is None:
            out[k] = '' if isinstance(k, str) and k in ('bank', 'type', 'location', 'maturity', 'tax_saver', 'scheme') else 0
        else:
            out[k] = v
    return out


EXTRACTION_PROMPT = """You are Arth. Extract any financial data from the user's message.

CURRENT PROFILE:
{profile_json}

{recent_context}USER SAID: "{user_message}"

Extract into these fields (only include fields with actual data):
- name, age, occupation, employer, location, marital_status, kids, dependents
- dependent_parents (e.g. "2 parents"), parents_health_insurance ("yes"|"no")
- risk_tolerance ("Conservative"|"Moderate"|"Aggressive")
- monthly_income, annual_bonus, spouse_income, other_income (numbers in INR)
- annual_rsu (annual RSU/stock vesting value in INR — this is recurring compensation, not a one-time asset)
- monthly_sip (total monthly SIP investment amount in INR)
- total_monthly_expenses, rent, groceries, utilities, dining, annual_big_ticket, emis (numbers in INR)
- loans: [{{"type": "home|car|education|personal|credit_card", "principal": N, "rate": N, "emi": N, "remaining_months": N}}]
- term_cover, term_premium, health_cover, health_premium (INR), health_employer_only (bool)
- tax_regime ("old"|"new"), section_80c_used
- esop_company, esop_vested (INR), esop_unvested (INR), esop_next_vesting (YYYY-MM)
- ppf_balance (INR), ppf_contribution (annual PPF contribution in INR), epf_balance (INR), epf_contribution (monthly EPF contribution in INR, employee + employer)
- nps_balance (INR), nps_contribution (monthly NPS contribution in INR)
- mf_sips: [{{"scheme": "fund name", "monthly_sip": N, "current_value": N, "allocation_pct": N, "category": "large_cap|mid_cap|small_cap|flexi_cap|index|debt|gold|international|other"}}]
- fds: [{{"bank": "bank/fund name", "amount": N, "rate": N, "maturity": "YYYY-MM", "tax_saver": "yes"|"no"}}]
- gold: [{{"type": "physical|sgb|digital|etf", "value": N, "amount_invested": N, "weight_grams": N}}]
- real_estate: [{{"type": "self_occupied|rented|plot|commercial", "location": "city/area", "current_value": N, "purchase_price": N, "rental_income": N}}]

Rules:
- Convert lakhs to actual numbers (1.1 lakh = 110000, 40L = 4000000, 1Cr = 10000000)
- Only extract what's explicitly stated, don't infer
- RSU, ESOP, stock grants, vesting income are NOT other_income — extract into esop_* fields

Respond as JSON: {{"extractions": {{...}}, "has_data": true/false, "pending": ["description of what to ask"]}}

If the user mentions a financial instrument (fund, FD, loan, etc.) but doesn't give enough details to save it, add a short description to "pending" instead of extracting with null values. Example: user says "I have some investment in ICICI Small Cap" → pending: ["ICICI Small Cap Fund mentioned but no amount, SIP, or value provided"]"""


async def extract_profile_data(user_message: str, profile: UserProfile, recent_messages: list[dict] = None) -> dict:
    """Extract financial data from a user message using LLM."""
    from dataclasses import asdict
    full = asdict(profile)
    for k in ("user_id", "pillars_completed", "pillars_skipped", "onboarding_complete", "financial_snapshot"):
        full.pop(k, None)
    profile_json = json.dumps({k: v for k, v in full.items() if v}, separators=(',', ':'))

    recent_context = ""
    if recent_messages:
        lines = []
        for m in recent_messages[-3:]:
            role = "User" if m.get("role") == "user" else "Arth"
            lines.append(f"{role}: {m.get('content', '')[:200]}")
        recent_context = "RECENT CONVERSATION (for context):\n" + "\n".join(lines) + "\n\n"

    llm = get_provider("default")
    try:
        raw = await llm.complete(
            EXTRACTION_PROMPT.format(profile_json=profile_json, user_message=user_message, recent_context=recent_context),
            json_mode=True,
        )
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0]
        result = json.loads(raw)
        extractions = result.get("extractions", {})
        pending = result.get("pending", [])
        if pending:
            extractions["_pending"] = pending
        return extractions
    except Exception as e:
        log.error(f"[extraction] failed: {e}")
        return {}


def apply_extractions(profile: UserProfile, extractions: dict) -> bool:
    """Apply extracted data to profile. Returns True if anything changed.

    Delegates to the storage layer's apply_extractions which handles all
    persistence logic. This wrapper maintains the legacy interface that
    accepts a UserProfile object and mutates it in-place for callers that
    hold a reference.
    """
    from finagent.storage.profile_extraction_ops import apply_extractions as _storage_apply
    from finagent.storage import load_profile
    changed = _storage_apply(profile.user_id, extractions)
    if changed:
        # Refresh the in-memory profile object so callers see the updates
        refreshed = load_profile(profile.user_id)
        if refreshed:
            for attr in vars(refreshed):
                if not attr.startswith("_"):
                    setattr(profile, attr, getattr(refreshed, attr))
    return changed
